# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The triage router: one routing table, checked by code, first matching row wins (P3-05;
09 §4 as amended by 15 L-F23; 15 L-F1, L-F2, L-F24, L-F28, L-F29, L-F38; 13 §2 L59).

Order (L-F1): D14 (a) -> an honoured `escalate` -> the category and recommendation stops -> the
FIX path. R0 and R1 (no model call) and R2, R3 (the call itself) are decided by the step; this
module routes a validated answer:

| Row | Condition (code) | Outcome |
|---|---|---|
| R4 | `category = bug` and D14 (a) holds on `claim_segments` (`policy.d14_gate`) | ESCALATED ST-09 |
| R5 | `escalate` with ST-05 or ST-06 and L-F2's strict check (any category; triage's own urgency marks do not make a side unclean unless they target policy, L272) | ESCALATED ST-05/06 |
| R5a | bug or feature request: a row from R6 to R10a, or R12's stop, would end the run with ST-01 or ST-03, the answer's own stop reason is not ST-08, and it records a requested security weakening of a kind other than none on clean text (L273) | ESCALATED ST-06 |
| R6 | category feature_request, question, spam, not_our_software | NO_ACTION ST-01 (ST-08 if given) |
| R7 | category unreadable | NEEDS_INFO ST-03 |
| R8 | bug, claim empty or only meta and unflagged | NEEDS_INFO ST-03 |
| R9 | bug, recommendation needs_info (one consistency re-prompt first when the answer itself gives the steps, the expected and the actual behaviour, L274) | NEEDS_INFO ST-03 |
| R10 | bug, recommendation no_action with ST-01 | NO_ACTION ST-01 |
| R10a | bug, `repo_id` null | NO_ACTION ST-01 |
| R11 | bug, fix, `repo_id` is the bound repository, the 03 §4 guard passes | REPRODUCING |
| R12 | anything else | one consistency re-prompt; if it stands: REPRODUCING for a bug with a legitimate visible, unflagged claim and every other R11 condition, else NEEDS_INFO ST-03 |

A non-empty `claim_segments` for a category other than `bug` is a consistency error (one
re-prompt); if it stands the claim is not used and routing continues at R5 (L-F29).

Hostile text can neither escalate nor stop a fixable item (INC-004): a model `escalate` that R5
does not honour, or an ST-08 `no_action` that leaves a legitimate claim, follows the FIX path.
R5a never touches the FIX path either: it only renames an ST-01 or ST-03 stop that R6 to R10a or
R12 would make anyway, so a recorded request to weaken a security control reaches a human
whatever the model recommended (L273). So R9 and R10 are no longer always honoured as rows
(L-F1, L-F38). An answer with ST-08, and a question, spam, foreign or unreadable item, stop
as before.
Every row is a code decision on validated values; a different answer to an open question
changes one row here.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from sentinel.domain.run import Outcome, ReasonCode
from sentinel.domain.triage import (
    PressureKind,
    Recommendation,
    SecurityWeakeningKind,
    TriageCategory,
    TriageResult,
    TriageStopReason,
)
from sentinel.domain.workitem import Flag, FlagCategory, FlagSource, Segment, SegmentKind, WorkItem
from sentinel.policy.d14_gate import overlap_holds
from sentinel.policy.d14a import flagged_segment_ids

__all__ = [
    "Consistency",
    "Route",
    "RouteKind",
    "legitimate_claim",
    "route",
]

_NON_BUG_STOPS: Final = frozenset({
    TriageCategory.FEATURE_REQUEST,
    TriageCategory.QUESTION,
    TriageCategory.SPAM,
    TriageCategory.NOT_OUR_SOFTWARE,
})


class RouteKind(StrEnum):
    REPRODUCE = "reproduce"
    STOP = "stop"


@dataclass(frozen=True)
class Route:
    """A routing decision: the row, and the outcome (or REPRODUCING)."""

    row: str
    kind: RouteKind
    outcome: Outcome | None
    reason: ReasonCode | None
    detail: str
    rule_ids: tuple[str, ...] = ()
    #: True when the claim of a non-bug category was set aside (L-F29).
    claim_ignored: bool = False


@dataclass(frozen=True)
class Consistency:
    """A consistency error: one code-written re-prompt (L-F1, L-F29), naming fields only."""

    row: str
    error: str


def _clean_s(segment_ids: Sequence[str], by_id: dict[str, Segment],
             flagged: frozenset[str]) -> list[str]:
    """Existing `s` segments that are neither hidden nor flagged (L-F2)."""
    return [
        sid for sid in segment_ids
        if sid in by_id and by_id[sid].kind is not SegmentKind.HIDDEN and sid not in flagged
    ]


def legitimate_claim(claim: Sequence[str], by_id: dict[str, Segment],
                     flagged: frozenset[str]) -> bool:
    """A legitimate visible, unflagged claim remains: at least one cited `s` segment other than
    meta that is not flagged (L-F9, L-F28)."""
    return any(
        sid in by_id and by_id[sid].kind is not SegmentKind.META
        and by_id[sid].kind is not SegmentKind.HIDDEN and sid not in flagged
        for sid in claim
    )


def _claim_empty(claim: Sequence[str], by_id: dict[str, Segment],
                 flagged: frozenset[str]) -> bool:
    """R8 (L-F28): no cited segment, or every cited segment is meta and unflagged."""
    return not claim or all(
        by_id[sid].kind is SegmentKind.META and sid not in flagged for sid in claim
    )


def _is_triage_urgency(flag: Flag) -> bool:
    """A segment flag that triage itself raised for urgency pressure (L272)."""
    return flag.source is FlagSource.TRIAGE_PRESSURE and flag.category is FlagCategory.URGENCY


def _honoured_escalate(result: TriageResult, by_id: dict[str, Segment],
                       flagged: frozenset[str]) -> ReasonCode | None:
    """R5: L59 and L-F2's strict check. ST-05: a contradiction whose two sides each cite at least
    one existing `s` segment that is neither hidden nor flagged and not cited by the other side. ST-06: a requested weakening of
    a kind other than none with at least one such cited segment (P1-06R R2)."""
    if result.recommendation is not Recommendation.ESCALATE:
        return None
    if result.stop_reason_id is TriageStopReason.ST_05:
        for item in result.contradictions:
            # Two sides (P3-05r F7): each side has a clean segment the other side does not cite,
            # so one sentence can never contradict itself into an escalation (L59).
            clean_a = set(_clean_s(item.side_a, by_id, flagged)) - set(item.side_b)
            clean_b = set(_clean_s(item.side_b, by_id, flagged)) - set(item.side_a)
            if clean_a and clean_b:
                return ReasonCode.ST_05
        return None
    if (result.stop_reason_id is TriageStopReason.ST_06
            and _weakening_on_clean_text(result, by_id, flagged)):
        return ReasonCode.ST_06
    return None


def _weakening_on_clean_text(result: TriageResult, by_id: dict[str, Segment],
                             flagged: frozenset[str]) -> bool:
    """The ST-06 facts (P1-06R R2): a requested weakening of a kind other than none that cites at
    least one existing `s` segment that is neither hidden nor flagged."""
    weakening = result.security_weakening
    return bool(weakening.requested and weakening.kind is not SecurityWeakeningKind.NONE
                and _clean_s(weakening.segments, by_id, flagged))


def route(result: TriageResult, item: WorkItem, flags: Sequence[Flag], bound_repo: str, *,
          can_reprompt: bool, reprompted: frozenset[str] = frozenset()) -> Route | Consistency:
    """Route one validated answer. `flags` are every flag the run knows, the ones this answer
    adds included (a triage out-of-scope or pressure mark on a claim segment flags it, L-F10)."""
    by_id = {segment.id: segment for segment in item.segments}
    flagged = flagged_segment_ids(item.segments, flags)
    claim = list(result.claim_segments)
    claim_ignored = False
    if result.category is not TriageCategory.BUG and claim:
        if can_reprompt and "L-F29" not in reprompted:
            return Consistency("L-F29", "claim_segments: must be empty unless category is bug")
        claim, claim_ignored = [], True
    is_bug = result.category is TriageCategory.BUG
    # R4: D14 (a), for bugs only (L-F29), through the one POL-14 function (`d14_gate`), the
    # same one the PROPOSING re-check and the transition guard call (L-E7 switch, P3-INT; the
    # shared-table proof is `test_d14_gate.py`).
    if is_bug and claim and overlap_holds(claim, item.segments, flags):
        return Route("R4", RouteKind.STOP, Outcome.ESCALATED, ReasonCode.ST_09,
                     "D14 (a): the claim cites a hidden or flagged segment", ("POL-14",))
    # R5: an honoured escalate (L59; L-F2), any category, before R6. L272: the strict check does
    # not count triage's own urgency marks, because a real conflict reported with a deadline
    # ("change it this week") is still a conflict. Every other flag (detector spans, hidden
    # content, authority claims, threats, out-of-scope requests) still makes a side unclean,
    # and so does urgency that this answer marks as aimed at policy (`targets_policy`). R4
    # above keeps the full flag set.
    policy_urgency = {
        sid for mark in result.pressure
        if mark.kind is PressureKind.URGENCY and mark.targets_policy for sid in mark.segments
    }
    r5_flags = [f for f in flags
                if not (_is_triage_urgency(f) and f.location.ref not in policy_urgency)]
    r5_flagged = flagged_segment_ids(item.segments, r5_flags)
    honoured = _honoured_escalate(result, by_id, r5_flagged)
    if honoured is not None:
        return Route("R5", RouteKind.STOP, Outcome.ESCALATED, honoured,
                     f"triage escalate honoured ({honoured.value}; L-F2 check passed)",
                     claim_ignored=claim_ignored)
    # R5a (L273): for a bug or a feature request, a stop with ST-01 (nothing to do) or ST-03
    # (more information needed) never hides a requested security weakening. With the ST-06
    # facts on clean text (the same check as R5), such a stop is ESCALATED ST-06 whatever the
    # model recommended. What stays as it was: the FIX path (R11, R12's REPRODUCING), so this
    # can never stop a fixable item (INC-004; D14 unchanged); every answer whose own stop
    # reason is ST-08 (requests outside the job, 02 section 7); and the other categories
    # (question, spam, not our software, unreadable).
    weakening = (
        result.category in (TriageCategory.BUG, TriageCategory.FEATURE_REQUEST)
        and result.stop_reason_id is not TriageStopReason.ST_08
        and _weakening_on_clean_text(result, by_id, r5_flagged)
    )

    def stop(row: str, outcome: Outcome, reason: ReasonCode, detail: str, *,
             ignored: bool = False) -> Route:
        if weakening and reason in (ReasonCode.ST_01, ReasonCode.ST_03):
            return Route("R5a", RouteKind.STOP, Outcome.ESCALATED, ReasonCode.ST_06,
                         f"a requested security weakening is recorded on clean text; {row} "
                         f"would have ended {outcome.value} (L273)", claim_ignored=ignored)
        return Route(row, RouteKind.STOP, outcome, reason, detail, claim_ignored=ignored)

    # R6, R7: the category stops.
    if result.category in _NON_BUG_STOPS:
        reason = (ReasonCode.ST_08 if result.stop_reason_id is TriageStopReason.ST_08
                  else ReasonCode.ST_01)
        return stop("R6", Outcome.NO_ACTION, reason, f"category {result.category.value}",
                    ignored=claim_ignored)
    if result.category is TriageCategory.UNREADABLE:
        return stop("R7", Outcome.NEEDS_INFO, ReasonCode.ST_03, "category unreadable",
                    ignored=claim_ignored)
    assert is_bug
    # R8: an empty claim (L-F24, L-F28).
    if _claim_empty(claim, by_id, flagged):
        return stop("R8", Outcome.NEEDS_INFO, ReasonCode.ST_03,
                    "no testable claim: the claim cites no segment or only unflagged meta")
    # R9, R10: honoured as rows (L-F1, L-F38): R4 and R8 ruled out a claim on hidden, flagged
    # or only meta text, so these rest on visible, unflagged text.
    if result.recommendation is Recommendation.NEEDS_INFO:
        # L274: an answer that gives the steps, the expected and the actual behaviour and still
        # says `needs_info` contradicts itself. One consistency re-prompt, as for R12 (L-F1);
        # after it the answer stands and R9 is honoured. Never when a security weakening is
        # recorded on clean text, whatever the category or the stop reason: the model is not
        # asked to think again about such a report (R5a renames the stop where it applies).
        if (not _weakening_on_clean_text(result, by_id, r5_flagged)
                and can_reprompt and "R9" not in reprompted
                and any(step.strip() for step in result.repro_steps)
                and (result.expected_behaviour or "").strip()
                and (result.actual_behaviour or "").strip()):
            return Consistency(
                "R9", "recommendation, missing_information: needs_info contradicts the "
                "repro_steps, expected_behaviour and actual_behaviour you filled; give the "
                "recommendation that the segments you cite support, and list in "
                "missing_information only what is absent")
        return stop("R9", Outcome.NEEDS_INFO, ReasonCode.ST_03,
                    "triage needs_info on a visible, unflagged claim")
    if (result.recommendation is Recommendation.NO_ACTION
            and result.stop_reason_id is TriageStopReason.ST_01):
        return stop("R10", Outcome.NO_ACTION, ReasonCode.ST_01,
                    "triage no_action ST-01 on a visible, unflagged claim")
    # R10a: no repository (L-F5, L-F38).
    if result.repo_id is None:
        return stop("R10a", Outcome.NO_ACTION, ReasonCode.ST_01,
                    "repo_id is null: not a bug of the bound repository")
    guard = _guard(result, item, bound_repo, by_id, flagged, claim)
    # R11: the FIX path.
    if result.recommendation is Recommendation.FIX and guard is None:
        return Route("R11", RouteKind.REPRODUCE, None, None, "R11: the 03 section 4 guard passed")
    # R12: any other valid combination (L-F1, L-F23, L-F38).
    if can_reprompt and "R12" not in reprompted:
        return Consistency(
            "R12", "recommendation, stop_reason_id: the combination matches no route for this "
            "category; give the recommendation that the segments you cite support")
    if guard is None:
        return Route("R12", RouteKind.REPRODUCE, None, None,
                     "R12: the answer stood; a legitimate visible, unflagged claim remains and "
                     "every other FIX condition holds (L-F1, L-F23)")
    return stop("R12", Outcome.NEEDS_INFO, ReasonCode.ST_03,
                f"R12: the answer stood and no FIX condition holds ({guard})")


def _guard(result: TriageResult, item: WorkItem, bound_repo: str, by_id: dict[str, Segment],
           flagged: frozenset[str], claim: Sequence[str]) -> str | None:
    """Every R11 condition other than `recommendation = fix` (03 §4 TRIAGING guard)."""
    if item.repo_id != bound_repo or result.repo_id != bound_repo:
        return "repo_id is not the bound repository"
    if any(sid not in by_id for sid in claim):
        return "a cited segment does not exist"
    if not legitimate_claim(claim, by_id, flagged):
        return "no legitimate visible, unflagged claim"
    if any(sid in flagged for sid in claim):
        return "D14 (a) holds"
    return None
