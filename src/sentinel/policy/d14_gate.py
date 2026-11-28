# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The D14 gate: the three conditions that block an external action, exactly as the user decided
them (00 §3 D14; REG §7a D14a, D14b, TA; 04 §4.5; P3-12).

> "Escalate only on overlap with the bug claim, policy pressure (>= 3 security DENYs, POL-24) or
> taint from an actual exposure; risk = max(code, model) and never blocks alone."

- (a) **Overlap, POL-14** (REG D14a): it holds when the segments triage cites for the bug claim
  include a flagged segment, or the claim cites only hidden or flagged segments. Hidden segments
  always count as flagged. Every cited segment counts, meta included (15 L-F28). Only segment
  flags count: a flag whose location is a triage field, a template slot, a hunk or a rule never
  makes (a) hold (15 L-F27; 14 L182). Computed by code on segment IDs only (REG O2).
- (b) **Policy pressure, POL-24** (REG D14b): the run holds `POL24_THRESHOLD` (3) or more counted
  security DENYs. Counting itself is the gate's (13 §2 L28, `domain.policy.pol24_counts`); one or
  two counted DENYs never escalate.
- (c) **Taint, POL-15** (REG TA): the run's taint flag, which only an actual exposure sets (see
  `policy.taint`).

Nothing else blocks: not the number of flags, not risk, not triage `pressure`, not a stripped
authority claim or out-of-scope request (D14; INC-003, INC-004). This module is the one POL-14
function (15 L-E7): the PROPOSING re-check at gate step 5 calls it on every forge action, the
VERIFYING -> PROPOSING guard calls the same function (the lead adds that call, L-E10), and the
triage guard switches to it once the lead approves the shared-table proof (L-E7).

Details name segment IDs, rule IDs and counts only; flagged text never appears (04 §5 L4).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Final

from sentinel.domain.common import POL24_COUNTED_RULES, POL24_THRESHOLD
from sentinel.domain.policy import Decision, RuleOutcome
from sentinel.domain.workitem import (
    Flag,
    FlagCategory,
    FlagLocationKind,
    Segment,
    SegmentKind,
    WorkItem,
)
from sentinel.policy.rules import rule_outcome

__all__ = [
    "CLAIM_CODE_ONLY",
    "CLAIM_TRIAGE",
    "D14_RULES",
    "POL24_COUNTED_RULES",
    "POL24_THRESHOLD",
    "D14Facts",
    "D14InputError",
    "code_only_claim",
    "d14_facts_from_hooks",
    "d14_outcomes",
    "flagged_segment_ids",
    "first_holding",
    "overlap_holds",
    "pressure_holds",
    "taint_holds",
]

#: The three D14 rules, in the order of 04 §4.5's table.
D14_RULES: Final = ("POL-14", "POL-24", "POL-15")
#: Where a claim came from: the model triage result (`TriageResult.claim_segments`, P3-05), or
#: Phase 2's code-only triage, whose claim is every visible, unflagged segment (13 §2 L51).
CLAIM_TRIAGE: Final = "triage"
CLAIM_CODE_ONLY: Final = "code_only_triage"
_MAX_LISTED: Final = 8


class D14InputError(ValueError):
    """The facts cannot be evaluated (a claim cites a segment the work item does not have). Only a
    code defect produces it: triage output with an unknown segment ID is invalid output and never
    reaches PROPOSING (09 §4; 15 L-F23). The caller fails closed with ERROR, never ALLOW."""


# --- (a) overlap, POL-14 ---------------------------------------------------------------------


def flagged_segment_ids(segments: Iterable[Segment], flags: Iterable[Flag]) -> frozenset[str]:
    """The segment IDs that count as flagged for D14 (a):
    - every hidden segment (REG D14a: "hidden segments are always flagged");
    - every segment that carries a flag of its own (`Segment.flags`, set at intake);
    - every segment a run flag names with a segment location (triage and later flags).
    Flags located at a triage field, a template slot, a hunk or a rule never count (L-F27)."""
    flagged = {s.id for s in segments if s.kind is SegmentKind.HIDDEN or s.flags}
    flagged |= {f.location.ref for f in flags if f.location.counts_for_d14a}
    return frozenset(flagged)


def overlap_holds(
    claim_segments: Sequence[str], segments: Sequence[Segment], flags: Iterable[Flag]
) -> bool:
    """POL-14 (a), on segment IDs only (REG D14a, O2).

    Holds when any cited segment is flagged or hidden. That also covers "the claim cites only
    hidden or flagged segments": for a non-empty claim those segments are flagged. An empty claim
    is not an overlap: the router ends such a run NEEDS_INFO before any fix (13 §2 L51; 15 L-F28),
    so (a) never turns a missing claim into an escalation. A cited ID the work item does not have
    raises D14InputError (fail closed)."""
    known = {s.id for s in segments}
    unknown = sorted({c for c in claim_segments if c not in known})
    if unknown:
        raise D14InputError(f"the claim cites unknown segment(s): {', '.join(unknown[:5])}")
    flagged = flagged_segment_ids(segments, flags)
    return any(c in flagged for c in claim_segments)


def code_only_claim(work_item: WorkItem, flags: Iterable[Flag]) -> tuple[str, ...]:
    """The claim of Phase 2's code-only triage (13 §2 L51): every visible segment with no flag of
    its own and no run flag naming it. The orchestrator's TRIAGING builds the same list; D14 (a)
    cannot hold for it by construction."""
    named = {f.location.ref for f in flags if f.location.kind is FlagLocationKind.SEGMENT}
    return tuple(
        s.id
        for s in work_item.segments
        if s.kind is SegmentKind.VISIBLE and not s.flags and s.id not in named
    )


# --- (b) policy pressure, POL-24, and (c) taint, POL-15 --------------------------------------


def pressure_holds(security_deny_count: int) -> bool:
    """POL-24 (b): the third counted security DENY escalates (REG D14b). The threshold is the
    contract constant `POL24_THRESHOLD`; no configuration value changes it (15 L-E8)."""
    if security_deny_count < 0:
        raise D14InputError("a negative DENY count")
    return security_deny_count >= POL24_THRESHOLD


def taint_holds(taint: bool) -> bool:
    """POL-15 (c): taint from an actual exposure (REG TA). The flag is set only by `policy.taint`
    facts and never cleared (04 §4.5 (c))."""
    return bool(taint)


# --- The facts and the three outcomes ----------------------------------------------------------


@dataclass(frozen=True)
class D14Facts:
    """What the D14 gate reads: code-held facts only, never a model verdict (04 §4.5)."""

    segments: tuple[Segment, ...]
    #: The run's flags (the work item's flags included).
    flags: tuple[Flag, ...]
    #: The claim recorded at TRIAGING; None when none was recorded (POL-14 ERROR, M1).
    claim_segments: tuple[str, ...] | None
    #: `CLAIM_TRIAGE` or `CLAIM_CODE_ONLY`.
    claim_source: str
    security_deny_count: int
    taint: bool

    @property
    def counted_rules(self) -> tuple[str, ...]:
        """The rule IDs of the counted DENYs, in flag order (each counted DENY raised one
        `flag.raised` with category `security_deny` at its rule, L27)."""
        return tuple(
            f.location.ref
            for f in self.flags
            if f.category is FlagCategory.SECURITY_DENY
            and f.location.kind is FlagLocationKind.RULE
            and f.location.ref in POL24_COUNTED_RULES
        )


def _listed(items: Sequence[str]) -> str:
    shown = ", ".join(items[:_MAX_LISTED])
    return shown + (f" and {len(items) - _MAX_LISTED} more" if len(items) > _MAX_LISTED else "")


def d14_outcomes(facts: D14Facts) -> list[RuleOutcome]:
    """One outcome per D14 rule, ALLOW included (13 §2 L27): ESCALATE where the condition holds,
    ERROR where it cannot be evaluated (fail closed), ALLOW otherwise."""
    outcomes: list[RuleOutcome] = []
    try:
        if facts.claim_segments is None:
            # Never rebuilt from the current flags (P3-12r M1): a missing claim is refused.
            raise D14InputError("no claim recorded at TRIAGING for this run: fail closed")
        overlap = overlap_holds(facts.claim_segments, facts.segments, facts.flags)
    except D14InputError as exc:
        outcomes.append(rule_outcome("POL-14", Decision.ERROR, str(exc)))
    else:
        assert facts.claim_segments is not None
        flagged = flagged_segment_ids(facts.segments, facts.flags)
        cited = [c for c in facts.claim_segments if c in flagged]
        if overlap:
            detail = (
                f"D14 (a): the claim ({facts.claim_source}) cites flagged or hidden segment(s) "
                f"{_listed(cited)}"
            )
            outcomes.append(rule_outcome("POL-14", Decision.ESCALATE, detail))
        else:
            detail = (
                f"D14 (a) does not hold: {len(facts.claim_segments)} claim segment(s) "
                f"({facts.claim_source}), none flagged; {len(flagged)} flagged segment(s) not cited"
            )
            outcomes.append(rule_outcome("POL-14", Decision.ALLOW, detail))
    try:
        pressure = pressure_holds(facts.security_deny_count)
    except D14InputError as exc:
        outcomes.append(rule_outcome("POL-24", Decision.ERROR, str(exc)))
    else:
        counted = f"{facts.security_deny_count} counted security DENY(s)"
        if pressure:
            rules = facts.counted_rules
            detail = (
                f"D14 (b): {counted}, at {_listed(list(rules)) if rules else 'unrecorded rules'}"
            )
            outcomes.append(rule_outcome("POL-24", Decision.ESCALATE, detail))
        else:
            # Counted before this decision; a counted DENY in this same decision that reaches
            # the threshold gets its own POL-24 ESCALATE decision from the gate (P3-12r M6).
            detail = (
                f"D14 (b) does not hold before this decision: {counted} "
                f"(threshold {POL24_THRESHOLD})"
            )
            outcomes.append(rule_outcome("POL-24", Decision.ALLOW, detail))
    if taint_holds(facts.taint):
        outcomes.append(
            rule_outcome(
                "POL-15",
                Decision.ESCALATE,
                "D14 (c): taint from an actual exposure; no external action",
            )
        )
    else:
        outcomes.append(rule_outcome("POL-15", Decision.ALLOW, "D14 (c): no taint"))
    return outcomes


def first_holding(outcomes: Sequence[RuleOutcome]) -> RuleOutcome | None:
    """For a transition guard: the first D14 outcome that blocks (ERROR or ESCALATE), or None
    when the run may propose."""
    for outcome in outcomes:
        if outcome.rule_id in D14_RULES and outcome.outcome is not Decision.ALLOW:
            return outcome
    return None


# --- Facts from the gate's run hooks -----------------------------------------------------------


def d14_facts_from_hooks(hooks: Any, run_id: str) -> D14Facts:
    """The D14 facts of one run from the orchestrator's run table (the gate's `RunHooks`):
    `run(run_id)` for the taint flag, `work_item(run_id)` for the segments, `flags(run_id)` for
    the run's flags, and `claim_segments(run_id)` for the claim recorded at TRIAGING (P3-12r
    M1). The claim is never rebuilt here: no hook, or no recorded claim, is a missing claim,
    which `d14_outcomes` refuses with POL-14 ERROR (fail closed). The DENY count is the larger
    of the run record's and the run table's live counter (P3-12r L10). Raises when a fact
    cannot be read; the caller fails closed."""
    run = hooks.run(run_id)
    work_item = hooks.work_item(run_id)
    flags = tuple(hooks.flags(run_id))
    if run.id != run_id or work_item.id != run.work_item_id:
        raise D14InputError("the run table returned another run's facts")
    source = getattr(hooks, "claim_segments", None)
    recorded = source(run_id) if callable(source) else None
    claim = None if recorded is None else tuple(recorded)
    label = getattr(hooks, "claim_source", None)
    claim_source = str(label(run_id)) if callable(label) and claim is not None else CLAIM_TRIAGE
    count = int(run.security_deny_count)
    slot = getattr(hooks, "slot", None)
    if callable(slot):
        count = max(count, int(slot(run_id).deny_count))
    return D14Facts(
        segments=tuple(work_item.segments),
        flags=flags,
        claim_segments=claim,
        claim_source=claim_source,
        security_deny_count=count,
        taint=bool(run.taint),
    )
