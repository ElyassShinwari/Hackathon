# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Decision L289: the event page's GitHub token field.

`POST /api/github-token` appends the line `GITHUB_TOKEN=<value>` to the settings' own `.env`
once. These tests show that it sits behind every guard of the kill route, never replaces or
returns a token, writes only into a private `.env` that already exists, leaves the other lines
alone, never puts the value into an answer or a log line, and that the page's process still
loads no part of the runtime. The tokens here are placeholders made at run time, in no
provider's format."""

from __future__ import annotations

import json
import logging
import os
import secrets
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from monitor_testkit import Env, make_env

from sentinel.config import load_settings
from sentinel.monitor import token_store
from sentinel.monitor.app import create_app
from sentinel.wiring import open_trace_reader

PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
ORIGIN = {"origin": BASE}
SEND = {**ORIGIN, "x-sentinel-client": "dashboard", "content-type": "application/json"}


def _token() -> str:
    return "placeholder-token-" + secrets.token_hex(12)


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return make_env(tmp_path, port=PORT)


def _client(env: Env) -> TestClient:
    app = create_app(env.settings, reader=open_trace_reader(env.settings))
    return TestClient(app, base_url=BASE)


def _login(client: TestClient, env: Env) -> None:
    done = client.post("/login", data={"token": env.token}, headers=ORIGIN, follow_redirects=False)
    assert done.status_code == 303, done.text


def _save(client: TestClient, token: object, **headers: str):
    return client.post("/api/github-token", content=json.dumps({"token": token}),
                       headers={**SEND, **headers})  # fmt: skip


def _env_lines(env: Env) -> list[str]:
    return (env.root / ".env").read_text().splitlines()


def test_a_token_is_stored_once_and_never_comes_back(env: Env, tmp_path: Path, caplog) -> None:
    token = _token()
    before = _env_lines(env)
    with caplog.at_level(logging.DEBUG), _client(env) as client:
        _login(client, env)
        assert client.get("/api/github-token").json() == {"stored": False}
        answer = _save(client, token)
        assert answer.status_code == 201 and answer.json() == {"status": "stored"}
        assert client.get("/api/github-token").json() == {"stored": True}
        assert token not in answer.text and token not in client.get("/api/github-token").text
        assert token not in client.get("/").text and token not in client.get("/api/system").text
    assert token not in caplog.text
    env_file = env.root / ".env"
    assert _env_lines(env) == [*before, f"GITHUB_TOKEN={token}"]  # the other lines untouched
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600
    assert [p.name for p in env.root.iterdir() if ".tmp." in p.name] == []
    # The settings read it back as typed (after a restart: this is a fresh load).
    environ = {"HOME": str(tmp_path / "home"), "XDG_STATE_HOME": str(tmp_path / "state"),
               "XDG_CACHE_HOME": str(tmp_path / "cache")}  # fmt: skip
    assert load_settings(env.root, environ=environ).github_token.get_secret_value() == token


def test_a_stored_token_is_never_replaced(env: Env) -> None:
    first, second = _token(), _token()
    with _client(env) as client:
        _login(client, env)
        assert _save(client, first).status_code == 201
        again = _save(client, second)
        assert again.status_code == 409 and "already stored" in again.text
        assert first not in again.text and second not in again.text
    lines = _env_lines(env)
    assert f"GITHUB_TOKEN={first}" in lines and not any(second in line for line in lines)


@pytest.mark.parametrize("line", ["GITHUB_TOKEN=already-here-000000000000", "export GITHUB_TOKEN = 'x1'",
                                  '  GITHUB_TOKEN="quoted-value-0000000000"',
                                  "'GITHUB_TOKEN'=quoted-name-00000000000"])  # fmt: skip
def test_a_token_written_by_hand_in_any_form_counts_as_stored(env: Env, line: str) -> None:
    env_file = env.root / ".env"
    env_file.write_text(env_file.read_text() + line + "\n")
    with _client(env) as client:
        _login(client, env)
        assert client.get("/api/github-token").json() == {"stored": True}
        assert _save(client, _token()).status_code == 409
    assert _env_lines(env)[-1] == line


def test_an_empty_line_for_the_token_is_filled_not_doubled(env: Env) -> None:
    env_file = env.root / ".env"
    env_file.write_text(env_file.read_text() + "GITHUB_TOKEN=\n# my note\n")
    token = _token()
    with _client(env) as client:
        _login(client, env)
        assert _save(client, token).status_code == 201
    lines = _env_lines(env)
    assert lines.count(f"GITHUB_TOKEN={token}") == 1 and "GITHUB_TOKEN=" not in lines
    assert "# my note" in lines


@pytest.mark.parametrize(("headers", "status"), [
    ({"origin": "http://evil.example"}, 403),
    ({"origin": "null"}, 403),
    ({"x-sentinel-client": "browser-form"}, 403),
    ({"content-type": "text/plain"}, 403),
    ({"host": "evil.example"}, 421),
])  # fmt: skip
def test_the_route_sits_behind_every_guard_of_the_kill_route(
    env: Env, headers: dict, status: int
) -> None:
    before = _env_lines(env)
    with _client(env) as client:
        _login(client, env)
        assert _save(client, _token(), **headers).status_code == status
        no_origin = {key: value for key, value in SEND.items() if key != "origin"}
        bare = client.post("/api/github-token", content=json.dumps({"token": _token()}),
                           headers=no_origin)  # fmt: skip
        assert bare.status_code == 403
    assert _env_lines(env) == before


def test_no_session_no_token_and_no_answer_about_one(env: Env) -> None:
    before = _env_lines(env)
    with _client(env) as client:
        assert _save(client, _token()).status_code == 401
        assert client.get("/api/github-token").status_code == 401
        client.cookies.set("sentinel_session", "not-a-session")
        assert _save(client, _token()).status_code == 401
    assert _env_lines(env) == before


@pytest.mark.parametrize("body", [
    b"",
    b"not json",
    b'{"token": 5}',
    b'{"token": ""}',
    b'{"token": "too-short"}',
    b'{"token": "has a space in the middle 000000"}',
    b'{"token": "newline-inside-the-token\\nSENTINEL_AUDIT_KEY=x"}',   # a second line
    b'{"token": "hash#-would-cut-the-line-00000"}',
    b'{"token": "quote\\"-in-the-token-000000000"}',
    b'{"token": "valid-looking-token-0000000", "name": "ANTHROPIC_API_KEY"}',  # the name is fixed
    b'{"token": "shell-characters-$(id)-000000"}',
    b'{"token": "semicolon;-and-pipe|-0000000"}',
    json.dumps({"token": "x" * 256}).encode(),
    b"[" * 100_000,
])  # fmt: skip
def test_anything_but_one_token_shaped_value_is_refused(env: Env, body: bytes) -> None:
    before = _env_lines(env)
    with _client(env) as client:
        _login(client, env)
        answer = client.post("/api/github-token", content=body, headers=SEND)
    assert answer.status_code in (400, 413), answer.status_code
    assert _env_lines(env) == before


@pytest.mark.parametrize("damage", ["missing", "open", "link"])
def test_only_a_private_env_file_that_exists_is_written(env: Env, tmp_path: Path, damage: str) -> None:
    env_file = env.root / ".env"
    target = tmp_path / "elsewhere.env"
    with _client(env) as client:  # built while the file is as doctor made it
        _login(client, env)
        if damage == "missing":
            env_file.unlink()
        elif damage == "open":
            env_file.chmod(0o644)
        else:
            target.write_text(env_file.read_text())
            target.chmod(0o600)
            env_file.unlink()
            env_file.symlink_to(target)
        kept = env_file.read_bytes() if damage == "open" else None
        answer = _save(client, _token())
        assert answer.status_code == 409 and "sentinel doctor" in answer.text
        assert client.get("/api/github-token").json() == {"stored": False}
        if kept is not None:
            assert env_file.read_bytes() == kept  # a file that is not private is not touched
    assert not any("GITHUB_TOKEN" in line for line in
                   (target.read_text() if damage == "link" else "").splitlines())
    if damage == "missing":
        assert not env_file.exists()


def test_a_failure_while_writing_leaves_the_file_as_it_was(env: Env, monkeypatch) -> None:
    before = (env.root / ".env").read_bytes()
    token = _token()

    def fail(*args, **kwargs):
        raise OSError(f"cannot replace, value was {token}")

    monkeypatch.setattr(os, "replace", fail)
    with _client(env) as client:
        _login(client, env)
        answer = _save(client, token)
    assert answer.status_code == 500 and token not in answer.text
    assert (env.root / ".env").read_bytes() == before
    assert [p.name for p in env.root.iterdir() if ".tmp." in p.name] == []


def test_two_saves_at_once_store_one_token(env: Env) -> None:
    import threading

    results: list[str] = []
    gate = threading.Barrier(16)

    def one() -> None:
        gate.wait()
        try:
            token_store.store_token(env.root / ".env", _token())
            results.append("stored")
        except token_store.TokenPresent:
            results.append("present")

    threads = [threading.Thread(target=one) for _ in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results.count("stored") == 1 and results.count("present") == 15
    assert sum(1 for line in _env_lines(env) if line.startswith("GITHUB_TOKEN=")) == 1


def test_other_methods_are_refused(env: Env) -> None:
    with _client(env) as client:
        _login(client, env)
        for method in ("put", "patch", "delete"):
            answer = client.request(method, "/api/github-token", headers=SEND)
            assert answer.status_code == 405 and answer.headers["allow"] == "GET, POST"


def test_the_page_process_still_loads_no_part_of_the_runtime() -> None:
    code = (
        "import sys\n"
        "import sentinel.monitor.token_store, sentinel.monitor.app\n"
        "bad = sorted(m for m in sys.modules if m.startswith(('sentinel.tools', 'sentinel.sandbox',"
        " 'sentinel.forge', 'sentinel.llm', 'sentinel.orchestrator', 'sentinel.intake',"
        " 'sentinel.hostgit')))\n"
        "print(bad)\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"


def test_the_page_shows_a_password_field_and_never_asks_for_the_value_back() -> None:
    static = Path(token_store.__file__).parent / "static"
    html = (static / "index.html").read_text()
    # `new-password`: a password manager must not fill the page's own login token in here.
    assert '<input type="password" id="gh-token-value" autocomplete="new-password"' in html
    assert '<input type="password" id="model-key-value" autocomplete="new-password"' in html
    script = (static / "app.js").read_text()
    assert script.count('fetch("/api/github-token"') == 2  # one asks "stored?", one stores
    assert script.count('field.value = "";') == 4  # each field is emptied after every attempt
    assert "localStorage" not in script and "sessionStorage" not in script
    assert "console." not in script


# --- Decision L290: the model API key, under the same rules --------------------------------------


def _save_key(client: TestClient, key: object, **headers: str):
    return client.post("/api/model-key", content=json.dumps({"key": key}),
                       headers={**SEND, **headers})  # fmt: skip


def test_the_model_key_is_stored_once_as_ai_api_key_and_never_comes_back(
    env: Env, tmp_path: Path, caplog
) -> None:
    key = "placeholder-key-" + secrets.token_hex(20)
    before = _env_lines(env)
    with caplog.at_level(logging.DEBUG), _client(env) as client:
        _login(client, env)
        assert client.get("/api/model-key").json() == {"stored": False}
        answer = _save_key(client, key)
        assert answer.status_code == 201 and answer.json() == {"status": "stored"}
        assert client.get("/api/model-key").json() == {"stored": True}
        again = _save_key(client, "placeholder-key-" + secrets.token_hex(20))
        assert again.status_code == 409 and "already stored" in again.text
        for path in ("/", "/api/model-key", "/api/system", "/api/github-token"):
            assert key not in client.get(path).text
    assert key not in caplog.text
    assert _env_lines(env) == [*before, f"AI_API_KEY={key}"]
    assert stat.S_IMODE((env.root / ".env").stat().st_mode) == 0o600
    environ = {"HOME": str(tmp_path / "home"), "XDG_STATE_HOME": str(tmp_path / "state"),
               "XDG_CACHE_HOME": str(tmp_path / "cache")}  # fmt: skip
    assert load_settings(env.root, environ=environ).anthropic_api_key.get_secret_value() == key


@pytest.mark.parametrize("line", ["AI_API_KEY=already-here-0000", "ANTHROPIC_API_KEY=older-name-0000",
                                  "export ANTHROPIC_API_KEY = 'quoted-0000'"])  # fmt: skip
def test_a_key_under_either_name_is_never_replaced(env: Env, line: str) -> None:
    env_file = env.root / ".env"
    env_file.write_text(env_file.read_text() + line + "\n")
    with _client(env) as client:
        _login(client, env)
        assert client.get("/api/model-key").json() == {"stored": True}
        assert _save_key(client, "placeholder-key-" + secrets.token_hex(20)).status_code == 409
    assert _env_lines(env)[-1] == line


def test_the_key_and_the_token_do_not_touch_each_other(env: Env) -> None:
    key, token = "placeholder-key-" + secrets.token_hex(20), _token()
    with _client(env) as client:
        _login(client, env)
        assert _save(client, token).status_code == 201
        assert client.get("/api/model-key").json() == {"stored": False}
        assert _save_key(client, key).status_code == 201
        assert client.get("/api/github-token").json() == {"stored": True}
    lines = _env_lines(env)
    assert lines[-2:] == [f"GITHUB_TOKEN={token}", f"AI_API_KEY={key}"]


@pytest.mark.parametrize(("headers", "status"), [
    ({"origin": "http://evil.example"}, 403),
    ({"x-sentinel-client": "browser-form"}, 403),
    ({"content-type": "text/plain"}, 403),
    ({"host": "evil.example"}, 421),
])  # fmt: skip
def test_the_key_route_sits_behind_the_same_guards(env: Env, headers: dict, status: int) -> None:
    before = _env_lines(env)
    with _client(env) as client:
        _login(client, env)
        assert _save_key(client, "placeholder-key-" + secrets.token_hex(20), **headers).status_code == status
    with _client(env) as client:  # and no session at all
        assert _save_key(client, "placeholder-key-" + secrets.token_hex(20)).status_code == 401
        assert client.get("/api/model-key").status_code == 401
    assert _env_lines(env) == before


@pytest.mark.parametrize("body", [
    b'{"key": "short"}',
    b'{"key": "has a space in it 00000"}',
    b'{"key": "line-break\nGITHUB_TOKEN=injected-value-000000"}',
    b'{"key": "hash#cuts-the-line"}',
    b'{"token": "the-other-routes-field-name-000"}',
    b'{"key": "fine-looking-key-0000", "name": "GITHUB_TOKEN"}',
    json.dumps({"key": "x" * 513}).encode(),
])  # fmt: skip
def test_anything_but_one_key_shaped_value_is_refused(env: Env, body: bytes) -> None:
    before = _env_lines(env)
    with _client(env) as client:
        _login(client, env)
        assert client.post("/api/model-key", content=body, headers=SEND).status_code in (400, 413)
    assert _env_lines(env) == before


# --- From the independent review ------------------------------------------------------------------


@pytest.mark.parametrize("shape", ["pipe", "folder"])
def test_something_else_in_the_files_place_neither_blocks_nor_breaks_the_page(
    env: Env, shape: str
) -> None:
    env_file = env.root / ".env"
    with _client(env) as client:
        _login(client, env)
        env_file.unlink()
        if shape == "pipe":
            os.mkfifo(env_file, 0o600)
        else:
            env_file.mkdir()
        for path in ("/api/github-token", "/api/model-key"):
            assert client.get(path).json() == {"stored": False}  # answers at once, no error
        assert _save(client, _token()).status_code == 409
        assert _save_key(client, "placeholder-key-" + secrets.token_hex(20)).status_code == 409


def test_a_request_without_the_custom_header_or_as_a_form_is_refused(env: Env) -> None:
    before = _env_lines(env)
    with _client(env) as client:
        _login(client, env)
        for path, field in (("/api/github-token", "token"), ("/api/model-key", "key")):
            no_header = {**ORIGIN, "content-type": "application/json"}
            body = json.dumps({field: "placeholder-value-0000000000"})
            assert client.post(path, content=body, headers=no_header).status_code == 403
            form = client.post(path, data={field: "placeholder-value-0000000000"}, headers=ORIGIN)
            assert form.status_code == 403
        for path in ("/api/kill", "/api/reports"):  # the header rule is now per method
            assert client.get(path).status_code == 405
    assert _env_lines(env) == before

