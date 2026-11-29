# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""P5-06b: K2's call sites (P4-02r K2; `global_kill_state`), the `stop` already-gone count
(P5-06a-killr L1), and two `doctor` checks (PERSON2_STATUS F2: `os.memfd_create` for the
GitHub forge; L258: a weak dashboard token). Temporary projects and data directories only; no
real host-level STOP file, no Docker, no network. Generated values are made at runtime."""

from __future__ import annotations

import os
import secrets
import time
from pathlib import Path
from typing import Any

import pytest
from cli_testkit import (
    FakeState,
    engaged_kill,
    fake,
    load,
    ok_stop_report,
    placeholder,
    project,  # noqa: F401  (fixture)
    ready_sandbox,
    write_env,
)
from test_cli_ingest import Recorder, manager_factory
from typer.testing import CliRunner

from sentinel import cli
from sentinel.config import ForgeSettings
from sentinel.domain.common import Actor, new_ulid, utc_now
from sentinel.domain.run import KillChannel, KillScope, KillSwitchRecord
from sentinel.domain.sandbox import LabelKillReport
from sentinel.killswitch.kill_path import ALREADY_GONE
from sentinel.killswitch.reconciler import (
    KILLS_IN_PROGRESS_DIR,
    MarkerContent,
    kill_markers,
    new_marker_path,
    reconcile_startup,
)
from sentinel.killswitch.stop_request import host_stop_file
from support.faults.kill_fakes import FakeLabelKiller, FakeLedger
from support.faults.kill_fakes import FakeSink as KillSink

runner = CliRunner()


def _marker(data_dir: Path, scope: KillScope = KillScope.GLOBAL, *,
            requested_ns: int | None = None) -> Path:
    """A kill-in-progress marker as the kill path writes it (step 2, K10)."""
    content = MarkerContent(
        scope=scope, run_id=new_ulid() if scope is KillScope.RUN else None,
        channel=KillChannel.DASHBOARD, actor=Actor.OPERATOR,
        requested_at_ns=requested_ns if requested_ns is not None else time.time_ns(),
    )  # fmt: skip
    path = new_marker_path(data_dir, content.requested_at_ns)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(content.model_dump_json())
    return path


def _unlistable(data_dir: Path) -> None:
    data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    (data_dir / KILLS_IN_PROGRESS_DIR).write_text("not a directory")


def _host_stop(settings: Any) -> Path:
    path = host_stop_file(settings.host_cache_dir)
    assert str(path).startswith(str(settings.project_root.parent))  # the test's own tree
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _rearmed() -> KillSwitchRecord:
    return engaged_kill().model_copy(
        update={"engaged": False, "rearmed_at": utc_now(), "rearmed_by": KillChannel.CLI})


# --- 1a: status ---------------------------------------------------------------------------------


def _wire_status(monkeypatch, state: FakeState) -> None:
    from types import SimpleNamespace

    reader = SimpleNamespace(list_runs=lambda: (), read_run=lambda rid: None)
    fake(monkeypatch, "open_state_store", lambda settings: state)
    fake(monkeypatch, "open_trace_reader", lambda settings: reader)


def _kill_lines(output: str) -> tuple[str, str]:
    lines = output.splitlines()
    flag = next(line for line in lines if line.startswith("kill flag: "))
    sources = next(line for line in lines if line.startswith("kill sources: "))
    return flag, sources


@pytest.mark.parametrize("record", [None, "rearmed"])
def test_status_never_shows_a_marker_kill_as_clear(project, monkeypatch, record) -> None:
    """The K2 case: the SQLite write failed (never set, or an older kill's rearm), the marker
    holds the kill. Both lines say ENGAGED; the record line names itself as the record only."""
    state = FakeState(kill=None if record is None else _rearmed())
    _wire_status(monkeypatch, state)
    _marker(cli._settings().data_dir)
    result = runner.invoke(cli.app, ["status"])
    assert result.exit_code == 0, result.output
    flag, sources = _kill_lines(result.output)
    assert "ENGAGED" in flag and "SQLite record only" in flag
    assert sources.startswith("kill sources: ENGAGED: ")
    assert "a global kill is in progress or unfinished" in sources


def test_status_shows_the_host_level_stop_file(project, monkeypatch) -> None:
    _wire_status(monkeypatch, FakeState())
    _host_stop(cli._settings()).write_text("")
    flag, sources = _kill_lines(runner.invoke(cli.app, ["status"]).output)
    assert "ENGAGED" in flag
    assert "host-level STOP file" in sources


def test_status_of_a_healthy_system_says_clear(project, monkeypatch) -> None:
    _wire_status(monkeypatch, FakeState())
    _marker(cli._settings().data_dir, KillScope.RUN)  # a run kill is not a global kill
    result = runner.invoke(cli.app, ["status"])
    flag, sources = _kill_lines(result.output)
    assert flag == "kill flag: never set" and sources == "kill sources: clear"


def test_status_with_an_engaged_record_is_unchanged(project, monkeypatch) -> None:
    _wire_status(monkeypatch, FakeState(kill=engaged_kill()))
    flag, sources = _kill_lines(runner.invoke(cli.app, ["status"]).output)
    assert flag.startswith("kill flag: engaged since ") and "SQLite record only" not in flag
    assert sources == "kill sources: ENGAGED: the global kill is engaged (via cli)"


# --- 1b: _kill_refusal ------------------------------------------------------------------------


def test_kill_refusal_reads_every_source(project, monkeypatch) -> None:
    settings = cli._settings()
    assert cli._kill_refusal(settings, FakeState()) is None  # healthy: unchanged
    assert cli._kill_refusal(settings, FakeState(), startup_follows=True) is None
    path = _host_stop(settings)
    path.write_text("")
    for follows in (False, True):
        text = cli._kill_refusal(settings, FakeState(), startup_follows=follows)
        assert text is not None and "host-level STOP file" in text
    path.unlink()
    text = cli._kill_refusal(settings, FakeState(kill=engaged_kill()))
    assert text is not None and "kill flag is engaged" in text
    text = cli._kill_refusal(settings, FakeState(raise_on_read=True), startup_follows=True)
    assert text is not None and "cannot be read" in text


def test_a_marker_refuses_where_no_runner_start_follows(project, monkeypatch) -> None:
    """`trap run` checks the main data directory and never starts its runner: a pending global
    marker refuses, and the text says how the kill gets finished."""
    settings = cli._settings()
    _marker(settings.data_dir)
    text = cli._kill_refusal(settings, FakeState(kill=_rearmed()))
    assert text is not None and "a global kill is in progress or unfinished" in text
    assert "L-I15" in text


def test_a_marker_alone_is_left_to_the_runner_start(project, monkeypatch) -> None:
    """L-I15: the runner start is what finishes a kill a dead process left, so a marker that is
    the only source does not refuse there; any other source with it still does."""
    settings = cli._settings()
    _marker(settings.data_dir)
    assert cli._kill_refusal(settings, FakeState(), startup_follows=True) is None
    settings.stop_file.write_text("")
    text = cli._kill_refusal(settings, FakeState(), startup_follows=True)
    assert text is not None and "the STOP file exists" in text
    settings.stop_file.unlink()
    text = cli._kill_refusal(settings, FakeState(kill=engaged_kill()), startup_follows=True)
    assert text is not None and "kill flag is engaged" in text


def test_unlistable_markers_refuse_even_before_a_runner_start(project, monkeypatch) -> None:
    settings = cli._settings()
    _unlistable(settings.data_dir)
    for follows in (False, True):
        text = cli._kill_refusal(settings, FakeState(), startup_follows=follows)
        assert text is not None and "kill markers cannot be read" in text


def test_the_budget_check_stays(project, monkeypatch) -> None:
    from cli_testkit import engaged_budget

    settings = cli._settings()
    text = cli._kill_refusal(settings, FakeState(budget=engaged_budget()), startup_follows=True)
    assert text is not None and "budget stop is engaged" in text


def _ingest(tmp_path: Path):
    path = tmp_path / "report.txt"
    path.write_text("The booking page shows the wrong date after midnight.\n")
    return runner.invoke(cli.app, ["ingest", str(path), "--repo", "roombook-s01"])


def test_ingest_refuses_under_the_host_level_stop_file_before_anything(project, tmp_path,
                                                                       monkeypatch) -> None:
    rec = Recorder()
    state = FakeState()
    fake(monkeypatch, "create_run", rec.create_run)
    fake(monkeypatch, "arm", rec.arm)
    fake(monkeypatch, "start_run", rec.start_run)
    fake(monkeypatch, "open_state_store", lambda settings: state)
    fake(monkeypatch, "make_run_manager", manager_factory())
    _host_stop(cli._settings()).write_text("")
    result = _ingest(tmp_path)
    assert result.exit_code == 3, result.output
    assert "host-level STOP file" in result.output
    assert rec.calls == [] and cli._OVERRIDES[cli.RUNNER_START_SEAM].calls == []


def test_ingest_under_a_dead_runners_marker_runs_the_startup_and_admits_nothing(
        project, tmp_path, monkeypatch) -> None:
    """The runner start runs (it finishes that kill, L-I15); the manager's gate still refuses
    the item while the marker holds (KS-I5): no run is created or started."""
    rec = Recorder()
    state = FakeState()
    fake(monkeypatch, "create_run", rec.create_run)
    fake(monkeypatch, "arm", rec.arm)
    fake(monkeypatch, "start_run", rec.start_run)
    fake(monkeypatch, "open_state_store", lambda settings: state)
    fake(monkeypatch, "make_run_manager", manager_factory())
    _marker(cli._settings().data_dir)
    result = _ingest(tmp_path)
    assert result.exit_code == 3, result.output
    assert "kill switch is engaged" in result.output
    assert len(cli._OVERRIDES[cli.RUNNER_START_SEAM].calls) == 1
    assert rec.calls == ["arm"]  # no create_run, no start_run


# --- 1c: rearm ----------------------------------------------------------------------------------


class StartupState(FakeState):
    """FakeState with the startup's `engage_kill` (P4-02r L4)."""

    def engage_kill(self, record: KillSwitchRecord) -> None:
        self.calls.append("engage_kill")
        if self.kill is None or not self.kill.engaged:
            self.kill = record


def _do_rearm(settings: Any, prompts: list[str]) -> cli.Exit:
    return cli.do_rearm(settings, budget=False, interactive=True,
                        read_line=lambda p: prompts.append(p) or "REARM")


@pytest.mark.parametrize("record", [None, "rearmed"])
def test_rearm_with_a_pending_marker_is_refused_never_nothing_to_do(project, monkeypatch,
                                                                    capsys, record) -> None:
    from cli_testkit import FakeSink

    state = FakeState(kill=None if record is None else _rearmed())
    sink = FakeSink()
    fake(monkeypatch, "open_state_store", lambda settings: state)
    fake(monkeypatch, "make_event_sink", lambda settings: sink)
    settings = cli._settings()
    _marker(settings.data_dir)
    prompts: list[str] = []
    assert _do_rearm(settings, prompts) is cli.Exit.REFUSED
    out = capsys.readouterr()
    assert ("a global kill marker is pending: start SENTINEL once so its startup finishes the "
            "kill (L-I15), then rearm") in out.err
    assert "nothing to do" not in out.out + out.err
    assert prompts == [] and state.calls == [] and sink.drafts == []


def test_rearm_with_unlistable_markers_is_refused(project, monkeypatch, capsys) -> None:
    from cli_testkit import FakeSink

    state = FakeState()
    fake(monkeypatch, "open_state_store", lambda settings: state)
    fake(monkeypatch, "make_event_sink", lambda settings: FakeSink())
    settings = cli._settings()
    _unlistable(settings.data_dir)
    assert _do_rearm(settings, []) is cli.Exit.REFUSED
    assert "kill markers cannot be read" in capsys.readouterr().err


def test_a_run_marker_alone_still_has_nothing_to_rearm(project, monkeypatch, capsys) -> None:
    from cli_testkit import FakeSink

    fake(monkeypatch, "open_state_store", lambda settings: FakeState())
    fake(monkeypatch, "make_event_sink", lambda settings: FakeSink())
    settings = cli._settings()
    _marker(settings.data_dir, KillScope.RUN)
    assert _do_rearm(settings, []) is cli.Exit.OK
    assert "nothing to do" in capsys.readouterr().out


def test_the_rearm_advice_works_the_startup_finishes_then_rearm_clears(project,
                                                                       monkeypatch) -> None:
    """No deadlock: rearm refuses, the real startup reconciler finishes the dead process's
    kill (it engages the record again and clears the marker), then rearm clears the kill."""
    from cli_testkit import FakeSink

    state = StartupState()
    sink = FakeSink()
    fake(monkeypatch, "open_state_store", lambda settings: state)
    fake(monkeypatch, "make_event_sink", lambda settings: sink)
    settings = cli._settings()
    marker = _marker(settings.data_dir)
    assert _do_rearm(settings, []) is cli.Exit.REFUSED
    assert cli._kill_refusal(settings, state, startup_follows=True) is None  # the start runs

    class NoRuns:
        def open_runs(self) -> list[Any]:
            return []

        def recover_interrupted(self, run_id: str, reaped: tuple[str, ...]) -> object:
            return None

        def cancel_queued_run(self, run_id: str) -> object:
            return None

    result = reconcile_startup(reaper=FakeLabelKiller(), ledger_reader=FakeLedger(),
                               state_store=state, event_sink=KillSink(), runs=NoRuns(),
                               stop_file=settings.stop_file)  # fmt: skip
    assert result.errors == () and result.unfinished_kill_finished and not marker.exists()
    assert state.kill is not None and state.kill.engaged  # the startup engaged it again
    assert cli._kill_refusal(settings, state, startup_follows=True) is not None
    prompts: list[str] = []
    assert _do_rearm(settings, prompts) is cli.Exit.OK and prompts == ["Type REARM to confirm: "]
    assert not state.kill.engaged and len(sink.drafts) == 1


# --- 2: the stop's already-gone count ---------------------------------------------------------


def _stop_with(monkeypatch, containers: LabelKillReport):  # type: ignore[no-untyped-def]
    report = ok_stop_report().model_copy(update={"containers": containers})
    fake(monkeypatch, "stop_request", lambda reason, actor, scope=None, *, settings: report)
    return runner.invoke(cli.app, ["stop"])


def test_stop_prints_the_already_gone_count(project, monkeypatch) -> None:
    """G8: when another path removed the container first, this stop killed 0; the line says
    what happened to it instead of nothing (P5-06a-killr L1)."""
    result = _stop_with(monkeypatch, LabelKillReport(scope="instance", already_gone=("c1",),
                                                     duration_seconds=0.1))
    assert result.exit_code == 0, result.output
    assert "containers killed: 0" in result.output
    assert f"containers {ALREADY_GONE}: 1" in result.output
    assert "containers remaining: 0" in result.output


def test_stop_prints_zero_already_gone_beside_its_own_kills(project, monkeypatch) -> None:
    result = _stop_with(monkeypatch, LabelKillReport(scope="instance", killed=("c1", "c2"),
                                                     duration_seconds=0.1))
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    i = lines.index("containers killed: 2")
    assert lines[i + 1] == f"containers {ALREADY_GONE}: 0"
    assert lines[i + 2] == "containers remaining: 0"


# --- 3 and 4: doctor ------------------------------------------------------------------------------


def _wire_doctor(monkeypatch) -> None:
    fake(monkeypatch, "build_image", lambda settings: "sha256:image-under-test")
    fake(monkeypatch, "make_sandbox", lambda settings: ready_sandbox())
    fake(monkeypatch, "read_lifetime_total", lambda settings: "3.4")


def _forge(monkeypatch, project: Path, tmp_path: Path, kind: str) -> None:
    monkeypatch.setattr(cli, "load_settings", lambda: load(project, tmp_path).model_copy(
        update={"forge": ForgeSettings(kind=kind)}))


def _doctor_env(project: Path, extra: str = "") -> None:
    write_env(project, f"ANTHROPIC_API_KEY={placeholder()}\n{extra}")


def test_doctor_github_forge_without_memfd_create_is_a_failing_check(project, tmp_path,
                                                                     monkeypatch) -> None:
    _wire_doctor(monkeypatch)
    _doctor_env(project)
    _forge(monkeypatch, project, tmp_path, "github")
    monkeypatch.delattr(os, "memfd_create", raising=False)
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 3, result.output
    assert "os.memfd_create" in result.output and "missing from this Python build" in result.output
    assert "a CPython build with os.memfd_create (for example 3.12.14)" in result.output
    assert "doctor: blocked:" in result.output


def test_doctor_github_forge_with_a_refused_memfd_create_fails(project, tmp_path,
                                                               monkeypatch) -> None:
    _wire_doctor(monkeypatch)
    _doctor_env(project)
    _forge(monkeypatch, project, tmp_path, "github")

    def refused(name: str, flags: int = 0) -> int:
        raise PermissionError("seccomp")

    monkeypatch.setattr(os, "memfd_create", refused, raising=False)
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 3, result.output
    assert "refused by the system (PermissionError)" in result.output


@pytest.mark.skipif(not hasattr(os, "memfd_create"), reason="this Python lacks memfd_create")
def test_doctor_github_forge_with_memfd_create_passes(project, tmp_path, monkeypatch) -> None:
    _wire_doctor(monkeypatch)
    _doctor_env(project)
    _forge(monkeypatch, project, tmp_path, "github")
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 0, result.output
    assert "os.memfd_create (the GitHub push's token channel): available" in result.output


def test_doctor_local_forge_is_unaffected_by_memfd_create(project, tmp_path, monkeypatch) -> None:
    _wire_doctor(monkeypatch)
    _doctor_env(project)
    _forge(monkeypatch, project, tmp_path, "local")
    monkeypatch.delattr(os, "memfd_create", raising=False)
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 0, result.output
    assert "memfd" not in result.output


def test_doctor_warns_about_a_hand_set_token_below_32_random_bytes(project, monkeypatch) -> None:
    _wire_doctor(monkeypatch)
    token = secrets.token_urlsafe(24)  # 32 characters: accepted by the page, but weak
    _doctor_env(project, f"SENTINEL_DASHBOARD_TOKEN={token}\n")
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 0, result.output  # a warning, not a blocker (L258)
    assert "SENTINEL_DASHBOARD_TOKEN: warning: shorter than 43 characters" in result.output
    assert token not in result.output and "32 characters" not in result.output


def test_doctor_blocks_a_token_the_event_page_refuses(project, monkeypatch) -> None:
    _wire_doctor(monkeypatch)
    token = secrets.token_hex(5)  # 10 characters: `create_app` refuses under 16
    _doctor_env(project, f"SENTINEL_DASHBOARD_TOKEN={token}\n")
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 3, result.output
    assert "shorter than 16 characters; the event page will refuse it" in result.output
    assert token not in result.output


def test_doctor_is_quiet_about_a_generated_or_strong_token(project, monkeypatch) -> None:
    _wire_doctor(monkeypatch)
    _doctor_env(project)
    first = runner.invoke(cli.app, ["doctor"])  # generates both secrets
    assert first.exit_code == 0, first.output
    second = runner.invoke(cli.app, ["doctor"])  # reads the generated 43-character token
    assert second.exit_code == 0, second.output
    for result in (first, second):
        assert "warning" not in result.output and "event page will refuse" not in result.output


def test_kill_markers_helper_matches_the_marker_layout(tmp_path) -> None:
    """The tests' marker is the kill path's layout: `kill_markers` reads it back as global."""
    path = _marker(tmp_path)
    ((found, content),) = kill_markers(tmp_path)
    assert found == path and content is not None and content.scope is KillScope.GLOBAL


# --- P5-06br M1: the hint always names a step that can work ----------------------------------


def test_a_marker_with_an_engaged_record_says_rearm_first(project, monkeypatch) -> None:
    """A runner that died mid-kill after its SQLite record landed leaves a marker AND an engaged
    record. The start the old hint named is refused here, so the hint says rearm first."""
    settings = cli._settings()
    _marker(settings.data_dir)
    text = cli._kill_refusal(settings, FakeState(kill=engaged_kill()), startup_follows=True)
    assert text is not None
    hint = text.rsplit("; ", 2)[-2:]
    assert "run `sentinel rearm` (a dead runner's marker does not block it)" in text
    assert "then `sentinel rearm`" not in text, hint  # never "start, then rearm" here


def test_a_marker_with_a_stop_file_says_remove_the_file_first(project, monkeypatch) -> None:
    settings = cli._settings()
    _marker(settings.data_dir)
    settings.stop_file.write_text("")
    text = cli._kill_refusal(settings, FakeState(), startup_follows=True)
    assert text is not None and "remove the STOP file" in text
    assert text.index("remove the STOP file") < text.index("sentinel rearm")


def test_a_lone_marker_where_no_start_follows_still_says_start_first(project, monkeypatch) -> None:
    settings = cli._settings()
    _marker(settings.data_dir)
    text = cli._kill_refusal(settings, FakeState())
    assert text is not None and "start finishes a kill a dead process left (L-I15); then `sentinel rearm`" in text
