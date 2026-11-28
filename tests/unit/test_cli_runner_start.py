# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""P4-INT D at the CLI: `ingest` and `serve --inbox` run the one startup sequence (the runner
lock, then the reconciler) after `arm` and before any work is accepted, and refuse, exit 3,
when another runner holds the data directory or the reconciliation is not ok; nothing is then
submitted and no watcher starts (16 L-I10, L-I11, L-I39). The runner start is a recording fake
here; `tests/unit/orchestrator/manager/test_p4int_runner_start.py` drives the real one."""

from __future__ import annotations

from cli_testkit import (
    FakeRunnerStart,
    FakeStartupOutcome,
    FakeStartupResult,
    FakeState,
    fake,
    project,  # noqa: F401  (fixture)
)
from test_cli_ingest import Recorder, _ingest, _report, manager_factory
from typer.testing import CliRunner

from sentinel import cli
from sentinel.killswitch.runner_lock import RunnerLocked

runner = CliRunner()


def _wire(monkeypatch, rec: Recorder, start: FakeRunnerStart) -> None:
    fake(monkeypatch, "create_run", rec.create_run)
    fake(monkeypatch, "arm", rec.arm)
    fake(monkeypatch, "start_run", rec.start_run)
    fake(monkeypatch, "open_state_store", lambda settings: FakeState())
    fake(monkeypatch, "make_run_manager", manager_factory())
    fake(monkeypatch, cli.RUNNER_START_SEAM, start)


def test_ingest_runs_the_startup_after_arm_and_before_the_submit(project, tmp_path, monkeypatch):
    rec = Recorder()
    start = FakeRunnerStart()
    _wire(monkeypatch, rec, start)
    _report(tmp_path)
    result = _ingest(tmp_path)
    assert result.exit_code == 0, result.output
    assert len(start.calls) == 1
    assert rec.calls[0] == "arm" and "create_run" in rec.calls
    settings, manager = start.calls[0]
    assert settings.data_dir.name == ".sentinel" and hasattr(manager, "submit")


def test_ingest_refuses_unless_the_reconciliation_is_ok(project, tmp_path, monkeypatch):
    rec = Recorder()
    start = FakeRunnerStart(FakeStartupOutcome(FakeStartupResult(
        errors=("startup reaping failed: InstanceIdUnavailable",))))
    _wire(monkeypatch, rec, start)
    _report(tmp_path)
    result = _ingest(tmp_path)
    assert result.exit_code == int(cli.Exit.REFUSED), result.output
    assert "startup reconciliation did not complete" in result.output
    assert "sentinel doctor" in result.output
    assert "create_run" not in rec.calls and "start_run" not in rec.calls  # nothing accepted


def test_ingest_refuses_when_containers_remain(project, tmp_path, monkeypatch):
    rec = Recorder()
    start = FakeRunnerStart(FakeStartupOutcome(FakeStartupResult(containers_remaining=("c",))))
    _wire(monkeypatch, rec, start)
    _report(tmp_path)
    result = _ingest(tmp_path)
    assert result.exit_code == int(cli.Exit.REFUSED)
    assert "remain after the sweep" in result.output and "create_run" not in rec.calls


def test_a_second_runner_on_the_data_directory_is_refused(project, tmp_path, monkeypatch):
    rec = Recorder()
    start = FakeRunnerStart(raises=RunnerLocked("another SENTINEL runner holds this data "
                                                "directory: one runner per data directory"))
    _wire(monkeypatch, rec, start)
    _report(tmp_path)
    result = _ingest(tmp_path)
    assert result.exit_code == int(cli.Exit.REFUSED)
    assert "one runner per data directory" in result.output and "create_run" not in rec.calls


def test_serve_inbox_refuses_before_the_watcher_starts(project, tmp_path, monkeypatch):
    from sentinel.orchestrator.manager import Dispatcher

    rec = Recorder()
    start = FakeRunnerStart(FakeStartupOutcome(FakeStartupResult(errors=("ledger not readable: "
                                                                        "OperationalError",))))
    _wire(monkeypatch, rec, start)
    started = []
    monkeypatch.setattr(Dispatcher, "start", lambda self: started.append("dispatcher"))
    result = runner.invoke(cli.app, ["serve", "--inbox", str(tmp_path / "inbox"),
                                     "--repo", "roombook-s01"])
    assert result.exit_code == int(cli.Exit.REFUSED), result.output
    assert len(start.calls) == 1 and started == [] and rec.calls == ["arm"]
