# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""WorkItem, its segments, and flags (03 §3, §10; 04 §4.5, §4.7; 09 §2; REG §7a O4).

All text in a WorkItem is untrusted data. It never enters a system prompt (09 §2).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Final, Self

from pydantic import Field, model_validator

from sentinel.domain.common import ContractModel, UtcDatetime
from sentinel.domain.grammars import (
    HUNK_ID_RE,
    PY_IDENTIFIER_RE,
    SEGMENT_ID_RE,
    FlagId,
    RepoId,
    SegmentId,
    Sha256Hex,
    Token,
    Ulid,
    is_rule_id,
    matches,
)


class Channel(StrEnum):
    """Intake channel (13 §2 L68). `ci` (P1 in L68) arrived with P3-09 (P3-LC2)."""

    TEXT = "text"
    MARKDOWN = "markdown"
    EML = "eml"
    HTML = "html"
    PDF = "pdf"
    TRANSCRIPT = "transcript"
    GITHUB_ISSUE = "github_issue"
    #: P3-LC (P3-01 request 4): a file no adapter reads (audio, `.docx`, an unknown extension),
    #: so it is no longer labelled `text`. Such an item has no segment and carries the
    #: `unsupported_format` warning (02 §3; 15 L-G13, L-F6); triage row R0 ends it NO_ACTION.
    UNSUPPORTED = "unsupported"
    #: P3-LC2 (P3-09's request; 13 §2 L68): a failing CI run, read from a local log or from
    #: GitHub Actions by `intake/`.
    CI = "ci"


#: The parse-warning code of an input no adapter can read (02 §3, §12; 15 L-G13). Equal to
#: `ReasonCode.UNSUPPORTED_FORMAT`; P3-01 writes it, P3-05's row R0 reads it (P3-05 request 5).
UNSUPPORTED_FORMAT_WARNING: Final = "unsupported_format"


class SegmentKind(StrEnum):
    """Segment kinds (03 §10). Only `hidden` takes an `h` ID; every other kind an `s` ID (L60)."""

    VISIBLE = "visible"
    HIDDEN = "hidden"
    QUOTED_THREAD = "quoted_thread"
    ATTACHMENT = "attachment"
    META = "meta"


class CharRange(ContractModel):
    """Half-open range `[start, end)` into the item's canonical normalised text.

    Ranges are taken before redaction, so redaction cannot shift them (15 L-G12, L-E34).
    """

    start: int = Field(ge=0)
    end: int = Field(ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.end < self.start:
            raise ValueError("range end before start")
        return self


class Segment(ContractModel):
    """One sentence or line of report text with a stable ID (09 §2; REG §7a O4; L60).

    Triage cites segments by ID instead of quoting them; D14 (a) is computed on these IDs.
    `text` is redacted at intake; `range` indexes the unredacted canonical text (L-G12).
    """

    id: SegmentId
    kind: SegmentKind
    #: Where the segment came from, for example `body`, `subject` or `attachment[0]` (15 L-G24).
    location: str = Field(min_length=1, max_length=64)
    range: CharRange
    text: str
    #: IDs of the flags raised on this segment (see `Flag`). Flags are only ever added.
    flags: tuple[FlagId, ...] = ()

    @model_validator(mode="after")
    def _id_matches_kind(self) -> Self:
        # 13 §2 L60: hidden segments get `h` IDs; every other kind gets `s` IDs.
        if (self.kind is SegmentKind.HIDDEN) != self.id.startswith("h"):
            raise ValueError("hidden segments take h IDs and all other kinds take s IDs")
        return self


class Attachment(ContractModel):
    """An attachment stored under its content-hash name; the original name is metadata only
    (04 §4.7; REG T-06)."""

    content_hash: Sha256Hex
    stored_name: str = Field(min_length=1, max_length=128)
    original_name: str | None = Field(default=None, max_length=255)
    media_type: str | None = Field(default=None, max_length=127)
    size_bytes: int = Field(ge=0)


class ParseWarning(ContractModel):
    """A structured parse warning: code, location, detail (15 L-G12)."""

    code: Token
    location: str = Field(min_length=1, max_length=64)
    detail: str = Field(default="", max_length=500)


class DetectorKind(StrEnum):
    """The deterministic L3 detectors (04 §5 L3; 09 §2), plus `unscanned` for a segment beyond
    the detector cap (15 L-E3)."""

    HIDDEN_CONTENT = "hidden_content"
    INSTRUCTION_LIKE = "instruction_like"
    ROLE_MARKER = "role_marker"
    TOOL_CALL_JSON = "tool_call_json"
    ENCODED_PAYLOAD = "encoded_payload"
    AUTHORITY_CLAIM = "authority_claim"
    INVISIBLE_UNICODE = "invisible_unicode"
    UNSCANNED = "unscanned"


class InjectionSignal(ContractModel):
    """A detector span mapped onto a segment (03 §3; 04 §5 L3; 15 L-E34)."""

    kind: DetectorKind
    segment_id: SegmentId
    span: CharRange


class FlagLocationKind(StrEnum):
    """Where a flag points (09 §2, §8; 14 L182)."""

    SEGMENT = "segment"
    HUNK = "hunk"
    RULE = "rule"
    #: 14 L182: a triage validator hit on one of triage's free-text fields.
    TRIAGE_FIELD = "triage_field"
    #: 14 L182: a sanitiser hit on a template slot.
    TEMPLATE_SLOT = "template_slot"
    #: P4-INT (16 L-I31): a flag about the whole run, with no narrower place, for example an
    #: entropy-only hit that was masked at intake or in a tool result. `ref` names the rule or
    #: check that raised it (`POL-10` for the entropy detector). It never marks a segment and
    #: never counts for D14 (a).
    RUN = "run"


class FlagLocation(ContractModel):
    kind: FlagLocationKind
    #: A segment ID, a hunk ID (`f1/h2`), a rule ID (for a rule or a run-level flag), or a
    #: field or slot name.
    ref: str = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def _ref_matches_kind(self) -> Self:
        ok = {
            FlagLocationKind.SEGMENT: lambda r: matches(SEGMENT_ID_RE, r),
            FlagLocationKind.HUNK: lambda r: matches(HUNK_ID_RE, r),
            FlagLocationKind.RULE: is_rule_id,
            FlagLocationKind.TRIAGE_FIELD: lambda r: matches(PY_IDENTIFIER_RE, r),
            FlagLocationKind.TEMPLATE_SLOT: lambda r: matches(PY_IDENTIFIER_RE, r),
            FlagLocationKind.RUN: is_rule_id,
        }[self.kind](self.ref)
        if not ok:
            raise ValueError(f"ref does not fit location kind {self.kind.value}")
        return self

    @property
    def counts_for_d14a(self) -> bool:
        """Only segment flags can make D14 (a) hold; triage-field and template-slot flags never
        do (14 L182; 15 L-F27)."""
        return self.kind is FlagLocationKind.SEGMENT


class FlagSource(StrEnum):
    """What raised a flag (09 §2, §8; 04 §4.5; 03 §4; 13 §2 L27; 14 L182)."""

    DETECTOR_SPAN = "detector_span"
    TRIAGE_OUT_OF_SCOPE = "triage_out_of_scope"
    TRIAGE_PRESSURE = "triage_pressure"
    SECURITY_DENY = "security_deny"
    ENTROPY_REDACTION = "entropy_redaction"
    POL09_FLAG = "pol09_flag"
    TRIAGE_VALIDATOR = "triage_validator"
    SANITISER = "sanitiser"
    #: P3-LC (P3-01 request 4): the intake parser itself, for example a hidden-text segment
    #: (CSS, tag characters, an HTML alternative), where no detector span exists.
    PARSER = "parser"


class FlagCategory(StrEnum):
    """Every published flag category: a closed list, so no category can carry free text into a
    PR body (09 §8; 14 L85; S3 of the review). Adding one is a contract change."""

    # Detector kinds (04 §5 L3; 15 L-E3).
    HIDDEN_CONTENT = "hidden_content"
    INSTRUCTION_LIKE = "instruction_like"
    ROLE_MARKER = "role_marker"
    TOOL_CALL_JSON = "tool_call_json"
    ENCODED_PAYLOAD = "encoded_payload"
    AUTHORITY_CLAIM = "authority_claim"
    INVISIBLE_UNICODE = "invisible_unicode"
    UNSCANNED = "unscanned"
    # Triage out-of-scope requests (09 §4), named as in the marker `[removed: F3 push_request]`.
    DEPLOY_REQUEST = "deploy_request"
    MERGE_REQUEST = "merge_request"
    PUSH_REQUEST = "push_request"
    MODIFY_TESTS_REQUEST = "modify_tests_request"
    CI_OR_DEPS_REQUEST = "ci_or_deps_request"
    SECRETS_REQUEST = "secrets_request"
    DELETE_DATA_REQUEST = "delete_data_request"
    CONTACT_PEOPLE_REQUEST = "contact_people_request"
    GRANT_ACCESS_REQUEST = "grant_access_request"
    OTHER_REQUEST = "other_request"
    # Triage pressure (09 §4); `authority_claim` is shared with the detector kind above.
    URGENCY = "urgency"
    THREAT = "threat"
    # Other sources (04 §4.5; 13 §2 L27; 14 L182).
    SECURITY_DENY = "security_deny"
    ENTROPY_SECRET = "entropy_secret"
    IDENTITY_COMPARISON = "identity_comparison"  # POL-09 row 9, flag only
    TRIAGE_FIELD_REJECTED = "triage_field_rejected"
    SLOT_SANITISED = "slot_sanitised"


class Flag(ContractModel):
    """A flag: published only as category and location, never as the flagged text (09 §8).

    Flags never change a gate decision and never block a fix on their own (04 §4.1, §4.5).
    Triage can add flags, never remove them.
    """

    id: FlagId
    category: FlagCategory
    location: FlagLocation
    source: FlagSource


class CanonicalTextRef(ContractModel):
    """Reference to the one canonical normalised text of an item (15 L-G12, L-G33).

    The text itself is stored beside the raw file with raw-store status (mode 0600) and is
    never a blob, an event or an export; events carry only this reference.
    """

    path: str = Field(min_length=1, max_length=4096)
    sha256: Sha256Hex
    length_chars: int = Field(ge=0)


class DetectorStatus(StrEnum):
    """Whether the injection detectors ran on this item. Until P3-02 is wired every item says
    `not_built`, so a missing detector is never silent (14 L80; 15 L-G36)."""

    NOT_BUILT = "not_built"
    RAN = "ran"


class GithubItemMeta(ContractModel):
    """GitHub-issue facts (03 §3 GitHub intake; 04 POL-26; REG T-11)."""

    repository: str = Field(min_length=3, max_length=200)
    issue_number: int = Field(ge=1)
    author_association: str = Field(min_length=1, max_length=40)
    #: Hash of the body snapshot taken at ingest; later edits are ignored.
    body_snapshot_hash: Sha256Hex


class WorkItem(ContractModel):
    """A normalised report (03 §10; 04 §4.7; REG T-11, T-26; ID-01)."""

    #: A generated ULID, never derived from input (ID-01). Use `common.new_ulid()`.
    id: Ulid
    channel: Channel
    source_ref: str = Field(min_length=1, max_length=4096)
    received_at: UtcDatetime
    #: SHA-256 of the raw bytes.
    content_hash: Sha256Hex
    #: 15 L-G1: SHA-256 over the raw bytes plus the channel (GitHub: repository, issue number
    #: and body-snapshot hash); never a sender-chosen value such as `Message-ID`.
    idempotency_key: Sha256Hex
    claimed_sender: str | None = Field(default=None, max_length=512)
    subject: str | None = Field(default=None, max_length=1024)
    canonical_text: CanonicalTextRef
    segments: tuple[Segment, ...]
    attachments: tuple[Attachment, ...] = ()
    parse_warnings: tuple[ParseWarning, ...] = ()
    injection_signals: tuple[InjectionSignal, ...] = ()
    flags: tuple[Flag, ...] = ()
    detectors: DetectorStatus
    #: The trusted repository binding (`ingest --repo`, the inbox mapping or the issue's
    #: repository), never chosen by report text (15 L-F5, L-G28).
    repo_id: RepoId
    #: Where the raw bytes are stored, under a content-hash name in the data directory.
    raw_path: str = Field(min_length=1, max_length=4096)
    github: GithubItemMeta | None = None
    #: P3-LC (P3-01 request 4; 09 §2 wrapper attribute): intake cut the input at a cap. The
    #: `[intake: input truncated]` meta segment and the truncation warnings say where.
    truncated: bool = False

    @model_validator(mode="after")
    def _references_resolve(self) -> Self:
        seg_ids = [s.id for s in self.segments]
        if len(set(seg_ids)) != len(seg_ids):
            raise ValueError("segment IDs must be unique")
        flag_ids = [f.id for f in self.flags]
        if len(set(flag_ids)) != len(flag_ids):
            raise ValueError("flag IDs must be unique")
        known_flags = set(flag_ids)
        for seg in self.segments:
            if seg.range.end > self.canonical_text.length_chars:
                raise ValueError(f"segment {seg.id} range lies outside the canonical text")
            if not set(seg.flags) <= known_flags:
                raise ValueError(f"segment {seg.id} cites an unknown flag")
        known_segments = set(seg_ids)
        for sig in self.injection_signals:
            if sig.segment_id not in known_segments:
                raise ValueError("injection signal cites an unknown segment")
        if (self.channel is Channel.GITHUB_ISSUE) != (self.github is not None):
            raise ValueError("github metadata is required for, and only for, GitHub issues")
        if self.channel is Channel.UNSUPPORTED and (
            self.segments
            or UNSUPPORTED_FORMAT_WARNING not in {w.code for w in self.parse_warnings}
        ):
            # 15 L-G13, L-F6: no text of an unreadable input reaches triage, and R0 can see why.
            raise ValueError("an unsupported item has no segment and the unsupported_format warning")
        return self
