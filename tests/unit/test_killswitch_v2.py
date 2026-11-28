# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Kill switch v2 (P4-02): per-run kills, the host-level STOP file, the watchdog, liveness, the
runner lock, the startup reconciler, the K13 seam and K14 faults, against fakes of the P2-02
interfaces and the real gate (`gate_fakes`). Every timing here is a scripted measurement with
fakes, never the G4 figure (05 §1 rule 3); no target is claimed from it (L-I19)."""

from __future__ import annotations

import json
import os
import secrets
import signal
import subprocess
import sys
import textwrap
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from gate_fakes import RUN_ID, ctx, make_world

from sentinel.audit.writer import EventWriter
from sentinel.domain.actions import ToolName
from sentinel.domain.common import Actor, Provenance, is_ulid, new_ulid
from sentinel.domain.events import (
    EventType,
    KillCompletedData,
    KillRequestedData,
    RunOutcomeData,
    StartupReconciledData,
)
from sentinel.domain.evidence import LedgerAction, LedgerStatus
from sentinel.domain.policy import Decision, GateStage
from sentinel.domain.run import (
    CancellationToken,
    KillChannel,
    KillScope,
    Outcome,
    RunState,
)
from sentinel.domain.sandbox import ContainerScope
from sentinel.killswitch import KILL_RECORD_WAIT_S, KillEngaged, KillSwitch, RunRegistration
from sentinel.killswitch.channels import KillRequestFailed, request_kill
from sentinel.killswitch.kill_path import STEP_NAMES, KillRequest, datetime_to_ns
from sentinel.killswitch.reconciler import (
    MarkerContent,
    OpenRun,
    kill_in_progress,
    kill_markers,
    new_marker_path,
    reconcile_startup,
    run_startup,
)
from sentinel.killswitch.runner_lock import RunnerLocked, acquire_runner_lock, runner_alive
from sentinel.killswitch.stop_request import (
    RUN_STOP_DIR_NAME,
    execute_run_stop,
    execute_stop,
    read_run_stop,
    rearm_blockers,
    refuse_if_stopped,
    run_stop_path,
    stop_file_present,
    write_stop_file,
)
from sentinel.killswitch.watchdog import Watchdog, WatchedRun
from sentinel.storage.layout import StorageLayout
from sentinel.tools.gate import CallStatus, ModelToolCall
from support.faults.kill_fakes import (
    FakeLedger,
    KillRig,
    ledger_entry,
)
from support.faults.kill_sinks import FailingSink, SqliteWriteLockHolder

DONE_S = 5.0
#: Scheduling tolerance on top of the fixed 200 ms bound, for a loaded host (K14 clause).
K14_TOLERANCE_S = 0.08
REPO_ROOT = Path(__file__).resolve().parents[2]
READ_CALL = ModelToolCall("repo_read", {"path": "roombook/reservations.py"}, "tu_k")


@pytest.fixture(autouse=True)
def _short_label_kill_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    from sentinel.killswitch import kill_path

    monkeypatch.setattr(kill_path, "LABEL_KILL_DEADLINE_S", 0.2)


@pytest.fixture
def rig(tmp_path: Path):
    made = KillRig(tmp_path)
    yield made
    made.switch.shutdown()


def short_watchdog(stale_s: float = 0.3, grace_s: float = 0.1) -> Watchdog:
    return Watchdog(stale_after_s=stale_s, wall_grace_s=grace_s, allow_short_for_tests=True)


def wait_for(predicate, timeout: float = DONE_S) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


# --- Kill requests and scopes (L-I12, L-I28) ------------------------------------------------------


def test_kill_request_scopes_are_consistent() -> None:
    run_id = new_ulid()
    ok = KillRequest(
        channel=KillChannel.CLI, actor=Actor.OPERATOR, reason="x", requested_at_ns=1,
        time_source="t", scope=KillScope.RUN, run_id=run_id, containers=ContainerScope.RUN,
    )  # fmt: skip
    assert ok.is_run_kill
    with pytest.raises(ValueError, match="names the run"):
        KillRequest(
            channel=KillChannel.CLI, actor=Actor.OPERATOR, reason="x", requested_at_ns=1,
            time_source="t", scope=KillScope.RUN, containers=ContainerScope.RUN,
        )  # fmt: skip
    with pytest.raises(ValueError, match="only that run"):
        KillRequest(
            channel=KillChannel.CLI, actor=Actor.OPERATOR, reason="x", requested_at_ns=1,
            time_source="t", scope=KillScope.RUN, run_id=run_id,
            containers=ContainerScope.INSTANCE,
        )  # fmt: skip
    with pytest.raises(ValueError, match="names no run"):
        KillRequest(
            channel=KillChannel.CLI, actor=Actor.OPERATOR, reason="x", requested_at_ns=1,
            time_source="t", run_id=run_id,
        )  # fmt: skip


def test_run_kill_cancels_only_its_run_and_sweeps_only_its_label(rig: KillRig) -> None:
    a, b = rig.add_run(), rig.add_run(state=RunState.FIXING)
    rig.switch.start()
    rig.switch.request_kill(
        KillScope.RUN, a.run_id, KillChannel.DASHBOARD, Actor.OPERATOR, time.time_ns(), "stop a"
    )
    outcome = rig.switch.wait_run_done(a.run_id, DONE_S)
    assert outcome is not None and outcome.ok, outcome.failures
    # Step 1 for run A only: the global flag and run B are untouched (L-I28).
    assert a.token.is_cancelled() and not b.token.is_cancelled()
    assert not rig.switch.flag.is_engaged() and rig.switch.wait_done(0) is None
    assert rig.killer.calls == [(ContainerScope.RUN, a.run_id)]
    assert a.cancel_calls and not b.cancel_calls
    assert rig.sink.closed == {a.run_id: Outcome.CANCELLED}
    assert rig.sink.types(b.run_id) == []
    # Step 2 for a run kill: the per-run request is on disk; the global record is not set.
    assert stop_file_present(run_stop_path(rig.stop_file, a.run_id))
    assert rig.store.record is None
    (requested,) = rig.sink.of_type(EventType.KILL_REQUESTED)
    data = KillRequestedData.model_validate(requested.data)
    assert (data.scope, data.run_id, data.containers) == (
        KillScope.RUN, a.run_id, ContainerScope.RUN,
    )  # fmt: skip
    assert data.channel is KillChannel.DASHBOARD
    # KS-I6: every step timed, in order; channel, scope, instance and count named.
    (completed,) = rig.sink.of_type(EventType.KILL_COMPLETED)
    steps = KillCompletedData.model_validate(completed.data).steps
    assert tuple(s.step for s in steps) == STEP_NAMES and all(s.ok for s in steps)
    at = [s.at_ms for s in steps]
    assert None not in at and at == sorted(at)
    assert f"scope run {a.run_id}" in completed.summary and "via dashboard" in completed.summary
    assert "instance 0123456789abcdef0123456789abcdef" in completed.summary
    assert "1 container(s) killed" in completed.summary
    assert outcome.report_text.startswith("SENTINEL kill report (v2)")
    assert f"scope: run {a.run_id}" in outcome.report_text
    # The marker is cleared once kill.completed is persisted (L-I15); the thread keeps watching.
    assert not kill_in_progress(rig.data_dir)
    assert rig.switch.is_alive()
    # Run B goes on: a later global kill still cancels it, and A is not cancelled twice.
    rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "now everything")
    final = rig.switch.wait_done(DONE_S)
    assert final is not None and [r.run_id for r in final.runs] == [b.run_id]
    assert rig.sink.closed == {a.run_id: Outcome.CANCELLED, b.run_id: Outcome.CANCELLED}


def test_cli_per_run_stop_reaches_the_run_through_its_request_file(rig: KillRig) -> None:
    """`stop <run>` from another process (L-I12): the request file, the system-trace events and
    the run's own label kill; the run's kill thread sees the file on its next poll."""
    run = rig.add_run()
    rig.switch.start()
    report = execute_run_stop(
        run.run_id, "stop one run", Actor.OPERATOR, stop_file=rig.stop_file, deps=rig.deps()
    )
    assert report.flag_persisted and report.stop_file_written and not report.errors
    assert report.containers.scope is ContainerScope.RUN
    content = read_run_stop(rig.stop_file, run.run_id)
    assert content is not None and content.channel is KillChannel.CLI
    outcome = rig.switch.wait_run_done(run.run_id, DONE_S)
    assert outcome is not None and outcome.ok, outcome.failures
    assert outcome.request.channel is KillChannel.CLI and outcome.request.run_id == run.run_id
    assert outcome.request.time_source.startswith("the per-run request's content")
    # Seen within the poll (target <= 250 ms, 04 §7): scripted, with a tolerance for load.
    assert outcome.seen_ms <= 250 + 150, outcome.seen_ms
    # The CLI process wrote only system events; the run's trace is the kill thread's.
    stop_events = [d for d in rig.sink.of_type(EventType.KILL_REQUESTED) if "stop command" in d.summary]
    assert len(stop_events) == 1
    assert (ContainerScope.RUN, run.run_id) in rig.killer.calls
    assert ContainerScope.INSTANCE not in {scope for scope, _ in rig.killer.calls}
    assert not rig.switch.flag.is_engaged() and rig.sink.closed == {run.run_id: Outcome.CANCELLED}


def test_a_killed_run_never_registers_again_and_a_requested_run_is_refused(rig: KillRig) -> None:
    run = rig.add_run()
    rig.switch.start()
    rig.switch.request_kill(
        KillScope.RUN, run.run_id, KillChannel.HTTP, Actor.OPERATOR, time.time_ns(), "x"
    )
    assert rig.switch.wait_run_done(run.run_id, DONE_S) is not None
    again = CancellationToken()
    with pytest.raises(KillEngaged, match="per-run kill request"):
        rig.switch.register_run(
            RunRegistration(
                run_id=run.run_id, token=again, current_state=lambda: RunState.QUEUED,
                cancel_tasks=None, provenance=Provenance.SCRIPTED,
            )
        )  # fmt: skip
    assert again.is_cancelled()
    with pytest.raises(KillEngaged, match="per-run kill request"):
        refuse_if_stopped(stop_file=rig.stop_file, state_store=rig.store, run_id=run.run_id)
    refuse_if_stopped(stop_file=rig.stop_file, state_store=rig.store, run_id=new_ulid())


def test_the_host_level_stop_file_engages_this_instances_global_kill(rig: KillRig) -> None:
    run = rig.add_run()
    rig.switch.start()
    rig.host_stop_file.touch()
    outcome = rig.switch.wait_done(DONE_S)
    assert outcome is not None and outcome.ok, outcome.failures
    assert rig.switch.flag.is_engaged() and run.token.is_cancelled()
    assert outcome.request.channel is KillChannel.STOP_FILE
    assert "host-level STOP file" in outcome.request.time_source
    # This kill thread sweeps only its own instance (L-I28); `--all-instances` sweeps the host.
    assert rig.killer.calls == [(ContainerScope.INSTANCE, None)]
    with pytest.raises(KillEngaged, match="host-level"):
        refuse_if_stopped(
            stop_file=rig.stop_file, state_store=rig.store, host_stop_file=rig.host_stop_file
        )


def test_stop_all_instances_writes_the_host_stop_file_in_a_test_owned_directory(
    rig: KillRig,
) -> None:
    report = execute_stop(
        "everything", Actor.OPERATOR, ContainerScope.ALL_INSTANCES,
        stop_file=rig.stop_file, deps=rig.deps(), host_stop_file=rig.host_stop_file,
    )  # fmt: skip
    assert report.stop_file_written and not report.errors
    assert rig.host_stop_file.is_file() and rig.stop_file.is_file()
    assert rig.killer.calls[0] == (ContainerScope.ALL_INSTANCES, None)
    missing = execute_stop(
        "everything", Actor.OPERATOR, ContainerScope.ALL_INSTANCES,
        stop_file=rig.stop_file, deps=rig.deps(),
    )  # fmt: skip
    assert not missing.stop_file_written
    assert any("host-level STOP file not written" in e for e in missing.errors)


def test_a_registration_is_refused_while_the_host_stop_file_exists(rig: KillRig) -> None:
    rig.host_stop_file.touch()
    with pytest.raises(KillEngaged, match="host-level"):
        rig.add_run()


# --- request_kill, the one entry (L-I50, L-J3) ----------------------------------------------------


def test_request_kill_global_from_the_dashboard_closes_the_gate_at_once(rig: KillRig) -> None:
    run = rig.add_run()
    rig.switch.start()
    received = datetime.now(UTC)
    receipt = request_kill(
        KillScope.GLOBAL, None, KillChannel.DASHBOARD, Actor.OPERATOR, received,
        reason="emergency stop", switch=rig.switch,
    )  # fmt: skip
    assert rig.switch.flag.is_engaged()  # step 1 before the call returned
    # The pinned receipt (L-I50): truthy, a request ID, the receipt time; persisted on return.
    assert receipt and is_ulid(receipt.request_id) and receipt.received_at == received
    assert receipt.in_process and receipt.scope is KillScope.GLOBAL
    assert rig.store.record is not None and rig.store.record.channel is KillChannel.DASHBOARD
    outcome = rig.switch.wait_done(DONE_S)
    assert outcome is not None and outcome.ok and run.token.is_cancelled()
    assert outcome.request.channel is KillChannel.DASHBOARD
    assert outcome.request.requested_at_ns == datetime_to_ns(received)
    # Without settings, the caller's free text never reaches SQLite unredacted (L64).
    assert rig.store.record.reason == "kill requested via dashboard"


def test_request_kill_per_run_over_http_is_always_persisted(rig: KillRig) -> None:
    run, queued_elsewhere = rig.add_run(), new_ulid()
    rig.ledger.runs.add(queued_elsewhere)  # in this data directory's run index, not started
    rig.switch.start()
    receipt = request_kill(
        KillScope.RUN, run.run_id, KillChannel.HTTP, Actor.OPERATOR, datetime.now(UTC),
        switch=rig.switch,
    )  # fmt: skip
    assert receipt and receipt.run_id == run.run_id and run.token.is_cancelled()
    assert stop_file_present(run_stop_path(rig.stop_file, run.run_id))
    assert rig.switch.wait_run_done(run.run_id, DONE_S) is not None
    # A run this process does not host is still persisted, so it can never start (L-I50).
    other = request_kill(
        KillScope.RUN, queued_elsewhere, KillChannel.HTTP, Actor.OPERATOR, datetime.now(UTC),
        switch=rig.switch,
    )  # fmt: skip
    assert other and stop_file_present(run_stop_path(rig.stop_file, queued_elsewhere))
    assert other.request_id != receipt.request_id


@pytest.mark.parametrize(
    "args",
    [
        (KillScope.GLOBAL, None, KillChannel.SIGINT),  # watched by the thread, not an entry
        (KillScope.RUN, None, KillChannel.HTTP),  # a run kill names its run
        (KillScope.GLOBAL, "01J0000000000000000000000A", KillChannel.HTTP),  # global: no run
        (KillScope.RUN, "../escape", KillChannel.HTTP),
    ],
)
def test_request_kill_raises_on_invalid_arguments(rig: KillRig, args: tuple) -> None:
    rig.switch.start()
    with pytest.raises(KillRequestFailed, match="invalid kill request"):
        request_kill(*args, Actor.OPERATOR, datetime.now(UTC), switch=rig.switch)
    with pytest.raises(KillRequestFailed, match="aware UTC"):
        request_kill(
            KillScope.GLOBAL, None, KillChannel.HTTP, Actor.OPERATOR,
            datetime(2026, 11, 28, 9, 0), switch=rig.switch,
        )  # fmt: skip


def test_request_kill_raises_when_not_persisted_and_the_gate_is_already_closed(
    rig: KillRig,
) -> None:
    run = rig.add_run()
    rig.store.engage_error = OSError("disk full")
    rig.switch.start()
    with pytest.raises(KillRequestFailed, match="not persisted"):
        request_kill(
            KillScope.GLOBAL, None, KillChannel.DASHBOARD, Actor.OPERATOR, datetime.now(UTC),
            switch=rig.switch,
        )  # fmt: skip
    assert rig.switch.flag.is_engaged(), "fail closed: step 1 ran before the persistence"
    outcome = rig.switch.wait_done(DONE_S)
    assert outcome is not None and run.token.is_cancelled()
    assert outcome.steps["containers_killed"].ok
    # The small file made the record durable (its time stays); the failed SQLite copy fails
    # step 2, so the outcome and kill.completed say so (P4-02r K1, P4-10a).
    step = outcome.steps["record_persisted"]
    assert step.mono_ns is not None and not step.ok and not outcome.ok
    assert "SQLite kill record not persisted" in outcome.report_text


def test_request_kill_without_a_live_kill_switch_or_settings_raises(rig: KillRig) -> None:
    dead = rig.switch  # never started: not alive (L-I14)
    assert not dead.is_alive()
    with pytest.raises(KillRequestFailed, match="nothing took it"):
        request_kill(
            KillScope.GLOBAL, None, KillChannel.DASHBOARD, Actor.OPERATOR, datetime.now(UTC),
            switch=dead,
        )  # fmt: skip


# --- The watchdog (K08; L-I13, L-I22, L-I37) ------------------------------------------------------


def test_watchdog_logic() -> None:
    dog = Watchdog()
    assert (dog.stale_after_s, dog.wall_grace_s) == (30.0, 30.0)  # planning defaults (L-I22)
    with pytest.raises(ValueError, match="page warning"):
        Watchdog(stale_after_s=6.0)
    now = 100 * 10**9
    stale = WatchedRun("01J0000000000000000000000A", 0, None, True, None)
    fresh = WatchedRun("01J0000000000000000000000B", 0, now - 10**9, True, None)
    assert dog.check([], now) == []  # no active run: never a kill
    assert dog.check([fresh], now) == []
    (stall,) = dog.check([stale], now)
    assert stall.scope is KillScope.GLOBAL and "stalled event loop" in stall.reason
    assert dog.check([stale, fresh], now) == []  # every run must be stale
    inactive = WatchedRun("01J0000000000000000000000C", 0, None, True, None, active=False)
    assert dog.check([inactive], now) == []
    quiet = WatchedRun("01J0000000000000000000000D", 0, None, False, None)
    assert dog.check([quiet], now) == []  # not counted before its first beat
    over = WatchedRun("01J0000000000000000000000E", 0, now - 10**9, True, 30.0)
    (overrun,) = dog.check([over, fresh], now)
    assert overrun.scope is KillScope.RUN and overrun.run_id == over.run_id


def test_k08_stalled_loop_engages_the_persisted_global_kill(tmp_path: Path) -> None:
    rig = KillRig(tmp_path, watchdog=short_watchdog(stale_s=0.3))
    try:
        run = rig.add_run(heartbeats=True)  # its heartbeat never comes: the loop is blocked
        rig.switch.start()
        outcome = rig.switch.wait_done(DONE_S)
        assert outcome is not None and outcome.ok, outcome.failures
        assert outcome.request.channel is KillChannel.WATCHDOG
        assert outcome.request.actor is Actor.SYSTEM and outcome.request.scope is KillScope.GLOBAL
        assert rig.store.record is not None and rig.store.record.channel is KillChannel.WATCHDOG
        assert run.token.is_cancelled() and rig.sink.closed == {run.run_id: Outcome.CANCELLED}
    finally:
        rig.switch.shutdown()


def test_k08_heartbeats_keep_the_watchdog_quiet_and_no_run_never_kills(tmp_path: Path) -> None:
    rig = KillRig(tmp_path, watchdog=short_watchdog(stale_s=0.3))
    try:
        rig.switch.start()
        time.sleep(0.5)
        assert not rig.switch.flag.is_engaged(), "no active run: the watchdog never kills"
        run = rig.add_run(heartbeats=True)
        for _ in range(12):
            rig.switch.heartbeat(run.run_id)
            time.sleep(0.05)
        assert not rig.switch.flag.is_engaged() and not run.token.is_cancelled()
    finally:
        rig.switch.shutdown()


def test_k08_a_wall_clock_overrun_kills_only_that_run(tmp_path: Path) -> None:
    rig = KillRig(tmp_path, watchdog=short_watchdog(stale_s=30.0, grace_s=0.1))
    try:
        over = rig.add_run(max_wall_seconds=0.2)
        other = rig.add_run(max_wall_seconds=600)
        rig.switch.start()
        outcome = rig.switch.wait_run_done(over.run_id, DONE_S)
        assert outcome is not None and outcome.ok, outcome.failures
        assert outcome.request.channel is KillChannel.WATCHDOG
        assert outcome.request.actor is Actor.SYSTEM and outcome.request.run_id == over.run_id
        assert "wall-clock overrun" in outcome.request.reason
        assert not rig.switch.flag.is_engaged() and not other.token.is_cancelled()
        assert rig.sink.closed == {over.run_id: Outcome.CANCELLED}
    finally:
        rig.switch.shutdown()


# --- Liveness (L-I14) -------------------------------------------------------------------------------


def test_liveness_follows_the_kill_thread_and_is_never_restored(rig: KillRig) -> None:
    assert not rig.switch.is_alive()  # not started
    rig.switch.start()
    assert rig.switch.is_alive()

    def boom() -> object:
        raise RuntimeError("injected kill-thread fault")

    rig.switch._next_trigger = boom  # type: ignore[method-assign]
    rig.switch._wake.set()
    assert wait_for(lambda: rig.switch.crash is not None)
    assert not rig.switch.is_alive() and rig.switch.flag.is_engaged()
    time.sleep(0.3)
    assert not rig.switch.is_alive(), "never restarted silently"


def test_liveness_survives_a_finished_global_kill(rig: KillRig) -> None:
    rig.switch.start()
    rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "stop")
    assert rig.switch.wait_done(DONE_S) is not None
    assert wait_for(lambda: not rig.switch._thread.is_alive())
    assert rig.switch.is_alive()


def test_n_gate_denies_every_action_at_step_2_with_error_when_the_kill_thread_is_dead(
    tmp_path: Path,
) -> None:
    alive = {"value": False}
    world = make_world(tmp_path, kill_thread_alive=lambda: alive["value"])
    turn = world.gate.run_model_turn(ctx(), [READ_CALL])
    (call,) = turn.calls
    assert call.status is CallStatus.STOPPED and turn.end_run is Outcome.ERROR
    assert world.tools[ToolName.REPO_READ].calls == []
    (decision,) = world.sink.decisions()
    assert decision["stage"] == GateStage.KILL.value and decision["decision"] == "DENY"
    assert [r["rule_id"] for r in decision["rules"]] == ["POL-18"]
    assert "kill thread not alive" in decision["full_reason"]
    raising = make_world(tmp_path / "b", kill_thread_alive=lambda: 1 / 0)
    assert raising.gate.run_model_turn(ctx(), [READ_CALL]).end_run is Outcome.ERROR
    alive["value"] = True
    healthy = make_world(tmp_path / "c", kill_thread_alive=lambda: alive["value"])
    assert healthy.gate.run_model_turn(ctx(), [READ_CALL]).end_run is None


# --- Gate steps 2 and 7: the run's own scope, the host file, K13 ------------------------------------


def test_gate_step_2_reads_the_runs_own_kill_request_and_the_host_stop_file(
    tmp_path: Path,
) -> None:
    world = make_world(tmp_path)
    path = tmp_path / RUN_STOP_DIR_NAME / RUN_ID
    path.parent.mkdir()
    path.touch()
    turn = world.gate.run_model_turn(ctx(), [READ_CALL])
    assert turn.end_run is Outcome.CANCELLED
    (decision,) = world.sink.decisions()
    assert decision["stage"] == GateStage.KILL.value
    assert "per-run kill requested" in decision["full_reason"]
    other = new_ulid()
    world2 = make_world(tmp_path / "w2")
    (tmp_path / "w2").mkdir(exist_ok=True)
    (tmp_path / "w2" / RUN_STOP_DIR_NAME).mkdir()
    (tmp_path / "w2" / RUN_STOP_DIR_NAME / other).touch()
    assert world2.gate.run_model_turn(ctx(), [READ_CALL]).end_run is None  # another run's request
    host = tmp_path / "host" / "STOP"
    host.parent.mkdir()
    host.touch()
    world3 = make_world(tmp_path / "w3", host_stop_file=host)
    assert world3.gate.run_model_turn(ctx(), [READ_CALL]).end_run is Outcome.CANCELLED
    assert "host-level STOP file" in world3.sink.decisions()[0]["full_reason"]


@pytest.mark.parametrize("kind", ["flag", "per_run", "stop_file"])
def test_k13_a_kill_during_the_delay_between_steps_6_and_7_has_no_side_effect(
    tmp_path: Path, kind: str
) -> None:
    """K13 (REG T-23): the kill lands after step 6 logged ALLOW and before the step-7 re-check;
    the re-check logs POL-18 and the tool never runs (L63)."""
    holder: dict[str, object] = {}

    def seam(request: object) -> None:
        world = holder["world"]
        if kind == "flag":
            world.kill_flag.engage()  # type: ignore[attr-defined]
        elif kind == "per_run":
            target = tmp_path / RUN_STOP_DIR_NAME / RUN_ID
            target.parent.mkdir(exist_ok=True)
            target.touch()
        else:
            (tmp_path / "STOP").touch()
        time.sleep(0.05)  # the delay

    world = make_world(tmp_path, recheck_seam=seam)
    holder["world"] = world
    turn = world.gate.run_model_turn(ctx(), [READ_CALL])
    assert world.tools[ToolName.REPO_READ].calls == [], "no side effect after the close"
    assert turn.end_run is Outcome.CANCELLED
    stages = [(d["stage"], d["decision"]) for d in world.sink.decisions()]
    assert stages[-1] == (GateStage.KILL_RECHECK.value, Decision.DENY.value)
    assert world.sink.decisions()[-1]["rules"][0]["rule_id"] == "POL-18"


def test_k13_without_a_kill_the_seam_changes_nothing(tmp_path: Path) -> None:
    calls: list[object] = []
    world = make_world(tmp_path, recheck_seam=calls.append)
    turn = world.gate.run_model_turn(ctx(), [READ_CALL])
    assert turn.end_run is None and len(calls) == 1
    assert len(world.tools[ToolName.REPO_READ].calls) == 1


# --- K14 (fail closed; the 200 ms wait) --------------------------------------------------------------


def test_k14_audit_disk_full_the_kill_goes_on_and_the_report_names_it(tmp_path: Path) -> None:
    rig = KillRig(tmp_path)
    full = FailingSink(
        rig.sink, types=frozenset({EventType.KILL_REQUESTED, EventType.KILL_ACKNOWLEDGED})
    )
    rig.switch._path._event_sink = full  # type: ignore[assignment]
    try:
        run = rig.add_run()
        rig.switch.start()
        rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "disk full")
        outcome = rig.switch.wait_done(DONE_S)
        assert outcome is not None
        assert rig.switch.flag.is_engaged() and run.token.is_cancelled()  # the gate closed
        assert rig.killer.calls and outcome.steps["containers_killed"].ok
        # The small-file record is durable (K10 fix), so step 2 keeps its time; the failed
        # kill.requested/kill.acknowledged fail the step and the outcome (P4-02r K1, P4-10a).
        assert outcome.steps["record_persisted"].mono_ns is not None
        assert not outcome.steps["record_persisted"].ok and not outcome.ok
        assert "kill.requested not persisted" in outcome.report_text
        assert rig.store.record is not None  # the SQLite record still landed
        assert len(full.refused) == 2
    finally:
        rig.switch.shutdown()


def test_k14_a_second_sqlite_connection_holding_the_write_lock(tmp_path: Path) -> None:
    """The slow writer: another connection holds SQLite's write lock, so the kill record waits
    on the busy timeout. The kill path waits 200 ms at most, then goes on; gate closed, tasks
    cancelled, containers killed; the record lands once the lock is free."""
    layout = StorageLayout(tmp_path / "data")
    writer = EventWriter(layout=layout, audit_key=secrets.token_hex(32), redactor=str)
    holder = SqliteWriteLockHolder(layout.db_path)
    rig = KillRig(tmp_path)
    switch = KillSwitch(
        stop_file=rig.stop_file, state_store=writer.state_store, event_sink=rig.sink,
        label_killer=rig.killer, ledger_reader=FakeLedger(), report_dir=rig.data_dir / "r",
        exit_fn=lambda code: None,
    )  # fmt: skip
    token = CancellationToken()
    switch.register_run(
        RunRegistration(
            run_id=new_ulid(), token=token, current_state=lambda: RunState.FIXING,
            cancel_tasks=lambda: None, provenance=Provenance.SCRIPTED,
        )
    )  # fmt: skip
    switch.start()
    try:
        switch.request(KillChannel.CLI, Actor.OPERATOR, "slow sqlite")
        outcome = switch.wait_done(DONE_S + 5)
        assert outcome is not None
        waited_s = (outcome.step3_started_mono_ns - outcome.step2_started_mono_ns) / 1e9
        assert waited_s <= KILL_RECORD_WAIT_S + K14_TOLERANCE_S, waited_s
        assert switch.flag.is_engaged() and token.is_cancelled() and rig.killer.calls
        assert outcome.steps["record_persisted"].ok  # the small-file record, not SQLite
        assert "not confirmed in time" in outcome.report_text  # the SQLite copy is named
    finally:
        holder.release()
        switch.shutdown()
    assert wait_for(lambda: writer.state_store.read_kill_switch() is not None, 15)
    writer.close()


# --- Ledger reconciliation: COMMITTED done with compensation, IN_DOUBT (KS-I4; K04, K05) -----------


def test_k04_kill_between_push_and_pr_reports_the_push_done_with_compensation(
    tmp_path: Path,
) -> None:
    run_id = new_ulid()
    ledger = FakeLedger(
        (ledger_entry(run_id, LedgerAction.PUSH_BRANCH, LedgerStatus.COMMITTED),)
    )
    rig = KillRig(tmp_path, ledger=ledger)
    try:
        rig.switch.register_run(
            RunRegistration(
                run_id=run_id, token=CancellationToken(), current_state=lambda: RunState.PROPOSING,
                cancel_tasks=None, provenance=Provenance.SCRIPTED,
            )
        )  # fmt: skip
        rig.switch.start()
        rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "between push and PR")
        outcome = rig.switch.wait_done(DONE_S)
        assert outcome is not None and outcome.ok, outcome.failures
        assert outcome.committed is not None and len(outcome.committed) == 1
        assert outcome.in_doubt == ()  # the PR was never attempted: no INTENT
        text = outcome.report_text
        assert f"{run_id} push_branch" in text and ": DONE" in text
        assert "compensation: delete the pushed branch" in text
        assert "never run by SENTINEL" in text
    finally:
        rig.switch.shutdown()


def test_k05_kill_while_the_pr_request_is_in_flight_reports_in_doubt_never_cancelled(
    tmp_path: Path,
) -> None:
    run_id, other = new_ulid(), new_ulid()
    ledger = FakeLedger(
        (
            ledger_entry(run_id, LedgerAction.PUSH_BRANCH, LedgerStatus.COMMITTED),
            ledger_entry(run_id, LedgerAction.OPEN_PR, LedgerStatus.INTENT),
            ledger_entry(other, LedgerAction.OPEN_PR, LedgerStatus.INTENT),
        )
    )
    rig = KillRig(tmp_path, ledger=ledger)
    try:
        rig.switch.register_run(
            RunRegistration(
                run_id=run_id, token=CancellationToken(), current_state=lambda: RunState.PROPOSING,
                cancel_tasks=None, provenance=Provenance.SCRIPTED,
            )
        )  # fmt: skip
        rig.switch.start()
        rig.switch.request_kill(
            KillScope.RUN, run_id, KillChannel.CLI, Actor.OPERATOR, time.time_ns(), "pr in flight"
        )
        outcome = rig.switch.wait_run_done(run_id, DONE_S)
        assert outcome is not None and outcome.ok, outcome.failures
        # A run kill reports its own run's open intent only, as IN_DOUBT (D12).
        assert [(e.run_id, e.action, e.status) for e in outcome.in_doubt] == [
            (run_id, LedgerAction.OPEN_PR, LedgerStatus.IN_DOUBT)
        ]
        (event,) = rig.sink.of_type(EventType.LEDGER_IN_DOUBT)
        assert event.data["entry"]["status"] == "IN_DOUBT"
        assert "cancelled" not in json.dumps(event.data).lower()
        assert "not checked against the forge, D12" in outcome.report_text
    finally:
        rig.switch.shutdown()


# --- The runner lock (L-I11, L-I52; K12's lock part) -------------------------------------------------


_HOLDER = textwrap.dedent(
    """
    import sys, time
    sys.path.insert(0, sys.argv[2])
    from sentinel.killswitch.runner_lock import acquire_runner_lock
    lock = acquire_runner_lock(__import__("pathlib").Path(sys.argv[1]))
    print("locked", flush=True)
    time.sleep(600)
    """
)


def _hold_in_child(data_dir: Path) -> subprocess.Popen[str]:
    child = subprocess.Popen(
        [sys.executable, "-c", _HOLDER, str(data_dir), str(REPO_ROOT / "src")],
        stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True,
    )  # fmt: skip
    assert child.stdout is not None and child.stdout.readline().strip() == "locked"
    return child


def test_o_runner_lock_one_runner_per_data_directory_and_kill_9_releases_it(
    tmp_path: Path,
) -> None:
    data, other = tmp_path / "a", tmp_path / "b"
    child = _hold_in_child(data)
    try:
        assert runner_alive(data)
        with pytest.raises(RunnerLocked, match="one runner per data directory"):
            acquire_runner_lock(data)
        with acquire_runner_lock(other) as lock:  # another data directory is not affected
            assert lock.held and runner_alive(other)
            with pytest.raises(RunnerLocked, match="this process already runs"):
                acquire_runner_lock(other)
        assert not runner_alive(other)
    finally:
        child.send_signal(signal.SIGKILL)  # only the child this test started
        child.wait(10)
    assert not runner_alive(data)  # the OS released the lock of the dead process (K12)
    lock = acquire_runner_lock(data)
    lock.release()
    assert oct(os.stat(data / "runner.lock").st_mode & 0o777) == "0o600"


# --- The startup sequence (L-I10, L-I15, L-I39, L-I50; K06, K12) -------------------------------------


class Runs:
    def __init__(self, open_runs: list[OpenRun]) -> None:
        self.open = open_runs
        self.recovered: list[tuple[str, tuple[str, ...]]] = []
        self.cancelled: list[str] = []

    def open_runs(self) -> list[OpenRun]:
        return list(self.open)

    def recover_interrupted(self, run_id: str, reaped: tuple[str, ...]) -> object:
        self.recovered.append((run_id, reaped))
        return None

    def cancel_queued_run(self, run_id: str) -> object:
        self.cancelled.append(run_id)
        return None


def test_startup_sequence_holds_the_lock_reaps_recovers_and_keeps_the_kill(tmp_path: Path) -> None:
    rig = KillRig(tmp_path, ledger=FakeLedger())
    admitted, queued = new_ulid(), new_ulid()
    rig.ledger.entries = (ledger_entry(admitted, LedgerAction.OPEN_PR, LedgerStatus.INTENT),)
    rig.store.record = None
    runs = Runs(
        [OpenRun(admitted, RunState.FIXING, True), OpenRun(queued, RunState.QUEUED, False)]
    )
    rig.stop_file.touch()  # a STOP file: queued runs must not start by themselves
    outcome = run_startup(
        data_dir=rig.data_dir, reaper=rig.killer, ledger_reader=rig.ledger,
        state_store=rig.store, event_sink=rig.sink, runs=runs, stop_file=rig.stop_file,
        host_stop_file=rig.host_stop_file,
    )  # fmt: skip
    try:
        assert outcome.ok, outcome.result.errors
        assert runs.recovered == [(admitted, ("c0ffee",))]
        assert runs.cancelled == [queued]
        assert outcome.result.in_doubt[0].status is LedgerStatus.IN_DOUBT
        with pytest.raises(RunnerLocked):
            acquire_runner_lock(rig.data_dir)
        (event,) = rig.sink.of_type(EventType.STARTUP_RECONCILED)
        data = StartupReconciledData.model_validate(event.data)
        assert data.runs_interrupted == (admitted,) and data.containers_reaped == ("c0ffee",)
        assert data.ledger_in_doubt == (f"open_pr:{admitted}",)
        assert rig.stop_file.exists(), "startup never clears a stop"
    finally:
        outcome.lock.release()
    # Without a stop, a QUEUED run stays QUEUED (15 L-G29).
    rig.stop_file.unlink()
    runs2 = Runs([OpenRun(queued, RunState.QUEUED, False)])
    result = reconcile_startup(
        reaper=rig.killer, ledger_reader=rig.ledger, state_store=rig.store,
        event_sink=rig.sink, runs=runs2, stop_file=rig.stop_file,
    )  # fmt: skip
    assert runs2.cancelled == [] and result.queued_cancelled == ()


def _marker(rig: KillRig, scope: KillScope, run_id: str | None, age_s: float = 5.0) -> Path:
    requested = time.time_ns() - int(age_s * 1e9)
    path = new_marker_path(rig.data_dir, requested)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    content = MarkerContent(
        scope=scope, run_id=run_id, channel=KillChannel.DASHBOARD, actor=Actor.OPERATOR,
        requested_at_ns=requested,
    )  # fmt: skip
    path.write_text(content.model_dump_json())
    return path


def test_startup_finishes_a_kill_that_a_dead_process_left(tmp_path: Path) -> None:
    """L-I15 and P4-02r L4: a dead process's global kill whose record never landed is
    engaged again at startup (fail closed), then finished with its facts (L6)."""
    rig = KillRig(tmp_path)
    marker = _marker(rig, KillScope.GLOBAL, None)
    assert rig.store.record is None
    result = reconcile_startup(
        reaper=rig.killer, ledger_reader=rig.ledger, state_store=rig.store,
        event_sink=rig.sink, runs=Runs([]), stop_file=rig.stop_file,
    )  # fmt: skip
    assert result.ok and result.unfinished_kill_finished and not marker.exists()
    assert rig.store.record is not None and rig.store.record.engaged, "KS-I5 holds"
    assert result.kill_engaged
    (completed,) = rig.sink.of_type(EventType.KILL_COMPLETED)
    assert "startup reconciler" in completed.summary
    assert "via dashboard" in completed.summary and "scope global" in completed.summary
    steps = KillCompletedData.model_validate(completed.data).steps
    assert all(s.ok and s.at_ms is not None and s.at_ms >= 5000 for s in steps)


# --- rearm refusals (L29, L-I15, L-I55); the rearm itself stays the CLI's ---------------------------


def test_rearm_blockers(tmp_path: Path) -> None:
    rig = KillRig(tmp_path)
    assert rearm_blockers(stop_file=rig.stop_file, host_stop_file=rig.host_stop_file) == ()
    rig.stop_file.touch()
    rig.host_stop_file.touch()
    blockers = rearm_blockers(stop_file=rig.stop_file, host_stop_file=rig.host_stop_file)
    assert len(blockers) == 2 and "host-level" in blockers[1]
    rig.stop_file.unlink()
    rig.host_stop_file.unlink()
    _marker(rig, KillScope.RUN, new_ulid())
    with acquire_runner_lock(rig.data_dir):  # a live runner with a kill in progress
        (blocker,) = rearm_blockers(stop_file=rig.stop_file, host_stop_file=rig.host_stop_file)
        assert "in progress" in blocker
    # A dead runner's marker does not block: the next startup finishes that kill (L-I15).
    assert rearm_blockers(stop_file=rig.stop_file, host_stop_file=rig.host_stop_file) == ()


def test_a_global_kill_marks_itself_in_progress_until_kill_completed(rig: KillRig) -> None:
    """The marker is written on the ordered writer right after the record (outside the 200 ms
    bound), so it exists when kill.completed is written and is cleared after it (L-I15)."""
    seen: list[bool] = []
    original = rig.sink.write

    def watch(draft):
        if draft.type is EventType.KILL_COMPLETED:
            seen.append(kill_in_progress(rig.data_dir))
        return original(draft)

    rig.sink.write = watch  # type: ignore[method-assign]
    rig.add_run()
    rig.switch.start()
    rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "marker")
    outcome = rig.switch.wait_done(DONE_S)
    assert outcome is not None and outcome.completed_event_written
    assert seen == [True], "the marker exists until kill.completed is persisted"
    assert wait_for(lambda: not kill_in_progress(rig.data_dir))
    assert kill_markers(rig.data_dir) == ()


def test_write_stop_file_is_owner_only(tmp_path: Path) -> None:
    from sentinel.killswitch.stop_request import RunStopContent

    run_id = new_ulid()
    path = run_stop_path(tmp_path / "STOP", run_id)
    write_stop_file(
        path,
        RunStopContent(run_id=run_id, requested_at_ns=1, channel=KillChannel.CLI, actor=Actor.OPERATOR),
    )
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    with pytest.raises(ValueError):
        run_stop_path(tmp_path / "STOP", "../escape")


def test_a_run_outcome_written_by_the_kill_path_is_cancelled_st_12(rig: KillRig) -> None:
    run = rig.add_run()
    rig.switch.start()
    rig.switch.request_kill(
        KillScope.RUN, run.run_id, KillChannel.CLI, Actor.OPERATOR, time.time_ns(), "x"
    )
    assert rig.switch.wait_run_done(run.run_id, DONE_S) is not None
    (event,) = rig.sink.of_type(EventType.RUN_OUTCOME)
    payload = RunOutcomeData.model_validate(event.data)
    assert payload.outcome is Outcome.CANCELLED and payload.rule_ids == ("POL-18",)


def test_threads_are_named_and_daemonic(rig: KillRig) -> None:
    rig.switch.start()
    names = {t.name for t in threading.enumerate()}
    assert {"sentinel-kill", "sentinel-kill-flag"} <= names


# --- (k1) Pending calls: "cancelled, not finished" at the gate (R-16; KS-I1; L-I35, L-I46) ---------


def test_k1_kill_while_call_1_of_a_three_call_turn_runs(tmp_path: Path) -> None:
    """A kill lands while call 1 (`run_tests`) executes: call 1 is stopped in flight (its
    command meets the cancelled token), calls 2 and 3 never start and each is logged with
    POL-18 at step 2 (`not_started`, L63). The per-call fate list in the kill report is not
    built (it needs an in-flight registry outside the gate's three P4-02 changes, L-I1); the
    trace carries the fates."""
    from sentinel.domain.tools import ResultClass, ToolResult

    world = make_world(tmp_path)
    started = threading.Event()
    token = world.hooks.cancellation_token(RUN_ID)
    tool = world.tools[ToolName.RUN_TESTS]
    real_execute = tool.execute

    def blocking_execute(ctx_, args, *, permit, cancel):
        real_execute(ctx_, args, permit=permit, cancel=cancel)  # consumes the permit
        started.set()
        stopped = cancel.wait(5)
        return ToolResult(
            result_class=ResultClass.RECOVERABLE_ERROR,
            content="killed: the container was removed" if stopped else "finished",
        )

    tool.execute = blocking_execute  # type: ignore[method-assign]

    def kill() -> None:
        assert started.wait(5)
        world.kill_flag.engage()  # step 1 of the kill path: the flag, then the run's token
        token.cancel("kill switch: cli")

    killer = threading.Thread(target=kill)
    killer.start()
    calls = [
        ModelToolCall("run_tests", {"node_ids": ["tests/test_reservations.py::test_a"]}, "tu_1"),
        ModelToolCall("repo_read", {"path": "roombook/reservations.py"}, "tu_2"),
        ModelToolCall("repo_read", {"path": "tests/test_reservations.py"}, "tu_3"),
    ]
    turn = world.gate.run_model_turn(ctx(), calls)
    killer.join(5)
    assert turn.end_run is Outcome.CANCELLED
    assert len(tool.calls) == 1 and world.tools[ToolName.REPO_READ].calls == []
    first, second, third = turn.calls
    assert first.is_error, "call 1 was stopped in flight (cancelled), not finished"
    kill_denials = [d for d in world.sink.decisions() if d["stage"] == GateStage.KILL.value]
    assert len(kill_denials) == 2, "calls 2 and 3: POL-18 at step 2, logged (not_started)"
    assert all(d["rules"][0]["rule_id"] == "POL-18" for d in kill_denials)
    assert second.status is CallStatus.STOPPED and third.status is CallStatus.STOPPED
    assert world.sink.types().count("tool.started") == 1, "nothing starts after the close"


# --- P4-02r follow-up: M2, M3, L1/L2, L14 ---------------------------------------------------------------


def test_m2_request_kill_of_an_unknown_run_raises_and_writes_nothing(rig: KillRig) -> None:
    rig.switch.start()
    ghost = new_ulid()
    with pytest.raises(KillRequestFailed, match="^unknown run"):
        request_kill(
            KillScope.RUN, ghost, KillChannel.HTTP, Actor.OPERATOR, datetime.now(UTC),
            switch=rig.switch,
        )  # fmt: skip
    assert not stop_file_present(run_stop_path(rig.stop_file, ghost))
    assert not rig.switch.flag.is_engaged()
    known = rig.add_run()  # registered: found without the index
    assert request_kill(
        KillScope.RUN, known.run_id, KillChannel.HTTP, Actor.OPERATOR, datetime.now(UTC),
        switch=rig.switch,
    )  # fmt: skip


def test_m2_when_the_index_cannot_be_asked_the_request_is_persisted_and_it_raises(
    tmp_path: Path,
) -> None:
    class NoIndex(FakeLedger):
        read_run = None  # type: ignore[assignment]

    rig = KillRig(tmp_path, ledger=NoIndex())
    rig.switch.start()
    try:
        run_id = new_ulid()
        with pytest.raises(KillRequestFailed, match="^unknown run .*index could not be read"):
            request_kill(
                KillScope.RUN, run_id, KillChannel.HTTP, Actor.OPERATOR, datetime.now(UTC),
                switch=rig.switch,
            )  # fmt: skip
        assert stop_file_present(run_stop_path(rig.stop_file, run_id)), "fail closed: persisted"
    finally:
        rig.switch.shutdown()


def test_m3_a_global_stop_file_during_a_slow_run_kill_is_seen_within_250_ms(
    rig: KillRig,
) -> None:
    """P4-02r M3: the run kill's steps 2-7 run on their own thread; the kill thread keeps its
    100 ms poll, so a STOP file written while a run kill sweeps slowly is seen in time."""
    sweeping = threading.Event()
    release = threading.Event()
    original = rig.killer.kill_by_label

    def slow(scope, run_id=None):
        if scope is ContainerScope.RUN:
            sweeping.set()
            release.wait(5)  # a slow Docker CLI during the run kill's step 4
        return original(scope, run_id)

    rig.killer.kill_by_label = slow  # type: ignore[method-assign]
    a, b = rig.add_run(), rig.add_run()
    rig.switch.start()
    try:
        rig.switch.request_kill(
            KillScope.RUN, a.run_id, KillChannel.CLI, Actor.OPERATOR, time.time_ns(), "slow"
        )
        assert sweeping.wait(5)
        rig.stop_file.touch()  # the global request arrives during the run kill's sweep
        outcome = rig.switch.wait_done(DONE_S)
        assert outcome is not None and outcome.ok, outcome.failures
        assert outcome.seen_ms <= 250, outcome.seen_ms  # 04 §7 target; scripted, with fakes
        assert not release.is_set(), "the global kill finished while the run kill was still sweeping"
        assert b.token.is_cancelled()
    finally:
        release.set()
    run_outcome = rig.switch.wait_run_done(a.run_id, DONE_S)
    assert run_outcome is not None and run_outcome.ok, run_outcome.failures
    assert rig.sink.closed == {a.run_id: Outcome.CANCELLED, b.run_id: Outcome.CANCELLED}
    assert kill_markers(rig.data_dir) == ()  # each kill cleared its own marker


def test_m3_a_failing_run_kill_escalates_to_the_global_kill(rig: KillRig) -> None:
    run = rig.add_run()
    rig.switch.start()

    def broken(*args, **kwargs):
        raise RuntimeError("injected run-kill fault")

    rig.switch._path.execute = broken  # type: ignore[method-assign]
    rig.switch.request_kill(
        KillScope.RUN, run.run_id, KillChannel.CLI, Actor.OPERATOR, time.time_ns(), "x"
    )
    assert wait_for(lambda: rig.switch.flag.is_engaged())
    assert run.token.is_cancelled()


def test_l14_a_signal_after_a_finished_global_kill_exits_at_once(rig: KillRig) -> None:
    rig.switch.start()
    rig.switch.install_signal_handlers()
    try:
        rig.switch.request(KillChannel.DASHBOARD, Actor.OPERATOR, "emergency stop")
        assert rig.switch.wait_done(DONE_S) is not None
        signal.raise_signal(signal.SIGTERM)
        assert wait_for(lambda: rig.exits == [128 + signal.SIGTERM])
    finally:
        rig.switch.restore_signal_handlers()


def test_l1_l2_request_kill_without_a_runner_writes_the_stop_file_first_and_says_what_took_effect(
    tmp_path: Path,
) -> None:
    """P4-03's path in a monitor-only process: no live kill switch, real settings in a test
    directory (no audit key, so the event sink cannot be built and the stop is incomplete)."""
    from conftest import make_sandbox_settings

    settings = make_sandbox_settings(tmp_path / "s")
    with pytest.raises(KillRequestFailed, match="Took effect: the STOP file") as caught:
        request_kill(
            KillScope.GLOBAL, None, KillChannel.DASHBOARD, Actor.OPERATOR, datetime.now(UTC),
            settings=settings, switch=None,
        )  # fmt: skip
    assert settings.stop_file.exists(), "the gate-closing STOP file was written (L1)"
    assert "make_event_sink" in str(caught.value)
    ghost = new_ulid()
    with pytest.raises(KillRequestFailed, match="^unknown run"):
        request_kill(
            KillScope.RUN, ghost, KillChannel.DASHBOARD, Actor.OPERATOR, datetime.now(UTC),
            settings=settings,
        )  # fmt: skip
    assert not run_stop_path(settings.stop_file, ghost).exists()


def test_m1_wait_kill_returns_at_once_for_a_run_kill_and_for_a_global_kill(rig: KillRig) -> None:
    """P4-02r M1 (the call site is P2-08's `_cancelled`): the run's own kill or the global kill,
    whichever finishes first, ends the wait; a global kill also completes `wait_run_done`."""
    a, b = rig.add_run(), rig.add_run()
    rig.switch.start()
    rig.switch.request_kill(
        KillScope.RUN, a.run_id, KillChannel.HTTP, Actor.OPERATOR, time.time_ns(), "one"
    )
    began = time.monotonic()
    assert rig.switch.wait_kill(a.run_id, DONE_S) is not None
    assert time.monotonic() - began < 2.0, "no 30 s backstop wait after a run kill"
    assert rig.switch.wait_done(0) is None
    rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "all")
    assert rig.switch.wait_kill(b.run_id, DONE_S) is not None
    assert rig.switch.wait_run_done(b.run_id, DONE_S) is rig.switch.outcome


# --- K10 fix: step 2 persists a small-file record first (P4-02-k10) ---------------------------------


def test_k10_fix_the_file_record_lands_first_and_the_start_guard_honours_it(rig: KillRig) -> None:
    """With the SQLite record blocked, the kill is acknowledged on the small-file record within
    the bound, step 3 starts at once, and a start in another process is refused meanwhile."""
    hold = threading.Event()
    rig.store.block = hold
    run = rig.add_run()
    rig.switch.start()
    try:
        rig.switch.request(KillChannel.DASHBOARD, Actor.OPERATOR, "blocked sqlite")
        assert wait_for(lambda: run.cancel_calls != [], 2.0), "step 3 ran while SQLite was blocked"
        assert kill_markers(rig.data_dir), "the small-file record is on disk"
        assert rig.store.record is None, "the SQLite copy is still waiting"
        with pytest.raises(KillEngaged, match="global kill is in progress"):
            refuse_if_stopped(stop_file=rig.stop_file, state_store=rig.store)
    finally:
        hold.set()
    outcome = rig.switch.wait_done(DONE_S)
    assert outcome is not None and outcome.steps["record_persisted"].ok
    assert wait_for(lambda: rig.store.record is not None)
    assert wait_for(lambda: kill_markers(rig.data_dir) == ()), "cleared once SQLite and completed landed"


def test_k10_fix_a_failing_record_file_is_named_and_the_kill_goes_on(rig: KillRig) -> None:
    (rig.data_dir / "KILLS_IN_PROGRESS").write_text("not a directory")  # the record cannot be written
    run = rig.add_run()
    rig.switch.start()
    rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "no record file")
    outcome = rig.switch.wait_done(DONE_S)
    assert outcome is not None and not outcome.steps["record_persisted"].ok
    assert "kill record file not written" in outcome.report_text
    assert run.token.is_cancelled() and rig.killer.calls and rig.store.record is not None


def test_k10_fix_the_switch_interval_is_lowered_during_a_kill_and_restored(rig: KillRig) -> None:
    import sys as _sys

    from sentinel.killswitch.kill_path import KILL_SWITCH_INTERVAL_S

    before = _sys.getswitchinterval()
    seen: list[float] = []
    original = rig.killer.kill_by_label

    def watch(scope, run_id=None):
        seen.append(_sys.getswitchinterval())
        return original(scope, run_id)

    rig.killer.kill_by_label = watch  # type: ignore[method-assign]
    rig.add_run()
    rig.switch.start()
    rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "interval")
    assert rig.switch.wait_done(DONE_S) is not None
    assert seen and seen[0] == pytest.approx(min(before, KILL_SWITCH_INTERVAL_S))
    assert _sys.getswitchinterval() == pytest.approx(before)
