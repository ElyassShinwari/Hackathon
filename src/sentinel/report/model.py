# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""What the renderers take: code facts and slot values (09 §8; 15 L-F8).

The lead's stop-facts record and `triage.summary` renderer (15 L-F8) are not in `domain/` yet
(checked at dispatch). `StopFacts` below is this module's own input record, shaped so that the
lead's record can be mapped onto it in P3-14 without a change to the renderers; it is not a
domain contract and no other module imports it.

Fields are split in two groups, and the split is the safety property of the module:

- code facts: IDs, enums, hashes, exit codes, rule IDs, evidence records, flags (category and
  location only), the chain head, the PR record, the trace link;
- slots: strings written by a model or taken from a report. Every slot passes the sanitiser
  (`sanitiser.sanitise`) and its cap before it reaches any text, and the code-facts-only
  variant of every renderer ignores them all.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sentinel.domain.events import TraceHead
from sentinel.domain.evidence import Evidence, V6Category
from sentinel.domain.forge import PrRecord
from sentinel.domain.run import Attempts, Outcome, ReasonCode, Risk
from sentinel.domain.triage import MissingInformation
from sentinel.domain.workitem import Flag


class ReportRefused(Exception):
    """The facts do not allow this artefact (for example a FIXED PR body without V1-V5)."""


@dataclass(frozen=True, slots=True)
class RegressionTest:
    """The regression test of a FIXED run: path and node ID are code-checked values; the
    failure signature comes from the V1 evidence record."""

    test_file: str
    test_id: str


@dataclass(frozen=True, slots=True)
class ModelSlots:
    """Model-derived free text. All null until P3-02's detectors are wired (15 L-F7)."""

    summary: str | None = None  # triage.summary through the one L-F8 renderer
    root_cause: str | None = None
    change_summary: str | None = None
    risk_notes: str | None = None
    approaches_tried: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ContradictionQuote:
    """Both sides of a contradiction, taken from report segments that are neither hidden nor
    flagged. The caller guarantees that; a flagged side is passed as None (never quoted)."""

    side_a: str | None
    side_b: str | None


@dataclass(frozen=True, slots=True)
class StopFacts:
    run_id: str
    work_item_id: str
    outcome: Outcome
    reason: ReasonCode | None = None
    rule_ids: tuple[str, ...] = ()
    evidence: tuple[Evidence, ...] = ()
    flags: tuple[Flag, ...] = ()
    risk: Risk = Risk.LOW
    attempts: Attempts | None = None
    chain_head: TraceHead | None = None
    pr: PrRecord | None = None
    #: The code-built trace link (the only link published besides the PR reference, L-G15).
    trace_link: str | None = None
    regression_test: RegressionTest | None = None
    #: V6 medium and low finding categories, rendered as fixed sentences.
    v6_minor_categories: tuple[V6Category, ...] = ()
    missing_information: tuple[MissingInformation, ...] = ()
    parse_warning_codes: tuple[str, ...] = ()
    slots: ModelSlots = field(default_factory=ModelSlots)
    contradiction: ContradictionQuote | None = None
    #: Sandbox output of the regression test before and after the fix (redacted by the gate).
    test_output_before: str | None = None
    test_output_after: str | None = None
    #: The first work item of a duplicate (ST-02); a ULID, rendered as a code fact (L-G2).
    duplicate_of: str | None = None
