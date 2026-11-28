# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""`stop`, `rearm`, `rearm --budget` (P2-10 acceptance g, h, h2; 13 §2 L29, L46, L61; 14 L87).
K07 itself is proven in P2-16 and P2-11; here only the call shape against fakes."""

from __future__ import annotations

import pytest
from cli_testkit import (
    FakeSink,
    FakeState,
    engaged_budget,
    engaged_kill,
    fake,
    make_missing,
    ok_stop_report,
    project,  # noqa: F401  (fixture)
)
from typer.testing import CliRunner

from sentinel import cli
from sentinel.domain.common import Actor
from sentinel.domain.events import EventScope, EventType, KillRearmedData
from sentinel.domain.sandbox import ContainerScope, LabelKillReport
from sentinel.domain.seams import StopReport

runner = CliRunner()


# --- stop ---------------------------------------------------------------------------------------


class StopSpy:
    def __init__(self, report: StopReport | None = None, fail: bool = False) -> None:
        self.calls: list[tuple] = []
        self.report = report or ok_stop_report()
        self.fail = fail

    def __call__(self, reason, actor, scope=ContainerScope.INSTANCE, *, settings):
        self.calls.append((reason, actor, scope, settings))
        if self.fail:
            raise RuntimeError("stop failed")
        return self.report


def test_stop_calls_stop_request_with_instance_scope(project, monkeypatch) -> None:
    spy = StopSpy()
    fake(monkeypatch, "stop_request", spy)
    result = runner.invoke(cli.app, ["stop", "--reason", "enough"])
    assert result.exit_code == 0, result.output
    ((reason, actor, scope, settings),) = spy.calls
    assert (reason, actor, scope) == ("enough", Actor.OPERATOR, ContainerScope.INSTANCE)
    assert settings.project_root == project


def test_stop_all_instances_scope(project, monkeypatch) -> None:
    spy = StopSpy()
    fake(monkeypatch, "stop_request", spy)
    assert runner.invoke(cli.app, ["stop", "--all-instances"]).exit_code == 0
    assert spy.calls[0][2] is ContainerScope.ALL_INSTANCES


def test_a_run_argument_is_a_run_stop_never_the_global_stop(project, monkeypatch) -> None:
    """P4-INT E: `stop <run>` goes through `request_kill` (P4-02); the global stop is not
    called (the per-run tests are in `test_cli_p4int.py`)."""
    spy = StopSpy()
    fake(monkeypatch, "stop_request", spy)
    calls: list = []
    fake(monkeypatch, "request_kill",
         lambda *args, **kwargs: calls.append(args) or type("R", (), {"request_id": "r"})())
    result = runner.invoke(cli.app, ["stop", "01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"])
    assert result.exit_code == 0, result.output
    assert spy.calls == [] and len(calls) == 1


def test_stop_reason_is_capped_and_stripped(project, monkeypatch) -> None:
    spy = StopSpy()
    fake(monkeypatch, "stop_request", spy)
    runner.invoke(cli.app, ["stop", "--reason", "a\x1b[31m" + "b" * 500])
    sent = spy.calls[0][0]
    assert "\x1b" not in sent and len(sent) < 260


def test_failing_stop_request_is_nonzero(project, monkeypatch) -> None:
    fake(monkeypatch, "stop_request", StopSpy(fail=True))
    result = runner.invoke(cli.app, ["stop"])
    assert result.exit_code == 5 and "internal error" in result.output


def test_incomplete_stop_is_nonzero(project, monkeypatch) -> None:
    report = ok_stop_report().model_copy(
        update={
            "containers": LabelKillReport(
                scope="instance", remaining=("c9",), duration_seconds=0.1
            ),
            "errors": ("docker timeout",),
        }
    )
    fake(monkeypatch, "stop_request", StopSpy(report))
    result = runner.invoke(cli.app, ["stop"])
    assert result.exit_code == 5 and "docker timeout" in result.output


def test_missing_stop_request_never_succeeds_silently(project, monkeypatch) -> None:
    make_missing(monkeypatch, "stop_request")
    result = runner.invoke(cli.app, ["stop"])
    assert result.exit_code == 6 and "not built yet" in result.output


# --- rearm --------------------------------------------------------------------------------------


def _rearm(settings, *, budget=False, interactive=True, answer="REARM"):
    prompts: list[str] = []

    def read_line(prompt: str) -> str:
        prompts.append(prompt)
        return answer

    code = cli.do_rearm(settings, budget=budget, interactive=interactive, read_line=read_line)
    return code, prompts


def _wire(monkeypatch, state: FakeState, sink: FakeSink | None = None) -> FakeSink:
    sink = sink or FakeSink()
    fake(monkeypatch, "open_state_store", lambda settings: state)
    fake(monkeypatch, "make_event_sink", lambda settings: sink)
    return sink


def test_rearm_clears_flag_and_writes_the_event(project, monkeypatch) -> None:
    state = FakeState(kill=engaged_kill())
    sink = _wire(monkeypatch, state)
    code, prompts = _rearm(cli._settings())
    assert code is cli.Exit.OK and prompts == ["Type REARM to confirm: "]
    assert state.kill is not None and not state.kill.engaged
    assert state.kill.rearmed_by.value == "cli"
    (draft,) = sink.drafts
    assert draft.type is EventType.KILL_REARMED and draft.scope is EventScope.SYSTEM
    assert draft.actor is Actor.OPERATOR and draft.run_id is None
    payload = KillRearmedData.model_validate(draft.data)
    assert (payload.scope, payload.rearmed_by) == ("kill", "cli")


def test_rearm_changes_nothing_while_a_stop_file_exists(project, monkeypatch) -> None:
    state = FakeState(kill=engaged_kill())
    sink = _wire(monkeypatch, state)
    (project / ".sentinel").mkdir()
    (project / ".sentinel" / "STOP").write_text("")
    code, prompts = _rearm(cli._settings())
    assert code is cli.Exit.REFUSED and prompts == []
    assert state.kill.engaged and state.calls == [] and sink.drafts == []


def test_stop_file_appearing_during_confirmation_blocks(project, monkeypatch) -> None:
    state = FakeState(kill=engaged_kill())
    sink = _wire(monkeypatch, state)
    settings = cli._settings()

    def slow(prompt: str) -> str:
        settings.data_dir.mkdir(exist_ok=True)
        settings.stop_file.write_text("")
        return "REARM"

    code = cli.do_rearm(settings, budget=False, interactive=True, read_line=slow)
    assert code is cli.Exit.REFUSED and state.kill.engaged and sink.drafts == []


@pytest.mark.parametrize("budget", [False, True])
def test_non_interactive_changes_nothing(project, monkeypatch, budget) -> None:
    state = FakeState(kill=engaged_kill(), budget=engaged_budget())
    sink = _wire(monkeypatch, state)
    code, prompts = _rearm(cli._settings(), budget=budget, interactive=False)
    assert code is cli.Exit.REFUSED and prompts == []
    assert state.calls == [] and sink.drafts == []
    assert state.kill.engaged and state.budget.engaged


@pytest.mark.parametrize("budget", [[], ["--budget"]])
def test_command_with_stdin_not_a_terminal_changes_nothing(project, monkeypatch, budget) -> None:
    state = FakeState(kill=engaged_kill(), budget=engaged_budget())
    sink = _wire(monkeypatch, state)
    result = runner.invoke(cli.app, ["rearm", *budget], input="REARM\nREARM BUDGET\n")
    assert result.exit_code == 3
    assert state.calls == [] and sink.drafts == []


def test_no_option_skips_the_confirmation(project, monkeypatch) -> None:
    _wire(monkeypatch, FakeState(kill=engaged_kill()))
    for option in ("--yes", "-y", "--force", "--no-confirm"):
        assert runner.invoke(cli.app, ["rearm", option]).exit_code == 2


@pytest.mark.parametrize("answer", ["", "rearm", "yes", "REARM BUDGET", "REARM "[:-1] + "x"])
def test_wrong_confirmation_changes_nothing(project, monkeypatch, answer) -> None:
    state = FakeState(kill=engaged_kill())
    sink = _wire(monkeypatch, state)
    code, _ = _rearm(cli._settings(), answer=answer)
    assert code is cli.Exit.REFUSED and state.kill.engaged and sink.drafts == []


def test_eof_at_the_prompt_changes_nothing(project, monkeypatch) -> None:
    state = FakeState(kill=engaged_kill())
    _wire(monkeypatch, state)

    def eof(prompt: str) -> str:
        raise EOFError

    code = cli.do_rearm(cli._settings(), budget=False, interactive=True, read_line=eof)
    assert code is cli.Exit.REFUSED and state.kill.engaged


def test_rearm_budget_clears_only_the_budget_stop(project, monkeypatch) -> None:
    state = FakeState(kill=engaged_kill(), budget=engaged_budget())
    sink = _wire(monkeypatch, state)
    code, prompts = _rearm(cli._settings(), budget=True, answer="REARM BUDGET")
    assert code is cli.Exit.OK and prompts == ["Type REARM BUDGET to confirm: "]
    assert not state.budget.engaged and state.budget.cleared_by.value == "cli"
    assert state.kill.engaged  # untouched
    assert state.calls == ["clear_budget_stop"]
    payload = KillRearmedData.model_validate(sink.drafts[0].data)
    assert (payload.scope, payload.rearmed_by) == ("budget", "cli")
    assert sink.drafts[0].actor is Actor.OPERATOR


def test_rearm_budget_ignores_a_stop_file_but_never_resets_spend(project, monkeypatch) -> None:
    state = FakeState(budget=engaged_budget(), spend=__import__("decimal").Decimal("39.5"))
    _wire(monkeypatch, state)
    (project / ".sentinel").mkdir()
    (project / ".sentinel" / "STOP").write_text("")
    code, _ = _rearm(cli._settings(), budget=True, answer="REARM BUDGET")
    assert code is cli.Exit.OK
    assert state.spend == __import__("decimal").Decimal("39.5")


def test_nothing_to_rearm(project, monkeypatch) -> None:
    state = FakeState()
    sink = _wire(monkeypatch, state)
    code, prompts = _rearm(cli._settings())
    assert code is cli.Exit.OK and prompts == [] and sink.drafts == []


def test_unreadable_state_refuses(project, monkeypatch) -> None:
    state = FakeState(raise_on_read=True)
    _wire(monkeypatch, state)
    code, _ = _rearm(cli._settings())
    assert code is cli.Exit.REFUSED


def test_lost_race_with_a_newer_stop_refuses(project, monkeypatch) -> None:
    state = FakeState(kill=engaged_kill())
    sink = _wire(monkeypatch, state)
    settings = cli._settings()

    def race(prompt: str) -> str:
        # A newer `stop` engaged the record while the operator was typing.
        state.kill = state.kill.model_copy(
            update={"engaged_at": state.kill.engaged_at.replace(minute=59)}
        )
        return "REARM"

    code = cli.do_rearm(settings, budget=False, interactive=True, read_line=race)
    assert code is cli.Exit.REFUSED and state.kill.engaged and sink.drafts == []


def test_event_not_persisted_is_reported_nonzero(project, monkeypatch) -> None:
    state = FakeState(kill=engaged_kill())
    _wire(monkeypatch, state, FakeSink(persisted=False))
    code, _ = _rearm(cli._settings())
    assert code is cli.Exit.INTERNAL


def test_missing_event_sink_changes_nothing(project, monkeypatch) -> None:
    state = FakeState(kill=engaged_kill())
    fake(monkeypatch, "open_state_store", lambda settings: state)
    make_missing(monkeypatch, "make_event_sink")
    with pytest.raises(cli.NotBuilt):
        _rearm(cli._settings())
    assert state.kill.engaged and state.calls == []


def test_the_unbuilt_wiring_factory_exits_not_built(project, monkeypatch) -> None:
    """With the lead's factory unfinished, a command stops with a message (14 L142)."""
    from sentinel.wiring import NotBuiltError

    @cli.guarded
    def command() -> None:
        raise NotBuiltError("event sink not built yet: needs P2-03 and P2-06c")

    with pytest.raises(cli.typer.Exit) as caught:
        command()
    assert caught.value.exit_code == 6
