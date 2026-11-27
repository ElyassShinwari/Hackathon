# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-15 acceptance (j) and the live part of (k): a real uvicorn server on 127.0.0.1, started
through `monitor.serve(settings)`. The server binds the loopback address only; every test stops
the server it starts. No Docker."""

from __future__ import annotations

import http.client
import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit" / "monitor"))

from monitor_testkit import (  # noqa: E402
    Env,
    budget_update,
    make_env,
    make_run,
    run_created,
    tool_requested,
    transition,
)

from sentinel import monitor  # noqa: E402
from sentinel.domain.common import new_ulid  # noqa: E402
from sentinel.domain.run import Outcome  # noqa: E402
from sentinel.monitor import server as server_module  # noqa: E402


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Running:
    def __init__(self, env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
        self.env = env
        self.servers: list = []
        original = server_module.build_server

        def recording(settings):
            built = original(settings)
            self.servers.append(built)
            return built

        monkeypatch.setattr(server_module, "build_server", recording)
        self.thread = threading.Thread(target=monitor.serve, args=(env.settings,), daemon=True)

    def start(self) -> None:
        self.thread.start()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if self.servers and self.servers[0].started:
                return
            time.sleep(0.05)
        raise AssertionError("server did not start")

    def stop(self) -> None:
        for built in self.servers:
            built.should_exit = True
        self.thread.join(timeout=15)
        assert not self.thread.is_alive()


@pytest.fixture
def running(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    env = make_env(tmp_path, port=free_port())
    run = Running(env, monkeypatch)
    run.start()
    try:
        yield run
    finally:
        run.stop()


def base(run: Running) -> str:
    return f"http://127.0.0.1:{run.env.port}"


def login(run: Running) -> httpx.Client:
    client = httpx.Client(base_url=base(run), timeout=10)
    response = client.post(
        "/login",
        data={"token": run.env.token},
        headers={"origin": base(run)},
        follow_redirects=False,
    )
    assert response.status_code == 303
    return client


def test_one_listener_on_loopback_only(running: Running) -> None:
    (built,) = running.servers
    sockets = [s for srv in built.servers for s in srv.sockets]
    names = [s.getsockname() for s in sockets]
    print("listener:", names)
    assert names == [("127.0.0.1", running.env.port)]
    assert built.config.host == "127.0.0.1"


def test_wrong_host_and_missing_host_on_the_wire(running: Running) -> None:
    port = running.env.port
    for path in ("/login", "/api/runs/01JDQ8Z5V3W6X7Y8Z9ABCDEFGH/events", "/static/app.js"):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.putrequest("GET", path, skip_host=True)
        conn.putheader("Host", f"evil.example:{port}")
        conn.endheaders()
        response = conn.getresponse()
        assert response.status in (403, 421), path
        assert response.getheader("content-security-policy")
        conn.close()
    with socket.create_connection(("127.0.0.1", port), timeout=10) as raw:
        raw.sendall(b"GET /login HTTP/1.1\r\nConnection: close\r\n\r\n")
        assert raw.recv(64).split(b" ")[1] in (b"400", b"403", b"421")


def test_login_stream_and_headers_over_a_real_socket(running: Running, capfd) -> None:
    env = running.env
    run_id = new_ulid()
    env.writer.index.save_run(make_run(run_id))
    assert env.writer.write(run_created(run_id)).status.value == "persisted"
    client = login(running)
    # a token in a query string is ignored by the server and never reaches a log
    client.get(f"/api/runs?token={env.token}")
    page = client.get("/")
    js = client.get("/static/app.js")
    print("HTML headers:", dict(page.headers))
    print("JS headers:", dict(js.headers))
    assert page.status_code == 200 and "content-security-policy" in page.headers

    seen: list[str] = []
    with client.stream("GET", f"/api/runs/{run_id}/events") as stream:
        print("SSE headers:", dict(stream.headers))
        assert stream.headers["content-type"].startswith("text/event-stream")
        assert "content-security-policy" in stream.headers
        for draft in (transition(run_id), tool_requested(run_id), budget_update(run_id)):
            assert env.writer.write(draft).status.value == "persisted"
        env.writer.close_run(run_id, Outcome.FAILED)
        for line in stream.iter_lines():
            seen.append(line)
            if line.startswith("event: end"):
                break
    ids = [int(line[4:]) for line in seen if line.startswith("id: ")]
    assert ids == sorted(ids) and ids[0] == 1 and len(ids) >= 5
    client.close()

    captured = capfd.readouterr()
    print(captured.out)  # the listener and header lines, for the task output
    for text in (captured.out, captured.err):
        assert env.token not in text
    assert "token=" not in captured.err and "?" not in "".join(
        line for line in captured.err.splitlines() if "GET " in line
    )


def test_serve_refuses_without_a_token_and_names_doctor(tmp_path: Path, capsys) -> None:
    env = make_env(tmp_path, port=free_port(), token=None)
    with pytest.raises(SystemExit) as excinfo:
        monitor.serve(env.settings)
    assert excinfo.value.code == 3
    assert "doctor" in capsys.readouterr().err
