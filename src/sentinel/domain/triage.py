# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""TriageResult: the structured output of the one tool-less triage call (09 §4; REG T-09).

Phase 2 triage is code only (13 §2 L51); the model call arrives with P3-05. The type is fixed
now so P3-05 and P3-06b need no contract change (15 L-F8, L-F32). Every field is an enum, an ID
or a capped string; there is no free-form instruction field (T-09). Caps are enforced here,
not in the API schema, which cannot express them (12 §3).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Self

from pydantic import field_validator, model_validator

from sentinel.domain.common import ContractModel
from sentinel.domain.grammars import PyIdentifier, RepoId, SegmentId, TriageRevision
from sentinel.domain.run import Risk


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
