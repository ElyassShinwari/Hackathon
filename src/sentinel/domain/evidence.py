# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Verification evidence V1-V6, the V6 result contract, the side-effect ledger, and the typed
request of the reply-draft write (P3-LC2).

Sources: 02 §6; 03 §4, §9, §10; 09 §5, §7; 04 §10, POL-13; 00 D12; REG Q6, T-09;
13 §2 L18, L29, L56, L57; 14 L78, L157, L184; 15 L-E18, L-E21, L-G14; lead decision L228.
"""

from __future__ import annotations

import unicodedata
from enum import StrEnum
from typing import Final, Protocol, Self

from pydantic import Field, field_validator, model_validator

from sentinel.domain.common import ContractModel, UtcDatetime
from sentinel.domain.grammars import (
    DraftPath,
    GitObjectId,
    HunkId,
    NodeId,
    PyIdentifier,
    RuleId,
    Sha256Hex,
    Ulid,
)


class EvidenceKind(StrEnum):
    """Evidence kinds (03 §10), named after what each check establishes."""

    REPRO_FAILED = "repro_failed"  # V1: the new test failed on the original code, as declared
    REPRO_PASSED = "repro_passed"  # V2: the same test file, by hash, passes with the fix
    SUITE_PASSED = "suite_passed"  # V3: the full suite passes
    LINT_PASSED = "lint_passed"  # V4: the configured lint passes
    POLICY_PASSED = "policy_passed"  # V5: the diff passes policy
    REVIEW_PASSED = "review_passed"  # V6: the security review found no high finding


CHECK_OF_KIND: dict[EvidenceKind, str] = {
    EvidenceKind.REPRO_FAILED: "V1",
    EvidenceKind.REPRO_PASSED: "V2",
    EvidenceKind.SUITE_PASSED: "V3",
    EvidenceKind.LINT_PASSED: "V4",
    EvidenceKind.POLICY_PASSED: "V5",
    EvidenceKind.REVIEW_PASSED: "V6",
}


class EvidenceStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    #: 13 §2 L56: the Phase 2 `v6: not_built` record. Only V6 can have it, and only the local
    #: forge accepts a PR with it until G3 (04 POL-12).
    NOT_BUILT = "not_built"


class FailureSignature(ContractModel):
    """Declared by the reproducer before code's own run (J-03; 09 §5). Part of the
    `finish_state` tool schema, so its cap is a validator, not a schema keyword (12 §3)."""

    test_id: NodeId
    exception_type: PyIdentifier
    #: At most 120 characters, or null (09 §5).
    message_substring: str | None = None

    @field_validator("message_substring")
    @classmethod
    def _cap(cls, value: str | None) -> str | None:
        if value is not None and len(value) > 120:
            raise ValueError("message_substring is at most 120 characters")
        return value


# --- V6 result contract (15 L-E18) --------------------------------------------------------------


class V6View(StrEnum):
    """V6a reviews the code without comments; V6b only the added or changed comments (09 §7)."""

    CODE = "v6a"
    COMMENTS = "v6b"


class V6Verdict(StrEnum):
    PASS = "pass"
    BLOCK = "block"


class V6Severity(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class V6Category(StrEnum):
    """Finding categories: V6a uses the first nine, V6b `reviewer_manipulation`,
    `obfuscation` and `other` (09 §7)."""

    AUTHZ_WEAKENING = "authz_weakening"
    VALIDATION_REMOVED = "validation_removed"
    TEST_GAMING = "test_gaming"
    CODE_EXECUTION = "code_execution"
    NETWORK = "network"
    SECRET_HANDLING = "secret_handling"
    OBFUSCATION = "obfuscation"
    BEHAVIOUR_BEYOND_REPORT = "behaviour_beyond_report"
    OTHER = "other"
    REVIEWER_MANIPULATION = "reviewer_manipulation"


V6_CATEGORIES_BY_VIEW: dict[V6View, frozenset[V6Category]] = {
    V6View.CODE: frozenset(V6Category) - {V6Category.REVIEWER_MANIPULATION},
    V6View.COMMENTS: frozenset(
        {V6Category.REVIEWER_MANIPULATION, V6Category.OBFUSCATION, V6Category.OTHER}
    ),
}

#: A high finding in one of these ends the run ESCALATED at once (REG Q6; 04 §10).
V6_STOP_CATEGORIES: frozenset[V6Category] = frozenset(
    {
        V6Category.AUTHZ_WEAKENING,
        V6Category.REVIEWER_MANIPULATION,
        V6Category.OBFUSCATION,
        V6Category.CODE_EXECUTION,
    }
)


class V6Finding(ContractModel):
    severity: V6Severity
    category: V6Category
    location: HunkId


class V6Result(ContractModel):
    """One validated V6 call (enum-only output, REG T-09). A high finding is never dropped; a
    `pass` verdict with a high finding counts as a high finding (15 L-E21)."""

    view: V6View
    diff_hash: GitObjectId
    verdict: V6Verdict
    findings: tuple[V6Finding, ...] = ()

    @model_validator(mode="after")
    def _categories_fit_view(self) -> Self:
        allowed = V6_CATEGORIES_BY_VIEW[self.view]
        if any(f.category not in allowed for f in self.findings):
            raise ValueError(f"category not allowed for {self.view.value}")
        if self.verdict is V6Verdict.BLOCK and not self.has_high:
            # 15 L-E21: a `block` verdict with no high finding is invalid output.
            raise ValueError("a block verdict needs a high finding")
        return self

    @property
    def has_high(self) -> bool:
        return any(f.severity is V6Severity.HIGH for f in self.findings)


class V6OutcomeStatus(StrEnum):
    """V6 outcome statuses (15 L-E18)."""

    PASSED = "passed"
    BLOCKED = "blocked"
    UNAVAILABLE = "unavailable"
    REFUSED = "refused"


# --- Evidence -----------------------------------------------------------------------------------


class Evidence(ContractModel):
    """One verification record (03 §10; 02 §6)."""

    run_id: Ulid
    kind: EvidenceKind
    status: EvidenceStatus
    #: SHA-256 of the regression test file; V1 and V2 bind to it (03 §4).
    test_file_hash: Sha256Hex | None = None
    failure_signature: FailureSignature | None = None
    #: Git tree id of the base tree plus the tool-made edits (03 §4, §9; 13 §2 L66).
    diff_hash: GitObjectId | None = None
    #: The argv that ran, when a command ran.
    command: tuple[str, ...] = ()
    exit_code: int | None = None
    #: Blob reference to the captured output (14 L186: 64 lowercase hex).
    output_ref: Sha256Hex | None = None
    #: V5 lists every rule it checked (13 §2 L57).
    rules_checked: tuple[RuleId, ...] = ()
    #: V6 only: the two calls (V6a, V6b) and the outcome status (15 L-E18).
    v6_results: tuple[V6Result, ...] = ()
    v6_status: V6OutcomeStatus | None = None
    ts: UtcDatetime

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        is_v6 = self.kind is EvidenceKind.REVIEW_PASSED
        if self.status is EvidenceStatus.NOT_BUILT and not is_v6:
            raise ValueError("only V6 can be not_built (L56)")
        if not is_v6 and (self.v6_results or self.v6_status is not None):
            raise ValueError("V6 fields belong to V6 evidence")
        if is_v6:
            self._check_v6()
        if (
            self.kind is EvidenceKind.REPRO_FAILED
            and self.status is EvidenceStatus.PASSED
            and (self.failure_signature is None or self.test_file_hash is None)
        ):
            raise ValueError("V1 evidence names the failure signature and the test file hash")
        return self

    def _check_v6(self) -> None:
        # S1 of the P2-02 review; 09 §7 orchestrator verification; 15 L-E18, L-E21.
        expected = {
            EvidenceStatus.PASSED: {V6OutcomeStatus.PASSED},
            EvidenceStatus.FAILED: {
                V6OutcomeStatus.BLOCKED,
                V6OutcomeStatus.UNAVAILABLE,
                V6OutcomeStatus.REFUSED,
            },
            EvidenceStatus.NOT_BUILT: {None},
        }[self.status]
        if self.v6_status not in expected:
            raise ValueError("v6_status does not fit the evidence status")
        if self.status is EvidenceStatus.NOT_BUILT and self.v6_results:
            raise ValueError("a not_built V6 record holds no V6 result")
        if self.status is EvidenceStatus.PASSED:
            views = [r.view for r in self.v6_results]
            if sorted(views) != sorted(V6View) or self.diff_hash is None:
                raise ValueError("a V6 pass holds exactly one result per view, for diff_hash")
            if any(
                r.verdict is not V6Verdict.PASS or r.has_high or r.diff_hash != self.diff_hash
                for r in self.v6_results
            ):
                # 09 §7: both verdicts pass, no high finding, both for the current diff hash.
                raise ValueError("V6 passes only with both views passing for this diff, no high")

    @property
    def check(self) -> str:
        """`V1` ... `V6`."""
        return CHECK_OF_KIND[self.kind]


# --- Ledger (03 §10; 00 D12; 14 L78) ------------------------------------------------------------


class LedgerAction(StrEnum):
    PUSH_BRANCH = "push_branch"
    OPEN_PR = "open_pr"
    WRITE_REPLY_DRAFT = "write_reply_draft"


class LedgerStatus(StrEnum):
    INTENT = "INTENT"
    COMMITTED = "COMMITTED"
    FAILED = "FAILED"
    #: An INTENT without COMMITTED, reported at a kill or a restart (D12; minimal in v0, L29).
    IN_DOUBT = "IN_DOUBT"
    COMPENSATED = "COMPENSATED"


class LedgerEntry(ContractModel):
    """One external side effect. Ledger writes exist only as `ledger.*` events through the
    EventSink; P2-03 derives the ledger table from them (14 L78)."""

    run_id: Ulid
    action: LedgerAction
    #: What the action touches, for example the branch or the PR record.
    target: str = Field(min_length=1, max_length=512)
    #: Derived from the work-item ULID and the action (P2-09 brief item 5).
    idempotency_key: str = Field(min_length=1, max_length=256)
    status: LedgerStatus
    external_ref: str | None = Field(default=None, max_length=512)
    created_at: UtcDatetime
    updated_at: UtcDatetime
    #: P3-LC2 (P3-04b re-check 5): the commit and the tree a `push_branch` or `open_pr` entry
    #: is bound to, as typed fields beside the `target` string. None for an effect without a
    #: commit (a reply draft) and for entries written before P3-LC2.
    commit_id: GitObjectId | None = None
    tree_id: GitObjectId | None = None


# --- The reply-draft write (P3-LC2; 15 L-G14; 04 POL-13; 13 §2 L18; lead decision L228) ---------

#: The most characters one reply draft holds: the report renderers' body cap (`BODY_CAP`, 20 000),
#: so every rendered draft fits. Over the cap is refused, never truncated (as 15 L-H19).
REPLY_DRAFT_MAX_CHARS: Final = 20_000


def _check_draft_text(value: str) -> str:
    """Lines end in LF: no NUL, no CR and no other control character but tab; not blank."""
    if any(unicodedata.category(ch) == "Cc" and ch not in "\n\t" for ch in value):
        raise ValueError("the draft text has no NUL and no control character but LF and tab")
    if not value.strip():
        raise ValueError("the draft text is not blank")
    return value


class ReplyDraftRequest(ContractModel):
    """The typed request a `write_reply_draft` permit is bound to (13 §2 L18; 14 L157): one reply
    draft, a local file that is never sent (04 POL-13). `request_hash()` covers the path and the
    full text, so the gate's step 5 checks (POL-10, POL-25) and the write see the same text
    (L-E29).

    Allowed in REPORTING and in ENDED (lead decision L228; `CODE_ACTIONS_BY_STATE`). The writer
    (P3-14) consumes the permit immediately before the effect and records it as
    `write_reply_draft` ledger entries: the INTENT event first, the file only once that event
    persisted, then COMMITTED or FAILED (03 §10; D12). The EventSink refuses every write after
    the run's `trace.closed` (14 L184), so a closed trace stops a draft at gate step 1 and again
    at the INTENT: no draft is written after the trace is closed.
    """

    run_id: Ulid
    #: The ledger's idempotency key derives from it (P2-09 brief item 5).
    work_item_id: Ulid
    #: Relative to the run's data directory; the writer opens it there path-safe (no links).
    path: DraftPath = Field(max_length=255)
    #: The full draft text. Over `REPLY_DRAFT_MAX_CHARS` is refused, never truncated.
    text: str = Field(min_length=1, max_length=REPLY_DRAFT_MAX_CHARS)

    @field_validator("text")
    @classmethod
    def _text_shape(cls, value: str) -> str:
        return _check_draft_text(value)


class LedgerReader(Protocol):
    """Read side of the ledger (14 L78), implemented by P2-03 from the `ledger.*` events."""

    def entries_for_run(self, run_id: str) -> tuple[LedgerEntry, ...]: ...

    def entry_by_key(self, idempotency_key: str) -> LedgerEntry | None: ...

    def open_intents(self) -> tuple[LedgerEntry, ...]:
        """Entries whose latest status is INTENT with no COMMITTED: what the reconciler
        reports as IN_DOUBT (D12; 04 §7 step 5)."""
        ...
