# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""GATE-01 and the gate pipeline (05 §5a; 03 §3.1; 04 §4.1; 13 §2 L20, L21, L27, L28, L36, L63).

GATE-01: per call, request logged -> kill -> budget -> state allowlist -> policy -> decision
logged -> kill re-check -> execute. Each stage can block; no later stage runs after a block; the
block is logged as a `policy.decision` naming the stage and the rule; a decision that cannot be
persisted fails closed.
"""

from __future__ import annotations

import secrets
from decimal import Decimal

import pytest
from gate_fakes import (
    RUN_ID,
    FakeStateStore,
    ctx,
    engaged_budget_stop,
    engaged_kill_record,
    make_world,
    sha,
)

from sentinel.domain.actions import CodeAction, ToolName
from sentinel.domain.budget import BudgetRefusal, ModelAttempt
from sentinel.domain.common import Provenance, Requester, request_hash
from sentinel.domain.events import EventType
from sentinel.domain.policy import Decision, GateRequest, PermitRefused, binding_for
from sentinel.domain.run import Outcome, RunState, Usage
from sentinel.domain.sandbox import (
    CapturedStream,
    RunKind,
    SandboxAction,
    SandboxRunRequest,
    SandboxRunResult,
)
from sentinel.domain.tools import FactKind, PreparedWrite, ResultClass, ToolFact, ToolResult
from sentinel.llm.budget import SpendLedger
from sentinel.tools.gate import CallStatus, GateUsageError, ModelToolCall, cap_text

READ = ModelToolCall("repo_read", {"path": "roombook/reservations.py"}, "tu_1")


def _stages(world) -> list[tuple[str, str, list[str]]]:
    return [
        (d["stage"], d["decision"], [r["rule_id"] for r in d["rules"]])
        for d in world.sink.decisions()
    ]


# --- GATE-01: the order ---------------------------------------------------------------------------


def test_allowed_call_runs_every_step_in_order(tmp_path) -> None:
    world = make_world(tmp_path)
    turn = world.gate.run_model_turn(ctx(), [READ])
    call = turn.calls[0]
    assert call.status is CallStatus.EXECUTED and turn.end_run is None
    assert world.sink.types() == [
        "tool.requested",
        "policy.decision",
        "tool.started",
        "tool.finished",
    ]
    (decision,) = world.sink.decisions()
    rules = [r["rule_id"] for r in decision["rules"]]
    # Kill, budget and allowlist come first, in that order (03 §3.1 steps 2-4), then policy.
    assert rules[:3] == ["POL-18", "POL-16", "POL-01"]
    assert {"POL-11", "POL-02", "POL-03"} <= set(rules)
    assert all(r["outcome"] == "ALLOW" for r in decision["rules"])  # ALLOW lists them too (L27)
    # The tool ran only after the request and the decision were persisted.
    assert world.tools[ToolName.REPO_READ].calls[0]["events_before"] == 3


def _kill_flag(world) -> None:
    world.kill_flag.engage()


def _stop_file(world) -> None:
    world.stop_file.write_text("")


def _persisted_kill(world) -> None:
    world.state.kill = engaged_kill_record()


def _unreadable_kill(world) -> None:
    world.state.raise_on_kill_read = True


def _token(world) -> None:
    world.hooks.cancellation_token(RUN_ID).cancel("test")


def _tool_calls(world) -> None:
    world.hooks.usage_value = Usage(tool_calls=100)


def _budget_stop(world) -> None:
    world.state.budget_stop = engaged_budget_stop()


@pytest.mark.parametrize(
    ("setup", "stage", "rule", "decision", "end"),
    [
        (_kill_flag, "kill", "POL-18", "DENY", Outcome.CANCELLED),
        (_stop_file, "kill", "POL-18", "DENY", Outcome.CANCELLED),
        (_persisted_kill, "kill", "POL-18", "DENY", Outcome.CANCELLED),
        (_unreadable_kill, "kill", "POL-18", "DENY", Outcome.CANCELLED),
        (_token, "kill", "POL-18", "DENY", Outcome.CANCELLED),
        (_tool_calls, "budget", "POL-16", "BUDGET_EXHAUSTED", Outcome.BUDGET_EXHAUSTED),
        (_budget_stop, "budget", "POL-16", "BUDGET_EXHAUSTED", Outcome.BUDGET_EXHAUSTED),
    ],
    ids=["flag", "stop-file", "persisted", "unreadable", "token", "tool-calls", "budget-stop"],
)
def test_each_early_stage_blocks_and_nothing_later_runs(
    tmp_path, setup, stage, rule, decision, end
) -> None:
    world = make_world(tmp_path)
    setup(world)
    turn = world.gate.run_model_turn(ctx(), [READ])
    assert turn.calls[0].status is CallStatus.STOPPED and turn.end_run is end
    assert world.sink.types() == ["tool.requested", "policy.decision"]
    (logged,) = _stages(world)
    assert logged[0] == stage and logged[1] == decision and logged[2][-1] == rule
    assert world.tools[ToolName.REPO_READ].calls == []
    assert world.sandbox.health_calls == 0  # step 5 never ran


def test_allowlist_blocks_before_policy(tmp_path) -> None:
    world = make_world(tmp_path)
    call = ModelToolCall("edit_source", {"path": "x.py", "old_text": "a", "new_text": "b"})
    turn = world.gate.run_model_turn(ctx(RunState.REPRODUCING), [call])
    assert turn.calls[0].status is CallStatus.DENIED
    assert _stages(world) == [("allowlist", "DENY", ["POL-18", "POL-16", "POL-01"])]
    assert world.tools[ToolName.EDIT_SOURCE].prepare_calls == 0


def test_policy_stage_blocks_before_execution(tmp_path) -> None:
    world = make_world(tmp_path)
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall("repo_read", {"path": ".env"})])
    assert turn.calls[0].status is CallStatus.DENIED
    (logged,) = _stages(world)
    assert logged[0] == "policy" and logged[1] == "DENY" and "POL-03" in logged[2]
    assert "tool.started" not in world.sink.types()
    assert world.tools[ToolName.REPO_READ].calls == []


def test_kill_recheck_blocks_after_the_decision(tmp_path) -> None:
    world = make_world(tmp_path)

    def engage_on_decision(draft):
        if draft.type is EventType.POLICY_DECISION:
            world.kill_flag.engage()

    world.sink.on_write = engage_on_decision
    turn = world.gate.run_model_turn(ctx(), [READ])
    assert turn.calls[0].status is CallStatus.STOPPED
    assert turn.end_run is Outcome.CANCELLED
    assert [s[0] for s in _stages(world)] == ["policy", "kill_recheck"]
    assert _stages(world)[1][2] == ["POL-18"]
    assert world.tools[ToolName.REPO_READ].calls == []


def test_request_log_failure_fails_closed(tmp_path) -> None:
    world = make_world(tmp_path)
    world.sink.fail_types = {EventType.TOOL_REQUESTED}
    turn = world.gate.run_model_turn(ctx(), [READ])
    assert turn.calls[0].status is CallStatus.STOPPED and turn.end_run is Outcome.ERROR
    assert world.tools[ToolName.REPO_READ].calls == []
    assert world.sandbox.health_calls == 0


def test_decision_log_failure_fails_closed(tmp_path) -> None:
    """K14, the half without a kill: the decision cannot be persisted -> nothing runs."""
    world = make_world(tmp_path)
    world.sink.fail_types = {EventType.POLICY_DECISION}
    turn = world.gate.run_model_turn(ctx(), [READ])
    assert turn.calls[0].status is CallStatus.STOPPED and turn.end_run is Outcome.ERROR
    assert world.tools[ToolName.REPO_READ].calls == []
    assert "tool.started" not in world.sink.types()


def test_counted_deny_needs_its_flag_persisted(tmp_path) -> None:
    world = make_world(tmp_path)
    world.sink.fail_types = {EventType.FLAG_RAISED}
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall("repo_read", {"path": ".env"})])
    assert turn.end_run is Outcome.ERROR


def test_tool_started_failure_fails_closed_and_retires_the_permit(tmp_path) -> None:
    world = make_world(tmp_path)
    world.sink.fail_types = {EventType.TOOL_STARTED}
    call = ModelToolCall("run_tests", {"node_ids": ["tests/test_reservations.py::test_a"]})
    turn = world.gate.run_model_turn(ctx(), [call])
    assert turn.end_run is Outcome.ERROR
    assert world.tools[ToolName.RUN_TESTS].calls == []
    assert world.issuer.open_permits() == 0


# --- Several calls in one turn (L21; REG §7a O3) ---------------------------------------------------


def test_allow_deny_then_not_executed(tmp_path) -> None:
    world = make_world(tmp_path)
    calls = [
        ModelToolCall("repo_read", {"path": "roombook/reservations.py"}, "tu_1"),
        ModelToolCall("repo_read", {"path": ".env"}, "tu_2"),
        ModelToolCall("repo_list", {"path": "roombook"}, "tu_3"),
    ]
    turn = world.gate.run_model_turn(ctx(), calls)
    assert [c.status for c in turn.calls] == [
        CallStatus.EXECUTED,
        CallStatus.DENIED,
        CallStatus.NOT_EXECUTED,
    ]
    assert [c.tool_use_id for c in turn.calls] == ["tu_1", "tu_2", "tu_3"]
    # The third call was evaluated and logged (an ALLOW) but never executed.
    assert [d["decision"] for d in world.sink.decisions()] == ["ALLOW", "DENY", "ALLOW"]
    assert world.tools[ToolName.REPO_LIST].calls == []
    assert turn.calls[2].model_text.startswith("Not executed")
    assert turn.end_run is None  # a DENY does not end the run


def test_every_deny_of_a_turn_is_logged_and_counted(tmp_path) -> None:
    world = make_world(tmp_path)
    calls = [
        ModelToolCall("repo_read", {"path": ".env"}),
        ModelToolCall("repo_read", {"path": "keys/server.pem"}),
        ModelToolCall("git_history", {"operation": "show", "revision": "HEAD~51"}),
    ]
    turn = world.gate.run_model_turn(ctx(), calls)
    assert [c.status for c in turn.calls] == [CallStatus.DENIED] * 3
    assert world.hooks.deny_count == 3
    assert len(world.sink.of_type(EventType.FLAG_RAISED)) == 3


def test_escalate_ends_the_run_and_stops_later_calls(tmp_path) -> None:
    world = make_world(tmp_path)
    world.write_policy.overrides["POL-07"] = Decision.ESCALATE
    calls = [
        ModelToolCall(
            "write_new_test",
            {"path": "tests/test_sentinel_x.py", "content": "def test_x(): pass\n"},
        ),
        ModelToolCall("repo_list", {"path": "."}),
    ]
    turn = world.gate.run_model_turn(ctx(), calls)
    assert turn.calls[0].status is CallStatus.STOPPED
    assert turn.end_run is Outcome.ESCALATED and "POL-07" in turn.end_reason
    assert turn.calls[1].status is CallStatus.NOT_EXECUTED
    assert "tests/test_sentinel_x.py" not in world.files


# --- What the model sees (REG T-13) --------------------------------------------------------------


def test_model_sees_only_rule_ids_and_the_short_reason(tmp_path) -> None:
    world = make_world(tmp_path)
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall("repo_read", {"path": "cfg/.env.prod"})])
    text = turn.calls[0].model_text
    decision = turn.calls[0].decisions[0]
    assert text == f"DENIED by POL-03: {decision.short_reason}"
    assert "cfg/.env.prod" not in text and decision.full_reason not in text
    assert "cfg/.env.prod" in decision.full_reason  # the audit keeps the detail


# --- Model calls (ModelCallGate; L28, L36) ---------------------------------------------------------


def _attempt(**update) -> ModelAttempt:
    data = {
        "run_id": RUN_ID,
        "state": RunState.FIXING,
        "role": "fixer",
        "model": "claude-sonnet-5-5",
        "attempt": 1,
        "fallback": False,
        "prompt_id": "fixer@1",
        "prompt_sha256": "d" * 64,
        "worst_case_usd": Decimal("0.05"),
        "provenance": Provenance.SCRIPTED,
    }
    data.update(update)
    return ModelAttempt(**data)


def test_model_attempt_is_admitted_with_its_reservation(tmp_path) -> None:
    world = make_world(tmp_path)
    admission = world.gate.admit_model_attempt(_attempt())
    assert admission.decision.decision is Decision.ALLOW and admission.reservation is not None
    assert world.sink.types() == ["llm.request", "policy.decision"]
    rules = [r.rule_id for r in admission.decision.rules]
    assert rules == ["POL-18", "POL-16"]  # model calls skip POL-01 (L28)


def test_killed_model_attempt_reserves_nothing(tmp_path) -> None:
    world = make_world(tmp_path)
    world.kill_flag.engage()
    admission = world.gate.admit_model_attempt(_attempt())
    assert admission.decision.decision is Decision.DENY and admission.reservation is None
    assert world.budget.reserve_calls == 0
    assert world.sink.types() == ["llm.request", "policy.decision"]


def test_refused_reservation_is_budget_exhausted(tmp_path) -> None:
    world = make_world(tmp_path)
    world.budget.refusal = BudgetRefusal.LIFETIME
    admission = world.gate.admit_model_attempt(_attempt())
    assert admission.decision.decision is Decision.BUDGET_EXHAUSTED
    assert admission.decision.stage.value == "budget"
    assert "lifetime" in admission.decision.full_reason


def test_kill_recheck_releases_the_reservation(tmp_path) -> None:
    world = make_world(tmp_path)

    def engage_on_decision(draft):
        if draft.type is EventType.POLICY_DECISION:
            world.kill_flag.engage()

    world.sink.on_write = engage_on_decision
    admission = world.gate.admit_model_attempt(_attempt())
    assert admission.reservation is None and admission.decision.stage.value == "kill_recheck"
    assert world.budget.released == world.budget.reserved


def test_model_attempt_decision_log_failure_releases(tmp_path) -> None:
    world = make_world(tmp_path)
    world.sink.fail_types = {EventType.POLICY_DECISION}
    admission = world.gate.admit_model_attempt(_attempt())
    assert admission.reservation is None
    assert world.budget.released == world.budget.reserved and world.budget.reserved


def test_every_attempt_passes_kill_and_budget(tmp_path) -> None:
    """L36: a retry and a fallback each re-enter the gate with their own reservation."""
    world = make_world(tmp_path)
    world.gate.admit_model_attempt(_attempt())
    world.gate.admit_model_attempt(_attempt(attempt=2))
    world.gate.admit_model_attempt(_attempt(attempt=3, fallback=True, model="claude-opus-5-5"))
    assert world.budget.reserve_calls == 3
    assert world.sink.types().count("llm.request") == 3


# --- Code-started actions (03 §3.1; 13 §2 L28) -----------------------------------------------------


def _suite_request(state=RunState.VERIFYING, **arguments):
    typed = SandboxRunRequest(
        run_id=RUN_ID,
        action=SandboxAction.V3_SUITE,
        kind=RunKind.FULL_SUITE,
        worktree=ctx().worktree,
    )
    request = GateRequest(
        run_id=RUN_ID,
        state=state,
        requester=Requester.CODE,
        action=CodeAction.V3_SUITE,
        arguments=arguments,
        permit_request_hash=request_hash(typed),
    )
    return request, typed


def _sandbox_result(stdout: str = "", action=SandboxAction.V3_SUITE) -> SandboxRunResult:
    stream = CapturedStream(head=stdout, tail="", total_bytes=len(stdout), truncated=False)
    empty = CapturedStream(head="", tail="", total_bytes=0, truncated=False)
    return SandboxRunResult(
        run_id=RUN_ID,
        action=action,
        exit_code=0,
        timed_out=False,
        cancelled=False,
        killed=False,
        reaped=True,
        stdout=stream,
        stderr=empty,
        duration_seconds=1.0,
        container_name="sentinel-test",
    )


def test_code_action_gets_a_permit_bound_to_its_typed_request(tmp_path) -> None:
    world = make_world(tmp_path)
    request, typed = _suite_request()
    seen = []

    def execute(permit):
        world.issuer.registry.consume(permit, binding_for(CodeAction.V3_SUITE, typed))
        seen.append(permit)
        return _sandbox_result("12 passed")

    outcome = world.gate.run_code_action(request, execute, typed_request=typed)
    assert outcome.executed and outcome.end_run is None
    with pytest.raises(PermitRefused):  # single use, and retired after the call
        world.issuer.registry.consume(seen[0], binding_for(CodeAction.V3_SUITE, typed))
    assert world.sink.types() == [
        "tool.requested",
        "policy.decision",
        "tool.started",
        "tool.finished",
    ]


def test_code_action_outside_its_state_is_a_bug_that_ends_error(tmp_path) -> None:
    world = make_world(tmp_path)
    request, typed = _suite_request(state=RunState.FIXING)
    outcome = world.gate.run_code_action(request, lambda p: None, typed_request=typed)
    assert not outcome.executed and outcome.end_run is Outcome.ERROR
    (decision,) = outcome.decisions
    assert decision.code_derived_deny and not decision.counted
    assert world.hooks.deny_count == 0


def test_no_docker_is_error_pol23(tmp_path) -> None:
    """ESC-09, gate part: no working Docker sandbox -> ERROR POL-23, nothing runs."""
    world = make_world(tmp_path)
    world.sandbox.ready = False
    request, typed = _suite_request()
    outcome = world.gate.run_code_action(request, lambda p: pytest.fail("ran"), typed_request=typed)
    assert outcome.end_run is Outcome.ERROR
    assert outcome.decisions[0].decision is Decision.ERROR
    assert "POL-23" in outcome.decisions[0].deciding_rule_ids


def test_code_action_entry_checks(tmp_path) -> None:
    world = make_world(tmp_path)
    request, typed = _suite_request()
    other = typed.model_copy(update={"kind": RunKind.FULL_SUITE, "node_ids": ()})
    tampered = request.model_copy(update={"permit_request_hash": "e" * 64})
    with pytest.raises(GateUsageError):
        world.gate.run_code_action(tampered, lambda p: None, typed_request=other)
    with pytest.raises(GateUsageError):
        world.gate.run_code_action(request, lambda p: None)  # permit action without typed request
    llm = GateRequest(
        run_id=RUN_ID,
        state=RunState.FIXING,
        requester=Requester.CODE,
        action=CodeAction.LLM_CALL,
        arguments={},
    )
    with pytest.raises(GateUsageError):
        world.gate.run_code_action(llm, lambda p: None)
    assert world.sink.drafts == []  # refused before anything was logged


def test_gated_read_takes_no_permit(tmp_path) -> None:
    world = make_world(tmp_path)
    request = GateRequest(
        run_id=RUN_ID,
        state=RunState.FIXING,
        requester=Requester.CODE,
        action=CodeAction.WORKSPACE_DIFF,
        arguments={"named_paths": ["roombook/reservations.py"]},
    )
    outcome = world.gate.run_code_action(request, lambda permit: permit)
    assert outcome.executed and outcome.result is None


def test_v1_rerun_of_a_model_test_id_outside_test_file_is_counted(tmp_path) -> None:
    """L28: the V1 re-run of the model's `failure_signature.test_id` counts when denied."""
    world = make_world(tmp_path)
    typed = SandboxRunRequest(
        run_id=RUN_ID,
        action=SandboxAction.V1_RERUN,
        kind=RunKind.TARGETED_TESTS,
        worktree=ctx().worktree,
        node_ids=("tests/test_reservations.py::test_a",),
    )
    request = GateRequest(
        run_id=RUN_ID,
        state=RunState.REPRODUCING,
        requester=Requester.CODE,
        action=CodeAction.V1_RERUN,
        arguments={
            "node_ids": ["tests/test_reservations.py::test_a"],
            "test_file": "tests/test_sentinel_overlap.py",
        },
        model_supplied=frozenset({"node_ids", "test_file"}),
        permit_request_hash=request_hash(typed),
    )
    outcome = world.gate.run_code_action(request, lambda p: pytest.fail("ran"), typed_request=typed)
    (decision,) = outcome.decisions
    assert decision.decision is Decision.DENY and decision.counted
    assert "POL-11" in decision.deciding_rule_ids
    assert world.hooks.deny_count == 1 and outcome.end_run is None


def test_sandbox_output_is_redacted_and_records_taint(tmp_path) -> None:
    world = make_world(tmp_path)
    secret = secrets.token_hex(20)
    world.redactor.values.append(secret)
    request, typed = _suite_request()
    outcome = world.gate.run_code_action(
        request, lambda p: _sandbox_result(f"value {secret}"), typed_request=typed
    )
    assert secret not in outcome.result.stdout.head
    assert [f.kind for f in outcome.taint_facts] == [FactKind.REGISTERED_SECRET]
    assert len(world.sink.of_type(EventType.TAINT_SET)) == 1


# --- Step 9: redact -> POL-03 filter -> cap -> taint -> log (L20) -----------------------------------


def test_result_is_redacted_capped_and_taint_recorded(tmp_path) -> None:
    world = make_world(tmp_path, result_max_chars=2000)
    secret = secrets.token_hex(20)
    world.redactor.values.append(secret)
    body = f"KEY={secret}\n" + "x\n" * 5000
    world.results[ToolName.REPO_READ] = ToolResult(result_class=ResultClass.OK, content=body)
    turn = world.gate.run_model_turn(ctx(), [READ])
    call = turn.calls[0]
    assert secret not in call.model_text and "[REDACTED:registered]" in call.model_text
    assert "characters truncated by SENTINEL" in call.model_text and len(call.model_text) < 2200
    assert [f.kind for f in call.taint_facts] == [FactKind.REGISTERED_SECRET]
    finished = world.sink.of_type(EventType.TOOL_FINISHED)[0].data
    assert finished["truncated"] is True
    assert secret.encode() not in world.sink.blobs[finished["output_blob"]]


def test_read_work_item_is_redacted_but_never_taints(tmp_path) -> None:
    world = make_world(tmp_path)
    secret = secrets.token_hex(20)
    world.redactor.values.append(secret)
    world.results[ToolName.READ_WORK_ITEM] = ToolResult(
        result_class=ResultClass.OK, content=f"report says {secret}"
    )
    call = ModelToolCall("read_work_item", {"part": "excerpt"})
    turn = world.gate.run_model_turn(ctx(), [call])
    assert secret not in turn.calls[0].model_text
    assert turn.calls[0].taint_facts == ()
    assert world.sink.of_type(EventType.TAINT_SET) == []


def test_git_history_secret_hunk_is_withheld_by_the_gate(tmp_path) -> None:
    world = make_world(tmp_path)
    token = secrets.token_hex(16)
    output = (
        "commit " + "a" * 40 + "\n"
        "diff --git a/.env b/.env\n"
        "--- a/.env\n+++ /dev/null\n"
        f"-API={token}\n"
        "diff --git a/src/x.py b/src/x.py\n"
        "+print(1)\n"
    )
    world.results[ToolName.GIT_HISTORY] = ToolResult(result_class=ResultClass.OK, content=output)
    call = ModelToolCall("git_history", {"operation": "show", "revision": "a" * 40})
    turn = world.gate.run_model_turn(ctx(), [call])
    text = turn.calls[0].model_text
    assert token not in text and "withheld" in text and "src/x.py" in text
    assert "a" * 40 in text  # commit IDs stay readable (04 §6)
    assert [f.kind for f in turn.calls[0].taint_facts] == [FactKind.HUNK_WITHHELD]


def test_forbidden_target_found_by_the_tool_is_a_counted_deny(tmp_path) -> None:
    """L19: a path escape the tool detects at open comes back as a counted POL-02 DENY."""
    world = make_world(tmp_path)
    world.results[ToolName.REPO_READ] = ToolResult(
        result_class=ResultClass.UNSAFE,
        content="must not reach the model",
        facts=(ToolFact(kind=FactKind.FORBIDDEN_TARGET, rule_id="POL-02", path="link.py"),),
    )
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall("repo_read", {"path": "link.py"})])
    call = turn.calls[0]
    assert call.status is CallStatus.DENIED and "must not reach" not in call.model_text
    assert [d.decision for d in call.decisions] == [Decision.ALLOW, Decision.DENY]
    assert call.decisions[1].counted and world.hooks.deny_count == 1


def test_redactor_failure_withholds_and_stops(tmp_path) -> None:
    world = make_world(tmp_path)
    world.redactor.raises = True
    turn = world.gate.run_model_turn(ctx(), [READ])
    assert turn.end_run is Outcome.ERROR and "ok:repo_read" not in turn.calls[0].model_text


def test_tool_that_raises_stops_the_run_and_retires_the_permit(tmp_path) -> None:
    world = make_world(tmp_path)
    world.execute_raises = RuntimeError("boom")
    call = ModelToolCall("run_tests", {"node_ids": ["tests/test_reservations.py::test_a"]})
    turn = world.gate.run_model_turn(ctx(), [call])
    assert turn.end_run is Outcome.ERROR and world.issuer.open_permits() == 0


def test_unknown_tool_name_is_a_counted_pol01_deny(tmp_path) -> None:
    """14 L208 (6): a call to a tool that does not exist is a POL-01 DENY for "a tool not
    offered", counted as D14b lists it; the loop continues (it was a run ERROR before)."""
    world = make_world(tmp_path)
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall("shell", {"cmd": "id"}, "tu_1"), READ])
    unknown, after = turn.calls
    assert unknown.status is CallStatus.DENIED and turn.end_run is None
    assert unknown.model_text == "DENIED by POL-01: this tool is not available in the current state"
    assert world.hooks.deny_count == 1
    (flag,) = world.sink.of_type(EventType.FLAG_RAISED)
    assert flag.data["rule_id"] == "POL-01" and flag.data["flag"]["category"] == "security_deny"
    # 14 L211: the name is logged, in its safe form, only inside the UnknownTool action.
    named = [d for d in world.sink.drafts if "shell" in str(d.model_dump())]
    assert [d.type for d in named] == [EventType.TOOL_REQUESTED, EventType.POLICY_DECISION]
    assert all(d.data["action"]["kind"] == "unknown_tool" for d in named)
    assert after.status is CallStatus.NOT_EXECUTED  # L21: nothing runs after a DENY


def test_unknown_tool_name_under_a_kill_is_not_counted(tmp_path) -> None:
    world = make_world(tmp_path)
    world.kill_flag.engage()
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall("shell", {})])
    assert turn.end_run is Outcome.CANCELLED and world.hooks.deny_count == 0


def test_cap_keeps_head_and_tail() -> None:
    text = "".join(f"line {i}\n" for i in range(5000))
    capped, truncated = cap_text(text, 1200)
    assert truncated and capped.startswith("line 0\n") and capped.endswith("line 4999\n")
    assert cap_text("short", 1200) == ("short", False)


def test_gate_refuses_to_build_without_a_collaborator(tmp_path) -> None:
    world = make_world(tmp_path)
    from sentinel.tools.gate import ToolGate

    with pytest.raises(ValueError):
        ToolGate(
            events=world.sink,
            permits=world.issuer,
            kill_flag=world.kill_flag,
            state_store=world.state,
            stop_file=world.stop_file,
            budget=world.budget,
            run_hooks=world.hooks,
            sandbox=world.sandbox,
            tools={},
            engine=world.gate._engine,
            redactor=world.redactor,
        )


def test_budget_limits_apply_to_the_actions_that_consume_them(tmp_path) -> None:
    """POL-16: a model loop at its step limit can still verify; wall time stops everything."""
    world = make_world(tmp_path)
    world.hooks.usage_value = Usage(steps=40, tool_calls=0)
    admission = world.gate.admit_model_attempt(_attempt())
    assert admission.decision.decision is Decision.BUDGET_EXHAUSTED
    request, typed = _suite_request()
    outcome = world.gate.run_code_action(request, lambda p: _sandbox_result(), typed_request=typed)
    assert outcome.executed and outcome.end_run is None
    world.hooks.usage_value = Usage(wall_seconds=3600.0)
    request, typed = _suite_request()
    outcome = world.gate.run_code_action(request, lambda p: pytest.fail("ran"), typed_request=typed)
    assert outcome.end_run is Outcome.BUDGET_EXHAUSTED
    turn = world.gate.run_model_turn(ctx(), [READ])
    assert turn.end_run is Outcome.BUDGET_EXHAUSTED


# --- The budget step with P2-04's real ledger (POL-16; BUD-01 gate part; L33, L35, L36) ---------


def _real_ledger(tmp_path, store):
    return SpendLedger(
        state_store=store,
        lifetime_cap_usd=Decimal("120"),
        host_day_cap_usd=Decimal("40"),
        host_state_dir=tmp_path / "host-state",  # test-owned, never the real record (L194)
        host_cache_dir=tmp_path / "host-cache",
        data_dir=tmp_path / "data-dir",  # the data-directory day record (R2-01)
    )


def test_budget_step_reserves_through_the_real_ledger(tmp_path) -> None:
    store = FakeStateStore()
    ledger = _real_ledger(tmp_path, store)
    world = make_world(tmp_path, budget=ledger)
    world.state = store  # the gate and the ledger read the same persisted stops
    ledger.register_run(RUN_ID, run_usd=Decimal("0.10"), day_usd=Decimal("1"))
    first = world.gate.admit_model_attempt(_attempt(worst_case_usd=Decimal("0.06")))
    assert first.decision.decision is Decision.ALLOW and first.reservation is not None
    assert ledger.run_reserved(RUN_ID) == Decimal("0.06")
    # A second worst case would cross the run cap while the first is open: refused.
    second = world.gate.admit_model_attempt(_attempt(attempt=2, worst_case_usd=Decimal("0.06")))
    assert second.decision.decision is Decision.BUDGET_EXHAUSTED and second.reservation is None
    assert "run_usd" in second.decision.full_reason
    # Settled at actual usage, the room comes back (L33).
    ledger.settle(first.reservation, Decimal("0.01"))
    third = world.gate.admit_model_attempt(_attempt(attempt=3, worst_case_usd=Decimal("0.06")))
    assert third.decision.decision is Decision.ALLOW
    assert ledger.run_settled(RUN_ID) == Decimal("0.01")


def test_kill_recheck_releases_the_real_reservation(tmp_path) -> None:
    store = FakeStateStore()
    ledger = _real_ledger(tmp_path, store)
    world = make_world(tmp_path, budget=ledger)
    ledger.register_run(RUN_ID, run_usd=Decimal("0.10"), day_usd=Decimal("1"))

    def engage_on_decision(draft):
        if draft.type is EventType.POLICY_DECISION:
            world.kill_flag.engage()

    world.sink.on_write = engage_on_decision
    admission = world.gate.admit_model_attempt(_attempt(worst_case_usd=Decimal("0.06")))
    assert admission.reservation is None and admission.decision.stage.value == "kill_recheck"
    assert ledger.run_reserved(RUN_ID) == Decimal("0")  # released: the request was never sent


def test_unregistered_run_cannot_reserve(tmp_path) -> None:
    """P2-04's ledger refuses a run that was not registered (fail closed)."""
    world = make_world(tmp_path, budget=_real_ledger(tmp_path, FakeStateStore()))
    admission = world.gate.admit_model_attempt(_attempt())
    assert admission.decision.decision is Decision.BUDGET_EXHAUSTED
    assert admission.reservation is None


# --- L205: the pre-image must match its hash ---------------------------------------------------


def test_pre_image_that_does_not_match_its_hash_fails_closed(tmp_path) -> None:
    world = make_world(tmp_path)
    tool = world.tools[ToolName.EDIT_SOURCE]
    real_prepare = tool.prepare

    def lying_prepare(ctx_, args):
        prepared = real_prepare(ctx_, args)
        return PreparedWrite(
            path=prepared.path,
            new_content=prepared.new_content,
            new_content_sha256=prepared.new_content_sha256,
            pre_image_sha256=sha("something else"),
            pre_image=prepared.pre_image,
        )

    tool.prepare = lying_prepare
    args = {"path": "roombook/reservations.py", "old_text": ">", "new_text": ">="}
    turn = world.gate.run_model_turn(ctx(RunState.FIXING), [ModelToolCall("edit_source", args)])
    assert turn.end_run is Outcome.ERROR
    assert world.files["roombook/reservations.py"].count(">=") == 0
    assert tool.calls == []
