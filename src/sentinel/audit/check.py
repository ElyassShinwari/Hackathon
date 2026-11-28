# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`trace check`: completeness findings for one trace (P4-04; 04 §9; 16 L-I24, L-J19).

`verify` asks whether the chain is intact. `check` asks whether the trace is complete enough to
reconstruct what happened. It returns a list of findings (FAIL, WARN, INFO), never a bare pass.
It reads the file and the blobs only: no key, no SQLite, no network, no tool or model call.

Checks: a torn tail is a FAIL with its offset; exactly one `run.outcome`; exactly one
`trace.closed` as the last event of a terminal trace; every `tool.requested` is followed by a
decision and then a result before the next request (or is explained by a kill record); every
`llm.request` is followed by an `llm.response` or `llm.attempt` before the next request; every
ledger entry ends COMMITTED, FAILED, IN_DOUBT or COMPENSATED; every blob hash resolves and
matches its bytes; `budget.update` totals never decrease; heartbeat gaps are listed as INFO.

A killed or interrupted run is legitimately incomplete: a `kill.*` event explains an open call,
request or intent, which is then reported as INFO, not FAIL.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Final

from sentinel.audit.blobs import BlobRefused, read_blob
from sentinel.audit.safeio import UnsafeFile, open_regular
from sentinel.audit.verify import _read_lines
from sentinel.domain.events import Event, EventType
from sentinel.storage.layout import StorageLayout

__all__ = ["Finding", "check_trace"]

_TERMINAL: Final = {"COMMITTED", "FAILED", "IN_DOUBT", "COMPENSATED"}
_KILL_TYPES: Final = {
    EventType.KILL_REQUESTED,
    EventType.KILL_ACKNOWLEDGED,
    EventType.KILL_COMPLETED,
}
_RESULT_TYPES: Final = {EventType.TOOL_FINISHED, EventType.TOOL_FAILED}
_HEARTBEAT_GAP_S: Final = 120


@dataclass(frozen=True)
class Finding:
    level: str  # FAIL, WARN or INFO
    seq: int | None
    message: str


def _usd(value: object) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def check_trace(
    path: Path, layout: StorageLayout, *, max_file_bytes: int, max_line_bytes: int
) -> list[Finding]:
    """Return the findings for one trace file; the blobs are read from `layout`."""
    try:
        fd = open_regular(path, max_file_bytes)
    except (UnsafeFile, OSError):
        return [Finding("FAIL", None, "the trace file cannot be read as a regular file")]
    try:
        lines, torn_offset, _ = _read_lines(fd, max_line_bytes)
    except OSError:
        return [Finding("FAIL", None, "the trace file cannot be read")]
    out: list[Finding] = []
    events: list[Event] = []
    for line in lines:
        if line.event is not None:
            events.append(line.event)
        elif line.defect:
            out.append(Finding("FAIL", None, f"line {line.number}: malformed ({line.defect[:80]})"))
    if torn_offset is not None:
        out.append(Finding("FAIL", None, f"torn last line at byte offset {torn_offset}"))
    if not events:
        return [*out, Finding("FAIL", None, "no readable event")]
    killed = any(e.type in _KILL_TYPES for e in events)
    out += _outcome_and_closing(events)
    out += _calls(events, killed)
    out += _ledger(events, killed)
    out += _blobs(events, layout)
    out += _budget_and_heartbeats(events)
    return out


def _outcome_and_closing(events: list[Event]) -> list[Finding]:
    out: list[Finding] = []
    outcomes = [e for e in events if e.type is EventType.RUN_OUTCOME]
    closed = [e for e in events if e.type is EventType.TRACE_CLOSED]
    if len(outcomes) > 1:
        out.append(Finding("FAIL", outcomes[1].seq, f"{len(outcomes)} run.outcome events"))
    if len(closed) > 1:
        out.append(Finding("FAIL", closed[1].seq, f"{len(closed)} trace.closed events"))
    if closed and events[-1].type is not EventType.TRACE_CLOSED:
        out.append(Finding("FAIL", closed[0].seq, "events follow trace.closed"))
    if outcomes and not closed:
        out.append(Finding("FAIL", outcomes[0].seq, "the run has an outcome but no trace.closed"))
    if closed and not outcomes:
        out.append(Finding("FAIL", closed[0].seq, "trace.closed without a run.outcome"))
    if not outcomes and not closed:
        out.append(Finding("INFO", None, "the run has not ended: no outcome, no trace.closed"))
    return out


def _calls(events: list[Event], killed: bool) -> list[Finding]:
    """Positional pairing: the gate runs one action at a time, so a request's decision and
    result come before the next request."""
    out: list[Finding] = []
    level = "INFO" if killed else "FAIL"
    note = " (explained by a kill record)" if killed else ""
    open_tool: Event | None = None
    saw_decision = False
    open_llm: Event | None = None

    def flush_tool() -> None:
        if open_tool is None:
            return
        if not saw_decision:
            out.append(Finding("FAIL", open_tool.seq, "tool.requested with no policy.decision"))
        else:
            out.append(Finding(level, open_tool.seq, "tool.requested with no result" + note))

    def flush_llm() -> None:
        if open_llm is not None:
            msg = "llm.request with no response or attempt" + note
            out.append(Finding(level, open_llm.seq, msg))

    for event in events:
        if event.type is EventType.TOOL_REQUESTED:
            flush_tool()
            open_tool, saw_decision = event, False
        elif event.type is EventType.POLICY_DECISION and open_tool is not None:
            saw_decision = True
        elif event.type in _RESULT_TYPES and open_tool is not None:
            if not saw_decision:
                out.append(Finding("FAIL", open_tool.seq, "tool result with no policy.decision"))
            open_tool = None
        elif event.type is EventType.LLM_REQUEST:
            flush_llm()
            open_llm = event
        elif event.type in {EventType.LLM_RESPONSE, EventType.LLM_ATTEMPT}:
            open_llm = None
    flush_tool()
    flush_llm()
    return out


def _ledger(events: list[Event], killed: bool) -> list[Finding]:
    status: dict[str, tuple[str, int]] = {}
    for event in events:
        if not event.type.value.startswith("ledger."):
            continue
        entry = event.data.get("entry")
        if not isinstance(entry, dict):
            continue
        status[str(entry.get("idempotency_key"))] = (str(entry.get("status")), event.seq)
    out: list[Finding] = []
    for state, seq in status.values():
        if state not in _TERMINAL:
            level = "INFO" if killed else "FAIL"
            out.append(Finding(level, seq, f"ledger entry still {state} at the end of the trace"))
    return out


def _blobs(events: list[Event], layout: StorageLayout) -> list[Finding]:
    out: list[Finding] = []
    for event in events:
        for name in ("input_blob", "output_blob"):
            ref = event.data.get(name)
            if ref is None:
                if event.type in {EventType.LLM_REQUEST, EventType.LLM_RESPONSE}:
                    out.append(Finding("WARN", event.seq, f"{event.type.value}: no {name}"))
                continue
            try:
                read_blob(layout, ref)
            except BlobRefused as exc:
                out.append(Finding("FAIL", event.seq, f"{event.type.value} {name}: {exc}"))
    return out


def _budget_and_heartbeats(events: list[Event]) -> list[Finding]:
    out: list[Finding] = []
    last: Decimal | None = None
    for event in events:
        if event.type is not EventType.BUDGET_UPDATE:
            continue
        total = _usd(event.data.get("run_settled_usd"))
        if total is None:
            continue
        if last is not None and total < last:
            out.append(Finding("FAIL", event.seq, "budget.update run total decreased"))
        last = total
    beats = [e for e in events if e.type is EventType.HEARTBEAT]
    for earlier, later in zip(beats, beats[1:], strict=False):
        gap = (later.ts - earlier.ts).total_seconds()
        if gap > _HEARTBEAT_GAP_S:
            out.append(Finding("INFO", later.seq, f"heartbeat gap of {gap:.0f} s"))
    return out
