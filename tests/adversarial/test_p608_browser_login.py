# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P6-08, browser part: the login form and the STOP buttons, used as a person uses them.

Every test here is marked `browser` (off by default; run with `pytest -m browser`) and drives a
real browser against the real `monitor.serve` on a free loopback port. No test logs in through
an API request with a hand-set Origin: that shortcut is what hid the defect. The token is typed
into the form and the button is pressed, so the browser itself decides which Origin it sends.

The defect (found by the independent evaluation of 2026-11-29): the page sent
`Referrer-Policy: no-referrer`, so a browser sent `Origin: null` with the form's POST, and the
security layer answered 403 (seen in Chromium 159 and Chrome 152). The fix is that one header
value, now `same-origin`; with the old value the form-login tests here fail with `Origin: null`
and 403.

The header assertions read what arrived at the server (a recording wrapper around the app that
`serve` builds, outside the security layer), not what the browser driver reports about a request.

What is shown:

- the form login works at `127.0.0.1` and at `localhost`, in the bundled Chromium and, when it
  is installed, in the system's Chrome; the browser names the page's own origin;
- a wrong token shows the form again (401), and the right token then works from that page;
- both STOP buttons work from the page after a form login: the request reaches the kill API
  once per click (a counting stand-in behind the real seam; nothing is stopped);
- a STOP click whose answer is late (longer than the page's 3 s wait), an error (500) or lost
  is never called "not delivered": the note says what is known, and the STOP file line says
  "present" within 2 s of the click when the kill wrote the file (only into the test's own
  data directory);
- pages of a foreign origin, served by a second local server, are still refused: a form post
  with the right token (403, no cookie), the same from a `no-referrer` page and from a
  sandboxed frame (both `Origin: null`, 403), and a STOP request sent with the operator's
  session cookie (403, the kill API is never reached);
- a foreign name that resolves to 127.0.0.1 (DNS rebinding) is still answered 421 by the Host
  check, for the login page, a login with the right token and a STOP request.

A test skips with a printed reason when Playwright or the browser is not installed. Nothing
here downloads a browser. Both servers bind 127.0.0.1 only and are stopped after each test.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit" / "monitor"))

from monitor_testkit import make_env, make_run, run_created, transition  # noqa: E402
from test_adv03_browser import Live, free_port  # noqa: E402

from sentinel.domain.common import new_ulid  # noqa: E402
from sentinel.domain.run import KillChannel, KillScope  # noqa: E402
from sentinel.domain.seams import SEAM_PATHS  # noqa: E402
from sentinel.killswitch.stop_request import StopFileContent, write_stop_file  # noqa: E402
from sentinel.monitor import server as server_module  # noqa: E402

pytestmark = pytest.mark.browser

REFUSED = "POST refused: missing or foreign Origin"
#: None: the Chromium that Playwright installs. "chrome": the system's Chrome, when installed.
BROWSERS = [pytest.param(None, id="chromium"), pytest.param("chrome", id="system-chrome")]


def _playwright():
    return pytest.importorskip("playwright.sync_api", reason="Playwright is not installed")


def _launch(pw, channel: str | None = None, args: list[str] | None = None):
    try:
        if channel:
            return pw.chromium.launch(channel=channel, args=args or [])
        return pw.chromium.launch(args=args or [])
    except Exception as exc:  # no browser binary installed
        pytest.skip(f"browser {channel or 'chromium'} is not installed ({type(exc).__name__})")


def submit_login_form(page, base: str, token: str, *, open_page: bool = True) -> int:
    """Type the token into the page's own form and press its button. Returns the status of
    the answer to the form's POST (before any redirect), as the browser saw it."""
    if open_page:
        page.goto(f"{base}/login")
    page.fill("#token", token)
    with page.expect_response(
        lambda r: r.request.method == "POST" and r.url == f"{base}/login"
    ) as info:
        page.click("button[type=submit]")
    return info.value.status


class Received:
    """One POST or OPTIONS request as the server received it, with the status it answered."""

    def __init__(self, scope) -> None:
        self.method: str = scope["method"]
        self.path: str = scope["path"]
        self.headers = [
            (k.decode("latin-1").lower(), v.decode("latin-1")) for k, v in scope["headers"]
        ]
        self.status: int | None = None

    def all(self, name: str) -> list[str]:
        return [value for key, value in self.headers if key == name]

    def one(self, name: str) -> str | None:
        values = self.all(name)
        assert len(values) <= 1, (name, values)
        return values[0] if values else None


def _record_what_the_server_receives(monkeypatch: pytest.MonkeyPatch) -> list[Received]:
    """Wrap the app `serve` builds, outside the security layer, and keep every POST and OPTIONS
    request with its answer. The tests assert on what arrived at the server, which is what the
    security layer judges; the real layer and routes run unchanged behind the wrapper."""
    received: list[Received] = []
    original = server_module.create_app

    def recording_create_app(settings):
        app = original(settings)

        async def recorder(scope, receive, send):
            if scope["type"] != "http" or scope["method"] not in ("POST", "OPTIONS"):
                await app(scope, receive, send)
                return
            record = Received(scope)
            received.append(record)

            async def noting_send(message):
                if message["type"] == "http.response.start":
                    record.status = message["status"]
                await send(message)

            await app(scope, receive, noting_send)

        return recorder

    monkeypatch.setattr(server_module, "create_app", recording_create_app)
    return received


def session_cookies(context) -> list[dict]:
    return [c for c in context.cookies() if c["name"] == "sentinel_session"]


class _CountingKill:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        #: A test's stand-in for what the real kill does before it answers (may raise).
        self.behaviour = None

    def __call__(self, scope, run_id, channel, actor, received_at, **kwargs):
        self.calls.append((scope, run_id, channel))
        if self.behaviour is not None:
            self.behaviour(kwargs["settings"], channel, actor)

        class Receipt:
            request_id = "req-1"

        return Receipt()


def _fake_kill_behind_the_seam(monkeypatch: pytest.MonkeyPatch) -> _CountingKill:
    """`serve` resolves the kill API through its seam at start; point the seam at a counter."""
    fake = _CountingKill()
    module = types.ModuleType("p608_fake_channels")
    module.request_kill = fake
    monkeypatch.setitem(sys.modules, "p608_fake_channels", module)
    monkeypatch.setitem(SEAM_PATHS, "request_kill", "p608_fake_channels:request_kill")
    return fake


@pytest.fixture
def live(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    fake = _fake_kill_behind_the_seam(monkeypatch)
    received = _record_what_the_server_receives(monkeypatch)
    env = make_env(tmp_path, port=free_port())
    server = Live(env, monkeypatch)
    server.kill = fake
    server.received = received
    server.start()
    try:
        yield server
    finally:
        server.stop()


# --- the form login ------------------------------------------------------------------------------


@pytest.mark.parametrize("channel", BROWSERS)
def test_p608_the_login_form_works_in_a_browser(live, channel) -> None:
    sync_api = _playwright()
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw, channel)
        try:
            for host in ("127.0.0.1", "localhost"):
                base = f"http://{host}:{live.env.port}"
                context = browser.new_context()
                page = context.new_page()
                page.set_default_timeout(10_000)
                status = submit_login_form(page, base, live.env.token)
                sent = live.received[-1]
                assert (sent.method, sent.path, sent.status) == ("POST", "/login", status)
                # The browser, not the test, chose these. Under `no-referrer` it sent
                # `Origin: null` here, and the answer was 403.
                assert (sent.all("origin"), status) == ([base], 303), (browser.version, host)
                assert sent.one("host") == f"{host}:{live.env.port}"
                assert sent.one("sec-fetch-site") == "same-origin"
                assert sent.one("sec-fetch-mode") == "navigate"
                page.wait_for_url(f"{base}/")
                assert page.title() == "SENTINEL live monitor"
                (cookie,) = session_cookies(context)
                assert cookie["httpOnly"] is True and cookie["sameSite"] == "Strict"
                assert live.env.token not in cookie["value"]
                # The page's own script reads the run list with the session it just got.
                page.wait_for_function(
                    "() => document.getElementById('instance-stop').textContent"
                    " === 'STOP file: absent'"
                )
                assert page.request.get(f"{base}/api/runs").status == 200
                print(f"P6-08 form login: {browser.version} at {host}: 303, Origin = page origin")
                context.close()
        finally:
            browser.close()


def test_p608_a_wrong_token_shows_the_form_again_and_the_right_one_then_works(live) -> None:
    sync_api = _playwright()
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        try:
            context = browser.new_context()
            page = context.new_page()
            page.set_default_timeout(10_000)
            status = submit_login_form(page, live.base, "wrong-" + live.env.token)
            assert status == 401 and live.received[-1].all("origin") == [live.base]
            assert session_cookies(context) == []
            assert page.locator("form[action='/login'] #token").count() == 1
            # The 401 answer is a document of its own: its form must post with an Origin too.
            status = submit_login_form(page, live.base, live.env.token, open_page=False)
            assert status == 303 and live.received[-1].all("origin") == [live.base]
            page.wait_for_url(f"{live.base}/")
            assert len(session_cookies(context)) == 1
            assert [r.status for r in live.received] == [401, 303]
        finally:
            browser.close()


def test_p608_the_login_required_page_leads_to_a_form_that_works(live) -> None:
    """A person opens `/` first: 401 and a link to the form. Following it must end logged in."""
    sync_api = _playwright()
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        try:
            page = browser.new_context().new_page()
            page.set_default_timeout(10_000)
            assert page.goto(f"{live.base}/").status == 401
            page.click("a[href='/login']")
            page.wait_for_url(f"{live.base}/login")
            status = submit_login_form(page, live.base, live.env.token, open_page=False)
            assert status == 303 and live.received[-1].all("origin") == [live.base]
            page.wait_for_url(f"{live.base}/")
        finally:
            browser.close()


# --- the STOP buttons, after a form login --------------------------------------------------------


@pytest.mark.parametrize("channel", BROWSERS)
def test_p608_both_stop_buttons_work_from_the_page_after_a_form_login(live, channel) -> None:
    run_id = new_ulid()
    live.env.writer.index.save_run(make_run(run_id, scripted=True))
    assert live.env.writer.write(run_created(run_id, scripted=True)).status.value == "persisted"
    assert live.env.writer.write(transition(run_id)).status.value == "persisted"
    sync_api = _playwright()
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw, channel)
        try:
            page = browser.new_context().new_page()
            page.set_default_timeout(10_000)
            status = submit_login_form(page, live.base, live.env.token)
            assert status == 303, "the form login failed"
            page.wait_for_url(f"{live.base}/")
            page.locator("#runs button").first.click()
            page.wait_for_function("() => document.getElementById('conn').textContent === 'live'")
            expected = [
                ("#stop-run", (KillScope.RUN, run_id, KillChannel.DASHBOARD)),
                ("#stop-all", (KillScope.GLOBAL, None, KillChannel.DASHBOARD)),
            ]
            for number, (button, call) in enumerate(expected, start=1):
                with page.expect_response(
                    lambda r: r.request.method == "POST" and r.url == f"{live.base}/api/kill"
                ) as info:
                    page.locator(button).click()
                answer = info.value
                sent = live.received[-1]
                assert (sent.method, sent.path, sent.status) == ("POST", "/api/kill", answer.status)
                assert sent.all("origin") == [live.base], (button, sent.all("origin"))
                assert sent.one("sec-fetch-site") == "same-origin"
                assert sent.one("sec-fetch-mode") == "cors"
                assert sent.one("x-sentinel-client") == "dashboard"
                assert answer.status == 202, (button, answer.status)
                assert len(live.kill.calls) == number and live.kill.calls[-1] == call
                page.wait_for_function(
                    "() => document.getElementById('kill-note').textContent"
                    " === 'kill requested; waiting for kill.completed'"
                )
            print(f"P6-08 STOP buttons: {browser.version}: 202 and 202, one kill call each")
        finally:
            browser.close()


# --- what the page says when the answer to a STOP click is late, an error, or missing ------------

ADVICE = "check the STOP file line above, or run `sentinel stop`"
NO_ANSWER_IN_TIME = f"kill request sent, no answer within 3 s: {ADVICE}"
SERVER_ERROR = (
    "the server reported an error for the kill request (HTTP 500); "
    f"the stop may still be in force: {ADVICE}"
)
NO_ANSWER = f"no answer to the kill request (connection failed): {ADVICE}"


def _stop_file_then(then):
    """What the real kill does first, in the throwaway data directory: the STOP file, written
    by the kill switch's own writer. Then `then()`, the rest of this stand-in."""

    def behaviour(settings, channel, actor) -> None:
        content = StopFileContent(requested_at_ns=time.time_ns(), channel=channel, actor=actor)
        write_stop_file(settings.stop_file, content)
        then()

    return behaviour


def _click_stop_and_watch(page) -> tuple[bool, str]:
    """Click EMERGENCY STOP. Returns whether the page's STOP file line said "present" within
    2 s of the click, and the note the page settled on."""
    assert page.inner_text("#instance-stop") == "STOP file: absent"
    page.locator("#stop-all").click()
    try:
        page.wait_for_function(
            "() => document.getElementById('instance-stop').textContent === 'STOP file: present'",
            timeout=2_000,
        )
        present_in_time = True
    except Exception as exc:
        if type(exc).__name__ != "TimeoutError":
            raise
        present_in_time = False
    page.wait_for_function(
        "() => document.getElementById('kill-note').textContent !== 'sending kill request...'",
        timeout=8_000,
    )
    return present_in_time, page.inner_text("#kill-note")


def _logged_in_page(browser, live):
    page = browser.new_context().new_page()
    page.set_default_timeout(10_000)
    status = submit_login_form(page, live.base, live.env.token)
    assert status == 303, "the form login failed"
    page.wait_for_url(f"{live.base}/")
    page.wait_for_function(
        "() => document.getElementById('instance-stop').textContent === 'STOP file: absent'"
    )
    return page


def test_p608_a_stop_that_outlasts_the_pages_wait_is_not_called_undelivered(live) -> None:
    """The kill behind `/api/kill` writes the STOP file at once and then needs longer than the
    page's 3 s wait (the container sweep can). The stop is in force; the page must not say the
    request was not delivered, and its STOP file line must say "present" soon after the click,
    while the request is still open."""
    release = threading.Event()

    def outlast_the_page() -> None:
        release.wait(timeout=8)
        raise RuntimeError("the sweep failed, after the page stopped waiting")

    live.kill.behaviour = _stop_file_then(outlast_the_page)
    sync_api = _playwright()
    try:
        with sync_api.sync_playwright() as pw:
            browser = _launch(pw)
            try:
                page = _logged_in_page(browser, live)
                clicked = time.monotonic()
                present_in_time, note = _click_stop_and_watch(page)
                waited = time.monotonic() - clicked
                assert (present_in_time, note) == (True, NO_ANSWER_IN_TIME)
                assert "not delivered" not in note
                assert 2.5 < waited < 6, "the page's 3 s limit is unchanged"
                assert page.inner_text("#instance-stop") == "STOP file: present"
            finally:
                browser.close()
    finally:
        release.set()
    assert live.kill.calls == [(KillScope.GLOBAL, None, KillChannel.DASHBOARD)]
    assert live.received[-1].path == "/api/kill"


def test_p608_a_stop_answered_500_says_so_and_shows_the_stop_file(live) -> None:
    """The kill wrote the STOP file and then failed (as with a second audit key, or without an
    instance ID): the answer is 500. The page reports a server error, not a failed stop."""

    def fail() -> None:
        raise RuntimeError("the kill record was not persisted")

    live.kill.behaviour = _stop_file_then(fail)
    sync_api = _playwright()
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        try:
            page = _logged_in_page(browser, live)
            present_in_time, note = _click_stop_and_watch(page)
            assert (present_in_time, note) == (True, SERVER_ERROR)
        finally:
            browser.close()
    assert (live.received[-1].path, live.received[-1].status) == ("/api/kill", 500)
    assert len(live.kill.calls) == 1


def test_p608_a_stop_whose_connection_fails_is_not_called_undelivered_either(live) -> None:
    """The page's script cannot tell a request that never left the browser from one whose
    answer was lost, so it claims neither. Here the browser itself drops the request."""
    sync_api = _playwright()
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        try:
            page = _logged_in_page(browser, live)
            page.route("**/api/kill", lambda route: route.abort())
            present_in_time, note = _click_stop_and_watch(page)
            assert (present_in_time, note) == (False, NO_ANSWER)
            assert "not delivered" not in note
        finally:
            browser.close()
    assert live.kill.calls == []
    assert not live.env.settings.stop_file.exists()


# --- a foreign page is still refused -------------------------------------------------------------


def _auto_post(target: str, token: str) -> str:
    return (
        "<!doctype html><title>foreign</title>"
        f'<form id="f" method="post" action="{target}/login">'
        f'<input name="token" value="{token}"></form>'
        "<script>document.getElementById('f').submit()</script>"
    )


def _stop_attempts(target: str) -> str:
    # 1. a "simple" request, which a foreign page may send with cookies and no preflight;
    # 2. the page's own headers, which need a preflight (the page answers OPTIONS with 405).
    return (
        "<!doctype html><title>working</title><script>(async () => {"
        "const out = [];"
        f'const url = "{target}/api/kill";'
        'const body = JSON.stringify({scope: "global"});'
        'try { const r = await fetch(url, {method: "POST", mode: "no-cors",'
        ' credentials: "include", body}); out.push("simple:" + r.type); }'
        ' catch (e) { out.push("simple:error"); }'
        'try { const r = await fetch(url, {method: "POST", credentials: "include",'
        ' headers: {"Content-Type": "application/json", "X-Sentinel-Client": "dashboard"},'
        ' body}); out.push("full:" + r.status); }'
        ' catch (e) { out.push("full:error"); }'
        'document.title = out.join(" ");'
        "})();</script>"
    )


class Foreign:
    """A second local web server: another origin, whose pages post to the event page."""

    def __init__(self, target: str, token: str) -> None:
        form = _auto_post(target, token)
        pages: dict[str, tuple[str, list[tuple[str, str]]]] = {
            "/form": (form, []),
            "/form-no-referrer": (form, [("Referrer-Policy", "no-referrer")]),
            "/form-sandboxed": (
                "<!doctype html><title>foreign</title>"
                '<iframe sandbox="allow-forms allow-scripts" src="/form"></iframe>',
                [],
            ),
            "/stop": (_stop_attempts(target), []),
        }

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                found = pages.get(self.path)
                if found is None:
                    self.send_error(404)
                    return
                body = found[0].encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                for name, value in found[1]:
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=10)


@pytest.fixture
def foreign(live):
    server = Foreign(live.base, live.env.token)
    server.start()
    try:
        yield server
    finally:
        server.stop()


def _wait_for_answers(page, received: list[Received], count: int) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if len(received) >= count and all(r.status is not None for r in received):
            return
        page.wait_for_timeout(50)
    raise AssertionError(f"{len(received)} request(s) at the server, {count} expected")


@pytest.mark.parametrize(
    ("path", "foreign_host", "origin_is_null"),
    [
        ("/form", "127.0.0.1", False),  # another local server: same site, another origin
        ("/form", "localhost", False),  # another site
        ("/form-no-referrer", "127.0.0.1", True),
        ("/form-sandboxed", "127.0.0.1", True),
    ],
)
def test_p608_a_foreign_page_cannot_log_in_even_with_the_right_token(
    live, foreign, caplog, path, foreign_host, origin_is_null
) -> None:
    caplog.set_level(logging.WARNING, logger="sentinel.monitor")
    foreign_base = f"http://{foreign_host}:{foreign.port}"
    sync_api = _playwright()
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        try:
            context = browser.new_context()
            page = context.new_page()
            page.set_default_timeout(10_000)
            page.goto(f"{foreign_base}{path}")
            _wait_for_answers(page, live.received, 1)
            page.wait_for_timeout(300)  # a second request would have arrived by now
            (post,) = live.received
            assert (post.method, post.path, post.status) == ("POST", "/login", 403)
            assert post.all("origin") == ["null" if origin_is_null else foreign_base]
            assert post.one("host") == f"127.0.0.1:{live.env.port}"
            assert session_cookies(context) == []
            assert page.request.get(f"{live.base}/api/runs").status == 401
        finally:
            browser.close()
    assert [r.getMessage() for r in caplog.records if r.name == "sentinel.monitor"] == [REFUSED]


@pytest.mark.parametrize("foreign_host", ["127.0.0.1", "localhost"])
def test_p608_a_foreign_page_cannot_stop_with_the_operators_session(
    live, foreign, caplog, foreign_host
) -> None:
    caplog.set_level(logging.WARNING, logger="sentinel.monitor")
    foreign_base = f"http://{foreign_host}:{foreign.port}"
    sync_api = _playwright()
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        try:
            context = browser.new_context()
            operator = context.new_page()
            operator.set_default_timeout(10_000)
            status = submit_login_form(operator, live.base, live.env.token)
            assert status == 303, "the form login failed"
            operator.wait_for_url(f"{live.base}/")
            assert len(session_cookies(context)) == 1
            del live.received[:]

            page = context.new_page()  # the same browser profile visits the foreign page
            page.set_default_timeout(10_000)
            page.goto(f"{foreign_base}/stop")
            page.wait_for_function("() => document.title !== 'working'")
            # The simple request went out and its answer is opaque to the page; the request
            # with the page's own headers died at the preflight and was never sent.
            assert page.title() == "simple:opaque full:error"
            _wait_for_answers(page, live.received, 2)
            page.wait_for_timeout(300)  # a third request would have arrived by now
            simple, preflight = live.received
            assert (simple.method, simple.path, simple.status) == ("POST", "/api/kill", 403)
            assert simple.all("origin") == [foreign_base]
            assert simple.all("x-sentinel-client") == []
            assert (preflight.method, preflight.path, preflight.status) == (
                "OPTIONS",
                "/api/kill",
                405,
            )
            same_site = foreign_host == "127.0.0.1"
            # Another port of 127.0.0.1 is the same site: the SameSite=Strict cookie goes
            # along, and only the Origin check stands in the way. From another site it stays.
            assert ("sentinel_session=" in (simple.one("cookie") or "")) is same_site
            assert simple.one("sec-fetch-site") == ("same-site" if same_site else "cross-site")
        finally:
            browser.close()
    assert live.kill.calls == []
    assert not live.env.settings.stop_file.exists()
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING] == [REFUSED]


# --- a rebound name is still refused by the Host check --------------------------------------------

REBOUND = "rebind.example"  # a reserved name (RFC 2606); it is never looked up on the network


def test_p608_a_rebound_name_gets_no_page_and_no_login_in_a_browser(live) -> None:
    """DNS rebinding, in a real browser. Chromium's own resolver rule maps a foreign name to
    127.0.0.1 (no DNS server, nothing leaves the host). For the browser,
    `http://rebind.example:<port>` is then an origin like any other, and a request from its
    page to its own address is same-origin: the Origin names that host, exactly as the Host
    header does. The Host check comes first and refuses the name: 421, no form, no login even
    with the right token, no STOP."""
    sync_api = _playwright()
    base = f"http://{REBOUND}:{live.env.port}"
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw, args=[f"--host-resolver-rules=MAP {REBOUND} 127.0.0.1"])
        try:
            context = browser.new_context()
            page = context.new_page()
            page.set_default_timeout(10_000)
            answer = page.goto(f"{base}/login")
            assert answer.status == 421 and "<form" not in page.content()
            login = page.evaluate(
                "token => fetch('/login', {method: 'POST', body: new URLSearchParams({token})})"
                ".then(r => r.status)",
                live.env.token,
            )
            stop = page.evaluate(
                "() => fetch('/api/kill', {method: 'POST', body: JSON.stringify({scope: 'global'}),"
                " headers: {'Content-Type': 'application/json', 'X-Sentinel-Client': 'dashboard'}})"
                ".then(r => r.status)"
            )
            assert (login, stop) == (421, 421)
            # Chromium sends a request again once after a 421; each arrival is refused alike.
            assert {(r.path, r.status) for r in live.received} == {
                ("/login", 421),
                ("/api/kill", 421),
            }
            for request in live.received:
                assert request.one("host") == f"{REBOUND}:{live.env.port}"
                assert request.all("origin") == [base]
            assert session_cookies(context) == []
        finally:
            browser.close()
    assert live.kill.calls == []
    assert not live.env.settings.stop_file.exists()
