# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10a item 8 (P4-INTr L4): `create_app` gets the in-process kill switch when one is armed,
so a click hands it to the kill API; with none armed it passes None (the API then finds an armed
one at the click, or takes the cross-process stop). An explicit `kill_switch` still wins. The
armed switch here is a test double put in place of the process's; nothing is armed for real and
no signal handler is installed."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from monitor_testkit import make_env

from sentinel.killswitch import thread
from sentinel.monitor import create_app

PORT = 8765
ORIGIN = {"origin": f"http://127.0.0.1:{PORT}"}


class _Receipt:
    request_id = "01M8A0000000000000000000AD"


def _app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, armed: Any, **kwargs: Any):  # type: ignore[no-untyped-def]
    env = make_env(tmp_path, port=PORT)
    seen: list[Any] = []

    def kill_api(*args: Any, **kw: Any) -> _Receipt:
        seen.append(kw.get("switch"))
        return _Receipt()

    monkeypatch.setattr(thread, "_ARMED", armed)
    app = create_app(env.settings, kill_api=kill_api, **kwargs)
    return env, app, seen


def _click(env, app) -> int:  # type: ignore[no-untyped-def]
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        login = client.post("/login", data={"token": env.token}, headers=ORIGIN,
                            follow_redirects=False)
        assert login.status_code == 303
        headers = {**ORIGIN, "x-sentinel-client": "dashboard", "content-type": "application/json"}
        return client.post("/api/kill", content=json.dumps({"scope": "global"}).encode(),
                           headers=headers).status_code


def test_create_app_hands_the_armed_switch_to_the_kill_api(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    armed = object()
    env, app, seen = _app(tmp_path, monkeypatch, armed)
    assert _click(env, app) == 202
    assert seen == [armed]


def test_without_an_armed_switch_the_kill_api_gets_none(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    env, app, seen = _app(tmp_path, monkeypatch, None)
    assert _click(env, app) == 202
    assert seen == [None]


def test_an_explicit_switch_wins(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    explicit = object()
    env, app, seen = _app(tmp_path, monkeypatch, object(), kill_switch=explicit)
    assert _click(env, app) == 202
    assert seen == [explicit]
