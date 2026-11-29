# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""P5-06e: clearer operator messages (README bugs 5, 6 and 12). No refusal changes, only its
words: the Docker cause is named, and a long path never cuts a message in the middle of its
advice."""

from __future__ import annotations

from pathlib import Path

from cli_testkit import (
    FakeRunnerStart,
    FakeStartupOutcome,
    FakeStartupResult,
    FakeState,
    fake,
    not_ready_sandbox,
    project,  # noqa: F401  (fixture)
    ready_sandbox,
    write_env,
)
from test_cli_ingest import Recorder, _ingest, _report, manager_factory
from typer.testing import CliRunner

from sentinel import cli
from sentinel.sandbox.health import REASON_DAEMON_UNREACHABLE

runner = CliRunner()


def test_doctor_without_a_daemon_skips_the_build_and_says_so(project: Path, monkeypatch) -> None:
    built: list[object] = []

    def build_image(settings: object) -> str:
        built.append(settings)
        raise RuntimeError("docker build failed (exit status 1)")

    fake(monkeypatch, "build_image", build_image)
    fake(monkeypatch, "make_sandbox", lambda settings: not_ready_sandbox(REASON_DAEMON_UNREACHABLE))
    fake(monkeypatch, "read_lifetime_total", lambda settings: "3.4")
    write_env(project, "")
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 3, result.output
    assert built == []
    assert "Docker daemon not reachable: start Docker (or let this user use its socket), then run doctor again" in result.output
    assert "sandbox level: none" in result.output
    assert "image build failed" not in result.output


def test_doctor_with_a_daemon_still_builds(project: Path, monkeypatch) -> None:
    built: list[object] = []
    fake(monkeypatch, "build_image", lambda settings: built.append(1) or "sha256:x")
    fake(monkeypatch, "make_sandbox", lambda settings: ready_sandbox())
    fake(monkeypatch, "read_lifetime_total", lambda settings: "3.4")
    write_env(project, "")
    runner.invoke(cli.app, ["doctor"])
    assert built == [1]


def test_ingest_names_docker_when_the_startup_reap_is_unconfirmed(
    project, tmp_path, monkeypatch
) -> None:
    rec = Recorder()
    start = FakeRunnerStart(FakeStartupOutcome(FakeStartupResult(
        errors=("startup reaping failed: ReapUnconfirmed",))))
    fake(monkeypatch, "create_run", rec.create_run)
    fake(monkeypatch, "arm", rec.arm)
    fake(monkeypatch, "start_run", rec.start_run)
    fake(monkeypatch, "open_state_store", lambda settings: FakeState())
    fake(monkeypatch, "make_run_manager", manager_factory())
    fake(monkeypatch, cli.RUNNER_START_SEAM, start)
    _report(tmp_path)
    result = _ingest(tmp_path)
    assert result.exit_code == int(cli.Exit.REFUSED), result.output
    assert "no working Docker sandbox" in result.output
    assert "start Docker" in result.output and "ReapUnconfirmed" in result.output
    assert "create_run" not in rec.calls and "start_run" not in rec.calls


def test_a_long_path_does_not_cut_the_advice() -> None:
    long = "/" + "/".join(["d" * 60] * 6)
    text = _short_text(f"{long}/sentinel.toml: github.intake.poll_s must be at least 30")
    assert "github.intake.poll_s must be at least 30" in text
    assert len(text) < 200 and "\n" not in text


def _short_text(raw: str) -> str:
    return cli._short_paths(raw)


def test_a_long_refusal_is_one_line_and_not_cut_before_its_advice(capsys) -> None:
    advice = "refused: " + "a long sentence of advice, " * 12 + "then run `sentinel doctor`."
    cli._err(advice)  # one line
    err = capsys.readouterr().err
    assert err.count("\n") == 1
    assert err.strip().endswith("then run `sentinel doctor`.")
    assert "chars]" not in err


def test_a_control_character_is_still_stripped(capsys) -> None:
    cli._err("refused:\x1b[2J one line\nsecond")
    assert "\x1b" not in capsys.readouterr().err
