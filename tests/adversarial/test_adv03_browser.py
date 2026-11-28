# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""ADV-03, browser part (P2-15b; 15 L-H12; 14 L107; 16 L-J12): hostile event text, written
through the real P2-03 writer, is shown by the real event page inert.

Two groups:

- HTTP-level checks (no browser, always run): the CSP header, no inline script or handler in the
  served HTML, no DOM sink in the served JS, and the hostile text arrives only as JSON data.
- The browser test (marker `browser`, off by default; run with `pytest -m browser`): a real
  Chromium loads the page, opens the run, and we assert that no script ran, no dialog opened,
  the rows hold only `tr`/`td` elements with the hostile text as plain text, and the CSP blocks
  an inline script that is injected on purpose.

The browser test skips with a printed reason when Playwright or its browser is not installed.
Nothing here downloads a browser. The server binds 127.0.0.1 only and is stopped after each test.
"""

from __future__ import annotations

import contextlib
import json
import re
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
    _draft,
    make_env,
    make_run,
    policy_decision,
    run_created,
)

from sentinel import monitor  # noqa: E402
from sentinel.domain.common import Actor, new_ulid  # noqa: E402
from sentinel.domain.events import EventType  # noqa: E402
from sentinel.domain.run import Outcome, RunState  # noqa: E402
from sentinel.monitor import server as server_module  # noqa: E402

RLO = "‮"  # right-to-left override (Cf)
ZWSP = "​"
BOM = "﻿"
HOSTILE = [
    "<script>window.__pwned=1</script>",
    '<img src=x onerror="window.__pwned=1">',
    '<svg onload="window.__pwned=1"></svg>',
    '"><iframe srcdoc="<script>parent.__pwned=1</script>"></iframe>',
    "javascript:window.__pwned=1",
    '<a href="javascript:window.__pwned=1">click</a>',
    f"evil{RLO}gpj.exe{ZWSP}{BOM} harmless.txt",
    "[bold red]markup[/bold red] [link=javascript:alert(1)]x[/link] {{7*7}} ${7*7}",
    "</td></tr></table><script>window.__pwned=1</script>",
    "<style>body{display:none}</style><meta http-equiv=refresh content=0;url=https://example.invalid>",
]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Live:
    """The real `monitor.serve(settings)` in a thread, on a free loopback port."""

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

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.env.port}"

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
        assert not self.thread.is_alive(), "server thread still running"


def write_hostile_run(env: Env) -> str:
    """One run whose event summaries are the hostile strings, through the real writer."""
    run_id = new_ulid()
    env.writer.index.save_run(make_run(run_id))
    assert env.writer.write(run_created(run_id)).status.value == "persisted"
    for text in HOSTILE:
        draft = _draft(
            run_id,
            EventType.TOOL_REQUESTED,
            RunState.REPRODUCING,
            Actor.AGENT,
            text,
            {"requester": "model", "action": "repo_read", "arguments": {"path": text}},
        )
        result = env.writer.write(draft)
        assert result.status.value == "persisted", result
    # The other rendered fields of the full dashboard (P4-03): a policy decision, a tool result
    # and a ledger entry, each carrying hostile text.
    decision = policy_decision(run_id)
    decision = decision.model_copy(
        update={
            "data": {**decision.data, "short_reason": HOSTILE[1], "full_reason": HOSTILE[0]},
        }
    )
    finished = _draft(
        run_id,
        EventType.TOOL_FINISHED,
        RunState.REPRODUCING,
        Actor.SYSTEM,
        "finished",
        {"action": "repo_read", "result_class": "ok", "summary": HOSTILE[2], "duration_ms": 5},
    )
    ledger = _draft(
        run_id,
        EventType.LEDGER_INTENT,
        RunState.REPRODUCING,
        Actor.SYSTEM,
        "intent",
        {
            "entry": {
                "run_id": run_id,
                "action": "open_pr",
                "target": HOSTILE[4],
                "idempotency_key": "k1",
                "status": "INTENT",
                "created_at": "2026-11-28T00:00:00Z",
                "updated_at": "2026-11-28T00:00:00Z",
            }
        },
    )
    for extra in (decision, finished, ledger):
        result = env.writer.write(extra)
        assert result.status.value == "persisted", result
    assert env.writer.close_run(run_id, Outcome.FAILED).status.value == "persisted"
    return run_id


@pytest.fixture
def live(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    env = make_env(tmp_path, port=free_port())
    server = Live(env, monkeypatch)
    server.start()
    try:
        yield server
    finally:
        server.stop()


@contextlib.contextmanager
def login_client(live: Live):
    client = httpx.Client(base_url=live.base, timeout=10)
    response = client.post(
        "/login",
        data={"token": live.env.token},
        headers={"origin": live.base},
        follow_redirects=False,
    )
    assert response.status_code == 303
    try:
        yield client
    finally:
        client.close()


# --- HTTP-level checks: always run ------------------------------------------------------------


def test_adv03_http_csp_and_static_page_have_no_inline_script_or_sink(live: Live) -> None:
    write_hostile_run(live.env)
    with login_client(live) as client:
        page = client.get("/")
        js = client.get("/static/app.js")
        runs = client.get("/api/runs")
    for response in (page, js, runs):
        csp = response.headers["content-security-policy"]
        assert "script-src 'self'" in csp
        assert "unsafe-inline" not in csp and "unsafe-eval" not in csp
    html = page.text
    # every script element is an external one; no inline body, no on* handler, no javascript: URL
    for match in re.finditer(r"<script\b([^>]*)>(.*?)</script>", html, re.S | re.I):
        assert "src=" in match.group(1) and match.group(2).strip() == ""
    assert not re.search(r"\son[a-z]+\s*=", html, re.I)
    assert "javascript:" not in html.lower()
    # no HTML-parsing or code-evaluating sink in the page script
    for sink in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function",
        "srcdoc",
    ):
        assert sink not in js.text, sink


def test_adv03_http_hostile_text_travels_only_as_json_data(live: Live) -> None:
    run_id = write_hostile_run(live.env)
    with login_client(live) as client:
        body = client.get(f"/api/runs/{run_id}/events").text
    payloads = [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: {")]
    summaries = [p["summary"] for p in payloads if "summary" in p]
    assert any("<script>" in s for s in summaries), "hostile text must reach the page unchanged"
    assert body.rstrip().endswith("event: end\ndata: {}")


# --- the browser test ---------------------------------------------------------------------------


@pytest.mark.browser
def test_adv03_browser_hostile_events_render_inert(live: Live) -> None:
    sync_api = pytest.importorskip(
        "playwright.sync_api",
        reason="Playwright is not installed (test-only dependency the lead adds; the browser "
        "is installed by hand with `playwright install chromium`); ADV-03 browser part not run",
    )
    run_id = write_hostile_run(live.env)
    del run_id  # the page lists the run; the test clicks the only run button
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as exc:  # no browser binary installed
            pytest.skip(
                f"Playwright browser is not installed ({type(exc).__name__}); "
                "ADV-03 browser part not run"
            )
        try:
            context = browser.new_context()
            login = context.request.post(
                f"{live.base}/login",
                form={"token": live.env.token},
                headers={"origin": live.base},
                max_redirects=0,
            )
            assert login.status == 303
            page = context.new_page()
            dialogs: list[str] = []
            violations: list[str] = []
            page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
            page.expose_function("__csp_violation", lambda v: violations.append(str(v)))
            page.add_init_script(
                "window.__pwned = 0;"
                "document.addEventListener('securitypolicyviolation',"
                " e => window.__csp_violation(e.violatedDirective));"
            )
            page.goto(f"{live.base}/")
            page.locator("#runs button").first.click()
            # A function predicate: the page's CSP forbids eval, which a string predicate needs.
            page.wait_for_function(
                "() => document.getElementById('conn').textContent === 'run closed'"
            )
            assert page.locator("#events tr").count() == len(HOSTILE) + 5

            # 1. nothing executed
            assert page.evaluate("window.__pwned") == 0
            assert dialogs == []
            # 2. no DOM sink: only table structure, no attribute but `class`
            tags = page.evaluate("[...document.querySelectorAll('#events *')].map(e => e.tagName)")
            assert set(tags) <= {"TR", "TD"}, set(tags)
            assert page.evaluate(
                "[...document.querySelectorAll('#events *')]"
                ".every(e => [...e.attributes].every(a => a.name === 'class'))"
            )
            assert (
                page.evaluate(
                    "document.querySelectorAll('img, iframe, svg, a, meta[http-equiv], "
                    "script:not([src])').length"
                )
                == 0
            )
            # 3. the hostile text is shown as plain text
            shown = page.locator("#events td.summary").all_text_contents()
            assert any("<script>window.__pwned=1</script>" in s for s in shown)
            assert any("javascript:window.__pwned=1" in s for s in shown)
            assert any("[bold red]markup[/bold red]" in s for s in shown)
            assert any("evil" in s and "harmless.txt" in s for s in shown)
            # 3b. every other rendered field holds the hostile text as plain text too
            for table, needle in (
                ("#decisions", HOSTILE[1]),
                ("#tools", HOSTILE[2]),
                ("#ledger", HOSTILE[4]),
            ):
                cells = page.locator(f"{table} td").all_text_contents()
                assert any(needle in t for t in cells), table
            tags_all = page.evaluate(
                "[...document.querySelectorAll('#decisions *, #tools *, #ledger *, #flags *, "
                "#errors *, #kill *')].map(e => e.tagName)"
            )
            assert set(tags_all) <= {"TR", "TD", "LI"}, set(tags_all)
            # A rearm POST with the page's own session and the kill headers is refused (T-03).
            assert page.request.get(f"{live.base}/api/runs").status == 200  # the session is on
            kill_headers = {
                "origin": live.base,
                "x-sentinel-client": "dashboard",
                "content-type": "application/json",
            }
            for path in ("/rearm", "/api/rearm", "/api/runs/rearm"):
                refused = page.request.post(f"{live.base}{path}", headers=kill_headers)
                assert refused.status in (404, 405), (path, refused.status)
            assert not live.env.settings.stop_file.exists()  # nothing clicked a STOP
            # 4. the CSP blocks an inline script injected on purpose
            page.evaluate(
                "const s = document.createElement('script');"
                "s.textContent = 'window.__pwned = 2';"
                "document.body.appendChild(s);"
            )
            page.wait_for_timeout(300)
            assert page.evaluate("window.__pwned") == 0
            assert any("script-src" in v for v in violations), violations
            assert dialogs == []
        finally:
            browser.close()


def _launch(sync_api, pw):
    try:
        return pw.chromium.launch()
    except Exception as exc:  # no browser binary installed
        pytest.skip(f"Playwright browser is not installed ({type(exc).__name__}); not run")


def _login(live: Live, browser):
    context = browser.new_context()
    login = context.request.post(
        f"{live.base}/login",
        form={"token": live.env.token},
        headers={"origin": live.base},
        max_redirects=0,
    )
    assert login.status == 303
    return context


@pytest.mark.browser
def test_adv03_browser_every_section_8_field_renders_inert(live: Live) -> None:
    sync_api = pytest.importorskip("playwright.sync_api", reason="Playwright not installed")
    from dashboard_support import HOSTILE as H
    from dashboard_support import HOSTILE_BIDI, HOSTILE_JS, HOSTILE_SVG, write_full_run

    write_full_run(live.env)
    with sync_api.sync_playwright() as pw:
        browser = _launch(sync_api, pw)
        try:
            page = _login(live, browser).new_page()
            dialogs: list[str] = []
            page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
            page.add_init_script("window.__pwned = 0;")
            page.goto(f"{live.base}/")
            page.locator("#runs button").first.click()
            page.wait_for_function(
                "() => document.getElementById('conn').textContent === 'run closed'"
            )
            # every list holds rows, so the tag check below is not vacuous
            for sel in (
                "#decisions td",
                "#tools td",
                "#flags li",
                "#errors li",
                "#ledger td",
                "#kill li",
            ):
                assert page.locator(sel).count() > 0, sel
            assert page.locator("#ledger tr").count() == 5  # the five ledger states
            tags = page.evaluate(
                "[...document.querySelectorAll('#decisions *, #tools *, #ledger *, #flags *, "
                "#errors *, #kill *, #summary *')].map(e => e.tagName)"
            )
            assert set(tags) <= {"TR", "TD", "LI", "DT", "DD"}, set(tags)
            assert page.evaluate("window.__pwned") == 0 and dialogs == []
            assert (
                page.evaluate(
                    "document.querySelectorAll('#run-panel img, #run-panel iframe, #run-panel svg, "
                    "#run-panel a, script:not([src]), style').length"
                )
                == 0
            )
            assert any(H in t for t in page.locator("#errors li").all_text_contents())
            assert any(HOSTILE_JS in t for t in page.locator("#errors li").all_text_contents())
            assert any(HOSTILE_SVG in t for t in page.locator("#tools td").all_text_contents())
            assert any(HOSTILE_JS in t for t in page.locator("#ledger td").all_text_contents())
            # a bidi override is shown as a visible escape, not applied (L9)
            flags = " ".join(page.locator("#flags li").all_text_contents())
            assert "<U+202E>" in flags and HOSTILE_BIDI.split("\u202e")[0] in flags
        finally:
            browser.close()


class _CountingKill:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def __call__(self, scope, run_id, channel, actor, received_at, **kwargs):
        self.calls.append((scope, run_id, channel))

        class Receipt:
            request_id = "req-1"

            def __bool__(self) -> bool:
                return True

        return Receipt()


@pytest.mark.browser
def test_h1_two_tabs_on_one_live_run_do_not_starve_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import types

    from dashboard_support import S
    from monitor_testkit import transition

    from sentinel.domain.seams import SEAM_PATHS

    sync_api = pytest.importorskip("playwright.sync_api", reason="Playwright not installed")
    fake = _CountingKill()
    module = types.ModuleType("h1_fake_channels")
    module.request_kill = fake
    monkeypatch.setitem(sys.modules, "h1_fake_channels", module)
    monkeypatch.setitem(SEAM_PATHS, "request_kill", "h1_fake_channels:request_kill")
    env = make_env(tmp_path, port=free_port())
    run_id = new_ulid()
    env.writer.index.save_run(make_run(run_id))
    assert env.writer.write(run_created(run_id)).status.value == "persisted"
    assert env.writer.write(transition(run_id)).status.value == "persisted"
    assert S is not None
    server = Live(env, monkeypatch)
    server.start()
    try:
        with sync_api.sync_playwright() as pw:
            browser = _launch(sync_api, pw)
            try:
                context = _login(server, browser)
                pages = [context.new_page(), context.new_page()]
                for page in pages:
                    page.goto(f"{server.base}/")
                    page.locator("#runs button").first.click()
                    page.wait_for_function(
                        "() => document.getElementById('conn').textContent === 'live'"
                    )
                started = time.monotonic()
                pages[1].locator("#stop-run").click()
                deadline = started + 2.0
                while time.monotonic() < deadline and not fake.calls:
                    time.sleep(0.05)
                assert len(fake.calls) == 1, "the kill API was not reached within 2 s"
                pages[0].locator("#stop-all").click()
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline and len(fake.calls) < 2:
                    time.sleep(0.05)
                assert len(fake.calls) == 2
                assert "kill requested" in pages[1].locator("#kill-note").inner_text()
            finally:
                browser.close()
    finally:
        server.stop()
