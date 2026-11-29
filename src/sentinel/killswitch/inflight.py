# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The in-flight call registry: one recorded fate for each call pending at a kill (P4-02 M4;
16 L-I35, L-I46; R-16 "pending tool calls are cancelled, not finished"; KS-I1, KS-I3).

The lead's decision under L-I1 (2026-11-28) allows one more gate change: the gate registers each
call here at the start of execute (after its step-7 re-check passed) and unregisters it at the
end. The registry does no I/O and holds its lock only for dictionary work, so the kill path
can take its snapshot right after step 1.

Fates (L-I35), decided by the kill path from the snapshot at the gate's close:
- `finished_before_kill`: its execution ended between the kill being seen and the gate closing;
- `cancelled`: in flight at the close and stopped: a sandbox command (its container is killed at
  step 4 and any result is discarded), or any call still running or failing after the close;
- `completed_after_close`: a call with no external effect (a local worktree write, a local
  commit or reply draft, a read) that passed step 7 before the close and still completed; listed;
- `in_doubt`: a forge request in flight (push, PR, branch or PR compensation); its ledger entry is
  reported IN_DOUBT and it is never recorded as `cancelled` (D12; K05).
- `not_started` is not in the registry: such a call is refused at gate step 2 or 7 with POL-18
  and logged in the run's trace (L63); the report says so.
Model calls do not pass the gate's execute (the LLM client streams them after admission), so
they are not listed here; their stream is closed through the run's token (KS-I3; K01).
"""

from __future__ import annotations

import itertools
import threading
import time
from collections import deque
from collections.abc import Collection
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Final

from sentinel.domain.actions import WRITE_ACTIONS, CodeAction, ToolName

#: Ended calls kept for the `finished_before_kill` window (the kill thread reads them at once).
RECENT_ENDED: Final = 256


class CallKind(StrEnum):
    SANDBOX = "sandbox"
    FORGE = "forge"
    LOCAL_WRITE = "local_write"
    READ = "read"


class CallFate(StrEnum):
    FINISHED_BEFORE_KILL = "finished_before_kill"
    CANCELLED = "cancelled"
    COMPLETED_AFTER_CLOSE = "completed_after_close"
    IN_DOUBT = "in_doubt"


#: Every sandbox command (`rules.SANDBOX_EXEC_ACTIONS` and `run_tests`); V2 was missing
#: (P5-06a-tracer L1), so an in-flight V2 was recorded `completed_after_close`.
_SANDBOX: Final = frozenset(
    {ToolName.RUN_TESTS.value, CodeAction.V1_RERUN.value, CodeAction.V2.value,
     CodeAction.V3_SUITE.value, CodeAction.V4_LINT.value}
)  # fmt: skip
_FORGE: Final = frozenset(
    {CodeAction.PUSH_BRANCH.value, CodeAction.OPEN_PR.value, CodeAction.FIND_PR.value,
     CodeAction.DELETE_BRANCH.value, CodeAction.CLOSE_PR.value}
)  # fmt: skip
_LOCAL_WRITE: Final = frozenset(
    {*(a.value for a in WRITE_ACTIONS), CodeAction.COMMIT.value,
     CodeAction.PREPARE_FROM_REVISION.value, CodeAction.PREPARE_FROM_TREE.value,
     CodeAction.RELEASE.value, CodeAction.WRITE_REPLY_DRAFT.value}
)  # fmt: skip


def kind_of(action: str) -> CallKind:
    """The kind of an action, by its value; anything unlisted is treated as a read."""
    if action in _SANDBOX:
        return CallKind.SANDBOX
    if action in _FORGE:
        return CallKind.FORGE
    if action in _LOCAL_WRITE:
        return CallKind.LOCAL_WRITE
    return CallKind.READ


@dataclass(frozen=True)
class CallRecord:
    call_id: int
    run_id: str
    action: str
    kind: CallKind
    started_mono_ns: int
    ended_mono_ns: int | None = None
    #: None while running; True when it returned normally (a tool's result class `ok`).
    ok: bool | None = None


class InFlightRegistry:
    """Thread-safe and I/O-free: the gate's `begin` and `end` around each execution."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        self._live: dict[int, CallRecord] = {}
        self._ended: deque[CallRecord] = deque(maxlen=RECENT_ENDED)

    def begin(self, run_id: str, action: str) -> int:
        record = CallRecord(next(self._ids), run_id, action, kind_of(action), time.monotonic_ns())
        with self._lock:
            self._live[record.call_id] = record
        return record.call_id

    def end(self, call_id: int, *, ok: bool) -> None:
        with self._lock:
            record = self._live.pop(call_id, None)
            if record is not None:
                self._ended.append(replace(record, ended_mono_ns=time.monotonic_ns(), ok=ok))

    def snapshot(
        self, run_ids: Collection[str] | None, *, since_mono_ns: int
    ) -> tuple[CallRecord, ...]:
        """The calls of these runs (None: every run) still in flight, plus those that ended at or
        after `since_mono_ns` (when the kill thread saw the request)."""
        with self._lock:
            live = [r for r in self._live.values() if run_ids is None or r.run_id in run_ids]
            ended = [
                r
                for r in self._ended
                if (run_ids is None or r.run_id in run_ids)
                and r.ended_mono_ns is not None
                and r.ended_mono_ns >= since_mono_ns
            ]
        return tuple(sorted((*live, *ended), key=lambda r: r.call_id))

    def current(self, call_id: int) -> CallRecord | None:
        """The call's latest record: running, or ended (if still in the recent window)."""
        with self._lock:
            if call_id in self._live:
                return self._live[call_id]
            return next((r for r in reversed(self._ended) if r.call_id == call_id), None)

    def any_running(self, call_ids: Collection[str | int]) -> bool:
        with self._lock:
            return any(c in self._live for c in call_ids)


def fate_of(record: CallRecord, gate_closed_mono_ns: int) -> CallFate:
    """One fate per pending call (L-I35), from its record at report time."""
    if record.ended_mono_ns is not None and record.ended_mono_ns < gate_closed_mono_ns:
        return CallFate.FINISHED_BEFORE_KILL
    if record.kind is CallKind.FORGE:
        return CallFate.IN_DOUBT  # never "cancelled": the forge may have accepted it (D12)
    if record.ended_mono_ns is None or record.kind is CallKind.SANDBOX or not record.ok:
        return CallFate.CANCELLED
    return CallFate.COMPLETED_AFTER_CLOSE
