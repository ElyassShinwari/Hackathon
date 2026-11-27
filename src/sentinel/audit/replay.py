# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`sentinel replay <trace>`: show a recorded trace, labelled, with no ability to act (P2-18;
05 §1 rule 3; 13 §2 L48; 14 L81, L88, L89; REG J-13, T-21, T-24; 05 §5a REPLAY-01).

Render only. This module imports no tool, sandbox, forge, LLM, orchestrator, policy or kill
switch module, opens no network connection, starts no process and writes nothing: not an
event, not a file, not a SQLite row. It reads one local JSONL file (no symlink, regular file,
size and line caps) and validates it completely before it renders anything; a bad trace is
rejected whole, with the line and the rule.

Every output starts and ends with the REPLAY banner, and the banner repeats at each section of a
long timeline, so a pipe or a paged view never loses it. The header and the footer both show
the provenance (SCRIPTED, LIVE, or `PROVENANCE UNKNOWN`) and the chain status (VERIFIED, FAILED,
or `CHAIN NOT CHECKED` when no audit key is configured).

Exit codes: 0 the trace was rendered and its chain is not FAILED; 1 it was rendered and the chain
FAILED; 2 it was rejected or could not be read (nothing was rendered).
"""

from __future__ import annotations

import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from pydantic import ValidationError

from sentinel.audit.chain import Chain, ChainKeyError
from sentinel.audit.render import render_event, safe_line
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

#: Output limits. Config keys `replay.max_events` and `replay.max_event_lines` are requested.
MAX_EVENTS: Final = 2000
MAX_LINES_PER_EVENT: Final = 60
SECTION_EVENTS: Final = 50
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
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        raise _Rejected("no such file") from None
    except OSError as exc:
        # ELOOP is a symlink: refused, never followed.
        raise _Rejected(f"the file cannot be opened ({exc.strerror})") from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise _Rejected("not a regular file")
        if info.st_size > max_file_bytes:
            raise _Rejected(f"file is {info.st_size} bytes, over the {max_file_bytes} cap")
    except BaseException:
        os.close(fd)
        raise
    return fd


def _depth_ok(text: str) -> bool:
    """Bracket depth outside strings stays within MAX_JSON_DEPTH (no recursion needed)."""
    depth = 0
    in_string = False
    escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
            if depth > MAX_JSON_DEPTH:
                return False
        elif ch in "]}":
            depth -= 1
    return True


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate key")
        out[key] = value
    return out


def _refuse_constant(_name: str) -> Any:
    raise ValueError("non-finite number")


@dataclass
class _Trace:
    events: list[Event]
    raws: list[dict[str, Any]]


def _parse_line(number: int, raw: bytes) -> tuple[Event, dict[str, Any]]:
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        raise _Rejected(f"line {number}: invalid UTF-8") from None
    text = text.rstrip("\r\n")
    if not text.strip():
        raise _Rejected(f"line {number}: empty line")
    if not _depth_ok(text):
        raise _Rejected(f"line {number}: JSON nested deeper than {MAX_JSON_DEPTH}")
    try:
        doc = json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_refuse_constant)
    except RecursionError:
        raise _Rejected(f"line {number}: JSON nested too deeply") from None
    except json.JSONDecodeError as exc:
        raise _Rejected(f"line {number}: not valid JSON ({exc.msg})") from None
    except ValueError as exc:
        raise _Rejected(f"line {number}: JSON rule broken ({exc})") from None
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
    with os.fdopen(fd, "rb") as handle:
        number = 0
        while True:
            raw = handle.readline(max_line_bytes + 1)
            if not raw:
                break
            number += 1
            if len(raw) > max_line_bytes:
                raise _Rejected(f"line {number}: longer than the {max_line_bytes} byte cap")
            if not raw.endswith(b"\n"):
                raise _Rejected(f"line {number}: torn last line (no newline)")
            event, doc = _parse_line(number, raw)
            events.append(event)
            raws.append(doc)
    if not events:
        raise _Rejected("the trace is empty")
    _check_structure(events)
    return _Trace(events, raws)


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


def _chain_status(settings: Settings, trace: _Trace) -> str:
    try:
        chain = Chain(settings.audit_key)
    except ChainKeyError:
        return NOT_CHECKED
    first = trace.events[0]
    trace_id = "system" if first.scope is EventScope.SYSTEM else str(first.run_id)
    prev = chain.genesis(trace_id)
    for event, raw in zip(trace.events, trace.raws, strict=True):
        if event.prev_hash != prev:
            return f"FAILED (prev_hash does not follow at seq {event.seq})"
        if not chain.verify_fields(raw):
            return f"FAILED (HMAC does not recompute at seq {event.seq})"
        prev = event.hash
    return f"VERIFIED ({len(trace.events)} events)"


# --- entry --------------------------------------------------------------------------------------


def replay_trace(path: Path, settings: Settings) -> int:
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
    chain = _chain_status(settings, trace)
    failed = chain.startswith("FAILED")
    total = len(trace.events)
    shown = trace.events[:MAX_EVENTS]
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
    if total > len(shown):
        _say(f"... truncated: {total - len(shown)} more event(s) not shown (cap {MAX_EVENTS})")
    _say(f"end of trace ({len(shown)} of {total} events shown)")
    for line in header[1:]:
        _say(line)
    _say(BANNER)
    return EXIT_CHAIN_FAILED if failed else EXIT_OK
