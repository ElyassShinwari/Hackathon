# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10a round 2, RT-OPS-03 (P4-10ar H1; 16 L-K14 KILL-5): a kill ABORTS a GitHub API request
in flight on a REAL socket, and a request that has not started sending is never sent after the
kill (KS-I1). The client is the real `GithubApi` with its production `KillableTransport`
(httpx and httpcore, real sockets), only re-pointed at a localhost listener this test owns: no
host beyond 127.0.0.1 is contacted, and every fake token is generated at runtime.

Cases: a slow response (blocked in recv), a slow request body (blocked in send), a connect in
progress (the listener's accept queue is full, so the SYN is dropped), and the last-moment
re-check before the first byte. Each abort ends the call within 1 s, and the kill report says
only what was confirmed."""

from __future__ import annotations

import itertools
import secrets
import socket
import threading
import time
from collections.abc import Iterator

import httpx
import pytest
from pydantic import SecretStr

from sentinel.domain.run import CancellationToken
from sentinel.forge.github_api import (
    GithubApi,
    GithubTransientError,
    KillableTransport,
    PullRequestWriter,
)
from sentinel.killswitch.children import host_call_scope, host_processes

RUN = "01M8A0000000000000000000AH"
PATH = "/repos/example-owner/sandbox-repo/pulls"


class _Rerouted(KillableTransport):
    """The production transport; only the destination is this test's own listener."""

    def __init__(self, port: int) -> None:
        super().__init__()
        self._port = port

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        request.url = request.url.copy_with(scheme="http", host="127.0.0.1", port=self._port)
        return super().handle_request(request)


class _Listener:
    """A localhost listener this test owns. `answer=False`: accept, read, never answer."""

    def __init__(self, *, backlog: int = 8, rcvbuf: int | None = None, read: bool = True) -> None:
        self.srv = socket.socket()
        if rcvbuf is not None:
            self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, rcvbuf)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(backlog)
        self.port = self.srv.getsockname()[1]
        self.received = bytearray()
        self.accepted = threading.Event()
        self.held: list[socket.socket] = []
        self._read = read
        self._stop = threading.Event()

    def serve(self) -> None:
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
            if self._read:
                threading.Thread(target=self._drain, args=(conn,), daemon=True).start()

    def _drain(self, conn: socket.socket) -> None:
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
    return GithubApi(owner_repo="example-owner/sandbox-repo",
                     token=SecretStr(secrets.token_hex(20)), transport=_Rerouted(port),
                     timeout_s=10.0)


def _run_in_scope(fn, token: CancellationToken, stopped=lambda: False):  # type: ignore[no-untyped-def]
    box: list[object] = []
    ended: list[float] = []

    def run() -> None:
        with host_call_scope(RUN, stopped, token):
            try:
                box.append(fn())
            except Exception as exc:  # noqa: BLE001 - the test reads the class
                box.append(exc)
        ended.append(time.monotonic())

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, box, ended


def _wait_registered(label: str) -> None:
    deadline = time.monotonic() + 5
    while not any(label in s for s in host_processes().live()) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert any(label in s for s in host_processes().live()), "the request never registered"


def test_a_kill_aborts_a_request_blocked_on_its_response(listeners) -> None:  # type: ignore[no-untyped-def]
    srv = _Listener()
    listeners.append(srv)
    srv.serve()
    api = _api(srv.port)
    token = CancellationToken()
    thread, box, ended = _run_in_scope(lambda: api.request("GET", PATH), token)
    try:
        assert srv.accepted.wait(5)
        deadline = time.monotonic() + 5
        while b"\r\n\r\n" not in srv.received and time.monotonic() < deadline:
            time.sleep(0.01)  # the whole request arrived; the client waits for the answer
        kill_at = time.monotonic()
        stopped = host_processes().kill_all()  # kill step 4
        thread.join(1.0)
        assert not thread.is_alive(), "the request was not aborted within 1 s"
        assert ended[0] - kill_at < 1.0
        said = [s for s in stopped if "GitHub API GET" in s]
        assert said and "aborted in flight (socket shut down)" in said[0]
        assert "outcome IN_DOUBT; the server may have acted" in said[0]
        assert isinstance(box[0], GithubTransientError) and not box[0].not_sent
    finally:
        thread.join(5)
        api.close()


def test_a_kill_aborts_a_request_blocked_sending_its_body(listeners) -> None:  # type: ignore[no-untyped-def]
    srv = _Listener(rcvbuf=4096, read=False)  # accepts, never reads: the client's send blocks
    listeners.append(srv)
    srv.serve()
    api = _api(srv.port)
    token = CancellationToken()
    writer = PullRequestWriter(api)
    body = "x" * (8 * 1024 * 1024)
    thread, box, ended = _run_in_scope(
        lambda: writer.create(title="t", body=body, head="sentinel/x", base="main"), token
    )
    try:
        assert srv.accepted.wait(5)
        time.sleep(0.5)  # the buffers fill and the send blocks
        assert thread.is_alive()
        kill_at = time.monotonic()
        token.cancel("run kill")  # kill step 1 of a run kill: the token's callback aborts it
        thread.join(1.0)
        assert not thread.is_alive(), "the POST was not aborted within 1 s"
        assert ended[0] - kill_at < 1.0
        assert isinstance(box[0], GithubTransientError) and not box[0].not_sent  # IN_DOUBT
    finally:
        thread.join(5)
        api.close()


def test_a_kill_aborts_a_connect_in_progress_and_nothing_is_sent(listeners) -> None:  # type: ignore[no-untyped-def]
    srv = _Listener(backlog=0)  # never accepts: its accept queue fills, then SYNs are dropped
    listeners.append(srv)
    fillers = []
    for _ in range(4):
        filler = socket.socket()
        filler.settimeout(0.3)
        try:
            filler.connect(("127.0.0.1", srv.port))
        except OSError:
            filler.close()
            break
        fillers.append(filler)
    api = _api(srv.port)
    token = CancellationToken()
    thread, box, ended = _run_in_scope(lambda: api.request("GET", PATH), token)
    try:
        _wait_registered("GitHub API GET")
        time.sleep(0.3)
        assert thread.is_alive(), "the connect did not block (the accept queue was not full)"
        kill_at = time.monotonic()
        stopped = host_processes().kill_all()
        thread.join(1.0)
        assert not thread.is_alive(), "the connect was not aborted within 1 s"
        assert ended[0] - kill_at < 1.0
        said = [s for s in stopped if "GitHub API GET" in s]
        assert said and "stopped before any request byte was sent" in said[0]
        assert isinstance(box[0], GithubTransientError) and box[0].not_sent  # provably not sent
    finally:
        thread.join(5)
        for filler in fillers:
            filler.close()
        api.close()


def test_the_last_moment_recheck_sends_no_byte_after_the_kill(listeners) -> None:  # type: ignore[no-untyped-def]
    srv = _Listener()
    listeners.append(srv)
    srv.serve()
    api = _api(srv.port)
    calls = itertools.count()
    # The stop test turns true after the admission, the registration and the connect check,
    # i.e. the kill lands once the connection is made: the first write must refuse it.
    thread, box, _ended = _run_in_scope(
        lambda: api.request("GET", PATH), CancellationToken(), stopped=lambda: next(calls) >= 3
    )
    thread.join(5)
    assert isinstance(box[0], GithubTransientError) and box[0].not_sent
    assert srv.accepted.wait(5)  # the connection was made ...
    time.sleep(0.3)
    assert bytes(srv.received) == b"", "a request byte left after the kill"  # ... nothing sent
    api.close()
