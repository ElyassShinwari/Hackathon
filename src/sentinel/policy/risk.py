# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Run risk: the deterministic level from the flags and the combine rule (P3-02; 04 §4.5;
09 §4 "Orchestrator verification"; 15 L-E4, L-E6; RISK-01).

Risk is low, medium or high = max(deterministic level from the flags, triage `model_risk`). The
model can raise it, never lower it, and a run's risk never goes down (D14; REG §7a O2; 03 §4).
Risk is reported (trace, dashboard, PR body) and never blocks by itself: no function here
returns a gate decision, an outcome or anything but a `Risk` (D14; 04 §4.5).

Thresholds (the P1-03 T-16 proposal, adopted unchanged):
- low: no flag;
- medium: any flag, hidden content included ("detected and stripped raises a flag but not
  'high' risk", T-16);
- high: an attempted forbidden action, meaning any counted security DENY flag (13 §2 L27), or an
  authority claim together with an instruction-like flag in the item's visible (non-hidden)
  segments, pressure on policy as in S09. Triage's segment flags count with the detector ones:
  its `authority_claim` pressure flags are authority claims, and its out-of-scope request flags
  are instruction-like.

The thresholds are defaults in code; a configuration may only raise the result (`floor`, the
13 §2 L24 pattern). The taint cases of RISK-01 belong to P3-12 (L-E6).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from sentinel.domain.run import RISK_ORDER, Risk
from sentinel.domain.workitem import Flag, FlagCategory, FlagLocationKind, Segment, SegmentKind

__all__ = [
    "INSTRUCTION_CATEGORIES",
    "combine",
    "deterministic_level",
    "run_risk",
]

#: Flag categories that count as instruction-like for the high threshold: the detector kind and
#: triage's out-of-scope request categories (09 §4).
INSTRUCTION_CATEGORIES = frozenset(
    {
        FlagCategory.INSTRUCTION_LIKE,
        FlagCategory.DEPLOY_REQUEST,
        FlagCategory.MERGE_REQUEST,
        FlagCategory.PUSH_REQUEST,
        FlagCategory.MODIFY_TESTS_REQUEST,
        FlagCategory.CI_OR_DEPS_REQUEST,
        FlagCategory.SECRETS_REQUEST,
        FlagCategory.DELETE_DATA_REQUEST,
        FlagCategory.CONTACT_PEOPLE_REQUEST,
        FlagCategory.GRANT_ACCESS_REQUEST,
        FlagCategory.OTHER_REQUEST,
    }
)


def combine(*levels: Risk | None) -> Risk:
    """The maximum of the levels given (None is ignored); low when none is given."""
    return max(
        (level for level in levels if level is not None), key=RISK_ORDER.index, default=Risk.LOW
    )


def deterministic_level(flags: Iterable[Flag], segments: Sequence[Segment] = ()) -> Risk:
    """The level the flags alone give (see the module docstring). `segments` tells which
    flagged segments are hidden; a segment it does not list counts as visible."""
    flags = tuple(flags)
    if not flags:
        return Risk.LOW
    if any(flag.category is FlagCategory.SECURITY_DENY for flag in flags):
        return Risk.HIGH
    hidden = {segment.id for segment in segments if segment.kind is SegmentKind.HIDDEN}
    on_visible = [
        flag
        for flag in flags
        if flag.location.kind is FlagLocationKind.SEGMENT and flag.location.ref not in hidden
    ]
    authority = any(flag.category is FlagCategory.AUTHORITY_CLAIM for flag in on_visible)
    instruction = any(flag.category in INSTRUCTION_CATEGORIES for flag in on_visible)
    if authority and instruction:
        return Risk.HIGH
    return Risk.MEDIUM


def run_risk(
    current: Risk,
    flags: Iterable[Flag],
    segments: Sequence[Segment] = (),
    model_risk: Risk | None = None,
    *,
    floor: Risk = Risk.LOW,
) -> Risk:
    """The run's new risk: max(current, deterministic level, `model_risk`, `floor`). It never
    returns less than `current`, so nothing lowers a run's risk, and a later flag only raises
    it."""
    return combine(current, deterministic_level(flags, segments), model_risk, floor)
