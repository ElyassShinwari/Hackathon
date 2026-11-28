# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-INT D: the runner start through the one startup sequence (16 L-I10, L-I11, L-I39, L-I50).

The reconciler (`killswitch.reconciler.reconcile_startup`) drives the run manager through the
`wiring.ManagerStartupRuns` adapter: an admitted run of a dead process ends INTERRUPTED with only
its own containers in its recovery report and its claim freed; exactly one queued run is
cancelled for a per-run request (P4-02r L11); a live owner is never recovered and makes the
start not ok. `wiring.start_runner` holds the runner lock for the process and refuses a second
runner. The dispatcher no longer runs P3-03's startup recovery. The reaper is a fake: no Docker.
Offline."""

from __future__ import annotations

from pathlib import Path

import pytest
from mgr_kit import make_item, make_kit

from sentinel import wiring
from sentinel.domain.common import utc_now
from sentinel.domain.run import KillChannel, KillScope, KillSwitchRecord, Outcome, RunState
from sentinel.domain.sandbox import ContainerScope, LabelKillReport
from sentinel.killswitch.reconciler import reconcile_startup
from sentinel.killswitch.runner_lock import RunnerLocked, runner_alive
from sentinel.orchestrator.manager import Dispatcher, RunOwnerAlive


class FakeReaper:
    def __init__(self, killed: tuple[str, ...] = (), remaining: tuple[str, ...] = ()) -> None:
        self.killed, self.remaining, self.calls = killed, remaining, 0

    def reap_startup(self) -> LabelKillReport:
        self.calls += 1
        return LabelKillReport(scope=ContainerScope.INSTANCE, killed=self.killed,
                               remaining=self.remaining, duration_seconds=0.01)


def _dead_owner(kit, monkeypatch) -> None:
    """The process that admitted the items "dies"; the reconciler is another process."""
    from sentinel.orchestrator.manager import store as store_mod

    live = store_mod.pid_alive
    dead_pid = kit.manager.store.pid
    monkeypatch.setattr("sentinel.orchestrator.manager.core.pid_alive",
                        lambda pid, start: False if pid == dead_pid else live(pid, start))


def _reconcile(kit, manager, reaper, **kw):
    return reconcile_startup(
        reaper=reaper, ledger_reader=kit.writer.index, state_store=kit.state,
        event_sink=kit.writer, runs=wiring.ManagerStartupRuns(manager, kit.writer.index),
        stop_file=kit.stop_file, **kw)


def test_reaped_for_run_keeps_only_that_runs_containers():
    run = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"
    names = (f"sentinel-{run.lower()}-0011aabb", "sentinel-01jdq8z5v3w6x7y8z9abcdefgj-00ff00ff",
             "unrelated")
    assert wiring.reaped_for_run(run, names) == (f"sentinel-{run.lower()}-0011aabb",)


def test_open_runs_lists_admitted_and_queued_runs_but_no_ended_run(tmp_path):
    from sentinel.domain.run import Run

    kit = make_kit(tmp_path)
    c = kit.manager.submit(make_item("done", repo="r2"), "judge")
    kit.manager.run_admitted(kit.manager.admit_next(only_item=c.item_id))
    ended = kit.writer.index.read_run(c.run_id)  # the fake engine writes no terminal record
    kit.writer.index.save_run(Run.model_validate({
        **ended.model_dump(), "state": RunState.ENDED, "outcome": Outcome.FIXED,
        "ended_at": utc_now()}))
    a = kit.manager.submit(make_item("running", repo="r1"), "judge")
    b = kit.manager.submit(make_item("waiting", repo="r1"), "judge")
    assert kit.manager.admit_next(only_item=a.item_id) is not None  # a: ACTIVE, record QUEUED
    runs = {r.run_id: r for r in wiring.ManagerStartupRuns(kit.manager,
                                                           kit.writer.index).open_runs()}
    assert set(runs) == {a.run_id, b.run_id}
    assert runs[a.run_id].admitted is True and runs[b.run_id].admitted is False


def test_an_admitted_run_of_a_dead_process_ends_interrupted_with_only_its_containers(
        tmp_path, monkeypatch):
    kit = make_kit(tmp_path)
    a = kit.manager.submit(make_item("running one", repo="r"), "judge")
    b = kit.manager.submit(make_item("queued behind", repo="r"), "judge")
    assert kit.manager.admit_next() is not None
    _dead_owner(kit, monkeypatch)
    survivor = kit.new_manager()
    monkeypatch.setattr(survivor.store, "pid", 999_999_999)
    other = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"
    reaper = FakeReaper(killed=(f"sentinel-{a.run_id.lower()}-0011aabb",
                                f"sentinel-{other.lower()}-00ff00ff"))
    result = _reconcile(kit, survivor, reaper)
    assert result.ok, result.errors
    assert result.runs_interrupted == (a.run_id,) and result.queued_cancelled == ()
    run = kit.writer.index.read_run(a.run_id)
    assert run.state is RunState.ENDED and run.outcome is Outcome.INTERRUPTED
    report = (kit.reports / f"{a.run_id}.md").read_text()
    assert f"sentinel-{a.run_id.lower()}-0011aabb" in report
    assert other.lower() not in report  # per-run reaped mapping: never another run's
    assert survivor.state_of(a.item_id) == "DONE"  # the POL-19 claim is freed
    assert survivor.state_of(b.item_id) == "QUEUED"  # no stop: it stays queued
    assert kit.engine.started == []  # never resumed


def test_a_per_run_request_cancels_exactly_that_one_queued_run(tmp_path, monkeypatch):
    from sentinel.killswitch.stop_request import run_stop_path

    kit = make_kit(tmp_path)
    one = kit.manager.submit(make_item("one", repo="r1"), "judge")
    two = kit.manager.submit(make_item("two", repo="r2"), "judge")
    cancelled: list[str] = []
    kit.manager.deps.on_cancelled = cancelled.extend
    calls = []
    monkeypatch.setattr(kit.manager, "cancel_queued", lambda: calls.append("all") or ())
    path = run_stop_path(kit.stop_file, one.run_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x")
    result = _reconcile(kit, kit.manager, FakeReaper())
    assert result.ok, result.errors
    assert result.queued_cancelled == (one.run_id,)
    assert kit.manager.state_of(one.item_id) == "CANCELLED"
    assert kit.manager.state_of(two.item_id) == "QUEUED"
    assert cancelled == [one.run_id] and calls == []  # never cancel_queued() (P4-02r L11)


def test_under_a_persisted_kill_every_queued_run_is_cancelled_one_by_one(tmp_path):
    kit = make_kit(tmp_path)
    rs = [kit.manager.submit(make_item(f"q{i}", repo=f"r{i}"), "judge") for i in range(3)]
    kit.state.engage_kill(KillSwitchRecord(scope=KillScope.GLOBAL, engaged=True, reason="t",
                                           actor="operator", channel=KillChannel.CLI,
                                           engaged_at=utc_now()))
    got: list[str] = []
    kit.manager.deps.on_cancelled = got.extend
    result = _reconcile(kit, kit.manager, FakeReaper())
    assert result.kill_engaged and set(result.queued_cancelled) == {r.run_id for r in rs}
    assert sorted(got) == sorted(r.run_id for r in rs)
    assert all(kit.manager.state_of(r.item_id) == "CANCELLED" for r in rs)


def test_a_live_owner_is_never_recovered_and_the_start_is_not_ok(tmp_path):
    kit = make_kit(tmp_path)
    a = kit.manager.submit(make_item("running", repo="r"), "judge")
    assert kit.manager.admit_next() is not None  # owned by this live process
    with pytest.raises(RunOwnerAlive):
        kit.manager.recover_run(a.run_id)
    result = _reconcile(kit, kit.new_manager(), FakeReaper())
    assert not result.ok and any("not recovered" in e for e in result.errors)
    assert kit.writer.index.read_run(a.run_id).outcome is None  # untouched
    assert kit.manager.state_of(a.item_id) == "ACTIVE"


def test_remaining_containers_make_the_start_not_ok(tmp_path):
    kit = make_kit(tmp_path)
    result = _reconcile(kit, kit.manager, FakeReaper(remaining=("sentinel-x",)))
    assert not result.ok


def _settings_for(kit, tmp_path):
    """The parts of the settings `start_runner` reads, over the kit's data directory (the index
    and state factories open the kit's own database). The host cache is a temporary one: the
    real host-level STOP file is never read or written."""
    from types import SimpleNamespace

    return SimpleNamespace(data_dir=kit.root / "data", stop_file=kit.stop_file,
                           host_cache_dir=tmp_path / "cache" / "sentinel",
                           storage=SimpleNamespace(busy_timeout_s=5.0))


def test_start_runner_holds_the_lock_for_the_process_and_reconciles_once(tmp_path, monkeypatch):
    kit = make_kit(tmp_path)
    reaper = FakeReaper()
    monkeypatch.setattr(wiring, "make_label_killer", lambda settings, kill_flag: reaper)
    monkeypatch.setattr(wiring, "_RUNNER_STARTS", {})
    settings = _settings_for(kit, tmp_path)
    first = wiring.start_runner(settings, manager=kit.manager, kill_flag=_flag(),
                                events=kit.writer)
    assert first.ok and first.lock.held and runner_alive(settings.data_dir)
    again = wiring.start_runner(settings, manager=kit.manager, kill_flag=_flag(),
                                events=kit.writer)
    assert again is first and reaper.calls == 1  # one runner, one startup per process
    first.lock.release()


def test_start_runner_releases_the_lock_when_not_ok_and_refuses_a_second_runner(
        tmp_path, monkeypatch):
    from sentinel.killswitch.runner_lock import acquire_runner_lock

    kit = make_kit(tmp_path)
    monkeypatch.setattr(wiring, "make_label_killer",
                        lambda settings, kill_flag: FakeReaper(remaining=("sentinel-x",)))
    monkeypatch.setattr(wiring, "_RUNNER_STARTS", {})
    settings = _settings_for(kit, tmp_path)
    outcome = wiring.start_runner(settings, manager=kit.manager, kill_flag=_flag(),
                                  events=kit.writer)
    assert not outcome.ok and not outcome.lock.held and not runner_alive(settings.data_dir)
    held = acquire_runner_lock(settings.data_dir)  # "another runner" (this process's table)
    try:
        with pytest.raises(RunnerLocked):
            wiring.start_runner(settings, manager=kit.manager, kill_flag=_flag(),
                                events=kit.writer)
    finally:
        held.release()


def test_the_dispatcher_runs_no_startup_recovery_any_more(tmp_path):
    kit = make_kit(tmp_path)
    calls = []
    kit.manager.startup = lambda *a, **k: calls.append("startup")
    disp = Dispatcher(kit.manager, poll_s=0.05)
    disp.start()
    disp.stop()
    assert calls == []  # the reconciler is the one caller at startup (L-I10, L-I39)


def _flag():
    from sentinel.domain.run import KillFlag

    return KillFlag()


def test_settings_helper_points_at_the_kit_database(tmp_path):
    kit = make_kit(tmp_path)
    reader = wiring.open_trace_reader(_settings_for(kit, tmp_path))
    run = kit.manager.submit(make_item("seen", repo="r"), "judge")
    assert reader.read_run(run.run_id) is not None
    assert Path(kit.root / "data").is_dir()
