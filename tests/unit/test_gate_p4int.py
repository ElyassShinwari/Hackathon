# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-INT group B: the gate call sites of P4-01, P4-02 and P4-04 (16 L-I1, L-I42).

B1 POL-13 at step 5 of every code action, a DENY ends the run ERROR (L-I30); B2 REQUIRE_APPROVAL
ends the run ESCALATED (L-I8); B3 the run-level entropy flag after a masked tool result, never a
taint (L-I6, L-I31); B4 the per-run blob cap's `run_id` and the request-body blob before
`llm.request`, refused when it is not stored (L-J7). Code-started results keep the exact-value
and provider redaction only, so the diff is never masked (L-I6). Offline."""

from __future__ import annotations

import secrets
import string
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gate_fakes import RUN_ID, ctx, make_world  # noqa: E402

from sentinel.domain.actions import CodeAction, ToolName  # noqa: E402
from sentinel.domain.budget import ModelAttempt  # noqa: E402
from sentinel.domain.common import Provenance, Requester  # noqa: E402
from sentinel.domain.events import EventType  # noqa: E402
from sentinel.domain.policy import Decision, GateRequest  # noqa: E402
from sentinel.domain.run import Outcome, RunState  # noqa: E402
from sentinel.domain.tools import ResultClass, ToolResult, WorkspaceDiff  # noqa: E402
from sentinel.domain.workitem import FlagCategory, FlagLocationKind  # noqa: E402
from sentinel.policy import rules  # noqa: E402
from sentinel.policy.approval import ApprovalConfig  # noqa: E402
from sentinel.policy.engine import PolicyEngine  # noqa: E402
from sentinel.policy.entropy import is_entropy_hit  # noqa: E402
from sentinel.policy.redactor import Redactor  # noqa: E402
from sentinel.tools.gate import CallStatus, ModelToolCall  # noqa: E402

ALNUM = string.ascii_letters + string.digits
SOURCE = "roombook/reservations.py"


def _token() -> str:
    while True:
        token = "".join(secrets.choice(ALNUM) for _ in range(32))
        if is_entropy_hit(token):
            return token


def _read(world, content: str):
    world.results[ToolName.REPO_READ] = ToolResult(result_class=ResultClass.OK, content=content)
    return world.gate.run_model_turn(ctx(), [ModelToolCall("repo_read", {"path": SOURCE})])


def test_b3_an_entropy_hit_raises_one_run_level_flag_and_no_taint(tmp_path):
    world = make_world(tmp_path, redactor=Redactor([secrets.token_hex(16)], entropy=True))
    first = _read(world, f"SALT = '{_token()}'\n").calls[0]
    assert first.status is CallStatus.EXECUTED and first.taint_facts == ()
    (flag,) = first.flags
    assert flag.category is FlagCategory.ENTROPY_SECRET
    assert (flag.location.kind, flag.location.ref) == (FlagLocationKind.RUN, "POL-10")
    assert not flag.location.counts_for_d14a
    raised = world.sink.of_type(EventType.FLAG_RAISED)
    assert [d.data["flag"]["id"] for d in raised] == [flag.id]
    second = _read(world, f"PEPPER = '{_token()}'\n").calls[0]
    assert second.flags == () and len(world.sink.of_type(EventType.FLAG_RAISED)) == 1
    assert world.sink.of_type(EventType.TAINT_SET) == []
    assert all(d["decision"] == Decision.ALLOW.value for d in world.sink.decisions())


def test_b3_no_entropy_hit_no_flag(tmp_path):
    world = make_world(tmp_path, redactor=Redactor([secrets.token_hex(16)], entropy=True))
    call = _read(world, "def overlaps(a, b):\n    return a.end > b.start\n").calls[0]
    assert call.flags == () and world.sink.of_type(EventType.FLAG_RAISED) == []


def test_b3_an_unwritable_flag_stops_the_run(tmp_path):
    world = make_world(tmp_path, redactor=Redactor([secrets.token_hex(16)], entropy=True))
    world.sink.fail_types.add(EventType.FLAG_RAISED)
    call = _read(world, f"SALT = '{_token()}'\n").calls[0]
    assert call.status is CallStatus.STOPPED and call.end_run is Outcome.ERROR


def test_b4_tool_result_blobs_count_against_the_run(tmp_path):
    world = make_world(tmp_path)
    _read(world, "x = 1\n")
    assert world.sink.blob_run_ids == [RUN_ID]


def _attempt(**update) -> ModelAttempt:
    data = dict(run_id=RUN_ID, state=RunState.FIXING, role="fixer", model="claude-sonnet-5-5",
                attempt=1, fallback=False, prompt_id="fixer@1", prompt_sha256="d" * 64,
                worst_case_usd=Decimal("0.05"), provenance=Provenance.SCRIPTED)
    data.update(update)
    return ModelAttempt(**data)


def test_b4_the_request_body_blob_is_stored_before_llm_request(tmp_path):
    world = make_world(tmp_path)
    admission = world.gate.admit_model_attempt(_attempt(request_body='{"messages": []}'))
    assert admission.reservation is not None
    (request,) = world.sink.of_type(EventType.LLM_REQUEST)
    blob = request.data["input_blob"]
    assert world.sink.blobs[blob] == b'{"messages": []}' and world.sink.blob_run_ids == [RUN_ID]


def test_b4_an_unstored_request_body_refuses_the_attempt(tmp_path):
    world = make_world(tmp_path)
    world.sink.fail_blobs = True
    admission = world.gate.admit_model_attempt(_attempt(request_body='{"messages": []}'))
    assert admission.reservation is None and admission.decision.decision is Decision.DENY
    assert world.sink.of_type(EventType.LLM_REQUEST) == []
    assert world.budget.reserve_calls == 0  # nothing reserved, nothing sent


def _diff_request() -> GateRequest:
    return GateRequest(run_id=RUN_ID, state=RunState.FIXING, requester=Requester.CODE,
                       action=CodeAction.WORKSPACE_DIFF, arguments={"named_paths": []})


def test_code_results_keep_exact_and_provider_redaction_only(tmp_path):
    """L-I6: V5 reads the diff unmasked by entropy (its hits are flagged by hunk there); the
    registered value is still masked."""
    value = secrets.token_hex(16)
    world = make_world(tmp_path, redactor=Redactor([value], entropy=True))
    token = _token()
    diff = WorkspaceDiff(delta_paths=(SOURCE,), tree_id="c" * 40,
                         diff_text=f"+SALT = '{token}'\n+KEY = '{value}'\n")
    outcome = world.gate.run_code_action(_diff_request(), lambda permit: diff)
    assert outcome.executed and token in outcome.result.diff_text
    assert value not in outcome.result.diff_text


class _Pol13DenyEngine(PolicyEngine):
    def code_action_rules(self, request, prior=()):
        return [rules.rule_outcome("POL-13", Decision.DENY, "outside the catalogue (test)")]


def test_b1_a_pol13_deny_ends_the_run_error_uncounted(tmp_path):
    world = make_world(tmp_path)
    world.gate._engine = _Pol13DenyEngine(  # the one engine slot, replaced for this test
        repos=world.gate._engine._repos, write_policy=world.write_policy,
        forge_kind=world.gate._engine.forge_kind)
    ran = []
    outcome = world.gate.run_code_action(_diff_request(), lambda permit: ran.append(1))
    assert not outcome.executed and ran == []
    assert outcome.end_run is Outcome.ERROR
    assert outcome.decisions[0].counted is False and world.hooks.deny_count == 0


def test_b1_b2_pol20_on_a_code_action_ends_the_run_escalated(tmp_path):
    world = make_world(tmp_path)
    world.gate._engine = PolicyEngine(
        repos=world.gate._engine._repos, write_policy=world.write_policy,
        forge_kind=world.gate._engine.forge_kind,
        approval=ApprovalConfig(frozenset({"workspace_diff"})))
    ran = []
    outcome = world.gate.run_code_action(_diff_request(), lambda permit: ran.append(1))
    assert not outcome.executed and ran == []
    assert outcome.decisions[0].decision is Decision.REQUIRE_APPROVAL
    assert outcome.end_run is Outcome.ESCALATED
    assert {r.rule_id for r in outcome.decisions[0].rules} >= {"POL-13", "POL-20"}
