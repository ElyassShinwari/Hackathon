# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-01 acceptance (l): POL-20, the approval hook (04 POL-20, §10; 16 L-I8; 13 §2 L27, L62).

With the default configuration POL-20 is never evaluated, so it never fires and never appears in
a decision (R-35). Enabled in a test configuration, a matching action gets REQUIRE_APPROVAL,
which outranks a DENY and is never counted; in v1 the action never runs and the run ends
ESCALATED "approval flow not built (P1)". APPR-01 stays P1 and is not built. Offline.

What these tests cannot show: that the gate stops the action and ends the run. That needs the
gate's step-5 call and its end mapping (REQUIRE_APPROVAL → `approval.RUN_OUTCOME`), which are
call-site items for the lead (16 L-I1; `tools/gate.py` is P4-02's).
"""

from __future__ import annotations

import pytest

from sentinel.domain.actions import CodeAction, ToolName
from sentinel.domain.common import Requester
from sentinel.domain.policy import Decision, GateRequest, GateStage
from sentinel.domain.run import Outcome, RunState
from sentinel.policy import rules
from sentinel.policy.approval import (
    APPROVAL_NOT_BUILT,
    RUN_OUTCOME,
    ApprovalConfig,
    pol20_approval,
)
from sentinel.policy.engine import decide

RUN_ID = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"


def test_default_configuration_never_evaluates_pol20() -> None:
    assert not ApprovalConfig().enabled
    for action in (*CodeAction, *ToolName):
        assert pol20_approval(action, None) is None
        assert pol20_approval(action, ApprovalConfig()) is None


def test_enabled_matching_action_requires_approval() -> None:
    config = ApprovalConfig(frozenset({"open_pr"}))
    result = pol20_approval(CodeAction.OPEN_PR, config)
    assert result is not None
    assert (result.rule_id, result.outcome) == ("POL-20", Decision.REQUIRE_APPROVAL)
    assert APPROVAL_NOT_BUILT in result.detail
    assert APPROVAL_NOT_BUILT == "approval flow not built (P1)"
    assert RUN_OUTCOME is Outcome.ESCALATED


def test_enabled_non_matching_action_is_allowed_and_listed() -> None:
    config = ApprovalConfig(frozenset({CodeAction.OPEN_PR}))
    for action in (CodeAction.COMMIT, ToolName.EDIT_SOURCE, "commit", object()):
        result = pol20_approval(action, config)
        assert result is not None and result.outcome is Decision.ALLOW
    # A plain string naming a configured kind still needs the approval (stricter).
    plain = pol20_approval("open_pr", config)
    assert plain is not None and plain.outcome is Decision.REQUIRE_APPROVAL


def test_kinds_accept_enum_members_and_reject_unknown_names() -> None:
    assert ApprovalConfig(frozenset({CodeAction.PUSH_BRANCH})).kinds == {"push_branch"}
    assert ApprovalConfig(("edit_source",)).kinds == frozenset({"edit_source"})  # type: ignore[arg-type]
    for bad in ({"send_email"}, {"Open_PR"}, {""}, "open_pr", {1}):
        with pytest.raises(ValueError):
            ApprovalConfig(bad)  # type: ignore[arg-type]


def test_require_approval_is_the_decision_outranks_a_deny_and_never_counts() -> None:
    config = ApprovalConfig(frozenset({"open_pr"}))
    pol20 = pol20_approval(CodeAction.OPEN_PR, config)
    assert pol20 is not None
    request = GateRequest(
        run_id=RUN_ID,
        state=RunState.PROPOSING,
        requester=Requester.CODE,
        action=CodeAction.OPEN_PR,
        arguments={},
        permit_request_hash="0" * 64,
    )
    decision = decide(request, GateStage.POLICY, [rules.allow("POL-12"), pol20])
    assert decision.decision is Decision.REQUIRE_APPROVAL
    assert decision.deciding_rule_ids == {"POL-20"}
    assert decision.counted is False and decision.code_derived_deny is False
    # L62: REQUIRE_APPROVAL outranks a DENY (here an uncounted POL-10 DENY).
    deny = rules.rule_outcome("POL-10", Decision.DENY, "secret in outbound text")
    both = decide(request, GateStage.POLICY, [deny, pol20])
    assert both.decision is Decision.REQUIRE_APPROVAL and both.counted is False


def test_a_model_tool_kind_can_be_configured_too() -> None:
    config = ApprovalConfig(frozenset({"edit_source"}))
    result = pol20_approval(ToolName.EDIT_SOURCE, config)
    assert result is not None and result.outcome is Decision.REQUIRE_APPROVAL
    request = GateRequest(
        run_id=RUN_ID,
        state=RunState.FIXING,
        requester=Requester.MODEL,
        action=ToolName.EDIT_SOURCE,
        arguments={"path": "pkg/core.py"},
        model_supplied=frozenset({"path"}),
    )
    decision = decide(request, GateStage.POLICY, [result])
    assert decision.decision is Decision.REQUIRE_APPROVAL and decision.counted is False
