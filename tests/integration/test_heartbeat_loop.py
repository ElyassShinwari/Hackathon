# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-05 (l), dynamic half, and the re-check items N1, N2 and N4 (16 L-I13, L-I37, L-J2).

The heartbeat is a task on the run's own event loop: a blocked loop stops the beats and the
watchdog's stall check fires; every blocking call of the run's coroutine runs off the loop. The
static half is `tests/unit/test_offloop_static.py`.

SCRIPTED FAULT INJECTION (L-J9): test results only, never a measurement."""

from __future__ import annotations

import asyncio
import sys
import threading
import time
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_matrix_components import (  # noqa: E402
    _contract,  # noqa: F401 - the autouse fixture of the matrix tests
    fixed_script,
    make_harness,
)

from sentinel.domain.events import EventType  # noqa: E402
from sentinel.domain.run import KillScope, Outcome, RunState  # noqa: E402
from sentinel.llm.scripted import ScriptedHang, ScriptedModel  # noqa: E402

pytestmark = pytest.mark.usefixtures("_contract")

try:  # P4-02's watchdog, once it is on main: its public check, unchanged
    from sentinel.killswitch.watchdog import Watchdog, WatchedRun
except ImportError:  # until then, a stand-in with the same contract (P4-02 `Watchdog.check`)
    from dataclasses import dataclass

    @dataclass(frozen=True)
    class WatchedRun:  # type: ignore[no-redef]
        run_id: str
        registered_mono_ns: int
        last_beat_mono_ns: int | None
        heartbeats: bool
        max_wall_seconds: float | None
        active: bool = True

    @dataclass(frozen=True)
    class _Finding:
        scope: KillScope
        run_id: str | None
        reason: str

    class Watchdog:  # type: ignore[no-redef]
        """P4-02's stalled-loop rule: every watched active run's last beat (or its
        registration) older than the stale threshold -> one GLOBAL finding."""

        def __init__(self, *, stale_after_s: float, allow_short_for_tests: bool = False,
                     wall_grace_s: float = 30.0) -> None:
            self.stale_after_s = stale_after_s

        def check(self, runs, now_mono_ns):
            watched = [r for r in runs if r.active
                       and (r.heartbeats or r.last_beat_mono_ns is not None)]
            stale = int(self.stale_after_s * 1e9)
            if watched and all(now_mono_ns - (r.last_beat_mono_ns or r.registered_mono_ns)
                               > stale for r in watched):
                return [_Finding(KillScope.GLOBAL, None, "stalled event loop")]
            return []


class BeatKillSwitch:
    """The kill switch's surface the run uses, with P4-02's `heartbeat(run_id)`: in-memory
    monotonic marks, no I/O. It never kills; the watchdog thread below only records."""

    def __init__(self, **_: object) -> None:
        self.lock = threading.Lock()
        self.registered: dict[str, int] = {}
        self.beats: dict[str, list[int]] = {}

    def register_run(self, registration) -> None:
        with self.lock:
            self.registered[registration.run_id] = time.monotonic_ns()
            self.beats[registration.run_id] = []

    def unregister_run(self, run_id: str) -> None:
        with self.lock:
            self.registered.pop(run_id, None)

    def heartbeat(self, run_id: str) -> None:
        with self.lock:
            self.beats.setdefault(run_id, []).append(time.monotonic_ns())

    def wait_done(self, timeout: float | None = None):
        time.sleep(min(timeout or 0.0, 0.05))
        return None

    def watched(self) -> list[WatchedRun]:
        with self.lock:
            return [WatchedRun(run_id=r, registered_mono_ns=at,
                               last_beat_mono_ns=(self.beats[r][-1] if self.beats[r] else None),
                               heartbeats=True, max_wall_seconds=None)
                    for r, at in self.registered.items()]


def _watch(switch: BeatKillSwitch, watchdog: Watchdog, stop: threading.Event,
           found: list[int]) -> threading.Thread:
    """The kill thread's timer: the watchdog's check every 20 ms, outside the run's loop."""

    def loop() -> None:
        while not stop.is_set():
            now = time.monotonic_ns()
            if any(f.scope is KillScope.GLOBAL for f in watchdog.check(switch.watched(), now)):
                found.append(now)
            time.sleep(0.02)

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    return thread


class _SlowHealth:
    """A slow sandbox health check, off the loop (the run calls it through `to_thread`), so the
    run beats a few times before the stall."""

    def __init__(self, inner, seconds: float) -> None:
        self._inner, self._seconds = inner, seconds

    def health_check(self, run_id=None):
        time.sleep(self._seconds)
        return self._inner.health_check(run_id)

    def __getattr__(self, name):
        return getattr(self._inner, name)


def _stall_at_first_d14_check(h, block) -> dict:
    """Replace the D14 check, a synchronous in-memory step that runs ON the run's loop, with one
    whose first call runs `block()` there first."""
    real = h.orch._d14_check  # noqa: SLF001
    seen: dict = {"thread": None}

    def stalled(run_id):
        if seen["thread"] is None:
            seen["thread"] = threading.get_ident()
            seen["start"] = time.monotonic_ns()
            block()
            seen["end"] = time.monotonic_ns()
        return real(run_id)

    h.orch._d14_check = stalled  # noqa: SLF001
    return seen


def _spin(seconds: float) -> None:
    """A CPU-bound call: it never yields to the event loop."""
    end = time.monotonic() + seconds
    n = 0
    while time.monotonic() < end:
        n = (n * 31 + 7) % 1_000_003


def test_n1_a_cpu_bound_block_on_the_run_loop_stops_the_beats_and_the_watchdog_fires(tmp_path):
    """Test (1): a 2 s CPU-bound call on the run's own loop. No tick runs while it blocks, so
    the beats the kill switch receives stop, and the watchdog's stalled-loop check (stale
    threshold 1 s for the test) fires during the block and never before it (L-I13, L-I37)."""
    holder: dict = {}

    def factory(**kwargs):
        holder["switch"] = BeatKillSwitch(**kwargs)
        return holder["switch"]

    h = make_harness(tmp_path, heartbeat=0.1, kill_switch_factory=factory)
    switch: BeatKillSwitch = holder["switch"]
    h.orch._sandbox = _SlowHealth(h.orch._sandbox, 0.6)  # noqa: SLF001
    seen = _stall_at_first_d14_check(h, lambda: _spin(2.0))
    stop, found = threading.Event(), []
    watcher = _watch(switch, Watchdog(stale_after_s=1.0, allow_short_for_tests=True), stop, found)
    try:
        run_id, outcome = h.run(fixed_script())
    finally:
        stop.set()
        watcher.join(5)
    assert outcome is Outcome.FIXED, h.outcome_event(run_id)
    assert seen["thread"] == threading.get_ident()  # the block ran on the run's loop thread
    beats = switch.beats[run_id]
    start, end = seen["start"], seen["end"]
    assert len([b for b in beats if b < start]) >= 3, beats  # it beat before the block
    assert [b for b in beats if start + 150_000_000 < b < end] == []  # none while blocked
    assert any(b > end for b in beats)  # and again once the loop was free
    gaps = [(b - a) / 1e9 for a, b in zip(beats, beats[1:], strict=False)]
    assert max(gaps) >= 1.8, max(gaps)
    assert found, "the watchdog never saw the stall"
    last_before = max(b for b in beats if b < start)
    assert min(found) > last_before + 1_000_000_000  # only once the beats were 1 s stale
    assert min(found) < end + 200_000_000  # and while the loop was blocked
    assert all(f > start for f in found)  # never before the block


def test_n1_test3_the_reviewers_stalled_loop_reproducer_now_stops_the_beats(tmp_path):
    """Test (3), the reviewer's reproducer (P4-05r re-check N1): the run's own loop is blocked
    for 2 s by a synchronous sleep at the first D14 check. It printed 23 ticks with a 0.10 s
    maximum gap. Now the stall runs on the loop that also runs the heartbeat, so the ticks
    stop for the whole block: a gap of at least the block (L-I37: "a blocked loop does").
    The one addition is a 0.5 s health check off the loop, so the run beats before the stall
    (the first D14 check comes about 40 ms into the run, before the first 0.1 s tick)."""
    h = make_harness(tmp_path, heartbeat=0.1)
    h.orch._sandbox = _SlowHealth(h.orch._sandbox, 0.5)  # noqa: SLF001
    kept: dict[str, list[float]] = {}

    class KeepTicks(dict):
        def setdefault(self, key, default=None):
            return kept.setdefault(key, default if default is not None else [])

        def pop(self, key, default=None):
            return default

    h.orch._ticks = KeepTicks()  # noqa: SLF001
    seen = _stall_at_first_d14_check(h, lambda: time.sleep(2.0))
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.FIXED, h.outcome_event(run_id)
    assert seen["thread"] == threading.get_ident()  # on the loop, as the reviewer meant it
    (ticks,) = kept.values()
    gaps = [b - a for a, b in zip(ticks, ticks[1:], strict=False)]
    assert max(gaps) >= 1.9, max(gaps)  # the reviewer saw 0.10 s here
    blocked = [t for t in ticks if seen["start"] / 1e9 + 0.15 < t < seen["end"] / 1e9]
    assert blocked == []


def test_l_a_long_v3_a_slow_docker_cli_and_slow_host_git_keep_the_period(tmp_path):
    """(l) with stand-ins through the seams: a 1.2 s V3 run, a 0.6 s health check (the Docker
    CLI) and 0.3 s per Workspace diff (host git) all run off the loop, so the tick gaps stay
    under 2 intervals (L-I37; L-J2)."""
    from sentinel.domain.sandbox import SandboxAction

    interval = 0.25
    h = make_harness(tmp_path, heartbeat=interval)
    kept: dict[str, list[float]] = {}

    class KeepTicks(dict):
        def setdefault(self, key, default=None):
            return kept.setdefault(key, default if default is not None else [])

        def pop(self, key, default=None):
            return default

    h.orch._ticks = KeepTicks()  # noqa: SLF001
    h.orch._sandbox = _SlowHealth(h.orch._sandbox, 0.6)  # noqa: SLF001
    h.sandbox.on_run = (lambda request: time.sleep(1.2)
                        if request.action is SandboxAction.V3_SUITE else None)
    workspace = h.orch._workspace  # noqa: SLF001

    class SlowGit:
        def diff(self, ctx, named_paths, *, cancel):
            time.sleep(0.3)
            return workspace.diff(ctx, named_paths, cancel=cancel)

        def __getattr__(self, name):
            return getattr(workspace, name)

    h.orch._workspace = SlowGit()  # noqa: SLF001
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.FIXED, h.outcome_event(run_id)
    (ticks,) = kept.values()
    assert len(ticks) >= 8, len(ticks)  # the run spans about 3 s of slow off-loop calls
    gaps = [b - a for a, b in zip(ticks, ticks[1:], strict=False)]
    assert max(gaps) < 2 * interval, max(gaps)


def _started(h, steps):
    """`start_run`'s set-up, without its `asyncio.run`, so a test can drive `_run_async`."""
    model = ScriptedModel(steps)
    handle = h.orch.create_run(h.work_item(), "judge", model_adapter=model)
    orch, run_id = h.orch, handle.run_id
    slot = h.table.slot(run_id)
    caps = orch._config.profiles[slot.run.profile]  # noqa: SLF001
    orch._register_budget(run_id, Decimal(caps.run_usd), Decimal(caps.day_usd))  # noqa: SLF001
    orch._memory[run_id].llm = orch._llm_factory(slot.run.profile, model)  # noqa: SLF001
    h.table.start_clock(run_id)
    return run_id, model


def test_n2_cancelling_the_outer_task_stops_the_run(tmp_path):
    """N2: the task that runs `_run_async` is cancelled while the run's model call is in flight
    (asyncio's own SIGINT path when no kill switch is armed). The run stops: its token is
    cancelled, the in-flight call is cancelled, nothing else is sent, and it ends CANCELLED."""
    h = make_harness(tmp_path)
    run_id, model = _started(h, [ScriptedHang()])

    async def scenario():
        outer = asyncio.create_task(h.orch._run_async(run_id))  # noqa: SLF001
        await asyncio.wait_for(model.in_flight.wait(), 10)
        outer.cancel()
        return await outer

    end, registered = asyncio.run(scenario())
    assert end.outcome is Outcome.CANCELLED
    assert h.table.cancellation_token(run_id).is_cancelled()
    assert model.cancelled_calls == 1 and len(model.requests) == 1
    outcome = h.orch._terminate(run_id, end, registered=registered)  # noqa: SLF001
    assert outcome is Outcome.CANCELLED
    assert h.of_type(run_id, "trace.closed")


def test_n4_closing_the_beats_waits_for_the_beat_in_flight_and_refuses_later_ones(tmp_path):
    """N4: `_terminate` closes the beats under the beat lock before any terminal record. A beat
    whose write is still in flight is waited for, however long its write takes (no fixed
    bound to outlive), and a beat after the close writes nothing."""
    h = make_harness(tmp_path)
    handle = h.orch.create_run(h.work_item(), "judge", model_adapter=ScriptedModel([]))
    run_id = handle.run_id
    inside, release = threading.Event(), threading.Event()
    real_write = h.orch._write  # noqa: SLF001

    def slow_write(rid, state, etype, *rest):
        if etype is EventType.HEARTBEAT:
            inside.set()
            assert release.wait(10)
        return real_write(rid, state, etype, *rest)

    h.orch._write = slow_write  # noqa: SLF001
    beat = threading.Thread(target=h.orch._persist_beat, args=(run_id,))  # noqa: SLF001
    beat.start()
    assert inside.wait(10)
    closed = threading.Event()
    closer = threading.Thread(
        target=lambda: (h.orch._close_beats(run_id), closed.set()))  # noqa: SLF001
    closer.start()
    assert not closed.wait(0.5)  # the close waits for the beat that is writing
    release.set()
    beat.join(10)
    assert closed.wait(10)
    closer.join(10)
    count = len(h.of_type(run_id, "heartbeat"))
    assert count == 1
    h.orch._persist_beat(run_id)  # noqa: SLF001 - after the close
    assert len(h.of_type(run_id, "heartbeat")) == count


def test_n4_no_heartbeat_record_after_the_terminal_ones(tmp_path):
    """N4 through a whole run: every beat's run-record save is slow (0.3 s), so beats are
    nearly always in flight. No heartbeat event follows `run.outcome`, every beat save ended
    before the terminal ENDED save began, and the index ends with the ENDED run."""
    h = make_harness(tmp_path, heartbeat=0.05)
    real_index = h.orch._index  # noqa: SLF001
    local = threading.local()
    saves: list[tuple[RunState, bool, float, float]] = []
    real_persist = h.orch._persist_beat  # noqa: SLF001

    def persist(run_id):
        local.beat = True
        try:
            real_persist(run_id)
        finally:
            local.beat = False

    class Index:
        def save_run(self, run):
            beat = getattr(local, "beat", False)
            began = time.monotonic()
            if beat:
                time.sleep(0.3)
            real_index.save_run(run)
            saves.append((run.state, beat, began, time.monotonic()))

        def __getattr__(self, name):
            return getattr(real_index, name)

    h.orch._persist_beat = persist  # noqa: SLF001
    h.orch._index = Index()  # noqa: SLF001
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.FIXED, h.outcome_event(run_id)
    assert any(beat for _, beat, _, _ in saves)
    terminal = [began for state, beat, began, _ in saves if state is RunState.ENDED and not beat]
    assert terminal
    assert max(ended for _, beat, _, ended in saves if beat) <= min(terminal)
    assert saves[-1][0] is RunState.ENDED and not saves[-1][1]
    types = h.types(run_id)
    assert "heartbeat" not in types[types.index("run.outcome"):]
    assert real_index.read_run(run_id).state is RunState.ENDED
