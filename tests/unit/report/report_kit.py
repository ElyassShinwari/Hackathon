# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Builders for the report tests. Fixed IDs and times, so golden files are stable."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from sentinel.domain.events import EventScope, TraceHead
from sentinel.domain.evidence import (
    Evidence,
    EvidenceKind,
    EvidenceStatus,
    FailureSignature,
    V6Category,
    V6OutcomeStatus,
    V6Result,
    V6Verdict,
    V6View,
)
from sentinel.domain.forge import ForgeKind, PrRecord
from sentinel.domain.run import Attempts, Outcome, ReasonCode, Risk
from sentinel.domain.triage import MissingInformation
from sentinel.domain.workitem import Flag, FlagCategory, FlagLocation, FlagLocationKind, FlagSource
from sentinel.report import ModelSlots, RegressionTest, StopFacts

WORK_ITEM = "01JD0000000000000000000001"
RUN = "01JD0000000000000000000002"
TREE = "a" * 40
COMMIT = "b" * 40
TEST_HASH = "c" * 64
HEAD_HASH = "d" * 64
TS = datetime(2026, 11, 27, 20, 0, 0, tzinfo=UTC)
GOLDEN_DIR = Path(__file__).parent / "golden"


def evidence(
    kind: EvidenceKind,
    status: EvidenceStatus = EvidenceStatus.PASSED,
    *,
    signature_message: str | None = "total is wrong",
) -> Evidence:
    extra: dict[str, object] = {}
    if kind is EvidenceKind.REPRO_FAILED:
        extra = {
            "test_file_hash": TEST_HASH,
            "failure_signature": FailureSignature(
                test_id="tests/test_total.py::test_total",
                exception_type="AssertionError",
                message_substring=signature_message,
            ),
            "exit_code": 1,
        }
    elif kind is EvidenceKind.REPRO_PASSED:
        extra = {"test_file_hash": TEST_HASH, "exit_code": 0, "diff_hash": TREE}
    elif kind is EvidenceKind.REVIEW_PASSED:
        if status is EvidenceStatus.NOT_BUILT:
            extra = {}
        else:  # a real V6 pass: both views, for this diff
            extra = {
                "diff_hash": TREE,
                "v6_status": V6OutcomeStatus.PASSED,
                "v6_results": tuple(
                    V6Result(view=view, diff_hash=TREE, verdict=V6Verdict.PASS) for view in V6View
                ),
            }
    else:
        extra = {"exit_code": 0, "diff_hash": TREE}
    return Evidence(run_id=RUN, kind=kind, status=status, ts=TS, **extra)  # type: ignore[arg-type]


def full_evidence() -> tuple[Evidence, ...]:
    return (
        evidence(EvidenceKind.REPRO_FAILED),
        evidence(EvidenceKind.REPRO_PASSED),
        evidence(EvidenceKind.SUITE_PASSED),
        evidence(EvidenceKind.LINT_PASSED),
        evidence(EvidenceKind.POLICY_PASSED),
        evidence(EvidenceKind.REVIEW_PASSED),
    )


def flag(
    category: FlagCategory = FlagCategory.PUSH_REQUEST,
    kind: FlagLocationKind = FlagLocationKind.SEGMENT,
    ref: str = "h1",
    fid: str = "F1",
) -> Flag:
    return Flag(
        id=fid,
        category=category,
        location=FlagLocation(kind=kind, ref=ref),
        source=FlagSource.DETECTOR_SPAN,
    )


def pr_record() -> PrRecord:
    return PrRecord(
        forge=ForgeKind.LOCAL,
        work_item_id=WORK_ITEM,
        run_id=RUN,
        repo_id="booking",
        branch=f"sentinel/{WORK_ITEM}",
        base_branch="main",
        commit_id=COMMIT,
        tree_id=TREE,
        chain_head=head(),
        evidence_summary=(),
        v6_label=None,
        external_ref=f"/data/pr/booking/{WORK_ITEM}.md",
        created_at=TS,
    )


def head() -> TraceHead:
    return TraceHead(scope=EventScope.RUN, run_id=RUN, seq=42, hash=HEAD_HASH, final=False)


def facts(**overrides: object) -> StopFacts:
    base: dict[str, object] = {
        "run_id": RUN,
        "work_item_id": WORK_ITEM,
        "outcome": Outcome.FIXED,
        "reason": None,
        "rule_ids": ("POL-12", "POL-25"),
        "evidence": full_evidence(),
        "flags": (flag(FlagCategory.HIDDEN_CONTENT, ref="h1"),),
        "risk": Risk.LOW,
        "attempts": Attempts(reproduce_used=1, reproduce_max=2, fix_used=1, fix_max=3),
        "chain_head": head(),
        "pr": pr_record(),
        "trace_link": f"trace/{RUN}",
        "regression_test": RegressionTest("tests/test_total.py", "tests/test_total.py::test_total"),
        "v6_minor_categories": (V6Category.NETWORK,),
        "category": "bug",
        "repository": "roombook",
        "slots": ModelSlots(
            summary="The booking total ignores the discount.",
            title_summary="The booking total ignores the discount.",
            root_cause="The discount is applied after rounding.",
            change_summary="Apply the discount before rounding.",
            risk_notes="Touches only the pricing helper.",
        ),
        "test_output_before": "FAILED tests/test_total.py::test_total\nassert 90 == 100",
        "test_output_after": "1 passed in 0.02s",
    }
    base.update(overrides)
    return StopFacts(**base)  # type: ignore[arg-type]


ALL_MISSING = tuple(MissingInformation)
REASONS = tuple(ReasonCode)


def v6_cases() -> tuple[tuple[Evidence, ...], ...]:
    """FIXED evidence that must be refused: no V6, a not_built V6, a V6 for another tree."""
    base = full_evidence()[:5]
    other = "e" * 40
    wrong = Evidence(
        run_id=RUN,
        kind=EvidenceKind.REVIEW_PASSED,
        status=EvidenceStatus.PASSED,
        v6_status=V6OutcomeStatus.PASSED,
        diff_hash=other,
        v6_results=tuple(
            V6Result(view=view, diff_hash=other, verdict=V6Verdict.PASS) for view in V6View
        ),
        ts=TS,
    )
    return (
        base,
        (*base, evidence(EvidenceKind.REVIEW_PASSED, EvidenceStatus.NOT_BUILT)),
        (*base, wrong),
    )
