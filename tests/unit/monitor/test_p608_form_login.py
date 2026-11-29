# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P6-08: the login form must work in a browser, and nothing else may open. HTTP level, in
process; no browser runs here (the browser part is `tests/adversarial/test_p608_browser_login.py`).

The defect: every response carried `Referrer-Policy: no-referrer`. Under that policy a browser
sends `Origin: null` with a form post (the Fetch standard, "append a request `Origin` header":
a request that is not `cors` mode gets `null` under `no-referrer`), and the security layer
refuses every POST whose Origin is not the page's own. So the form's `POST /login` was answered
403 in a browser, while a `fetch` (the STOP buttons, `cors` mode) was not affected.

The fix is one header value, `same-origin`. These tests pin it, with every other fixed header,
and pin that no refusal went away: `Origin: null` is still refused (whatever the `Sec-Fetch-*`
headers say; they are never trusted), a foreign or missing Origin is still refused, and a foreign
Host is still refused first.

The request headers used here are the ones Chromium 159 and Chrome 152 sent to the real page on
2026-11-29 (read at the server, by the browser tests): for the form post
`Sec-Fetch-Site: same-origin`, `Sec-Fetch-Mode: navigate`, and `Origin: null` under the old
policy or the page's origin under the new one; for a STOP click `Sec-Fetch-Mode: cors` and the
page's origin (a STOP click was accepted under the old policy too).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from monitor_testkit import Env, make_env

from sentinel.domain.run import KillChannel, KillScope
from sentinel.monitor import create_app, security
from sentinel.wiring import open_trace_reader

PORT = 18765  # in process only: nothing listens on it
BASE = f"http://127.0.0.1:{PORT}"
LOCALHOST = f"http://localhost:{PORT}"
STATIC = Path(security.__file__).parent / "static"

#: What a browser adds to the form's POST (a navigation).
FORM_POST = {"sec-fetch-mode": "navigate", "sec-fetch-dest": "document", "sec-fetch-user": "?1"}
#: What a browser adds to the page's `fetch("/api/kill")`, with the page's own two headers.
STOP_CLICK = {
    "sec-fetch-mode": "cors",
    "sec-fetch-dest": "empty",
    "x-sentinel-client": "dashboard",
    "content-type": "application/json",
}
GLOBAL_STOP = json.dumps({"scope": "global"}).encode()

FOREIGN_ORIGINS = [
    "http://evil.example",
    f"http://evil.example:{PORT}",
    f"http://127.0.0.1:{PORT + 1}",  # another local server: same site, another origin
    f"http://localhost:{PORT + 1}",
    f"https://127.0.0.1:{PORT}",
    f"http://127.0.0.1:{PORT}.evil.example",
    f"http://127.0.0.1:{PORT}/",
    f"HTTP://127.0.0.1:{PORT}",
    f"http://[::1]:{PORT}",
    "http://127.0.0.1",
    "",
]
SITES = ["same-origin", "same-site", "cross-site", "none", None]


class CountingKill:
    """A counting stand-in for `request_kill` (the pinned signature, L-I50)."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def __call__(self, scope, run_id, channel, actor, received_at, **kwargs):
        self.calls.append((scope, run_id, channel))

        class Receipt:
            request_id = "req-1"

        return Receipt()


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return make_env(tmp_path, port=PORT)


@pytest.fixture
def kill() -> CountingKill:
    return CountingKill()


@pytest.fixture
def client(env: Env, kill: CountingKill):
    app = create_app(env.settings, reader=open_trace_reader(env.settings), kill_api=kill)
    with TestClient(app, base_url=BASE) as c:
        yield c


def with_site(headers: dict[str, str], site: str | None) -> dict[str, str]:
    return headers if site is None else {**headers, "sec-fetch-site": site}


def form_login(client: TestClient, env: Env, headers: dict[str, str]):
    return client.post("/login", data={"token": env.token}, headers=headers, follow_redirects=False)


def log_in(client: TestClient, env: Env) -> None:
    response = form_login(
        client, env, {**FORM_POST, "origin": BASE, "sec-fetch-site": "same-origin"}
    )
    assert response.status_code == 303, response.text


# --- the one changed value, and every header beside it ------------------------------------------


def test_the_fixed_headers_are_these_four_and_only_the_referrer_policy_changed() -> None:
    assert security.FIXED_HEADERS == (
        (
            b"content-security-policy",
            b"default-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; "
            b"frame-ancestors 'none'; form-action 'self'",
        ),
        (b"x-content-type-options", b"nosniff"),
        (b"referrer-policy", b"same-origin"),  # before P6-08: no-referrer
        (b"cache-control", b"no-store"),
    )


def test_every_document_that_can_post_carries_exactly_one_same_origin_policy(env, client) -> None:
    """The policy of the posting document decides what Origin the browser sends. The form is
    served by `GET /login` and again by a failed login (401); `/` posts the STOP clicks."""
    documents = [
        client.get("/login"),
        client.post("/login", data={"token": "wrong-" + env.token}, headers={"origin": BASE}),
        client.get("/"),  # 401: the "login required" page
        client.post("/login", data={"token": env.token}),  # 403: no Origin
    ]
    log_in(client, env)
    documents.append(client.get("/"))
    assert [d.status_code for d in documents] == [200, 401, 401, 403, 200]
    for document in documents:
        assert document.headers.get_list("referrer-policy") == ["same-origin"]
        assert not [h for h in document.headers if h.lower().startswith("access-control-")]


def test_no_page_overrides_the_header_with_a_referrer_policy_of_its_own() -> None:
    """A `<meta name="referrer">`, a `referrerpolicy` attribute or `rel="noreferrer"` in the
    page would replace the header's policy for that document or element."""
    pages = sorted(STATIC.glob("*.html"))
    assert {p.name for p in pages} == {"index.html", "login.html", "unauthorized.html"}
    for page in pages:
        html = page.read_text(encoding="utf-8")
        assert not re.search(r"<meta[^>]*referrer", html, re.I), page.name
        assert not re.search(r"referrerpolicy|noreferrer", html, re.I), page.name
    script = (STATIC / "app.js").read_text(encoding="utf-8")
    assert not re.search(r"referrerPolicy|referrer\s*:", script), "a fetch sets its own policy"


def test_the_page_has_no_address_outside_itself() -> None:
    """Why `same-origin` gives a foreign server nothing: the page names no other origin, and
    its CSP (`default-src 'self'`, `form-action 'self'`) refuses one that is injected."""
    for name in ("index.html", "login.html", "unauthorized.html", "app.js", "app.css"):
        text = (STATIC / name).read_text(encoding="utf-8")
        assert not re.search(r"https?:|//[a-z0-9]|url\(|@import", text, re.I), name
    assert "default-src 'self'" in security.CSP and "form-action 'self'" in security.CSP


# --- the form post a browser sends ---------------------------------------------------------------


@pytest.mark.parametrize("origin", [BASE, LOCALHOST])
def test_the_form_post_a_browser_sends_under_same_origin_logs_in(env, client, origin) -> None:
    host = origin.removeprefix("http://")
    response = form_login(
        client,
        env,
        {**FORM_POST, "origin": origin, "host": host, "sec-fetch-site": "same-origin"},
    )
    assert response.status_code == 303 and response.headers["location"] == "/"
    assert "sentinel_session=" in response.headers["set-cookie"]


@pytest.mark.parametrize("site", SITES)
def test_origin_null_is_refused_on_login_whatever_the_fetch_metadata_says(
    env, client, site
) -> None:
    """`Origin: null` with `Sec-Fetch-Site: same-origin` is what a browser sent under the old
    policy. It is not accepted: a sandboxed frame and a foreign page with `no-referrer` send
    `null` too, and the layer never reads a `Sec-Fetch-*` header."""
    response = form_login(client, env, with_site({**FORM_POST, "origin": "null"}, site))
    assert response.status_code == 403 and response.text == "forbidden"
    assert "set-cookie" not in response.headers
    assert client.get("/api/runs").status_code == 401


@pytest.mark.parametrize("site", SITES)
def test_origin_null_is_refused_on_the_kill_route_with_a_session(env, client, kill, site) -> None:
    log_in(client, env)
    headers = with_site({**STOP_CLICK, "origin": "null"}, site)
    assert client.post("/api/kill", content=GLOBAL_STOP, headers=headers).status_code == 403
    assert kill.calls == []


@pytest.mark.parametrize("origin", FOREIGN_ORIGINS)
def test_a_foreign_origin_is_refused_on_login_even_with_same_origin_metadata(
    env, client, origin
) -> None:
    response = form_login(
        client, env, {**FORM_POST, "origin": origin, "sec-fetch-site": "same-origin"}
    )
    assert response.status_code == 403
    assert "set-cookie" not in response.headers


@pytest.mark.parametrize("origin", FOREIGN_ORIGINS)
def test_a_foreign_origin_is_refused_on_the_kill_route_with_a_session(
    env, client, kill, origin
) -> None:
    log_in(client, env)
    headers = {**STOP_CLICK, "origin": origin, "sec-fetch-site": "same-origin"}
    assert client.post("/api/kill", content=GLOBAL_STOP, headers=headers).status_code == 403
    assert kill.calls == []


@pytest.mark.parametrize("site", SITES)
def test_a_post_without_an_origin_is_refused_on_both_routes(env, client, kill, site) -> None:
    """A client that is not a browser (curl, a script) and sends no Origin: refused as before."""
    response = form_login(client, env, with_site(dict(FORM_POST), site))
    assert response.status_code == 403 and "set-cookie" not in response.headers
    log_in(client, env)
    headers = with_site(dict(STOP_CLICK), site)
    assert client.post("/api/kill", content=GLOBAL_STOP, headers=headers).status_code == 403
    assert kill.calls == []


def test_two_origin_headers_are_refused_even_when_one_is_the_pages_own(env, client) -> None:
    for pair in ([BASE, "http://evil.example"], ["null", BASE], [BASE, BASE]):
        response = client.post(
            "/login",
            content=f"token={env.token}",
            headers=[
                ("content-type", "application/x-www-form-urlencoded"),
                *[("origin", value) for value in pair],
            ],
            follow_redirects=False,
        )
        assert response.status_code == 403, pair
        assert "set-cookie" not in response.headers


# --- the Host check comes first and is unchanged --------------------------------------------------


@pytest.mark.parametrize(
    "host",
    [
        "evil.example",
        f"evil.example:{PORT}",
        "127.0.0.1",
        f"127.0.0.1:{PORT + 1}",
        f"localhost.evil.example:{PORT}",
        f"127.0.0.1.:{PORT}",
        f"[::1]:{PORT}",
    ],
)
def test_a_foreign_host_is_refused_first_on_every_post_and_on_the_login_page(
    env, client, kill, host
) -> None:
    """DNS rebinding: the browser's request is same-origin in the browser's eyes (so its Origin
    names the foreign host and its metadata says same-origin); the Host header gives it away.
    Even with the page's own Origin sent beside it, the answer is 421."""
    log_in(client, env)
    for origin in (f"http://{host}", BASE):
        form = {**FORM_POST, "origin": origin, "host": host, "sec-fetch-site": "same-origin"}
        response = form_login(client, env, form)
        assert response.status_code == 421 and "set-cookie" not in response.headers
        stop = {**STOP_CLICK, "origin": origin, "host": host, "sec-fetch-site": "same-origin"}
        assert client.post("/api/kill", content=GLOBAL_STOP, headers=stop).status_code == 421
    page = client.get("/login", headers={"host": host})
    assert page.status_code == 421 and "<form" not in page.text
    assert kill.calls == []


def test_the_accepted_hosts_and_origins_are_the_two_loopback_names_of_this_port(env) -> None:
    layer = security.SecurityMiddleware(None, port=PORT, sessions=security.SessionStore())
    assert layer.hosts == {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
    assert layer.origins == {BASE, LOCALHOST}
    assert "null" not in layer.origins


# --- the STOP click of the page -------------------------------------------------------------------


@pytest.mark.parametrize("origin", [BASE, LOCALHOST])
def test_the_stop_request_the_page_sends_is_accepted_once(env, client, kill, origin) -> None:
    host = origin.removeprefix("http://")
    form = {**FORM_POST, "origin": origin, "host": host, "sec-fetch-site": "same-origin"}
    assert form_login(client, env, form).status_code == 303
    headers = {**STOP_CLICK, "origin": origin, "host": host, "sec-fetch-site": "same-origin"}
    response = client.post("/api/kill", content=GLOBAL_STOP, headers=headers)
    assert response.status_code == 202 and response.json()["status"] == "kill requested"
    assert kill.calls == [(KillScope.GLOBAL, None, KillChannel.DASHBOARD)]


def test_the_stop_request_of_a_foreign_page_is_refused_with_the_operators_session(
    env, client, kill
) -> None:
    """Another local server (`127.0.0.1`, another port) is the same site, so a `SameSite=Strict`
    cookie goes with its request: the Origin check is what refuses it. First with the headers a
    foreign page can send without a preflight, then with all of the page's own headers."""
    log_in(client, env)
    foreign = f"http://127.0.0.1:{PORT + 1}"
    simple = {"origin": foreign, "sec-fetch-site": "same-site", "sec-fetch-mode": "no-cors"}
    simple["content-type"] = "text/plain;charset=UTF-8"
    assert client.post("/api/kill", content=GLOBAL_STOP, headers=simple).status_code == 403
    full = {**STOP_CLICK, "origin": foreign, "sec-fetch-site": "same-site"}
    assert client.post("/api/kill", content=GLOBAL_STOP, headers=full).status_code == 403
    assert client.request("OPTIONS", "/api/kill", headers={"origin": foreign}).status_code == 405
    assert kill.calls == []
