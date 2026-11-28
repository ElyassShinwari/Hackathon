# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-INT item 7 and item 2 (P3-03 M5, N1, H2; 15 L-G7, L-G22; 16 L-I38): the run manager that
`wiring.make_run_manager` builds holds every item queued during a kill. `process_flag` (the
kill switch's in-process flag) blocks admission; `on_cancelled` closes each cancelled run with
its CANCELLED records; the kill switch's hand-off cancels what is still QUEUED once the kill
path has run. No run is ever started, also after a rearm. No live call, no Docker."""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path
from typing import Any

import pytest
from mgr_kit import FakeEngine, make_item

from sentinel import wiring
from sentinel.config import load_settings
from sentinel.domain.run import KillFlag, Outcome, RunState
from sentinel.killswitch import KillSwitchUnavailable
from sentinel.orchestrator.manager import SubmitStatus
from sentinel.storage.state import SqliteStateStore
from sink_support import make_writer, new_key

REPO_ROOT = Path(__file__).resolve().parents[4]
REPO = "roombook-s01"


class _Rig:
    def __init__(self, tmp_path: Path, *, process_flag: Any = None) -> None:
        project = tmp_path / "project"
        project.mkdir()
        shutil.copy(REPO_ROOT / "sentinel.toml", project / "sentinel.toml")
        environ = {"HOME": str(tmp_path / "home"), "XDG_STATE_HOME": str(tmp_path / "state"),
                   "XDG_CACHE_HOME": str(tmp_path / "cache")}
        self.settings = load_settings(project, environ=environ)
        self.writer = make_writer(self.settings.data_dir, new_key())
        self.engine = FakeEngine(self.writer)
        self.state = SqliteStateStore(self.writer.database)
        self.flag = KillFlag()
        self.finished: list[str] = []
        self.manager = wiring.make_run_manager(
            self.settings, create_run=self.engine.create_run, start_run=self.engine.start_run,
            state_store=self.state, events=self.writer, index=self.writer.index,
            on_finished=(self.finished.append,),
            process_flag=process_flag or self.flag.is_engaged)

    def events(self, run_id: str) -> list[dict[str, Any]]:
        path = self.writer.layout.trace_path(run_id)
        return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]

    def system_events(self) -> list[dict[str, Any]]:
        return self.events("system") if self.writer.layout.trace_path("system").exists() else []


class _Switch:
    """The two members of the kill switch the hand-off reads: `wait_done` and `flag`."""

    def __init__(self, flag: KillFlag) -> None:
        self.flag = flag
        self.done = threading.Event()

    def wait_done(self, timeout: float | None = None) -> None:
        self.done.wait(timeout)
        return None


def _assert_cancelled_never_started(rig: _Rig, run_ids: list[str]) -> None:
    for run_id in run_ids:
        run = rig.writer.index.read_run(run_id)
        assert run is not None and run.state is RunState.ENDED
        assert run.outcome is Outcome.CANCELLED and run.reason is not None
        assert run.reason.value == "ST-12"
        types = [e["type"] for e in rig.events(run_id)]
        assert types[0] == "run.created"
        assert types[-4:] == ["state.transition", "run.outcome", "report.written",
                              "trace.closed"]
        outcome = next(e for e in rig.events(run_id) if e["type"] == "run.outcome")
        assert outcome["data"]["outcome"] == "CANCELLED"
        assert outcome["data"]["rule_ids"] == ["POL-18"]
    assert rig.engine.started == []


def test_process_flag_without_an_armed_kill_switch_admits_nothing(tmp_path, monkeypatch):
    """The production `process_flag` is `wiring.kill_flag_engaged`: with no kill switch armed it
    raises, which the manager counts as engaged (fail closed): `submit` refuses."""
    from sentinel.killswitch import thread

    monkeypatch.setattr(thread, "_ARMED", None)
    with pytest.raises(KillSwitchUnavailable):
        wiring.kill_flag_engaged()
    rig = _Rig(tmp_path, process_flag=wiring.kill_flag_engaged)
    assert rig.manager.deps.process_flag is wiring.kill_flag_engaged
    result = rig.manager.submit(make_item(repo=REPO), "judge")
    assert result.status is SubmitStatus.REFUSED_KILL
    assert rig.engine.created == [] and rig.engine.started == []


def test_kill_flag_engaged_reads_the_armed_switch(tmp_path, monkeypatch):
    from sentinel.killswitch import thread

    switch = _Switch(KillFlag())
    monkeypatch.setattr(thread, "_ARMED", switch)
    assert wiring.kill_flag_engaged() is False
    switch.flag.engage()
    assert wiring.kill_flag_engaged() is True


def test_items_queued_before_a_kill_are_held_cancelled_and_never_started(tmp_path):
    """Three items QUEUED (none admitted), then a kill: admission stops at once (`process_flag`),
    and the hand-off cancels all three when the kill path is done. Each run gets its CANCELLED
    records (ST-12, POL-18), the IDs are listed in one `manager.skipped` event, the GitHub-style
    `on_finished` hook sees each work item leave the queue, and nothing starts, also later."""
    rig = _Rig(tmp_path)
    results = [rig.manager.submit(make_item(f"report {i}", repo=REPO), "judge")
               for i in range(3)]
    assert [r.status for r in results] == [SubmitStatus.QUEUED] * 3
    run_ids = [r.run_id for r in results]

    rig.flag.engage()  # the kill's step 1: the in-process flag
    assert rig.manager.admit_next() is None  # blocked by process_flag, items still QUEUED
    assert [rig.manager.state_of(r.item_id) for r in results] == ["QUEUED"] * 3

    switch = _Switch(rig.flag)
    handoff = wiring.start_kill_handoff(rig.manager, switch)
    switch.done.set()  # the kill path finished
    handoff.join(10)
    assert not handoff.is_alive()

    assert [rig.manager.state_of(r.item_id) for r in results] == ["CANCELLED"] * 3
    _assert_cancelled_never_started(rig, run_ids)
    closer = rig.manager.deps.on_cancelled
    assert isinstance(closer, wiring.CancelledRunCloser) and sorted(closer.closed) == sorted(run_ids)
    assert sorted(rig.finished) == sorted(r.item_id for r in results)
    skipped = [e for e in rig.system_events() if e["type"] == "manager.skipped"
               and e["data"]["reason"] == "kill_cancelled_queued"]  # fmt: skip
    assert len(skipped) == 1 and sorted(skipped[0]["data"]["cancelled_queued_runs"]) == sorted(
        run_ids)

    # After a rearm (a new process whose flag is clear) nothing of these starts by itself.
    later = wiring.make_run_manager(
        rig.settings, create_run=rig.engine.create_run, start_run=rig.engine.start_run,
        state_store=rig.state, events=rig.writer, index=rig.writer.index,
        process_flag=lambda: False)
    assert later.admit_next() is None
    assert rig.engine.started == []


def test_a_kill_during_create_run_cancels_the_new_run_through_on_cancelled(tmp_path):
    """P3-03 M8 path: the kill engages while `create_run` runs; the item is CANCELLED, never
    QUEUED, and `on_cancelled` closes the new run CANCELLED (the manager writes no record)."""
    rig = _Rig(tmp_path)
    create = rig.engine.create_run

    def create_then_kill(*args: Any, **kwargs: Any) -> Any:
        handle = create(*args, **kwargs)
        rig.flag.engage()
        return handle

    rig.manager.deps.create_run = create_then_kill
    result = rig.manager.submit(make_item("late report", repo=REPO), "judge")
    assert result.status is SubmitStatus.REFUSED_KILL and result.run_id is not None
    assert rig.manager.state_of(result.item_id) == "CANCELLED"
    _assert_cancelled_never_started(rig, [result.run_id])


def test_the_closer_leaves_ended_and_started_runs_alone(tmp_path):
    """One writer per run: a run that is not QUEUED in the index (ended, or started, which the
    kill path owns) gets nothing from the closer."""
    rig = _Rig(tmp_path)
    queued = rig.manager.submit(make_item("one", repo=REPO), "judge")
    run = rig.writer.index.read_run(queued.run_id)
    rig.writer.index.save_run(run.model_copy(update={"state": RunState.TRIAGING}))
    closer = rig.manager.deps.on_cancelled
    closer((queued.run_id,))
    assert closer.closed == []
    assert [e["type"] for e in rig.events(queued.run_id)] == ["run.created", "manager.queued"]
