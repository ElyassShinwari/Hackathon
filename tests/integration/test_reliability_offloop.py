# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-05 (l), (m): blocking calls run off the loop thread, and kill-caused errors and other
unhandled exceptions end the run the right way (16 L-I36, L-I37, L-J2).

SCRIPTED FAULT INJECTION (L-J9): test results only."""

from __future__ import annotations

import secrets
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_matrix_components import (  # noqa: E402
    _contract,  # noqa: F401 - the autouse fixture of the matrix tests
    fixed_script,
    make_harness,
    rig,
)

from sentinel.domain.actions import CodeAction  # noqa: E402
from sentinel.domain.run import Outcome  # noqa: E402
from support.faults.forge_faults import Before, ForgeFaults, Slow  # noqa: E402

pytestmark = pytest.mark.usefixtures("_contract")


def test_blocking_calls_leave_the_heartbeat_running(tmp_path):
    """A slow ledger read and a slow forge step (stand-ins through the seams) run off the loop
    thread, so the per-run heartbeat keeps its period (L-I37; L-J2)."""
    h = make_harness(tmp_path, heartbeat=0.1)
    real = h.orch._ledger  # noqa: SLF001

    class SlowLedger:
        def entries_for_run(self, run_id):
            time.sleep(1.2)
            return real.entries_for_run(run_id)

        def __getattr__(self, name):
            return getattr(real, name)

    h.orch._ledger = SlowLedger()  # noqa: SLF001
    h.orch._forge = ForgeFaults(  # noqa: SLF001
        h.forge, {CodeAction.PUSH_BRANCH: [Slow(lambda: time.sleep(1.0))]})
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.FIXED, h.outcome_event(run_id)
    beats = [e for e in h.events(run_id) if e["type"] == "heartbeat"]
    assert len(beats) >= 8, len(beats)  # 2.2 s of blocking calls at 0.1 s; a stalled loop gives 0
    times = [datetime.fromisoformat(str(e["ts"]).replace("Z", "+00:00")) for e in beats]
    gaps = [(b - a).total_seconds() for a, b in zip(times, times[1:], strict=False)]
    assert max(gaps) < 0.9, max(gaps)  # no gap as long as either blocking call


def test_an_error_caused_by_the_kill_writes_no_error_outcome(tmp_path):
    """After the token is set, a failure of the forge call (a closed stream, a killed container)
    ends the run CANCELLED, never ERROR (L-I36)."""
    h = make_harness(tmp_path)

    def kill() -> None:
        for run_id in list(h.orch._memory):  # noqa: SLF001
            h.table.cancellation_token(run_id).cancel("kill")

    h.orch._forge = ForgeFaults(h.forge, {CodeAction.COMMIT: [Slow(kill)]})  # noqa: SLF001
    original = h.forge.commit

    def failing_commit(request, *, permit, cancel):
        original(request, permit=permit, cancel=cancel)
        raise OSError("stream closed by the kill")

    h.forge.commit = failing_commit  # the effect ran, then the kill closed the stream
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.CANCELLED
    assert not [e for e in h.events(run_id) if e["type"] == "run.outcome"
                and e["data"]["outcome"] == "ERROR"]


def test_any_other_unhandled_exception_ends_error_and_leaks_no_secret(tmp_path):
    fake = "leak-" + secrets.token_hex(16)  # a runtime-generated fake, never committed
    h, _, _, _ = rig(tmp_path, {CodeAction.COMMIT: [Before(RuntimeError(fake))]})
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.ERROR
    assert fake not in h.writer.layout.trace_path(run_id).read_text()
    reports = [p.read_text() for p in Path(h.config.report_dir).rglob("*") if p.is_file()]
    assert reports and not any(fake in text for text in reports)


class _KeepTicks(dict):
    """`_ticks` that keeps each run's list after the heartbeat ends, so a test can read it."""

    def pop(self, key, default=None):  # noqa: D401
        return default


def test_a_busy_events_database_does_not_stall_the_heartbeat_timer(tmp_path):
    """A second connection holds `BEGIN IMMEDIATE` on the events database for 3 s: event writes
    wait, but the per-run heartbeat timer keeps its period (L-I37; L-J2; review M1)."""
    import sqlite3
    import threading

    interval = 0.25
    h = make_harness(tmp_path, heartbeat=interval)
    h.orch._ticks = _KeepTicks()  # noqa: SLF001
    locked = threading.Event()

    def hold_lock() -> None:
        conn = sqlite3.connect(h.writer.layout.db_path, isolation_level=None, timeout=10)
        conn.execute("BEGIN IMMEDIATE")
        locked.set()
        time.sleep(3.0)
        conn.execute("ROLLBACK")
        conn.close()

    holder = threading.Thread(target=hold_lock)
    real_health = h.orch._sandbox.health_check  # noqa: SLF001

    class LockingSandbox:
        """Takes the database lock as the run starts (its first call is the health check)."""

        def __getattr__(self, name):
            return getattr(h.sandbox, name)

        def health_check(self, run_id=None):
            if not locked.is_set():
                holder.start()
                assert locked.wait(10)
            return real_health(run_id)

    h.orch._sandbox = LockingSandbox()  # noqa: SLF001
    run_id, outcome = h.run(fixed_script())
    holder.join()
    assert outcome is Outcome.FIXED, h.outcome_event(run_id)
    (ticks,) = h.orch._ticks.values()  # noqa: SLF001
    assert len(ticks) >= 8, len(ticks)  # the run spans the 3 s lock
    gaps = [b - a for a, b in zip(ticks, ticks[1:], strict=False)]
    assert max(gaps) < 2 * interval, max(gaps)
    beats = [e for e in h.events(run_id) if e["type"] == "heartbeat"]
    assert beats  # the beats are written once the database is free again
