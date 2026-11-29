# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P5-06b item 1d: the run manager's three kill-record reads (`rearmed_at_ns`, `kill_cutoff`,
`_hold_pre_kill`) treat a pending global kill marker as a kill (P4-02r K2), whatever its time
against the record's `rearmed_at` (N1, read fail closed). Temporary data directories only."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import pytest
from mgr_kit import make_item, make_kit

from sentinel import cli
from sentinel.domain.common import Actor, new_ulid, utc_now
from sentinel.domain.run import KillChannel, KillFlag, KillScope, KillSwitchRecord
from sentinel.domain.seams import Trigger
from sentinel.killswitch import KillEngaged
from sentinel.killswitch.reconciler import KILLS_IN_PROGRESS_DIR, MarkerContent, new_marker_path
from sentinel.orchestrator.manager import SubmitStatus, Watcher


def _marker(data_dir: Path, scope: KillScope = KillScope.GLOBAL, *,
            requested_ns: int | None = None) -> Path:
    """A kill-in-progress marker as the kill path writes it (step 2, K10)."""
    content = MarkerContent(
        scope=scope, run_id=new_ulid() if scope is KillScope.RUN else None,
        channel=KillChannel.DASHBOARD, actor=Actor.OPERATOR,
        requested_at_ns=requested_ns if requested_ns is not None else time.time_ns(),
    )  # fmt: skip
    path = new_marker_path(data_dir, content.requested_at_ns)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(content.model_dump_json())
    return path


def _unlistable(data_dir: Path) -> None:
    data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    (data_dir / KILLS_IN_PROGRESS_DIR).write_text("not a directory")


# --- the run manager's record reads ---------------------------------------------------------


def _kit_with_marker(tmp_path: Path, scope: KillScope = KillScope.GLOBAL):  # type: ignore[no-untyped-def]
    kit = make_kit(tmp_path)
    _marker(kit.stop_file.parent, scope)
    return kit


def test_the_manager_reads_treat_a_pending_global_marker_as_a_kill(tmp_path) -> None:
    kit = _kit_with_marker(tmp_path)
    mgr = kit.manager
    assert mgr.global_marker_pending() and mgr.kill_engaged()
    with pytest.raises(KillEngaged):
        mgr.rearmed_at_ns()
    with pytest.raises(KillEngaged):
        mgr.kill_cutoff()
    with mgr.store.tx() as conn:
        assert mgr._hold_pre_kill(conn) is None  # admit nothing


def test_a_marker_from_before_the_last_rearm_still_counts_until_cleared(tmp_path) -> None:
    """N1 read fail closed: whatever its time against `rearmed_at`, a marker counts as a kill
    until a startup or its kill path clears it."""
    kit = make_kit(tmp_path)
    kit.state.engage_kill(KillSwitchRecord(scope=KillScope.GLOBAL, engaged=True, reason="t",
                                           actor="operator", channel=KillChannel.CLI,
                                           engaged_at=utc_now()))
    _marker(kit.stop_file.parent, requested_ns=time.time_ns() - 60_000_000_000)
    kit.state.rearm_kill(kit.state.read_kill_switch().engaged_at, utc_now())
    with pytest.raises(KillEngaged):
        kit.manager.kill_cutoff()
    with pytest.raises(KillEngaged):
        kit.manager.rearmed_at_ns()


@pytest.mark.parametrize("case", ["unreadable", "unlistable"])
def test_an_unreadable_marker_or_directory_counts_as_pending(tmp_path, case) -> None:
    kit = make_kit(tmp_path)
    if case == "unreadable":
        (kit.stop_file.parent / KILLS_IN_PROGRESS_DIR).mkdir(mode=0o700)
        (kit.stop_file.parent / KILLS_IN_PROGRESS_DIR / "123-abc").write_text("not a marker")
    else:
        _unlistable(kit.stop_file.parent)
    assert kit.manager.global_marker_pending()
    with pytest.raises(KillEngaged):
        kit.manager.kill_cutoff()


def test_no_change_without_a_global_marker(tmp_path) -> None:
    kit = _kit_with_marker(tmp_path, KillScope.RUN)  # a run kill only
    mgr = kit.manager
    assert not mgr.global_marker_pending()
    assert mgr.rearmed_at_ns() is None and mgr.kill_cutoff() is None
    with mgr.store.tx() as conn:
        assert mgr._hold_pre_kill(conn) == []
    kit.state.engage_kill(KillSwitchRecord(scope=KillScope.GLOBAL, engaged=True, reason="t",
                                           actor="operator", channel=KillChannel.CLI,
                                           engaged_at=utc_now()))
    kit.state.rearm_kill(kit.state.read_kill_switch().engaged_at, utc_now())
    assert isinstance(mgr.rearmed_at_ns(), int) and mgr.kill_cutoff() is not None


def test_promote_cancels_when_a_marker_lands_after_the_gate(tmp_path) -> None:
    """The race the reads close: the gate saw no kill, then a global kill's marker landed
    before its record. `kill_cutoff` raises, so the item is CANCELLED, never QUEUED."""
    kit = make_kit(tmp_path)
    calls = {"n": 0}

    def gate_then_marker() -> bool:
        calls["n"] += 1
        if calls["n"] == 1:  # submit's own gate check passes ...
            return False
        _marker(kit.stop_file.parent)  # ... and the kill's marker lands before `_promote`
        return False  # the in-gate read misses it too (the race)

    kit.manager.kill_engaged = gate_then_marker  # type: ignore[method-assign]
    result = kit.manager.submit(make_item("raced by a kill"), "judge")
    assert result.status is SubmitStatus.REFUSED_KILL
    assert kit.manager.state_of(result.item_id) == "CANCELLED"
    assert kit.engine.started == []


def test_the_watcher_reads_nothing_while_a_marker_is_pending(tmp_path) -> None:
    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "a.eml").write_bytes(b"From: a@example.invalid\n\nreport " + os.urandom(4).hex().encode())

    def ingest(data: bytes, name: str):  # type: ignore[no-untyped-def]
        return make_item(data.decode("utf-8", "replace"))

    watcher = Watcher(kit.manager, inbox, ingest, profile="judge",
                      trigger=Trigger(actor=Actor.SYSTEM, channel="inbox"))
    watcher.start()
    try:
        kit.manager.kill_engaged = lambda: False  # type: ignore[method-assign]  # the race
        marker = _marker(kit.stop_file.parent)
        assert watcher.poll_once() == 0 and watcher.poll_once() == 0
        assert kit.manager.store.count("PENDING", "QUEUED") == 0
        marker.unlink()  # cleared by its kill path or a startup: reading goes on
        watcher.poll_once()
        assert watcher.poll_once() == 1
    finally:
        watcher.close()


def test_the_issue_poller_sends_no_request_while_a_marker_is_pending(tmp_path) -> None:
    kit = make_kit(tmp_path)

    class Intake:
        def __init__(self) -> None:
            self.polls = 0

        def poll_once(self, *, rearmed_at_ns: int | None = None) -> Any:
            self.polls += 1
            raise AssertionError("no request while a kill marker is pending")

    intake = Intake()
    poller = cli.GithubPoller(kit.manager, intake, profile="judge", poll_s=30.0,
                              kill_flag=KillFlag(), say=lambda _t: None, err=lambda _t: None)
    kit.manager.kill_engaged = lambda: False  # type: ignore[method-assign]  # the race
    _marker(kit.stop_file.parent)
    with pytest.raises(KillEngaged):
        poller.poll_and_submit()
    assert intake.polls == 0
