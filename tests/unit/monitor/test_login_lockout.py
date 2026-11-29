# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""RT-OPS-06: wrong tokens from another local client never lock the operator out."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent))
from monitor_testkit import make_env  # noqa: E402

from sentinel.monitor import create_app  # noqa: E402
from sentinel.monitor.security import LOGIN_FAIL_LIMIT  # noqa: E402

PORT = 8766
BASE = f"http://127.0.0.1:{PORT}"
FORM = {"origin": BASE, "content-type": "application/x-www-form-urlencoded"}


@pytest.fixture
def dash(tmp_path: Path):
    env = make_env(tmp_path, port=PORT)
    client = TestClient(create_app(env.settings), base_url=BASE, follow_redirects=False)
    yield client, env
    client.close()
    env.writer.close()


def test_correct_token_logs_in_during_a_flood_of_wrong_ones(dash) -> None:
    client, env = dash
    codes = [
        client.post("/login", content=f"token=guess{i}", headers=FORM).status_code
        for i in range(LOGIN_FAIL_LIMIT * 3)
    ]
    assert codes[:LOGIN_FAIL_LIMIT] == [401] * LOGIN_FAIL_LIMIT
    assert set(codes[LOGIN_FAIL_LIMIT:]) == {429}  # wrong tokens past the limit get 429; guessing is bounded by the token's entropy (L258)
    ok = client.post("/login", content=f"token={env.token}", headers=FORM)
    assert ok.status_code == 303 and ok.cookies.get("sentinel_session")


def test_near_miss_and_empty_tokens_stay_refused_when_locked(dash) -> None:
    client, env = dash
    for _ in range(LOGIN_FAIL_LIMIT):
        client.post("/login", content="token=x", headers=FORM)
    for bad in ("", env.token[:-1], env.token + "x", env.token.upper()):
        r = client.post("/login", content=f"token={bad}", headers=FORM)
        assert r.status_code == 429
