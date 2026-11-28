# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10c-ops: the last kill-path fixes (D18).

- P4-10ar R2-M1: a request or a host process that the run's token stops at kill step 1 is listed
  in that kill's report, in the production scope shape (the run's token passed, as the gate's
  `_host_scope` and the forges' `_effect_scope` do), once, with what was confirmed; never "none".
- P4-10ar R2-L1: a GitHub request on a thread outside every gate and forge scope reads the armed
  kill switch's global flag, so it is not sent after a global kill (an unreadable flag refuses).
- P4-02r K3: a kill marker that lands after the 200 ms bound is removed once the kill finished;
  a global kill whose SQLite record failed keeps it (it is then the durable record, KS-I5).
- P4-02r K4: a run kill's step 2 names no SQLite record, and its record step counts as persisted
  only when the per-run request file is on disk.

Every socket is a localhost listener this test owns, every process one this test started; no
host beyond 127.0.0.1 is contacted, and every fake token is generated at runtime."""

from __future__ import annotations

import secrets
import socket
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

import sentinel.hostgit as hostgit
import sentinel.killswitch.kill_path as kill_path
from sentinel.domain.common import Actor
from sentinel.domain.run import CancellationToken, KillChannel, KillFlag, KillScope
from sentinel.domain.sandbox import ContainerScope
from sentinel.forge.github_api import GithubApi, GithubTransientError, KillableTransport
from sentinel.hostgit import GitKilled, HostGit
from sentinel.killswitch import thread as kill_thread
from sentinel.killswitch.children import (
    _AT_TOKEN,
    _EARLY_RUNS_MAX,
    HostCallScope,
    host_call_scope,
    host_processes,
)
from sentinel.killswitch.kill_path import KillOutcome, KillRequest
from sentinel.killswitch.reconciler import (
    KILLS_IN_PROGRESS_DIR,
    MarkerContent,
    kill_markers,
    new_marker_path,
)
from sentinel.killswitch.stop_request import (
    KillEngaged,
    global_kill_state,
    refuse_if_stopped,
    run_stop_path,
)
from support.faults.kill_fakes import FakeStateStore, KillRig, RunHandleDouble

DONE_S = 5.0
REPO = "example-owner/sandbox-repo"
PATH = f"/repos/{REPO}/pulls"
RUN_A = "01M8A0000000000000000000CA"
RUN_B = "01M8A0000000000000000000CB"
_SLEEPER = "import time; time.sleep(60)"
_ANSWER = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n[]"


# --- helpers -------------------------------------------------------------------------------------


class _Rerouted(KillableTransport):
    """The production transport; only the destination is this test's own listener."""

    def __init__(self, port: int) -> None:
        super().__init__()
        self._port = port

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        request.url = request.url.copy_with(scheme="http", host="127.0.0.1", port=self._port)
        return super().handle_request(request)


class _Listener:
    """A localhost listener this test owns: reads every request; answers only if `answer`."""

    def __init__(self, *, answer: bool = False) -> None:
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(8)
        self.port = self.srv.getsockname()[1]
        self.received = bytearray()
        self.accepted = threading.Event()
        self.held: list[socket.socket] = []
        self._answer = answer
        self._stop = threading.Event()
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self) -> None:
        self.srv.settimeout(0.2)
        while not self._stop.is_set():
            try:
                conn, _ = self.srv.accept()
            except (TimeoutError, OSError):
                continue
            self.held.append(conn)
            self.accepted.set()
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn: socket.socket) -> None:
        conn.settimeout(0.2)
        while not self._stop.is_set():
            try:
                data = conn.recv(65536)
            except TimeoutError:
                continue
            except OSError:
                return
            if not data:
                return
            self.received += data
            if self._answer and b"\r\n\r\n" in self.received:
                conn.sendall(_ANSWER)
                return

    def request_arrived(self, seconds: float = 5.0) -> bool:
        deadline = time.monotonic() + seconds
        while b"\r\n\r\n" not in self.received and time.monotonic() < deadline:
            time.sleep(0.01)
        return b"\r\n\r\n" in self.received

    def close(self) -> None:
        self._stop.set()
        for conn in self.held:
            conn.close()
        self.srv.close()


@pytest.fixture
def listeners() -> Iterator[list[_Listener]]:
    made: list[_Listener] = []
    yield made
    for one in made:
        one.close()


def _api(port: int) -> GithubApi:
    return GithubApi(owner_repo=REPO, token=SecretStr(secrets.token_hex(20)),
                     transport=_Rerouted(port), timeout_s=10.0)  # fmt: skip


def _in_thread(fn: Callable[[], object]) -> tuple[threading.Thread, list[object]]:
    box: list[object] = []

    def run() -> None:
        try:
            box.append(fn())
        except BaseException as exc:  # noqa: BLE001 - the test reads the class
            box.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, box


def _effect_scope(rig: KillRig, run: RunHandleDouble, fn: Callable[[], object]) -> object:
    """The forges' `_effect_scope` shape: the kill flag or the token stops it; the token passed."""
    token = run.token
    with host_call_scope(run.run_id, lambda: rig.switch.flag.is_engaged() or token.is_cancelled(),
                         token):  # fmt: skip
        return fn()


def _host_section(report: str) -> list[str]:
    tail = report.split("host processes and outbound requests stopped", 1)[1]
    body = tail.split("\n", 1)[1].split("\n\n", 1)[0]
    return [line.strip() for line in body.splitlines()]


def _spy_after(monkeypatch: pytest.MonkeyPatch, name: str, thread: threading.Thread) -> list[Any]:
    """Wrap step 4's registry call: first let the call's own thread end (the request or process
    has then left the registry: the R2-M1 race, made certain), then record what is live."""
    registry = host_processes()
    real = getattr(registry, name)
    seen: list[Any] = []

    def spy(*args: Any, **kwargs: Any) -> tuple[str, ...]:
        thread.join(5)
        seen.append(registry.live())
        return real(*args, **kwargs)

    monkeypatch.setattr(registry, name, spy)
    return seen


# --- R2-M1: what the run's token stopped at step 1 is reported ------------------------------------


@pytest.mark.parametrize("scope", ["run", "global", "stop-file"])
def test_a_request_the_token_aborted_at_step_1_is_listed_once_in_the_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, listeners: list[_Listener], scope: str
) -> None:
    srv = _Listener()
    listeners.append(srv)
    api = _api(srv.port)
    rig = KillRig(tmp_path / "rig")
    rig.switch.start()
    run = rig.add_run()
    thread, box = _in_thread(lambda: _effect_scope(rig, run, lambda: api.request("GET", PATH)))
    seen = _spy_after(monkeypatch, "kill_run" if scope == "run" else "kill_all", thread)
    try:
        assert srv.request_arrived(), "the request never reached the listener"
        if scope == "run":
            rig.switch.request_kill(
                KillScope.RUN, run.run_id, KillChannel.CLI, Actor.OPERATOR, time.time_ns(), "R2-M1"
            )
            outcome = rig.switch.wait_run_done(run.run_id, DONE_S)
        elif scope == "global":
            rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "R2-M1")
            outcome = rig.switch.wait_done(DONE_S)
        else:  # the kill thread's own channel: this test's instance STOP file (never the host's)
            rig.stop_file.write_text("")
            outcome = rig.switch.wait_done(DONE_S)
        assert outcome is not None
        assert seen == [()], "the request was still registered at step 4: not the R2-M1 race"
        assert isinstance(box[0], GithubTransientError) and not box[0].not_sent  # IN_DOUBT
        lines = [line for line in outcome.host_killed if "GitHub API GET" in line]
        assert len(lines) == 1, outcome.host_killed
        assert "aborted in flight (socket shut down); outcome IN_DOUBT" in lines[0]
        assert lines[0].endswith(_AT_TOKEN)
        assert _host_section(outcome.report_text) == [lines[0]]  # never "none"
        assert "host processes and requests stopped 1" in outcome.steps["containers_killed"].detail
    finally:
        thread.join(5)
        api.close()
        rig.switch.shutdown()


@pytest.fixture
def sleeping_git(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):  # type: ignore[no-untyped-def]
    """A HostGit whose `rev-parse` is a sleeper started by the real seam (the K15 technique)."""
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
    import os
    import signal

    for pid in spawned:
        try:
            os.killpg(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


@pytest.mark.parametrize("wait_for_owner", [True, False])
def test_a_host_process_the_token_killed_is_listed_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sleeping_git: Any, wait_for_owner: bool
) -> None:
    """With the owner gone by step 4 (the R2-M1 side) or still registered (the sweep meets the
    same process again): one line either way, the token's."""
    git, spawned = sleeping_git
    repo = tmp_path / "repo.git"
    repo.mkdir()
    rig = KillRig(tmp_path / "rig")
    rig.switch.start()
    run = rig.add_run()
    thread, box = _in_thread(lambda: _effect_scope(rig, run, lambda: git.resolve_commit(repo, "HEAD")))
    if wait_for_owner:
        seen = _spy_after(monkeypatch, "kill_run", thread)
    try:
        deadline = time.monotonic() + 10
        while not spawned and time.monotonic() < deadline:
            time.sleep(0.01)
        assert spawned, "the git process never started"
        rig.switch.request_kill(
            KillScope.RUN, run.run_id, KillChannel.CLI, Actor.OPERATOR, time.time_ns(), "R2-M1"
        )
        outcome = rig.switch.wait_run_done(run.run_id, DONE_S)
        assert outcome is not None
        thread.join(5)
        assert isinstance(box[0], GitKilled), box
        if wait_for_owner:
            assert seen == [()]
        lines = [line for line in outcome.host_killed if "host git rev-parse" in line]
        assert len(lines) == 1, outcome.host_killed
        assert "process group killed" in lines[0] and lines[0].endswith(_AT_TOKEN)
        assert _host_section(outcome.report_text) == [lines[0]]
    finally:
        thread.join(5)
        rig.switch.shutdown()


def test_the_registry_keeps_a_token_stop_for_that_runs_kill_only() -> None:
    """Deterministic: step 1 aborts, the request leaves at once, step 4 still lists it, once."""
    registry = host_processes()
    token = CancellationToken()
    scope = HostCallScope(RUN_A, token.is_cancelled, token)
    said = "aborted in flight (socket shut down); outcome IN_DOUBT; the server may have acted"
    key = registry.register_abort(lambda: said, "GitHub API POST", scope)
    token.cancel("kill switch: cli")  # kill step 1
    registry.unregister(key)  # the request failed and left the registry within a millisecond
    assert registry.live() == ()
    assert registry.kill_run(RUN_B) == ()  # another run's kill does not take it
    assert registry.kill_all([RUN_B]) == ()  # nor a global kill that did not cancel this run
    expected = f"GitHub API POST (#{key}): {said}{_AT_TOKEN}"
    assert registry.kill_run(RUN_A) == (expected,)
    assert registry.kill_run(RUN_A) == ()  # taken: no kill lists it twice
    # A global kill that cancelled the run's token takes it the same way.
    token2 = CancellationToken()
    scope2 = HostCallScope(RUN_B, token2.is_cancelled, token2)
    not_sent = "stopped before any request byte was sent (provably not sent)"
    key2 = registry.register_abort(lambda: not_sent, "GitHub API GET", scope2)
    token2.cancel("kill switch: cli")
    registry.unregister(key2)
    assert registry.kill_all([RUN_A, RUN_B]) == (f"GitHub API GET (#{key2}): {not_sent}{_AT_TOKEN}",)


def test_the_first_confirmed_answer_stands_when_the_sweep_aborts_again() -> None:
    registry = host_processes()
    token = CancellationToken()
    scope = HostCallScope(RUN_A, token.is_cancelled, token)
    answers = iter([
        "aborted in flight (socket shut down); outcome IN_DOUBT; the server may have acted",
        "abort NOT confirmed (no socket shut down); outcome IN_DOUBT; the server may have acted",
    ])
    key = registry.register_abort(lambda: next(answers), "GitHub API POST", scope)
    token.cancel("kill switch: cli")
    lines = registry.kill_run(RUN_A)  # still registered: the sweep's second abort is weaker
    assert len(lines) == 1 and "aborted in flight (socket shut down)" in lines[0], lines
    registry.unregister(key)


def test_a_raising_first_abort_is_replaced_by_a_confirmed_one() -> None:
    registry = host_processes()
    token = CancellationToken()
    scope = HostCallScope(RUN_A, token.is_cancelled, token)
    calls = iter([RuntimeError("boom"), "stopped before any request byte was sent (provably not sent)"])

    def abort() -> str:
        answer = next(calls)
        if isinstance(answer, Exception):
            raise answer
        return answer

    key = registry.register_abort(abort, "GitHub API POST", scope)
    token.cancel("kill switch: cli")
    lines = registry.kill_run(RUN_A)
    assert lines == (f"GitHub API POST (#{key}): stopped before any request byte was sent "
                     "(provably not sent)",), lines  # fmt: skip
    registry.unregister(key)


def test_token_stops_that_no_kill_takes_are_bounded() -> None:
    registry = host_processes()
    total = _EARLY_RUNS_MAX + 5
    for i in range(total):
        token = CancellationToken()
        scope = HostCallScope(f"run-{i}", token.is_cancelled, token)
        key = registry.register_abort(lambda: "aborted", "GitHub API GET", scope)
        token.cancel("the run's task was cancelled")  # outside any kill
        registry.unregister(key)
    assert registry.kill_run("run-0") == ()  # the oldest runs' lines went first
    assert len(registry.kill_run(f"run-{total - 1}")) == 1  # the newest are kept
    assert len(registry.kill_all()) == _EARLY_RUNS_MAX - 1


# --- R2-L1: an unscoped request reads the armed kill switch's flag --------------------------------


class _Armed:
    """The armed kill switch as `armed_kill_refusal` reads it: only its flag."""

    def __init__(self, flag: Any) -> None:
        self.flag = flag


class _FlagAfter:
    """A flag that turns engaged from its n-th read (a global kill landing mid-request)."""

    def __init__(self, n: int) -> None:
        self._n = n
        self._reads = 0

    def is_engaged(self) -> bool:
        self._reads += 1
        return self._reads >= self._n


class _Unreadable:
    @property
    def flag(self) -> Any:
        raise RuntimeError("the kill state cannot be read")


def _unscoped(fn: Callable[[], object]) -> object:
    """A plain thread outside every gate and forge scope (an intake read, for example)."""
    thread, box = _in_thread(fn)
    thread.join(10)
    assert not thread.is_alive()
    return box[0]


def test_an_unscoped_request_goes_out_while_the_armed_flag_is_clear(
    monkeypatch: pytest.MonkeyPatch, listeners: list[_Listener]
) -> None:
    srv = _Listener(answer=True)
    listeners.append(srv)
    api = _api(srv.port)
    monkeypatch.setattr(kill_thread, "_ARMED", _Armed(KillFlag()))
    try:
        result = _unscoped(lambda: api.request("GET", PATH))
        assert not isinstance(result, Exception), result
        assert result.status == 200 and result.data == []  # type: ignore[attr-defined]
    finally:
        api.close()


def test_an_unscoped_request_is_not_sent_after_a_global_kill(
    monkeypatch: pytest.MonkeyPatch, listeners: list[_Listener]
) -> None:
    srv = _Listener(answer=True)
    listeners.append(srv)
    api = _api(srv.port)
    flag = KillFlag()
    flag.engage()
    monkeypatch.setattr(kill_thread, "_ARMED", _Armed(flag))
    try:
        result = _unscoped(lambda: api.request("GET", PATH))
        assert isinstance(result, GithubTransientError) and result.not_sent, result
        time.sleep(0.3)
        assert not srv.accepted.is_set(), "a connection was made after the global kill"
        assert host_processes().live() == ()
    finally:
        api.close()


@pytest.mark.parametrize(
    "reads", [2, 3], ids=["engaged-at-connect", "engaged-at-the-first-write"]
)
def test_an_unscoped_request_sends_no_byte_when_the_kill_lands_mid_request(
    monkeypatch: pytest.MonkeyPatch, listeners: list[_Listener], reads: int
) -> None:
    """Reads: 1 before the send, 2 at the connect, 3 right before the first request byte."""
    srv = _Listener(answer=True)
    listeners.append(srv)
    api = _api(srv.port)
    monkeypatch.setattr(kill_thread, "_ARMED", _Armed(_FlagAfter(reads)))
    try:
        result = _unscoped(lambda: api.request("GET", PATH))
        assert isinstance(result, GithubTransientError) and result.not_sent, result
        time.sleep(0.3)
        assert bytes(srv.received) == b"", "a request byte left after the kill"
    finally:
        api.close()


def test_an_unreadable_armed_flag_refuses_an_unscoped_request(
    monkeypatch: pytest.MonkeyPatch, listeners: list[_Listener]
) -> None:
    srv = _Listener(answer=True)
    listeners.append(srv)
    api = _api(srv.port)
    monkeypatch.setattr(kill_thread, "_ARMED", _Unreadable())
    try:
        result = _unscoped(lambda: api.request("GET", PATH))
        assert isinstance(result, GithubTransientError) and result.not_sent, result
        time.sleep(0.3)
        assert not srv.accepted.is_set()
    finally:
        api.close()


def test_with_no_kill_switch_armed_an_unscoped_request_goes_out(
    monkeypatch: pytest.MonkeyPatch, listeners: list[_Listener]
) -> None:
    srv = _Listener(answer=True)
    listeners.append(srv)
    api = _api(srv.port)
    monkeypatch.setattr(kill_thread, "_ARMED", None)  # a CLI process that armed nothing
    try:
        result = _unscoped(lambda: api.request("GET", PATH))
        assert not isinstance(result, Exception), result
    finally:
        api.close()


# --- K3: a late marker is removed when it lands -------------------------------------------------


def _slow_marker(monkeypatch: pytest.MonkeyPatch, delay_s: float) -> threading.Event:
    """Delay only the kill marker's write past the 200 ms bound; the event is set once it
    landed."""
    real = kill_path.atomic_small_write
    landed = threading.Event()

    def slow(path: Path, data: bytes) -> None:
        if path.parent.name == KILLS_IN_PROGRESS_DIR:
            time.sleep(delay_s)
            real(path, data)
            landed.set()
            return
        real(path, data)

    monkeypatch.setattr(kill_path, "atomic_small_write", slow)
    return landed


def _markers_gone(data_dir: Path, seconds: float = 3.0) -> bool:
    deadline = time.monotonic() + seconds
    while kill_markers(data_dir) and time.monotonic() < deadline:
        time.sleep(0.02)
    return not kill_markers(data_dir)


@pytest.mark.parametrize("delay_s", [0.4, 1.5], ids=["lands-before-step-7", "lands-after-step-7"])
def test_a_global_kill_marker_that_lands_after_the_bound_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, delay_s: float
) -> None:
    landed = _slow_marker(monkeypatch, delay_s)
    rig = KillRig(tmp_path / "rig")
    rig.switch.start()
    try:
        rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "K3")
        outcome = rig.switch.wait_done(DONE_S)
        assert outcome is not None and outcome.completed_event_written
        step = outcome.steps["record_persisted"]
        assert not step.ok and "not confirmed within 200 ms" in step.detail  # named, as before
        assert outcome.marker is not None and outcome.marker.parent.name == KILLS_IN_PROGRESS_DIR
        assert landed.wait(5), "the slow marker never landed"
        assert _markers_gone(rig.data_dir), "the late marker was never removed"
    finally:
        rig.switch.shutdown()


def test_a_run_kill_marker_that_lands_after_the_bound_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    landed = _slow_marker(monkeypatch, 1.5)
    rig = KillRig(tmp_path / "rig")
    rig.switch.start()
    run = rig.add_run()
    try:
        rig.switch.request_kill(
            KillScope.RUN, run.run_id, KillChannel.CLI, Actor.OPERATOR, time.time_ns(), "K3"
        )
        outcome = rig.switch.wait_run_done(run.run_id, DONE_S)
        assert outcome is not None and outcome.completed_event_written
        assert landed.wait(5)
        assert _markers_gone(rig.data_dir), "the late run-kill marker was never removed"
        assert run_stop_path(rig.stop_file, run.run_id).exists()  # the run kill's own record
    finally:
        rig.switch.shutdown()


def test_a_late_marker_stays_when_the_global_kill_record_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fail closed: without the SQLite record the marker is the global kill's durable record
    (the next startup re-engages from it, KS-I5), so it is kept wherever it lands."""
    landed = _slow_marker(monkeypatch, 0.6)
    rig = KillRig(tmp_path / "rig")
    rig.store.engage_error = RuntimeError("disk full")
    rig.switch.start()
    try:
        rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "K3")
        outcome = rig.switch.wait_done(DONE_S)
        assert outcome is not None
        assert landed.wait(5)
        time.sleep(0.3)  # the file job ends right after the write
        markers = kill_markers(rig.data_dir)
        assert len(markers) == 1 and markers[0][0] == outcome.marker
    finally:
        rig.switch.shutdown()


# --- K4: the run kill's record step is accurate -----------------------------------------------


def test_a_run_kill_step_2_names_no_sqlite_record(tmp_path: Path) -> None:
    rig = KillRig(tmp_path / "rig")
    rig.switch.start()
    run = rig.add_run()
    try:
        rig.switch.request_kill(
            KillScope.RUN, run.run_id, KillChannel.CLI, Actor.OPERATOR, time.time_ns(), "K4"
        )
        outcome = rig.switch.wait_run_done(run.run_id, DONE_S)
        assert outcome is not None and outcome.record_events_persisted is True
        detail = outcome.steps["record_persisted"].detail
        assert outcome.steps["record_persisted"].ok and "SQLite record at" not in detail
        assert rig.store.record is None  # a run kill writes no global record
    finally:
        rig.switch.shutdown()


def _run_kill_step2(rig: KillRig, run_id: str) -> Any:
    now_wall, now_mono = time.time_ns(), time.monotonic_ns()
    request = KillRequest(
        channel=KillChannel.CLI, actor=Actor.OPERATOR, reason="K4", requested_at_ns=now_wall,
        time_source="the test", scope=KillScope.RUN, run_id=run_id,
        containers=ContainerScope.RUN,
    )  # fmt: skip
    outcome = KillOutcome(
        request=request, detected_wall_ns=now_wall, detected_mono_ns=now_mono,
        gate_closed_mono_ns=now_mono,
    )  # fmt: skip
    job, _marker = rig.switch._path._step2(outcome, ())
    assert job.wait(5) and job.error is None
    return outcome, job.result


@pytest.mark.parametrize("case", ["written", "failed", "already-on-disk"])
def test_a_run_kill_record_is_persisted_only_when_its_request_file_is_on_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    rig = KillRig(tmp_path / "rig")
    run_id = RUN_A
    request_file = run_stop_path(rig.stop_file, run_id)
    real = kill_path.atomic_small_write
    if case == "already-on-disk":
        real(request_file, b'{"placed": "before the kill"}')

    def maybe_fail(path: Path, data: bytes) -> None:
        if case == "failed" and path == request_file:
            raise OSError(28, "No space left on device")
        real(path, data)

    monkeypatch.setattr(kill_path, "atomic_small_write", maybe_fail)
    try:
        outcome, result = _run_kill_step2(rig, run_id)
        assert result.error == ""  # a run kill has no SQLite record to fail
        if case == "failed":
            assert result.persisted is False  # K4: never "persisted" without its file
            assert not outcome.steps["record_persisted"].ok  # step 2 names the failure
            assert not request_file.exists()
        else:
            assert result.persisted is True
            assert outcome.steps["record_persisted"].ok
    finally:
        rig.switch.shutdown()


# --- K2: one reader of every global kill source -------------------------------------------------


def _write_marker(data_dir: Path, scope: KillScope, run_id: str | None = None) -> Path:
    content = MarkerContent(scope=scope, run_id=run_id, channel=KillChannel.CLI,
                            actor=Actor.OPERATOR, requested_at_ns=time.time_ns())  # fmt: skip
    path = new_marker_path(data_dir, content.requested_at_ns)
    kill_path.atomic_small_write(path, content.model_dump_json().encode())
    return path


def _engaged_record(reason: str) -> Any:
    return kill_path.kill_record_for(
        KillRequest(channel=KillChannel.CLI, actor=Actor.OPERATOR, reason=reason,
                    requested_at_ns=time.time_ns(), time_source="the test")  # fmt: skip
    )


_K2_CASES = [
    "clear", "flag", "stop-file", "host-stop-file", "global-marker", "unreadable-marker",
    "markers-unlistable", "run-marker-only", "record-engaged", "record-unreadable",
    "record-failed-but-marker",
]  # fmt: skip


@pytest.mark.parametrize("case", _K2_CASES)
def test_global_kill_state_reads_every_source_like_the_start_guard(tmp_path: Path, case: str) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(mode=0o700)
    stop_file, host_stop = data_dir / "STOP", tmp_path / "host" / "STOP"
    host_stop.parent.mkdir(mode=0o700)
    store = FakeStateStore()
    flag = KillFlag()
    secret_note = f"operator note {secrets.token_hex(4)}"
    if case == "flag":
        flag.engage()
    elif case == "stop-file":
        stop_file.write_text("")
    elif case == "host-stop-file":
        host_stop.write_text("")
    elif case == "global-marker":
        _write_marker(data_dir, KillScope.GLOBAL)
    elif case == "unreadable-marker":
        (data_dir / KILLS_IN_PROGRESS_DIR).mkdir(mode=0o700)
        (data_dir / KILLS_IN_PROGRESS_DIR / "123-abc").write_text("not a marker")
    elif case == "markers-unlistable":
        (data_dir / KILLS_IN_PROGRESS_DIR).write_text("not a directory")
    elif case == "run-marker-only":
        _write_marker(data_dir, KillScope.RUN, RUN_A)
    elif case == "record-engaged":
        store.record = _engaged_record(secret_note)
    elif case == "record-unreadable":
        store.read_error = RuntimeError("database is locked")
    elif case == "record-failed-but-marker":  # the K2 case: the SQLite write failed
        _write_marker(data_dir, KillScope.GLOBAL)
    state = global_kill_state(stop_file=stop_file, state_store=store, host_stop_file=host_stop,
                              flag=flag)  # fmt: skip
    expected = case not in ("clear", "run-marker-only")
    assert state.engaged is expected, state
    assert len(state.reasons) == (1 if expected else 0), state.reasons
    assert state.marker_pending is (
        case in ("global-marker", "unreadable-marker", "markers-unlistable",
                 "record-failed-but-marker")
    )  # fmt: skip
    assert all(secret_note not in reason for reason in state.reasons)  # no operator text
    if case == "record-failed-but-marker":
        assert state.record is None  # what `status` and `rearm` read alone today: "clear"
    if case != "flag":  # the start guard reads every source but the in-memory flag
        try:
            refuse_if_stopped(stop_file=stop_file, state_store=store, host_stop_file=host_stop)
            refused = False
        except KillEngaged:
            refused = True
        assert refused is expected
