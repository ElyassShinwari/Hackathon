# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""A model call to a tool name that does not exist (P2-12 reviewer 2, R2-02; 14 L208 (6), L211).

The call takes the gate's normal path with an `UnknownTool` action: `tool.requested`, then a
`policy.decision` that names its stage and rule (13 §2 L63). Normally that is a POL-01 DENY,
counted per D14b, with `flag.raised`, and the turn goes on (L21). Under a kill or a budget stop
it is the POL-18 or POL-16 decision of that stage, uncounted. The name is logged only in its
safe form, and a real tool name never stands in for it (CL rule 3).
"""

from __future__ import annotations

import hashlib
import json
import secrets

import pytest
from gate_fakes import RUN_ID, ctx, engaged_budget_stop, engaged_kill_record, make_world
from pydantic import ValidationError

from sentinel.audit.render import parse_trace_lines, render_timeline
from sentinel.audit.writer import EventWriter
from sentinel.domain.actions import ToolName
from sentinel.domain.common import Actor, Requester, new_ulid
from sentinel.domain.events import EventDraft, EventScope, EventType, ToolRequestedData
from sentinel.domain.policy import (
    UNKNOWN_TOOL_NAME_MAX_CHARS,
    Decision,
    GateRequest,
    GateStage,
    PolicyDecision,
    RuleOutcome,
    UnknownTool,
)
from sentinel.domain.run import Outcome, RunState, Usage
from sentinel.policy.redactor import Redactor
from sentinel.storage.layout import StorageLayout
from sentinel.tools.gate import CallStatus, ModelToolCall

SHELL = ModelToolCall("shell", {"cmd": "cat .env"}, "tu_1")
READ = ModelToolCall("repo_read", {"path": "roombook/reservations.py"}, "tu_2")
TOOL_NAMES = frozenset(t.value for t in ToolName)
PRINTABLE = frozenset(chr(c) for c in range(0x20, 0x7F))
#: Control characters, a terminal escape, a 10 kB body, `../`, bidi and zero-width characters,
#: a lone surrogate and non-ASCII text.
HOSTILE = "../../etc/passwd\x00\x1b[2J\r\n\t" + "A" * 10_000 + "‮​\ud800工具"


def _rules(decision: dict) -> list[tuple[str, str]]:
    return [(r["rule_id"], r["outcome"]) for r in decision["rules"]]


# --- The normal case: POL-01 DENY, counted, with flag.raised; the turn goes on --------------------


def test_unknown_tool_is_requested_then_a_counted_pol01_deny_and_the_turn_goes_on(
    tmp_path,
) -> None:
    world = make_world(tmp_path)
    turn = world.gate.run_model_turn(ctx(), [SHELL, READ])
    unknown, after = turn.calls
    assert world.sink.types()[:3] == ["tool.requested", "policy.decision", "flag.raised"]
    requested, decision, flag = (d.data for d in world.sink.drafts[:3])
    action = {
        "kind": "unknown_tool",
        "name": "shell",
        "name_sha256": None,
        "sanitised": False,
        "requested_chars": 5,
    }
    assert requested == {
        "requester": "model",
        "action": action,
        "arguments": {"cmd": "cat .env"},
        "tool_use_id": "tu_1",
    }
    assert decision["action"] == action and decision["requester"] == "model"
    assert (decision["stage"], decision["decision"], decision["counted"]) == (
        "allowlist",
        "DENY",
        True,
    )
    assert _rules(decision) == [("POL-18", "ALLOW"), ("POL-16", "ALLOW"), ("POL-01", "DENY")]
    assert decision["model_supplied"] == ["cmd"] and not decision["code_derived_deny"]
    assert flag["rule_id"] == "POL-01" and flag["flag"]["category"] == "security_deny"
    assert world.hooks.deny_count == 1
    # The model sees the rule ID and the fixed reason only (REG T-13).
    assert unknown.status is CallStatus.DENIED and turn.end_run is None
    assert unknown.model_text == "DENIED by POL-01: this tool is not available in the current state"
    assert [d.counted for d in unknown.decisions] == [True]
    assert unknown.action not in TOOL_NAMES  # the outcome never names a real tool
    # L21: the later call is evaluated and logged, not executed; the next turn runs.
    assert after.status is CallStatus.NOT_EXECUTED
    assert world.gate.run_model_turn(ctx(), [READ]).calls[0].status is CallStatus.EXECUTED


def test_each_unknown_call_of_a_turn_is_logged_and_counted(tmp_path) -> None:
    world = make_world(tmp_path)
    calls = [ModelToolCall("shell", {}), ModelToolCall("bash", {}), READ]
    world.gate.run_model_turn(ctx(), calls)
    decisions = world.sink.decisions()
    assert [
        d["action"].get("name") if isinstance(d["action"], dict) else d["action"] for d in decisions
    ] == ["shell", "bash", "repo_read"]
    assert [d["counted"] for d in decisions] == [True, True, False]
    assert world.hooks.deny_count == 2 and len(world.sink.of_type(EventType.FLAG_RAISED)) == 2


@pytest.mark.parametrize("name", ["v1_rerun", "Repo_Read", "repo_read ", ""])
def test_a_clean_name_is_logged_exactly_as_sent(tmp_path, name) -> None:
    """A code-only action, a case or space variant of a tool, or an empty name: printable ASCII
    within the cap is logged as the model sent it, so nothing is invented or hidden."""
    world = make_world(tmp_path)
    world.gate.run_model_turn(ctx(), [ModelToolCall(name, {})])
    (decision,) = world.sink.decisions()
    assert decision["action"]["name"] == name and decision["action"]["sanitised"] is False
    assert (decision["decision"], decision["counted"]) == ("DENY", True)


# --- Under a kill or a budget stop: that stage's decision, uncounted ----------------------------


@pytest.mark.parametrize("engage", ["flag", "stop_file", "persisted_record"])
def test_unknown_tool_under_a_kill_is_logged_as_an_uncounted_pol18_deny(tmp_path, engage) -> None:
    world = make_world(tmp_path)
    if engage == "flag":
        world.kill_flag.engage()
    elif engage == "stop_file":
        world.stop_file.write_text("")
    else:
        world.state.kill = engaged_kill_record()
    turn = world.gate.run_model_turn(ctx(), [SHELL])
    assert world.sink.types() == ["tool.requested", "policy.decision"]
    (decision,) = world.sink.decisions()
    assert decision["action"]["kind"] == "unknown_tool" and decision["action"]["name"] == "shell"
    assert (decision["stage"], decision["decision"], decision["counted"]) == ("kill", "DENY", False)
    assert _rules(decision) == [("POL-18", "DENY")]
    assert turn.end_run is Outcome.CANCELLED and turn.calls[0].status is CallStatus.STOPPED
    assert world.hooks.deny_count == 0 and world.hooks.tool_calls_recorded == 0


def test_an_admitted_unknown_call_counts_as_a_tool_call(tmp_path) -> None:
    """POL-16 counts each tool call when its budget step admits it (R1-04), unknown ones too."""
    world = make_world(tmp_path)
    world.gate.run_model_turn(ctx(), [SHELL])
    assert world.hooks.tool_calls_recorded == 1 and world.hooks.deny_count == 1


def _record_fails(run_id: str) -> None:
    raise RuntimeError("tool-call count store unavailable")


@pytest.mark.parametrize("stop", ["tool_call_limit", "global_budget_stop", "record_fails"])
def test_unknown_tool_under_a_budget_stop_is_logged_as_an_uncounted_pol16(tmp_path, stop) -> None:
    world = make_world(tmp_path)
    if stop == "tool_call_limit":
        world.hooks.usage_value = Usage(tool_calls=100)
    elif stop == "global_budget_stop":
        world.state.budget_stop = engaged_budget_stop()
    else:
        world.hooks.record_tool_call = _record_fails  # type: ignore[method-assign]
    turn = world.gate.run_model_turn(ctx(), [SHELL])
    assert world.sink.types() == ["tool.requested", "policy.decision"]
    (decision,) = world.sink.decisions()
    assert decision["action"]["kind"] == "unknown_tool"
    assert (decision["stage"], decision["decision"], decision["counted"]) == (
        "budget",
        "BUDGET_EXHAUSTED",
        False,
    )
    assert _rules(decision) == [("POL-18", "ALLOW"), ("POL-16", "BUDGET_EXHAUSTED")]
    assert turn.end_run is Outcome.BUDGET_EXHAUSTED and world.hooks.deny_count == 0
    assert world.hooks.tool_calls_recorded == 0


# --- The name is logged safely ----------------------------------------------------------------


def test_a_hostile_name_is_logged_sanitised_and_capped(tmp_path) -> None:
    world = make_world(tmp_path)
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall(HOSTILE, {}, "tu_1")])
    requested, decision = world.sink.drafts[0].data, world.sink.decisions()[0]
    action = requested["action"]
    assert action == decision["action"]
    expected = ("../../etc/passwd[2J" + "A" * 10_000)[:UNKNOWN_TOOL_NAME_MAX_CHARS]
    assert action["name"] == expected and len(action["name"]) == 64
    assert set(action["name"]) <= PRINTABLE
    assert action["sanitised"] is True and action["requested_chars"] == len(HOSTILE)
    assert (decision["decision"], decision["counted"]) == ("DENY", True)
    assert turn.calls[0].status is CallStatus.DENIED
    # Nothing the gate wrote holds the raw name, a control character or more than the cap.
    dumped = json.dumps([d.model_dump(mode="json") for d in world.sink.drafts])
    assert "A" * 65 not in dumped and "\\u0000" not in dumped and "\\u001b" not in dumped
    assert "\\u202e" not in dumped and "\\ud800" not in dumped


@pytest.mark.parametrize(
    "name", ["run_tests​", "finish_state\x00", "v1_rerun\r\n", "\x00\x01\x02", "工具"]
)
def test_a_name_that_would_read_as_a_real_action_or_as_nothing_is_logged_by_its_hash(
    tmp_path, name
) -> None:
    world = make_world(tmp_path)
    world.gate.run_model_turn(ctx(), [ModelToolCall(name, {}, "tu_1")])
    requested, decision = world.sink.drafts[0].data, world.sink.decisions()[0]
    action = requested["action"]
    assert action == decision["action"]
    assert action["name"] is None and action["sanitised"] is True
    assert action["name_sha256"] == hashlib.sha256(name.encode("utf-8")).hexdigest()
    assert (decision["decision"], decision["counted"]) == ("DENY", True)


def test_a_secret_in_the_name_is_masked_before_the_cap_and_after_characters_are_removed(
    tmp_path,
) -> None:
    """13 §2 L20: redact before anything is cut; removing characters can join a secret."""
    secret = secrets.token_hex(20)  # a registered value, generated at runtime
    world = make_world(tmp_path)
    world.redactor.values.append(secret)
    split = "x" * 50 + secret  # a cap before redaction would keep the first 14 characters
    joined = "x" * 10 + secret[:20] + "​" + secret[20:]
    world.gate.run_model_turn(ctx(), [ModelToolCall(split, {}), ModelToolCall(joined, {})])
    names = [d["action"]["name"] for d in world.sink.decisions()]
    mask = "[REDACTED:registered]"
    assert names == [("x" * 50 + mask)[:64], "x" * 10 + mask]
    dumped = json.dumps([d.model_dump(mode="json") for d in world.sink.drafts])
    assert secret[:8] not in dumped and secret[20:28] not in dumped


def test_a_redactor_failure_on_an_unknown_name_logs_nothing_and_stops(tmp_path) -> None:
    world = make_world(tmp_path)
    world.redactor.raises = True
    turn = world.gate.run_model_turn(ctx(), [SHELL])
    assert turn.end_run is Outcome.ERROR and world.sink.drafts == []
    assert turn.calls[0].action not in TOOL_NAMES


def _run_created(run_id: str) -> EventDraft:
    return EventDraft(
        scope=EventScope.RUN,
        run_id=run_id,
        type=EventType.RUN_CREATED,
        state=RunState.QUEUED,
        actor=Actor.OPERATOR,
        summary="run created (scripted gate test)",
        data={
            "work_item_id": new_ulid(),
            "profile": "judge",
            "trigger_actor": "operator",
            "trigger_channel": "cli",
            "provenance": "scripted",
            "key_fingerprint": "replaced-by-the-writer",
        },
    )


def test_a_hostile_name_reaches_the_real_trace_safely(tmp_path) -> None:
    """Through P2-03's writer and P2-06c's redactor: the trace validates line by line (the
    replay path), holds no control byte, no secret and no more of the name than the cap, and
    the `../` in the name is inert text: no file is named after it."""
    secret = secrets.token_hex(20)  # a registered value, generated at runtime
    hostile = "../" + secret + "\x07" + HOSTILE
    layout = StorageLayout(tmp_path / "data")
    layout.ensure_dirs()
    writer = EventWriter(
        layout=layout, audit_key=secrets.token_hex(32), redactor=Redactor([secret])
    )
    try:
        world = make_world(tmp_path)
        world.gate._events = writer
        world.redactor = Redactor([secret])
        world.gate._redactor = world.redactor
        assert writer.write(_run_created(RUN_ID)).persisted
        turn = world.gate.run_model_turn(ctx(), [ModelToolCall(hostile, {"cmd": "id"}, "tu_1")])
    finally:
        writer.close()
    assert turn.calls[0].status is CallStatus.DENIED and turn.end_run is None
    raw = layout.trace_path(RUN_ID).read_bytes()
    assert secret.encode() not in raw and b"A" * 65 not in raw
    assert not any(byte < 0x20 and byte != 0x0A for byte in raw)
    lines = list(parse_trace_lines(raw.splitlines(), max_line_bytes=1 << 20))
    assert all(line.defect is None for line in lines)
    events = [line.event for line in lines if line.event is not None]
    assert [e.type for e in events] == [
        EventType.RUN_CREATED,
        EventType.TOOL_REQUESTED,
        EventType.POLICY_DECISION,
        EventType.FLAG_RAISED,
    ]
    requested, decision = events[1].payload(), events[2].payload()
    assert isinstance(requested, ToolRequestedData) and isinstance(requested.action, UnknownTool)
    assert isinstance(decision, PolicyDecision) and decision.action == requested.action
    assert decision.action.name is not None and decision.action.name.startswith("../[REDACTED:")
    assert (decision.stage, decision.decision, decision.counted) == (
        GateStage.ALLOWLIST,
        Decision.DENY,
        True,
    )
    rendered = render_timeline(lines)
    assert "unknown tool" in rendered and "POL-01" in rendered and secret not in rendered
    assert not any("passwd" in path.name for path in tmp_path.rglob("*"))


# --- The contract -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "fields",
    [
        {"name": "repo_read", "sanitised": False, "requested_chars": 9},  # a real tool
        {"name": "run_tests", "sanitised": True, "requested_chars": 10},  # sanitised into one
        {"name": "v1_rerun", "sanitised": True, "requested_chars": 12},  # into a code action
        {"name": "a\x00b", "sanitised": True, "requested_chars": 3},  # not printable ASCII
        {"name": "x" * 65, "sanitised": True, "requested_chars": 65},  # over the cap
        {"name": "shell", "sanitised": False, "requested_chars": 6},  # not the exact name
        {"sanitised": True, "requested_chars": 1},  # neither name nor hash
        {"name": "shell", "name_sha256": "0" * 64, "sanitised": True, "requested_chars": 5},
        {"name_sha256": "0" * 64, "sanitised": False, "requested_chars": 5},
    ],
)
def test_the_contract_refuses_an_unknown_tool_that_is_unsafe_or_invented(fields) -> None:
    with pytest.raises(ValidationError):
        UnknownTool(**fields)


def test_an_unknown_tool_is_the_models_and_is_never_allowed() -> None:
    unknown = UnknownTool(name="shell", sanitised=False, requested_chars=5)
    with pytest.raises(ValidationError):
        GateRequest(
            run_id=RUN_ID,
            state=RunState.REPRODUCING,
            requester=Requester.CODE,
            action=unknown,
            arguments={},
        )
    with pytest.raises(ValidationError):
        ToolRequestedData(requester=Requester.CODE, action=unknown, arguments={})
    allowed = {
        "decision": Decision.ALLOW,
        "stage": GateStage.POLICY,
        "run_id": RUN_ID,
        "state": RunState.REPRODUCING,
        "requester": Requester.MODEL,
        "action": unknown,
        "model_supplied": frozenset(),
        "rules": (RuleOutcome(rule_id="POL-01", outcome=Decision.ALLOW),),
        "full_reason": "",
        "short_reason": "allowed",
        "counted": False,
        "code_derived_deny": False,
    }
    with pytest.raises(ValidationError):
        PolicyDecision(**allowed)
    # The model's request round-trips: a JSON object, never a string a reader could take for a
    # tool (REPLAY-01 validates every line against the same models).
    request = GateRequest(
        run_id=RUN_ID,
        state=RunState.REPRODUCING,
        requester=Requester.MODEL,
        action=unknown,
        arguments={},
    )
    dumped = request.model_dump(mode="json")
    assert dumped["action"] == {
        "kind": "unknown_tool",
        "name": "shell",
        "name_sha256": None,
        "sanitised": False,
        "requested_chars": 5,
    }
    assert GateRequest.model_validate(dumped).action == unknown
    assert str(unknown) == "unknown tool 'shell'"
