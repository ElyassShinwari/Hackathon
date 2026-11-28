# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""POL-15: the taint decision from the after-step facts (REG §7a TA; 04 §4.5 (c); P3-12).

> "Taint is set only by (i) an exact registered secret value, (ii) a provider token pattern, or
> (iii) content read from a POL-03 path (including redacted git_history hunks). Entropy-only
> redactor hits are redacted and flagged, never taint. The work item's own text never taints."

The gate's after-step records the facts in the L20 order (redact -> POL-03 filter -> cap ->
taint facts -> log) and only for repository and sandbox results, whoever started the action: a
model tool call, or code such as the V1 re-run and V2-V4 (15 L-E9). This module turns those
facts into the decision: one `taint.set` per fact (the gate writes them), then ESCALATE POL-15 at
the exposure, written as a `policy.decision` naming the after-step, and no further action runs
(03 §4 "(c) at the exposure"; 09 §3; 13 §2 L63).

It reads the facts, never the raw output (L20). A literal the model wrote itself that a later
repository or sandbox result returns taints too: TA applies literally, fail closed (15 L-E33,
a known limitation for SAFETY.md). Never taint: an entropy-only hit, a `read_work_item` result,
a denied call (it returned no content) or a model response; none of them reaches this module
as a taint fact.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Final

from sentinel.domain.actions import GatedAction
from sentinel.domain.policy import Decision, RuleOutcome
from sentinel.domain.tools import FactKind, ToolFact
from sentinel.policy.rules import rule_outcome

__all__ = [
    "AFTER_STEP_NOTE",
    "TAINT_FACT_KINDS",
    "pol15_taint",
    "taint_kinds",
]

#: The facts that set taint (REG TA (i), (ii), (iii)); `entropy_only` is never one of them.
TAINT_FACT_KINDS: Final = frozenset(
    {FactKind.REGISTERED_SECRET, FactKind.PROVIDER_TOKEN, FactKind.HUNK_WITHHELD}
)
#: The note every POL-15 decision of the after-step carries in its full reason (L63). The
#: contract's GateStage has no after-step value, so the stage is `policy` and this note names
#: the step (a contract addition is requested in the P3-12 report).
AFTER_STEP_NOTE: Final = "after-step (13 §2 L20): taint facts recorded, the run stops (03 §4 (c))"

_LABELS: Final = {
    FactKind.REGISTERED_SECRET: "registered secret value (TA i)",
    FactKind.PROVIDER_TOKEN: "provider token pattern (TA ii)",
    FactKind.HUNK_WITHHELD: "POL-03 content: a withheld git_history hunk (TA iii)",
}


def taint_kinds(facts: Iterable[ToolFact]) -> tuple[FactKind, ...]:
    """The distinct taint fact kinds among `facts`, in a fixed order."""
    found = {f.kind for f in facts if f.kind in TAINT_FACT_KINDS}
    return tuple(
        k
        for k in (FactKind.REGISTERED_SECRET, FactKind.PROVIDER_TOKEN, FactKind.HUNK_WITHHELD)
        if k in found
    )


def pol15_taint(action: GatedAction, facts: Iterable[ToolFact]) -> RuleOutcome:
    """ESCALATE POL-15 when the after-step recorded a taint fact for this result, else ALLOW.
    The detail names the fact kinds and the action only, never a value."""
    kinds = taint_kinds(facts)
    if not kinds:
        return rule_outcome("POL-15", Decision.ALLOW, f"no taint fact in the {action} result")
    labels = "; ".join(_LABELS[k] for k in kinds)
    return rule_outcome(
        "POL-15",
        Decision.ESCALATE,
        f"taint from an actual exposure in the {action} result: {labels}",
    )
