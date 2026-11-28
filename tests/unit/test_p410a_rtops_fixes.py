# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10a, the red team's OPS findings fixed on this branch (P4-07 RT-OPS-01..05, -09), as
plain tests of the mechanisms (the red team's own strict xfails stay under
`tests/adversarial/redteam/`, which this task does not edit).

- RT-OPS-01/02: a host process in a scope that carries the run's token is killed by the token's
  cancel (kill step 1), and a cancelled scope starts no process.
- RT-OPS-03: a GitHub API request in flight is aborted by a kill, and nothing is sent once the
  scope is stopped.
- RT-OPS-05: after a kill-thread crash the global kill path still runs once (tokens cancelled,
  label kill), the gate stays closed, and a signal exits.
- RT-OPS-09: a signal during another channel's kill exits after the path.
Scripted fault injection, harmless by construction: every process is one this test started, no
network (an httpx transport double), the label kill is a double; no real host-level STOP file."""

from __future__ import annotations

import secrets
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from sentinel.domain.common import Actor
from sentinel.domain.run import CancellationToken, KillChannel
from sentinel.forge.github_api import GithubApi, GithubTransientError
from sentinel.killswitch.children import host_call_scope, host_processes
from support.faults.kill_fakes import KillRig

_SLEEPER = "import time; time.sleep(60)"


def _alive(pid: int) -> bool:
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except OSError:
        return False
    return fields[0] not in ("Z", "X")


def test_rt_ops_01_the_token_cancel_kills_the_scope_process_at_once() -> None:
    token = CancellationToken()
    with host_call_scope("01M8A0000000000000000000AE", lambda: False, token) as scope:
        proc = subprocess.Popen([sys.executable, "-I", "-c", _SLEEPER], start_new_session=True)
        try:
            key = host_processes().register(proc, "push", scope)
            token.cancel("run kill")  # kill step 1 of a run kill or a global kill
            assert proc.wait(3) < 0 and scope.killed
            host_processes().unregister(key)
            assert scope.refusal() is not None  # the same call starts nothing more
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def test_rt_ops_02_a_cancelled_token_refuses_before_the_spawn(tmp_path: Path) -> None:
    from sentinel.hostgit import GitNotStarted, HostGit

    git = HostGit(tmp_path / "hostgit")
    (tmp_path / "repo.git").mkdir()
    token = CancellationToken()
    token.cancel("killed while the forge prepared its remote")
    with host_call_scope("01M8A0000000000000000000AF", lambda: False, token), pytest.raises(
        GitNotStarted
    ):
        git.resolve_commit(tmp_path / "repo.git", "HEAD")


class _Hold(httpx.BaseTransport):
    def __init__(self) -> None:
        self.entered, self.release, self.closed = threading.Event(), threading.Event(), threading.Event()
        self.sent = 0

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.sent += 1
        self.entered.set()
        self.release.wait(10)
        return httpx.Response(200, json=[], request=request)

    def close(self) -> None:
        self.closed.set()


def _api(transport: httpx.BaseTransport) -> GithubApi:
    return GithubApi(owner_repo="example-owner/sandbox-repo",
                     token=SecretStr(secrets.token_hex(20)), transport=transport)


def test_rt_ops_03_a_kill_aborts_the_request_in_flight_and_stops_later_ones() -> None:
    transport = _Hold()
    api = _api(transport)
    token = CancellationToken()
    result: list[object] = []

    def call() -> None:
        with host_call_scope("01M8A0000000000000000000AG", lambda: False, token):
            try:
                result.append(api.request("GET", "/repos/example-owner/sandbox-repo/pulls"))
            except Exception as exc:  # noqa: BLE001 - the test reads the class
                result.append(exc)

    worker = threading.Thread(target=call, daemon=True)
    worker.start()
    try:
        assert transport.entered.wait(5)
        token.cancel("run kill")
        assert transport.closed.wait(3), "the in-flight request was not aborted"
    finally:
        transport.release.set()
        worker.join(5)
    assert isinstance(result[0], GithubTransientError) and not result[0].not_sent  # unknown
    with host_call_scope("01M8A0000000000000000000AG", lambda: False, token), pytest.raises(
        GithubTransientError
    ) as refused:
        api.request("GET", "/repos/example-owner/sandbox-repo/pulls")
    assert refused.value.not_sent and transport.sent == 1  # nothing more was sent
    api.close()


def test_rt_ops_03_a_global_kill_step_4_aborts_an_unscoped_request() -> None:
    transport = _Hold()
    api = _api(transport)
    worker = threading.Thread(
        target=lambda: pytest.raises(GithubTransientError, api.request, "GET",
                                     "/repos/example-owner/sandbox-repo/pulls"),
        daemon=True,
    )
    worker.start()
    try:
        assert transport.entered.wait(5)
        stopped = host_processes().kill_all()
        assert any("GitHub API GET" in s for s in stopped) and transport.closed.is_set()
    finally:
        transport.release.set()
        worker.join(5)
    api.close()


def test_rt_ops_05_a_kill_thread_crash_still_runs_the_kill_once_and_a_signal_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sentinel.killswitch.thread as thread_mod

    rig = KillRig(tmp_path)
    run = rig.add_run()
    real = thread_mod.stop_file_present

    def boom(path: Path) -> bool:
        raise RuntimeError("fault hook: the STOP-file check fails")

    monkeypatch.setattr(thread_mod, "stop_file_present", boom)
    rig.switch.start()
    try:
        deadline = time.monotonic() + 3
        while rig.switch.is_alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        monkeypatch.setattr(thread_mod, "stop_file_present", real)
        assert not rig.switch.is_alive() and rig.switch.flag.is_engaged()  # L-I14: gate closed
        assert rig.switch.wait_done(5) is not None, "the fail-closed kill ran"
        assert run.token.is_cancelled() and rig.killer.calls  # KS-I1, KS-I2
        assert not rig.switch.is_alive()  # never restarted
        rig.switch._on_signal(signal.SIGTERM, None)  # noqa: SLF001 - what the handler runs
        assert rig.exits == [128 + signal.SIGTERM]
    finally:
        rig.switch.shutdown()


def test_rt_ops_09_a_signal_during_a_stop_file_kill_exits_after_the_path(tmp_path: Path) -> None:
    rig = KillRig(tmp_path)
    started, release = threading.Event(), threading.Event()
    inner = rig.switch._path._label_killer  # noqa: SLF001

    class Slow:
        def kill_by_label(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            started.set()
            release.wait(5)
            return inner.kill_by_label(*args, **kwargs)

    rig.switch._path._label_killer = Slow()  # noqa: SLF001 - the kill path's own seam
    rig.add_run()
    rig.switch.start()
    try:
        rig.stop_file.write_text("")
        assert started.wait(3)
        rig.switch._on_signal(signal.SIGTERM, None)  # noqa: SLF001
        release.set()
        assert rig.switch.wait_done(10) is not None
        deadline = time.monotonic() + 3
        while not rig.exits and time.monotonic() < deadline:
            time.sleep(0.01)
        assert rig.exits[:1] == [128 + signal.SIGTERM]
    finally:
        release.set()
        rig.switch.shutdown()
