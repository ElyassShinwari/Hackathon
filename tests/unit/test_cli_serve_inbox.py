# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""`serve --inbox` (P3-INT item 1; P3-03; 15 L-G3, L-G28): the kill switch is armed first, one
watcher and one dispatcher run for the data directory, bound to the operator's `--repo`, the
watcher hands bytes (never a path) to the P3-01 intake, and the kill switch's queued-item
hand-off is started. The seams `create_run`, `start_run` and `arm` are fakes."""

from __future__ import annotations

import time
from pathlib import Path

from cli_testkit import FakeState, fake, project  # noqa: F401  (fixture)
from test_cli_ingest import Recorder, manager_factory
from typer.testing import CliRunner

from sentinel import cli

runner = CliRunner()
EML = "From: a@example.invalid\nSubject: booking\n\nRoom 12 is booked twice for Saturday.\n"


class _QuietSwitch:
    """A kill switch that never fires: `wait_done` times out, no crash."""

    crash = None

    def wait_done(self, timeout: float | None = None) -> None:
        time.sleep(min(timeout or 0.0, 0.05))
        return None


def test_serve_inbox_runs_a_dropped_report_and_stops_cleanly(project, tmp_path, monkeypatch):
    rec = Recorder()
    calls: list[str] = []
    seen: dict[str, object] = {}
    inbox = tmp_path / "inbox"
    fake(monkeypatch, "create_run", rec.create_run)
    fake(monkeypatch, "start_run", rec.start_run)
    fake(monkeypatch, "arm", lambda: calls.append("arm"))
    fake(monkeypatch, "open_state_store", lambda settings: FakeState())
    fake(monkeypatch, "make_run_manager", manager_factory())
    switch = _QuietSwitch()
    fake(monkeypatch, "kill_switch", lambda: switch)
    fake(monkeypatch, "start_kill_handoff",
         lambda manager, switch: seen.update(manager=manager, switch=switch))

    class _Server:  # the event page: drops a report, then stops on its own
        should_exit = force_exit = False

        def run(self) -> None:
            calls.append("monitor")
            (inbox / "report.eml").write_text(EML)
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and "start_run" not in rec.calls:
                time.sleep(0.05)

    fake(monkeypatch, "build_monitor_server", lambda settings: _Server())
    result = runner.invoke(cli.app, ["serve", "--inbox", str(inbox), "--repo", "roombook-s01",
                                     "--profile", "judge"])
    assert result.exit_code == 0, result.output
    assert calls == ["arm", "monitor"]  # armed before the watcher reads anything
    assert seen["switch"] is switch and seen["manager"] is not None
    assert rec.calls == ["create_run", "start_run"]
    item = rec.items[0]
    assert item.repo_id == "roombook-s01" and item.channel.value == "eml"
    assert rec.profiles == ["judge"]
    assert not (inbox / "report.eml").exists()
    assert [p.name for p in (inbox / "processed").iterdir()] == [item.id]
    # The dispatcher stopped and released the runner lock: a second watcher may start now.
    manager = seen["manager"]
    manager.acquire_runner_lock()
    manager.release_runner_lock()


def test_serve_inbox_needs_a_registered_repository(project, tmp_path, monkeypatch):
    fake(monkeypatch, "serve", lambda settings: None)
    result = runner.invoke(cli.app, ["serve", "--inbox", str(tmp_path / "inbox")])
    assert result.exit_code == 2 and "--repo" in result.output
    result = runner.invoke(cli.app, ["serve", "--inbox", str(tmp_path / "inbox"), "--repo", "x"])
    assert result.exit_code == 2
    result = runner.invoke(cli.app, ["serve", "--repo", "roombook-s01"])
    assert result.exit_code == 2 and "--inbox" in result.output


def test_serve_inbox_refuses_under_a_kill(project, tmp_path, monkeypatch):
    from cli_testkit import engaged_kill

    calls: list[str] = []
    fake(monkeypatch, "serve", lambda settings: calls.append("monitor"))
    fake(monkeypatch, "arm", lambda: calls.append("arm"))
    fake(monkeypatch, "open_state_store", lambda settings: FakeState(kill=engaged_kill()))
    result = runner.invoke(cli.app, ["serve", "--inbox", str(tmp_path / "inbox"), "--repo",
                                     "roombook-s01"])
    assert result.exit_code == 3 and calls == []
    assert not Path(tmp_path / "inbox").exists()
