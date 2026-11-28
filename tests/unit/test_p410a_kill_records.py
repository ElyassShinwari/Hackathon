# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10a items 6 and 7 (P4-02r K1; contracts A2 and A7).

- K1: a kill.requested or kill.acknowledged that FAILED fails step 2: `outcome.ok` is False and
  kill.completed lists `record_persisted`; the step keeps the time of the durable small file.
- A7: the audit writer returns `WriteStatus.DEFERRED` for a busy trace lock it will retry, and
  the kill path treats a deferred write as pending (named, never counted as failed).
- A2: kill.completed carries channel, scope, run_id and instance_id as fields; kill.requested
  carries the receipt's request_id.
Fakes only; no real host-level STOP file (L-K17)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sentinel.domain.common import Actor
from sentinel.domain.events import EventDraft, EventType, WriteResult, WriteStatus
from sentinel.domain.run import KillChannel, KillScope
from sentinel.killswitch.channels import request_kill
from support.faults.kill_fakes import KillRig
from support.faults.kill_sinks import FailingSink

DONE_S = 5.0
INSTANCE = "0123456789abcdef0123456789abcdef"


class DeferringSink:
    """Wraps a sink; writes of the selected types come back DEFERRED (the audit writer's answer
    for a busy trace lock) and are written to the inner sink, as the retry later would."""

    def __init__(self, inner: Any, types: frozenset[EventType]) -> None:
        self._inner = inner
        self.types = types

    def write(self, draft: EventDraft) -> WriteResult:
        if draft.type in self.types:
            self._inner.write(draft)
            return WriteResult(status=WriteStatus.DEFERRED, error_class="deferred")
        return self._inner.write(draft)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def _events(rig: KillRig, kind: EventType) -> list[EventDraft]:
    return [d for key, _seq, d in rig.sink.events if key == "system" and d.type is kind]


def test_k1_a_failed_kill_requested_fails_step_2_and_kill_completed_lists_it(tmp_path: Path) -> None:
    rig = KillRig(tmp_path)
    rig.switch._path._event_sink = FailingSink(  # type: ignore[assignment]  # noqa: SLF001
        rig.sink, types=frozenset({EventType.KILL_REQUESTED, EventType.KILL_ACKNOWLEDGED})
    )
    try:
        rig.add_run()
        rig.switch.start()
        rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "K1")
        outcome = rig.switch.wait_done(DONE_S)
        assert outcome is not None
        step = outcome.steps["record_persisted"]
        assert not step.ok and step.mono_ns is not None  # the small file's time stays
        assert "kill.requested not persisted" in step.detail
        assert not outcome.ok
        (completed,) = _events(rig, EventType.KILL_COMPLETED)
        assert "failed steps: record_persisted" in completed.summary
        steps = {s["step"]: s for s in completed.data["steps"]}
        assert steps["record_persisted"]["ok"] is False
    finally:
        rig.switch.shutdown()


def test_a7_a_deferred_kill_requested_is_pending_not_failed(tmp_path: Path) -> None:
    rig = KillRig(tmp_path)
    rig.switch._path._event_sink = DeferringSink(  # type: ignore[assignment]  # noqa: SLF001
        rig.sink, frozenset({EventType.KILL_REQUESTED, EventType.KILL_COMPLETED})
    )
    try:
        rig.add_run()
        rig.switch.start()
        rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "A7")
        outcome = rig.switch.wait_done(DONE_S)
        assert outcome is not None
        step = outcome.steps["record_persisted"]
        assert step.ok and "pending: kill.requested deferred" in step.detail
        assert outcome.record_events_persisted is None  # pending, never False
        assert outcome.completed_event_deferred and not outcome.completed_event_written
        assert not any("kill.completed" in f for f in outcome.failures)
        assert outcome.ok, outcome.failures
    finally:
        rig.switch.shutdown()


def test_a2_kill_completed_carries_the_ks_i6_fields_and_kill_requested_the_receipt(
    tmp_path: Path,
) -> None:
    rig = KillRig(tmp_path)
    try:
        run = rig.add_run()
        rig.switch.start()
        receipt = request_kill(
            KillScope.RUN, run.run_id, KillChannel.HTTP, Actor.OPERATOR, datetime.now(UTC),
            reason="A2 run", switch=rig.switch,
        )  # fmt: skip
        assert rig.switch.wait_run_done(run.run_id, DONE_S) is not None
        other = rig.add_run()
        global_receipt = request_kill(
            KillScope.GLOBAL, None, KillChannel.DASHBOARD, Actor.OPERATOR, datetime.now(UTC),
            reason="A2 global", switch=rig.switch,
        )  # fmt: skip
        assert rig.switch.wait_done(DONE_S) is not None
        assert other.token.is_cancelled()
    finally:
        rig.switch.shutdown()
    requested = _events(rig, EventType.KILL_REQUESTED)
    ids = [d.data.get("request_id") for d in requested]
    assert receipt.request_id in ids and global_receipt.request_id in ids
    completed = _events(rig, EventType.KILL_COMPLETED)
    by_scope = {d.data["scope"]: d.data for d in completed}
    assert by_scope["run"]["run_id"] == run.run_id
    assert by_scope["run"]["channel"] == "http" and by_scope["run"]["instance_id"] == INSTANCE
    assert by_scope["global"]["run_id"] is None
    assert by_scope["global"]["channel"] == "dashboard"
    assert by_scope["global"]["instance_id"] == INSTANCE


def test_a7_the_audit_writer_answers_deferred_for_a_busy_system_lock(tmp_path: Path) -> None:
    import fcntl
    import os

    from sink_support import make_writer, new_key, system_event

    w = make_writer(tmp_path / "data", new_key(), system_retry_total_s=5.0)
    assert w.write(system_event()).status is WriteStatus.PERSISTED
    fd = os.open(w._lock_path("system"), os.O_RDWR | os.O_CREAT, 0o600)  # noqa: SLF001
    fcntl.flock(fd, fcntl.LOCK_EX)  # another holder of the system-trace lock
    try:
        result = w.write(system_event("held"))
        assert result.status is WriteStatus.DEFERRED and result.deferred
        assert not result.persisted and result.error_class == "deferred"
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    assert w.wait_for_retries(10)
    assert w.system_write_failures == 0
    w.close()
