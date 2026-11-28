# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-01: the engine wiring of POL-13 and POL-20 (16 L-I8, L-I30; acceptance (k), (l)).

`PolicyEngine.code_action_rules` gives gate step 5 of every code-started action POL-13 and,
when enabled, POL-20; `argument_rules` lists POL-20 for model tools only when it is enabled, so
the default configuration keeps every trace free of approvals (R-35). The gate's call of
`code_action_rules` and its REQUIRE_APPROVAL run end are call sites in `tools/gate.py` (P4-02's
file), listed for the lead; the strict expected failures below name them. Offline."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from gate_fakes import REPO, REPO_ENTRY, RUN_ID, ctx, make_world  # noqa: E402

from sentinel.domain.actions import CodeAction, ToolName  # noqa: E402
from sentinel.domain.common import Requester  # noqa: E402
from sentinel.domain.forge import ForgeKind  # noqa: E402
from sentinel.domain.policy import Decision, GateRequest, GateStage  # noqa: E402
from sentinel.domain.run import Outcome, RunState  # noqa: E402
from sentinel.policy.approval import APPROVAL_NOT_BUILT, ApprovalConfig  # noqa: E402
from sentinel.policy.engine import PolicyEngine, decide  # noqa: E402
from sentinel.tools.gate import ModelToolCall, ToolGate  # noqa: E402


def _engine(world=None, **kwargs) -> PolicyEngine:
    policy = world.write_policy if world is not None else object()
    return PolicyEngine(repos={REPO: REPO_ENTRY}, write_policy=policy,  # type: ignore[arg-type]
                        forge_kind=ForgeKind.LOCAL, **kwargs)  # fmt: skip


def _code_request(action: CodeAction = CodeAction.COMMIT) -> GateRequest:
    from sentinel.domain.actions import PERMIT_ACTIONS

    return GateRequest(run_id=RUN_ID, state=RunState.PROPOSING, requester=Requester.CODE,
                       action=action, arguments={},
                       permit_request_hash="a" * 64 if action in PERMIT_ACTIONS else None)  # fmt: skip


def test_default_engine_gives_pol13_only_and_never_lists_pol20():
    outcomes = _engine().code_action_rules(_code_request())
    assert [(o.rule_id, o.outcome) for o in outcomes] == [("POL-13", Decision.ALLOW)]


@pytest.mark.parametrize("action", list(CodeAction))
def test_every_v1_code_action_passes_pol13(action):
    (outcome,) = _engine().code_action_rules(_code_request(action))
    assert outcome.rule_id == "POL-13" and outcome.outcome is Decision.ALLOW


def test_enabled_pol20_requires_approval_for_a_configured_kind_and_is_never_counted():
    engine = _engine(approval=ApprovalConfig(frozenset({"commit"})))
    outcomes = engine.code_action_rules(_code_request())
    assert [(o.rule_id, o.outcome) for o in outcomes] == [
        ("POL-13", Decision.ALLOW), ("POL-20", Decision.REQUIRE_APPROVAL)]  # fmt: skip
    assert APPROVAL_NOT_BUILT in outcomes[1].detail
    made = decide(_code_request(), GateStage.POLICY, outcomes)
    assert made.decision is Decision.REQUIRE_APPROVAL and made.counted is False
    other = engine.code_action_rules(_code_request(CodeAction.FIND_PR))
    assert [(o.rule_id, o.outcome) for o in other] == [
        ("POL-13", Decision.ALLOW), ("POL-20", Decision.ALLOW)]  # fmt: skip


def test_code_action_rules_refuse_a_model_request():
    request = GateRequest(run_id=RUN_ID, state=RunState.FIXING, requester=Requester.MODEL,
                          action=ToolName.REPO_READ, arguments={"path": "a.py"},
                          model_supplied=frozenset({"path"}))  # fmt: skip
    with pytest.raises(ValueError):
        _engine().code_action_rules(request)


def test_argument_rules_list_pol20_only_when_enabled():
    plain = _engine().argument_rules(ctx(), ToolName.REPO_READ, {"path": "roombook/x.py"})
    assert "POL-20" not in {o.rule_id for o in plain}
    gated = _engine(approval=ApprovalConfig(frozenset({"repo_read"}))).argument_rules(
        ctx(), ToolName.REPO_READ, {"path": "roombook/x.py"})
    assert {o.rule_id: o.outcome for o in gated}["POL-20"] is Decision.REQUIRE_APPROVAL


def test_engine_arguments_fail_closed():
    with pytest.raises(ValueError):
        _engine(protected_branches=("",))
    with pytest.raises(ValueError):
        _engine(approval={"commit"})  # type: ignore[arg-type]


def _gate_with(tmp_path, engine_kwargs):
    world = make_world(tmp_path)
    world.gate = ToolGate(
        events=world.sink, permits=world.issuer, kill_flag=world.kill_flag,
        state_store=world.state, stop_file=world.stop_file, budget=world.budget,
        run_hooks=world.hooks, sandbox=world.sandbox, tools=world.tools,
        engine=_engine(world, **engine_kwargs), redactor=world.redactor,
    )  # fmt: skip
    return world


def test_with_the_default_configuration_pol20_never_fires_through_the_gate(tmp_path):
    world = _gate_with(tmp_path, {})
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall("repo_read", {"path": "roombook/x.py"})])
    assert turn.calls[0].decisions[0].decision is Decision.ALLOW
    assert all(r["rule_id"] != "POL-20" for d in world.sink.decisions() for r in d["rules"])


def test_enabled_pol20_through_the_gate_the_action_does_not_run(tmp_path):
    world = _gate_with(tmp_path, {"approval": ApprovalConfig(frozenset({"repo_read"}))})
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall("repo_read", {"path": "roombook/x.py"})])
    (call,) = turn.calls
    assert call.decisions[0].decision is Decision.REQUIRE_APPROVAL
    assert call.decisions[0].counted is False
    assert world.tools[ToolName.REPO_READ].calls == []  # the action never runs (L-I8)


@pytest.mark.xfail(strict=True, reason="call site for the lead: tools/gate.py maps "
                   "REQUIRE_APPROVAL to approval.RUN_OUTCOME (ESCALATED, L-I8)")  # fmt: skip
def test_enabled_pol20_ends_the_run_escalated(tmp_path):
    world = _gate_with(tmp_path, {"approval": ApprovalConfig(frozenset({"repo_read"}))})
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall("repo_read", {"path": "roombook/x.py"})])
    assert turn.calls[0].end_run is Outcome.ESCALATED


@pytest.mark.xfail(strict=True, reason="call site for the lead: tools/gate.py adds "
                   "engine.code_action_rules(request) at step 5 of run_code_action (L-I30)")  # fmt: skip
def test_the_gate_evaluates_pol13_on_code_actions(tmp_path):
    world = _gate_with(tmp_path, {})
    request = _code_request(CodeAction.WORKSPACE_DIFF).model_copy(
        update={"state": RunState.FIXING})
    world.gate.run_code_action(request, lambda permit: None)
    (decision,) = world.sink.decisions()
    assert "POL-13" in {r["rule_id"] for r in decision["rules"]}
