# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`trace check`: completeness findings for one trace (P4-04; 04 §9; 16 L-I24, L-J19).

`verify` asks whether the chain is intact. `check` asks whether the trace is complete enough to
reconstruct what happened. It returns a list of findings (FAIL, WARN, INFO), never a bare pass.
It reads the file and the blobs only: no key, no SQLite, no network, no tool or model call.

Checks: a torn line (unmarked, or named by a `trace.torn_tail` marker) is a FAIL with its byte
offset; every `state.transition` is legal per 03 §4 and starts where the last one ended; every
`evidence.recorded` of V1 to V6 passed before the first `open_pr` ledger entry; exactly one `run.outcome`; exactly one
`trace.closed` as the last event of a terminal trace; every `tool.requested` is followed by a
decision and then a result before the next request (or is explained by a kill record); every
`llm.request` is followed by an `llm.response` or `llm.attempt` before the next request; every
ledger entry ends COMMITTED, FAILED, IN_DOUBT or COMPENSATED; every blob hash resolves and
matches its bytes; `budget.update` totals never decrease; heartbeat gaps are listed as INFO.

A call ends with a `tool.finished`, a `tool.failed`, or a `policy.decision` that is not ALLOW (a
DENY, an ESCALATE, a QUEUE or an ERROR is the terminal record of a call that never ran).

A killed or interrupted run is legitimately incomplete: the run's own CANCELLED or INTERRUPTED
outcome, a `kill.*` event, or a kill report that names the run explains an open call, request or
intent, which is then reported as INFO, not FAIL (KS-I1).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Final

from sentinel.audit.blobs import BlobRefused, read_blob
from sentinel.audit.safeio import UnsafeFile, open_regular
from sentinel.audit.verify import _read_lines
from sentinel.domain.events import Event, EventType
from sentinel.domain.run import RunState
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
_BLOB_KEYS: Final = ("input_blob", "output_blob", "answer_blob", "output_ref")
_HEX64: Final = re.compile(r"[0-9a-f]{64}")
_MAX_REPORT_BYTES: Final = 256 * 1024
_REQUIRED_EVIDENCE: Final = (
    "repro_failed",
    "repro_passed",
    "suite_passed",
    "lint_passed",
    "policy_passed",
    "review_passed",
)
#: 03 section 4: the forward path, the loop back from VERIFYING, and any state to ENDED (a stop, a
#: kill, a fault, a restart). Nothing leaves ENDED. The domain holds no table of its own.
_LEGAL: Final = {
    RunState.QUEUED: {RunState.TRIAGING, RunState.ENDED},
    RunState.TRIAGING: {RunState.REPRODUCING, RunState.ENDED},
    RunState.REPRODUCING: {RunState.FIXING, RunState.ENDED},
    RunState.FIXING: {RunState.VERIFYING, RunState.ENDED},
    RunState.VERIFYING: {RunState.FIXING, RunState.PROPOSING, RunState.ENDED},
    RunState.PROPOSING: {RunState.REPORTING, RunState.ENDED},
    RunState.REPORTING: {RunState.ENDED},
    RunState.ENDED: set(),
}
_BLOB_KEYS: Final = ("input_blob", "output_blob", "answer_blob", "output_ref")
_HEX64: Final = re.compile(r"[0-9a-f]{64}")
_MAX_REPORT_BYTES: Final = 256 * 1024
_REQUIRED_EVIDENCE: Final = (
    "repro_failed",
    "repro_passed",
    "suite_passed",
    "lint_passed",
    "policy_passed",
    "review_passed",
)
#: 03 §4: the forward path, the loop back from VERIFYING, and any state to ENDED (a stop, a
#: kill, a fault, a restart). Nothing leaves ENDED.
_LEGAL: Final = {
    RunState.QUEUED: {RunState.TRIAGING, RunState.ENDED},
    RunState.TRIAGING: {RunState.REPRODUCING, RunState.ENDED},
    RunState.REPRODUCING: {RunState.FIXING, RunState.ENDED},
    RunState.FIXING: {RunState.VERIFYING, RunState.ENDED},
    RunState.VERIFYING: {RunState.FIXING, RunState.PROPOSING, RunState.ENDED},
    RunState.PROPOSING: {RunState.REPORTING, RunState.ENDED},
    RunState.REPORTING: {RunState.ENDED},
    RunState.ENDED: set(),
}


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
    torn_numbers = {
        int(line.event.data["torn_line_number"])
        for line in lines
        if line.event is not None
        and line.event.type is EventType.TRACE_TORN_TAIL
        and isinstance(line.event.data.get("torn_line_number"), int)
    }
    for line in lines:
        if line.event is not None:
            events.append(line.event)
            if line.event.type is EventType.TRACE_TORN_TAIL:
                out.append(
                    Finding(
                        "FAIL", line.event.seq, "trace.torn_tail marker: a crash left a torn line"
                    )
                )
        elif line.number in torn_numbers:
            out.append(
                Finding("FAIL", None, f"torn line {line.number} at byte offset {line.offset}")
            )
        elif line.defect:
            out.append(Finding("FAIL", None, f"line {line.number}: malformed ({line.defect[:80]})"))
    if torn_offset is not None:
        out.append(Finding("FAIL", None, f"torn last line at byte offset {torn_offset}"))
    if not events:
        return [*out, Finding("FAIL", None, "no readable event")]
    explained = _explained(events, layout)
    out += _outcome_and_closing(events)
    out += _transitions(events)
    out += _calls(events, explained)
    out += _ledger(events, explained)
    out += _evidence_before_pr(events)
    out += _blobs(events, layout)
    out += _budget_and_heartbeats(events)
    return out


def _explained(events: list[Event], layout: StorageLayout) -> str | None:
    """Why open calls, requests and intents are legitimate, or None (KS-I1)."""
    for event in events:
        if event.type is EventType.RUN_OUTCOME and event.data.get("outcome") in {
            "CANCELLED",
            "INTERRUPTED",
        }:
            return f"the run's own {event.data['outcome']} outcome"
        if event.type in _KILL_TYPES:
            return "a kill record"
    run_id = events[0].run_id
    reports = Path(layout.data_dir) / "reports"
    if run_id and reports.is_dir():
        pattern = re.compile(rf"^  {re.escape(str(run_id))} \[", re.MULTILINE)
        try:
            candidates = sorted(reports.glob("kill-*.txt"))[-200:]
        except OSError:
            candidates = []
        for path in candidates:
            try:
                fd = open_regular(path, _MAX_REPORT_BYTES)
                with os.fdopen(fd, "rb") as handle:
                    text = handle.read(_MAX_REPORT_BYTES).decode("utf-8", errors="replace")
            except (UnsafeFile, OSError):
                continue
            if pattern.search(text):
                return "a kill report that names the run"
    return None


def _transitions(events: list[Event]) -> list[Finding]:
    out: list[Finding] = []
    current: RunState | None = None
    for event in events:
        if event.type is not EventType.STATE_TRANSITION:
            continue
        try:
            source = RunState(event.data.get("from_state"))
            target = RunState(event.data.get("to_state"))
        except ValueError:
            out.append(Finding("FAIL", event.seq, "state.transition names an unknown state"))
            continue
        if current is not None and source is not current:
            out.append(
                Finding(
                    "FAIL",
                    event.seq,
                    f"state.transition starts at {source.value}, the last one ended at "
                    f"{current.value}",
                )
            )
        if target not in _LEGAL[source]:
            out.append(
                Finding(
                    "FAIL",
                    event.seq,
                    f"illegal state.transition {source.value} -> {target.value} (03 section 4)",
                )
            )
        current = target
    return out


def _evidence_before_pr(events: list[Event]) -> list[Finding]:
    """Every check V1 to V6 passed before the first open_pr ledger entry (03 section 4)."""
    passed: set[str] = set()
    for event in events:
        if event.type is EventType.EVIDENCE_RECORDED:
            record = event.data.get("evidence")
            if isinstance(record, dict) and record.get("status") == "passed":
                passed.add(str(record.get("kind")))
        elif event.type.value.startswith("ledger."):
            entry = event.data.get("entry")
            if isinstance(entry, dict) and entry.get("action") == "open_pr":
                missing = [k for k in _REQUIRED_EVIDENCE if k not in passed]
                if missing:
                    return [
                        Finding(
                            "FAIL",
                            event.seq,
                            "a PR was opened without passed evidence: " + ", ".join(missing),
                        )
                    ]
                return []
    return []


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


def _calls(events: list[Event], why: str | None) -> list[Finding]:
    """Positional pairing: the gate runs one action at a time, so a request's decision and
    result come before the next request. A non-ALLOW decision is the call's terminal record."""
    out: list[Finding] = []
    level = "INFO" if why else "FAIL"
    note = f" (explained by {why})" if why else ""
    open_tool: Event | None = None
    saw_decision = False
    open_llm: Event | None = None

    def flush_tool() -> None:
        if open_tool is None:
            return
        if not saw_decision:
            out.append(
                Finding(level, open_tool.seq, "tool.requested with no policy.decision" + note)
            )
        else:
            out.append(Finding(level, open_tool.seq, "tool.requested with no result" + note))

    def flush_llm() -> None:
        if open_llm is not None:
            out.append(
                Finding(level, open_llm.seq, "llm.request with no response or attempt" + note)
            )

    for event in events:
        if event.type is EventType.TOOL_REQUESTED:
            flush_tool()
            open_tool, saw_decision = event, False
        elif event.type is EventType.POLICY_DECISION and open_tool is not None:
            saw_decision = True
            if event.data.get("decision") != "ALLOW":
                open_tool = None  # DENY, ESCALATE, QUEUE, ERROR: the call never ran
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


def _ledger(events: list[Event], why: str | None) -> list[Finding]:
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
            level = "INFO" if why else "FAIL"
            note = f" (explained by {why})" if why else ""
            out.append(
                Finding(level, seq, f"ledger entry still {state} at the end of the trace" + note)
            )
    return out


def _blob_refs(value: object, depth: int = 0) -> list[tuple[str, object]]:
    """Every (key, value) of a blob-reference key in a nested event payload (bounded depth)."""
    found: list[tuple[str, object]] = []
    if depth > 6:
        return found
    if isinstance(value, dict):
        for key, item in value.items():
            if key in _BLOB_KEYS:
                found.append((key, item))
            else:
                found.extend(_blob_refs(item, depth + 1))
    elif isinstance(value, list | tuple):
        for item in value[:200]:
            found.extend(_blob_refs(item, depth + 1))
    return found


def _blobs(events: list[Event], layout: StorageLayout) -> list[Finding]:
    out: list[Finding] = []
    for event in events:
        expected = {EventType.LLM_REQUEST: "input_blob", EventType.LLM_RESPONSE: "output_blob"}.get(
            event.type
        )
        refs = _blob_refs(event.data)
        if expected is not None and not any(k == expected and v for k, v in refs):
            out.append(Finding("WARN", event.seq, f"{event.type.value}: no {expected}"))
        for name, ref in refs:
            if ref is None:
                continue
            try:
                if not isinstance(ref, str) or _HEX64.fullmatch(ref) is None:
                    raise BlobRefused("a blob reference is not 64 lowercase hex characters")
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
