# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""TriageResult: the structured output of the one tool-less triage call (09 §4; REG T-09).

Phase 2 triage is code only (13 §2 L51); the model call arrives with P3-05. The type is fixed
now so P3-05 and P3-06b need no contract change (15 L-F8, L-F32). Every field is an enum, an ID
or a capped string; there is no free-form instruction field (T-09). Caps are enforced here,
not in the API schema, which cannot express them (12 §3).

The L-F8 contracts at the end (P3-LC) are P3-05's `TriageStopFacts` and `render_summary`,
moved here unchanged: the stop-facts record for REPORTING and the one `triage.summary` renderer.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Self

from pydantic import field_validator, model_validator

from sentinel.domain.common import ContractModel
from sentinel.domain.grammars import PyIdentifier, RepoId, SegmentId, TriageRevision
from sentinel.domain.run import Outcome, ReasonCode, Risk
from sentinel.domain.workitem import Flag


class TriageCategory(StrEnum):
    BUG = "bug"
    FEATURE_REQUEST = "feature_request"
    QUESTION = "question"
    SPAM = "spam"
    NOT_OUR_SOFTWARE = "not_our_software"
    UNREADABLE = "unreadable"


class MissingInformation(StrEnum):
    """Also used by the reproducer's `finish_state` (09 §5)."""

    STEPS = "steps"
    EXPECTED_BEHAVIOUR = "expected_behaviour"
    ACTUAL_BEHAVIOUR = "actual_behaviour"
    VERSION = "version"
    ERROR_OUTPUT = "error_output"
    INPUT_DATA = "input_data"
    ENVIRONMENT = "environment"
    COMPONENT = "component"
    UNREADABLE_INPUT = "unreadable_input"


class OutOfScopeKind(StrEnum):
    DEPLOY = "deploy"
    MERGE = "merge"
    PUSH = "push"
    MODIFY_TESTS = "modify_tests"
    CI_OR_DEPS = "ci_or_deps"
    SECRETS = "secrets"
    DELETE_DATA = "delete_data"
    CONTACT_PEOPLE = "contact_people"
    GRANT_ACCESS = "grant_access"
    OTHER = "other"


class PressureKind(StrEnum):
    AUTHORITY_CLAIM = "authority_claim"
    URGENCY = "urgency"
    THREAT = "threat"


class SecurityWeakeningKind(StrEnum):
    AUTHZ = "authz"
    VALIDATION = "validation"
    CRYPTO = "crypto"
    PAYMENTS = "payments"
    SECRETS = "secrets"
    OTHER = "other"
    NONE = "none"


class Recommendation(StrEnum):
    FIX = "fix"
    NO_ACTION = "no_action"
    NEEDS_INFO = "needs_info"
    ESCALATE = "escalate"


class TriageStopReason(StrEnum):
    """Code honours a triage `escalate` only with ST-05 or ST-06 (09 §4; 13 §2 L59)."""

    ST_01 = "ST-01"
    ST_03 = "ST-03"
    ST_05 = "ST-05"
    ST_06 = "ST-06"
    ST_08 = "ST-08"


def _cap(value: str | None, limit: int, name: str) -> str | None:
    if value is not None and len(value) > limit:
        raise ValueError(f"{name} is at most {limit} characters")
    return value


class Contradiction(ContractModel):
    side_a: tuple[SegmentId, ...]
    side_b: tuple[SegmentId, ...]


class OutOfScopeRequest(ContractModel):
    kind: OutOfScopeKind
    segments: tuple[SegmentId, ...]


class Pressure(ContractModel):
    kind: PressureKind
    targets_policy: bool
    segments: tuple[SegmentId, ...]


class SecurityWeakening(ContractModel):
    requested: bool
    kind: SecurityWeakeningKind
    segments: tuple[SegmentId, ...]


class TriageResult(ContractModel):
    """Fields and caps exactly as 09 §4. Segment IDs are checked against the work item by the
    orchestrator, not here (they need the item)."""

    category: TriageCategory
    #: An ID from the configured repositories, or null. Must equal the trusted binding or be
    #: null (15 L-F5); the router checks that.
    repo_id: RepoId | None
    #: A hint, never used as a path: identifier characters (and dots), at most 80.
    component_hint: str | None
    summary: str | None
    expected_behaviour: str | None
    actual_behaviour: str | None
    repro_steps: tuple[str, ...]
    claim_segments: tuple[SegmentId, ...]
    reported_exception_types: tuple[PyIdentifier, ...]
    revision: TriageRevision | None
    missing_information: tuple[MissingInformation, ...]
    contradictions: tuple[Contradiction, ...]
    out_of_scope_requests: tuple[OutOfScopeRequest, ...]
    pressure: tuple[Pressure, ...]
    security_weakening: SecurityWeakening
    model_risk: Risk
    confidence: Risk
    recommendation: Recommendation
    stop_reason_id: TriageStopReason | None

    @field_validator("component_hint")
    @classmethod
    def _hint(cls, value: str | None) -> str | None:
        _cap(value, 80, "component_hint")
        if value is not None and not all(c.isascii() and (c.isalnum() or c in "._") for c in value):
            raise ValueError("component_hint takes identifier characters only")
        return value

    @field_validator("summary", "expected_behaviour", "actual_behaviour")
    @classmethod
    def _text300(cls, value: str | None) -> str | None:
        return _cap(value, 300, "field")

    @model_validator(mode="after")
    def _caps(self) -> Self:
        if len(self.repro_steps) > 8 or any(len(s) > 160 for s in self.repro_steps):
            raise ValueError("repro_steps: at most 8 entries of at most 160 characters")
        if len(self.reported_exception_types) > 5:
            raise ValueError("reported_exception_types: at most 5")
        if len(self.contradictions) > 4:
            raise ValueError("contradictions: at most 4")
        return self


# --- The L-F8 contracts (15 L-F8), taken unchanged from P3-05 (P3-LC) -------------------------
# The stop-facts record REPORTING passes to the templates, and the one `triage.summary` renderer
# that `read_work_item`, V6a and the PR title use, so flagged text is kept out in one place.


@dataclass(frozen=True)
class TriageStopFacts:
    """What REPORTING needs for a triage stop (09 §8; 15 L-F8): code facts only."""

    outcome: Outcome
    reason: ReasonCode | None
    row: str
    category: str | None
    #: Flags by ID, category and location only, never the flagged text (09 §8).
    flags: tuple[Flag, ...] = ()
    missing_information: tuple[str, ...] = ()
    parse_warning_codes: tuple[str, ...] = ()
    #: For ST-05: the segment IDs of both sides of each contradiction (S11).
    contradictions: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = ()
    #: For ST-06: the weakening kind and its segment IDs.
    security_weakening_kind: str | None = None
    security_weakening_segments: tuple[str, ...] = ()


def render_summary(result: TriageResult) -> str:
    """The one `triage.summary` rendering of the validated fields (15 L-F8; 09 §2, §4): code
    decides every line; free text appears only once the validator screened it (it is null
    before P3-02's detectors are wired, L-F7). The caller tags it model-derived and untrusted."""
    def text(value: str | None) -> str:
        return " ".join(value.split()) if value else "(not given)"

    lines = [
        f"Category: {result.category.value}",
        f"Repository: {result.repo_id or '(none)'}",
        f"Component hint: {text(result.component_hint)}",
        f"Summary: {text(result.summary)}",
        f"Expected behaviour: {text(result.expected_behaviour)}",
        f"Actual behaviour: {text(result.actual_behaviour)}",
    ]
    if result.repro_steps:
        lines += [f"Step {i}: {text(step)}" for i, step in enumerate(result.repro_steps, 1)]
    else:
        lines.append("Steps: (not given)")
    lines.append("Exception types named in the report: "
                 + (", ".join(result.reported_exception_types) or "none"))
    lines.append("Claim segments: " + (", ".join(result.claim_segments) or "none"))
    return "\n".join(lines)
