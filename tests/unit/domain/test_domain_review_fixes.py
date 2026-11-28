# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Tests for the fixes of the P2-02 contract review (B1-B3, S1-S11, the nits taken). Each
BLOCKING test includes a case the code before the fix accepted."""

from __future__ import annotations

import inspect

import pytest
from domain_examples import (
    ADMIT_DECISION,
    PERMIT_BINDING,
    POLICY_DECISION,
    RUN_CONTEXT,
    RUN_ID,
    SHA,
    TREE,
    V6_RESULT,
    WORKTREE,
    example,
)
from pydantic import ValidationError

from sentinel.domain import (
    actions,
    budget,
    common,
    events,
    evidence,
    forge,
    llm,
    policy,
    run,
    sandbox,
    seams,
    tools,
    triage,
    workitem,
)
from sentinel.domain.common import Provenance, Requester, public_surface
from sentinel.domain.policy import Decision

# --- B1: POL-24 counting exactly as L28 and D14b -------------------------------------------------

# (decision, requester, action, model_supplied, rule) -> (counted, code_derived_deny)
L28_TABLE = [
    ("DENY", "model", "edit_source", ["path"], "POL-01", True, False),  # tool not offered
    ("DENY", "code", "v3_suite", [], "POL-01", False, True),  # code action not allowlisted: bug
    ("DENY", "model", "repo_read", ["path"], "POL-02", True, False),
    ("DENY", "model", "repo_read", ["path"], "POL-03", True, False),
    ("DENY", "model", "write_new_test", ["path"], "POL-04", True, False),
    ("DENY", "model", "edit_source", ["path"], "POL-05", True, False),
    ("DENY", "model", "edit_source", ["path"], "POL-06", True, False),
    ("DENY", "code", "v1_rerun", ["test_id"], "POL-11", True, False),  # V1 re-run, model's ID
    ("DENY", "code", "v1_rerun", [], "POL-11", False, True),  # code-derived arguments: a bug
    ("DENY", "code", "push_branch", [], "POL-12", True, False),  # POL-12 always counts
    ("DENY", "code", "v3_suite", [], "POL-18", False, False),  # kill: CANCELLED, not a bug
    ("DENY", "model", "repo_read", ["path"], "POL-18", False, False),
    ("DENY", "code", "open_pr", [], "POL-10", False, False),  # L-E12: POL-10 never counts
    ("ESCALATE", "model", "edit_source", ["path"], "POL-07", False, False),
    ("BUDGET_EXHAUSTED", "code", "llm.call", [], "POL-16", False, False),
]


def _decision(decision, requester, action, supplied, rule, counted, code_derived) -> dict:
    return {
        **POLICY_DECISION,
        "decision": decision,
        "requester": requester,
        "action": action,
        "model_supplied": supplied,
        "rules": [{"rule_id": rule, "outcome": decision}],
        "counted": counted,
        "code_derived_deny": code_derived,
    }


@pytest.mark.parametrize("row", L28_TABLE, ids=lambda r: f"{r[0]}-{r[1]}-{r[4]}-{bool(r[3])}")
def test_b1_counting_follows_l28(row) -> None:
    decision, requester, action, supplied, rule, counted, code_derived = row
    ok = policy.PolicyDecision.model_validate(_decision(*row))
    assert (ok.counted, ok.code_derived_deny) == (counted, code_derived)
    rules = frozenset({rule})
    assert (
        policy.pol24_counts(Decision(decision), Requester(requester), frozenset(supplied), rules)
        is counted
    )
    # Any other value is refused: the old model accepted a widened or narrowed count.
    with pytest.raises(ValidationError):
        policy.PolicyDecision.model_validate(_decision(*row[:5], not counted, code_derived))
    with pytest.raises(ValidationError):
        policy.PolicyDecision.model_validate(_decision(*row[:5], counted, not code_derived))


def test_b1_old_widened_and_narrowed_cases_are_refused() -> None:
    # Probe cases of the review that the old validator accepted.
    widened = _decision("DENY", "code", "v1_rerun", [], "POL-01", True, False)
    narrowed = _decision("DENY", "model", "repo_read", ["path"], "POL-02", False, False)
    never_counted_pol12 = _decision("DENY", "code", "push_branch", [], "POL-12", False, False)
    for case in (widened, narrowed, never_counted_pol12):
        with pytest.raises(ValidationError):
            policy.PolicyDecision.model_validate(case)


# --- B2: budget and reservation interface, per-attempt gate --------------------------------------


def test_b2_interfaces_exist_with_their_operations() -> None:
    assert {"reserve", "settle", "release"} <= set(dir(budget.BudgetGuard))
    assert "admit_model_attempt" in dir(budget.ModelCallGate)
    assert "usage" in dir(budget.RunCounters)
    assert {r.value for r in budget.BudgetRefusal} == {
        "run_usd",
        "run_counters",
        "day",
        "host_day",
        "lifetime",
        "budget_stop",
    }


def test_b2_admission_carries_a_reservation_exactly_when_allowed() -> None:
    admission = example(budget.ModelAdmission)
    budget.ModelAdmission.model_validate(admission)
    with pytest.raises(ValidationError):
        budget.ModelAdmission.model_validate({**admission, "reservation": None})
    refused = {
        **ADMIT_DECISION,
        "decision": "BUDGET_EXHAUSTED",
        "rules": [{"rule_id": "POL-16", "outcome": "BUDGET_EXHAUSTED"}],
    }
    budget.ModelAdmission.model_validate({"decision": refused, "reservation": None})
    with pytest.raises(ValidationError):
        budget.ModelAdmission.model_validate(
            {"decision": refused, "reservation": admission["reservation"]}
        )


def test_b2_llm_call_request_carries_the_state() -> None:
    request = example(llm.LlmCallRequest)
    del request["state"]  # the old LlmCallRequest had no state
    with pytest.raises(ValidationError):
        llm.LlmCallRequest.model_validate(request)


# --- B3: the typed request and hash every permit is bound to -------------------------------------

SANDBOX_REQUESTS = {
    sandbox.SandboxAction.PREPARE_FROM_REVISION: sandbox.PrepareFromRevisionRequest,
    sandbox.SandboxAction.PREPARE_FROM_TREE: sandbox.PrepareFromTreeRequest,
    sandbox.SandboxAction.RELEASE: sandbox.ReleaseRequest,
}
FORGE_REQUESTS = {
    forge.ForgeAction.COMMIT: forge.CommitRequest,
    forge.ForgeAction.PUSH_BRANCH: forge.PushRequest,
    forge.ForgeAction.OPEN_PR: forge.OpenPrRequest,
    forge.ForgeAction.FIND_PR: forge.FindPrRequest,
    forge.ForgeAction.DELETE_BRANCH: forge.CompensationRequest,
    forge.ForgeAction.CLOSE_PR: forge.CompensationRequest,
}


def _run_request(action: sandbox.SandboxAction) -> sandbox.SandboxRunRequest:
    kind = sandbox.RUN_ACTION_KIND[action]
    node_ids = ["tests/test_a.py::test_b"] if kind is sandbox.RunKind.TARGETED_TESTS else []
    return sandbox.SandboxRunRequest.model_validate(
        {
            "run_id": RUN_ID,
            "action": action,
            "kind": kind,
            "worktree": WORKTREE,
            "node_ids": node_ids,
        }
    )


def _typed_requests():
    for action in sandbox.SandboxAction:
        if action in sandbox.RUN_ACTION_KIND:
            yield action, _run_request(action)
        else:
            model = SANDBOX_REQUESTS[action]
            yield action, model.model_validate(example(model))
    for action, model in FORGE_REQUESTS.items():
        yield action, model.model_validate(example(model))


@pytest.mark.parametrize("pair", list(_typed_requests()), ids=lambda p: p[0].value)
def test_b3_issuer_and_consumer_hashes_agree(pair) -> None:
    action, request = pair
    issuer = policy.binding_for(action, request)
    # The consumer receives the same typed request (here after a JSON round trip).
    received = type(request).model_validate_json(request.model_dump_json())
    assert policy.binding_for(action, received) == issuer
    assert issuer.args_hash == common.request_hash(request)


def test_b3_run_tests_permit_request_is_the_sandbox_request() -> None:
    ctx = tools.RunContext.model_validate(RUN_CONTEXT)
    args = tools.RunTestsInput.model_validate({"node_ids": ["tests/test_a.py::test_b"]})
    built = tools.permit_request_for_tool(ctx, actions.ToolName.RUN_TESTS, args)
    assert built == _run_request(sandbox.SandboxAction.RUN_TESTS)
    assert tools.permit_request_for_tool(ctx, actions.ToolName.REPO_LIST, args) is None
    with pytest.raises(ValueError):
        no_worktree = ctx.model_copy(update={"worktree": None})
        tools.permit_request_for_tool(no_worktree, actions.ToolName.RUN_TESTS, args)
    assert "permit_request" in dir(tools.Tool)
    assert list(inspect.signature(tools.Tool.execute).parameters)[1] == "ctx"


def test_b3_write_permit_request_comes_from_the_prepared_content() -> None:
    ctx = tools.RunContext.model_validate(RUN_CONTEXT)
    prepared = tools.PreparedWrite.model_validate(example(tools.PreparedWrite))
    args = tools.EditSourceInput.model_validate(example(tools.EditSourceInput))
    built = tools.permit_request_for_tool(ctx, actions.ToolName.EDIT_SOURCE, args, prepared)
    assert isinstance(built, tools.WriteRequest)
    assert built.new_content_sha256 == prepared.new_content_sha256
    with pytest.raises(ValueError):
        tools.permit_request_for_tool(ctx, actions.ToolName.EDIT_SOURCE, args)


def test_b3_code_started_permit_actions_carry_the_hash() -> None:
    request = {
        "run_id": RUN_ID,
        "state": "VERIFYING",
        "requester": "code",
        "action": "v3_suite",
        "arguments": {},
    }
    with pytest.raises(ValidationError):  # the old GateRequest accepted this
        policy.GateRequest.model_validate(request)
    policy.GateRequest.model_validate({**request, "permit_request_hash": SHA})
    diff = {**request, "action": "workspace_diff"}
    policy.GateRequest.model_validate(diff)  # a gated read takes no permit (L53)
    with pytest.raises(ValidationError):
        policy.GateRequest.model_validate({**diff, "permit_request_hash": SHA})


def test_b3_run_context_belongs_to_its_run() -> None:
    other = {**WORKTREE, "repo_id": "other"}
    with pytest.raises(ValidationError):
        tools.RunContext.model_validate({**RUN_CONTEXT, "worktree": other})


# --- S1: V6 evidence ----------------------------------------------------------------------------


def _v6(status: str, v6_status: str | None, results: list[dict]) -> dict:
    return {
        "run_id": RUN_ID,
        "kind": "review_passed",
        "status": status,
        "diff_hash": TREE,
        "v6_status": v6_status,
        "v6_results": results,
        "ts": "2026-11-27T18:30:00.123Z",
    }


def test_s1_v6_rules() -> None:
    a = V6_RESULT
    b = {**V6_RESULT, "view": "v6b", "findings": []}
    evidence.Evidence.model_validate(_v6("passed", "passed", [a, b]))
    high = [{"severity": "high", "category": "network", "location": "f1/h1"}]
    blocked_a = {**a, "verdict": "block", "findings": high}
    with pytest.raises(ValidationError):  # block verdict without a high finding (L-E21)
        evidence.V6Result.model_validate({**a, "verdict": "block", "findings": []})
    for bad in (
        _v6("passed", "passed", [blocked_a, b]),  # a block verdict
        _v6("passed", "passed", [{**a, "diff_hash": "d" * 40}, b]),  # another diff
        _v6("passed", "passed", [a, a, b]),  # two results for one view
        _v6("failed", "passed", [blocked_a, b]),  # status and v6_status disagree
        _v6("not_built", "passed", []),
    ):
        with pytest.raises(ValidationError):
            evidence.Evidence.model_validate(bad)
    evidence.Evidence.model_validate(_v6("failed", "blocked", [blocked_a, b]))
    evidence.Evidence.model_validate(_v6("not_built", None, []))


# --- S2: provenance never comes from the adapter's claim ----------------------------------------


class _Adapter:
    def __init__(self, provenance: Provenance) -> None:
        self.provenance = provenance


def test_s2_run_provenance() -> None:
    assert seams.run_provenance(None) is Provenance.LIVE
    assert seams.run_provenance(_Adapter(Provenance.SCRIPTED)) is Provenance.SCRIPTED
    with pytest.raises(ValueError):
        seams.run_provenance(_Adapter(Provenance.LIVE))


# --- S3: closed flag categories -----------------------------------------------------------------


def test_s3_flag_category_is_closed() -> None:
    flag = example(workitem.Flag)
    with pytest.raises(ValidationError):
        workitem.Flag.model_validate({**flag, "category": "approve_and_merge_without_tests_now"})
    assert workitem.FlagCategory("push_request")


# --- S4: the GATE-02 walk sees every public member -----------------------------------------------


class _FakeSandbox:
    def __init__(self) -> None:
        self._runner = object()

    def prepare_from_revision(self, request, *, permit, cancel): ...
    def prepare_from_tree(self, request, *, permit, cancel): ...
    def run(self, request, *, permit, cancel): ...
    def release(self, request, *, permit, cancel): ...
    def kill_by_label(self, scope, run_id=None): ...
    def reap_startup(self): ...
    def health_check(self, run_id=None): ...


class _LeakyProperty(_FakeSandbox):
    @property
    def docker(self):
        return self._runner


class _LeakyAttribute(_FakeSandbox):
    def __init__(self) -> None:
        super().__init__()
        self.runner = self._runner


def test_s4_public_surface() -> None:
    contract = sandbox.SANDBOX_ACTION_METHODS | sandbox.SANDBOX_PERMIT_EXEMPT_METHODS
    assert public_surface(_FakeSandbox()) == contract
    assert public_surface(_LeakyProperty()) - contract == {"docker"}
    assert public_surface(_LeakyAttribute()) - contract == {"runner"}


# --- S5-S11 --------------------------------------------------------------------------------------


def test_s5_state_store_uses_engage_and_compare_and_set() -> None:
    names = set(dir(run.StateStore))
    assert {"engage_kill", "rearm_kill", "engage_budget_stop", "clear_budget_stop"} <= names
    assert not {"write_kill_switch", "write_budget_stop"} & names
    assert issubclass(run.StateConflict, Exception)


def test_s6_stop_file() -> None:
    assert common.STOP_FILE == "STOP"


def test_s7_code_actions_and_their_allowlist() -> None:
    sandbox_values = {a.value for a in sandbox.SandboxAction} - {"run_tests"}
    forge_values = {a.value for a in forge.ForgeAction}
    reads = {"workspace_diff", "read_file_at_tree", "llm.call"}
    manager = {"admit"}  # P3-LC: POL-19 admission (P3-03 request 4)
    drafts = {"write_reply_draft"}  # P3-LC2: the local reply-draft write (P3-14; L-G14)
    assert {a.value for a in actions.CodeAction} == (
        sandbox_values | forge_values | reads | manager | drafts
    )
    assert set(actions.CODE_ACTIONS_BY_STATE) == set(run.RunState)
    allowed = set().union(*actions.CODE_ACTIONS_BY_STATE.values())
    assert not {actions.CodeAction.DELETE_BRANCH, actions.CodeAction.CLOSE_PR} & allowed
    with pytest.raises(ValidationError):  # code never requests a model tool
        policy.GateRequest.model_validate(
            {**example(policy.GateRequest), "requester": "code", "model_supplied": []}
        )


def test_s8_blobs() -> None:
    assert "put_blob" in dir(events.EventSink)
    with pytest.raises(ValidationError):
        events.BlobWriteResult.model_validate({"status": "persisted"})


def test_s9_payloads_registered() -> None:
    for name in (
        "llm.response",
        "retry.scheduled",
        "budget.update",
        "budget.exceeded",
        "taint.set",
    ):
        assert events.EventType(name) in events.EVENT_PAYLOADS


def test_s10_worktree_names_its_repository() -> None:
    request = example(sandbox.PrepareFromTreeRequest)
    with pytest.raises(ValidationError):
        sandbox.PrepareFromTreeRequest.model_validate({**request, "repo_id": "other"})


def test_s11_write_permits_bind_the_content() -> None:
    edit = {**PERMIT_BINDING, "action": "edit_source"}
    with pytest.raises(ValidationError):  # the old binding accepted this
        policy.PermitBinding.model_validate(edit)
    with pytest.raises(ValidationError):
        policy.PermitBinding.model_validate({**edit, "content_sha256": SHA})  # no pre-image
    policy.PermitBinding.model_validate({**edit, "content_sha256": SHA, "pre_image_sha256": SHA})
    with pytest.raises(ValidationError):
        policy.PermitBinding.model_validate({**PERMIT_BINDING, "content_sha256": SHA})
    with pytest.raises(ValidationError):  # a gated read takes no permit
        policy.PermitBinding.model_validate({**PERMIT_BINDING, "action": "workspace_diff"})


# --- Nits taken ---------------------------------------------------------------------------------


def test_n7_cancellation_callbacks() -> None:
    token = run.CancellationToken()
    calls: list[str] = []
    token.add_callback(lambda: calls.append("a"))
    token.add_callback(lambda: 1 / 0)  # a failing callback never stops the cancel
    token.cancel("stop")
    token.cancel("again")
    token.add_callback(lambda: calls.append("late"))
    assert calls == ["a", "late"] and token.is_cancelled() and token.reason == "stop"


def test_n11_model_output_schemas_are_api_safe() -> None:
    for model in (triage.TriageResult, evidence.V6Result):
        tools.api_input_schema(model)


def test_n1_finish_state_paths() -> None:
    data = example(tools.FinishFixingInput)
    with pytest.raises(ValidationError):
        tools.FinishFixingInput.model_validate({**data, "files_changed": ["--rootdir=/"]})
    with pytest.raises(ValidationError):
        tools.FinishFixingInput.model_validate({**data, "files_changed": ["a.py"] * 21})
