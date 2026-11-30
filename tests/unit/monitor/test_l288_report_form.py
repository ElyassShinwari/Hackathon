# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Decision L288: the event page's "New run" box.

`POST /api/reports` does one thing: it writes the typed text as one new `.txt` file into the
inbox folder the page was started with (`serve --inbox`). The inbox watcher, which is not part
of these tests, reads it like any file an operator saves there. These tests show that the route
exists only with an inbox, sits behind every guard the kill route has (Host, Origin, session,
custom header, JSON), takes nothing but bounded plain text, writes nowhere else, and that the
page's process still loads no part of the runtime."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from monitor_testkit import Env, make_env

from sentinel.monitor import submit
from sentinel.monitor.app import create_app
from sentinel.wiring import open_trace_reader

PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
ORIGIN = {"origin": BASE}
SEND = {**ORIGIN, "x-sentinel-client": "dashboard", "content-type": "application/json"}
REPORT = "Subject: total is wrong\n\n3 pens at 1.50 show 1.50, not 4.50.\n"


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return make_env(tmp_path, port=PORT)


@pytest.fixture
def inbox(tmp_path: Path) -> Path:
    folder = tmp_path / "inbox"
    folder.mkdir()
    return folder


def _client(env: Env, inbox: Path | None) -> TestClient:
    app = create_app(env.settings, reader=open_trace_reader(env.settings), submit_dir=inbox)
    return TestClient(app, base_url=BASE)


def _login(client: TestClient, env: Env) -> None:
    done = client.post("/login", data={"token": env.token}, headers=ORIGIN, follow_redirects=False)
    assert done.status_code == 303, done.text


def _send(client: TestClient, text: object = REPORT, **headers: str):
    return client.post("/api/reports", content=json.dumps({"text": text}), headers={**SEND, **headers})


def _files(inbox: Path) -> list[str]:
    return sorted(os.listdir(inbox))


def test_a_typed_report_becomes_one_private_file_in_the_inbox(env: Env, inbox: Path) -> None:
    with _client(env, inbox) as client:
        _login(client, env)
        assert client.get("/api/submit").json() == {"enabled": True, "max_bytes": 48 * 1024}
        answer = _send(client)
    assert answer.status_code == 202, answer.text
    name = answer.json()["file"]
    assert _files(inbox) == [name] and name.startswith("web-") and name.endswith(".txt")
    written = inbox / name
    assert written.read_text(encoding="utf-8") == REPORT
    assert stat.S_IMODE(written.stat().st_mode) == 0o600


def test_without_an_inbox_the_route_does_nothing_and_the_page_hides_the_box(
    env: Env, tmp_path: Path
) -> None:
    with _client(env, None) as client:
        _login(client, env)
        assert client.get("/api/submit").json()["enabled"] is False
        answer = _send(client)
    assert answer.status_code == 501 and "serve --inbox" in answer.text
    static = Path(submit.__file__).parent / "static"
    html = (static / "index.html").read_text()
    # The box is always shown, and off until the page says it watches an inbox; without one
    # the script prints the command that starts the page with a repository.
    assert 'id="report-text" rows="9" maxlength="48000" spellcheck="false" disabled>' in html
    assert '<button type="button" id="run-report" class="run-report" disabled>Run</button>' in html
    script = (static / "app.js").read_text()
    assert "uv run sentinel serve --inbox inbox --repo <ID> --profile judge" in script
    assert 'byId("run-report").disabled = !on;' in script


@pytest.mark.parametrize(("headers", "status"), [
    ({"origin": "http://evil.example"}, 403),          # another site
    ({"origin": "null"}, 403),
    ({"x-sentinel-client": "browser-form"}, 403),      # not the page's own header value
    ({"content-type": "text/plain"}, 403),             # what a cross-site form can send
    ({"host": "evil.example"}, 421),                   # DNS rebinding
])  # fmt: skip
def test_the_route_sits_behind_every_guard_of_the_kill_route(
    env: Env, inbox: Path, headers: dict, status: int
) -> None:
    with _client(env, inbox) as client:
        _login(client, env)
        assert _send(client, **headers).status_code == status
        bare = client.post("/api/reports", content=json.dumps({"text": REPORT}), headers=ORIGIN)
        assert bare.status_code == 403  # no custom header at all
    assert _files(inbox) == []


def test_no_session_no_report(env: Env, inbox: Path) -> None:
    with _client(env, inbox) as client:
        assert _send(client).status_code == 401
        assert client.get("/api/submit").status_code == 401
        client.cookies.set("sentinel_session", "not-a-session")
        assert _send(client).status_code == 401
    assert _files(inbox) == []


@pytest.mark.parametrize("body", [
    b"",
    b"not json",
    b'["a list"]',
    b'{"text": 5}',
    b'{"text": ""}',
    b'{"text": "   \\n "}',
    b'{"text": "a\\u0000b"}',
    b'{"text": "\\ud800"}',                                  # a lone surrogate
    b'{"text": "ok", "name": "../../etc/passwd"}',           # nothing but the text is taken
    b'{"text": "ok", "repo": "another"}',
    json.dumps({"text": "x" * (48 * 1024 + 1)}).encode(),    # one byte over the limit
    b"[" * 100_000,                                          # deep nesting
])  # fmt: skip
def test_anything_but_bounded_plain_text_is_refused(env: Env, inbox: Path, body: bytes) -> None:
    with _client(env, inbox) as client:
        _login(client, env)
        answer = client.post("/api/reports", content=body, headers=SEND)
    assert answer.status_code in (400, 413), answer.status_code
    assert _files(inbox) == []


def test_a_body_over_the_limit_is_cut_off(env: Env, inbox: Path) -> None:
    with _client(env, inbox) as client:
        _login(client, env)
        answer = client.post("/api/reports", content=b"x" * (submit.REPORT_BODY_MAX + 1), headers=SEND)
    assert answer.status_code == 413 and _files(inbox) == []


def test_the_text_at_the_limit_is_taken_whole(env: Env, inbox: Path) -> None:
    text = "é" * (submit.REPORT_TEXT_MAX // 2)  # exactly the limit in UTF-8 bytes
    with _client(env, inbox) as client:
        _login(client, env)
        answer = _send(client, text)
    assert answer.status_code == 202
    assert (inbox / answer.json()["file"]).read_bytes() == text.encode("utf-8")
    # A text of the same size made only of line ends, which JSON writes as two bytes each
    # (and this test's client as six): still inside the body limit.
    with _client(env, inbox) as client:
        _login(client, env)
        assert _send(client, "a" + "\n" * (submit.REPORT_TEXT_MAX - 2) + "b").status_code == 202


def test_at_most_five_reports_from_the_page_wait_at_a_time(env: Env, inbox: Path) -> None:
    (inbox / "from-the-operator.txt").write_text("saved by hand: not counted\n")
    with _client(env, inbox) as client:
        _login(client, env)
        codes = [_send(client).status_code for _ in range(submit.MAX_PENDING + 2)]
        assert codes == [202] * submit.MAX_PENDING + [429, 429]
        # The watcher moves a file it has read to `processed/`: one place is free again.
        (inbox / "processed").mkdir()
        first = next(name for name in _files(inbox) if name.startswith("web-"))
        os.rename(inbox / first, inbox / "processed" / first)
        assert _send(client).status_code == 202
    assert sum(1 for name in _files(inbox) if name.startswith("web-")) == submit.MAX_PENDING


def test_the_file_never_goes_through_a_link_and_no_partial_file_stays(
    env: Env, inbox: Path, tmp_path: Path, monkeypatch
) -> None:
    # The inbox itself replaced by a link to another folder: refused, nothing written there.
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    link = tmp_path / "link"
    link.symlink_to(elsewhere)
    with pytest.raises(OSError):
        submit.write_report(link, REPORT)
    assert os.listdir(elsewhere) == []
    # A failure while writing leaves no half-written file behind.
    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(os, "rename", fail)
    with pytest.raises(OSError, match="disk full"):
        submit.write_report(inbox, REPORT)
    assert _files(inbox) == []
    with _client(env, inbox) as client:
        _login(client, env)
        answer = _send(client)
    assert answer.status_code == 500 and "disk full" not in answer.text and _files(inbox) == []


def test_the_page_can_still_change_nothing_else(env: Env, inbox: Path) -> None:
    """The route table: the three POSTs and nothing that writes settings, keys or the kill state."""
    from sentinel.monitor.security import _EXACT_ROUTES

    posts = sorted(path for (method, path) in _EXACT_ROUTES if method == "POST")
    assert posts == ["/api/github-token", "/api/kill", "/api/model-key", "/api/reports", "/login"]
    with _client(env, inbox) as client:
        _login(client, env)
        for path in ("/api/settings", "/api/env", "/api/token", "/api/rearm", "/api/repos", "/api/key",
                     "/api/reports/x", "/api/submit"):  # fmt: skip
            assert client.post(path, content="{}", headers=SEND).status_code in (404, 405), path
        for method in ("put", "patch", "delete"):
            assert client.request(method, "/api/reports", headers=SEND).status_code == 405
    assert _files(inbox) == []


def test_the_page_process_still_loads_no_part_of_the_runtime(tmp_path: Path) -> None:
    """MON-04, with the new module: importing it and the app loads no tools, sandbox, forge,
    model or orchestrator module."""
    code = (
        "import sys\n"
        "import sentinel.monitor.submit, sentinel.monitor.app\n"
        "bad = sorted(m for m in sys.modules if m.startswith(('sentinel.tools', 'sentinel.sandbox',"
        " 'sentinel.forge', 'sentinel.llm', 'sentinel.orchestrator', 'sentinel.intake')))\n"
        "print(bad)\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"


def test_serve_gives_the_page_its_inbox_only_when_the_builder_takes_one(tmp_path: Path) -> None:
    """`serve --inbox` passes the watched folder to the real server builder; a builder that
    takes the settings only (a test's stand-in) is called as before."""
    from sentinel import cli
    from sentinel.monitor.server import build_server

    seen: dict = {}

    def modern(settings, *, submit_dir=None):
        seen["modern"] = submit_dir
        return "server"

    def plain(settings):
        seen["plain"] = True
        return "server"

    inbox = tmp_path / "inbox"
    inbox.mkdir()
    assert cli._monitor_server(modern, object(), submit_dir=inbox) == "server"  # noqa: SLF001
    assert seen["modern"] == inbox.resolve()
    assert cli._monitor_server(plain, object(), submit_dir=inbox) == "server"  # noqa: SLF001
    assert cli._monitor_server(modern, object()) == "server" and seen["modern"] is None  # noqa: SLF001
    import inspect

    assert "submit_dir" in inspect.signature(build_server).parameters


def test_requests_arriving_together_cannot_pass_the_limit_of_waiting_files(inbox: Path) -> None:
    """The review's finding 1: the count and the write are one step (40 threads at once)."""
    import threading

    results: list[str] = []
    gate = threading.Barrier(40)

    def one() -> None:
        gate.wait()
        try:
            submit.write_report(inbox, REPORT)
            results.append("written")
        except submit.InboxFull:
            results.append("full")

    threads = [threading.Thread(target=one) for _ in range(40)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results.count("written") == submit.MAX_PENDING and results.count("full") == 35
    assert len(_files(inbox)) == submit.MAX_PENDING
    assert all(not name.endswith(".part") for name in _files(inbox))


def test_other_methods_and_a_missing_origin_are_refused(env: Env, inbox: Path) -> None:
    with _client(env, inbox) as client:
        _login(client, env)
        for method in ("get", "options", "head"):
            answer = client.request(method, "/api/reports", headers=SEND)
            assert answer.status_code == 405 and answer.headers["allow"] == "POST", method
        no_origin = {key: value for key, value in SEND.items() if key != "origin"}
        answer = client.post("/api/reports", content=json.dumps({"text": REPORT}), headers=no_origin)
        assert answer.status_code == 403
        assert client.post("/api/submit", content="{}", headers=SEND).status_code == 405
    assert _files(inbox) == []

