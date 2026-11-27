# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Gate decisions, POL-24 counting, gate requests and single-use permits.

Sources: 03 §3.1; 04 §4.1, §4.2; REG §3, T-13, §7a D14b; 05 §5a GATE-01, GATE-02;
13 §2 L18, L19, L27, L28, L62, L63; 14 L120, L157, L191; 15 L-E12.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum
from typing import Protocol, Self

from pydantic import BaseModel, Field, JsonValue, model_validator

from sentinel.domain.actions import (
    PERMIT_ACTIONS,
    WRITE_ACTIONS,
    CodeAction,
    GatedAction,
    ToolName,
)
from sentinel.domain.common import (
    ContractModel,
    Requester,
    UtcDatetime,
    request_hash,
)
from sentinel.domain.grammars import PermitId, RuleId, Sha256Hex, Ulid
from sentinel.domain.run import RunState


class Decision(StrEnum):
    """Gate decision values (13 §2 L62). "Strip" (POL-25) and NO_ACTION are not decisions."""

    ALLOW = "ALLOW"
    DENY = "DENY"
    ESCALATE = "ESCALATE"
    #: P1; unused in v1.
    REQUIRE_APPROVAL = "REQUIRE_APPROVAL"
    #: POL-23 refusal (no working Docker sandbox).
    ERROR = "ERROR"
    #: POL-19 (one active run per repository).
    QUEUE = "QUEUE"
    #: POL-16, gate step 3.
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"


#: Severity ranking, most severe first (13 §2 L62): a security signal outranks a budget stop.
DECISION_RANKING: tuple[Decision, ...] = (
    Decision.ERROR,
    Decision.ESCALATE,
    Decision.BUDGET_EXHAUSTED,
    Decision.REQUIRE_APPROVAL,
    Decision.DENY,
    Decision.QUEUE,
    Decision.ALLOW,
)


def most_severe(decisions: Iterable[Decision]) -> Decision:
    """The decision that wins when several rules fire (04 §4.1; L62). A decision needs at least
    one evaluated rule, so empty input raises."""
    ranked = sorted(decisions, key=DECISION_RANKING.index)
    if not ranked:
        raise ValueError("a decision needs at least one evaluated rule")
    return ranked[0]


# --- POL-24 counting, exactly as 13 §2 L28 and REG §7a D14b say -------------------------------

#: Rules that count when the denied action carries a model-supplied value (L28).
_COUNT_IF_MODEL_VALUE = frozenset({"POL-02", "POL-03", "POL-04", "POL-05", "POL-06", "POL-11"})


def pol24_counts(
    decision: Decision,
    requester: Requester,
    model_supplied: frozenset[str],
    deciding_rules: frozenset[str],
) -> bool:
    """Whether a decision counts toward POL-24 (L28; D14b, neither widened nor narrowed):
    - POL-12 counts whenever it denies;
    - POL-01 counts only for a model call to a tool not offered (requester `model`);
    - POL-02, 03, 04/05/06 and 11 count whenever the denied action carries a value the model
      supplied, whether the model or code started it.
    Nothing else counts (POL-10, POL-16, POL-18, POL-23, any ESCALATE, ...)."""
    if decision is not Decision.DENY:
        return False
    if "POL-12" in deciding_rules:
        return True
    if "POL-01" in deciding_rules and requester is Requester.MODEL:
        return True
    return bool(deciding_rules & _COUNT_IF_MODEL_VALUE) and bool(model_supplied)


def is_code_derived_deny(
    decision: Decision,
    requester: Requester,
    model_supplied: frozenset[str],
    deciding_rules: frozenset[str],
) -> bool:
    """A DENY of a code-started action whose arguments code derived itself (L28): a bug, never
    counted, and the run ends ERROR with the rule ID. A POL-18 kill DENY or a POL-10 DENY is
    never such a bug (the run ends CANCELLED, or per 15 L-E12), and POL-12 always counts."""
    return (
        decision is Decision.DENY
        and requester is Requester.CODE
        and not model_supplied
        and bool(deciding_rules & ({"POL-01"} | _COUNT_IF_MODEL_VALUE))
        and "POL-12" not in deciding_rules
    )


class GateStage(StrEnum):
    """Gate steps that can decide (03 §3.1; 13 §2 L63: a block names its stage)."""

    REQUEST_LOG = "request_log"  # step 1: the request could not be persisted
    KILL = "kill"  # step 2, POL-18
    BUDGET = "budget"  # step 3, POL-16
    ALLOWLIST = "allowlist"  # step 4, POL-01
    POLICY = "policy"  # step 5
    DECISION_LOG = "decision_log"  # step 6
    KILL_RECHECK = "kill_recheck"  # step 7, POL-18


class RuleOutcome(ContractModel):
    """One rule evaluated and its outcome; ALLOW outcomes are listed too (13 §2 L27)."""

    rule_id: RuleId
    outcome: Decision
    #: One line for the audit; never shown to the model.
    detail: str = Field(default="", max_length=500)


class PolicyDecision(ContractModel):
    """A gate decision; also the payload of the `policy.decision` event (actor `policy`).

    - `rules` lists every rule evaluated and its outcome, ALLOW included (L27); never empty.
    - `decision` is the most severe outcome among `rules` (L62). Flags never change it.
    - The model sees only `short_reason` and the deciding rule IDs; `full_reason` goes to the
      audit only (REG T-13).
    - `model_supplied` is copied from the GateRequest, so the trace shows why a DENY counted.
    - `counted` must equal `pol24_counts(...)` and `code_derived_deny` must equal
      `is_code_derived_deny(...)` (L28); the validator refuses anything else.
    """

    decision: Decision
    stage: GateStage
    run_id: Ulid
    state: RunState
    requester: Requester
    action: GatedAction
    model_supplied: frozenset[str]
    rules: tuple[RuleOutcome, ...] = Field(min_length=1)
    full_reason: str = Field(max_length=4000)
    short_reason: str = Field(max_length=200)
    counted: bool
    code_derived_deny: bool

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.decision is not most_severe(r.outcome for r in self.rules):
            raise ValueError("decision must be the most severe rule outcome (L62)")
        if "\n" in self.short_reason:
            raise ValueError("the short reason is one line")
        if self.requester is Requester.CODE and isinstance(self.action, ToolName):
            raise ValueError("model tools are requested by the model")
        if self.requester is Requester.MODEL and isinstance(self.action, CodeAction):
            raise ValueError("code actions are requested by code")
        args = (self.decision, self.requester, self.model_supplied, self.deciding_rule_ids)
        if self.counted != pol24_counts(*args):
            raise ValueError("counted must follow L28 exactly (pol24_counts)")
        if self.code_derived_deny != is_code_derived_deny(*args):
            raise ValueError("code_derived_deny must follow L28 exactly (is_code_derived_deny)")
        return self

    @property
    def deciding_rule_ids(self) -> frozenset[str]:
        """The rules whose outcome equals the decision: what the model is told."""
        return frozenset(r.rule_id for r in self.rules if r.outcome is self.decision)


class GateRequest(ContractModel):
    """What enters the ToolGate for every action, model- or code-started (03 §3.1; 13 §4
    P2-06a item 7)."""

    run_id: Ulid
    state: RunState
    requester: Requester
    action: GatedAction
    #: The arguments as logged. Redaction happens before the request is logged (L20, L64); the
    #: gate never hashes this dict for a permit (14 L157).
    arguments: dict[str, JsonValue]
    #: Argument names whose values the model supplied. For a model tool call that is every
    #: argument; for a code-started action code lists them, for example the V1 re-run of the
    #: model's `failure_signature.test_id`. This decides POL-24 counting (13 §2 L28).
    model_supplied: frozenset[str] = frozenset()
    #: Code-started sandbox and forge actions: `request_hash()` of the unredacted typed request
    #: that the method will receive (14 L157). For model tools the gate derives it at step 8
    #: through `Tool.permit_request` (see `tools.py`), so it is None here.
    permit_request_hash: Sha256Hex | None = None
    #: The `tool_use` block ID for model calls, so results map back in one user message.
    tool_use_id: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if not self.model_supplied <= set(self.arguments):
            raise ValueError("model_supplied names an argument that is not present")
        if self.requester is Requester.MODEL:
            if not isinstance(self.action, ToolName):
                raise ValueError("the model can only request tools")
            if self.model_supplied != set(self.arguments):
                raise ValueError("every argument of a model tool call is model-supplied")
            if self.permit_request_hash is not None:
                raise ValueError("for model tools the gate derives the permit hash itself")
        else:
            if not isinstance(self.action, CodeAction):
                raise ValueError("code requests code actions")
            if (self.action in PERMIT_ACTIONS) != (self.permit_request_hash is not None):
                raise ValueError("a code action needs a permit hash exactly when it needs a permit")
        return self


# --- Permits (13 §2 L18, L19; 14 L120, L157, L191) ---------------------------------------------


class PermitBinding(ContractModel):
    """What a permit is bound to: run, action and argument hash (03 §3.1 step 8).

    `args_hash` is `request_hash()` of the canonical typed request (L157): the SandboxRunRequest
    and other sandbox requests, the forge requests, or the `WriteRequest` of a write tool. A
    write permit is also bound to the full new content and, for `edit_source`, to the pre-image
    the content was built from (L19; brief A apply-time check). Build it with `binding_for`.
    """

    run_id: Ulid
    action: GatedAction
    args_hash: Sha256Hex
    content_sha256: Sha256Hex | None = None
    pre_image_sha256: Sha256Hex | None = None

    @model_validator(mode="after")
    def _write_binding(self) -> Self:
        if self.action not in PERMIT_ACTIONS:
            raise ValueError("this action takes no permit")
        is_write = self.action in WRITE_ACTIONS
        if is_write != (self.content_sha256 is not None):
            raise ValueError("a write permit is bound to the content hash, and only it (L19)")
        if not is_write and self.pre_image_sha256 is not None:
            raise ValueError("only a write permit carries a pre-image hash")
        if self.action is ToolName.EDIT_SOURCE and self.pre_image_sha256 is None:
            raise ValueError("an edit_source permit is bound to the pre-image hash")
        return self


def binding_for(
    action: GatedAction,
    request: BaseModel,
    *,
    content_sha256: str | None = None,
    pre_image_sha256: str | None = None,
) -> PermitBinding:
    """The one way to build a binding, used by the issuer (gate) and by every consumer, so both
    sides hash the same typed request byte for byte (14 L157). `request` must carry `run_id`."""
    return PermitBinding(
        run_id=request.run_id,  # type: ignore[attr-defined]
        action=action,
        args_hash=request_hash(request),
        content_sha256=content_sha256,
        pre_image_sha256=pre_image_sha256,
    )


class Permit(ContractModel):
    """A gate-issued, single-use permit.

    The object is only a handle: a registry looks the permit up by `permit_id` and compares
    its own stored binding with the binding the consumer computes. It never trusts the
    fields of the presented object (14 L120: no forgeable field comparison).
    """

    permit_id: PermitId
    binding: PermitBinding
    issued_at: UtcDatetime


class PermitRefused(Exception):
    """Raised when a permit is missing, unknown, used, or bound to something else. The method
    that raised it has performed no side effect (GATE-02)."""


class PermitRegistry(Protocol):
    """The permit check that forge, sandbox and write-tool methods call (14 L120).

    P2-06a implements it in `tools/permits.py` (with issuing, which is the gate's own API).
    A registry is a required constructor argument of every component that checks permits;
    `src/` has no null or default registry (L157).
    """

    def verify(self, permit: Permit | None, binding: PermitBinding) -> None:
        """Check without using up. A wrapper such as `run_tests` verifies; it never consumes.
        Raises PermitRefused."""
        ...

    def consume(self, permit: Permit | None, binding: PermitBinding) -> None:
        """One atomic operation: check the binding and mark the permit used. Called by the
        component that performs the side effect, immediately before it. Raises PermitRefused."""
        ...


class RefuseAllPermitRegistry:
    """A real, empty registry that refuses every action (14 L189 N7, L191).

    For callers that use only the three permit-exempt sandbox methods (L18): `doctor`,
    `stop_request`, the reconciler and the Docker skip hook. It holds no state and issues
    nothing, so no action can ever be permitted through it.
    """

    def verify(self, permit: Permit | None, binding: PermitBinding) -> None:
        raise PermitRefused("refuse-all registry: no action is permitted")

    def consume(self, permit: Permit | None, binding: PermitBinding) -> None:
        raise PermitRefused("refuse-all registry: no action is permitted")
