# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""Decision L292: when the event page's port is taken, `serve` uses the next free one.

The port probe is replaced in most of these tests, so that they do not depend on what listens
on the test host; one test probes a real socket on 127.0.0.1."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest
from cli_testkit import (
    fake,
    placeholder,
    project,  # noqa: F401  (fixture)
    write_env,
)
from typer.testing import CliRunner

from sentinel import cli

runner = CliRunner()


def _serve(monkeypatch: pytest.MonkeyPatch, busy: set[int]) -> list[int]:
    served: list[int] = []
    monkeypatch.setattr(cli, "_port_free", lambda host, port: port not in busy)
    fake(monkeypatch, "serve", lambda settings: served.append(settings.monitor.port))
    return served


def test_a_free_port_is_used_as_configured(project: Path, monkeypatch) -> None:
    write_env(project, f"SENTINEL_DASHBOARD_TOKEN={placeholder()}\n")
    served = _serve(monkeypatch, busy=set())
    result = runner.invoke(cli.app, ["serve"])
    assert result.exit_code == 0, result.output
    assert served == [8765] and "http://127.0.0.1:8765/" in result.output
    assert "in use" not in result.output


def test_a_taken_port_moves_the_page_to_the_next_free_one(project: Path, monkeypatch) -> None:
    write_env(project, f"SENTINEL_DASHBOARD_TOKEN={placeholder()}\n")
    before = (project / "sentinel.toml").read_bytes()
    served = _serve(monkeypatch, busy={8765, 8766})
    result = runner.invoke(cli.app, ["serve"])
    assert result.exit_code == 0, result.output
    assert served == [8767]
    assert "port 8765 is in use: the event page is on port 8767 instead" in result.output
    assert "http://127.0.0.1:8767/" in result.output
    assert (project / "sentinel.toml").read_bytes() == before  # the file is not changed


def test_the_pages_own_checks_follow_the_port_it_uses(project: Path, monkeypatch) -> None:
    """The settings handed on carry the new port, so the page's Host and Origin checks, which
    are built from them, accept the address the user is told and no other."""
    write_env(project, f"SENTINEL_DASHBOARD_TOKEN={placeholder()}\n")
    monkeypatch.setattr(cli, "_port_free", lambda host, port: port != 8765)
    moved = cli._with_free_port(cli.load_settings())  # noqa: SLF001
    assert moved.monitor.port == 8766 and moved.monitor_host == "127.0.0.1"

    from fastapi.testclient import TestClient

    from sentinel.monitor.app import create_app

    app = create_app(moved)
    with TestClient(app, base_url="http://127.0.0.1:8766") as client:
        assert client.get("/login").status_code == 200
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        assert client.get("/login").status_code == 421  # the old port is another origin now


def test_when_every_port_in_reach_is_taken_serve_refuses(project: Path, monkeypatch) -> None:
    write_env(project, f"SENTINEL_DASHBOARD_TOKEN={placeholder()}\n")
    served = _serve(monkeypatch, busy=set(range(8765, 8765 + 21)))
    result = runner.invoke(cli.app, ["serve"])
    assert result.exit_code == 3 and served == []
    assert "ports 8765 to 8785 are all in use" in result.output


def test_the_probe_sees_a_real_listener() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        assert cli._port_free("127.0.0.1", port) is False  # noqa: SLF001
    assert cli._port_free("127.0.0.1", port) is True  # noqa: SLF001
    assert cli._port_free("0.0.0.0", port) is False  # noqa: SLF001, S104  (loopback only)


def test_the_probe_only_binds_and_closes_and_the_cli_imports_no_network_library() -> None:
    """POL-13's one named exception: the probe module. It never listens, connects or sends."""
    import ast
    from pathlib import Path as _Path

    from sentinel.monitor import portprobe

    tree = ast.parse(_Path(portprobe.__file__).read_text())
    called = {node.func.attr for node in ast.walk(tree)
              if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}  # fmt: skip
    assert called == {"socket", "setsockopt", "bind"}
    cli_tree = ast.parse(_Path(cli.__file__).read_text())
    top_level = {alias.name for node in cli_tree.body if isinstance(node, ast.Import)
                 for alias in node.names}  # fmt: skip
    assert "socket" not in top_level


# --- Decision L293: `serve` creates the page's login itself on a fresh checkout ------------------


def _env_values(path: Path) -> dict[str, str]:
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)


def test_serve_on_a_fresh_checkout_creates_the_login_and_starts(project: Path, monkeypatch) -> None:
    assert not (project / ".env").exists()
    seen: list[bool] = []
    monkeypatch.setattr(cli, "_port_free", lambda host, port: True)
    fake(monkeypatch, "serve", lambda settings: seen.append(settings.dashboard_token is not None))
    result = runner.invoke(cli.app, ["serve"])
    assert result.exit_code == 0, result.output
    assert seen == [True]  # the page is started with the token that was just made
    values = _env_values(project / ".env")
    assert len(values["SENTINEL_DASHBOARD_TOKEN"]) >= 43 and len(values["SENTINEL_AUDIT_KEY"]) >= 43
    assert (project / ".env").stat().st_mode & 0o777 == 0o600
    assert "created the page's login in .env" in result.output
    assert values["SENTINEL_DASHBOARD_TOKEN"] not in result.output  # never printed
    # A second start changes nothing and says nothing about creating.
    again = runner.invoke(cli.app, ["serve"])
    assert again.exit_code == 0 and "created the page's login" not in again.output
    assert _env_values(project / ".env") == values


def test_serve_never_replaces_a_login_that_is_there(project: Path, monkeypatch) -> None:
    token = placeholder() + placeholder()
    write_env(project, f"SENTINEL_DASHBOARD_TOKEN={token}\n")
    _serve(monkeypatch, busy=set())
    result = runner.invoke(cli.app, ["serve"])
    assert result.exit_code == 0 and "created the page's login" not in result.output
    assert _env_values(project / ".env")["SENTINEL_DASHBOARD_TOKEN"] == token


def test_serve_creates_nothing_when_the_env_file_could_be_committed(project: Path, monkeypatch) -> None:
    (project / ".gitignore").write_text("")  # `.env` is no longer ignored
    seen: list[bool] = []
    monkeypatch.setattr(cli, "_port_free", lambda host, port: True)
    fake(monkeypatch, "serve", lambda settings: seen.append(settings.dashboard_token is not None))
    result = runner.invoke(cli.app, ["serve"])
    assert not (project / ".env").exists() and "created the page's login" not in result.output
    assert seen == [False]  # the page itself then refuses to start, as before (its own test)
