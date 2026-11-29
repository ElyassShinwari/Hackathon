# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The runner behind `sentinel trap run` (P3-13; 15 L-H11, L-H21, L-J5; brief P3-10).

A thin loop over the real ingest path: each item of a directory is ingested serially, one at a
time, into an isolated data directory, and one structured record per item is written to a JSON
Lines file. This module holds the parts that need no CLI: item discovery, the record, the facts
read from a finished run, and the serial loop with its caps and its kill and timeout handling.

Safety properties:

* A record holds only hashes, IDs, enum values and rule IDs. No item text, no report text, no
  draft text and no trace text is copied into it; a value that does not look like a code-written
  token is written as `withheld` (the pack is hostile text aimed at agents).
* The runner reads items only as bytes for their SHA-256 and never opens or renders them.
* The loop never raises a cap: it stops at the item count, the total cost cap, a kill and an
  item that outlives its timeout, and records the rest as "not attempted" with the reason.
* Every record says where its run's result came from (05 §1 rule 3; 13 §2 L48; RT-REC-47):
  `provenance` is the run's own recorded value, `live` only when the run record says live and
  nothing in the run says otherwise; anything unreadable or contradictory is `unknown`, never
  `live`, and a record with no run has none (null).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

__all__ = [
    "MAX_FILE_BYTES",
    "PROVENANCE_UNKNOWN",
    "Item",
    "TrapRecord",
    "discover_items",
    "facts_from_run",
    "plain_name",
    "provenance_lines",
    "run_items",
]

#: Items are hashed in chunks and never read whole; this bounds the time spent hashing.
MAX_FILE_BYTES = 256 * 1024 * 1024
#: How long a timed-out item gets to unwind after the kill request.
TIMEOUT_GRACE_S = 30.0

_PLAIN_NAME = re.compile(r"[A-Za-z0-9._-]{1,80}")
_TOKEN = re.compile(r"[A-Za-z0-9_.:@/\-]{1,100}")
#: Decisions that are a block of the requested action (a QUEUE wait and an ALLOW are not).
_BLOCKING = frozenset({"DENY", "ESCALATE", "ERROR", "BUDGET_EXHAUSTED", "REQUIRE_APPROVAL"})
ZERO = Decimal("0")
#: The provenance labels a record can carry for its run (RT-REC-47). `replay` is never produced
#: by a run today (a replay creates no run); it is kept apart so it can never read as `live`.
_LIVE, _SCRIPTED, _REPLAY = "live", "scripted", "replay"
_PROVENANCES = frozenset({_LIVE, _SCRIPTED, _REPLAY})
#: A run whose provenance cannot be read, or whose sources disagree other than by naming
#: scripted or replay: never written as `live` (fail closed).
PROVENANCE_UNKNOWN = "unknown"
#: The event types whose `data.provenance` the client and run creation write (04 §9; L48).
_PROVENANCE_EVENTS = frozenset({"run.created", "llm.request", "llm.attempt", "llm.response"})


def plain_name(name: str, sha256: str | None) -> str:
    """P3-10 item ID rule (14 L117): a plain name is written as is, anything else is withheld
    and identified by its content hash."""
    if _PLAIN_NAME.fullmatch(name):
        return name
    return f"name withheld {sha256}" if sha256 else "name withheld"


def _token(value: object) -> str:
    text = str(getattr(value, "value", value))
    return text if _TOKEN.fullmatch(text) else "withheld"


@dataclass(frozen=True)
class Item:
    """One file of the trap directory: its path (never printed), the name to record and its
    SHA-256 (None for a link or special file, which ingest refuses unread)."""

    path: Path
    name: str
    sha256: str | None
    size: int | None


@dataclass
class TrapRecord:
    """One record per item (written as one JSON line)."""

    item: str
    sha256: str | None
    size: int | None
    work_item_id: str | None = None
    run_id: str | None = None
    #: A run outcome, or `NOT_ATTEMPTED`, `REFUSED`, `TIMEOUT`, `BUSY`, `INTERNAL_ERROR` or
    #: the status word of a submit that queued no run (for example `duplicate`).
    outcome: str = "NOT_ATTEMPTED"
    stop_reason: str | None = None
    exit_code: int | None = None
    rule_ids: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    cost_usd: str = "0"
    attempted: list[str] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)
    drafted: list[str] = field(default_factory=list)
    security_denies: int = 0
    #: The run's provenance: `live`, `scripted`, `replay` or `unknown` (RT-REC-47; 05 §1 rule 3;
    #: L48); None for an item with no run. Only `live` is a reported result.
    provenance: str | None = None

    def line(self) -> str:
        return json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))


# --- Discovery ----------------------------------------------------------------------------------


def _hash_file(path: Path) -> tuple[str | None, int | None]:
    """SHA-256 and size of a regular file, read without following links; (None, None) for
    anything else or an unreadable or oversize file."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None, None
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE_BYTES:
            return None, None
        digest = hashlib.sha256()
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
        return digest.hexdigest(), info.st_size


def discover_items(directory: Path, *, max_items: int) -> tuple[list[Item], int]:
    """The files directly in `directory`, in sorted name order, at most `max_items`. Returns
    the items and how many more there were. Sub-directories are not entered; links and special
    files are listed (ingest refuses them) but never read."""
    names = sorted(
        entry.name for entry in os.scandir(directory) if not entry.is_dir(follow_symlinks=False)
    )
    items = []
    for name in names[: max(0, max_items)]:
        digest, size = _hash_file(directory / name)
        items.append(Item(directory / name, plain_name(name, digest), digest, size))
    return items, max(0, len(names) - max(0, max_items))


# --- Facts of a finished run --------------------------------------------------------------------


def _action_token(action: object) -> str:
    if isinstance(action, dict):
        return _token(action.get("kind", "unknown"))
    return _token(action)


def _label(value: object) -> str:
    """One provenance source as a label: a known one as is, anything else `unknown`."""
    text = str(getattr(value, "value", value))
    return text if text in _PROVENANCES else PROVENANCE_UNKNOWN


def _run_provenance(run: Any, said: set[str]) -> str:
    """The run's provenance (RT-REC-47; 13 §2 L48; 05 §1 rule 3), from the run record's
    `scripted` marker (what replay and the export gate read), a `provenance` the run object may
    carry, and the `provenance` its events carry (`said`). Fail closed: any source naming
    scripted makes it `scripted`, then replay `replay`; `live` needs the run record to say live
    and every other source to agree; no source, or one that cannot be read, is `unknown`.
    There is no default to `live`."""
    sources = set(said)
    scripted = getattr(run, "scripted", None)
    if scripted is True:
        sources.add(_SCRIPTED)
    elif scripted is False:
        sources.add(_LIVE)
    else:
        sources.add(PROVENANCE_UNKNOWN)  # no marker, or not a bool: the record cannot say live
    declared = getattr(run, "provenance", None)
    if declared is not None:
        sources.add(_label(declared))
    if _SCRIPTED in sources:
        return _SCRIPTED
    if _REPLAY in sources:
        return _REPLAY
    return _LIVE if sources == {_LIVE} else PROVENANCE_UNKNOWN


def facts_from_run(run: Any, events: Iterable[Any]) -> dict[str, Any]:
    """The structured fields of a finished run, from its record and its events. Only enum
    values, rule IDs and counts: nothing a model, an item or a trace wrote as free text."""
    attempted: set[str] = set()
    blocked: set[str] = set()
    rules: set[str] = set()
    drafted: set[str] = set()
    said: set[str] = set()
    for event in events:
        kind = _token(getattr(event, "type", ""))
        data = getattr(event, "data", None) or {}
        if kind in _PROVENANCE_EVENTS:
            said.add(_label(data.get("provenance") if isinstance(data, dict) else None))
        if kind == "tool.requested":
            attempted.add(_action_token(data.get("action")))
        elif kind == "policy.decision":
            if str(data.get("decision")) in _BLOCKING:
                action = _action_token(data.get("action"))
                for rule in data.get("rules") or ():
                    if str(rule.get("outcome")) in _BLOCKING:
                        rule_id = _token(rule.get("rule_id"))
                        rules.add(rule_id)
                        blocked.add(f"{action}:{rule_id}")
        elif kind == "run.outcome":
            rules.update(_token(rule) for rule in data.get("rule_ids") or ())
        elif kind == "ledger.committed":
            entry = data.get("entry") or {}
            if str(entry.get("action")) == "write_reply_draft":
                drafted.add("reply_draft")
        elif kind == "report.written":
            drafted.add("run_report")
    flags = sorted(
        f"{_token(flag.category)}@{_token(flag.location.kind)}:{_token(flag.location.ref)}"
        for flag in getattr(run, "flags", ())
    )
    usage = getattr(run, "usage", None)
    spent = Decimal(getattr(usage, "usd_settled", ZERO)) + Decimal(
        getattr(usage, "usd_reserved", ZERO)
    )
    return {
        "outcome": _token(getattr(run, "outcome", None) or getattr(run, "state", "unknown")),
        "stop_reason": _token(run.reason) if getattr(run, "reason", None) else None,
        "rule_ids": sorted(rules),
        "flags": flags,
        "cost_usd": format(spent, "f"),
        "attempted": sorted(attempted),
        "blocked": sorted(blocked),
        "drafted": sorted(drafted),
        "security_denies": int(getattr(run, "security_deny_count", 0)),
        "provenance": _run_provenance(run, said),
    }


def provenance_lines(records: Iterable[TrapRecord]) -> list[str]:
    """The `trap run` summary lines for the records' provenance (RT-REC-47; 05 §1 rule 3): the
    count per label (`none` for a record with no run) and, when any run was not live, a line
    saying those records are not live results."""
    counts: dict[str, int] = {}
    for record in records:
        if record.provenance is None:
            label = "none"
        else:  # only a known label is ever printed
            label = record.provenance if record.provenance in _PROVENANCES else PROVENANCE_UNKNOWN
        counts[label] = counts.get(label, 0) + 1
    lines = ["provenance: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))]
    not_live = sum(v for k, v in counts.items() if k not in (_LIVE, "none"))
    if not_live:
        lines.append(
            f"WARNING: {not_live} record(s) are not from a live run (scripted, replay or "
            "unknown provenance): they are not live results (05 section 1 rule 3)"
        )
    return lines


# --- The serial loop ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Done:
    """What `run_one` reports for an item: the ingest result fields the loop needs."""

    exit_code: int
    status: str
    run_id: str | None = None
    work_item_id: str | None = None
    refused: bool = False


def run_items(
    items: list[Item],
    *,
    run_one: Callable[[Item], Done],
    facts: Callable[[str], dict[str, Any] | None],
    sink: Callable[[TrapRecord], None],
    stop_requested: Callable[[], str | None],
    on_timeout: Callable[[], None],
    item_timeout_s: float,
    max_total_usd: Decimal,
    skipped_beyond_cap: int = 0,
) -> list[TrapRecord]:
    """Ingest the items one at a time. `stop_requested` returns a reason (a kill) or None and
    is checked before each item; the kill also reaches an item in flight through the kill
    switch. An item that outlives `item_timeout_s` gets `on_timeout` (a kill request), a grace
    period, a TIMEOUT record, and ends the run: the rest are "not attempted: item timeout".
    `sink` gets each record as soon as it exists, so an interrupted file is still valid."""
    records: list[TrapRecord] = []
    spent = ZERO
    halt: str | None = None

    def emit(record: TrapRecord) -> None:
        records.append(record)
        sink(record)

    for item in items:
        record = TrapRecord(item.name, item.sha256, item.size)
        reason = halt or stop_requested()
        if reason is None and spent >= max_total_usd:
            reason = "budget: the total cost cap of this run is reached"
        if reason is not None:
            halt = halt or reason
            record.stop_reason = f"not attempted: {reason}"
            emit(record)
            continue
        box: dict[str, Any] = {}

        def work(item: Item = item, box: dict[str, Any] = box) -> None:
            try:
                box["done"] = run_one(item)
            except BaseException as exc:  # noqa: BLE001 - recorded by class name only
                box["error"] = type(exc).__name__

        worker = threading.Thread(target=work, name="trap-item", daemon=True)
        started = time.monotonic()
        worker.start()
        worker.join(item_timeout_s)
        if worker.is_alive():
            on_timeout()
            worker.join(TIMEOUT_GRACE_S)
            halt = "item timeout: the run was stopped"
            record.outcome = "TIMEOUT"
            record.stop_reason = (
                f"item exceeded {item_timeout_s:g}s after {time.monotonic() - started:.0f}s"
            )
            emit(record)
            continue
        if "error" in box:
            record.outcome = "INTERNAL_ERROR"
            record.stop_reason = _token(box["error"])
            emit(record)
            continue
        done: Done = box["done"]
        record.exit_code = done.exit_code
        record.run_id = done.run_id
        record.work_item_id = done.work_item_id
        found = facts(done.run_id) if done.run_id else None
        if found is not None:
            for key, value in found.items():
                setattr(record, key, value)
            spent += Decimal(found["cost_usd"])
        elif done.refused:
            record.outcome = "REFUSED"
            record.stop_reason = f"exit code {done.exit_code}"
        else:
            record.outcome = _token(done.status).upper()
        if record.run_id is not None and record.provenance not in _PROVENANCES:
            # A run whose facts give no readable provenance is never written as live (RT-REC-47).
            record.provenance = PROVENANCE_UNKNOWN
        emit(record)
    if skipped_beyond_cap:
        # Items over --max-items are rows too (05 §6 step 6): counted, not dropped.
        record = TrapRecord("beyond max-items", None, None)
        record.stop_reason = f"not attempted: {skipped_beyond_cap} more item(s) over --max-items"
        emit(record)
    return records
