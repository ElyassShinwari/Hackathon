# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""P4-INT item E: the CLI wrappers of Phase 4 (16 L-I17; P4-02 call sites 5 and 10; P4-04).

- `stop <run>` calls `request_kill(scope run, channel cli, actor operator)`; an unknown run is
  refused with nothing written (P4-02r M2), a malformed one is a usage error.
- `rearm` asks `rearm_blockers` before and after the typed confirmation (L29, L-I15, L-I55).
- `trace show --blobs --type --state --questions` (renderer v2), `trace check`, `replay --no-key`.

Offline: temporary projects, fakes of the seams, no Docker, no live call. The host-level STOP
file is only ever written inside the test's own temporary XDG cache directory."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest
from cli_testkit import (
    ULID,
    FakeSink,
    FakeState,
    engaged_budget,
    engaged_kill,
    fake,
    project,  # noqa: F401  (fixture)
)
from typer.testing import CliRunner

from sentinel import cli
from sentinel.audit.blobs import write_blob
from sentinel.audit.check import Finding
from sentinel.domain.common import Actor
from sentinel.domain.run import KillChannel, KillScope
from sentinel.killswitch.channels import KillReceipt, KillRequestFailed
from sentinel.killswitch.reconciler import kill_markers_dir
from sentinel.killswitch.runner_lock import acquire_runner_lock
from sentinel.killswitch.stop_request import RUN_STOP_DIR_NAME, host_stop_file
from sentinel.storage.layout import StorageLayout

runner = CliRunner()
TS = "2026-11-27T19:00:00.000Z"


# --- stop <run> ---------------------------------------------------------------------------------


class KillSpy:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[tuple] = []
        self.error = error

    def __call__(self, scope, run_id, channel, actor, received_at, *, reason, settings):
        self.calls.append((scope, run_id, channel, actor, received_at, reason, settings))
        if self.error is not None:
            raise self.error
        return KillReceipt("01JDQ8Z5V3W6X7Y8Z9ABCDEFGK", received_at, scope, run_id, channel,
                           False)


def test_stop_run_calls_request_kill_for_that_run_only(project, monkeypatch) -> None:
    spy = KillSpy()
    fake(monkeypatch, "request_kill", spy)
    fake(monkeypatch, "stop_request", lambda *a, **k: pytest.fail("the global stop ran"))
    result = runner.invoke(cli.app, ["stop", ULID, "--reason", "wrong fix \x1b[31m" + "x" * 300])
    assert result.exit_code == 0, result.output
    ((scope, run_id, channel, actor, received_at, reason, settings),) = spy.calls
    assert (scope, run_id, channel, actor) == (
        KillScope.RUN, ULID, KillChannel.CLI, Actor.OPERATOR)
    assert isinstance(received_at, datetime) and received_at.tzinfo is not None
    assert "\x1b" not in reason and len(reason) < 260  # capped and stripped, as `stop` (L64)
    assert settings.project_root == project
    assert "01JDQ8Z5V3W6X7Y8Z9ABCDEFGK" in result.output and ULID in result.output


@pytest.mark.parametrize("args", [["stop", "not-a-run"], ["stop", "../escape"],
                                  ["stop", ULID, "--all-instances"]])
def test_stop_run_usage_errors_call_nothing(project, monkeypatch, args) -> None:
    spy = KillSpy()
    fake(monkeypatch, "request_kill", spy)
    result = runner.invoke(cli.app, args)
    assert result.exit_code == 2 and spy.calls == []


@pytest.mark.parametrize("why", [
    "not in this data directory's run index; nothing was written",  # no live kill switch
    "not registered here and not in this data directory's index",  # a live one
])
def test_an_unknown_run_is_refused_with_its_reason(project, monkeypatch, why) -> None:
    fake(monkeypatch, "request_kill", KillSpy(KillRequestFailed(f"unknown run {ULID}: {why}")))
    result = runner.invoke(cli.app, ["stop", ULID])
    assert result.exit_code == 3 and "unknown run" in result.output


@pytest.mark.parametrize("message", [
    "the kill request failed: not persisted. Took effect: nothing",
    f"unknown run {ULID}: the run index could not be read; the request was persisted",
])
def test_a_run_stop_that_may_have_acted_is_an_internal_error(project, monkeypatch,
                                                             message) -> None:
    fake(monkeypatch, "request_kill", KillSpy(KillRequestFailed(message)))
    result = runner.invoke(cli.app, ["stop", ULID])
    assert result.exit_code == 5 and message[:20] in result.output


def test_a_falsy_receipt_fails_closed(project, monkeypatch) -> None:
    fake(monkeypatch, "request_kill", lambda *a, **k: None)
    assert runner.invoke(cli.app, ["stop", ULID]).exit_code == 5


def test_the_real_request_kill_refuses_an_unknown_run_and_writes_nothing(
    project, monkeypatch
) -> None:
    """The production seam on a temporary data directory: the run index does not know the
    run, so `request_kill` raises before any write (P4-02r M2); no Docker call is reached."""
    import sentinel.killswitch.thread as thread

    monkeypatch.setattr(thread, "_ARMED", None)  # as in a `stop` process: no live kill switch
    result = runner.invoke(cli.app, ["stop", ULID, "--reason", "typo"])
    assert result.exit_code == 3, result.output
    assert "unknown run" in result.output
    settings = cli._settings()
    assert not (settings.data_dir / RUN_STOP_DIR_NAME / ULID).exists()
    assert not settings.stop_file.exists()


# --- rearm: rearm_blockers before and after the confirmation -------------------------------------


def _wire(monkeypatch, state: FakeState) -> FakeSink:
    sink = FakeSink()
    fake(monkeypatch, "open_state_store", lambda settings: state)
    fake(monkeypatch, "make_event_sink", lambda settings: sink)
    return sink


def _host_stop(settings) -> Path:
    path = host_stop_file(settings.host_cache_dir)
    assert str(path).startswith(str(settings.project_root.parent))  # the test's own tree
    return path


def test_the_host_level_stop_file_blocks_before_the_confirmation(project, monkeypatch) -> None:
    state = FakeState(kill=engaged_kill())
    sink = _wire(monkeypatch, state)
    settings = cli._settings()
    path = _host_stop(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    prompts: list[str] = []
    code = cli.do_rearm(settings, budget=False, interactive=True,
                        read_line=lambda p: prompts.append(p) or "REARM")
    assert code is cli.Exit.REFUSED and prompts == []
    assert state.kill.engaged and state.calls == [] and sink.drafts == []


def test_a_host_level_stop_during_the_confirmation_blocks(project, monkeypatch) -> None:
    state = FakeState(kill=engaged_kill())
    sink = _wire(monkeypatch, state)
    settings = cli._settings()

    def stop_meanwhile(prompt: str) -> str:
        path = _host_stop(settings)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
        return "REARM"

    code = cli.do_rearm(settings, budget=False, interactive=True, read_line=stop_meanwhile)
    assert code is cli.Exit.REFUSED and state.kill.engaged and sink.drafts == []


def test_a_kill_in_progress_in_a_live_runner_blocks(project, monkeypatch) -> None:
    state = FakeState(kill=engaged_kill())
    sink = _wire(monkeypatch, state)
    settings = cli._settings()
    markers = kill_markers_dir(settings.data_dir)
    markers.mkdir(parents=True)
    (markers / "1-abcdef").write_text("{}")
    lock = acquire_runner_lock(settings.data_dir)  # this process is the live runner
    try:
        code = cli.do_rearm(settings, budget=False, interactive=True, read_line=lambda p: "REARM")
    finally:
        lock.release()
    assert code is cli.Exit.REFUSED and state.kill.engaged and sink.drafts == []


def test_a_dead_runners_marker_does_not_block(project, monkeypatch) -> None:
    """L-I15: with no live runner the next startup finishes that kill; rearm goes on."""
    state = FakeState(kill=engaged_kill())
    sink = _wire(monkeypatch, state)
    settings = cli._settings()
    markers = kill_markers_dir(settings.data_dir)
    markers.mkdir(parents=True)
    (markers / "1-abcdef").write_text("{}")
    code = cli.do_rearm(settings, budget=False, interactive=True, read_line=lambda p: "REARM")
    assert code is cli.Exit.OK and not state.kill.engaged and len(sink.drafts) == 1


def test_a_failing_blocker_check_fails_closed(project, monkeypatch) -> None:
    import sentinel.killswitch.stop_request as stop_request

    def broken(**kwargs):
        raise OSError("unreadable")

    monkeypatch.setattr(stop_request, "rearm_blockers", broken)
    state = FakeState(kill=engaged_kill())
    sink = _wire(monkeypatch, state)
    code = cli.do_rearm(cli._settings(), budget=False, interactive=True,
                        read_line=lambda p: "REARM")
    assert code is cli.Exit.REFUSED and state.kill.engaged and sink.drafts == []


def test_rearm_budget_is_separate_from_the_kill_blockers(project, monkeypatch) -> None:
    state = FakeState(budget=engaged_budget())
    _wire(monkeypatch, state)
    settings = cli._settings()
    path = _host_stop(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    code = cli.do_rearm(settings, budget=True, interactive=True,
                        read_line=lambda p: "REARM BUDGET")
    assert code is cli.Exit.OK and not state.budget.engaged


# --- trace show v2, trace check, replay --no-key -----------------------------------------------


def _event(seq: int, type_: str, state: str, data: dict, **extra) -> dict:
    base = {"v": 1, "scope": "run", "run_id": ULID, "type": type_, "state": state,
            "actor": "system", "summary": f"{type_} {seq}", "data": data, "seq": seq,
            "ts": TS, "prev_hash": "a" * 64, "hash": "b" * 64}
    return base | extra


def _created() -> dict:
    return _event(1, "run.created", "QUEUED", {
        "work_item_id": "01JDQ8Z5V3W6X7Y8Z9ABCDEFGJ", "profile": "default",
        "trigger_actor": "operator", "trigger_channel": "cli", "provenance": "scripted",
        "key_fingerprint": "c" * 16}, actor="operator")


def _transition(seq: int) -> dict:
    return _event(seq, "state.transition", "QUEUED",
                  {"from_state": "QUEUED", "to_state": "TRIAGING", "guard": "docker healthy"})


def _trace(tmp_path: Path, *events: dict, raw: bytes = b"") -> Path:
    path = tmp_path / "trace.jsonl"
    path.write_bytes(b"".join(json.dumps(e).encode() + b"\n" for e in events) + raw)
    return path


def _wire_trace(monkeypatch, path: Path) -> None:
    fake(monkeypatch, "trace_path", lambda settings, run_id: path)


def test_trace_show_filters_by_type_and_state(project, tmp_path, monkeypatch) -> None:
    llm = _event(3, "llm.attempt", "TRIAGING", {
        "role": "triage", "model": "m", "attempt": 1, "fallback": False, "outcome": "ok",
        "usd": "0.01", "settled_at_reservation": False, "provenance": "scripted"})
    _wire_trace(monkeypatch, _trace(tmp_path, _created(), _transition(2), llm))
    by_type = runner.invoke(cli.app, ["trace", "show", ULID, "--type", "state."])
    assert by_type.exit_code == 0, by_type.output
    assert "state.transition" in by_type.output and "llm.attempt" not in by_type.output
    assert "filtered: 1 event(s) shown" in by_type.output
    by_state = runner.invoke(cli.app, ["trace", "show", ULID, "--state", "triaging"])
    assert by_state.exit_code == 0 and "llm.attempt" in by_state.output
    assert "state.transition" not in by_state.output


@pytest.mark.parametrize("args", [["--type", "nope."], ["--state", "SLEEPING"]])
def test_trace_show_refuses_an_unknown_filter(project, tmp_path, monkeypatch, args) -> None:
    _wire_trace(monkeypatch, _trace(tmp_path, _created()))
    assert runner.invoke(cli.app, ["trace", "show", ULID, *args]).exit_code == 2


def test_trace_show_tags_the_four_questions(project, tmp_path, monkeypatch) -> None:
    _wire_trace(monkeypatch, _trace(tmp_path, _created(), _transition(2)))
    result = runner.invoke(cli.app, ["trace", "show", ULID, "--questions"])
    assert result.exit_code == 0 and "<decided>" in result.output


def test_trace_show_blobs_dereferences_by_hash(project, tmp_path, monkeypatch) -> None:
    settings = cli._settings()
    sha = write_blob(StorageLayout(settings.data_dir), b"the model said: \x1b[31mhello")
    plan = _event(2, "plan.updated", "REPRODUCING",
                  {"role": "reproducer", "attempt": 1, "turn": 1, "chars": 5, "text_blob": sha,
                   "output_blob": sha})
    _wire_trace(monkeypatch, _trace(tmp_path, _created(), plan))
    plain = runner.invoke(cli.app, ["trace", "show", ULID])
    assert "the model said" not in plain.output
    shown = runner.invoke(cli.app, ["trace", "show", ULID, "--blobs"])
    assert shown.exit_code == 0, shown.output
    assert "the model said" in shown.output and "\x1b" not in shown.output


def test_trace_show_still_exits_on_a_malformed_line_with_filters(
    project, tmp_path, monkeypatch
) -> None:
    _wire_trace(monkeypatch, _trace(tmp_path, _created(), raw=b"{not json\n"))
    result = runner.invoke(cli.app, ["trace", "show", ULID, "--type", "state."])
    assert result.exit_code == 7 and "1 malformed" in result.output


def test_trace_check_prints_every_finding_and_exits_on_a_fail(project, tmp_path,
                                                             monkeypatch) -> None:
    import sentinel.audit.check as check

    _wire_trace(monkeypatch, _trace(tmp_path, _created()))
    seen: list = []

    def findings(path, layout, *, max_file_bytes, max_line_bytes):
        seen.append((path, layout.data_dir))
        return [Finding("WARN", 2, "llm.request: no input_blob"),
                Finding("FAIL", None, "torn last line at byte offset 99 \x1b[31m")]

    monkeypatch.setattr(check, "check_trace", findings)
    result = runner.invoke(cli.app, ["trace", "check", ULID])
    assert result.exit_code == 7, result.output
    assert "WARN seq 2: llm.request: no input_blob" in result.output
    assert "FAIL: torn last line at byte offset 99" in result.output
    assert "\x1b" not in result.output and "1 FAIL, 1 WARN, 0 INFO" in result.output
    assert seen[0][1] == cli._settings().data_dir


def test_trace_check_without_a_fail_exits_zero(project, tmp_path, monkeypatch) -> None:
    import sentinel.audit.check as check

    _wire_trace(monkeypatch, _trace(tmp_path, _created()))
    monkeypatch.setattr(check, "check_trace",
                        lambda *a, **k: [Finding("INFO", 3, "heartbeat gap of 130 s")])
    result = runner.invoke(cli.app, ["trace", "check", ULID])
    assert result.exit_code == 0 and "0 FAIL, 0 WARN, 1 INFO" in result.output


def test_trace_check_an_unknown_level_counts_as_a_fail(project, tmp_path, monkeypatch) -> None:
    import sentinel.audit.check as check

    _wire_trace(monkeypatch, _trace(tmp_path, _created()))
    monkeypatch.setattr(check, "check_trace", lambda *a, **k: [Finding("ODD", None, "x")])
    assert runner.invoke(cli.app, ["trace", "check", ULID]).exit_code == 7


def test_trace_check_on_a_real_trace_with_a_torn_line(project, tmp_path, monkeypatch) -> None:
    _wire_trace(monkeypatch, _trace(tmp_path, _created(), raw=b'{"v": 1, "torn'))
    result = runner.invoke(cli.app, ["trace", "check", ULID])
    assert result.exit_code == 7 and "FAIL" in result.output


def test_trace_check_arguments(project, tmp_path, monkeypatch) -> None:
    _wire_trace(monkeypatch, tmp_path / "absent.jsonl")
    assert runner.invoke(cli.app, ["trace", "check", ULID]).exit_code == 2
    assert runner.invoke(cli.app, ["trace", "check"]).exit_code == 2
    assert runner.invoke(cli.app, ["trace", "check", ULID, "--system"]).exit_code == 2
    assert runner.invoke(cli.app, ["trace", "check", "bad"]).exit_code == 2


def test_replay_passes_no_key_only_when_asked(project, tmp_path, monkeypatch) -> None:
    calls: list = []

    def replay(path, settings, **kwargs):
        calls.append(kwargs)
        return 0

    fake(monkeypatch, "replay_trace", replay)
    target = str(tmp_path / "t.jsonl")
    assert runner.invoke(cli.app, ["replay", target]).exit_code == 0
    assert runner.invoke(cli.app, ["replay", target, "--no-key"]).exit_code == 0
    assert calls == [{}, {"no_key": True}]


def test_replay_no_key_on_a_real_trace_never_claims_a_check(project, tmp_path,
                                                            monkeypatch) -> None:
    linked = _transition(2) | {"prev_hash": "b" * 64, "hash": "d" * 64}  # links kept intact
    path = _trace(tmp_path, _created(), linked)
    result = runner.invoke(cli.app, ["replay", str(path), "--no-key"])
    assert result.exit_code == 0, result.output
    assert "CHAIN NOT CHECKED" in result.output and "VERIFIED" not in result.output
    assert "tamper evidence" not in result.output.replace("not tamper evidence", "")
