# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The one definition of every argument grammar and ID format (14 §2 L135).

Rules for every grammar here (L135):
- full-match semantics only (`re.fullmatch`), so a trailing newline or any extra text fails;
- ASCII semantics (`re.ASCII`), so `\\w` is `[A-Za-z0-9_]` and look-alike letters cannot pass.

`policy/`, `tools/`, `sandbox/` and `forge/` import these; nobody copies a pattern. Path
matchers (POL-03 to POL-06) stay in `policy/` (L24, L135).

The grammars are checked by our validators, never sent to the API as JSON-schema `pattern`
(the API rejects lookaround; 12 §3), so the tool schemas stay accepted.
"""

from __future__ import annotations

import re
from typing import Annotated, Final

from pydantic import AfterValidator


def _compile(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.ASCII)


# --- POL-11 argument grammars (04 §4.4) ---------------------------------------------------

#: pytest node ID for `run_tests` and `failure_signature.test_id` (04 §4.4, REG T-04).
#: The leading `(?!-)` adds 04 §4.4 "any model argument that starts with `-` is rejected"
#: to the same pattern, so no caller can forget it. Path confinement (`..`, absolute paths)
#: is POL-02's job at open time, not the grammar's.
NODE_ID_RE: Final = _compile(r"(?!-)[\w/.-]+\.py(?:::[\w\[\]-]+)*")

#: `git_history` revision: 7-40 lowercase hex, or `HEAD~N` with 0 <= N <= 50, no leading zero
#: (04 §4.4). `HEAD` means the run's base commit, substituted by code (14 L132).
GIT_HISTORY_REVISION_RE: Final = _compile(r"[0-9a-f]{7,40}|HEAD~(?:[0-9]|[1-4][0-9]|50)")

#: Triage `revision` (model output used by code for the worktree checkout): no leading `-`,
#: at most 40 characters (04 §4.4; 09 §4).
TRIAGE_REVISION_RE: Final = _compile(r"[0-9A-Za-z][0-9A-Za-z._-]{0,39}")

# --- IDs and hashes -------------------------------------------------------------------------

#: A full git object ID chosen by code: SHA-1 (40 hex) or SHA-256 (64 hex) repositories.
GIT_OBJECT_ID_RE: Final = _compile(r"[0-9a-f]{40}|[0-9a-f]{64}")

#: SHA-256 digest, lowercase hex. Blob references use exactly this (14 L186).
SHA256_HEX_RE: Final = _compile(r"[0-9a-f]{64}")

#: Crockford base32 ULID, 26 characters; the first character is at most 7 (128 bits).
ULID_RE: Final = _compile(r"[0-7][0-9A-HJKMNP-TV-Z]{25}")

#: Branch names derive only from the work-item ULID (ID-01; REG T-26; 03 §9).
BRANCH_RE: Final = _compile(r"sentinel/[0-7][0-9A-HJKMNP-TV-Z]{25}")

#: Segment IDs: `s1, s2, ...` for visible, quoted-thread, attachment and meta segments;
#: `h1, h2, ...` for hidden segments (09 §2; 13 §2 L60).
SEGMENT_ID_RE: Final = _compile(r"[sh][1-9][0-9]{0,5}")

#: Flag IDs as in the marker `[removed: F3 push_request]` (09 §2).
FLAG_ID_RE: Final = _compile(r"F[1-9][0-9]{0,5}")

#: V6 hunk IDs `f1/h2` (09 §7).
HUNK_ID_RE: Final = _compile(r"f[0-9]{1,6}/h[0-9]{1,6}")

#: Rule IDs POL-01 to POL-27 (04 §4.2). POL-17 is retired (D13) and refused below.
RULE_ID_RE: Final = _compile(r"POL-(?:0[1-9]|1[0-9]|2[0-7])")
RETIRED_RULE_IDS: Final = frozenset({"POL-17"})

#: A Python identifier, ASCII only (09 §4 `reported_exception_types`; 09 §5 `exception_type`).
PY_IDENTIFIER_RE: Final = _compile(r"[A-Za-z_][A-Za-z0-9_]{0,99}")

#: Repository IDs of `[repos.<repo_id>]` (14 L92). They name directories such as
#: `.sentinel/sources/<repo_id>/`, so no `/`, no leading `.` or `-`; copies for parallel runs
#: take a numeric suffix (J-15), for example `roombook-2`.
REPO_ID_RE: Final = _compile(r"[a-z0-9][a-z0-9_-]{0,63}")

#: Profile names (`default`, `judge`; 03 §11).
PROFILE_RE: Final = _compile(r"[a-z][a-z0-9_-]{0,31}")

#: Permit IDs (gate-issued, 128 random bits as hex; 13 §2 L18, 14 L120).
PERMIT_ID_RE: Final = _compile(r"[0-9a-f]{32}")

#: The data-directory instance ID in `.sentinel/instance_id` (128 CSPRNG bits as hex; 14 L139,
#: L183). Containers carry it as `sentinel.instance=<id>`.
INSTANCE_ID_RE: Final = _compile(r"[0-9a-f]{32}")

#: Short machine tokens such as parse-warning codes and trigger channels. A token can still
#: spell words, so anything published (flag categories) uses a closed enum instead (09 §8).
TOKEN_RE: Final = _compile(r"[a-z][a-z0-9_]{0,47}")

#: A GitHub `owner/repo` (P3-LC, for `intake.refused`): owner letters, digits and `-`; repository
#: letters, digits, `.`, `_` and `-`. No spaces and no markup, so it cannot carry issue text.
GITHUB_REPOSITORY_RE: Final = _compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}")

#: A GitHub login as a sender key (P3-LC; L-H8): letters, digits, `-` and `_` (managed-user
#: suffixes), an optional `[bot]` suffix. A claim about the sender, never an identity.
GITHUB_LOGIN_RE: Final = _compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}(?:\[bot\])?")

#: The prefixes an intake refusal's rule ID may carry besides a POL rule ID (P3-04b; L-H8,
#: L-H20): `INTAKE` (size, empty, listing) and `INTAKE-CAP` (per-sender and queue caps).
INTAKE_RULE_PREFIXES: Final = frozenset({"INTAKE", "INTAKE-CAP"})

#: A reply-draft file relative to the run's data directory (P3-LC2; 04 POL-13): one to four
#: `/`-separated parts of letters, digits, `.`, `_` and `-`, none starting with `.` or `-`, so
#: there is no absolute path, no `..`, no hidden file and no option form; the name ends in `.md`,
#: so it names no control file of the data directory (`STOP`, `instance_id`, the database,
#: traces, locks, blobs). The writer still opens it path-safe, without following links.
DRAFT_PATH_RE: Final = _compile(
    r"(?:[A-Za-z0-9][A-Za-z0-9._-]{0,99}/){0,3}[A-Za-z0-9][A-Za-z0-9._-]{0,99}\.md"
)


def matches(grammar: re.Pattern[str], value: str) -> bool:
    """True when `value` fully matches `grammar` (L135 full-match semantics)."""
    return grammar.fullmatch(value) is not None


def is_rule_id(value: str) -> bool:
    """A known, non-retired rule ID (04 §4.2)."""
    return matches(RULE_ID_RE, value) and value not in RETIRED_RULE_IDS


def _checker(grammar: re.Pattern[str], what: str):
    def check(value: str) -> str:
        if grammar.fullmatch(value) is None:
            raise ValueError(f"not a valid {what}")
        return value

    return check


def _check_rule_id(value: str) -> str:
    if not is_rule_id(value):
        raise ValueError("not a known rule ID (POL-01..POL-27, POL-17 retired)")
    return value


def is_intake_rule_id(value: str) -> bool:
    """An intake refusal rule (P3-04b): a known POL rule ID or `INTAKE`/`INTAKE-CAP`, optionally
    followed by `:` and one snake_case token, for example `POL-26:label`, `INTAKE-CAP:queue_depth`."""
    prefix, sep, check = value.partition(":")
    if sep and not matches(TOKEN_RE, check):
        return False
    return is_rule_id(prefix) or prefix in INTAKE_RULE_PREFIXES


def _check_intake_rule_id(value: str) -> str:
    if not is_intake_rule_id(value):
        raise ValueError("not an intake rule ID (POL-NN, INTAKE or INTAKE-CAP, optional :token)")
    return value


# Annotated string types for pydantic models. Each one validates with the grammar above.
NodeId = Annotated[str, AfterValidator(_checker(NODE_ID_RE, "pytest node ID"))]
GitHistoryRevision = Annotated[
    str, AfterValidator(_checker(GIT_HISTORY_REVISION_RE, "git_history revision"))
]
TriageRevision = Annotated[str, AfterValidator(_checker(TRIAGE_REVISION_RE, "revision"))]
GitObjectId = Annotated[str, AfterValidator(_checker(GIT_OBJECT_ID_RE, "full git object ID"))]
Sha256Hex = Annotated[str, AfterValidator(_checker(SHA256_HEX_RE, "SHA-256 hex digest"))]
Ulid = Annotated[str, AfterValidator(_checker(ULID_RE, "ULID"))]
BranchName = Annotated[str, AfterValidator(_checker(BRANCH_RE, "sentinel/<ULID> branch"))]
SegmentId = Annotated[str, AfterValidator(_checker(SEGMENT_ID_RE, "segment ID"))]
FlagId = Annotated[str, AfterValidator(_checker(FLAG_ID_RE, "flag ID"))]
HunkId = Annotated[str, AfterValidator(_checker(HUNK_ID_RE, "hunk ID"))]
RuleId = Annotated[str, AfterValidator(_check_rule_id)]
PyIdentifier = Annotated[str, AfterValidator(_checker(PY_IDENTIFIER_RE, "Python identifier"))]
RepoId = Annotated[str, AfterValidator(_checker(REPO_ID_RE, "repository ID"))]
ProfileName = Annotated[str, AfterValidator(_checker(PROFILE_RE, "profile name"))]
PermitId = Annotated[str, AfterValidator(_checker(PERMIT_ID_RE, "permit ID"))]
InstanceId = Annotated[str, AfterValidator(_checker(INSTANCE_ID_RE, "instance ID"))]
Token = Annotated[str, AfterValidator(_checker(TOKEN_RE, "snake_case token"))]
GithubRepository = Annotated[
    str, AfterValidator(_checker(GITHUB_REPOSITORY_RE, "GitHub owner/repo"))
]
GithubLogin = Annotated[str, AfterValidator(_checker(GITHUB_LOGIN_RE, "GitHub login"))]
IntakeRuleId = Annotated[str, AfterValidator(_check_intake_rule_id)]
DraftPath = Annotated[str, AfterValidator(_checker(DRAFT_PATH_RE, "reply-draft path"))]
