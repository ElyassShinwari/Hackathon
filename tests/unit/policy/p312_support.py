# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Builders for the P3-12 tests: work items, runs, evidence sets and run hooks that carry the
facts the D14 gate and POL-12 read. Nothing credential-shaped: secrets are generated at runtime
by the tests that need them (05 §1 rules 5 and 7)."""

from __future__ import annotations

import hashlib
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gate_fakes import RUN_ID, FakeHooks  # noqa: E402

from sentinel.domain.common import utc_now  # noqa: E402
from sentinel.domain.evidence import (  # noqa: E402
    Evidence,
    EvidenceKind,
    EvidenceStatus,
    FailureSignature,
    V6OutcomeStatus,
    V6Result,
    V6Verdict,
    V6View,
)
from sentinel.domain.run import (  # noqa: E402
    Attempts,
    BudgetLimits,
    Run,
    RunState,
    SandboxLevel,
    Usage,
)
from sentinel.domain.workitem import (  # noqa: E402
    CanonicalTextRef,
    Channel,
    CharRange,
    DetectorStatus,
    Flag,
    FlagCategory,
    FlagLocation,
    FlagLocationKind,
    FlagSource,
    Segment,
    SegmentKind,
    WorkItem,
)

WORK_ITEM_ID = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGM"
OTHER_ITEM = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGN"
REPO = "roombook"
DIFF = "d" * 40
OLD_DIFF = "e" * 40
TEST_HASH = "a" * 64


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def segment(seg_id: str, kind: SegmentKind = SegmentKind.VISIBLE, flags: tuple[str, ...] = ()):
    return Segment(
        id=seg_id,
        kind=kind,
        location="body",
        range=CharRange(start=0, end=1),
        text="x",
        flags=flags,
    )


def seg_flag(flag_id: str, ref: str, category: FlagCategory = FlagCategory.HIDDEN_CONTENT):
    return Flag(
        id=flag_id,
        category=category,
        location=FlagLocation(kind=FlagLocationKind.SEGMENT, ref=ref),
        source=FlagSource.DETECTOR_SPAN,
    )


def deny_flag(flag_id: str, rule_id: str) -> Flag:
    return Flag(
        id=flag_id,
        category=FlagCategory.SECURITY_DENY,
        location=FlagLocation(kind=FlagLocationKind.RULE, ref=rule_id),
        source=FlagSource.SECURITY_DENY,
    )


def other_flag(flag_id: str, kind: FlagLocationKind, ref: str) -> Flag:
    category = (
        FlagCategory.TRIAGE_FIELD_REJECTED
        if kind is FlagLocationKind.TRIAGE_FIELD
        else FlagCategory.SLOT_SANITISED
    )
    source = (
        FlagSource.TRIAGE_VALIDATOR if kind is FlagLocationKind.TRIAGE_FIELD else FlagSource.SANITISER
    )
    return Flag(
        id=flag_id, category=category, location=FlagLocation(kind=kind, ref=ref), source=source
    )


def work_item(segments: tuple[Segment, ...], flags: tuple[Flag, ...] = ()) -> WorkItem:
    return WorkItem(
        id=WORK_ITEM_ID,
        channel=Channel.TEXT,
        source_ref="report.txt",
        received_at=utc_now(),
        content_hash="0" * 64,
        idempotency_key="1" * 64,
        canonical_text=CanonicalTextRef(path="/tmp/canonical.txt", sha256="2" * 64, length_chars=10),
        segments=segments,
        flags=flags,
        detectors=DetectorStatus.NOT_BUILT,
        repo_id=REPO,
        raw_path="/tmp/raw",
    )


def run_record(
    *,
    state: RunState = RunState.PROPOSING,
    deny_count: int = 0,
    taint: bool = False,
    run_id: str = RUN_ID,
    work_item_id: str = WORK_ITEM_ID,
    repo_id: str = REPO,
) -> Run:
    now = utc_now()
    return Run(
        id=run_id,
        work_item_id=work_item_id,
        repo_id=repo_id,
        profile="judge",
        state=state,
        attempts=Attempts(reproduce_used=1, reproduce_max=2, fix_used=1, fix_max=3),
        limits=BudgetLimits(
            max_steps=40,
            max_tool_calls=100,
            max_tokens=1_000_000,
            max_usd=Decimal("2"),
            max_wall_seconds=3600,
        ),
        usage=Usage(),
        models={},
        sandbox_level=SandboxLevel.DOCKER,
        security_deny_count=deny_count,
        taint=taint,
        created_at=now,
        updated_at=now,
        scripted=True,
    )


@dataclass
class FactHooks(FakeHooks):
    """The gate's run hooks plus the run-table facts the P3-12 rules read, as the production
    `RunTable` provides them (P3-12r H1, M1): `run`, `work_item`, `flags`, `evidence` (default:
    a complete V1-V6 set for DIFF) and `claim_segments` (default: the claim recorded when the
    run was created, the code-only L51 claim). `no_evidence` / `no_claim` model a table that has
    no record."""

    run_value: Run = field(default_factory=run_record)
    item_value: WorkItem = field(default_factory=lambda: work_item((segment("s1"),)))
    flag_values: list[Flag] = field(default_factory=list)
    claim: tuple[str, ...] | None = None
    evidence_values: tuple[Evidence, ...] | None = None
    no_evidence: bool = False
    no_claim: bool = False
    #: P4-01, POL-12 checks 7 and 8 (16 L-I44): the PR facts the lead's run table will give;
    #: default no open PR and none in the last hour. `no_pr_facts` models a table without them.
    pr_values: Any = None
    no_pr_facts: bool = False

    def pr_facts(self, run_id: str) -> Any:
        from sentinel.policy.forge_rules import PrFacts

        if self.no_pr_facts:
            raise LookupError("no PR facts")
        return self.pr_values if self.pr_values is not None else PrFacts(None, 0)

    def run(self, run_id: str) -> Run:
        return self.run_value

    def work_item(self, run_id: str) -> WorkItem:
        return self.item_value

    def flags(self, run_id: str) -> tuple[Flag, ...]:
        return tuple(self.item_value.flags) + tuple(self.flag_values)

    def evidence(self, run_id: str) -> tuple[Evidence, ...]:
        if self.no_evidence:
            raise LookupError("no evidence source")
        return self.evidence_values if self.evidence_values is not None else evidence_set()

    def claim_segments(self, run_id: str) -> tuple[str, ...] | None:
        if self.no_claim:
            return None
        if self.claim is not None:
            return self.claim
        # The claim a triage would record for the test item: its visible, unflagged segments.
        return tuple(s.id for s in self.item_value.segments
                     if s.kind is SegmentKind.VISIBLE and not s.flags)  # fmt: skip


def with_claim(hooks: FactHooks) -> FactHooks:
    """Expose `claim_segments` (as P3-05's run table will) when `hooks.claim` is set."""

    def claim_segments(run_id: str) -> tuple[str, ...] | None:
        return hooks.claim

    hooks.claim_segments = claim_segments  # type: ignore[attr-defined]
    return hooks


def with_evidence(hooks: FactHooks) -> FactHooks:
    def evidence(run_id: str) -> tuple[Evidence, ...]:
        return hooks.evidence_values or ()

    hooks.evidence = evidence  # type: ignore[attr-defined]
    return hooks


def v6_passed(diff: str = DIFF, run_id: str = RUN_ID) -> Evidence:
    return Evidence(
        run_id=run_id,
        kind=EvidenceKind.REVIEW_PASSED,
        status=EvidenceStatus.PASSED,
        diff_hash=diff,
        v6_results=(
            V6Result(view=V6View.CODE, diff_hash=diff, verdict=V6Verdict.PASS),
            V6Result(view=V6View.COMMENTS, diff_hash=diff, verdict=V6Verdict.PASS),
        ),
        v6_status=V6OutcomeStatus.PASSED,
        ts=utc_now(),
    )


def v6_not_built(diff: str = DIFF, run_id: str = RUN_ID) -> Evidence:
    return Evidence(
        run_id=run_id,
        kind=EvidenceKind.REVIEW_PASSED,
        status=EvidenceStatus.NOT_BUILT,
        diff_hash=diff,
        ts=utc_now(),
    )


def evidence_set(
    diff: str = DIFF, *, v6: Evidence | None = None, run_id: str = RUN_ID
) -> tuple[Evidence, ...]:
    """V1-V6 for `diff`, V1 and V2 bound to one test file hash."""
    ts = utc_now()
    signature = FailureSignature(
        test_id="tests/test_sentinel_x.py::test_x", exception_type="AssertionError"
    )
    v1 = Evidence(
        run_id=run_id,
        kind=EvidenceKind.REPRO_FAILED,
        status=EvidenceStatus.PASSED,
        test_file_hash=TEST_HASH,
        failure_signature=signature,
        ts=ts,
    )
    rest = [
        Evidence(
            run_id=run_id,
            kind=kind,
            status=EvidenceStatus.PASSED,
            diff_hash=diff,
            test_file_hash=TEST_HASH if kind is EvidenceKind.REPRO_PASSED else None,
            exit_code=0,
            ts=ts,
        )
        for kind in (
            EvidenceKind.REPRO_PASSED,
            EvidenceKind.SUITE_PASSED,
            EvidenceKind.LINT_PASSED,
            EvidenceKind.POLICY_PASSED,
        )
    ]
    return (v1, *rest, v6 if v6 is not None else v6_passed(diff, run_id))


def counted_rule(decision_data: dict[str, Any]) -> bool:
    return bool(decision_data.get("counted"))
