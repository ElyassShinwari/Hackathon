# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Gate decisions, gate requests and single-use permits.

Sources: 03 §3.1; 04 §4.1, §4.2; REG §3, T-13, §7a D14b; 05 §5a GATE-01, GATE-02;
13 §2 L18, L19, L27, L28, L62, L63; 14 L120, L157, L191.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum
from typing import Protocol, Self

from pydantic import Field, JsonValue, model_validator

from sentinel.domain.common import POL24_COUNTED_RULES, ContractModel, Requester, UtcDatetime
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
    """The decision that wins when several rules fire (04 §4.1; L62). Empty input -> ALLOW is
    never returned: a decision needs at least one evaluated rule."""
    ranked = sorted(decisions, key=DECISION_RANKING.index)
    if not ranked:
        raise ValueError("a decision needs at least one evaluated rule")
    return ranked[0]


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

    - `rules` lists every rule evaluated and its outcome, ALLOW included (L27); never empty, so
      every decision carries rule IDs (13 §4 P2-14 acceptance (d)).
    - `decision` is the most severe outcome among `rules` (L62). Flags never change it (04 §4.1).
    - The model sees only `short_reason` and the deciding rule IDs; `full_reason` goes to the
      audit only (REG T-13).
    - `counted`: counted toward POL-24 exactly as L28 says. Only a DENY by a D14b rule can count.
    - `code_derived_deny`: a DENY of a code-started action whose arguments code derived itself.
      It is a bug: never counted, and the run ends ERROR with the rule ID (L28).
    """

    decision: Decision
    stage: GateStage
    run_id: Ulid
    state: RunState
    requester: Requester
    action: str = Field(min_length=1, max_length=64)
    rules: tuple[RuleOutcome, ...] = Field(min_length=1)
    full_reason: str = Field(max_length=4000)
    short_reason: str = Field(max_length=200)
    counted: bool = False
    code_derived_deny: bool = False

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.decision is not most_severe(r.outcome for r in self.rules):
            raise ValueError("decision must be the most severe rule outcome (L62)")
        if "\n" in self.short_reason:
            raise ValueError("the short reason is one line")
        if self.counted:
            if self.decision is not Decision.DENY or not (
                set(self.deciding_rule_ids) & POL24_COUNTED_RULES
            ):
                raise ValueError("only a DENY by a D14b rule can count toward POL-24")
            if self.code_derived_deny:
                raise ValueError("a DENY of code-derived arguments is never counted (L28)")
        if self.code_derived_deny and (
            self.decision is not Decision.DENY or self.requester is not Requester.CODE
        ):
            raise ValueError("code_derived_deny marks a DENY of a code-started action")
        return self

    @property
    def deciding_rule_ids(self) -> tuple[str, ...]:
        """The rules whose outcome equals the decision: what the model is told."""
        return tuple(r.rule_id for r in self.rules if r.outcome is self.decision)


class GateRequest(ContractModel):
    """What enters the ToolGate for every action, model- or code-started (03 §3.1; 13 §4
    P2-06a item 7)."""

    run_id: Ulid
    state: RunState
    requester: Requester
    #: A tool name, a code action (`v1_rerun`, `commit`, `push_branch`, ...) or `llm.call`.
    action: str = Field(min_length=1, max_length=64)
    #: Redaction happens before the request is logged (13 §2 L20, L64).
    arguments: dict[str, JsonValue]
    #: Argument names whose values the model supplied. For a model tool call that is every
    #: argument; for a code-started action code lists them, for example the V1 re-run of the
    #: model's `failure_signature.test_id`. This decides POL-24 counting (13 §2 L28).
    model_supplied: frozenset[str] = frozenset()
    #: The `tool_use` block ID for model calls, so results map back in one user message.
    tool_use_id: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def _model_supplied_known(self) -> Self:
        if not self.model_supplied <= set(self.arguments):
            raise ValueError("model_supplied names an argument that is not present")
        if self.requester is Requester.MODEL and self.model_supplied != set(self.arguments):
            raise ValueError("every argument of a model tool call is model-supplied")
        return self


# --- Permits (13 §2 L18, L19; 14 L120, L157, L191) ---------------------------------------------


class PermitBinding(ContractModel):
    """What a permit is bound to: run, action and argument hash (03 §3.1 step 8).

    `args_hash` is `common.request_hash()` of the canonical typed request (L157). For a write,
    `content_sha256` is the SHA-256 of the full new content that the gate checked (L19).
    """

    run_id: Ulid
    action: str = Field(min_length=1, max_length=64)
    args_hash: Sha256Hex
    content_sha256: Sha256Hex | None = None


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

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return "RefuseAllPermitRegistry()"
