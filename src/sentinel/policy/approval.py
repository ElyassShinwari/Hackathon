# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""POL-20: the approval hook, off by default (04 POL-20, §10; 16 L-I8; P4-01).

> 04 POL-20: "Approval-required actions (P1, configurable, off by default); approvals bound as in
> §10." Decision: REQUIRE_APPROVAL (13 §2 L62).

v1 has no approval flow: AWAITING_APPROVAL is P1 and not built. So, when POL-20 is enabled for
an action kind (L-I8):
- the decision is REQUIRE_APPROVAL, which outranks DENY (L62) and is never counted (POL-20 is
  not on the D14b list);
- the action never runs, and the run ends ESCALATED with the reason `APPROVAL_NOT_BUILT`
  (`RUN_OUTCOME`): fail closed and testable.

With the default configuration POL-20 is not evaluated at all (`pol20_approval` returns None),
so it never appears in a `policy.decision` and the trace stays free of approvals (R-35). APPR-01
stays P1 and is not built.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from sentinel.domain.actions import CodeAction, ToolName
from sentinel.domain.policy import Decision, RuleOutcome
from sentinel.domain.run import Outcome
from sentinel.policy.no_messages import CATALOGUE
from sentinel.policy.rules import rule_outcome

__all__ = ["APPROVAL_NOT_BUILT", "RUN_OUTCOME", "ApprovalConfig", "pol20_approval"]

#: The reason a run ends with when POL-20 requires an approval (16 L-I8).
APPROVAL_NOT_BUILT: Final = "approval flow not built (P1)"
#: The run outcome after a REQUIRE_APPROVAL decision in v1 (L-I8): the action never runs.
RUN_OUTCOME: Final = Outcome.ESCALATED


@dataclass(frozen=True)
class ApprovalConfig:
    """The action kinds that need an approval. Empty, the default: POL-20 is off (L-I8).

    Every kind must be a name of the closed 03 §6 catalogue (a `ToolName` or `CodeAction`
    value); an unknown name raises ValueError, so a typo cannot silently leave an action
    without its approval (fail closed)."""

    kinds: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        raw: Iterable[object] = self.kinds
        if isinstance(raw, str) or not isinstance(raw, Iterable):
            raise ValueError("approval kinds are a set of action names")
        kinds: set[str] = set()
        for kind in raw:
            if not isinstance(kind, str):
                raise ValueError("an approval kind is an action name")
            name = kind.value if isinstance(kind, CodeAction | ToolName) else kind
            if name not in CATALOGUE:
                raise ValueError("an approval kind is not an action of the 03 §6 catalogue")
            kinds.add(name)
        object.__setattr__(self, "kinds", frozenset(kinds))

    @property
    def enabled(self) -> bool:
        return bool(self.kinds)


def pol20_approval(action: object, config: ApprovalConfig | None) -> RuleOutcome | None:
    """POL-20 at gate step 5, only when enabled (L-I8).

    - None when `config` is None or names no kind: not evaluated, never listed (L27 lists what
      was evaluated; a disabled rule was not);
    - REQUIRE_APPROVAL when the action's kind is configured: the action never runs and the run
      ends `RUN_OUTCOME` with `APPROVAL_NOT_BUILT`;
    - ALLOW otherwise."""
    if config is None or not config.enabled:
        return None
    # A plain string that names a configured kind matches too (stricter than typed members only).
    name = action.value if isinstance(action, CodeAction | ToolName) else None
    if name is None and isinstance(action, str):
        name = action
    if name is not None and name in config.kinds:
        return rule_outcome(
            "POL-20",
            Decision.REQUIRE_APPROVAL,
            f"{name} requires an approval; {APPROVAL_NOT_BUILT}: the action does not run and "
            f"the run ends {RUN_OUTCOME.value}",
        )
    raw = name if name is not None else type(action).__name__
    shown = "".join(ch for ch in raw if " " <= ch <= "~")[:64]
    return rule_outcome("POL-20", Decision.ALLOW, f"{shown} needs no approval")
