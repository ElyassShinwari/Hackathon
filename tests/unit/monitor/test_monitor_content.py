# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-15 acceptance (k): what the page shows (R-16), through the real P2-03 writer."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from monitor_testkit import Env, make_env, write_story

from sentinel.monitor import create_app
from sentinel.monitor.security import _static
from sentinel.wiring import open_trace_reader

PORT = 8765
ORIGIN = {"origin": f"http://127.0.0.1:{PORT}"}


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return make_env(tmp_path, port=PORT)


@pytest.fixture
def client(env: Env):
    app = create_app(env.settings, reader=open_trace_reader(env.settings))
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as c:
        response = c.post(
            "/login", data={"token": env.token}, headers=ORIGIN, follow_redirects=False
        )
        assert response.status_code == 303
        yield c


def parse(stream: str) -> list[dict]:
    return [
        json.loads(line[len("data: ") :])
        for line in stream.splitlines()
        if line.startswith("data: ") and line != "data: {}"
    ]


def test_events_arrive_in_seq_order_with_the_r16_kinds(env, client) -> None:
    run_id = write_story(env)
    events = parse(client.get(f"/api/runs/{run_id}/events").text)
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
    types = [e["type"] for e in events]
    for needed in ("state.transition", "tool.requested", "policy.decision", "budget.update"):
        assert needed in types
    decision = next(e for e in events if e["type"] == "policy.decision")
    assert decision["data"]["decision"] == "DENY"
    assert {r["rule_id"] for r in decision["data"]["rules"]} == {"POL-03", "POL-02"}
    budget = next(e for e in events if e["type"] == "budget.update")
    assert budget["data"]["run_settled_usd"] == "0.02"
    assert set(events[0]) == {"seq", "ts", "rx", "type", "state", "actor", "summary", "data"}


def test_stream_resumes_after_last_event_id(env, client) -> None:
    run_id = write_story(env)
    response = client.get(f"/api/runs/{run_id}/events", headers={"last-event-id": "3"})
    assert [e["seq"] for e in parse(response.text)][0] == 4


def test_the_stream_ends_with_an_end_event_when_the_run_is_closed(env, client) -> None:
    run_id = write_story(env)
    assert client.get(f"/api/runs/{run_id}/events").text.endswith("event: end\ndata: {}\n\n")


def test_runs_list_carries_the_scripted_flag(env, client) -> None:
    live = write_story(env)
    scripted = write_story(env, scripted=True)
    runs = {r["id"]: r for r in client.get("/api/runs").json()}
    assert runs[scripted]["scripted"] is True and runs[live]["scripted"] is False
    assert set(runs[live]) == {"id", "state", "outcome", "started_at", "scripted"}
    assert client.get("/api/runs").headers["content-type"].startswith("application/json")


def test_unknown_run_is_404(env, client) -> None:
    write_story(env)
    assert client.get("/api/runs/01JDQ8Z5V3W6X7Y8Z9ABCDEFGH/events").status_code == 404


def test_the_page_marks_scripted_runs_and_uses_text_content() -> None:
    js = _static("app.js").decode()
    assert "SCRIPTED" in js and "textContent" in js
    assert "SCRIPTED" in _static("index.html").decode()
