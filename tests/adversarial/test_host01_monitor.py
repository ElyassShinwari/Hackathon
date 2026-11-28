# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""HOST-01 on the full dashboard (P4-03 acceptance (a); 05 section 5c; REG T-18): a wrong Host on
a GET, on a static file, on every SSE path and on the kill route gives 421 with no data, and the
captured logs hold neither the token nor a session identifier."""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit" / "monitor"))

from monitor_testkit import Env, make_env, write_story  # noqa: E402

from sentinel.monitor import create_app  # noqa: E402
from sentinel.wiring import open_trace_reader  # noqa: E402

PORT = 8765
ORIGIN = {"origin": f"http://127.0.0.1:{PORT}"}
WRONG_HOSTS = ["evil.example:8765", "127.0.0.1", "127.0.0.1:9", "localhost.evil:8765", "[::1]:8765"]


class Counting:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, *args: object) -> None:
        self.calls += 1


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return make_env(tmp_path, port=PORT)


def test_host01_wrong_host_on_every_route_of_the_full_app(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    run_id = write_story(env)
    kill = Counting()
    app = create_app(env.settings, reader=open_trace_reader(env.settings), kill_api=kill)
    caplog.set_level(logging.DEBUG)
    gets = [
        "/",
        "/login",
        "/static/app.js",
        "/static/app.css",
        "/api/runs",
        f"/api/runs/{run_id}",
        f"/api/runs/{run_id}/events",
        "/api/stream/runs",
        "/api/stream/system",
    ]
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as c:
        login = c.post("/login", data={"token": env.token}, headers=ORIGIN, follow_redirects=False)
        assert login.status_code == 303
        sid = re.match(r"sentinel_session=([^;]+);", login.headers["set-cookie"]).group(1)
        for host in WRONG_HOSTS:
            for path in gets:
                r = c.get(path, headers={"host": host})
                assert r.status_code == 421, (host, path)
                assert run_id not in r.text and "tool.requested" not in r.text
            r = c.post(
                "/api/kill",
                content=b'{"scope":"global"}',
                headers={
                    **ORIGIN,
                    "host": host,
                    "x-sentinel-client": "dashboard",
                    "content-type": "application/json",
                },
            )
            assert r.status_code == 421
            r = c.post("/login", data={"token": env.token}, headers={**ORIGIN, "host": host})
            assert r.status_code == 421
        # an accepted stream still works on the right Host
        assert c.get(f"/api/runs/{run_id}/events").status_code == 200
    assert kill.calls == 0
    logged = "\n".join(rec.getMessage() for rec in caplog.records)
    assert env.token not in logged
    assert sid not in logged
