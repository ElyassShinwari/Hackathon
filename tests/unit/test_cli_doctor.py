# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""`doctor` (P2-10 acceptance d, e, e2, f; 14 L194 item 4). Every `.env` is a temporary one in a
temporary git repository; generated values are found at runtime and never written in a test."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

import pytest
from cli_testkit import (
    FakeState,
    environ_for,
    fake,
    git,
    load,
    make_missing,
    make_project,
    not_ready_sandbox,
    placeholder,
    project,  # noqa: F401  (fixture)
    ready_sandbox,
    write_env,
)
from typer.testing import CliRunner

from sentinel import cli

runner = CliRunner()
SECRETS = ("SENTINEL_AUDIT_KEY", "SENTINEL_DASHBOARD_TOKEN")


def _wire_ok(monkeypatch: pytest.MonkeyPatch, images: list[object] | None = None) -> None:
    calls = images if images is not None else []

    def build_image(settings: object) -> str:
        calls.append(settings)
        return "sha256:image-under-test"

    fake(monkeypatch, "build_image", build_image)
    fake(monkeypatch, "make_sandbox", lambda settings: ready_sandbox())
    fake(monkeypatch, "read_lifetime_total", lambda settings: "3.4")


def _env_values(path: Path) -> dict[str, str]:
    out = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            out[key.strip()] = value
    return out


def _fresh_env(root: Path) -> str:
    key = placeholder()
    write_env(root, f"# my notes\nANTHROPIC_API_KEY={key}\nGITHUB_TOKEN=\n")
    return key


def test_doctor_creates_both_secrets_without_printing_them(project: Path, monkeypatch) -> None:
    _wire_ok(monkeypatch)
    _fresh_env(project)
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 0, result.output
    values = _env_values(project / ".env")
    for name in SECRETS:
        assert len(values[name].encode()) >= 32
        assert values[name] not in result.output
        assert f"{name}: generated" in result.output
    assert values["SENTINEL_AUDIT_KEY"] != values["SENTINEL_DASHBOARD_TOKEN"]
    assert stat.S_IMODE((project / ".env").stat().st_mode) == 0o600
    # Other lines and comments survive.
    text = (project / ".env").read_text()
    assert "# my notes" in text and "ANTHROPIC_API_KEY=" in text


def test_second_run_changes_nothing(project: Path, monkeypatch) -> None:
    _wire_ok(monkeypatch)
    _fresh_env(project)
    assert runner.invoke(cli.app, ["doctor"]).exit_code == 0
    before = (project / ".env").read_bytes()
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 0, result.output
    assert (project / ".env").read_bytes() == before
    for name in SECRETS:
        assert f"{name}: already present" in result.output


def test_values_differ_between_fresh_directories(tmp_path: Path, monkeypatch) -> None:
    _wire_ok(monkeypatch)
    seen = set()
    for index in range(2):
        base = tmp_path / f"d{index}"
        base.mkdir()
        root = make_project(base)
        monkeypatch.setattr(cli, "load_settings", lambda root=root, base=base: load(root, base))
        _fresh_env(root)
        assert runner.invoke(cli.app, ["doctor"]).exit_code == 0
        seen |= set(_env_values(root / ".env")[name] for name in SECRETS)
    assert len(seen) == 4


def test_existing_nonempty_value_is_never_overwritten(project: Path, monkeypatch) -> None:
    _wire_ok(monkeypatch)
    audit = "k" * 40
    write_env(project, f"ANTHROPIC_API_KEY={placeholder()}\nSENTINEL_AUDIT_KEY={audit}\n")
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 0, result.output
    values = _env_values(project / ".env")
    assert values["SENTINEL_AUDIT_KEY"] == audit
    assert "SENTINEL_DASHBOARD_TOKEN: generated" in result.output


def test_short_existing_audit_key_is_reported_not_replaced(project: Path, monkeypatch) -> None:
    _wire_ok(monkeypatch)
    write_env(project, f"ANTHROPIC_API_KEY={placeholder()}\nSENTINEL_AUDIT_KEY=short\n")
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 3
    assert _env_values(project / ".env")["SENTINEL_AUDIT_KEY"] == "short"
    assert "shorter than 32 bytes" in result.output


def test_empty_env_file_in_empty_project(project: Path, monkeypatch) -> None:
    """The brief's (d): an empty `.env` gets both values (the API key is reported missing)."""
    _wire_ok(monkeypatch)
    write_env(project, "")
    result = runner.invoke(cli.app, ["doctor"])
    values = _env_values(project / ".env")
    assert set(SECRETS) <= set(values)
    assert result.exit_code == 3 and "key missing" in result.output


def test_no_generated_value_in_output_or_log(project: Path, monkeypatch, caplog) -> None:
    _wire_ok(monkeypatch)
    _fresh_env(project)
    result = runner.invoke(cli.app, ["doctor"])
    values = _env_values(project / ".env")
    for name in SECRETS:
        assert values[name] not in result.output
        assert values[name] not in caplog.text


# --- refusals (e) -------------------------------------------------------------------------------


def test_refuses_when_env_is_not_ignored(tmp_path: Path, monkeypatch) -> None:
    _wire_ok(monkeypatch)
    root = make_project(tmp_path, gitignore=False)
    monkeypatch.setattr(cli, "load_settings", lambda: load(root, tmp_path))
    before = write_env(root, f"ANTHROPIC_API_KEY={placeholder()}\n").read_bytes()
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 3
    assert "not ignored" in result.output
    assert (root / ".env").read_bytes() == before


def test_refuses_when_env_is_tracked(project: Path, monkeypatch) -> None:
    _wire_ok(monkeypatch)
    write_env(project, f"ANTHROPIC_API_KEY={placeholder()}\n")
    assert git(project, "add", "-f", ".env").returncode == 0
    before = (project / ".env").read_bytes()
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 3
    assert "tracked by git" in result.output
    assert (project / ".env").read_bytes() == before


def test_refuses_outside_a_git_checkout(tmp_path: Path, monkeypatch) -> None:
    _wire_ok(monkeypatch)
    root = make_project(tmp_path, repo=False)
    monkeypatch.setattr(cli, "load_settings", lambda: load(root, tmp_path))
    write_env(root, f"ANTHROPIC_API_KEY={placeholder()}\n")
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 3
    assert set(_env_values(root / ".env")) == {"ANTHROPIC_API_KEY"}


def test_temp_file_is_exclusive_private_and_removed_on_failure(project: Path, monkeypatch) -> None:
    _wire_ok(monkeypatch)
    _fresh_env(project)
    before = (project / ".env").read_bytes()
    seen: list[tuple[str, int]] = []

    def boom(src: object, dst: object) -> None:
        name = Path(os.fspath(src)).name  # type: ignore[arg-type]
        seen.append((name, stat.S_IMODE(os.stat(src).st_mode)))  # type: ignore[arg-type]
        raise OSError("injected failure between write and rename")

    monkeypatch.setattr(os, "replace", boom)
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 5, result.output
    assert "internal error" in result.output  # a redacted traceback is shown (D-05)
    assert re.fullmatch(r"\.env\.tmp\.[0-9a-f]{16}", seen[0][0])
    assert seen[0][1] == 0o600
    assert sorted(p.name for p in project.iterdir() if p.name.startswith(".env.tmp")) == []
    assert (project / ".env").read_bytes() == before


def test_leftover_temp_file_is_ignored_by_git(project: Path) -> None:
    """After a hard kill at most an ignored 0600 `.env.tmp.*` file remains."""
    leftover = project / ".env.tmp.0123456789abcdef"
    leftover.write_text("x")
    leftover.chmod(0o600)
    assert git(project, "check-ignore", "-q", leftover.name).returncode == 0
    assert git(project, "status", "--porcelain", "--", leftover.name).stdout == ""


def test_atomic_write_uses_o_excl(project: Path, monkeypatch) -> None:
    flags: list[int] = []
    real_open = os.open

    def spy(path: object, flag: int, *a: object, **k: object) -> int:
        if ".tmp." in os.fspath(path):  # type: ignore[arg-type]
            flags.append(flag)
        return real_open(path, flag, *a, **k)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "open", spy)
    cli._atomic_write_private(project / ".env", "A=1\n")
    assert flags and flags[0] & os.O_EXCL and flags[0] & os.O_CREAT
    assert stat.S_IMODE((project / ".env").stat().st_mode) == 0o600


# --- the other checks ---------------------------------------------------------------------------


def test_instance_id_is_created_once(project: Path, monkeypatch) -> None:
    _wire_ok(monkeypatch)
    _fresh_env(project)
    runner.invoke(cli.app, ["doctor"])
    path = project / ".sentinel" / "instance_id"
    first = path.read_text()
    assert re.fullmatch(r"[0-9a-f]{32}", first)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    runner.invoke(cli.app, ["doctor"])
    assert path.read_text() == first


def test_invalid_instance_id_blocks(project: Path, monkeypatch) -> None:
    _wire_ok(monkeypatch)
    _fresh_env(project)
    (project / ".sentinel").mkdir()
    (project / ".sentinel" / "instance_id").write_text("not an id")
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 3 and "instance ID" in result.output


def test_sandbox_image_builder_called_once_and_id_printed(project: Path, monkeypatch) -> None:
    calls: list[object] = []
    _wire_ok(monkeypatch, calls)
    _fresh_env(project)
    result = runner.invoke(cli.app, ["doctor"])
    assert len(calls) == 1
    assert "sandbox image: sha256:image-under-test" in result.output
    assert "sandbox level: docker" in result.output


def test_failing_builder_gives_level_none_with_reason(project: Path, monkeypatch) -> None:
    _wire_ok(monkeypatch)

    def failing(settings: object) -> str:
        raise RuntimeError("pull failed")

    fake(monkeypatch, "build_image", failing)
    _fresh_env(project)
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 3
    assert "sandbox level: none" in result.output
    assert "pull failed" in result.output
    assert "Traceback" not in result.output


def test_runtime_paths_never_import_the_builder() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "sentinel"
    for package in ("orchestrator", "tools", "forge", "llm"):
        for source in (root / package).rglob("*.py"):
            text = source.read_text()
            assert "sandbox.builder" not in text, source
            assert "build_image" not in text, source


def test_no_docker_and_no_key_reports_cleanly(project: Path, monkeypatch) -> None:
    _wire_ok(monkeypatch)
    fake(monkeypatch, "make_sandbox", lambda settings: not_ready_sandbox("no Docker daemon"))
    write_env(project, "")
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 3
    assert "sandbox level: none: live runs refuse, POL-23" in result.output
    assert "no Docker daemon" in result.output
    assert "key missing" in result.output
    assert "Traceback" not in result.output


def test_lifetime_total_and_cap_are_printed(project: Path, monkeypatch) -> None:
    _wire_ok(monkeypatch)
    _fresh_env(project)
    result = runner.invoke(cli.app, ["doctor"])
    assert "lifetime spend $3.40 of $120.00" in result.output


def test_unreadable_lifetime_record_blocks(project: Path, monkeypatch) -> None:
    _wire_ok(monkeypatch)

    def broken(settings: object) -> str:
        raise OSError("locked")

    fake(monkeypatch, "read_lifetime_total", broken)
    _fresh_env(project)
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 3 and "live calls refuse" in result.output


def test_missing_builder_is_level_none(project: Path, monkeypatch) -> None:
    _wire_ok(monkeypatch)
    _fresh_env(project)
    make_missing(monkeypatch, "build_image")
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 3
    assert "sandbox level: none" in result.output
    assert "not built yet" in result.output


def test_environment_is_not_modified(project: Path, monkeypatch) -> None:
    _wire_ok(monkeypatch)
    _fresh_env(project)
    before = dict(os.environ)
    runner.invoke(cli.app, ["doctor"])
    assert dict(os.environ) == before
    assert FakeState and environ_for  # keep imports used


def test_cli_never_runs_git_itself() -> None:
    """POL-22: host git is called only through `sentinel.hostgit` (no subprocess in cli.py)."""
    import ast

    tree = ast.parse(Path(cli.__file__).read_text())
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert "subprocess" not in imported
    assert "shutil" not in imported


def test_unavailable_git_blocks_and_writes_no_secrets(project: Path, monkeypatch) -> None:
    _wire_ok(monkeypatch)
    _fresh_env(project)
    before = (project / ".env").read_text()

    def broken(settings: object) -> object:
        raise cli.HostGitError("no git")

    monkeypatch.setattr(cli, "_host_git", broken)
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 3
    assert (project / ".env").read_text() == before
