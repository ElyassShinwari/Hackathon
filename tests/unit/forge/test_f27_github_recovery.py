# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""F-27 (2026-11-30): one failed request leaves nothing behind in the GitHub client.

The question was whether a short network failure can leave state in a long-running
`serve --github` that makes every later request fail. This test answers it for the real
`GithubApi` with its production `KillableTransport` (httpx and httpcore, real sockets), only
re-pointed at a localhost listener this test owns: ONE client lives through every kind of
failure in turn, and after each one the next request succeeds, the connection pool is empty and
no abort is left registered with the kill path. No host beyond 127.0.0.1 is contacted, and the
fake token is generated at runtime.

Failures: a name that does not resolve, an unreachable network, a refused connection, a failed
TLS handshake, a connection closed before any answer, a reset in the middle of the response, a
read timeout, a 502, and a 403 with a secondary-rate-limit body and `Retry-After`."""

from __future__ import annotations

import errno
import secrets
import socket
import struct
import threading
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from sentinel.forge.github_api import GithubApi, GithubTransientError, KillableTransport
from sentinel.killswitch.children import host_processes

REPO = "example-owner/sandbox-repo"
PATH = f"/repos/{REPO}/issues"
QUERY = {"state": "open", "labels": "sentinel", "per_page": 30, "page": 1}


class _Rerouted(KillableTransport):
    """The production transport; only the destination is this test's own listener."""

    def __init__(self, port: int) -> None:
        super().__init__()
        self.port = port
        self.scheme = "http"

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        request.url = request.url.copy_with(scheme=self.scheme, host="127.0.0.1", port=self.port)
        return super().handle_request(request)


def _answer(status: int, reason: str, body: bytes, extra: str = "") -> bytes:
    head = (f"HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\n{extra}Connection: close\r\n\r\n")
    return head.encode() + body


class _Scripted:
    """A localhost listener: each accepted connection is answered as the next script entry
    says; with an empty script, 200 and an empty list."""

    def __init__(self) -> None:
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(8)
        self.port = self.srv.getsockname()[1]
        self.script: list[str] = []
        self.served: list[str] = []
        self.held: list[socket.socket] = []
        self._stop = threading.Event()
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self) -> None:
        self.srv.settimeout(0.1)
        while not self._stop.is_set():
            try:
                conn, _ = self.srv.accept()
            except (TimeoutError, OSError):
                continue
            how = self.script.pop(0) if self.script else "ok"
            self.served.append(how)
            try:
                self._serve(conn, how)
            except OSError:
                conn.close()

    def _serve(self, conn: socket.socket, how: str) -> None:
        if how == "drop":  # closed before any answer
            conn.close()
            return
        if how == "not_tls":  # a plain answer to a TLS hello: the handshake fails
            conn.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
            conn.close()
            return
        conn.settimeout(2.0)
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = conn.recv(65536)
            if not chunk:
                break
            data += chunk
        if how == "stall":  # read, never answer: the client's read timeout ends it
            self.held.append(conn)
            return
        if how == "reset":  # half an answer, then a TCP reset
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                         b"Content-Length: 100\r\n\r\n[")
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            conn.close()
            return
        if how == "502":
            conn.sendall(_answer(502, "Bad Gateway", b"bad gateway"))
        elif how == "403":
            conn.sendall(_answer(
                403, "Forbidden", b'{"message":"You have exceeded a secondary rate limit."}',
                "Retry-After: 60\r\n"))
        else:
            conn.sendall(_answer(200, "OK", b"[]"))
        conn.close()

    def close(self) -> None:
        self._stop.set()
        for conn in self.held:
            conn.close()
        self.srv.close()


@pytest.fixture
def server() -> Iterator[_Scripted]:
    one = _Scripted()
    yield one
    one.close()


def _free_port() -> int:
    """A port nothing listens on (bound once, then closed)."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


#: (the failure, the client's message, `not_sent`, the status)
CASES: tuple[tuple[str, str, bool, int | None], ...] = (
    ("dns", "connection failed", True, None),
    ("unreachable", "connection failed", True, None),
    ("refused", "connection failed", True, None),
    ("not_tls", "connection failed", True, None),
    ("drop", "transport error", False, None),
    ("reset", "transport error", False, None),
    ("stall", "timeout", False, None),
    ("502", "server error", False, 502),
    ("403", "rate limited", False, 403),
)


def _fail_once(kind: str, api: GithubApi, transport: _Rerouted, server: _Scripted,
               monkeypatch: pytest.MonkeyPatch) -> GithubTransientError:
    """One request that fails the way `kind` says; everything is put back afterwards."""
    with monkeypatch.context() as patch:
        if kind == "dns":
            def no_name(*_args: Any, **_kwargs: Any) -> Any:
                raise socket.gaierror(socket.EAI_AGAIN, "Temporary failure in name resolution")

            patch.setattr(socket, "getaddrinfo", no_name)
        elif kind == "unreachable":
            def no_route(_self: socket.socket, _address: Any) -> None:
                raise OSError(errno.ENETUNREACH, "Network is unreachable")

            patch.setattr(socket.socket, "connect", no_route)
        elif kind == "refused":
            transport.port = _free_port()
        elif kind == "not_tls":
            transport.scheme = "https"
            server.script.append(kind)
        else:
            server.script.append(kind)
        try:
            with pytest.raises(GithubTransientError) as caught:
                api.request("GET", PATH, query=QUERY)
        finally:
            transport.port, transport.scheme = server.port, "http"
    return caught.value


def _nothing_left(transport: _Rerouted) -> None:
    assert transport._pool.connections == []  # no pooled or half-open connection
    assert not any("GitHub API" in label for label in host_processes().live())


def test_one_client_recovers_after_every_kind_of_failure(server, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    transport = _Rerouted(server.port)
    api = GithubApi(owner_repo=REPO, token=SecretStr(secrets.token_hex(20)),
                    transport=transport, timeout_s=0.5)
    client = api._client
    try:
        first = api.request("GET", PATH, query=QUERY)
        assert first.status == 200 and first.data == []
        for kind, message, not_sent, status in CASES:
            error = _fail_once(kind, api, transport, server, monkeypatch)
            assert (str(error), error.not_sent, error.status) == (message, not_sent, status), kind
            assert error.retry_after == (60.0 if kind == "403" else None)
            _nothing_left(transport)
            # The very next request, on the same client, succeeds: the failure left nothing.
            good = api.request("GET", PATH, query=QUERY)
            assert good.status == 200 and good.data == [] and good.next_page is None, kind
            _nothing_left(transport)
        assert api._client is client and not client.is_closed  # never rebuilt, never closed
        answered = [how for how in server.served if how != "ok"]
        assert answered == ["not_tls", "drop", "reset", "stall", "502", "403"]
        assert server.served.count("ok") == 1 + len(CASES)
    finally:
        api.close()
