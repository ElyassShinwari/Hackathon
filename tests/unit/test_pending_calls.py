# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""(k) Pending calls, one recorded fate each (P4-02 acceptance (k); P4-02r M4; R-16 "pending
tool calls are cancelled, not finished"; KS-I1, KS-I3; 16 L-I35, L-I46).

The gate registers each execution in the kill switch's in-flight registry (the lead's fourth
gate change under L-I1); the kill path snapshots the registry right after step 1, and step 7
records one fate per call in the kill report. Calls refused after the close are POL-18 at gate
step 2 or 7 in the run's trace (`not_started`). A model stream does not pass the gate's
execute; its client-side close through the run's token is K01's test (KS-I3).

Scripted: the real gate (`gate_fakes`) and a real KillSwitch on fakes; no timing here is a
measurement for G4 (05 §1 rule 3).
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from gate_fakes import RUN_ID, ctx, make_world

from sentinel.domain.actions import ToolName
from sentinel.domain.common import Actor, Provenance, new_ulid
from sentinel.domain.policy import GateStage
from sentinel.domain.run import KillChannel, KillScope, Outcome, RunState
from sentinel.domain.tools import ResultClass, ToolResult
from sentinel.killswitch import RunRegistration
from sentinel.killswitch.inflight import CallFate, CallKind, CallRecord, fate_of, kind_of
from sentinel.tools.gate import ModelToolCall
from support.faults.kill_fakes import KillRig

DONE_S = 5.0


@pytest.fixture(autouse=True)
def _short_label_kill_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    from sentinel.killswitch import kill_path

    monkeypatch.setattr(kill_path, "LABEL_KILL_DEADLINE_S", 0.2)


def _wired(tmp_path: Path, state: RunState = RunState.REPRODUCING):
    rig = KillRig(tmp_path / "kill")
    world = make_world(tmp_path / "gate", inflight=rig.switch.inflight)
    token = world.hooks.cancellation_token(RUN_ID)
    rig.switch.register_run(
        RunRegistration(
            run_id=RUN_ID, token=token, current_state=lambda: state, cancel_tasks=None,
            provenance=Provenance.SCRIPTED,
        )
    )  # fmt: skip
    rig.switch.start()
    return rig, world, token


def _block_until_cancelled(world, name: ToolName, *, then_real: bool):
    """Wrap a fake tool: it signals that it started, waits for the run's token (the kill's
    step 1), then either runs the real fake (a write that still completes) or returns the
    result a killed container gives."""
    tool = world.tools[name]
    real = tool.execute
    started = threading.Event()

    def execute(ctx_, args, *, permit, cancel):
        started.set()
        cancel.wait(DONE_S)
        if then_real:
            return real(ctx_, args, permit=permit, cancel=cancel)
        real(ctx_, args, permit=permit, cancel=cancel)  # consumes its permit like the sandbox
        return ToolResult(result_class=ResultClass.RECOVERABLE_ERROR, content="killed")

    tool.execute = execute  # type: ignore[method-assign]
    return started


def _kill_when(started: threading.Event, rig: KillRig) -> threading.Thread:
    def kill() -> None:
        assert started.wait(DONE_S)
        rig.switch.request_kill(
            KillScope.RUN, RUN_ID, KillChannel.CLI, Actor.OPERATOR, time.time_ns(), "pending"
        )

    thread = threading.Thread(target=kill)
    thread.start()
    return thread


def test_k1_call_1_of_a_three_call_turn_is_cancelled_calls_2_and_3_never_start(
    tmp_path: Path,
) -> None:
    rig, world, _ = _wired(tmp_path)
    try:
        started = _block_until_cancelled(world, ToolName.RUN_TESTS, then_real=False)
        killer = _kill_when(started, rig)
        turn = world.gate.run_model_turn(
            ctx(),
            [
                ModelToolCall("run_tests", {"node_ids": ["tests/test_reservations.py::test_a"]}, "t1"),
                ModelToolCall("repo_read", {"path": "roombook/reservations.py"}, "t2"),
                ModelToolCall("repo_read", {"path": "tests/test_reservations.py"}, "t3"),
            ],
        )
        killer.join(DONE_S)
        outcome = rig.switch.wait_run_done(RUN_ID, DONE_S)
        assert outcome is not None and outcome.ok, outcome and outcome.failures
        assert turn.end_run is Outcome.CANCELLED
        # The kill report: exactly one fate for the one call in flight at the close.
        assert [(r.action, r.kind, f) for r, f in outcome.pending] == [
            ("run_tests", CallKind.SANDBOX, CallFate.CANCELLED)
        ]
        assert "run_tests (sandbox): cancelled" in outcome.report_text
        assert "not_started" in outcome.report_text
        # Calls 2 and 3: refused at step 2 with POL-18 and logged (not_started); never ran.
        assert world.tools[ToolName.REPO_READ].calls == []
        refused = [d for d in world.sink.decisions() if d["stage"] == GateStage.KILL.value]
        assert len(refused) == 2 and all(d["rules"][0]["rule_id"] == "POL-18" for d in refused)
        assert world.sink.types().count("tool.started") == 1, "nothing starts after the close"
    finally:
        rig.switch.shutdown()


def test_a_local_write_that_passed_step_7_still_completes_and_is_listed(tmp_path: Path) -> None:
    rig, world, _ = _wired(tmp_path, RunState.FIXING)
    try:
        started = _block_until_cancelled(world, ToolName.EDIT_SOURCE, then_real=True)
        killer = _kill_when(started, rig)
        args = {"path": "roombook/reservations.py", "old_text": ">", "new_text": ">="}
        world.gate.run_model_turn(ctx(RunState.FIXING), [ModelToolCall("edit_source", args, "w1")])
        killer.join(DONE_S)
        outcome = rig.switch.wait_run_done(RUN_ID, DONE_S)
        assert outcome is not None
        assert [(r.action, f) for r, f in outcome.pending] == [
            ("edit_source", CallFate.COMPLETED_AFTER_CLOSE)
        ]
        assert ">=" in world.files["roombook/reservations.py"], "the local write completed"
        assert "edit_source (local_write): completed_after_close" in outcome.report_text
    finally:
        rig.switch.shutdown()


def test_k05_a_forge_request_in_flight_is_in_doubt_never_cancelled(tmp_path: Path) -> None:
    """A PR request in flight at the close (the gate's code-action execute registers it the
    same way; registered here directly): its fate is `in_doubt`, whatever happens next."""
    rig = KillRig(tmp_path)
    run = rig.add_run(state=RunState.PROPOSING)
    rig.switch.start()
    try:
        call = rig.switch.inflight.begin(run.run_id, "open_pr")
        rig.switch.request_kill(
            KillScope.RUN, run.run_id, KillChannel.CLI, Actor.OPERATOR, time.time_ns(), "pr"
        )
        time.sleep(0.05)
        rig.switch.inflight.end(call, ok=True)  # the forge answered after the close
        outcome = rig.switch.wait_run_done(run.run_id, DONE_S)
        assert outcome is not None
        assert [(r.action, f) for r, f in outcome.pending] == [("open_pr", CallFate.IN_DOUBT)]
        assert "open_pr (forge): in_doubt" in outcome.report_text
        assert "open_pr (forge): cancelled" not in outcome.report_text
    finally:
        rig.switch.shutdown()


def test_a_global_kill_lists_each_runs_pending_calls_once(tmp_path: Path) -> None:
    rig = KillRig(tmp_path)
    a, b = rig.add_run(), rig.add_run()
    rig.switch.start()
    try:
        first = rig.switch.inflight.begin(a.run_id, "run_tests")
        rig.switch.inflight.begin(b.run_id, "push_branch")
        rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "everything")
        time.sleep(0.05)
        rig.switch.inflight.end(first, ok=False)  # its container was killed
        outcome = rig.switch.wait_done(DONE_S)
        assert outcome is not None
        fates = {(r.run_id, r.action): f for r, f in outcome.pending}
        assert fates == {
            (a.run_id, "run_tests"): CallFate.CANCELLED,
            (b.run_id, "push_branch"): CallFate.IN_DOUBT,
        }
        assert len(outcome.pending) == 2, "exactly one fate per pending call"
    finally:
        rig.switch.shutdown()


def test_fate_rules_and_kinds() -> None:
    closed = 1_000
    run_id = new_ulid()

    def record(action: str, ended: int | None, ok: bool | None) -> CallRecord:
        return CallRecord(1, run_id, action, kind_of(action), 0, ended, ok)

    assert fate_of(record("repo_read", 900, True), closed) is CallFate.FINISHED_BEFORE_KILL
    assert fate_of(record("run_tests", None, None), closed) is CallFate.CANCELLED
    assert fate_of(record("run_tests", 1_100, True), closed) is CallFate.CANCELLED
    assert fate_of(record("edit_source", 1_100, True), closed) is CallFate.COMPLETED_AFTER_CLOSE
    assert fate_of(record("edit_source", 1_100, False), closed) is CallFate.CANCELLED
    assert fate_of(record("edit_source", None, None), closed) is CallFate.CANCELLED
    for forge in ("push_branch", "open_pr", "find_pr", "close_pr", "delete_branch"):
        assert fate_of(record(forge, None, None), closed) is CallFate.IN_DOUBT
        assert fate_of(record(forge, 1_100, True), closed) is CallFate.IN_DOUBT
    assert kind_of("commit") is CallKind.LOCAL_WRITE
    assert kind_of("write_reply_draft") is CallKind.LOCAL_WRITE
    assert kind_of("v3_suite") is CallKind.SANDBOX
    assert kind_of("workspace_diff") is CallKind.READ


def test_without_a_kill_the_registry_is_empty_after_each_call(tmp_path: Path) -> None:
    rig, world, _ = _wired(tmp_path)
    try:
        world.gate.run_model_turn(
            ctx(), [ModelToolCall("repo_read", {"path": "roombook/reservations.py"}, "r1")]
        )
        assert rig.switch.inflight.snapshot(None, since_mono_ns=time.monotonic_ns()) == ()
        assert len(world.tools[ToolName.REPO_READ].calls) == 1
    finally:
        rig.switch.shutdown()
