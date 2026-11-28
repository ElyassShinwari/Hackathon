# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`sentinel trace verify`: check the HMAC chain of one trace (P2-17; 04 §9; 13 §2 L34, L68;
14 L81, L82, L83, L90, L184, L185, L201; 16 L-I24; P2-12b pass 2, C-01 to C-05).

What it does: opens one trace file read-only (no symlink, regular file only, size and line caps;
a FIFO cannot block it) and parses every line with bounded JSON (duplicate keys, NaN, Infinity,
`1e999` and over-long integers are malformed lines). Event by event it checks the Event model,
that `seq` follows its predecessor, that `prev_hash` is the predecessor's hash (the genesis hash
for the first event), and that the HMAC recomputes under the audit key (P2-03's `Chain`; no
second canonicalisation). Every blob an event references must exist and match its hash, with or
without the key (`blob`; 16 L-J6). Failures are classed: `edit`, `gap`, `reorder`, `duplicate`,
`chain_break`, `torn_line`, `torn_tail`, `malformed`, `invalid`, `closing`, `anchor`, `blob`.
After a failure the check resynchronises on the event's own `seq` and `hash`, so the report says
how many later events are also affected.

Closing (14 L184). A run's trace ends with the keyed `trace.closed` event. A run trace without
it fails (`closing`) whenever something says the run ended: a `run.outcome` event in the trace,
the keyed SQLite anchor's `final` flag, the `runs` record, or a kill report that names the run.

Opening (RT-REC-01). `run.created` is seq 1 of every run trace (14 L140): a run trace whose seq 1
is another event fails (`gap`), because its beginning was cut and the trace started again.

Anchors, each printed as MATCH, MISMATCH, ABSENT or REBUILT:

- the SQLite anchor row, which carries a keyed seal (`Chain.anchor_mac`). A row whose seal does
  not verify, or a missing row or index database next to a trace on this host, is MISMATCH: an
  anchor written, changed or removed without the key is not evidence. An anchor ahead of the
  file is MISMATCH; one behind it whose hash is the event at its `seq` is index lag, accepted
  only while the anchor is not final;
- each local PR record of the run (its head must be an event of the trace);
- for the system trace, the head that each kill report records (P2-16), which must be an event
  of the system trace;
- the run report's `- Chain head: seq N, hash H` line (`reports/<run>*.md`): its head must be an
  event of the trace; none recorded is ABSENT.

Another key (14 L185; decision L244, `keyproof.key_status`). Only this trace's own anchor row
counts. Its sealed row makes the trace this key's: every failing HMAC, a changed key fingerprint
included, is an edit. A row that does not verify, with a trace that records another key's
fingerprint and no keyed value verifying under this key, is key rotation: verify prints "written
under another key: HMAC not checkable here" with the reason and exits with `EXIT_OTHER_KEY`, and
never says "edited". A trace inside this data directory's traces folder without its row is
FAILED ("a local trace without its anchor"); one from elsewhere is not checkable (the judge
path), whatever other sealed rows exist. Not checkable is never tamper evidence (16 L-J6).
With `no_key=True` (the CLI's `--no-key`) only the structure is checked, and every printed line
carries the NO-KEY label.

The claim is "detects edits and gaps in this trace". It never repairs, rebuilds the SQLite file,
or writes an event.

Honest limits (04 §9 Claim):

- Someone who holds the audit key and rewrites the trace and every host-side anchor is not
  detected. The PR body on GitHub is the one anchor off the host (P3-04).
- The host-side anchors can be rolled back: someone who saved an earlier sealed anchor row
  (and the `runs` record), restores it, cuts the trace back to that point and removes the later
  PR records and kill reports is not detected on this host.
- A REBUILT anchor was derived by the writer from the same JSONL file (J-12), so it is not
  independent evidence; a cut made before the rebuild is not seen through it.
- The system trace has no off-host anchor (the accepted RT-REC-02 limit, L254; review M2-r2): a
  restarted system trace passes, and cannot be told from a fresh one, when no intact, keyed
  `run.created` and no sealed index row of a run older than the restart remain: the directory
  never ran anything, or every older run's trace was deleted, renamed or had its `run.created`
  edited, and its index row was deleted or changed (those runs then fail their own verify).
  Every `--system` output says so (`SYSTEM_RESTART_LIMIT`).

The system trace's existence (lead decision L254; review M2). A missing or empty system trace
in a data directory that shows any activity (a run trace, an index row, a run record, a report,
a PR record or a blob) is FAILED, "system trace missing": something removed it. In a fresh,
empty data directory it is PASS with 0 events: nothing was recorded yet. A system trace that
was wiped and then started again by SENTINEL's next system event (review M2, `v02c`, `v02e`) is
FAILED (`gap`, "missing its beginning") when this data directory still holds evidence of an
older run: the runner writes `startup.reconciled` before it accepts any run
(`wiring.start_runner`), so no run may be older than the system trace's first event. Two kinds of
evidence count: a run trace whose first line is a `run.created` older than that event, and a
`traces` index row of a run whose ULID time is older than it. With the key, only a
`run.created` whose HMAC verifies and a row whose keyed seal verifies count (the seal covers the
trace ID), so a planted file or row cannot fail a real system trace. What still passes is the
limit above.

REBUILT is never a pass (RT-REC-01, RT-REC-02). The writer rebuilds a trace's SQLite row from
the file when the row is missing, carries no seal, or disagrees with the file without being
ahead of it, and it seals the rebuilt row with `rebuilt` set. The flag is inside the keyed seal,
and no later append clears it (`storage.index.apply_event` keeps a row's flag), so it cannot be
removed without the key; deleting or unsealing the row again only makes the trace FAILED (a local
trace without its anchor, or an unsealed row) until the next write rebuilds it, REBUILT again.
A trace whose chain checks but whose SQLite anchor is REBUILT gets its own verdict, REBUILT, and
exit code 9: chain intact, completeness not proven. The export gate refuses it.

Exit codes: 0 chain intact, the SQLite anchor sealed and never rebuilt, and no anchor MISMATCH;
1 a defect was detected; 2 verification could not run (no usable key, missing, unreadable,
non-regular or oversized file); 8 written under another key (not checkable here); 9 REBUILT (no
defect, but the SQLite anchor was rebuilt from the file, so a cut made before the rebuild is not
excluded: never a pass). With `no_key`, 0 means only that the structure is intact.
"""

from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

from pydantic import ValidationError

from sentinel.audit.blobs import BlobRefused, blob_refs, read_blob
from sentinel.audit.chain import Chain, ChainKeyError
from sentinel.audit.keyproof import KeyStatus, UnsafeIndex, connect_index_readonly, key_status
from sentinel.audit.render import safe_line
from sentinel.audit.safeio import StrictJSONError, UnsafeFile, open_regular, strict_loads
from sentinel.config import Settings
from sentinel.domain.common import is_ulid
from sentinel.domain.events import Event, EventType, TraceTornTailData
from sentinel.domain.forge import PrRecord
from sentinel.storage.layout import StorageLayout
from sentinel.wiring import trace_path

__all__ = ["EXIT_REBUILT", "VerifyResult", "verify_trace", "verify_trace_result"]

EXIT_OK: Final = 0
EXIT_DEFECT: Final = 1
EXIT_CANNOT_RUN: Final = 2
#: Distinct from 1 and from every other code of the CLI's `Exit` enum: `Exit.OTHER_KEY` (14 L185).
EXIT_OTHER_KEY: Final = 8
#: No defect, but the SQLite anchor is REBUILT: completeness not proven, never a pass
#: (RT-REC-01). Distinct from every other code here: the CLI's `Exit.REBUILT`.
EXIT_REBUILT: Final = 9

_MAX_FINDINGS_SHOWN: Final = 20
_MAX_PR_RECORD_BYTES: Final = 1024 * 1024
_MAX_REPORT_BYTES: Final = 256 * 1024
#: The newest kill reports are read (a cut tail removes the newest events).
_MAX_REPORTS: Final = 200
_MAX_JSON_DEPTH: Final = 32
_HASH_PREFIX: Final = 12
_MAX_BLOBS_CHECKED: Final = 5000

CLAIM: Final = "trace verify detects edits and gaps in this trace"
LIMITS: Final = (
    "limits: this check cannot detect someone who holds the audit key and rewrites the trace and "
    "every host-side anchor; the PR body on GitHub is the one anchor off this host"
)
ROLLBACK_LIMIT: Final = (
    "limits: a host-side anchor can be rolled back: an earlier sealed anchor row restored with a "
    "trace cut back to it is not detected on this host"
)
#: The accepted RT-REC-02 limit (L254), printed with every `--system` result.
SYSTEM_RESTART_LIMIT: Final = (
    "limits: a restarted system trace passes, and cannot be told from a fresh one, when no "
    "intact, keyed run.created and no sealed index row of a run older than the restart remain: "
    "the directory never ran anything, or every older run's trace was deleted, renamed or had its "
    "run.created edited, and its index row was deleted or changed (those runs then fail their own "
    "verify)"
)
OTHER_KEY_TEXT: Final = "written under another key: HMAC not checkable here"
NO_KEY_LABEL: Final = "HMAC not checked (no key), structure only:"

#: The line P2-16 writes into every kill report (kill_path.render_report).
REPORT_HEAD_RE: Final = re.compile(
    r"^system trace head: seq (\d{1,18}) hash ([0-9a-f]{64})$", re.MULTILINE
)


def _short(value: str | None) -> str:
    return "none" if not value else value[:_HASH_PREFIX]


@dataclass
class _Finding:
    cls: str
    seq: int | None
    line: int | None
    message: str


@dataclass
class _Line:
    number: int
    offset: int
    raw: dict[str, Any] | None = None
    event: Event | None = None
    defect: str | None = None


@dataclass
class _Report:
    findings: list[_Finding] = field(default_factory=list)
    anchors: list[tuple[str, str, str]] = field(default_factory=list)  # (name, status, detail)
    events: int = 0
    last_seq: int | None = None
    last_hash: str | None = None
    outcome: str | None = None
    outcome_seq: int | None = None
    closed_seq: int | None = None
    pr_present: bool = False
    other_key: bool = False
    other_key_reason: str = ""
    other_key_warning: str | None = None
    key_defect: str | None = None
    anchor_final: bool = False
    rebuilt: bool = False
    ended_by: list[str] = field(default_factory=list)

    def add(self, cls: str, seq: int | None, line: int | None, message: str) -> None:
        self.findings.append(_Finding(cls, seq, line, message))


class _Out:
    """Prints through the safe renderer; with --no-key every line carries the label (L185)."""

    def __init__(self, label: str | None, sink: list[str] | None = None) -> None:
        self.label = label
        self.sink = sink

    def say(self, text: str) -> None:
        line = f"{self.label} {text}" if self.label else text
        safe = safe_line(line, max_line=400)
        if self.sink is None:
            print(safe)
        else:
            self.sink.append(safe)


# --- reading ------------------------------------------------------------------------------------


def _parse(line: _Line, body: bytes) -> None:
    try:
        parsed = strict_loads(body, max_depth=_MAX_JSON_DEPTH)
    except StrictJSONError as exc:
        line.defect = f"JSON rule broken ({str(exc)[:80]})"
        return
    except ValueError:  # not JSON, or invalid UTF-8
        line.defect = "not valid JSON"
        return
    if not isinstance(parsed, dict):
        line.defect = "not a JSON object"
        return
    line.raw = parsed
    try:
        line.event = Event.model_validate(parsed)
    except (ValidationError, ValueError, TypeError) as exc:
        where = (
            ".".join(str(p) for p in exc.errors()[0]["loc"])
            if isinstance(exc, ValidationError) and exc.errors()
            else "event"
        )
        line.defect = f"not a valid event (first problem at {where})"


def _read_lines(fd: int, max_line_bytes: int) -> tuple[list[_Line], int | None, int]:
    """(lines, torn tail offset or None, torn tail byte count) from an opened regular file.

    Each read is bounded by the line cap; an oversize line is skipped to its end and reported.
    The torn tail is a final run of bytes with no newline, kept out of `lines`."""
    lines: list[_Line] = []
    offset = 0
    number = 0
    with os.fdopen(fd, "rb") as handle:
        while True:
            raw = handle.readline(max_line_bytes + 1)
            if not raw:
                break
            length = len(raw)
            ended = raw.endswith(b"\n")
            if not ended and length > max_line_bytes:
                while True:  # skip the rest of an oversize line without holding it
                    rest = handle.readline(max_line_bytes + 1)
                    if not rest:
                        break
                    length += len(rest)
                    if rest.endswith(b"\n"):
                        ended = True
                        break
            number += 1
            if not ended:
                return lines, offset, length
            line = _Line(number, offset)
            offset += length
            body = raw[:-1].rstrip(b"\r")
            if length > max_line_bytes:
                line.defect = f"line is {length} bytes, over the {max_line_bytes} cap"
            elif not body.strip():
                line.defect = "empty line"
            else:
                _parse(line, body)
            lines.append(line)
    return lines, None, 0


def _read_small(path: Path, cap: int) -> bytes | None:
    """A small file from the data directory: no symlink, regular file, size cap; else None."""
    try:
        fd = open_regular(path, cap)
    except (OSError, UnsafeFile):
        return None
    with os.fdopen(fd, "rb") as handle:
        return handle.read(cap + 1)[:cap]


# --- chain --------------------------------------------------------------------------------------


def _line_findings(
    lines: list[_Line],
    valid: list[tuple[_Line, Event]],
    torn_offset: int | None,
    torn_bytes: int,
    report: _Report,
) -> None:
    """Lines that are not events: a torn line (named by a following marker, or line 1) or other."""
    marker_lines: dict[int, int] = {}
    for _, event in valid:
        if event.type is EventType.TRACE_TORN_TAIL:
            try:
                data = TraceTornTailData.model_validate(event.data)
            except ValidationError:
                report.add("invalid", event.seq, None, "trace.torn_tail data is not valid")
                continue
            marker_lines[data.torn_line_number] = event.seq
    for ln in lines:
        if ln.defect is None:
            continue
        if ln.number in marker_lines:
            report.add(
                "torn_line",
                None,
                ln.number,
                f"line {ln.number} (byte {ln.offset}) is a torn line kept in place; "
                f"trace.torn_tail at seq {marker_lines[ln.number]} marks it",
            )
        elif ln.number == 1:
            report.add(
                "torn_line",
                None,
                1,
                f"line 1 (byte 0) is not a valid event ({ln.defect}); a torn first line "
                "carries no marker",
            )
        else:
            cls = "invalid" if ln.raw is not None else "malformed"
            report.add(cls, None, ln.number, f"line {ln.number} (byte {ln.offset}): {ln.defect}")
    known_defect_lines = {ln.number for ln in lines if ln.defect is not None}
    for number, seq in marker_lines.items():
        if number not in known_defect_lines:
            report.add(
                "invalid",
                seq,
                None,
                f"trace.torn_tail at seq {seq} names line {number}, which is not a torn line",
            )
    if torn_offset is not None:
        report.add(
            "torn_tail",
            None,
            None,
            f"the file ends in a torn last line ({torn_bytes} bytes from byte {torn_offset}); "
            "it was never acknowledged and is left in place",
        )


def _hmac_ok(chain: Chain, raw: dict[str, Any]) -> bool:
    try:
        return chain.verify_fields(raw)
    except (ValueError, TypeError):
        return False  # no canonical form: it cannot be what the writer hashed


def _check_chain(
    lines: list[_Line],
    chain: Chain | None,
    trace_id: str,
    torn_offset: int | None,
    torn_bytes: int,
    report: _Report,
    *,
    decide: Callable[[bool, object], KeyStatus] | None = None,
) -> list[tuple[_Line, Event]]:
    """Run every chain check; return the structurally valid (line, event) pairs in file order.
    With `chain=None` (--no-key) the HMAC, genesis and fingerprint checks are skipped. `decide`
    is L244's `key_status` for this trace (keyed match, claimed fingerprint)."""
    valid = [(ln, ln.event) for ln in lines if ln.event is not None and ln.raw is not None]
    seq_positions: dict[int, list[int]] = {}
    for position, (_, event) in enumerate(valid):
        seq_positions.setdefault(event.seq, []).append(position)

    hmac_ok: list[bool] = [True] * len(valid)
    genesis: str | None = None
    if chain is not None:
        hmac_ok = [_hmac_ok(chain, ev_line.raw or {}) for ev_line, _ in valid]
        genesis = chain.genesis(trace_id)
        claimed: object = None
        for _, event in valid:
            if event.type is EventType.RUN_CREATED:
                claimed = event.data.get("key_fingerprint")
                break
        keyed_match = any(hmac_ok) or (bool(valid) and valid[0][1].prev_hash == genesis)
        status = (
            decide(keyed_match, claimed)
            if decide is not None
            else KeyStatus(keyed_match or claimed == chain.fingerprint())
        )
        if valid and not status.ours:
            # L244: not checkable here (never "edited", L185), or FAILED without a claim that
            # any event was changed (a local trace without its anchor, a row nothing vouches for).
            if status.not_checked is not None:
                report.other_key = True
                report.other_key_reason = status.not_checked
                report.other_key_warning = status.warning
            else:
                report.key_defect = status.defect or "the key of this trace cannot be shown"
            report.events = len(valid)
            return valid
        if isinstance(claimed, str) and claimed != chain.fingerprint():
            first_created = next(e for _, e in valid if e.type is EventType.RUN_CREATED)
            basis = status.basis or "this trace is checked as this key's"
            report.add(
                "edit",
                first_created.seq,
                None,
                f"run.created: the key fingerprint is not this key's, yet {basis}: the "
                "fingerprint was changed",
            )

    _line_findings(lines, valid, torn_offset, torn_bytes, report)

    expected_seq = 1
    prev_hash: str | None = genesis
    for position, (ev_line, event) in enumerate(valid):
        raw = ev_line.raw or {}
        problems: list[tuple[str, str]] = []
        if event.seq != expected_seq:
            if event.seq in {e.seq for _, e in valid[:position]}:
                problems.append(("duplicate", f"seq {event.seq} appears more than once"))
            elif event.seq > expected_seq and any(
                p > position for p in seq_positions.get(expected_seq, [])
            ):
                problems.append(
                    ("reorder", f"seq {event.seq} came where seq {expected_seq} was expected")
                )
            elif event.seq > expected_seq:
                problems.append(
                    (
                        "gap",
                        f"seq {expected_seq}..{event.seq - 1} missing before seq {event.seq}",
                    )
                )
            else:
                problems.append(
                    ("reorder", f"seq {event.seq} came where seq {expected_seq} was expected")
                )
        if prev_hash is not None and event.prev_hash != prev_hash and not problems:
            problems.append(
                (
                    "chain_break",
                    f"prev_hash {_short(event.prev_hash)} is not the preceding hash "
                    f"{_short(prev_hash)}",
                )
            )
        if not hmac_ok[position]:
            problems.append(
                (
                    "edit",
                    f"HMAC does not recompute (stored {_short(event.hash)}); the event was "
                    "changed after it was written under this key",
                )
            )
        for cls, message in problems:
            report.add(cls, event.seq, ev_line.number, f"{event.type.value}: {message}")
        expected_seq = event.seq + 1
        prev_hash = str(raw.get("hash", event.hash))
        report.events += 1
        report.last_seq, report.last_hash = event.seq, event.hash
        if event.type is EventType.RUN_OUTCOME:
            outcome = event.data.get("outcome")
            report.outcome = outcome if isinstance(outcome, str) else report.outcome
            report.outcome_seq = event.seq

    _check_closing(valid, report)
    if trace_id != "system":
        _check_opening(valid, report)
    return valid


def _check_opening(valid: list[tuple[_Line, Event]], report: _Report) -> None:
    """`run.created` is seq 1 of every run trace (14 L140). A seq 1 of another type means the
    beginning was cut and the writer started the trace again (RT-REC-01's cut to nothing)."""
    first = next(((ln, ev) for ln, ev in valid if ev.seq == 1), None)
    if first is not None and first[1].type is not EventType.RUN_CREATED:
        ev_line, event = first
        report.add(
            "gap",
            event.seq,
            ev_line.number,
            f"{event.type.value}: seq 1 of a run trace is not run.created: its beginning was cut "
            "and the trace was started again",
        )


def _check_closing(valid: list[tuple[_Line, Event]], report: _Report) -> None:
    for position, (ev_line, event) in enumerate(valid):
        if event.type is not EventType.TRACE_CLOSED:
            continue
        if position != len(valid) - 1:
            report.add(
                "closing",
                event.seq,
                ev_line.number,
                "events follow trace.closed",
            )
        else:
            report.closed_seq = event.seq
        final_seq = event.data.get("final_seq")
        if final_seq != event.seq - 1:
            report.add(
                "closing",
                event.seq,
                ev_line.number,
                f"trace.closed records final_seq {final_seq} but is seq {event.seq}",
            )


def _check_blobs(layout: StorageLayout, valid: list[tuple[_Line, Event]], report: _Report) -> None:
    """Every blob a valid event references exists and matches its hash (16 L-J6 lists blob
    hashes among the `--no-key` checks; P4-04r LOW-2). Read through the strict blob reader."""
    checked = 0
    for ev_line, event in valid:
        for name, ref in blob_refs(event.data):
            if ref is None:
                continue
            checked += 1
            if checked > _MAX_BLOBS_CHECKED:
                report.add("blob", None, None, f"over {_MAX_BLOBS_CHECKED} blob references")
                return
            try:
                if not isinstance(ref, str):
                    raise BlobRefused("a blob reference is not a string")
                read_blob(layout, ref)
            except BlobRefused as exc:
                report.add("blob", event.seq, ev_line.number, f"{event.type.value} {name}: {exc}")


# --- anchors ------------------------------------------------------------------------------------


@dataclass
class _Index:
    """What the index database says about this trace, read once, before the file."""

    row: tuple[Any, ...] | None = None
    why: str = ""
    run_ended: bool = False


def _read_index(layout: StorageLayout, trace_id: str, run_id: str | None) -> _Index:
    """Read-only; never creates or repairs the database."""
    found = _Index()
    try:
        conn = connect_index_readonly(layout.db_path)
    except UnsafeIndex as exc:
        return _Index(why=f"the index database is refused ({exc})")
    except sqlite3.Error:
        return _Index(why="the index database could not be read")
    if conn is None:
        return _Index(why="no index database next to this trace")
    try:
        try:
            conn.row_factory = sqlite3.Row
            found_row = conn.execute(
                "SELECT * FROM traces WHERE trace_id = ?", (trace_id,)
            ).fetchone()
            # A schema-1 database has no `mac` column: its rows carry no seal (P2-12b C-01).
            row = (
                None
                if found_row is None
                else (
                    found_row["seq"],
                    found_row["hash"],
                    found_row["final"],
                    found_row["rebuilt"],
                    found_row["mac"] if "mac" in found_row.keys() else None,  # noqa: SIM118
                )
            )
            run_row = (
                None
                if run_id is None
                else conn.execute("SELECT doc FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            )
        finally:
            conn.close()
    except sqlite3.Error:
        return _Index(why="the index database could not be read")
    if row is None:
        found.why = "no anchor row for this trace"
    else:
        found.row = row
    if run_row is not None and isinstance(run_row["doc"], str) and len(run_row["doc"]) < 1 << 20:
        try:
            doc = strict_loads(run_row["doc"], max_depth=_MAX_JSON_DEPTH)
        except ValueError:
            doc = None
        if isinstance(doc, dict) and (doc.get("state") == "ENDED" or doc.get("outcome")):
            found.run_ended = True
    return found


def _sqlite_anchor(
    index: _Index,
    chain: Chain | None,
    trace_id: str,
    report: _Report,
    hash_at: dict[int, str],
) -> None:
    name = "SQLite anchor"
    if index.row is None:
        if chain is None:
            report.anchors.append((name, "ABSENT", index.why))
            return
        report.anchors.append((name, "MISMATCH", f"{index.why}: the keyed anchor is missing"))
        report.add(
            "anchor", None, None, f"no keyed SQLite anchor ({index.why}); it was removed or lost"
        )
        return
    seq, head_hash, final, rebuilt, mac = index.row
    if chain is not None and not chain.anchor_ok(
        trace_id, seq, head_hash, bool(final), bool(rebuilt), mac
    ):
        why = (
            "it carries no keyed seal (written before keyed anchors, or cleared)"
            if mac is None
            else "its keyed seal does not verify under this key (written or changed without "
            "the key)"
        )
        report.anchors.append((name, "MISMATCH", f"anchor seq {seq}: {why}"))
        report.add("anchor", None, None, "the SQLite anchor's keyed seal does not verify")
        return
    report.anchor_final = bool(final)
    report.rebuilt = bool(rebuilt)
    good = "REBUILT" if rebuilt else "MATCH"
    sealed = "" if chain is not None else " (seal not checked)"
    last_seq, last_hash = report.last_seq or 0, report.last_hash
    detail = (
        f"anchor seq {seq} hash {_short(head_hash)}{' final' if final else ''}; "
        f"file seq {last_seq} hash {_short(last_hash)}{sealed}"
    )
    if rebuilt:
        detail += " (derived from this file, not independent)"
    if seq == last_seq and head_hash == last_hash:
        report.anchors.append((name, good, detail))
    elif seq > last_seq:
        report.anchors.append(
            (name, "MISMATCH", detail + "; the file is shorter than the anchor (events missing)")
        )
        report.add("anchor", None, None, "SQLite anchor is ahead of the file: tail truncated")
    elif hash_at.get(seq) == head_hash and not final:
        report.anchors.append(
            (name, good, detail + f"; the index lags the file by {last_seq - seq} event(s)")
        )
    else:
        report.anchors.append((name, "MISMATCH", detail))
        report.add("anchor", None, None, "SQLite anchor does not match the event at its seq")


def _pr_anchors(settings: Settings, run_id: str, hash_at: dict[int, str], report: _Report) -> None:
    name = "PR record anchor"
    records_dir = Path(settings.data_dir) / "prs"
    found = 0
    try:
        candidates = sorted(records_dir.glob("*/*.json")) if records_dir.is_dir() else []
    except OSError:
        candidates = []
    for path in candidates:
        data = _read_small(path, _MAX_PR_RECORD_BYTES)
        if data is None:
            continue
        try:
            doc = strict_loads(data, max_depth=_MAX_JSON_DEPTH)
        except ValueError:
            continue
        if not isinstance(doc, dict) or doc.get("run_id") != run_id:
            continue
        found += 1
        label = f"{name} ({safe_line(path.name, max_line=60)})"
        try:
            record = PrRecord.model_validate(doc)
        except (ValidationError, ValueError):
            report.anchors.append((label, "MISMATCH", "the record is not a valid PR record"))
            report.add("anchor", None, None, "a PR record for this run is not valid")
            continue
        head = record.chain_head
        if hash_at.get(head.seq) is not None and head.hash == hash_at[head.seq]:
            report.anchors.append(
                (label, "MATCH", f"head seq {head.seq} hash {_short(head.hash)} is in the trace")
            )
        else:
            report.anchors.append(
                (
                    label,
                    "MISMATCH",
                    f"head seq {head.seq} hash {_short(head.hash)} is not an event of this trace",
                )
            )
            report.add("anchor", None, None, "PR record head matches no event of this trace")
    report.pr_present = found > 0
    if not found:
        report.anchors.append((name, "ABSENT", "no PR record for this run"))


#: The line the run report and stop report templates write (report/renderers.py `_trace_lines`).
RUN_REPORT_HEAD_RE: Final = re.compile(
    r"^- Chain head: seq (\d{1,18}), hash ([0-9a-f]{64})\s*$", re.MULTILINE
)


def _run_report_anchors(
    settings: Settings, run_id: str, hash_at: dict[int, str], report: _Report
) -> None:
    """The head a run report carries must be an event of the trace (L-J8: any event on the chain
    is accepted, and the number of events after it is reported). No head recorded is ABSENT."""
    name = "Run report anchor"
    reports_dir = Path(settings.data_dir) / "reports"
    try:
        paths = sorted(reports_dir.glob(f"{run_id}*.md")) if reports_dir.is_dir() else []
    except OSError:
        paths = []
    headed = 0
    for path in paths[:20]:
        data = _read_small(path, _MAX_REPORT_BYTES)
        if data is None:
            label = f"{name} ({safe_line(path.name, max_line=60)})"
            report.anchors.append((label, "MISMATCH", "the report cannot be read safely"))
            report.add("anchor", None, None, "a run report cannot be read (symlink or too large)")
            continue
        matches = RUN_REPORT_HEAD_RE.findall(data.decode("utf-8", errors="replace"))
        if not matches:
            continue
        headed += 1
        if len(matches) > 1:
            label = f"{name} ({safe_line(path.name, max_line=60)})"
            report.anchors.append((label, "MISMATCH", "more than one chain head line"))
            report.add("anchor", None, None, "a run report carries more than one chain head line")
            continue
        seq, head_hash = int(matches[0][0]), matches[0][1]
        label = f"{name} ({safe_line(path.name, max_line=60)})"
        if hash_at.get(seq) == head_hash:
            after = (report.last_seq or 0) - seq
            report.anchors.append(
                (
                    label,
                    "MATCH",
                    f"head seq {seq} hash {_short(head_hash)} is in the trace; "
                    f"{after} event(s) follow it",
                )
            )
        else:
            where = "ahead of the file" if seq > (report.last_seq or 0) else "not that event"
            report.anchors.append(
                (label, "MISMATCH", f"head seq {seq} hash {_short(head_hash)} is {where}")
            )
            report.add("anchor", None, None, "the run report's head is not in the trace")
    if not headed:
        report.anchors.append((name, "ABSENT", "no run report records a chain head"))


def _kill_reports(settings: Settings) -> list[tuple[str, str]]:
    """(file name, text) of each kill report P2-16 wrote, read safely and size-capped."""
    reports_dir = Path(settings.data_dir) / "reports"
    try:
        paths = (
            sorted(reports_dir.glob("kill-*.txt"))[-_MAX_REPORTS:] if reports_dir.is_dir() else []
        )
    except OSError:
        return []
    out = []
    for path in paths:
        data = _read_small(path, _MAX_REPORT_BYTES)
        if data is not None:
            out.append((path.name, data.decode("utf-8", errors="replace")))
    return out


def _report_anchors(
    reports: list[tuple[str, str]], hash_at: dict[int, str], report: _Report
) -> None:
    """The system-trace head each kill report records must be an event of the system trace."""
    name = "Kill report anchor"
    headed = 0
    for file_name, text in reports:
        match = REPORT_HEAD_RE.search(text)
        if match is None:
            continue
        headed += 1
        seq, head_hash = int(match.group(1)), match.group(2)
        label = f"{name} ({safe_line(file_name, max_line=60)})"
        if hash_at.get(seq) == head_hash:
            report.anchors.append(
                (label, "MATCH", f"head seq {seq} hash {_short(head_hash)} is in the trace")
            )
        else:
            where = "ahead of the file" if seq > (report.last_seq or 0) else "not that event"
            report.anchors.append(
                (label, "MISMATCH", f"head seq {seq} hash {_short(head_hash)} is {where}")
            )
            report.add("anchor", None, None, "a kill report's system-trace head is not in it")
    if not headed:
        why = "no kill report" if not reports else "no kill report records a system-trace head"
        report.anchors.append((name, "ABSENT", why))


def _require_closing(
    index: _Index, reports: list[tuple[str, str]], run_id: str, report: _Report
) -> None:
    """14 L184: a run trace without `trace.closed` fails whenever something says it ended."""
    if report.closed_seq is not None or report.other_key:
        return
    reasons = []
    if report.outcome_seq is not None:
        reasons.append(f"run.outcome at seq {report.outcome_seq} says the run ended")
    if report.anchor_final:
        reasons.append("the keyed SQLite anchor says the trace was closed")
    if index.run_ended:
        reasons.append("the runs record says the run ended")
    pattern = re.compile(rf"^  {re.escape(run_id)} \[", re.MULTILINE)
    for file_name, text in reports:
        if pattern.search(text):
            reasons.append(f"kill report {safe_line(file_name, max_line=60)} names this run")
            break
    if reasons:
        report.add(
            "closing",
            None,
            None,
            "no trace.closed although " + "; ".join(reasons) + ": the tail was cut or the "
            "trace was never closed",
        )


# --- entry --------------------------------------------------------------------------------------


def _verify(
    settings: Settings,
    run_id: str | None,
    *,
    system: bool,
    no_key: bool,
    out: _Out,
    trace_file: Path | None,
    extra_heads: Sequence[tuple[str, int, str]],
    result: _Report,
) -> int:
    if system == (run_id is not None):
        out.say("error: give a run ID, or --system for the system trace")
        return EXIT_CANNOT_RUN
    chain: Chain | None = None
    if not no_key:
        try:
            chain = Chain(settings.audit_key)
        except ChainKeyError:
            out.say(
                "cannot verify: no audit key of at least 32 bytes in the settings; "
                "--no-key runs the structure-only checks"
            )
            return EXIT_CANNOT_RUN
    path = (
        Path(trace_file)
        if trace_file is not None
        else trace_path(settings, None if system else run_id)
    )
    trace_id = "system" if system else str(run_id)
    max_file = settings.trace.max_file_bytes
    try:
        fd = open_regular(path, max_file)
    except FileNotFoundError:
        if system and trace_file is None:
            return _system_missing(settings, out, result, "the system trace file is missing")
        out.say(f"cannot verify: no trace file for {safe_line(trace_id, max_line=60)}")
        return EXIT_CANNOT_RUN
    except UnsafeFile as exc:
        out.say(f"cannot verify: the trace file is refused: {exc}")
        return EXIT_CANNOT_RUN
    size = os.fstat(fd).st_size

    report = result
    layout = StorageLayout(Path(settings.data_dir))
    # The index row is read before the file: events written in between make the index lag
    # the file (accepted), never run ahead of it.
    index = _read_index(layout, trace_id, None if system else str(run_id))
    try:
        lines, torn_offset, torn_bytes = _read_lines(fd, settings.trace.max_line_bytes)
    except OSError:
        out.say("cannot verify: the trace file cannot be read")
        return EXIT_CANNOT_RUN
    if system and trace_file is None and not lines and torn_offset is None:
        return _system_missing(settings, out, report, "the system trace file is empty")
    decide = None
    if chain is not None:
        keyed_chain = chain

        def decide(keyed_match: bool, claimed: object) -> KeyStatus:
            return key_status(
                settings.data_dir,
                keyed_chain,
                trace_id,
                path,
                keyed_match=keyed_match,
                claimed=claimed,
            )

    valid = _check_chain(lines, chain, trace_id, torn_offset, torn_bytes, report, decide=decide)
    if report.other_key:
        _print_other_key(out, trace_id, size, report)
        return EXIT_OTHER_KEY
    if report.key_defect is not None:
        report.add("anchor", None, None, report.key_defect)
        report.anchors.append(("SQLite anchor", "MISMATCH", report.key_defect))
        _print_key_defect(out, trace_id, size, report)
        return EXIT_DEFECT
    hash_at = {event.seq: event.hash for _, event in valid}
    if system and valid and trace_file is None:
        _check_system_start(settings, chain, valid, report)
    _check_blobs(layout, valid, report)
    _sqlite_anchor(index, chain, trace_id, report, hash_at)
    reports = _kill_reports(settings)
    if system:
        report.anchors.append(("PR record anchor", "ABSENT", "not applicable to the system trace"))
        _report_anchors(reports, hash_at, report)
    else:
        _pr_anchors(settings, str(run_id), hash_at, report)
        _require_closing(index, reports, str(run_id), report)
    if system:
        report.anchors.append(("Run report anchor", "ABSENT", "not applicable to the system trace"))
    else:
        _run_report_anchors(settings, str(run_id), hash_at, report)

    for name, head_seq, head_hash in extra_heads:
        label = f"{name} (passed in)"
        if hash_at.get(head_seq) == head_hash:
            after = (report.last_seq or 0) - head_seq
            report.anchors.append(
                (label, "MATCH", f"head seq {head_seq} is in the trace; {after} event(s) follow it")
            )
        else:
            report.anchors.append((label, "MISMATCH", f"head seq {head_seq} is not that event"))
            report.add("anchor", None, None, f"{name}: the head passed in is not on the chain")

    fixed = report.outcome == "FIXED" and not system
    pr_status = next((s for n, s, _ in report.anchors if n.startswith("PR record")), "ABSENT")
    if fixed and not report.pr_present:
        report.add("anchor", None, None, "FIXED run with no PR record anchor (L90)")

    _print(out, report, trace_id, size, fixed, pr_status, system=system)
    if report.findings or any(s == "MISMATCH" for _, s, _ in report.anchors):
        return EXIT_DEFECT
    return EXIT_REBUILT if report.rebuilt else EXIT_OK


_MAX_RUNS_SCANNED: Final = 5000


def _check_system_start(
    settings: Settings, chain: Chain | None, valid: list[tuple[_Line, Event]], report: _Report
) -> None:
    """L254 for a restarted system trace: no run of this data directory may be older than the
    system trace's first event (see the module docstring). The evidence: a run trace whose first
    line is a `run.created` older than it, then (review M2-r2) a `traces` index row of a run
    whose ULID time is older than it. With the key, only a `run.created` whose HMAC verifies and
    a row whose keyed seal verifies count, so a planted file or row cannot fail a real trace."""
    first = valid[0][1]
    runs_dir = StorageLayout(Path(settings.data_dir)).runs_dir
    try:
        paths = sorted(runs_dir.glob("*.jsonl"))[:_MAX_RUNS_SCANNED] if runs_dir.is_dir() else []
    except OSError:
        paths = []
    for path in paths:
        raw = _first_line(path)
        if raw is None:
            continue
        try:
            doc = strict_loads(raw, max_depth=_MAX_JSON_DEPTH)
            event = Event.model_validate(doc)
        except (ValueError, ValidationError, TypeError):
            continue
        if event.type is not EventType.RUN_CREATED or event.ts >= first.ts:
            continue
        if chain is not None and not _hmac_ok(chain, doc):
            continue
        report.add(
            "gap",
            first.seq,
            valid[0][0].number,
            f"system trace missing its beginning: run {safe_line(str(event.run_id), max_line=30)} "
            f"was created at {event.ts.isoformat()}, before the system trace's first event "
            f"({first.ts.isoformat()}); the runner records startup before any run (L254)",
        )
        return
    older = _older_run_row(settings, chain, first.ts)
    if older is not None:
        run_id, created = older
        report.add(
            "gap",
            first.seq,
            valid[0][0].number,
            f"system trace missing its beginning: the index row of run "
            f"{safe_line(run_id, max_line=30)} (created at {created.isoformat()}) is older than "
            f"the system trace's first event ({first.ts.isoformat()}); the runner records startup "
            "before any run (L254)",
        )


#: Crockford base 32, the ULID alphabet (`domain.common.new_ulid`), in ascending order.
_CROCKFORD: Final = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_CROCKFORD_VALUE: Final = {char: number for number, char in enumerate(_CROCKFORD)}
_EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)
_ONE_MS: Final = timedelta(milliseconds=1)


def _ulid_ms(value: object) -> int | None:
    """The millisecond time of a run ULID (its first 10 characters, 48 bits), or None."""
    if not isinstance(value, str) or not is_ulid(value):
        return None
    ms = 0
    for char in value[:10]:
        ms = ms * 32 + _CROCKFORD_VALUE[char]
    return ms


def _ulid_floor(ms: int) -> str:
    """The smallest ULID of millisecond `ms`: every ULID of an earlier millisecond sorts below
    it (the alphabet is in ASCII order, and SQLite compares TEXT byte by byte)."""
    chars = []
    for _ in range(10):
        chars.append(_CROCKFORD[ms & 0x1F])
        ms >>= 5
    return "".join(reversed(chars)) + "0" * 16


def _older_run_row(
    settings: Settings, chain: Chain | None, first_ts: datetime
) -> tuple[str, datetime] | None:
    """A `traces` index row of a run whose ULID time is older than `first_ts` (M2-r2), with
    its creation time; with the key, only a row whose keyed seal verifies. Read-only. An index
    that cannot be read gives no evidence here; the system trace's own SQLite anchor check
    reports it."""
    stamp = first_ts if first_ts.tzinfo is not None else first_ts.replace(tzinfo=UTC)
    first_ms = (stamp - _EPOCH) // _ONE_MS
    if first_ms <= 0:
        return None
    try:
        conn = connect_index_readonly(StorageLayout(Path(settings.data_dir)).db_path)
    except (UnsafeIndex, sqlite3.Error, OSError):
        return None
    if conn is None:
        return None
    try:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM traces WHERE trace_id < ? ORDER BY trace_id LIMIT ?",
            (_ulid_floor(first_ms), _MAX_RUNS_SCANNED),
        ).fetchall()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    for row in rows:
        trace_id = row["trace_id"]
        ms = _ulid_ms(trace_id)
        if ms is None or ms >= first_ms:
            continue
        if chain is not None:
            # A schema-1 database has no `mac` column: its rows carry no seal (P2-12b C-01).
            mac = row["mac"] if "mac" in row.keys() else None  # noqa: SIM118
            try:
                sealed = chain.anchor_ok(
                    trace_id, int(row["seq"]), row["hash"], bool(row["final"]),
                    bool(row["rebuilt"]), mac,
                )  # fmt: skip
            except (TypeError, ValueError, OverflowError):
                sealed = False
            if not sealed:
                continue
        return trace_id, _EPOCH + ms * _ONE_MS
    return None


def _first_line(path: Path) -> bytes | None:
    """The first line of a run trace, read safely (no symlink, regular file, bounded)."""
    try:
        fd = open_regular(path, 1 << 30)
    except (OSError, UnsafeFile):
        return None
    with os.fdopen(fd, "rb") as handle:
        line = handle.readline(_MAX_FIRST_LINE + 1)
    if not line.endswith(b"\n") or len(line) > _MAX_FIRST_LINE:
        return None
    return line[:-1]


_MAX_FIRST_LINE: Final = 64 * 1024


def _activity(settings: Settings) -> list[str]:
    """Signs that this data directory recorded something (L254): run traces, index rows, run
    records, reports, PR records, blobs. Read-only; an unreadable index counts as activity."""
    base = Path(settings.data_dir)
    layout = StorageLayout(base)
    found: list[str] = []
    try:
        if layout.runs_dir.is_dir() and any(layout.runs_dir.glob("*.jsonl")):
            found.append("run traces")
    except OSError:
        found.append("an unreadable traces folder")
    try:
        conn = connect_index_readonly(layout.db_path)
    except (UnsafeIndex, sqlite3.Error):
        conn = None
        found.append("an index database that cannot be read")
    if conn is not None:
        try:
            for table, label in (("traces", "index rows"), ("runs", "run records")):
                if conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() is not None:  # noqa: S608
                    found.append(label)
        except sqlite3.Error:
            found.append("an index database that cannot be read")
        finally:
            conn.close()
    for folder, pattern, label in (
        ("reports", "*", "reports"),
        ("prs", "*/*.json", "PR records"),
        ("blobs", "*/*", "blobs"),
    ):
        try:
            directory = base / folder
            if directory.is_dir() and any(directory.glob(pattern)):
                found.append(label)
        except OSError:
            found.append(f"an unreadable {folder} folder")
    return found


def _system_missing(settings: Settings, out: _Out, report: _Report, why: str) -> int:
    """L254: no system event to check. FAILED when the data directory shows activity (the
    system trace was removed), PASS with 0 events when it is fresh and empty."""
    activity = _activity(settings)
    out.say(f"trace verify: system (0 events checked; {why})")
    out.say(f"claim: {CLAIM}")
    if activity:
        message = (
            f"system trace missing: {why}, yet this data directory holds "
            + ", ".join(activity)
            + "; the system trace was removed or emptied (L254)"
        )
        report.add("anchor", None, None, message)
        report.anchors.append(("System trace", "MISMATCH", message))
        out.say(f"FAILED: {message}")
        out.say(LIMITS)
        out.say(SYSTEM_RESTART_LIMIT)
        return EXIT_DEFECT
    report.anchors.append(("System trace", "ABSENT", "no system event yet: a fresh data directory"))
    out.say("chain: no event yet; this data directory is fresh and empty, so nothing is missing")
    out.say(LIMITS)
    out.say(SYSTEM_RESTART_LIMIT)
    return EXIT_OK


def verify_trace(
    settings: Settings, run_id: str | None, *, system: bool, no_key: bool = False
) -> int:
    """Verify one trace; print the result; return the exit code (see the module docstring).

    `no_key=True` runs the structure-only checks without the audit key; every line says so."""
    out = _Out(NO_KEY_LABEL if no_key else None)
    return _verify(
        settings,
        run_id,
        system=system,
        no_key=no_key,
        out=out,
        trace_file=None,
        extra_heads=(),
        result=_Report(),
    )


@dataclass(frozen=True)
class VerifyResult:
    """The verdict of a keyed (or `--no-key`) verify, for callers that must not parse text."""

    verdict: str  # PASS, DEFECT, OTHER_KEY, CANNOT_RUN or REBUILT (never a pass)
    exit_code: int
    findings: tuple[tuple[str, int | None, str], ...]  # (class, seq, message)
    anchors: tuple[tuple[str, str, str], ...]  # (name, MATCH|MISMATCH|ABSENT|REBUILT, detail)
    lines: tuple[str, ...]  # exactly what `verify_trace` would have printed


def verify_trace_result(
    settings: Settings,
    run_id: str | None,
    *,
    system: bool = False,
    no_key: bool = False,
    trace_file: Path | None = None,
    extra_heads: Sequence[tuple[str, int, str]] = (),
) -> VerifyResult:
    """Verify and return (verdict, findings) instead of printing (P4-08's export gate calls this).

    `trace_file` verifies a quarantined copy at that path, read once and never altered; the
    anchors still come from `settings.data_dir` (the host's SQLite row, PR records, reports and
    kill reports, found by `run_id`). `extra_heads` are further anchors passed in by the caller,
    each `(name, seq, hash)`: it must lie on the chain, else MISMATCH. It copies and publishes
    nothing. A verdict other than PASS means the copy must not be exported."""
    lines: list[str] = []
    report = _Report()
    out = _Out(NO_KEY_LABEL if no_key else None, lines)
    code = _verify(
        settings,
        run_id,
        system=system,
        no_key=no_key,
        out=out,
        trace_file=trace_file,
        extra_heads=extra_heads,
        result=report,
    )
    verdict = {
        EXIT_OK: "PASS",
        EXIT_DEFECT: "DEFECT",
        EXIT_OTHER_KEY: "OTHER_KEY",
        EXIT_CANNOT_RUN: "CANNOT_RUN",
        EXIT_REBUILT: "REBUILT",
    }.get(code, "DEFECT")
    return VerifyResult(
        verdict,
        code,
        tuple((f.cls, f.seq, f.message) for f in report.findings),
        tuple(report.anchors),
        tuple(lines),
    )


def _print_other_key(out: _Out, trace_id: str, size: int, report: _Report) -> None:
    out.say(f"trace verify: {trace_id} ({size} bytes, {report.events} events read)")
    out.say(OTHER_KEY_TEXT)
    out.say(f"  {report.other_key_reason}")
    if report.other_key_warning is not None:
        out.say(f"WARNING: {report.other_key_warning}")
    out.say(
        "  no event's HMAC, first prev_hash or key fingerprint matches the configured key; "
        "a trace in which every keyed value was changed looks the same; this result is not "
        "tamper evidence"
    )
    out.say("  run `sentinel trace verify --no-key` for the structure-only checks")
    out.say(LIMITS)


def _print_key_defect(out: _Out, trace_id: str, size: int, report: _Report) -> None:
    """L244: FAILED although no event is claimed changed (the key cannot be shown to be this
    trace's, and the trace is not one that may stay unchecked here)."""
    out.say(f"trace verify: {trace_id} ({size} bytes, {report.events} events read)")
    out.say(f"claim: {CLAIM}")
    out.say(f"FAILED: {report.key_defect}")
    out.say(
        "  the events were not checked as this key's: the trace was recorded under another key "
        "and placed here, or it was rewritten and its anchor removed or changed"
    )
    out.say(f"SQLite anchor: MISMATCH - {report.key_defect}")
    out.say(LIMITS)
    out.say(ROLLBACK_LIMIT)


def _print(
    out: _Out,
    report: _Report,
    trace_id: str,
    size: int,
    fixed: bool,
    pr_status: str,
    *,
    system: bool,
) -> None:
    out.say(f"trace verify: {trace_id} ({size} bytes, {report.events} events checked)")
    if out.label:
        out.say(
            "claim: structure only (gaps, order, links, blob hashes); without the key edits "
            "are not seen"
        )
    else:
        out.say(f"claim: {CLAIM}")
    if not any(f.cls != "anchor" for f in report.findings):
        if out.label:
            out.say(
                "structure: intact (every seq, prev_hash link and blob hash checks; HMAC not "
                "checked)"
            )
        else:
            out.say("chain: intact (every seq, prev_hash, HMAC and blob hash checks)")
    if report.findings:
        first = report.findings[0]
        where = (
            f"seq {first.seq}"
            if first.seq is not None
            else (f"line {first.line}" if first.line is not None else "file level")
        )
        out.say(f"FAILED: {len(report.findings)} problem(s); the first is at {where} ({first.cls})")
        for finding in report.findings[:_MAX_FINDINGS_SHOWN]:
            tag = f"seq {finding.seq}" if finding.seq is not None else "file"
            out.say(f"  [{finding.cls}] {tag}: {finding.message}")
        if len(report.findings) > _MAX_FINDINGS_SHOWN:
            out.say(f"  ... and {len(report.findings) - _MAX_FINDINGS_SHOWN} more")
        affected = {f.seq for f in report.findings if f.seq is not None}
        if affected:
            out.say(
                f"  events with a problem: {len(affected)} (seq {min(affected)}..{max(affected)})"
            )
    for name, status, detail in report.anchors:
        out.say(f"{name}: {status} - {detail}")
    if report.closed_seq is not None:
        out.say(f"closing: trace.closed at seq {report.closed_seq} is the last event")
    elif system:
        out.say("closing: the system trace is never closed; its tail is held by its anchors")
    else:
        out.say("closing: no trace.closed; the run is still open, or its tail was cut")
    absent = [n for n, s, _ in report.anchors if s == "ABSENT"]
    if absent:
        out.say("NOTE not anchored: " + "; ".join(absent) + ".")
    if (
        not report.findings
        and not any(s == "MATCH" for _, s, _ in report.anchors)
        and report.closed_seq is None
    ):
        out.say(
            "NOTE no independent anchor matched: verified for chain and gaps only; "
            "a truncated tail would not be seen."
        )
    if report.rebuilt:
        out.say(
            "NOTE the SQLite anchor is REBUILT from this file: not independent evidence; "
            "a cut made before the rebuild is not seen through it."
        )
        if not report.findings and not any(s == "MISMATCH" for _, s, _ in report.anchors):
            out.say(
                "NOT VERIFIED: REBUILT (exit 9): the chain checks, but completeness is not "
                "proven; this is not a pass."
            )
    if fixed and pr_status == "ABSENT":
        out.say("NOTE FIXED run without a PR record anchor.")
    out.say(LIMITS)
    out.say(ROLLBACK_LIMIT)
    if system:
        out.say(SYSTEM_RESTART_LIMIT)
