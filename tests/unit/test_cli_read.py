# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""`serve`, `status`, `trace show`, `trace verify`, `replay` and the exception hook (P2-10
acceptance i, j, k, l; 05 §5a TERM-01; REG T-10, T-21). Traces are built at runtime."""

from __future__ import annotations

import json
import secrets
from pathlib import Path
from types import SimpleNamespace

import pytest
from cli_testkit import (
    ULID,
    FakeState,
    engaged_kill,
    fake,
    make_missing,
    project,  # noqa: F401  (fixture)
)
from typer.testing import CliRunner

from sentinel import cli
from sentinel.domain.run import Run

runner = CliRunner()
TS = "2026-11-27T19:00:00.000Z"
HOSTILE = "\x1b[31mRED\x1b[0m [bold red]loud[/bold red] \x9b2J bell\x07 end"


def _event(seq: int, type_: str, summary: str, data: dict, **extra) -> dict:
    base = {
        "v": 1,
        "scope": "run",
        "run_id": ULID,
        "type": type_,
        "state": "REPRODUCING",
        "actor": "system",
        "summary": summary,
        "data": data,
        "seq": seq,
        "ts": TS,
        "prev_hash": "a" * 64,
        "hash": "b" * 64,
    }
    return base | extra


def _created() -> dict:
    return _event(
        1,
        "run.created",
        "run created",
        {
            "work_item_id": "01JDQ8Z5V3W6X7Y8Z9ABCDEFGJ",
            "profile": "default",
            "trigger_actor": "operator",
            "trigger_channel": "cli",
            "provenance": "live",
            "key_fingerprint": "c" * 16,
        },
        actor="operator",
        state="QUEUED",
    )


def _policy() -> dict:
    return _event(
        3,
        "policy.decision",
        "denied",
        {
            "decision": "DENY",
            "stage": "policy",
            "run_id": ULID,
            "state": "REPRODUCING",
            "requester": "model",
            "action": "repo_read",
            "rules": [
                {"rule_id": "POL-03", "outcome": "DENY", "detail": "secret-like glob"},
                {"rule_id": "POL-02", "outcome": "ALLOW"},
            ],
            "full_reason": "path matches a secret-like glob (full)",
            "short_reason": "POL-03: secret-like file",
            "model_supplied": ["path"],
            "counted": True,
            "code_derived_deny": False,
        },
        actor="policy",
    )


def _evidence_v6() -> dict:
    return _event(
        4,
        "evidence.recorded",
        "v6",
        {"evidence": {"run_id": ULID, "kind": "review_passed", "status": "not_built", "ts": TS}},
    )


def _trace(tmp_path: Path, *events: dict, raw: bytes = b"") -> Path:
    path = tmp_path / "trace.jsonl"
    path.write_bytes(b"".join(json.dumps(e).encode() + b"\n" for e in events) + raw)
    return path


def _wire_trace(monkeypatch, path: Path) -> list:
    seen: list = []

    def trace_path(settings, run_id):
        seen.append(run_id)
        return path

    fake(monkeypatch, "trace_path", trace_path)
    return seen


# --- serve --------------------------------------------------------------------------------------


def test_serve_only_calls_monitor_serve_and_prints_the_url(project, monkeypatch) -> None:
    calls: list = []
    fake(monkeypatch, "serve", lambda settings: calls.append(settings))
    # Since decisions L292 and L293 `serve` looks whether its port is free and creates the
    # page's login when `.env` has none. Here the port is free and the login exists, so the
    # address is all it prints, whatever listens on this host.
    monkeypatch.setattr(cli, "_port_free", lambda host, port: True)
    (project / ".env").write_text("SENTINEL_DASHBOARD_TOKEN=placeholder-login-token-0000000000000000\n")
    (project / ".env").chmod(0o600)
    result = runner.invoke(cli.app, ["serve"])
    assert result.exit_code == 0, result.output
    assert len(calls) == 1 and calls[0].project_root == project
    assert result.output.strip() == "http://127.0.0.1:8765/"


def test_serve_not_built(project, monkeypatch) -> None:
    make_missing(monkeypatch, "serve")
    result = runner.invoke(cli.app, ["serve"])
    assert result.exit_code == 6 and "http://" not in result.output


# --- status -------------------------------------------------------------------------------------


def _run(**extra) -> Run:
    base = {
        "id": ULID,
        "work_item_id": "01JDQ8Z5V3W6X7Y8Z9ABCDEFGJ",
        "repo_id": "roombook-s01",
        "profile": "default",
        "state": "FIXING",
        "attempts": {"reproduce_used": 1, "reproduce_max": 2, "fix_used": 0, "fix_max": 3},
        "limits": {
            "max_steps": 10,
            "max_tool_calls": 10,
            "max_tokens": 1000,
            "max_usd": "2",
            "max_wall_seconds": 600,
        },
        "usage": {"usd_settled": "0.42"},
        "models": {"fixer": "claude-sonnet-5-5"},
        "sandbox_level": "docker",
        "created_at": TS,
        "updated_at": TS,
        "scripted": False,
    }
    return Run.model_validate(base | extra)


def _wire_status(monkeypatch, state: FakeState, runs: tuple = ()) -> None:
    reader = SimpleNamespace(
        list_runs=lambda: runs, read_run=lambda rid: next((r for r in runs if r.id == rid), None)
    )
    fake(monkeypatch, "open_state_store", lambda settings: state)
    fake(monkeypatch, "open_trace_reader", lambda settings: reader)


def test_status_lists_runs_kill_state_and_spend(project, monkeypatch) -> None:
    state = FakeState(spend=__import__("decimal").Decimal("3.5"))
    _wire_status(monkeypatch, state, (_run(),))
    result = runner.invoke(cli.app, ["status"])
    assert result.exit_code == 0, result.output
    assert f"{ULID} FIXING" in result.output
    assert "kill flag: never set" in result.output
    assert "STOP file: absent" in result.output
    assert "budget stop: none" in result.output
    assert "spend: $3.50 of $40.00" in result.output
    assert "$0.42" in result.output


def test_status_one_run_and_unknown_run(project, monkeypatch) -> None:
    _wire_status(monkeypatch, FakeState(), (_run(),))
    shown = runner.invoke(cli.app, ["status", ULID])
    assert shown.exit_code == 0 and "profile: default" in shown.output
    other = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGK"
    assert runner.invoke(cli.app, ["status", other]).exit_code == 2
    assert runner.invoke(cli.app, ["status", "not-an-id"]).exit_code == 2


def test_status_shows_hostile_text_literally_with_controls_stripped(project, monkeypatch) -> None:
    state = FakeState(kill=engaged_kill(HOSTILE))
    _wire_status(monkeypatch, state)
    (project / ".sentinel").mkdir()
    (project / ".sentinel" / "STOP").write_text("")
    result = runner.invoke(cli.app, ["status"])
    assert "\x1b" not in result.output and "\x9b" not in result.output
    assert "\x07" not in result.output
    assert "[bold red]loud[/bold red]" in result.output
    assert "STOP file: present" in result.output


def test_status_unreadable_state_is_shown_as_engaged(project, monkeypatch) -> None:
    _wire_status(monkeypatch, FakeState(raise_on_read=True))
    result = runner.invoke(cli.app, ["status"])
    assert "UNREADABLE" in result.output and "treat as engaged" in result.output


# --- trace show ---------------------------------------------------------------------------------


def test_trace_show_prints_the_full_policy_decision_and_v6(project, tmp_path, monkeypatch) -> None:
    path = _trace(tmp_path, _created(), _policy(), _evidence_v6())
    seen = _wire_trace(monkeypatch, path)
    result = runner.invoke(cli.app, ["trace", "show", ULID])
    assert result.exit_code == 0, result.output
    assert seen == [ULID]
    for expected in (
        "decision: DENY",
        "POL-03 DENY - secret-like glob",
        "POL-02 ALLOW",
        "short_reason: POL-03: secret-like file",
        "full_reason: path matches a secret-like glob (full)",
        "review_passed: not_built",
        "does not check the chain",
    ):
        assert expected in result.output


def test_trace_show_flags_a_malformed_line_and_does_not_skip_it(
    project, tmp_path, monkeypatch
) -> None:
    bad = _created() | {"type": "no.such.type"}
    path = _trace(tmp_path, _created(), raw=b"{not json\n" + json.dumps(bad).encode() + b"\n")
    _wire_trace(monkeypatch, path)
    result = runner.invoke(cli.app, ["trace", "show", ULID])
    assert result.exit_code == 7
    assert "line 2: MALFORMED" in result.output and "line 3: MALFORMED" in result.output
    assert "2 malformed" in result.output


def test_trace_show_oversize_line_is_flagged(project, tmp_path, monkeypatch) -> None:
    settings = cli._settings()
    path = _trace(tmp_path, raw=b"x" * (settings.trace.max_line_bytes + 10) + b"\n")
    _wire_trace(monkeypatch, path)
    result = runner.invoke(cli.app, ["trace", "show", ULID])
    assert result.exit_code == 7 and "over the" in result.output


def test_trace_show_is_terminal_safe(project, tmp_path, monkeypatch) -> None:
    hostile = _event(2, "heartbeat", HOSTILE, {"note": HOSTILE, "n": {"deep": HOSTILE}})
    path = _trace(tmp_path, _created(), hostile)
    _wire_trace(monkeypatch, path)
    result = runner.invoke(cli.app, ["trace", "show", ULID])
    assert result.exit_code == 0, result.output
    for control in ("\x1b", "\x9b", "\x07"):
        assert control not in result.output
    assert "[bold red]loud[/bold red]" in result.output
    assert "RED" in result.output


def test_trace_show_system_and_argument_rules(project, tmp_path, monkeypatch) -> None:
    system = _event(
        1,
        "kill.rearmed",
        "rearmed",
        {"scope": "kill", "rearmed_by": "cli"},
        scope="system",
        run_id=None,
        state=None,
        actor="operator",
    )
    seen = _wire_trace(monkeypatch, _trace(tmp_path, system))
    assert runner.invoke(cli.app, ["trace", "show", "--system"]).exit_code == 0
    assert seen == [None]
    assert runner.invoke(cli.app, ["trace", "show"]).exit_code == 2
    assert runner.invoke(cli.app, ["trace", "show", ULID, "--system"]).exit_code == 2
    assert runner.invoke(cli.app, ["trace", "show", "bad"]).exit_code == 2


def test_trace_show_missing_file_and_symlink(project, tmp_path, monkeypatch) -> None:
    _wire_trace(monkeypatch, tmp_path / "absent.jsonl")
    assert runner.invoke(cli.app, ["trace", "show", ULID]).exit_code == 2
    real = _trace(tmp_path, _created())
    link = tmp_path / "link.jsonl"
    link.symlink_to(real)
    _wire_trace(monkeypatch, link)
    assert runner.invoke(cli.app, ["trace", "show", ULID]).exit_code == 3


# --- trace verify and replay: thin calls --------------------------------------------------------


def test_verify_is_a_thin_call_and_returns_its_code(project, monkeypatch) -> None:
    calls: list = []

    def verify(settings, run_id, *, system, no_key=False):
        calls.append((run_id, system, no_key))
        return 1

    fake(monkeypatch, "verify_trace", verify)
    assert runner.invoke(cli.app, ["trace", "verify", ULID]).exit_code == 1
    assert runner.invoke(cli.app, ["trace", "verify", "--system"]).exit_code == 1
    assert runner.invoke(cli.app, ["trace", "verify", ULID, "--no-key"]).exit_code == 1
    assert calls == [(ULID, False, False), (None, True, False), (ULID, False, True)]


def test_replay_is_a_thin_call(project, tmp_path, monkeypatch) -> None:
    calls: list = []
    fake(monkeypatch, "replay_trace", lambda path, settings: calls.append(path) or 0)
    assert runner.invoke(cli.app, ["replay", str(tmp_path / "t.jsonl")]).exit_code == 0
    assert calls == [tmp_path / "t.jsonl"]


@pytest.mark.parametrize(
    ("args", "seam"),
    [(["trace", "verify", ULID], "verify_trace"), (["replay", "x.jsonl"], "replay_trace")],
)
def test_verify_and_replay_exit_not_built(project, monkeypatch, args, seam) -> None:
    make_missing(monkeypatch, seam)
    result = runner.invoke(cli.app, args)
    assert result.exit_code == 6 and "not built yet" in result.output


# --- exception hook (T-10) ----------------------------------------------------------------------


def _boom_command(secret: str):
    @cli.guarded
    def command() -> None:
        raise RuntimeError(f"failed with {secret}")

    return command


def test_exception_without_a_redactor_withholds_details(project, monkeypatch, capsys) -> None:
    secret = "s-" + secrets.token_hex(16)
    make_missing(monkeypatch, "redact_text")
    cli._settings()
    with pytest.raises(cli.typer.Exit) as caught:
        _boom_command(secret)()
    err = capsys.readouterr().err
    assert caught.value.exit_code == 5
    assert secret not in err and "RuntimeError" in err and "details withheld" in err


def test_exception_traceback_goes_through_the_redactor(project, monkeypatch, capsys) -> None:
    secret = "s-" + secrets.token_hex(16)
    fake(monkeypatch, "redact_text", lambda settings, text: text.replace(secret, "[REDACTED]"))
    cli._settings()
    with pytest.raises(cli.typer.Exit):
        _boom_command(secret)()
    err = capsys.readouterr().err
    assert secret not in err and "[REDACTED]" in err


def test_a_failing_redactor_falls_back_to_withheld(project, monkeypatch, capsys) -> None:
    secret = "s-" + secrets.token_hex(16)

    def broken(settings, text):
        raise ValueError("redactor down")

    fake(monkeypatch, "redact_text", broken)
    cli._settings()
    with pytest.raises(cli.typer.Exit):
        _boom_command(secret)()
    err = capsys.readouterr().err
    assert secret not in err and "details withheld" in err


def test_no_command_prints_settings_or_environment(project, monkeypatch) -> None:
    from cli_testkit import write_env

    key = "k-" + secrets.token_hex(16)
    write_env(project, f"ANTHROPIC_API_KEY={key}\n")
    _wire_status(monkeypatch, FakeState(), (_run(),))
    for args in (["status"], ["trace", "show", "--system"]):
        assert key not in runner.invoke(cli.app, args).output
