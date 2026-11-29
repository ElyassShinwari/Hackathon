# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-15 acceptance (a)-(f), (h), (i-http), (l), (m): HOST-01, session, Origin, CSP, no inline
script, no token in the page, read-only, path safety. In process; no Docker, no network."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from monitor_testkit import Env, make_env, tree_hashes, write_story

from sentinel.config import MonitorSettings
from sentinel.monitor import MonitorConfigError, create_app
from sentinel.wiring import open_trace_reader

PORT = 8765
ORIGIN = {"origin": f"http://127.0.0.1:{PORT}"}
CSP_DIRECTIVES = (
    "default-src 'self'",
    "script-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "frame-ancestors 'none'",
    "form-action 'self'",
)


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return make_env(tmp_path, port=PORT)


@pytest.fixture
def client(env: Env):
    app = create_app(env.settings, reader=open_trace_reader(env.settings))
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as c:
        yield c


def login(client: TestClient, env: Env) -> None:
    response = client.post(
        "/login", data={"token": env.token}, headers=ORIGIN, follow_redirects=False
    )
    assert response.status_code == 303, response.text


def assert_headers(response) -> None:
    csp = response.headers["content-security-policy"]
    for directive in CSP_DIRECTIVES:
        assert directive in csp.split("; "), (directive, csp)
    assert "unsafe" not in csp and "*" not in csp and "data:" not in csp
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "same-origin"  # P6-08: was no-referrer
    assert response.headers["cache-control"] == "no-store"
    assert not [h for h in response.headers if h.lower().startswith("access-control-")]


# (a) HOST-01, Host part ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    ["/", "/login", "/static/app.js", "/static/app.css", "/api/runs", "/api/runs/{run}/events"],
)
@pytest.mark.parametrize(
    "host", ["evil.example:8765", "127.0.0.1", "127.0.0.1:9", "localhost.evil:8765"]
)
def test_wrong_host_is_refused_even_with_a_valid_cookie(env, client, path, host) -> None:
    run_id = write_story(env)
    login(client, env)
    response = client.get(path.format(run=run_id), headers={"host": host})
    assert response.status_code in (403, 421)
    assert run_id not in response.text
    assert_headers(response)


def test_wrong_host_on_login_post_is_refused(env, client) -> None:
    response = client.post(
        "/login", data={"token": env.token}, headers={**ORIGIN, "host": "evil.example:8765"}
    )
    assert response.status_code in (403, 421)
    assert "set-cookie" not in response.headers


def test_localhost_host_is_accepted(client) -> None:
    assert client.get("/login", headers={"host": f"localhost:{PORT}"}).status_code == 200


def _raw_get(app, headers: list[tuple[bytes, bytes]]) -> int:
    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/login",
        "raw_path": b"/login",
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 1),
        "server": ("127.0.0.1", PORT),
    }
    asyncio.run(app(scope, receive, send))
    return sent[0]["status"]


def test_missing_and_repeated_host_are_refused(env) -> None:
    app = create_app(env.settings, reader=open_trace_reader(env.settings))
    good = (b"host", f"127.0.0.1:{PORT}".encode())
    assert _raw_get(app, []) in (400, 403, 421)
    assert _raw_get(app, [good, good]) in (400, 403, 421)
    assert _raw_get(app, [good, (b"host", b"evil.example:8765")]) in (400, 403, 421)
    assert _raw_get(app, [good]) == 200


# (b) token hygiene ------------------------------------------------------------------------------


def test_token_is_in_no_log_and_no_data_file(env, client, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    client.get(f"/?token={env.token}")
    client.get(f"/login?token={env.token}")
    client.post("/login", data={"token": env.token + "x"}, headers=ORIGIN)
    login(client, env)
    client.get(f"/api/runs?token={env.token}&access_token={env.token}")
    # The test client's own httpx logger records its own request URLs; the server side is the
    # rest of the records (the app and uvicorn loggers).
    server_log = "\n".join(
        r.getMessage() for r in caplog.records if not r.name.startswith(("httpx", "httpcore"))
    )
    assert env.token not in server_log and server_log
    for path in env.settings.data_dir.rglob("*"):
        if path.is_file():
            assert env.token.encode() not in path.read_bytes(), path


def test_token_in_the_query_string_is_ignored(env, client) -> None:
    for path in ("/", "/api/runs", "/static/app.js"):
        assert client.get(f"{path}?token={env.token}").status_code == 401
    assert "set-cookie" not in client.get(f"/login?token={env.token}").headers


def test_failed_login_sets_no_cookie_and_is_logged_without_the_value(env, client, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    wrong = "wrong-" + env.token
    response = client.post("/login", data={"token": wrong}, headers=ORIGIN)
    assert response.status_code == 401 and "set-cookie" not in response.headers
    server_log = "\n".join(
        r.getMessage() for r in caplog.records if not r.name.startswith(("httpx", "httpcore"))
    )
    assert wrong not in server_log and "login failed" in server_log


def test_login_is_rate_limited(env, client) -> None:
    for _ in range(10):
        assert client.post("/login", data={"token": "no"}, headers=ORIGIN).status_code == 401
    # RT-OPS-06: past the limit a wrong token gets 429, but the right one is never locked out.
    assert client.post("/login", data={"token": "no"}, headers=ORIGIN).status_code == 429
    ok = client.post("/login", data={"token": env.token}, headers=ORIGIN)
    assert [r.status_code for r in ok.history] == [303]  # logged in, then redirected to "/"
    assert ok.status_code == 200 and ok.history[0].cookies.get("sentinel_session")


# (c) session ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path", ["/", "/static/app.js", "/api/runs", "/api/runs/01JDQ8Z5V3W6X7Y8Z9ABCDEFGH/events"]
)
def test_no_session_gives_401_and_no_data(env, client, path) -> None:
    run_id = write_story(env)
    response = client.get(path)
    assert response.status_code == 401
    assert run_id not in response.text and "tool.requested" not in response.text
    assert_headers(response)


def test_the_login_page_and_stylesheet_need_no_session(client) -> None:
    assert client.get("/login").status_code == 200
    assert client.get("/static/app.css").status_code == 200


def test_unknown_cookie_is_no_session(env, client) -> None:
    client.cookies.set("sentinel_session", "not-a-session")
    assert client.get("/api/runs").status_code == 401


def test_login_cookie_flags_and_value(env, client) -> None:
    response = client.post(
        "/login", data={"token": env.token}, headers=ORIGIN, follow_redirects=False
    )
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie.replace("Strict", "strict")
    value = re.match(r"sentinel_session=([^;]+);", cookie).group(1)
    assert value != env.token and env.token not in cookie and len(value) >= 32
    assert client.get("/api/runs").status_code == 200


def test_login_body_over_4_kib_is_refused(env, client) -> None:
    response = client.post(
        "/login",
        content=b"token=" + b"a" * 5000,
        headers={**ORIGIN, "content-type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 413 and "set-cookie" not in response.headers


def test_login_needs_form_content_type(env, client) -> None:
    response = client.post("/login", json={"token": env.token}, headers=ORIGIN)
    assert response.status_code == 415


# (d) Origin -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [{}, {"origin": "http://evil.example"}, {"origin": "http://127.0.0.1:1"}, {"origin": "null"}],
)
def test_login_with_a_foreign_or_missing_origin_is_403(env, client, headers) -> None:
    response = client.post("/login", data={"token": env.token}, headers=headers)
    assert response.status_code == 403
    assert "set-cookie" not in response.headers
    assert_headers(response)


def test_login_with_localhost_origin_is_accepted(env, client) -> None:
    response = client.post(
        "/login",
        data={"token": env.token},
        headers={"origin": f"http://localhost:{PORT}"},
        follow_redirects=False,
    )
    assert response.status_code == 303


# (e) headers on every response type -------------------------------------------------------------


def test_every_response_type_carries_the_headers(env, client) -> None:
    run_id = write_story(env)
    responses = [
        client.get("/login"),  # html
        client.get("/static/app.css"),  # css
        client.get("/nope"),  # 404
        client.get("/", headers={"host": "evil.example"}),  # 421
        client.get("/api/runs"),  # 401
        client.post("/login", data={"token": "x"}),  # 403
        client.post("/api/runs"),  # 405
    ]
    login(client, env)
    responses += [
        client.get("/"),
        client.get("/static/app.js"),
        client.get("/api/runs"),
        client.get(f"/api/runs/{run_id}/events"),  # SSE (ends: the run is closed)
        client.get("/api/runs/not-a-run/events"),
    ]
    kinds = {r.headers["content-type"].split(";")[0] for r in responses}
    assert {
        "text/html",
        "text/css",
        "text/javascript",
        "application/json",
        "text/event-stream",
    } <= kinds
    for response in responses:
        assert_headers(response)


# (f) no inline script; (h) no token or session value in the page --------------------------------


def test_served_html_has_no_inline_script_handler_or_style(env, client) -> None:
    login(client, env)
    for path in ("/", "/login"):
        html = client.get(path).text
        assert not re.search(r"<script(?![^>]*\bsrc=)", html, re.I)
        assert not re.search(r"\son\w+\s*=", html, re.I)
        assert "javascript:" not in html.lower()
        assert not re.search(r"\sstyle\s*=|<style", html, re.I)
        assert not re.search(r"(src|href)=[\"']?https?:", html, re.I)


def test_no_token_or_session_value_in_html_js_css(env, client) -> None:
    response = client.post(
        "/login", data={"token": env.token}, headers=ORIGIN, follow_redirects=False
    )
    sid = re.match(r"sentinel_session=([^;]+);", response.headers["set-cookie"]).group(1)
    for path in ("/", "/login", "/static/app.js", "/static/app.css"):
        body = client.get(path).text
        assert env.token not in body and sid not in body


# (g) DOM sinks ----------------------------------------------------------------------------------

SINKS = [
    r"\binnerHTML\b",
    r"\bouterHTML\b",
    r"\binsertAdjacentHTML\b",
    r"\bdocument\s*\.\s*write(ln)?\b",
    r"\beval\s*\(",
    r"\bnew\s+Function\b|\bFunction\s*\(",
    r"\bset(Timeout|Interval)\s*\(\s*[\"'`]",
    r"\bDOMParser\b",
    r"\bcreateContextualFragment\b",
    r"\bsrcdoc\b",
]


def sink_hits(js: str) -> list[str]:
    return [p for p in SINKS if re.search(p, js)]


def test_served_js_has_no_dom_sink(env, client) -> None:
    login(client, env)
    js = client.get("/static/app.js").text
    assert sink_hits(js) == []
    # `.href`/`.src` assignments and attribute setters would turn a server value into a URL.
    assert not re.search(r"\.(href|src)\s*=|setAttribute", js)


def test_the_sink_scan_fails_when_a_sink_is_added(env, client) -> None:
    login(client, env)
    js = client.get("/static/app.js").text + "\nel.innerHTML = value;\n"
    assert sink_hits(js) == [r"\binnerHTML\b"]


# (i) ADV-03, HTTP part ----------------------------------------------------------------------------


def test_hostile_event_text_reaches_the_client_only_as_json_strings(env, client) -> None:
    from monitor_testkit import run_created

    from sentinel.domain.common import new_ulid
    from sentinel.domain.run import Outcome

    run_id = new_ulid()
    env.writer.index.save_run(__import__("monitor_testkit").make_run(run_id))
    payloads = [
        "<img src=x onerror=alert(1)>",
        "<script>alert(1)</script>",
        "javascript:alert(1)",
        "<svg onload=alert(1)></svg>",
        "line\nevent: end\ndata: {}",
    ]
    draft = run_created(run_id, summary=payloads[0])
    assert env.writer.write(draft).status.value == "persisted"
    for text in payloads[1:]:
        from monitor_testkit import tool_requested

        d = tool_requested(run_id, summary=text.replace("\n", " "))
        d = d.model_copy(update={"data": {**d.data, "arguments": {"note": text}}})
        assert env.writer.write(d).status.value == "persisted"
    env.writer.close_run(run_id, Outcome.FAILED)
    login(client, env)
    stream = client.get(f"/api/runs/{run_id}/events")
    assert stream.headers["content-type"].startswith("text/event-stream")
    messages = [m for m in stream.text.split("\n\n") if m.strip()]
    # the injected "event: end" text is inside a JSON string, so only the real end event frames
    assert sum(1 for m in messages if m.startswith("event: end")) == 1
    assert all(m.startswith(("id: ", "event: end")) for m in messages)
    assert "<script>" in stream.text  # present, as an escaped-in-JSON string value
    for path in ("/", "/login", "/static/app.js", "/static/app.css", "/api/runs"):
        body = client.get(path).text
        assert "onerror=alert" not in body and "<script>alert" not in body


@pytest.mark.parametrize("path", ["/rearm", "/kill", "/api/rearm", "/api/runs/x/kill"])
@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH"])
def test_no_privileged_endpoint_with_or_without_a_session(env, client, path, method) -> None:
    without = client.request(method, path, headers=ORIGIN)
    login(client, env)
    with_session = client.request(method, path, headers=ORIGIN)
    assert without.status_code in (404, 405) and with_session.status_code in (404, 405)


# (l) read-only; (m) path safety -------------------------------------------------------------------


def test_a_session_of_requests_changes_nothing_on_disk(env, client) -> None:
    run_id = write_story(env)
    before = tree_hashes(env.settings.data_dir)
    assert before
    login(client, env)
    client.get("/")
    client.get("/api/runs")
    client.get(f"/api/runs/{run_id}/events")
    client.get("/api/runs/01JDQ8Z5V3W6X7Y8Z9ABCDEFGH/events")
    assert tree_hashes(env.settings.data_dir) == before


def test_only_login_accepts_a_method_other_than_get(env, client) -> None:
    login(client, env)
    for path in ("/", "/static/app.js", "/static/app.css", "/api/runs", "/login"):
        for method in ("PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"):
            assert client.request(method, path, headers=ORIGIN).status_code == 405, (method, path)
    for path in ("/", "/static/app.js", "/api/runs"):
        assert client.post(path, headers=ORIGIN).status_code == 405


@pytest.mark.parametrize(
    "run_id",
    [
        "..",
        "../x",
        "%2e%2e%2fx",
        "%2Fetc%2Fpasswd",
        "A" * 5000,
        "01JDQ8Z5V3W6X7Y8Z9ABCDEFGH",
        "x y",
    ],
)
def test_bad_or_unknown_run_ids_are_404_and_open_no_file(env, client, run_id, monkeypatch) -> None:
    opened: list = []
    real_open = open

    def spy(file, *args, **kwargs):
        opened.append(str(file))
        return real_open(file, *args, **kwargs)

    login(client, env)
    monkeypatch.setattr("builtins.open", spy)
    response = client.get(f"/api/runs/{run_id}/events")
    monkeypatch.undo()
    assert response.status_code in (400, 404)
    assert not [p for p in opened if "traces" in p or "runs" in p and p.endswith(".jsonl")]


# startup refusals -----------------------------------------------------------------------------------


def test_no_token_refuses_to_start_and_names_doctor(tmp_path) -> None:
    env = make_env(tmp_path, token=None)
    with pytest.raises(MonitorConfigError, match="doctor"):
        create_app(env.settings, reader=open_trace_reader(env.settings))


def test_a_short_token_refuses_to_start(tmp_path) -> None:
    env = make_env(tmp_path, token="short")
    with pytest.raises(MonitorConfigError, match="doctor"):
        create_app(env.settings, reader=open_trace_reader(env.settings))


def test_a_non_loopback_host_cannot_be_configured() -> None:
    with pytest.raises(ValueError):
        MonitorSettings(host="0.0.0.0")  # noqa: S104  (the settings must refuse it)


def test_c10_internal_error_500_carries_the_security_headers(env: Env, monkeypatch) -> None:
    reader = open_trace_reader(env.settings)

    def boom(*args, **kwargs):
        raise RuntimeError("forced internal error")

    monkeypatch.setattr(reader, "list_runs", boom)
    app = create_app(env.settings, reader=reader)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}", raise_server_exceptions=False) as c:
        login(c, env)
        response = c.get("/api/runs")
    assert response.status_code == 500
    assert "forced internal error" not in response.text
    assert_headers(response)
