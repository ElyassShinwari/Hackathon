# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10a item 9 (P4-02r N1): a startup never undoes a rearm. A global kill marker whose kill
a human rearmed AFTER it was requested is only finished and cleared; one whose record was never
engaged, or was rearmed only before that kill, is engaged again (fail closed, P4-02r L4). Fakes
only; no real host-level STOP file (L-K17)."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sentinel.domain.common import Actor
from sentinel.domain.run import KillChannel, KillScope, KillSwitchRecord
from sentinel.killswitch.kill_path import ns_to_datetime
from sentinel.killswitch.reconciler import (
    MarkerContent,
    OpenRun,
    new_marker_path,
    reconcile_startup,
)
from support.faults.kill_fakes import KillRig


class _Runs:
    def open_runs(self) -> list[OpenRun]:
        return []

    def recover_interrupted(self, run_id: str, reaped: tuple[str, ...]) -> object:
        return None

    def cancel_queued_run(self, run_id: str) -> object:
        return None


def _marker(rig: KillRig, requested_ns: int) -> Path:
    path = new_marker_path(rig.data_dir, requested_ns)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    content = MarkerContent(
        scope=KillScope.GLOBAL, run_id=None, channel=KillChannel.DASHBOARD,
        actor=Actor.OPERATOR, requested_at_ns=requested_ns,
    )  # fmt: skip
    path.write_text(content.model_dump_json())
    return path


def _rearmed(engaged_at: datetime, rearmed_at: datetime) -> KillSwitchRecord:
    return KillSwitchRecord(
        scope=KillScope.GLOBAL, engaged=False, reason="an earlier kill", actor=Actor.OPERATOR,
        channel=KillChannel.CLI, engaged_at=engaged_at, rearmed_at=rearmed_at,
        rearmed_by=KillChannel.CLI,
    )  # fmt: skip


def _startup(rig: KillRig):  # type: ignore[no-untyped-def]
    return reconcile_startup(
        reaper=rig.killer, ledger_reader=rig.ledger, state_store=rig.store,
        event_sink=rig.sink, runs=_Runs(), stop_file=rig.stop_file,
    )  # fmt: skip


def test_a_rearm_after_the_marker_is_never_undone(tmp_path: Path) -> None:
    rig = KillRig(tmp_path)
    requested = time.time_ns() - 60_000_000_000  # the dead process's kill, 60 s ago
    marker = _marker(rig, requested)
    rearm = datetime.now(UTC) - timedelta(seconds=10)  # the human rearmed after it
    record = _rearmed(ns_to_datetime(requested), rearm)
    rig.store.record = record
    result = _startup(rig)
    assert not marker.exists(), "the marker is finished and cleared"
    assert result.unfinished_kill_finished
    assert rig.store.record is record and not record.engaged, "the rearm stands, untouched"


def test_a_rearm_before_the_marker_does_not_hide_the_later_kill(tmp_path: Path) -> None:
    rig = KillRig(tmp_path)
    earlier = datetime.now(UTC) - timedelta(minutes=5)
    rig.store.record = _rearmed(earlier - timedelta(minutes=1), earlier)  # an older kill's rearm
    requested = time.time_ns() - 30_000_000_000  # a later kill whose record never landed
    marker = _marker(rig, requested)
    result = _startup(rig)
    assert not marker.exists()
    assert rig.store.record is not None and rig.store.record.engaged, "KS-I5: engaged again"
    assert result.kill_engaged


def test_no_record_at_all_still_re_engages(tmp_path: Path) -> None:
    rig = KillRig(tmp_path)
    _marker(rig, time.time_ns() - 5_000_000_000)
    _startup(rig)
    assert rig.store.record is not None and rig.store.record.engaged
