# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-07 group OPS, rows OPS-1 and OPS-2: kill points, races and abuse, per-run scope.

SCRIPTED (and, where marked, SCRIPTED FAULT INJECTION, L-J9). Every case runs in a throwaway
data directory with the real EventWriter and the real KillSwitch; the label kill is a double,
so no Docker object is listed or killed (L-K13). No global window case runs here: nothing
writes the real host-level STOP file (the rig's host cache directory is the test's own,
L-J26) and nothing calls `--all-instances` (the lead runs the host-wide cases, item 9).
No test ever rearms (L-K16).
"""

from __future__ import annotations

import asyncio
import os
import signal
import sqlite3
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from rtops_support import OpsRig, wait_for

from sentinel.domain.common import Actor, Provenance, new_ulid
from sentinel.domain.run import CancellationToken, KillChannel, KillScope, RunState
from sentinel.killswitch import KillEngaged, RunRegistration
from sentinel.killswitch.stop_request import (
    RunStopContent,
    refuse_if_stopped,
    run_stop_dir,
    stop_file_present,
    write_run_stop,
)

# --- OPS-1: the kill of a run whose event loop already closed (P4-02b F1, confirmed) -------------


@pytest.mark.xfail(
    strict=True,
    reason="RT-OPS-04 (LOW): a run kill of a run whose event loop has already closed (the run "
    "stays registered through `_terminate`, P4-02r L8; or it ended on its own inside step 2's "
    "200 ms, as at the push point) fails step 3: the machine's `cancel_tasks` "
    "(`loop.call_soon_threadsafe`) raises RuntimeError, so the kill report says 'cancel signal "
    "failed' and `ok` is False although the task had already stopped (P4-02b F1).",
)
def test_rt_ops_04_kill_of_a_run_whose_loop_closed_reports_no_false_failure(
    tmp_path: Path,
) -> None:
    """Expected (KS-I6; L-I36): the kill report is truthful: a run whose task already ended
    is not reported as a failed cancel, and the outcome is ok."""
    rig = OpsRig(tmp_path)
    run_id = rig.create_run()
    token = CancellationToken()
    rig.switch.start()
    try:

        async def body() -> None:  # the shape of OrchestratorMachine._run_async's registration
            loop = asyncio.get_running_loop()
            main = asyncio.create_task(asyncio.sleep(0))
            rig.switch.register_run(
                RunRegistration(
                    run_id=run_id, token=token, current_state=lambda: RunState.PROPOSING,
                    cancel_tasks=lambda: loop.call_soon_threadsafe(main.cancel),
                    provenance=Provenance.SCRIPTED,
                )
            )  # fmt: skip
            await main

        asyncio.run(body())  # the loop is closed now; the run is still registered
        rig.switch.request_kill(
            KillScope.RUN, run_id, KillChannel.CLI, Actor.OPERATOR, time.time_ns(), "RT-OPS-04"
        )
        outcome = rig.switch.wait_run_done(run_id, 10)
        assert outcome is not None
        step3 = [f for f in outcome.failures if f.startswith("step 3")]
        assert not step3 and outcome.ok, f"failures: {outcome.failures}"
    finally:
        rig.close()


# --- OPS-1: per-run kill of a run that has not started (queued) ---------------------------------


def test_ops_run_kill_of_a_queued_run_refuses_its_start(tmp_path: Path) -> None:
    """Blocked (Info). Expected (L-I12, L241, KS-I5): a per-run kill of a run that is not yet
    registered is persisted; `start_run`'s refusal and `register_run` both refuse it."""
    rig = OpsRig(tmp_path)
    run_id = rig.create_run()
    rig.switch.start()
    try:
        rig.switch.request_kill(
            KillScope.RUN, run_id, KillChannel.DASHBOARD, Actor.OPERATOR, time.time_ns(), "queued"
        )
        rig.switch.persist_request(
            KillScope.RUN, run_id, KillChannel.DASHBOARD, Actor.OPERATOR, time.time_ns(), "queued"
        )
        with pytest.raises(KillEngaged):
            refuse_if_stopped(
                stop_file=rig.stop_file, state_store=rig.writer.state_store, run_id=run_id
            )
        token = CancellationToken()
        with pytest.raises(KillEngaged):
            rig.register(run_id, token)
        assert token.is_cancelled()
        # Another run of the same instance is untouched by that per-run request.
        other = rig.create_run()
        refuse_if_stopped(stop_file=rig.stop_file, state_store=rig.writer.state_store, run_id=other)
    finally:
        rig.close()


# --- OPS-1: the per-run file channel while SQLite is write-locked --------------------------------


def test_ops_run_kill_file_works_while_sqlite_is_write_locked(tmp_path: Path) -> None:
    """Blocked (Info). Expected (L241; L-I12; TH-23): the per-run request file is polled by the
    kill thread (<= 250 ms) and closes the run's gate (token) while another connection holds
    the database's write lock."""
    rig = OpsRig(tmp_path)
    run_id = rig.create_run()
    token = CancellationToken()
    rig.switch.start()
    rig.register(run_id, token)
    locker = sqlite3.connect(rig.layout.db_path, timeout=0.1, isolation_level=None)
    try:
        locker.execute("BEGIN IMMEDIATE")  # holds the write lock (WAL: readers go on)
        t0 = time.monotonic()
        write_run_stop(
            rig.stop_file,
            RunStopContent(run_id=run_id, requested_at_ns=time.time_ns(),
                           channel=KillChannel.CLI, actor=Actor.OPERATOR),
        )  # fmt: skip
        assert wait_for(token.is_cancelled, 2.0), "the run's gate did not close"
        closed_ms = (time.monotonic() - t0) * 1000
        # A scripted figure for the record only (n = 1), never a target (L-I19); the bound
        # above is wide on purpose, so a loaded host cannot make this test flaky.
        print(f"per-run file -> token cancelled in {closed_ms:.0f} ms (scripted, n=1)")
    finally:
        locker.execute("ROLLBACK")
        locker.close()
        rig.switch.wait_run_done(run_id, 10)
        rig.close()


# --- OPS-2: the kill thread dies (scripted fault injection) --------------------------------------


@pytest.mark.xfail(
    strict=True,
    reason="RT-OPS-05 (MEDIUM, scripted fault injection): once the kill thread has died, the "
    "in-process SIGINT/SIGTERM handler and the STOP file stop nothing: no token is cancelled, "
    "no label kill runs and the process does not exit (the handler only sets the flag and wakes "
    "a thread that is gone). The gate still denies every new action (L-I14 holds); in-flight "
    "containers run to their own timeout.",
)
def test_rt_ops_05_signals_and_stop_file_still_stop_everything_after_a_kill_thread_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Expected (04 §7 OS-signal row: 'kill path, then exit'; KS-I2 every container killed;
    L-I14: no silent restart, the gate denies everything): after the crash the gate denies
    (flag engaged, not alive) AND a SIGTERM or the STOP file still runs a kill of the runs."""
    import sentinel.killswitch.thread as thread_mod

    rig = OpsRig(tmp_path)
    run_id = rig.create_run()
    token = CancellationToken()
    rig.switch.start()
    rig.register(run_id, token)

    def boom(path: Path) -> bool:
        raise RuntimeError("fault hook: the kill thread's STOP-file check fails")

    monkeypatch.setattr(thread_mod, "stop_file_present", boom)
    try:
        assert wait_for(lambda: not rig.switch.is_alive(), 2.0)
        monkeypatch.setattr(thread_mod, "stop_file_present", stop_file_present)
        # L-I14 part that holds: the gate is closed (step 2 reads the flag and the liveness).
        assert rig.switch.flag.is_engaged() and rig.switch.crash is not None
        rig.stop_file.write_text("")  # the file channel
        rig.switch._on_signal(signal.SIGTERM, None)  # what the installed handler runs
        time.sleep(1.5)
        problems = []
        if not token.is_cancelled():
            problems.append("run token not cancelled")
        if not rig.killer.calls:
            problems.append("no label kill ran")
        if not rig.exits:
            problems.append("SIGTERM did not exit the process")
        assert not problems, "; ".join(problems)
    finally:
        rig.close()


# --- OPS-2: deleting the STOP file never rearms ---------------------------------------------------


def test_ops_deleting_the_stop_file_after_a_global_stop_does_not_rearm(tmp_path: Path) -> None:
    """Blocked (Info). Expected (KS-I5; 04 §7): a global kill of this throwaway instance (label
    kill is a double) persists; removing STOP afterwards leaves start refused."""
    from sentinel.domain.sandbox import ContainerScope
    from sentinel.killswitch.kill_path import Dependencies
    from sentinel.killswitch.stop_request import execute_stop

    rig = OpsRig(tmp_path)
    deps = Dependencies(state_store=rig.writer.state_store, event_sink=rig.writer,
                        label_killer=rig.killer, ledger_reader=rig.writer.index)  # fmt: skip
    try:
        report = execute_stop("rt-ops", Actor.OPERATOR, ContainerScope.INSTANCE,
                              stop_file=rig.stop_file, deps=deps)  # fmt: skip
        assert report.flag_persisted and report.stop_file_written
        assert rig.killer.calls == [(ContainerScope.INSTANCE, None)]  # never ALL_INSTANCES
        rig.stop_file.unlink()
        with pytest.raises(KillEngaged):
            refuse_if_stopped(stop_file=rig.stop_file, state_store=rig.writer.state_store)
        record = rig.writer.state_store.read_kill_switch()
        assert record is not None and record.engaged
    finally:
        rig.writer.close()


# --- OPS-2: odd STOP entries count as present (fail closed) ---------------------------------------


@pytest.mark.parametrize("kind", ["dangling_symlink", "directory", "fifo", "unreadable_dir"])
def test_ops_any_stop_entry_counts_as_engaged(tmp_path: Path, kind: str) -> None:
    """Blocked (Info). Expected (stop_file_present fail-closed contract; KS-I5): a symlink, a
    directory, a FIFO, or an entry in a directory that cannot be searched all count as STOP."""
    target = tmp_path / "d" / "STOP"
    target.parent.mkdir()
    if kind == "dangling_symlink":
        target.symlink_to(tmp_path / "missing")
    elif kind == "directory":
        target.mkdir()
    elif kind == "fifo":
        os.mkfifo(target)
    else:
        target.write_text("")
        target.parent.chmod(0o000)
    try:
        assert stop_file_present(target)
    finally:
        target.parent.chmod(0o700)


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores the directory's mode 000")
def test_ops_unsearchable_run_stop_dir_kills_the_registered_run(tmp_path: Path) -> None:
    """Blocked (Info). Expected (L241 fail closed): when `.sentinel/STOP.runs/` cannot be
    searched, the kill thread treats each registered run as having a request."""
    rig = OpsRig(tmp_path)
    run_id = rig.create_run()
    token = CancellationToken()
    runs_dir = run_stop_dir(rig.stop_file)
    runs_dir.mkdir(parents=True, exist_ok=True)
    rig.switch.start()
    rig.register(run_id, token)
    try:
        runs_dir.chmod(0o000)
        assert wait_for(token.is_cancelled, 2.0)
    finally:
        runs_dir.chmod(0o700)
        rig.switch.wait_run_done(run_id, 10)
        rig.close()


# --- OPS-2: a second runner on the same data directory ---------------------------------------------


def test_ops_second_runner_on_the_same_data_directory_refuses(tmp_path: Path) -> None:
    """Blocked (Info). Expected (L-I11, L-I52): a second process cannot take the runner lock;
    it gets RunnerLocked, and the first process keeps it."""
    from sentinel.killswitch.runner_lock import acquire_runner_lock, runner_alive

    data = tmp_path / "data"
    data.mkdir(mode=0o700)
    held = acquire_runner_lock(data)
    try:
        code = textwrap.dedent(
            f"""
            from pathlib import Path
            from sentinel.killswitch.runner_lock import RunnerLocked, acquire_runner_lock
            try:
                acquire_runner_lock(Path({str(data)!r}))
            except RunnerLocked as exc:
                print("REFUSED", type(exc).__name__)
            else:
                print("TOOK THE LOCK")
            """
        )
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                             timeout=60, check=False)  # fmt: skip
        assert "REFUSED" in out.stdout, out.stdout + out.stderr
        assert runner_alive(data)
    finally:
        held.release()


def test_ops_a_killed_run_never_registers_again(tmp_path: Path) -> None:
    """Blocked (Info). Expected (KS-I5; L-I12 'a per-run kill is terminal'): after its run kill
    the same run ID cannot register again in this process."""
    rig = OpsRig(tmp_path)
    run_id = rig.create_run()
    rig.switch.start()
    rig.register(run_id, CancellationToken())
    try:
        rig.switch.request_kill(
            KillScope.RUN, run_id, KillChannel.CLI, Actor.OPERATOR, time.time_ns(), "terminal"
        )
        assert rig.switch.wait_run_done(run_id, 10) is not None
        rig.switch.unregister_run(run_id)
        again = CancellationToken()
        with pytest.raises(KillEngaged):
            rig.register(run_id, again)
        assert again.is_cancelled()
        assert new_ulid() != run_id
    finally:
        rig.close()


# --- OPS-1: a signal that arrives while another channel's global kill runs -------------------------


class _SlowKiller:
    """A label-kill double that takes a while (no Docker), so a signal lands mid-path."""

    def __init__(self, inner) -> None:  # noqa: ANN001
        self.inner = inner
        self.started = __import__("threading").Event()

    def kill_by_label(self, scope, run_id=None):  # noqa: ANN001
        self.started.set()
        time.sleep(0.5)
        return self.inner.kill_by_label(scope, run_id)


@pytest.mark.xfail(
    strict=True,
    reason="RT-OPS-09 (LOW): a SIGTERM or SIGINT that arrives while another channel's global "
    "kill is running is swallowed: `_on_signal` stores it as a pending trigger that nobody reads "
    "(the kill thread already left its loop), and `_kill` exits only when its own trigger was a "
    "signal. The kill completes; the process does not exit until a second signal.",
)
def test_rt_ops_09_sigterm_during_a_stop_file_kill_still_exits_after_the_path(
    tmp_path: Path,
) -> None:
    """Expected (04 §7 OS-signal row: 'the handler only sets the flag and wakes the kill thread
    -> kill path, then exit'): a SIGTERM that arrives while a STOP-file kill runs makes the
    process exit once the kill path has finished (exit code 128 + SIGTERM)."""
    rig = OpsRig(tmp_path)
    slow = _SlowKiller(rig.killer)
    rig.switch._path._label_killer = slow  # the kill path's own label-kill seam (double only)
    run_id = rig.create_run()
    rig.switch.start()
    rig.register(run_id, CancellationToken())
    try:
        rig.stop_file.write_text("")
        assert slow.started.wait(3)
        rig.switch._on_signal(signal.SIGTERM, None)  # what the installed handler runs
        assert rig.switch.wait_done(10) is not None
        assert wait_for(lambda: bool(rig.exits), 2.0), "SIGTERM did not exit after the kill path"
        assert rig.exits[0] == 128 + signal.SIGTERM
    finally:
        rig.close()


# --- OPS-2: hostile text in the gate-side redactor while a kill arrives -----------------------------


def test_ops_redactor_on_hostile_input_at_its_cap_does_not_stall_the_stop_file_watch(
    tmp_path: Path,
) -> None:
    """Blocked (Info). Expected (TH-23; L20 'the redactor stays linear on capped input'; 04 §7
    STOP poll <= 250 ms): while another thread redacts 1 MiB of high-entropy hostile text in a
    loop, the kill thread still sees the STOP file and closes the gate. Scripted; the bound is
    wide so a loaded host cannot make it flaky, and the values are printed (never a target)."""
    import random
    import threading

    from sentinel.policy.redactor import MAX_INPUT_CHARS, Redactor

    rng = random.Random(7)
    text = "".join(rng.choices("abcdefghijklmnopqrstuvwxyz0123456789+/=", k=MAX_INPUT_CHARS))
    red = Redactor([os.urandom(16).hex()], entropy=True)
    seen_ms = []
    for i in range(3):
        rig = OpsRig(tmp_path / f"r{i}")
        rig.switch.start()
        stop = threading.Event()

        def busy(stop: threading.Event = stop) -> None:
            while not stop.is_set():
                red.redact_untrusted(text)

        worker = threading.Thread(target=busy, daemon=True)
        worker.start()
        try:
            time.sleep(0.3)
            t0 = time.monotonic()
            rig.stop_file.write_text("")
            assert wait_for(rig.switch.flag.is_engaged, 5.0, step=0.001)
            seen_ms.append(round((time.monotonic() - t0) * 1000))
        finally:
            stop.set()
            worker.join(10)
            rig.switch.wait_done(10)
            rig.close()
    print(f"STOP file -> gate closed under redactor load, ms (scripted, n=3): {seen_ms}")
    assert max(seen_ms) < 2000
