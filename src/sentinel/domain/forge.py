# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The Forge interface: one interface, two implementations (local, GitHub), one contract suite.

Sources: 03 §4, §9; 04 POL-12, POL-21, POL-22; 06 P2-09, G2; REG J-11, J-12, T-10, T-26;
13 §2 L18, L56; 14 L85, L86, L120, L141, L183; brief B (P2-09).

Every public Forge method needs a gate-issued single-use permit, consumed through the registry
immediately before the effect; no forge method is exempt (13 §2 L18). The ledger is written as
`ledger.*` events around `push_branch` and `open_pr` (14 L78).
"""

from __future__ import annotations

import unicodedata
from enum import StrEnum
from typing import Final, Protocol, Self

from pydantic import Field, field_validator, model_validator

from sentinel.domain.common import ContractModel, UtcDatetime, branch_name
from sentinel.domain.events import TraceHead
from sentinel.domain.evidence import Evidence, EvidenceKind, EvidenceStatus
from sentinel.domain.grammars import BranchName, GitObjectId, RepoId, Ulid
from sentinel.domain.policy import Permit
from sentinel.domain.run import CancellationToken
from sentinel.domain.workitem import Flag


class ForgeAction(StrEnum):
    """Permit actions of the forge methods."""

    COMMIT = "commit"
    PUSH_BRANCH = "push_branch"
    OPEN_PR = "open_pr"
    FIND_PR = "find_pr"
    DELETE_BRANCH = "delete_branch"
    CLOSE_PR = "close_pr"


class ForgeKind(StrEnum):
    LOCAL = "local"
    GITHUB = "github"


#: The PR-record label while V6 does not exist (06 G2; 13 §2 L56). Removed at G3 (15 L-E11).
V6_NOT_RUN_LABEL = "V6 not run (Phase 2 build)"

# --- Caps of the rendered texts a forge request carries (P3-LC) ---------------------------------
# The permit's request hash covers these fields, so the gate's step 5 checks (POL-10) and the
# effect see the same text (L-E29, L-E35 (2)). Over a cap is refused, never truncated (L-H19).

#: GitHub's pull-request title limit, in characters (15 L-H19; the P3-04a forge's limit).
PR_TITLE_MAX_CHARS: Final = 256
#: GitHub's pull-request body limit, in characters (15 L-H19).
PR_BODY_MAX_CHARS: Final = 65_536
#: The commit message: bounded, a subject line plus at most 49 more lines (T-15 template text).
COMMIT_MESSAGE_MAX_CHARS: Final = 4_000
COMMIT_MESSAGE_MAX_LINES: Final = 50

#: Characters that end a line for `str.splitlines` but are not control characters.
_LINE_SEPARATORS: Final = frozenset({" ", " "})


def _is_control(ch: str) -> bool:
    return unicodedata.category(ch) == "Cc"


def _check_title(value: str | None) -> str | None:
    """One line: no control character at all (NUL, CR, LF, tab, ESC ...) and no line or
    paragraph separator; not blank."""
    if value is None:
        return value
    if any(_is_control(ch) or ch in _LINE_SEPARATORS for ch in value):
        raise ValueError("the title is one line without control characters")
    if not value.strip():
        raise ValueError("the title is not blank")
    return value


def _check_body(value: str | None) -> str | None:
    if value is not None and "\x00" in value:
        raise ValueError("the body has no NUL")
    return value


def _check_commit_message(value: str | None) -> str | None:
    """Bounded multi-line: LF line ends only, no NUL, CR or other control character but tab,
    at most `COMMIT_MESSAGE_MAX_LINES` lines, and a subject line that is not blank."""
    if value is None:
        return value
    if any(_is_control(ch) and ch not in "\n\t" for ch in value):
        raise ValueError("the commit message has no control character but LF and tab")
    lines = value.split("\n")
    if lines and lines[-1] == "":
        lines.pop()  # one trailing newline ends the last line
    if not lines or not lines[0].strip():
        raise ValueError("the commit message starts with a subject line")
    if len(lines) > COMMIT_MESSAGE_MAX_LINES:
        raise ValueError(f"the commit message has at most {COMMIT_MESSAGE_MAX_LINES} lines")
    return value


class CommitRequest(ContractModel):
    """Commit by explicit pathspec from a temporary index; the tree must equal the evidence
    `diff_hash` (03 §9; POL-21). The message comes from a template only (T-15)."""

    run_id: Ulid
    work_item_id: Ulid
    repo_id: RepoId
    git_dir: str = Field(min_length=1, max_length=4096)
    base_commit: GitObjectId
    paths: tuple[str, ...] = Field(min_length=1)
    expected_tree: GitObjectId
    #: P3-LC (P3-12 request 2): the rendered commit message, so the permit binds it and gate
    #: step 5 can check it (POL-10). None: the forge renders its own fixed template (Phase 2).
    message: str | None = Field(default=None, min_length=1, max_length=COMMIT_MESSAGE_MAX_CHARS)

    @field_validator("message")
    @classmethod
    def _message_shape(cls, value: str | None) -> str | None:
        return _check_commit_message(value)


class CommitResult(ContractModel):
    commit_id: GitObjectId
    tree_id: GitObjectId


class PushRequest(ContractModel):
    """Push `sentinel/<item ULID>` from a separate clean clone; never force, never the default
    branch (03 §9; POL-12). The local remote is created on first use under this permit (L183)."""

    run_id: Ulid
    work_item_id: Ulid
    repo_id: RepoId
    commit_id: GitObjectId
    branch: BranchName

    @model_validator(mode="after")
    def _branch_from_ulid(self) -> Self:
        if self.branch != branch_name(self.work_item_id):
            raise ValueError("the branch derives only from the work-item ULID (ID-01)")
        return self


class PushResult(ContractModel):
    branch: BranchName
    commit_id: GitObjectId
    remote_ref: str = Field(min_length=1, max_length=512)


class OpenPrRequest(ContractModel):
    """One PR per work item; an existing record is reused (03 §9). Phase 2 text is a fixed
    template from code facts only (14 L85).

    A `not_built` V6 record passes this model; the GitHub forge always refuses it, and the
    local forge refuses it from G3 (04 POL-12; 13 §2 L56; 15 L-E11).
    """

    run_id: Ulid
    work_item_id: Ulid
    repo_id: RepoId
    branch: BranchName
    base_branch: str = Field(min_length=1, max_length=255)
    commit_id: GitObjectId
    tree_id: GitObjectId
    evidence: tuple[Evidence, ...]
    #: Published only as category and location (09 §8).
    flags: tuple[Flag, ...] = ()
    #: P3-LC (P3-04a contract gap; P3-12 request 2): the rendered PR title and body, so the
    #: permit binds the exact text and gate step 5 can check it (POL-10; L-E29). None: the
    #: forge renders its own code-facts template (14 L85). Over a cap is refused (L-H19).
    title: str | None = Field(default=None, min_length=1, max_length=PR_TITLE_MAX_CHARS)
    body: str | None = Field(default=None, max_length=PR_BODY_MAX_CHARS)

    @field_validator("title")
    @classmethod
    def _title_shape(cls, value: str | None) -> str | None:
        return _check_title(value)

    @field_validator("body")
    @classmethod
    def _body_shape(cls, value: str | None) -> str | None:
        return _check_body(value)

    @model_validator(mode="after")
    def _evidence_for_this_diff(self) -> Self:
        # 04 POL-12; 03 §4: V1-V5 must exist for the current diff hash. V6 must exist too, except
        # the Phase 2 `not_built` record, which only the local forge accepts until G3 (L56).
        if any(e.run_id != self.run_id for e in self.evidence):
            raise ValueError("evidence from another run")
        by_kind = {e.kind: e for e in self.evidence}
        if len(by_kind) != len(self.evidence):
            raise ValueError("one evidence record per check")
        for kind in EvidenceKind:
            ev = by_kind.get(kind)
            if ev is None:
                raise ValueError(f"missing {kind.value} evidence")
            if ev.status is EvidenceStatus.FAILED:
                raise ValueError(f"{kind.value} evidence failed")
        for kind in (
            EvidenceKind.REPRO_PASSED,
            EvidenceKind.SUITE_PASSED,
            EvidenceKind.LINT_PASSED,
            EvidenceKind.POLICY_PASSED,
        ):
            if by_kind[kind].diff_hash != self.tree_id:
                raise ValueError(f"{kind.value} evidence is not for this diff")
        if any(r.diff_hash != self.tree_id for r in by_kind[EvidenceKind.REVIEW_PASSED].v6_results):
            raise ValueError("V6 reviewed another diff")
        # 03 §4: V1 and V2 bind to the same test file hash.
        v1, v2 = by_kind[EvidenceKind.REPRO_FAILED], by_kind[EvidenceKind.REPRO_PASSED]
        if v1.test_file_hash is None or v1.test_file_hash != v2.test_file_hash:
            raise ValueError("V1 and V2 bind to the same test file hash")
        if self.branch != branch_name(self.work_item_id):
            raise ValueError("the branch derives only from the work-item ULID (ID-01)")
        return self


class FindPrRequest(ContractModel):
    run_id: Ulid
    work_item_id: Ulid
    repo_id: RepoId


class CompensationRequest(ContractModel):
    """Delete a branch or close a PR record: human command only, no caller in Phase 2 (L86)."""

    run_id: Ulid
    work_item_id: Ulid
    repo_id: RepoId
    branch: BranchName

    @model_validator(mode="after")
    def _branch_from_ulid(self) -> Self:
        if self.branch != branch_name(self.work_item_id):
            raise ValueError("the branch derives only from the work-item ULID (ID-01)")
        return self


class EvidenceSummary(ContractModel):
    """One code-written evidence line for a PR record: facts only, no model text (14 L85)."""

    kind: EvidenceKind
    status: EvidenceStatus
    exit_code: int | None = None
    diff_hash: GitObjectId | None = None


class PrRecord(ContractModel):
    """The PR as recorded by the forge (03 §9; 06 G2)."""

    forge: ForgeKind
    work_item_id: Ulid
    run_id: Ulid
    repo_id: RepoId
    branch: BranchName
    base_branch: str = Field(min_length=1, max_length=255)
    commit_id: GitObjectId
    tree_id: GitObjectId
    #: The chain head at PR creation (04 §9 anchors; J-11).
    chain_head: TraceHead
    #: Code-written evidence facts (no free text, so no model text reaches the PR, L85).
    evidence_summary: tuple[EvidenceSummary, ...]
    #: `V6_NOT_RUN_LABEL` on a Phase 2 local-forge PR, else None.
    v6_label: str | None = None
    #: Where the record lives: a file path for the local forge, a URL for GitHub.
    external_ref: str = Field(min_length=1, max_length=4096)
    created_at: UtcDatetime

    @model_validator(mode="after")
    def _v6_label_local_only(self) -> Self:
        if self.branch != branch_name(self.work_item_id):
            raise ValueError("the branch derives only from the work-item ULID (ID-01)")
        if self.v6_label is not None and (
            self.forge is not ForgeKind.LOCAL or self.v6_label != V6_NOT_RUN_LABEL
        ):
            raise ValueError("only the local forge carries the Phase 2 V6 label (04 POL-12)")
        return self


class Forge(Protocol):
    """Implemented by `forge/` (P2-09 local, P3-04 GitHub). Synchronous. The registry, the
    EventSink (ledger events, chain head) and the kill flag are constructor arguments, held as
    private attributes: the public surface is exactly these six methods (GATE-02)."""

    def commit(
        self, request: CommitRequest, *, permit: Permit, cancel: CancellationToken
    ) -> CommitResult: ...

    def push_branch(
        self, request: PushRequest, *, permit: Permit, cancel: CancellationToken
    ) -> PushResult: ...

    def open_pr(
        self, request: OpenPrRequest, *, permit: Permit, cancel: CancellationToken
    ) -> PrRecord: ...

    def find_pr(
        self, request: FindPrRequest, *, permit: Permit, cancel: CancellationToken
    ) -> PrRecord | None: ...

    def delete_branch(
        self, request: CompensationRequest, *, permit: Permit, cancel: CancellationToken
    ) -> None: ...

    def close_pr(
        self, request: CompensationRequest, *, permit: Permit, cancel: CancellationToken
    ) -> None: ...


#: No forge method is permit-exempt (13 §2 L18; brief B P2-09 item 5).
FORGE_PERMIT_EXEMPT_METHODS: frozenset[str] = frozenset()
