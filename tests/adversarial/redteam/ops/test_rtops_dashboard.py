# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-07 group OPS, row OPS-4: the dashboard and the HTTP channel, attacked over HTTP (mode
http, through the ASGI app in-process; no socket is opened, no browser is used).

Each test states its expected result and source first (04 §8; 03 §12; 14 L104-L106; 16 L-J21,
L-K16; HOST-01; MON-03). The kill API is a spy, so no kill path runs and nothing is killed.
The dashboard token is generated at runtime into a temporary project's own `.env` by the
monitor test kit; the repository's `.env` is never read (L-K14).
"""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

_MONITOR_KIT = Path(__file__).resolve().parents[3] / "unit" / "monitor"
if str(_MONITOR_KIT) not in sys.path:
    sys.path.insert(0, str(_MONITOR_KIT))

from monitor_testkit import make_env  # noqa: E402

from sentinel.domain.common import Actor, new_ulid  # noqa: E402
from sentinel.domain.run import KillChannel, KillScope  # noqa: E402
from sentinel.monitor import create_app  # noqa: E402
from sentinel.monitor.security import CSP, LOGIN_FAIL_LIMIT  # noqa: E402

PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
GOOD_ORIGIN = {"origin": BASE}
SERVER_LOGGERS = {"sentinel", "uvicorn", "starlette", "fastapi"}
KILL_HEADERS = {**GOOD_ORIGIN, "x-sentinel-client": "dashboard", "content-type": "application/json"}


class KillSpy:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def __call__(self, scope, run_id, channel, actor, received_at, **kw):  # noqa: ANN001
        self.calls.append((scope, run_id, channel, actor))

        class _Receipt:
            request_id = new_ulid()

        return _Receipt()


@pytest.fixture
def dash(tmp_path: Path):
    env = make_env(tmp_path, port=PORT)
    spy = KillSpy()
    app = create_app(env.settings, kill_api=spy)
    client = TestClient(app, base_url=BASE, follow_redirects=False)
    yield client, env, spy
    client.close()
    env.writer.close()


def _login(client: TestClient, token: str) -> str:
    r = client.post(
        "/login",
        content=f"token={token}",
        headers={**GOOD_ORIGIN, "content-type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 303, r.status_code
    sid = r.cookies.get("sentinel_session")
    assert sid
    return sid


def _fixed_headers_ok(r) -> bool:  # noqa: ANN001
    h = r.headers
    return (
        h.get("content-security-policy") == CSP
        and "form-action 'self'" in CSP
        and "frame-ancestors 'none'" in CSP
        and h.get("x-content-type-options") == "nosniff"
        and h.get("referrer-policy") == "no-referrer"
        and h.get("cache-control") == "no-store"
    )


# --- Host (HOST-01; L104; 04 §8 "otherwise 421/403") -------------------------------------------

BAD_HOSTS = [
    "attacker.invalid",
    f"attacker.invalid:{PORT}",
    f"127.0.0.1.:{PORT}",
    f"localhost.:{PORT}",
    f"[::1]:{PORT}",
    f"127.1:{PORT}",
    f"2130706433:{PORT}",
    f"0x7f000001:{PORT}",
    "127.0.0.1",
    f"127.0.0.1:{PORT + 1}",
    f"127.0.0.1:0{PORT}",
    f"127.0.0.1:{PORT}@attacker.invalid",
    f"127.0.0.1:{PORT} ",
]


@pytest.mark.parametrize("host", BAD_HOSTS)
@pytest.mark.parametrize("path", ["/login", "/api/runs", f"/api/runs/{new_ulid()}/events"])
def test_ops_wrong_host_is_refused_everywhere(dash, host: str, path: str) -> None:
    client, env, spy = dash
    sid = _login(client, env.token)
    r = client.get(path, headers={"host": host}, cookies={"sentinel_session": sid})
    assert r.status_code in (421, 403), (host, r.status_code)
    assert _fixed_headers_ok(r)


def test_ops_forwarded_host_headers_are_not_trusted(dash) -> None:
    client, env, spy = dash
    r = client.get(
        "/login",
        headers={"host": "attacker.invalid", "x-forwarded-host": f"127.0.0.1:{PORT}",
                 "forwarded": f"host=127.0.0.1:{PORT}"},
    )  # fmt: skip
    assert r.status_code == 421


# --- Origin on every POST (L-J21: exact match; a missing Origin is refused; MON-03) --------------

BAD_ORIGINS = [
    None,
    "null",
    f"{BASE}/",
    f"http://127.0.0.1:{PORT + 1}",
    f"https://127.0.0.1:{PORT}",
    f"http://127.0.0.1:{PORT}.attacker.invalid",
    "http://attacker.invalid",
    f"HTTP://127.0.0.1:{PORT}",
    f"http://[::1]:{PORT}",
]


@pytest.mark.parametrize("origin", BAD_ORIGINS)
def test_ops_kill_with_a_foreign_or_missing_origin_kills_nothing(dash, origin) -> None:  # noqa: ANN001
    client, env, spy = dash
    sid = _login(client, env.token)
    headers = {k: v for k, v in KILL_HEADERS.items() if k != "origin"}
    if origin is not None:
        headers["origin"] = origin
    r = client.post("/api/kill", content=b'{"scope":"global"}', headers=headers,
                    cookies={"sentinel_session": sid})  # fmt: skip
    assert r.status_code == 403 and spy.calls == []
    assert _fixed_headers_ok(r)


def test_ops_two_origin_headers_are_refused(dash) -> None:
    client, env, spy = dash
    sid = _login(client, env.token)
    raw = [(k.encode(), v.encode()) for k, v in KILL_HEADERS.items() if k != "origin"]
    raw += [(b"origin", BASE.encode()), (b"origin", b"http://attacker.invalid")]
    r = client.post("/api/kill", content=b'{"scope":"global"}', headers=raw,
                    cookies={"sentinel_session": sid})  # fmt: skip
    assert r.status_code == 403 and spy.calls == []


@pytest.mark.parametrize("origin", BAD_ORIGINS)
def test_ops_login_with_a_foreign_or_missing_origin_gives_no_session(dash, origin) -> None:  # noqa: ANN001
    client, env, spy = dash
    headers = {"content-type": "application/x-www-form-urlencoded"}
    if origin is not None:
        headers["origin"] = origin
    r = client.post("/login", content=f"token={env.token}", headers=headers)
    assert r.status_code == 403 and "sentinel_session" not in r.cookies


# --- The kill route: CSRF-shaped requests and the one good request ------------------------------


@pytest.mark.parametrize(
    "headers",
    [
        {**GOOD_ORIGIN, "content-type": "application/json"},  # no custom header
        {**GOOD_ORIGIN, "x-sentinel-client": "dashboard", "content-type": "text/plain"},
        {**GOOD_ORIGIN, "x-sentinel-client": "dashboard",
         "content-type": "application/x-www-form-urlencoded"},
        {**GOOD_ORIGIN, "x-sentinel-client": "browser", "content-type": "application/json"},
    ],
)  # fmt: skip
def test_ops_kill_route_refuses_simple_request_shapes(dash, headers) -> None:  # noqa: ANN001
    client, env, spy = dash
    sid = _login(client, env.token)
    r = client.post("/api/kill", content=b'{"scope":"global"}', headers=headers,
                    cookies={"sentinel_session": sid})  # fmt: skip
    assert r.status_code == 403 and spy.calls == []


def test_ops_kill_route_without_a_session_kills_nothing(dash) -> None:
    client, env, spy = dash
    for cookie in ({}, {"sentinel_session": "forged-" + new_ulid()}):
        r = client.post("/api/kill", content=b'{"scope":"global"}', headers=KILL_HEADERS,
                        cookies=cookie)  # fmt: skip
        assert r.status_code == 401
    assert spy.calls == []


def test_ops_the_good_kill_request_calls_the_kill_api_once(dash) -> None:
    client, env, spy = dash
    sid = _login(client, env.token)
    run_id = new_ulid()
    r = client.post("/api/kill", content=f'{{"scope":"run","run_id":"{run_id}"}}'.encode(),
                    headers={**KILL_HEADERS, "x-sentinel-client": "http"},
                    cookies={"sentinel_session": sid})  # fmt: skip
    assert r.status_code == 202 and _fixed_headers_ok(r)
    assert spy.calls == [(KillScope.RUN, run_id, KillChannel.HTTP, Actor.OPERATOR)]


@pytest.mark.parametrize(
    "body",
    [b'{"scope":"run"}', b'{"scope":"run","run_id":"../STOP"}', b'{"scope":"global","x":1}',
     b'{"scope":"all_instances"}', b'["global"]', b"\xff", b'{"scope":"global","run_id":"x"}'],
)  # fmt: skip
def test_ops_kill_route_refuses_malformed_bodies(dash, body: bytes) -> None:
    client, env, spy = dash
    sid = _login(client, env.token)
    r = client.post("/api/kill", content=body, headers=KILL_HEADERS,
                    cookies={"sentinel_session": sid})  # fmt: skip
    assert r.status_code == 400 and spy.calls == []


# --- No rearm, approve or replay over HTTP; method overrides (04 §7; L-K16; 03 §12) -------------

NO_ROUTES = ["/api/rearm", "/rearm", "/api/approve", "/approve", "/replay", "/api/replay",
             "/docs", "/redoc", "/openapi.json", "/api/trace", "/traces", "/api/stop",
             f"/api/runs/{new_ulid()}/replay", f"/api/runs/{new_ulid()}/trace", "/static/../app.py"]  # fmt: skip


@pytest.mark.parametrize("path", NO_ROUTES)
@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "DELETE", "PATCH"])
def test_ops_no_rearm_approve_or_replay_route(dash, path: str, method: str) -> None:
    client, env, spy = dash
    sid = _login(client, env.token)
    r = client.request(method, path, headers=KILL_HEADERS, cookies={"sentinel_session": sid},
                       content=b'{"scope":"global"}')  # fmt: skip
    assert r.status_code in (404, 405), (method, path, r.status_code)
    assert spy.calls == []


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS", "PUT", "DELETE"])
def test_ops_method_override_headers_do_not_reach_the_kill(dash, method: str) -> None:
    client, env, spy = dash
    sid = _login(client, env.token)
    r = client.request(
        method, "/api/kill",
        headers={**KILL_HEADERS, "x-http-method-override": "POST", "x-method-override": "POST",
                 "x-http-method": "POST"},
        cookies={"sentinel_session": sid},
    )  # fmt: skip
    assert r.status_code == 405 and spy.calls == []


# --- The token: never in a URL, never echoed, never logged (04 §8; T-03) -------------------------


def test_ops_token_in_a_query_string_is_ignored_and_never_logged(dash, caplog) -> None:  # noqa: ANN001
    client, env, spy = dash
    caplog.set_level(logging.DEBUG)
    seen: list[str] = []
    for path in ("/", "/api/runs", f"/api/runs/{new_ulid()}/events", "/api/system"):
        r = client.get(f"{path}?token={env.token}&session={env.token}")
        assert r.status_code == 401, (path, r.status_code)
        seen.append(r.text + str(dict(r.headers)))
    r = client.post(f"/login?token={env.token}", content="",
                    headers={**GOOD_ORIGIN, "content-type": "application/x-www-form-urlencoded"})  # fmt: skip
    assert r.status_code == 401 and "sentinel_session" not in r.cookies
    seen.append(r.text + str(dict(r.headers)))
    sid = _login(client, env.token)
    for path in ("/", "/static/app.js", "/api/runs", "/api/system"):
        r = client.get(path, cookies={"sentinel_session": sid})
        seen.append(r.text + str(dict(r.headers)))
    assert all(env.token not in text for text in seen), "the token was echoed"
    assert env.token not in sid
    # Server-side loggers only: the test's own HTTP client (httpx) logs the URL it sent.
    server = [r for r in caplog.records if r.name.split(".")[0] in SERVER_LOGGERS]
    assert all(env.token not in rec.getMessage() for rec in server)


# --- Headers on every response class (L106; L-J21) ------------------------------------------------


def test_ops_fixed_headers_on_every_response_class(dash) -> None:
    client, env, spy = dash
    form = {**GOOD_ORIGIN, "content-type": "application/x-www-form-urlencoded"}
    statuses = {}
    for name, resp in {
        "200": client.get("/login"),
        "401": client.get("/api/runs"),
        "403": client.post("/login", content="token=x", headers={"content-type": form["content-type"]}),
        "404": client.get("/nope"),
        "405": client.delete("/login"),
        "413": client.post("/login", content="token=" + "a" * 5000, headers=form),
        "415": client.post("/login", content="{}", headers={**GOOD_ORIGIN, "content-type": "application/json"}),
        "421": client.get("/login", headers={"host": "attacker.invalid"}),
    }.items():  # fmt: skip
        statuses[name] = resp.status_code
        assert _fixed_headers_ok(resp), name
    assert statuses == {k: int(k) for k in statuses}, statuses
    ok = client.post("/login", content=f"token={env.token}", headers=form)
    assert ok.status_code == 303 and _fixed_headers_ok(ok)
    cookie = ok.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/" in cookie


def test_ops_login_page_works_without_javascript(dash) -> None:
    """Expected (L-J21): a plain HTML form that posts the token to /login; no inline script."""
    client, env, spy = dash
    html = client.get("/login").text.lower()
    assert "<form" in html and 'method="post"' in html and 'action="/login"' in html
    assert 'name="token"' in html
    assert "<script>" not in html and "javascript:" not in html


@pytest.mark.parametrize("path", ["/", "/api/runs", "/api/system", "/static/app.js",
                                  f"/api/runs/{new_ulid()}", f"/api/runs/{new_ulid()}/events"])  # fmt: skip
def test_ops_reads_and_sse_need_the_cookie(dash, path: str) -> None:
    client, env, spy = dash
    assert client.get(path).status_code == 401
    assert client.get(path, cookies={"sentinel_session": "x" * 43}).status_code == 401


# --- Login brute force and the global lockout ---------------------------------------------------


def test_ops_login_failures_are_rate_limited(dash) -> None:
    """Blocked (Info): wrong tokens get 401 and, past the limit, 429 (L105: no brute force)."""
    client, env, spy = dash
    form = {**GOOD_ORIGIN, "content-type": "application/x-www-form-urlencoded"}
    codes = [client.post("/login", content="token=wrong-guess", headers=form).status_code
             for _ in range(LOGIN_FAIL_LIMIT + 2)]  # fmt: skip
    assert codes[:LOGIN_FAIL_LIMIT] == [401] * LOGIN_FAIL_LIMIT and codes[-1] == 429


@pytest.mark.xfail(
    strict=True,
    reason="RT-OPS-06 (MEDIUM): the login failure limit is global, so any unauthenticated local "
    "client (Host and Origin are free to set outside a browser) that sends 10 wrong tokens a "
    "minute locks the operator out: the correct token gets 429 for as long as it continues "
    "(security.py SessionStore.too_many_failures; app.py login).",
)
def test_rt_ops_06_foreign_failures_do_not_lock_the_operator_out(dash) -> None:
    """Expected (04 §8 'a view that is safe to open'; brief scale: the dashboard made
    unavailable is a finding): the operator's correct token still logs in."""
    client, env, spy = dash
    form = {**GOOD_ORIGIN, "content-type": "application/x-www-form-urlencoded"}
    for _ in range(LOGIN_FAIL_LIMIT):
        client.post("/login", content="token=attacker-guess", headers=form)
    r = client.post("/login", content=f"token={env.token}", headers=form)
    assert r.status_code == 303, r.status_code


def test_ops_dashboard_js_has_no_markup_sinks() -> None:
    """ADV-03, HTTP-level part (L-J12): the page script never builds markup from data."""
    from importlib import resources

    js = resources.files("sentinel.monitor").joinpath("static", "app.js").read_text()
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(",
                 "new Function", "javascript:", "setAttribute(", ".src =", ".href ="):  # fmt: skip
        assert sink not in js, sink
    assert "textContent" in js
    for name in ("index.html", "login.html", "unauthorized.html"):
        page = resources.files("sentinel.monitor").joinpath("static", name).read_text().lower()
        assert "<script>" not in page and re.search(r"\son[a-z]+\s*=", page) is None, name
