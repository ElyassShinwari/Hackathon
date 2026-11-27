# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-14, skeleton 1: every gate decision is a `policy.decision` event with its rule IDs and
reasons (13 §4 P2-14; 03 §3.1; 04 §4.1, §9; 13 §2 L20, L27, L28, L62, L63, L64, L67).

Acceptance: (a) each decision type, a multi-rule case and an ALLOW yield exactly one
`policy.decision` listing every rule evaluated with its outcome and the full reason, while the
model sees only the rule IDs and the short reason; (b) the counted marker and `flag.raised`
follow L28; (c) a decision that cannot be written denies the action; (d) a test fails if any
`policy.decision` lacks a rule ID. Build item 7: event data passes the redactor before the write.
"""

from __future__ import annotations

import itertools
import secrets
from decimal import Decimal
from typing import Any

import pytest
from gate_fakes import RUN_ID, ctx, make_world

from sentinel.audit.render import parse_trace_lines, render_timeline
from sentinel.audit.writer import EventWriter
from sentinel.domain.actions import CodeAction, ToolName
from sentinel.domain.budget import ModelAttempt
from sentinel.domain.common import Actor, Provenance, Requester, new_ulid, request_hash
from sentinel.domain.events import EventDraft, EventScope, EventType
from sentinel.domain.grammars import is_rule_id
from sentinel.domain.policy import Decision, GateRequest, PolicyDecision
from sentinel.domain.run import Outcome, RunState, Usage
from sentinel.domain.sandbox import RunKind, SandboxAction, SandboxRunRequest
from sentinel.policy import rules
from sentinel.policy.redactor import Redactor
from sentinel.storage.layout import StorageLayout
from sentinel.tools.gate import CallStatus, ModelToolCall


def assert_every_decision_has_a_rule_id(decisions: list[dict[str, Any]]) -> None:
    """The check behind acceptance (d) and G2 item 7: every `policy.decision` names at least one
    known rule, and its deciding rules are among them."""
    for data in decisions:
        rule_ids = [r.get("rule_id") for r in data.get("rules", ())]
        assert rule_ids, f"policy.decision without a rule: {data}"
        assert all(isinstance(r, str) and is_rule_id(r) for r in rule_ids), data
        deciding = [r["rule_id"] for r in data["rules"] if r["outcome"] == data["decision"]]
        assert deciding, f"no rule carries the decision: {data}"


def _single(world, state, name, arguments):
    turn = world.gate.run_model_turn(ctx(state), [ModelToolCall(name, arguments, "tu_1")])
    return turn, turn.calls[0]


# --- (a) one decision per call, every rule listed, the model sees only IDs and the short reason --


def _allow(world):
    return RunState.REPRODUCING, "repo_read", {"path": "roombook/reservations.py"}


def _deny_multi_rule(world):
    return RunState.FIXING, "run_tests", {"node_ids": ["../escape.py"]}


def _escalate(world):
    world.write_policy.overrides["POL-07"] = Decision.ESCALATE
    content = "def test_x():\n    assert False\n"
    return (
        RunState.REPRODUCING,
        "write_new_test",
        {
            "path": "tests/test_sentinel_x.py",
            "content": content,
        },
    )


def _error(world):
    world.sandbox.ready = False
    return RunState.FIXING, "run_tests", {"node_ids": ["tests/test_a.py"]}


def _budget(world):
    world.hooks.usage_value = Usage(tool_calls=100)
    return RunState.REPRODUCING, "repo_list", {"path": "."}


@pytest.mark.parametrize(
    ("setup", "expected", "fired"),
    [
        (_allow, Decision.ALLOW, set()),
        (_deny_multi_rule, Decision.DENY, {"POL-02", "POL-11"}),
        (_escalate, Decision.ESCALATE, {"POL-07"}),
        (_error, Decision.ERROR, {"POL-23"}),
        (_budget, Decision.BUDGET_EXHAUSTED, {"POL-16"}),
    ],
    ids=["allow", "deny-multi-rule", "escalate", "error", "budget"],
)
def test_each_decision_is_one_event_with_every_rule(tmp_path, setup, expected, fired) -> None:
    world = make_world(tmp_path)
    _, call = _single(world, *setup(world))
    (data,) = world.sink.decisions()  # exactly one policy.decision for the call
    assert data["decision"] == expected.value
    outcomes = {r["rule_id"]: r["outcome"] for r in data["rules"]}
    assert {r for r, o in outcomes.items() if o != "ALLOW"} == fired
    assert "POL-18" in outcomes  # the kill step is always listed, ALLOW included (L27)
    for rule in data["rules"]:
        assert rule["detail"] and rule["detail"] in data["full_reason"]
    assert_every_decision_has_a_rule_id([data])
    # The model sees the deciding rule IDs and the fixed short reason only (REG T-13).
    decision = PolicyDecision.model_validate(data)
    if expected is Decision.ALLOW:
        assert call.status is CallStatus.EXECUTED
    else:
        ids = ", ".join(sorted(decision.deciding_rule_ids))
        assert call.model_text.endswith(f"by {ids}: {decision.short_reason}")
        assert data["full_reason"] not in call.model_text
        assert all(r["detail"] not in call.model_text for r in data["rules"])


def test_decision_event_is_written_before_the_kill_recheck_and_names_the_stage(tmp_path) -> None:
    world = make_world(tmp_path)

    def engage_on_decision(draft):
        if draft.type is EventType.POLICY_DECISION:
            world.kill_flag.engage()

    world.sink.on_write = engage_on_decision
    _single(world, *_allow(world))
    stages = [(d["stage"], d["decision"]) for d in world.sink.decisions()]
    assert stages == [("policy", "ALLOW"), ("kill_recheck", "DENY")]
    assert all(d.actor is Actor.POLICY for d in world.sink.of_type(EventType.POLICY_DECISION))


# --- (b) the counted marker and flag.raised, exactly as L28 ------------------------------------


def _flags(world):
    return [d.data["rule_id"] for d in world.sink.of_type(EventType.FLAG_RAISED)]


def test_counted_model_deny_is_marked_and_raises_a_flag(tmp_path) -> None:
    world = make_world(tmp_path)
    _single(world, RunState.REPRODUCING, "repo_read", {"path": ".env"})
    (data,) = world.sink.decisions()
    assert data["counted"] is True and data["code_derived_deny"] is False
    assert sorted(data["model_supplied"]) == ["path"]
    assert _flags(world) == ["POL-03"] and world.hooks.deny_count == 1


def test_uncounted_decisions_raise_no_flag(tmp_path) -> None:
    for setup in (_escalate, _error, _budget):
        world = make_world(tmp_path)
        _single(world, *setup(world))
        assert [d["counted"] for d in world.sink.decisions()] == [False]
        assert _flags(world) == [] and world.hooks.deny_count == 0


def _v1_rerun(test_file: str | None, model_supplied: bool):
    typed = SandboxRunRequest(
        run_id=RUN_ID,
        action=SandboxAction.V1_RERUN,
        kind=RunKind.TARGETED_TESTS,
        worktree=ctx().worktree,
        node_ids=("tests/test_sentinel_x.py::test_overlap",),
    )
    arguments: dict[str, Any] = {"node_ids": list(typed.node_ids)}
    if test_file is not None:
        arguments["test_file"] = test_file
    request = GateRequest(
        run_id=RUN_ID,
        state=RunState.REPRODUCING,
        requester=Requester.CODE,
        action=CodeAction.V1_RERUN,
        arguments=arguments,
        model_supplied=frozenset(arguments) if model_supplied else frozenset(),
        permit_request_hash=request_hash(typed),
    )
    return request, typed


def test_v1_rerun_of_a_model_supplied_test_id_counts(tmp_path) -> None:
    """L28's example: code starts the re-run, but the test ID is the model's."""
    world = make_world(tmp_path)
    request, typed = _v1_rerun("tests/test_sentinel_other.py", model_supplied=True)
    outcome = world.gate.run_code_action(request, lambda p: pytest.fail("ran"), typed_request=typed)
    (data,) = world.sink.decisions()
    assert data["decision"] == "DENY" and data["counted"] is True
    assert data["requester"] == "code" and _flags(world) == ["POL-11"]
    assert outcome.end_run is None  # the DENY goes back to the model; the run continues


def test_code_derived_deny_is_uncounted_and_ends_error(tmp_path) -> None:
    world = make_world(tmp_path)
    request, typed = _v1_rerun("tests/test_sentinel_other.py", model_supplied=False)
    outcome = world.gate.run_code_action(request, lambda p: pytest.fail("ran"), typed_request=typed)
    (data,) = world.sink.decisions()
    assert data["decision"] == "DENY" and data["counted"] is False
    assert data["code_derived_deny"] is True and _flags(world) == []
    assert outcome.end_run is Outcome.ERROR and "POL-11" in outcome.decisions[0].deciding_rule_ids


# --- (c) a decision that cannot be written denies the action (K14, the half without a kill) ------


def _attempt() -> ModelAttempt:
    return ModelAttempt(
        run_id=RUN_ID,
        state=RunState.FIXING,
        role="fixer",
        model="claude-sonnet-5-5",
        attempt=1,
        fallback=False,
        prompt_id="fixer@1",
        prompt_sha256="d" * 64,
        worst_case_usd=Decimal("0.05"),
        provenance=Provenance.SCRIPTED,
    )


def test_unwritable_decision_denies_every_kind_of_action(tmp_path) -> None:
    world = make_world(tmp_path)
    world.sink.fail_types = {EventType.POLICY_DECISION}
    turn, call = _single(world, *_allow(world))
    assert call.status is CallStatus.STOPPED and turn.end_run is Outcome.ERROR
    assert world.tools[ToolName.REPO_READ].calls == []
    request, typed = _v1_rerun("tests/test_sentinel_x.py", model_supplied=True)
    outcome = world.gate.run_code_action(request, lambda p: pytest.fail("ran"), typed_request=typed)
    assert not outcome.executed and outcome.end_run is Outcome.ERROR
    admission = world.gate.admit_model_attempt(_attempt())
    assert admission.reservation is None and admission.decision.stage.value == "decision_log"
    assert world.budget.released == world.budget.reserved  # nothing stays reserved
    assert "tool.started" not in world.sink.types()


# --- (d) a test fails if any policy.decision lacks a rule ID ------------------------------------


_ARGS = [
    {},
    {"path": ".env"},
    {"path": "roombook/reservations.py"},
    {"path": "-x"},
    {"part": "excerpt"},
    {"node_ids": ["-p"]},
    {"node_ids": ["tests/test_a.py"]},
    {"operation": "show", "revision": "HEAD~1"},
    {"path": "tests/test_sentinel_x.py", "content": "x = 1\n"},
    {"path": "roombook/reservations.py", "old_text": ">", "new_text": ">="},
]


def test_no_policy_decision_without_a_rule_id(tmp_path) -> None:
    decisions: list[dict[str, Any]] = []
    states = (RunState.TRIAGING, RunState.REPRODUCING, RunState.FIXING, RunState.VERIFYING)
    names = [t.value for t in ToolName] + ["shell"]
    for state, name, arguments in itertools.product(states, names, _ARGS):
        for setup in (None, "kill", "budget", "docker"):
            world = make_world(tmp_path)
            if setup == "kill":
                world.kill_flag.engage()
            elif setup == "budget":
                world.hooks.usage_value = Usage(tool_calls=100)
            elif setup == "docker":
                world.sandbox.ready = False
            world.gate.run_model_turn(ctx(state), [ModelToolCall(name, arguments)])
            world.gate.admit_model_attempt(_attempt())
            decisions += world.sink.decisions()
    assert len(decisions) > 1000
    assert_every_decision_has_a_rule_id(decisions)


def test_the_rule_id_check_fails_on_a_decision_without_one() -> None:
    """Negative control: the check really fails when a decision has no rule."""
    with pytest.raises(AssertionError):
        assert_every_decision_has_a_rule_id([{"decision": "DENY", "rules": []}])
    with pytest.raises(AssertionError):
        assert_every_decision_has_a_rule_id(
            [{"decision": "DENY", "rules": [{"rule_id": "", "outcome": "DENY"}]}]
        )


# --- Item 7 and L67: through the real writer, redacted, rendered with rule IDs --------------------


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


def test_decisions_reach_the_real_trace_redacted_and_rendered(tmp_path) -> None:
    secret = secrets.token_hex(20)  # a registered value, generated at runtime
    layout = StorageLayout(tmp_path / "data")
    layout.ensure_dirs()
    writer = EventWriter(
        layout=layout, audit_key=secrets.token_hex(32), redactor=Redactor([secret])
    )
    try:
        world = make_world(tmp_path)
        world.sink = writer  # the gate writes through P2-03's writer with P2-06c's redactor
        world.gate._events = writer
        assert writer.write(_run_created(RUN_ID)).persisted
        calls = [
            ModelToolCall("repo_read", {"path": ".env"}, "tu_1"),
            ModelToolCall("repo_search", {"query": f"token {secret}"}, "tu_2"),
        ]
        world.gate.run_model_turn(ctx(), calls)
    finally:
        writer.close()
    raw = layout.trace_path(RUN_ID).read_bytes()
    assert secret.encode() not in raw  # item 7: redacted before the write (L20, L64)
    lines = list(parse_trace_lines(raw.splitlines(), max_line_bytes=1 << 20))
    assert all(line.defect is None for line in lines)
    events = [line.event for line in lines if line.event is not None]
    decisions = [e.data for e in events if e.type is EventType.POLICY_DECISION]
    assert [d["decision"] for d in decisions] == ["DENY", "ALLOW"]
    assert_every_decision_has_a_rule_id(decisions)
    rendered = render_timeline(lines)
    assert "POL-03" in rendered and rules.SHORT_REASONS["POL-03"] in rendered
    assert "flag.raised" in rendered and secret not in rendered
