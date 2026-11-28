# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10a item 1 (matrix F1, K15; 16 L-K14 KILL-5, L-I18): host git subprocesses are registered
with the kill path while they run. A global kill kills every one at step 4, a run kill the ones
its run's gated actions started; a stopped scope starts no new process, and a killed call's next
git process is refused (so a forge's "did the push land?" read after a killed push cannot claim
"absent", D12). Every process here is one this test started (L-K13)."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest

import sentinel.hostgit as hostgit
from sentinel.domain.common import Actor
from sentinel.domain.run import KillChannel, KillScope
from sentinel.hostgit import GitKilled, GitNotStarted, HostGit
from sentinel.killswitch.children import (
    HostCallScope,
    current_host_scope,
    host_call_scope,
    host_processes,
)
from support.faults.kill_fakes import KillRig

DONE_S = 5.0
_SLEEPER = "import time; time.sleep(60)"


def _alive(pid: int) -> bool:
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except OSError:
        return False
    return fields[0] not in ("Z", "X")


def _wait_gone(pid: int, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.02)
    return not _alive(pid)


@pytest.fixture
def sleeping_git(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):  # type: ignore[no-untyped-def]
    """A HostGit whose `resolve_commit` call is replaced, at the process seam, by a sleeper in
    the same session settings (the K15 technique). Yields (git, spawned pids)."""
    git = HostGit(tmp_path / "hostgit")
    spawned: list[int] = []
    real = hostgit._popen

    def popen(argv, **kwargs):  # type: ignore[no-untyped-def]
        if "rev-parse" in argv:
            proc = real([sys.executable, "-I", "-c", _SLEEPER], **kwargs)
            spawned.append(proc.pid)
            return proc
        return real(argv, **kwargs)

    monkeypatch.setattr(hostgit, "_popen", popen)
    yield git, spawned
    for pid in spawned:
        if _alive(pid):
            import os
            import signal

            os.killpg(pid, signal.SIGKILL)


def _in_thread(fn):  # type: ignore[no-untyped-def]
    box: list[BaseException | object] = []

    def run() -> None:
        try:
            box.append(fn())
        except BaseException as exc:  # noqa: BLE001 - the test reads the class
            box.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, box


def _wait_spawned(spawned: list[int]) -> None:
    deadline = time.monotonic() + 10
    while not spawned and time.monotonic() < deadline:
        time.sleep(0.01)
    assert spawned, "the git process never started"


def test_a_global_kill_kills_a_host_git_process_and_its_next_call_is_refused(
    tmp_path: Path, sleeping_git
) -> None:
    git, spawned = sleeping_git
    repo = tmp_path / "repo.git"
    repo.mkdir()
    rig = KillRig(tmp_path / "rig")
    rig.switch.start()
    after: list[BaseException | None] = []

    def call() -> object:
        try:
            return git.resolve_commit(repo, "HEAD")
        except GitKilled:
            # The same call's next git process (a forge's verdict read) starts nothing.
            try:
                git.resolve_tree(repo, "HEAD")
                after.append(None)
            except BaseException as exc:  # noqa: BLE001
                after.append(exc)
            raise

    thread, box = _in_thread(call)
    try:
        _wait_spawned(spawned)
        assert host_processes().live(), "the git process is registered while it runs"
        rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "item 1")
        outcome = rig.switch.wait_done(DONE_S)
        assert outcome is not None
        assert _wait_gone(spawned[0], 3.0), "the git process outlived the kill"
        thread.join(5)
        assert isinstance(box[0], GitKilled), box
        assert isinstance(after[0], GitNotStarted), after
        assert any("host git" in k for k in outcome.host_killed)
        assert "host processes and requests stopped 1" in outcome.steps["containers_killed"].detail
        assert "host git rev-parse" in outcome.report_text
        assert not host_processes().live()
    finally:
        rig.switch.shutdown()


def test_a_run_kill_kills_only_that_runs_gated_git_process(tmp_path: Path, sleeping_git) -> None:
    git, spawned = sleeping_git
    repo = tmp_path / "repo.git"
    repo.mkdir()
    rig = KillRig(tmp_path / "rig")
    rig.switch.start()
    a = rig.add_run()
    b = rig.add_run()

    def in_scope(run_id: str, token):  # type: ignore[no-untyped-def]
        def call() -> object:
            with host_call_scope(run_id, token.is_cancelled):
                return git.resolve_commit(repo, "HEAD")

        return call

    ta, box_a = _in_thread(in_scope(a.run_id, a.token))
    _wait_spawned(spawned)
    tb, box_b = _in_thread(in_scope(b.run_id, b.token))
    deadline = time.monotonic() + 10
    while len(spawned) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(spawned) == 2
    pid_a, pid_b = spawned
    try:
        rig.switch.request_kill(
            KillScope.RUN, a.run_id, KillChannel.CLI, Actor.OPERATOR, time.time_ns(), "item 1"
        )
        outcome = rig.switch.wait_run_done(a.run_id, DONE_S)
        assert outcome is not None
        assert _wait_gone(pid_a, 3.0), "run A's git process outlived its run kill"
        ta.join(5)
        assert isinstance(box_a[0], GitKilled), box_a
        time.sleep(0.2)
        assert _alive(pid_b), "a run kill touched another run's git process"
        assert len(outcome.host_killed) == 1
        # A's token is cancelled: a new gated git call of run A starts nothing.
        with host_call_scope(a.run_id, a.token.is_cancelled), pytest.raises(GitNotStarted):
            git.resolve_tree(repo, "HEAD")
    finally:
        host_processes().kill_run(b.run_id)
        tb.join(5)
        rig.switch.shutdown()


def test_a_process_registered_after_the_sweep_is_killed_at_once(tmp_path: Path) -> None:
    """The race the gate's scope closes: the kill's step 1 stops the scope before its step 4
    sweep, so a process that registers after the sweep is killed at registration."""
    import subprocess

    stopped = threading.Event()
    with host_call_scope("01M8A0000000000000000000AA", stopped.is_set) as scope:
        stopped.set()  # step 1 already happened
        proc = subprocess.Popen(
            [sys.executable, "-I", "-c", _SLEEPER], start_new_session=True
        )
        try:
            with pytest.raises(Exception, match="stopped"):
                host_processes().register(proc, "late", scope)
            assert proc.wait(5) is not None
            assert proc.returncode < 0
        finally:
            if proc.returncode is None:
                proc.kill()
                proc.wait()


def test_a_stopped_scope_starts_no_process_and_outside_scopes_are_per_thread(
    tmp_path: Path,
) -> None:
    git = HostGit(tmp_path / "hostgit")
    repo = tmp_path / "repo.git"
    repo.mkdir()
    with host_call_scope("01M8A0000000000000000000AB", lambda: True), pytest.raises(
        GitNotStarted
    ):
        git.resolve_commit(repo, "HEAD")
    # Outside the gate each thread has its own scope, so a killed call elsewhere never refuses
    # this thread's git calls.
    other: list[HostCallScope] = []
    t = threading.Thread(target=lambda: other.append(current_host_scope()))
    t.start()
    t.join()
    assert other[0] is not current_host_scope()
    assert current_host_scope().refusal() is None
