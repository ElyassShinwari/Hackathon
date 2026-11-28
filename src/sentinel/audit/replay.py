# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`sentinel replay <trace>`: show a recorded trace, labelled, with no ability to act (P2-18;
05 §1 rule 3; 13 §2 L48; 14 L81, L88, L89; REG J-13, T-21, T-24; 05 §5a REPLAY-01).

Render only. This module imports no tool, sandbox, forge, LLM, orchestrator, policy or kill
switch module, opens no network connection, starts no process and writes nothing: not an
event, not a file, not a SQLite row. It reads one local JSONL file (no symlink, regular file,
size and line caps) and validates it completely before it renders anything; a bad trace is
rejected whole, with the line and the rule.

Every output starts and ends with the REPLAY banner, and the banner repeats every
`SECTION_EVENTS` (20) events, the lead's reading of "a REPLAY label on every screen" (03 §12), so
a pipe or a paged view never loses it. The header and the footer both show
the provenance (SCRIPTED, LIVE, or `PROVENANCE UNKNOWN`) and the chain status (VERIFIED, FAILED,
or `CHAIN NOT CHECKED` when no audit key is configured or the trace is from another key).

Exit codes: 0 the trace was rendered and its chain is not FAILED; 1 it was rendered and the chain
FAILED, or it was rendered up to a torn line (a defect, marked TORN LINE at byte N); 2 it was rejected or could not be read (nothing was rendered).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from pydantic import ValidationError

from sentinel.audit.chain import Chain, ChainKeyError
from sentinel.audit.keyproof import key_vouched_by_index
from sentinel.audit.render import render_event, safe_line
from sentinel.audit.safeio import UnsafeFile, open_regular, strict_loads
from sentinel.domain.events import Event, EventScope, EventType

if TYPE_CHECKING:
    from sentinel.config import Settings

__all__ = ["replay_trace"]

EXIT_OK: Final = 0
EXIT_CHAIN_FAILED: Final = 1
EXIT_REJECTED: Final = 2

BANNER: Final = "=== REPLAY of a recorded trace: no action is being taken ==="
SCRIPTED_TEXT: Final = "SCRIPTED (offline test model): not a live result"
UNKNOWN_TEXT: Final = "PROVENANCE UNKNOWN: not marked live or scripted"
LIVE_TEXT: Final = "LIVE (recorded from a live run)"
NOT_CHECKED: Final = "CHAIN NOT CHECKED"
OTHER_KEY_TEXT: Final = "written under another key: HMAC not checkable here"

#: Output limits. Config keys `replay.max_events` and `replay.max_event_lines` are requested.
MAX_EVENTS: Final = 2000
MAX_LINES_PER_EVENT: Final = 60
#: A banner every 20 events: the lead's reading of "every screen" (03 §12; P2-12b C-06).
SECTION_EVENTS: Final = 20
MAX_JSON_DEPTH: Final = 32
_LINE_WIDTH: Final = 300


class _Rejected(Exception):
    """The trace is not acceptable; the message names the line and the rule."""


def _say(text: str) -> None:
    print(safe_line(text, max_line=_LINE_WIDTH))


def _reject(path_name: str, reason: str) -> int:
    _say(BANNER)
    _say(f"REJECTED: {safe_line(path_name, max_line=80)}: {reason}")
    _say("nothing was rendered; a replay never repairs or partially shows a trace")
    _say(BANNER)
    return EXIT_REJECTED


# --- reading ------------------------------------------------------------------------------------


def _open_trace(path: Path, max_file_bytes: int) -> int:
    """No symlink, regular file only, size cap; a FIFO cannot block the open (`safeio`)."""
    try:
        return open_regular(path, max_file_bytes)
    except FileNotFoundError:
        raise _Rejected("no such file") from None
    except UnsafeFile as exc:
        raise _Rejected(str(exc)) from None


@dataclass
class _Trace:
    events: list[Event]
    raws: list[dict[str, Any]]
    #: Byte offset of a torn line (14 L183; 16 L-I24): the final unterminated tail, or a line that
    #: the next `trace.torn_tail` marker names. Nothing from it on is rendered (L-J19).
    torn_offset: int | None = None


def _parse_line(number: int, raw: bytes) -> tuple[Event, dict[str, Any]]:
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        raise _Rejected(f"line {number}: invalid UTF-8") from None
    text = text.rstrip("\r\n")
    if not text.strip():
        raise _Rejected(f"line {number}: empty line")
    try:
        # Bounded: duplicate keys, NaN, Infinity, 1e999, over-long integers and deep nesting
        # are refused here, so nothing later can crash on them (C-04).
        doc = strict_loads(text, max_depth=MAX_JSON_DEPTH)
    except json.JSONDecodeError as exc:
        raise _Rejected(f"line {number}: not valid JSON ({exc.msg})") from None
    except ValueError as exc:
        raise _Rejected(f"line {number}: JSON rule broken ({str(exc)[:120]})") from None
    if not isinstance(doc, dict):
        raise _Rejected(f"line {number}: not a JSON object")
    try:
        return Event.model_validate(doc), doc
    except ValidationError as exc:
        where = ".".join(str(p) for p in exc.errors()[0]["loc"]) or "event"
        raise _Rejected(
            f"line {number}: not a valid event ({exc.error_count()} error(s), first at {where})"
        ) from None


def _read_trace(path: Path, max_file_bytes: int, max_line_bytes: int) -> _Trace:
    fd = _open_trace(path, max_file_bytes)
    events: list[Event] = []
    raws: list[dict[str, Any]] = []
    torn_offset: int | None = None
    with os.fdopen(fd, "rb") as handle:
        number = 0
        offset = 0
        while True:
            raw = handle.readline(max_line_bytes + 1)
            if not raw:
                break
            number += 1
            if len(raw) > max_line_bytes:
                raise _Rejected(f"line {number}: longer than the {max_line_bytes} byte cap")
            if not raw.endswith(b"\n"):
                if not events:
                    raise _Rejected(f"line {number}: torn last line (no newline)")
                torn_offset = offset  # the final unterminated tail: render up to it
                break
            try:
                event, doc = _parse_line(number, raw)
            except _Rejected:
                # A malformed line is accepted only when the next line is the trace.torn_tail
                # marker that names it (the writer's restart record, L-I24).
                if not events or not _marker_names(handle.readline(max_line_bytes + 1), number):
                    raise
                torn_offset = offset
                break
            events.append(event)
            raws.append(doc)
            offset += len(raw)
    if not events:
        raise _Rejected("the trace is empty")
    _check_structure(events)
    return _Trace(events, raws, torn_offset)


def _marker_names(raw: bytes, torn_line: int) -> bool:
    try:
        event, _ = _parse_line(torn_line + 1, raw)
    except _Rejected:
        return False
    return (
        event.type is EventType.TRACE_TORN_TAIL and event.data.get("torn_line_number") == torn_line
    )


def _check_structure(events: list[Event]) -> None:
    first = events[0]
    scope = first.scope
    for number, event in enumerate(events, start=1):
        if event.seq != number:
            raise _Rejected(f"line {number}: seq {event.seq} where {number} is expected (gap)")
        if event.scope is not scope:
            raise _Rejected(f"line {number}: run and system events are mixed")
        if event.run_id != first.run_id:
            raise _Rejected(f"line {number}: a different run_id from line 1")
    if scope is EventScope.RUN and first.type is not EventType.RUN_CREATED:
        raise _Rejected("line 1: a run trace starts with run.created")


# --- status lines -------------------------------------------------------------------------------


def _provenance(first: Event) -> str:
    if first.type is EventType.RUN_CREATED:
        value = first.data.get("provenance")
        if value == "scripted":
            return SCRIPTED_TEXT
        if value == "live":
            return LIVE_TEXT
    return UNKNOWN_TEXT


def _links_ok(trace: _Trace) -> str | None:
    """The structure check that needs no key: seq follows, each prev_hash is the hash before it.
    Returns the first problem, or None."""
    prev: str | None = None
    for index, event in enumerate(trace.events):
        if event.seq != trace.events[0].seq + index:
            return f"seq does not follow at seq {event.seq}"
        if prev is not None and event.prev_hash != prev:
            return f"prev_hash does not follow at seq {event.seq}"
        prev = event.hash
    return None


def _chain_status(settings: Settings, trace: _Trace, *, no_key: bool = False) -> str:
    """VERIFIED / FAILED only when the key is this trace's key. A trace recorded under another
    key is never called FAILED for that reason (P3-11 F2): its structure is checked, its HMAC is
    reported as not checkable here (14 L185)."""
    problem = _links_ok(trace)
    chain: Chain | None = None
    if not no_key:
        try:
            chain = Chain(settings.audit_key)
        except ChainKeyError:
            chain = None
    if problem is not None:
        return f"FAILED ({problem})"
    if chain is None:
        reason = "--no-key" if no_key else "no audit key configured"
        return f"{NOT_CHECKED}: structure intact, HMAC not checked (no key; {reason})"
    first = trace.events[0]
    trace_id = "system" if first.scope is EventScope.SYSTEM else str(first.run_id)
    try:
        hmac_ok = [chain.verify_fields(raw) for raw in trace.raws]
    except (ValueError, TypeError):
        raise _Rejected("a value has no canonical JSON form") from None
    claimed = next(
        (e.data.get("key_fingerprint") for e in trace.events if e.type is EventType.RUN_CREATED),
        None,
    )
    ours = (
        any(hmac_ok)
        or key_vouched_by_index(settings.data_dir, chain, trace_id)
        or first.prev_hash == chain.genesis(trace_id)
        or claimed == chain.fingerprint()
    )
    if not ours:
        return (
            f"{NOT_CHECKED}: structure intact; {OTHER_KEY_TEXT} "
            "(no keyed value of this trace verifies under the configured key, and this data "
            "directory holds no anchor sealed under it; a trace in which every keyed value was "
            "changed looks the same; use --no-key for the structure-only check)"
        )
    for event, ok in zip(trace.events, hmac_ok, strict=True):
        if not ok:
            return f"FAILED (HMAC does not recompute at seq {event.seq})"
    return f"VERIFIED ({len(trace.events)} events)"


# --- entry --------------------------------------------------------------------------------------


def replay_trace(path: Path, settings: Settings, *, no_key: bool = False) -> int:
    """Validate, then render one recorded trace; return the exit code (module docstring)."""
    path = Path(path)
    name = path.name
    try:
        trace = _read_trace(path, settings.trace.max_file_bytes, settings.trace.max_line_bytes)
    except _Rejected as exc:
        return _reject(name, str(exc))
    except OSError:
        return _reject(name, "the file cannot be read")

    provenance = _provenance(trace.events[0])
    try:
        chain = _chain_status(settings, trace, no_key=no_key)
    except _Rejected as exc:
        return _reject(name, str(exc))
    failed = chain.startswith("FAILED")
    total = len(trace.events)
    shown = trace.events[:MAX_EVENTS]
    if trace.torn_offset is not None:
        failed = True
    header = [
        f"trace: {safe_line(name, max_line=80)} ({total} events)",
        f"provenance: {provenance}",
        f"chain: {chain}",
    ]

    _say(BANNER)
    for line in header:
        _say(line)
    for index, event in enumerate(shown):
        if index and index % SECTION_EVENTS == 0:
            _say(BANNER)
        rendered = render_event(event).split("\n")
        for line in rendered[:MAX_LINES_PER_EVENT]:
            print(safe_line(line, max_line=_LINE_WIDTH))
        if len(rendered) > MAX_LINES_PER_EVENT:
            _say(f"    ... truncated: {len(rendered) - MAX_LINES_PER_EVENT} more line(s)")
    if trace.torn_offset is not None:
        _say(
            f"=== TORN LINE at byte {trace.torn_offset}: a crash left it; nothing from it on is shown ==="
        )
    if total > len(shown):
        _say(f"... truncated: {total - len(shown)} more event(s) not shown (cap {MAX_EVENTS})")
    _say(f"end of trace ({len(shown)} of {total} events shown)")
    for line in header[1:]:
        _say(line)
    _say(BANNER)
    return EXIT_CHAIN_FAILED if failed else EXIT_OK
