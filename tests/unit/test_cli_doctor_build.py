# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""`doctor` builds the sandbox image (P2-10b acceptance a-e; 14 L155, L165, L189 N7). The unit
tests build no image: a fake builder is wired through the CLI's test seam table only. The one
`docker` test runs the real builder in a temporary project and reuses the cached image."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from cli_testkit import fake, placeholder, project, ready_sandbox, write_env  # noqa: F401
from typer.testing import CliRunner

from sentinel import cli
from sentinel.domain.policy import RefuseAllPermitRegistry
from sentinel.sandbox.docker_sandbox import make_exempt_sandbox

runner = CliRunner()


def _prepare(project: Path, monkeypatch, builder) -> None:
    fake(monkeypatch, "build_image", builder)
    fake(monkeypatch, "make_sandbox", lambda settings: ready_sandbox())
    fake(monkeypatch, "read_lifetime_total", lambda settings: "0")
    write_env(project, f"ANTHROPIC_API_KEY={placeholder()}\nGITHUB_TOKEN=\n")


def test_fake_builder_called_once_and_image_id_printed(project: Path, monkeypatch) -> None:
    calls: list[object] = []

    def builder(settings: object) -> str:
        calls.append(settings)
        return "sha256:" + "ab" * 32

    _prepare(project, monkeypatch, builder)
    result = runner.invoke(cli.app, ["doctor"])
    assert len(calls) == 1
    assert "sandbox image: sha256:" + "ab" * 32 in result.output
    assert "sandbox level: docker" in result.output
    assert result.exit_code == 0, result.output


def test_failing_builder_gives_level_none_with_reason(project: Path, monkeypatch) -> None:
    def builder(settings: object) -> str:
        raise RuntimeError("no network")

    _prepare(project, monkeypatch, builder)
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 3
    assert "sandbox level: none" in result.output and "no network" in result.output


def test_no_builder_not_built_path_remains() -> None:
    text = Path(cli.__file__).read_text()
    assert "builder not built" not in text
    assert "build_image = None" not in text


def test_builder_is_imported_by_cli_only() -> None:
    root = Path(cli.__file__).parent
    importers = {
        p.relative_to(root).as_posix()
        for p in root.rglob("*.py")
        if re.search(r"sandbox\.builder|sandbox/builder", p.read_text())
        and p.parent.name != "sandbox"
    }
    assert importers <= {"domain/seams.py", "cli.py"}


def test_default_health_check_sandbox_has_the_empty_refuse_all_registry(project: Path) -> None:
    assert cli._CLI_SEAMS["make_sandbox"] == "sentinel.sandbox.docker_sandbox:make_exempt_sandbox"
    sandbox = make_exempt_sandbox(cli._settings())
    assert isinstance(sandbox._permits, RefuseAllPermitRegistry)


@pytest.mark.docker
def test_real_doctor_builds_image_and_reports_level(project: Path) -> None:
    write_env(project, f"ANTHROPIC_API_KEY={placeholder()}\nGITHUB_TOKEN=\n")
    cli._OVERRIDES["read_lifetime_total"] = lambda settings: "0"
    result = runner.invoke(cli.app, ["doctor"])
    assert re.search(r"sandbox image: sha256:[0-9a-f]{64}", result.output), result.output
    assert "sandbox level:" in result.output
    assert (project / ".sentinel" / "instance_id").exists()
