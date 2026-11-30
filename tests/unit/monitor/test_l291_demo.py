# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Decision L291: the event page's Demo button.

The button replays one recorded live run in the browser. These tests show that its data is the
committed trace, converted by the page's own stream code and not written by hand; that the file
is served only to a logged-in session; and that the page labels the replay as a replay."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from monitor_testkit import Env, make_env

from sentinel.monitor.app import create_app
from sentinel.wiring import open_trace_reader

ROOT = Path(__file__).resolve().parents[3]
STATIC = ROOT / "src" / "sentinel" / "monitor" / "static"
PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"


def _builder():
    spec = importlib.util.spec_from_file_location("make_page_demo", ROOT / "scripts" / "make_page_demo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_demo_file_is_the_committed_trace_converted_by_the_stream_code() -> None:
    builder = _builder()
    assert (STATIC / "demo.json").read_text(encoding="ascii") == builder.render(builder.build())
    demo = json.loads((STATIC / "demo.json").read_text())
    source = ROOT / demo["source"]
    assert source.is_file() and source.parent == ROOT / "traces" / "live"
    assert demo["source_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert demo["run_id"] == source.stem and "REPLAY" in demo["label"]
    events = demo["events"]
    assert len(events) == len(source.read_bytes().splitlines()) > 100
    assert [event["seq"] for event in events] == sorted(event["seq"] for event in events)
    assert {"seq", "ts", "rx", "type", "state", "actor", "summary", "data"} == set(events[0])


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return make_env(tmp_path, port=PORT)


def test_the_demo_file_is_served_to_a_session_only(env: Env) -> None:
    app = create_app(env.settings, reader=open_trace_reader(env.settings))
    with TestClient(app, base_url=BASE) as client:
        assert client.get("/static/demo.json").status_code == 401
        done = client.post("/login", data={"token": env.token}, headers={"origin": BASE},
                           follow_redirects=False)  # fmt: skip
        assert done.status_code == 303
        answer = client.get("/static/demo.json")
        assert answer.status_code == 200 and answer.headers["content-type"] == "application/json"
        assert answer.json()["run_id"] == "01M8JQHYHM1JKHT7TH1Q0Y4DKD"
        assert client.post("/static/demo.json", headers={"origin": BASE}).status_code == 405


def test_the_page_labels_the_demo_as_a_replay_and_ends_it_when_a_run_is_opened() -> None:
    html = (STATIC / "index.html").read_text()
    assert '<button type="button" id="demo" class="refresh">Demo</button>' in html
    assert '<div id="demo-banner" class="scripted" hidden></div>' in html
    script = (STATIC / "app.js").read_text()
    assert "DEMO: a REPLAY of the recorded live run" in script
    assert "Nothing is running and nothing is spent." in script
    opened = script[script.index("function openRun(") :]
    assert opened.index("stopDemo();") < opened.index("openStream();")
    assert script.count('method: "POST"') == 4  # the demo posts nothing
