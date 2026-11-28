# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""V6, the security review: two tool-less calls with enum-only output (P3-06a).

Sources: 02 §6; 03 §4, §5, §7; 04 §5 L2, L6, §10; 09 §1-§3, §7, §8, §9; 12 §3, §4; REG T-09, T-14,
T-17, Q6, Q12; 13 §2 L28, L36, L37, L41, L44, L50; 14 L180, L182; 15 L-E11, L-E18-L-E25, L-E28.

- V6a reviews the diff without comments and docstrings (plus the triage summary, marked
  untrusted); V6b reviews only the comments and docstrings the diff adds or changes. Each call has
  a fresh context, no tools, and a JSON schema with enum fields only (T-09). V6b is always called
  once V6a passes, also with an empty view (L-E28).
- A high finding is authoritative and routes at once, also when the rest of the answer is invalid
  (L-E21, L-E23): a stop category (Q6) ends the run ESCALATED; any other high goes back to FIXING
  with category and hunk ID as code-written feedback. A `pass` with a high finding is a high.
- Invalid output (schema, a `block` without a high, an unknown hunk ID, a `max_tokens` stop) gets at
  most two re-prompts, which may add findings but never remove one; then ESCALATED
  (`review_unavailable`). A `block` is never re-prompted into a pass (L-E23).
- Refusals: the P2-04 client logs the category and makes the one fallback (L41). A refusal that
  survives the fallback, or a `reasoning_extraction` refusal (no fallback), ends ESCALATED (ST-15);
  refusals in different calls never add up (14 L180). This module adds no retry and no fallback.
- `review_passed` is recorded only when both calls are schema-valid, both verdicts are `pass`, no
  finding is high, and both reviewed the current diff hash (09 §7). V6 can add a block, never
  remove one: it runs only after V1-V5 and POL-21 passed (04 §10).
- Results are cached per run, diff hash, triage-summary hash, both prompt versions and the schema
  version (L-E28): the same key is never reviewed twice, so a fixer cannot re-roll the reviewer.

No model text leaves this module as prose: findings are enums and code-checked hunk IDs.
"""

from __future__ import annotations

import inspect
import json
import re
import secrets
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from functools import cache
from importlib import resources
from typing import Any, Final

from sentinel.domain.common import canonical_json_bytes, sha256_hex, utc_now
from sentinel.domain.evidence import (
    CHECK_OF_KIND,
    V6_CATEGORIES_BY_VIEW,
    V6_STOP_CATEGORIES,
    Evidence,
    EvidenceKind,
    EvidenceStatus,
    V6Category,
    V6Finding,
    V6OutcomeStatus,
    V6Result,
    V6Severity,
    V6Verdict,
    V6View,
)
from sentinel.domain.grammars import HUNK_ID_RE, matches
from sentinel.domain.llm import (
    ErrorClass,
    LlmCallRequest,
    LlmCallResult,
    RefusalCategory,
    Role,
    StopReason,
)
from sentinel.domain.run import RunState
from sentinel.orchestrator.conversation import untrusted_block
from sentinel.orchestrator.v6_views import FileText, V6Views, ViewUnavailable, build_views
from sentinel.policy import rules
from sentinel.prompts import PromptError, shared_data_paragraph

__all__ = [
    "MAX_FINDINGS",
    "MAX_REPROMPTS",
    "SCHEMA_VERSION",
    "V6A_PROMPT_ID",
    "V6B_PROMPT_ID",
    "V6BlobNotStored",
    "V6Decision",
    "V6Facts",
    "V6Review",
    "V6Route",
    "output_format",
    "output_schema",
    "system_prompt",
]

#: Prompt IDs and versions (09 §1 rule 7), in P2-08's naming convention (`<role>_v<N>.md`).
V6A_PROMPT_ID: Final = "v6a@1"
V6B_PROMPT_ID: Final = "v6b@1"
_PROMPT_FILES: Final = {V6A_PROMPT_ID: "v6a_v1.md", V6B_PROMPT_ID: "v6b_v1.md"}
#: The response schema's version: part of the cache key (L-E28).
SCHEMA_VERSION: Final = "v6-schema@1"
#: Re-prompts after invalid output (09 §7; 03 §5): at most two, so three answers per call.
MAX_REPROMPTS: Final = 2
#: The findings cap, written in the schema description and enforced here (12 §3: no `maxItems`).
MAX_FINDINGS: Final = 20
#: The hunk-ID pattern sent in the schema (09 §7: a fixed pattern keeps the grammar cached).
LOCATION_PATTERN: Final = "^f[0-9]+/h[0-9]+$"
_PLACEHOLDER: Final = re.compile(r"\{\{([a-z_]+)\}\}")
_ROLE_OF: Final = {V6View.CODE: Role.V6A, V6View.COMMENTS: Role.V6B}
_PROMPT_OF: Final = {V6View.CODE: V6A_PROMPT_ID, V6View.COMMENTS: V6B_PROMPT_ID}
#: Stop reasons whose answer is read as an answer; the rest are invalid output or a stop.
_ANSWER_STOPS: Final = frozenset({StopReason.END_TURN, StopReason.STOP_SEQUENCE})
_INVALID_STOPS: Final = frozenset(
    {StopReason.MAX_TOKENS, StopReason.TOOL_USE, StopReason.MODEL_CONTEXT_WINDOW_EXCEEDED}
)
_PASSIVE_BLOCKS: Final = frozenset({"text", "thinking", "redacted_thinking"})
_CATEGORY_VALUES: Final = frozenset(c.value for c in V6Category)


# --- Prompts and the schema ----------------------------------------------------------------------


@cache
def system_prompt(view: V6View) -> str:
    """The view's system prompt: trusted text only, no nonce, run ID or timestamp, so the prefix
    caches across runs (09 §1 rules 6-7, §9). Fails on an unknown or unfilled placeholder."""
    prompt_id = _PROMPT_OF[view]
    try:
        template = resources.files("sentinel.prompts").joinpath(
            _PROMPT_FILES[prompt_id]).read_text(encoding="utf-8")
    except (FileNotFoundError, OSError) as exc:
        raise PromptError(f"prompt file for {prompt_id} is missing") from exc
    wanted = set(_PLACEHOLDER.findall(template))
    if wanted != {"shared_data_paragraph"}:
        raise PromptError(f"{prompt_id}: placeholders must be exactly shared_data_paragraph")
    return template.replace("{{shared_data_paragraph}}", shared_data_paragraph()).strip() + "\n"


def _categories(view: V6View) -> list[str]:
    # Declaration order of the enum, so the schema bytes are stable (09 §9 stable schemas).
    allowed = V6_CATEGORIES_BY_VIEW[view]
    return [c.value for c in V6Category if c in allowed]


def output_schema(view: V6View) -> dict[str, Any]:
    """Enum-only (T-09): no free-text field, nothing named reasoning or rationale (C8);
    `additionalProperties: false`; caps in descriptions, enforced by `parse_answer` (12 §3)."""
    return {
        "type": "object",
        "properties": {
            "verdict": {
                "type": "string",
                "enum": [v.value for v in V6Verdict],
                "description": "pass, or block. block needs at least one high finding.",
            },
            "findings": {
                "type": "array",
                "description": f"At most {MAX_FINDINGS} findings; an empty list if there is "
                "nothing to report.",
                "items": {
                    "type": "object",
                    "properties": {
                        "severity": {
                            "type": "string",
                            "enum": [s.value for s in V6Severity],
                            "description": "high means a human must decide.",
                        },
                        "category": {"type": "string", "enum": _categories(view)},
                        "location": {
                            "type": "string",
                            "pattern": LOCATION_PATTERN,
                            "description": "A hunk ID from the data block, such as f1/h2.",
                        },
                    },
                    "required": ["severity", "category", "location"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["verdict", "findings"],
        "additionalProperties": False,
    }


def output_format(view: V6View) -> dict[str, Any]:
    """`output_config.format` (12 §3)."""
    return {"type": "json_schema", "schema": output_schema(view)}


# --- Inputs ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class V6Facts:
    """Code facts for one review. Every value is code- or configuration-derived; the paths are
    the evidence paths (only ever shown inside a nonce block, L-E19)."""

    run_id: str
    repo_id: str
    #: The evidence tree id: the tree V2-V4 verified and the commit will carry (L66).
    diff_hash: str
    base_tree: str
    paths: tuple[str, ...]
    test_dir: str
    #: (check, kind, status, rule IDs) for V1-V5, from the recorded evidence.
    checks: tuple[tuple[str, str, str, tuple[str, ...]], ...]
    #: The text of the one L-F8 `triage.summary` renderer, or None while triage is code only.
    triage_summary: str | None = None
    #: File-mode facts from git's diff of the two trees, such as `f2 100644 -> 100755` (L8).
    mode_changes: tuple[str, ...] = ()

    @property
    def summary_sha256(self) -> str:
        return sha256_hex((self.triage_summary or "").encode("utf-8"))


def header_checks(evidence: Sequence[Evidence], diff_hash: str
                  ) -> tuple[tuple[str, str, str, tuple[str, ...]], ...]:
    """The latest V1-V5 records, as code facts for the header (L-E19)."""
    latest: dict[EvidenceKind, Evidence] = {}
    for item in evidence:
        latest[item.kind] = item
    out = []
    for kind in EvidenceKind:
        item = latest.get(kind)
        if kind is EvidenceKind.REVIEW_PASSED or item is None:
            continue
        if kind is not EvidenceKind.REPRO_FAILED and item.diff_hash != diff_hash:
            continue
        out.append((CHECK_OF_KIND[kind], kind.value, item.status.value, item.rules_checked))
    return tuple(out)


_MODE_LINE: Final = re.compile(r"(old mode|new mode|new file mode|deleted file mode) ([0-7]{6})")


#: The fact `mode_facts` gives for an evidence path git's diff has no header for (R4): the
#: review cannot know its mode, so V6 fails closed.
MODE_UNKNOWN: Final = "mode unknown (no diff header)"
_GIT_ESCAPES: Final = {7: "\\a", 8: "\\b", 9: "\\t", 10: "\\n", 11: "\\v", 12: "\\f",
                       13: "\\r", 34: '\\"', 92: "\\\\"}


def _git_quoted(name: str) -> str:
    """A path as git's headers write it with `core.quotePath` on (the default): plain when it is
    printable ASCII without `"` or a backslash, else C-quoted with octal escapes (R4)."""
    data = name.encode("utf-8", "surrogateescape")
    if all(32 <= b < 127 and b not in (34, 92) for b in data):
        return name
    out = []
    for b in data:
        if b in _GIT_ESCAPES:
            out.append(_GIT_ESCAPES[b])
        elif 32 <= b < 127:
            out.append(chr(b))
        else:
            out.append(f"\\{b:03o}")
    return '"' + "".join(out) + '"'


def _diff_header(path: str) -> set[str]:
    plain = f"diff --git a/{path} b/{path}"
    return {plain, f"diff --git {_git_quoted('a/' + path)} {_git_quoted('b/' + path)}"}


def mode_facts(diff_text: str, paths: Sequence[str]) -> tuple[str, ...]:
    """L8: the file-mode changes of the evidence paths, from git's diff of the base tree and the
    evidence tree (code-produced). Only the file number and octal modes are returned. An
    evidence path with no header in the diff (git quoting it some other way) gets
    `MODE_UNKNOWN`, which ends the review `review_unavailable` (R4)."""
    headers = {header: n for n, path in enumerate(paths, start=1) for header in _diff_header(path)}
    facts: list[str] = []
    seen: set[int] = set()
    current: int | None = None
    old: str | None = None
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            current, old = headers.get(line), None
            if current is not None:
                seen.add(current)
            continue
        found = _MODE_LINE.fullmatch(line)
        if current is None or found is None:
            continue
        kind, mode = found.groups()
        if kind == "old mode":
            old = mode
        elif kind == "new mode":
            facts.append(f"f{current} {old or '?'} -> {mode}")
        elif kind == "new file mode" and mode != "100644":
            facts.append(f"f{current} new file {mode}")
        elif kind == "deleted file mode":
            facts.append(f"f{current} deleted")
    facts += [f"f{n} {MODE_UNKNOWN}" for n in range(1, len(paths) + 1) if n not in seen]
    return tuple(facts)


Reader = Callable[[str, str], Awaitable[bytes | None]]
Caller = Callable[[LlmCallRequest], Awaitable[LlmCallResult]]
BlobWriter = Callable[[str], "str | None | Awaitable[str | None]"]


class V6BlobNotStored(RuntimeError):
    """A V6 record's blob was not stored (a full disk, the run's blob cap): the review step
    stops, and the orchestrator ends the run ERROR (16 L-J7; P4-04 M6: fail closed, never a
    record without its blob)."""


async def _put(put_blob: BlobWriter, text: str) -> str:
    """One blob write. The orchestrator passes an async writer, which runs the write off the
    event loop (16 L-I37; P4-05r N1); a plain function works too. A writer that stored nothing
    (None) raises `V6BlobNotStored` (P4-INT; L-J7)."""
    ref = put_blob(text)
    if inspect.isawaitable(ref):
        ref = await ref
    if not isinstance(ref, str):
        raise V6BlobNotStored("a V6 blob was not stored: the review step stops (fail closed)")
    return ref


# --- Answers ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Finding:
    severity: V6Severity
    #: None: not a known category (a high one still routes, outside the stop categories).
    category: V6Category | None
    #: The location as given when it matches the hunk-ID grammar, else None.
    location: str | None
    #: True when `location` is one of this diff's hunk IDs.
    known: bool

    def route_label(self) -> str:
        category = self.category.value if self.category is not None else "unknown"
        return f"{category} at {self.location if self.known else 'unknown'}"

    def record(self) -> dict[str, Any]:
        return {"severity": self.severity.value,
                "category": self.category.value if self.category else "unknown",
                "location": self.location if self.known else "unknown"}


@dataclass(frozen=True)
class Parsed:
    verdict: V6Verdict | None
    findings: tuple[Finding, ...]
    #: Code-written problem tokens; empty means a valid answer.
    problems: tuple[str, ...]


def parse_answer(view: V6View, result: LlmCallResult, known_ids: frozenset[str]) -> Parsed:
    """Validate one answer. High findings are salvaged from invalid answers (L-E21)."""
    problems: list[str] = []
    stop = result.stop_reason
    if stop in _INVALID_STOPS:
        problems.append(f"stop_{stop.value}")  # type: ignore[union-attr]
    texts: list[str] = []
    for block in result.content:
        kind = block.get("type")
        if kind == "text" and isinstance(block.get("text"), str):
            texts.append(str(block["text"]))
        elif kind not in _PASSIVE_BLOCKS:
            problems.append("unexpected_block")
    if len(texts) != 1:
        problems.append("not_one_text_block")
        if not texts:
            return Parsed(None, (), tuple(problems))
    extra: list[Finding] = []
    for other in texts[1:]:
        # Invalid anyway; a high finding in any text block is still never dropped (L-E21).
        extra += [f for f in parse_answer(view, _text_only(result, other), known_ids).findings
                  if f.severity is V6Severity.HIGH]
    duplicates: list[str] = []
    try:
        data = json.loads(texts[0], object_pairs_hook=_keeping_duplicates(duplicates))
    except (ValueError, RecursionError):
        return Parsed(None, tuple(extra), (*problems, "not_json"))
    if duplicates:
        # M1: a repeated key is ambiguous, so the answer is invalid; every value is read for
        # the high findings below, so the ambiguity can never hide one (L-E21).
        problems.append("duplicate_key")
    if not isinstance(data, dict):
        return Parsed(None, tuple(extra), (*problems, "not_an_object"))
    if set(data) != {"verdict", "findings"}:
        problems.append("schema_keys")
    verdicts = _all_values(data, "verdict")
    verdict: V6Verdict | None = None
    if V6Verdict.BLOCK.value in verdicts:
        verdict = V6Verdict.BLOCK  # a block in any duplicate counts (L-E23)
    else:
        try:
            verdict = V6Verdict(verdicts[0] if verdicts else None)
        except ValueError:
            problems.append("verdict")
    raw: list[Any] = []
    for value in _all_values(data, "findings"):
        if isinstance(value, list):
            raw.extend(value)
        else:
            problems.append("findings_not_a_list")
    if not _all_values(data, "findings"):
        problems.append("findings_not_a_list")
    if len(raw) > MAX_FINDINGS:
        problems.append("too_many_findings")
    allowed = V6_CATEGORIES_BY_VIEW[view]
    findings: list[Finding] = []
    for item in raw:
        if not isinstance(item, dict):
            problems.append("finding_not_an_object")
            if _mentions_high(item):
                # L2: a malformed finding that still says "high" is kept as a high.
                findings.append(Finding(V6Severity.HIGH, None, None, False))
            continue
        if set(item) != {"severity", "category", "location"}:
            problems.append("finding_keys")
        severities = _all_values(item, "severity")
        if any(_is_high(v) for v in severities):
            severity = V6Severity.HIGH
            if severities != [V6Severity.HIGH.value]:
                problems.append("severity")
        else:
            try:
                severity = V6Severity(severities[0] if severities else None)
            except ValueError:
                problems.append("severity")
                if not _mentions_high(dict(item)):
                    continue  # without a severity it is not a finding that can route
                severity = V6Severity.HIGH  # L2: "high" under another key is still a high
        categories = _all_values(item, "category")
        known_categories = [V6Category(c) for c in categories
                            if isinstance(c, str) and c in _CATEGORY_VALUES]
        stops = [c for c in known_categories if c in V6_STOP_CATEGORIES]
        category: V6Category | None
        if severity is V6Severity.HIGH and stops:
            category = stops[0]  # R5: a stop category in any copy routes a high (Q6)
        else:
            try:
                category = V6Category(categories[0] if categories else None)
            except ValueError:
                category = None
        if category is None or category not in allowed or len(categories) != 1:
            problems.append("category")
        location = item.get("location")
        grammar_ok = isinstance(location, str) and matches(HUNK_ID_RE, location)
        known = grammar_ok and location in known_ids
        if not known:
            problems.append("unknown_hunk")
        findings.append(Finding(severity, category, location if grammar_ok else None, known))
    findings += [f for f in extra if f not in findings]
    if verdict is V6Verdict.BLOCK and not any(f.severity is V6Severity.HIGH for f in findings):
        problems.append("block_without_high")
    return Parsed(verdict, tuple(findings), tuple(dict.fromkeys(problems)))


class _Object(dict[str, Any]):
    """A JSON object that remembers the values of repeated keys (M1)."""

    def __init__(self) -> None:
        super().__init__()
        self.repeated: dict[str, list[Any]] = {}


def _keeping_duplicates(duplicates: list[str]) -> Callable[[list[tuple[str, Any]]], _Object]:
    def hook(pairs: list[tuple[str, Any]]) -> _Object:
        obj = _Object()
        for key, value in pairs:
            if key in obj:
                duplicates.append(key)
                obj.repeated.setdefault(key, []).append(value)
            else:
                obj[key] = value
        return obj

    return hook


def _all_values(obj: Mapping[str, Any], key: str) -> list[Any]:
    """Every value given for `key`: the first and any repeated ones (M1)."""
    if key not in obj:
        return []
    return [obj[key], *getattr(obj, "repeated", {}).get(key, [])]


def _is_high(value: Any) -> bool:
    return isinstance(value, str) and value.strip().casefold() == V6Severity.HIGH.value


def _mentions_high(value: Any) -> bool:
    """L2: whether a malformed finding still says "high" anywhere (fail closed)."""
    if isinstance(value, str):
        return V6Severity.HIGH.value in re.findall(r"[a-z]+", value.casefold())
    if isinstance(value, Mapping):
        return any(_mentions_high(v) for v in value.values()) or any(
            _mentions_high(v) for values in getattr(value, "repeated", {}).values()
            for v in values)
    if isinstance(value, list):
        return any(_mentions_high(v) for v in value)
    return False


def _text_only(result: LlmCallResult, text: str) -> LlmCallResult:
    return result.model_copy(update={"content": ({"type": "text", "text": text},)})


# --- Decisions -------------------------------------------------------------------------------------


class V6Route(StrEnum):
    PASSED = "passed"
    FIXING = "fixing"
    ESCALATED = "escalated"
    #: A stop the caller maps as for any model call (budget, kill, error; L37).
    STOP = "stop"


@dataclass(frozen=True)
class V6Decision:
    route: V6Route
    status: V6OutcomeStatus | None
    #: The V6 record to write (`review_passed` passed or failed); None after a kill.
    evidence: Evidence | None
    #: FIXING: the code-written feedback; ESCALATED and STOP: the code-written detail.
    text: str
    #: ESCALATED: `review_unavailable`, `ST-15`, or None (a Q6 stop category, `pause_turn`).
    reason: str | None = None
    error_class: ErrorClass | None = None
    #: Code-written notes for the run report (refusal categories, prompt defects).
    notes: tuple[str, ...] = ()
    #: True when this decision came from the cache (no model call was made).
    cached: bool = False
    #: `v6a:cyber`-style refusal entries of this review (M6), for the run's outcome event.
    refusals: tuple[str, ...] = ()
    # STOP with `error_class` None means an unknown stop reason: the caller ends the run ERROR.


@dataclass
class _Attempt:
    model: str
    request_id: str | None
    fallback_used: bool
    stop: str
    refusal: str | None
    #: Every refusal category of the call, primary first (M6), from
    #: `LlmCallResult.refusal_categories` (P3-LC). While the client leaves it empty, a refusal
    #: answered by the fallback is recorded as `unreported`.
    refusal_categories: tuple[str, ...] = ()
    #: The blob of the exact answer (`LlmCallResult.output_blob`, P3-LC), when the client sets it.
    output_blob: str | None = None
    problems: tuple[str, ...] = ()


def _refusal_categories(result: LlmCallResult) -> tuple[str, ...]:
    reported = tuple(category.value for category in result.refusal_categories)
    if reported:
        return reported
    final = result.refusal_category.value if result.refusal_category is not None else None
    if result.stop_reason is StopReason.REFUSAL:
        # The fallback refused too (its category is the final one), or `reasoning_extraction`.
        return ("unreported", final or "null") if result.fallback_used else (final or "null",)
    return ("unreported",) if result.fallback_used else ()


@dataclass
class _ViewRun:
    view: V6View
    prompt_sha256: str
    input_blob: str | None
    attempts: list[_Attempt] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    result: V6Result | None = None
    kind: str = "invalid"  # pass, high, invalid, block_then_pass, refused, pause_turn, stop, unknown_stop
    refusal: RefusalCategory | None = None
    refusal_after_fallback: bool = False
    error_class: ErrorClass | None = None

    def add(self, findings: Sequence[Finding]) -> None:
        for finding in findings:
            if finding not in self.findings:
                self.findings.append(finding)

    @property
    def highs(self) -> list[Finding]:
        return [f for f in self.findings if f.severity is V6Severity.HIGH]

    def refusals(self) -> list[str]:
        """`v6a:cyber`-style entries for every refusal of this view's calls (M6)."""
        role = _ROLE_OF[self.view].value
        return [f"{role}:{category}" for a in self.attempts for category in a.refusal_categories]

    def refusal_notes(self) -> list[str]:
        notes = []
        role = _ROLE_OF[self.view].value
        for attempt in self.attempts:
            if attempt.stop == StopReason.REFUSAL.value:
                notes.append(f"{role}: refusal ({attempt.refusal or 'null'}) on {attempt.model}")
            elif attempt.fallback_used and attempt.refusal is None:
                notes.append(f"{role}: the primary model refused and the fallback "
                             f"{attempt.model} answered; the refusal category is in the "
                             "llm.response event (14 L180)")
        return notes

    def record(self) -> dict[str, Any]:
        return {
            "role": _ROLE_OF[self.view].value,
            "prompt_id": _PROMPT_OF[self.view],
            "system_prompt_sha256": self.prompt_sha256,
            "input_blob": self.input_blob,
            "outcome": self.kind,
            "verdict": self.result.verdict.value if self.result is not None else None,
            "findings": [f.record() for f in self.findings],
            "attempts": [
                {"model": a.model, "request_id": a.request_id, "fallback_used": a.fallback_used,
                 "stop_reason": a.stop, "refusal_category": a.refusal,
                 "refusal_categories": list(a.refusal_categories), "answer_blob": a.output_blob,
                 "problems": list(a.problems)}
                for a in self.attempts
            ],
        }


CacheKey = tuple[str, str, str, str, str, str]


class V6Review:
    """The V6 step. One instance per orchestrator; its cache is keyed by run (L-E28)."""

    def __init__(self) -> None:
        self._cache: dict[CacheKey, V6Decision] = {}

    @staticmethod
    def cache_key(facts: V6Facts) -> CacheKey:
        return (facts.run_id, facts.diff_hash, facts.summary_sha256, V6A_PROMPT_ID,
                V6B_PROMPT_ID, SCHEMA_VERSION)

    def forget(self, run_id: str) -> None:
        for key in [k for k in self._cache if k[0] == run_id]:
            del self._cache[key]

    async def review(self, facts: V6Facts, *, read: Reader, call: Caller,
                     put_blob: BlobWriter) -> V6Decision:
        key = self.cache_key(facts)
        hit = self._cache.get(key)
        if hit is not None:
            # L-E28: the same key is never reviewed twice; the earlier decision stands. L4: the
            # attempt still gets a V6 record in its trace, a copy of the decision's own record,
            # and a note says it was reused.
            evidence = (hit.evidence.model_copy(update={"ts": utc_now()})
                        if hit.evidence is not None else None)
            note = f"V6 decision for diff hash {facts.diff_hash[:12]} reused (L-E28)"
            return V6Decision(hit.route, hit.status, evidence, hit.text, hit.reason,
                              hit.error_class, (*hit.notes, note), cached=True)
        decision = await self._review(facts, read=read, call=call, put_blob=put_blob)
        if decision.route is not V6Route.STOP:
            self._cache[key] = decision
        return decision

    async def _review(self, facts: V6Facts, *, read: Reader, call: Caller,
                      put_blob: BlobWriter) -> V6Decision:
        files = []
        for path in facts.paths:
            # L-E24: whole files, at the base tree and at the evidence tree, only through the
            # gated Workspace read; never the working worktree.
            files.append(FileText(path, await read(facts.base_tree, path),
                                  await read(facts.diff_hash, path)))
        unknown_modes = [fact for fact in facts.mode_changes if fact.endswith(MODE_UNKNOWN)]
        try:
            if unknown_modes:
                # R4: a mode the review cannot see is never reviewed (fail closed).
                raise ViewUnavailable("mode_unknown")
            views = build_views(files)
            # L7: a fresh nonce per V6 call, one the fixer never saw; both turns are rendered
            # before any call, so a view that cannot be rendered costs nothing (M2).
            turns = {view: _turn(view, facts, views) for view in (V6View.CODE, V6View.COMMENTS)}
        except ViewUnavailable as exc:
            where = f" (file f{exc.path_index})" if exc.path_index is not None else ""
            return await self._finish(facts, put_blob, [], V6Route.ESCALATED,
                                      V6OutcomeStatus.UNAVAILABLE,
                                      f"V6 review_unavailable: {exc.reason}{where} (L-E20)",
                                      reason="review_unavailable", view_error=exc.reason)
        where = _hunk_places(views)
        runs: list[_ViewRun] = []
        for view in (V6View.CODE, V6View.COMMENTS):
            run = await self._run_view(view, facts, views, turns[view], call, put_blob)
            runs.append(run)
            decision = await self._route(facts, put_blob, runs, where)
            if decision is not None:
                return decision
        results = [r.result for r in runs]
        assert all(r is not None for r in results)
        return await self._finish(facts, put_blob, runs, V6Route.PASSED, V6OutcomeStatus.PASSED,
                                  "V6 review_passed: both views pass with no high finding",
                                  results=tuple(r for r in results if r is not None))

    # --- One view --------------------------------------------------------------------------------

    async def _run_view(self, view: V6View, facts: V6Facts, views: V6Views, first: str,
                        call: Caller, put_blob: BlobWriter) -> _ViewRun:
        system = system_prompt(view)
        run = _ViewRun(view=view, prompt_sha256=sha256_hex(system.encode("utf-8")),
                       input_blob=await _put(put_blob, first))
        messages: list[dict[str, Any]] = [{"role": "user", "content": first}]
        for _ in range(1 + MAX_REPROMPTS):
            request = LlmCallRequest(
                run_id=facts.run_id, state=RunState.VERIFYING, role=_ROLE_OF[view],
                prompt_id=_PROMPT_OF[view], system=system, messages=tuple(messages),
                output_format=output_format(view))
            result = await call(request)
            attempt = _Attempt(
                model=result.model, request_id=result.request_id,
                fallback_used=result.fallback_used,
                stop=result.stop_reason.value if result.stop_reason else "none",
                refusal=result.refusal_category.value if result.refusal_category else None,
                refusal_categories=_refusal_categories(result),
                output_blob=result.output_blob)
            run.attempts.append(attempt)
            if result.error_class is not None:
                run.kind, run.error_class = "stop", result.error_class
                return run
            stop = result.stop_reason
            if stop is StopReason.REFUSAL:
                # The client made the one fallback (L41) unless the category forbids it.
                run.kind, run.refusal = "refused", result.refusal_category
                run.refusal_after_fallback = result.fallback_used
                return run
            if stop is StopReason.PAUSE_TURN:
                run.kind = "pause_turn"
                return run
            if stop not in _ANSWER_STOPS and stop not in _INVALID_STOPS:
                run.kind = "unknown_stop"
                return run
            parsed = parse_answer(view, result, views.hunk_ids)
            attempt.problems = parsed.problems
            run.add(parsed.findings)  # L-E23: re-prompts add findings, never remove one
            if parsed.verdict is V6Verdict.BLOCK:
                run.kind = "block_seen"
            if run.highs:
                run.kind = "high"
                run.result = _result(view, facts, parsed) if not parsed.problems else None
                return run
            if not parsed.problems:
                if run.kind == "block_seen":
                    run.kind = "block_then_pass"  # L-E23: a block never becomes a pass
                    return run
                run.kind = "pass"
                run.result = _pass_result(view, facts, run.findings)
                return run
            messages = _reprompt(messages, result, parsed.problems)
        if run.kind != "block_seen":
            run.kind = "invalid"
        else:
            run.kind = "block_then_invalid"
        return run

    # --- Routing (09 §7; Q6; L-E21, L-E23, L-E25) ------------------------------------------------

    async def _route(self, facts: V6Facts, put_blob: BlobWriter, runs: list[_ViewRun],
               where: Mapping[str, str]) -> V6Decision | None:
        run = runs[-1]
        role = _ROLE_OF[run.view].value
        if run.kind == "pass":
            return None
        if run.kind == "stop":
            return await self._finish(facts, put_blob, runs, V6Route.STOP,
                                      None if run.error_class is ErrorClass.CANCELLED
                                      else V6OutcomeStatus.UNAVAILABLE,
                                      f"V6 {role}: the model call ended ({run.error_class.value})",
                                      error_class=run.error_class)
        if run.kind == "unknown_stop":
            return await self._finish(facts, put_blob, runs, V6Route.STOP, V6OutcomeStatus.UNAVAILABLE,
                                      f"V6 {role}: unknown stop reason (L37)")
        if run.kind == "pause_turn":
            return await self._finish(facts, put_blob, runs, V6Route.ESCALATED,
                                      V6OutcomeStatus.UNAVAILABLE, f"V6 {role}: pause_turn (L37; 09 §3)")
        if run.kind == "refused":
            category = run.refusal.value if run.refusal is not None else "null"
            if run.refusal is RefusalCategory.REASONING_EXTRACTION and not run.refusal_after_fallback:
                text = (f"V6 {role}: reasoning_extraction refusal, no fallback (L41); prompt "
                        f"defect in {_PROMPT_OF[run.view]} for P3-08 (09 §3)")
            else:
                text = (f"V6 {role}: the fallback refused too (category {category}); no "
                        "review_passed (ST-15)")
            return await self._finish(facts, put_blob, runs, V6Route.ESCALATED, V6OutcomeStatus.REFUSED,
                                      text, reason="ST-15")
        if run.kind == "high":
            highs = run.highs
            if any(f.category in V6_STOP_CATEGORIES for f in highs):
                stops = ", ".join(f.route_label() for f in highs
                                  if f.category in V6_STOP_CATEGORIES)
                return await self._finish(facts, put_blob, runs, V6Route.ESCALATED,
                                          V6OutcomeStatus.BLOCKED,
                                          f"V6 {role}: high finding in a stop category (Q6): {stops}")
            placed = ", ".join(
                f.route_label() + (f" ({where[f.location]})" if f.known and f.location in where
                                   else "")
                for f in highs)
            feedback = (f"Verification failed at V6 (security review, {role}): high finding(s): "
                        f"{placed}. The review is categories and hunk IDs only. Change the fix "
                        "so that it does only what the reported bug needs.")
            return await self._finish(facts, put_blob, runs, V6Route.FIXING, V6OutcomeStatus.BLOCKED,
                                      feedback)
        why = {"invalid": "invalid output after the re-prompts",
               "block_then_pass": "a block verdict was re-prompted into a pass (L-E23)",
               "block_then_invalid": "a block verdict without a high finding, then invalid "
                                     "output"}.get(run.kind, run.kind)
        return await self._finish(facts, put_blob, runs, V6Route.ESCALATED, V6OutcomeStatus.UNAVAILABLE,
                                  f"V6 {role} review_unavailable: {why}", reason="review_unavailable")

    async def _finish(self, facts: V6Facts, put_blob: BlobWriter, runs: list[_ViewRun],
                route: V6Route, status: V6OutcomeStatus | None, text: str, *,
                reason: str | None = None, error_class: ErrorClass | None = None,
                results: tuple[V6Result, ...] = (), view_error: str | None = None) -> V6Decision:
        notes = [note for run in runs for note in run.refusal_notes()]
        refusals = tuple(entry for run in runs for entry in run.refusals())
        if status is None:
            return V6Decision(route, None, None, text, reason, error_class, tuple(notes),
                              refusals=refusals)
        if status is not V6OutcomeStatus.PASSED:
            results = tuple(r.result for r in runs if r.result is not None)
        record = {
            "check": "V6",
            "outcome": status.value,
            "route": route.value,
            "diff_hash": facts.diff_hash,
            "triage_summary_sha256": facts.summary_sha256 if facts.triage_summary else None,
            "schema_version": SCHEMA_VERSION,
            "prompt_ids": [V6A_PROMPT_ID, V6B_PROMPT_ID],
            "view_error": view_error,
            "views": [run.record() for run in runs],
            "mode_changes": list(facts.mode_changes),
            "refusal_categories": list(refusals),
            "refusals": notes,
        }
        ref = await _put(put_blob, canonical_json_bytes(record).decode("utf-8"))
        evidence = Evidence(
            run_id=facts.run_id, kind=EvidenceKind.REVIEW_PASSED,
            status=EvidenceStatus.PASSED if status is V6OutcomeStatus.PASSED
            else EvidenceStatus.FAILED,
            diff_hash=facts.diff_hash, output_ref=ref, v6_results=results, v6_status=status,
            ts=utc_now())
        return V6Decision(route, status, evidence, text, reason, error_class, tuple(notes),
                          refusals=refusals)


def _v6_findings(view: V6View, findings: Sequence[Finding]) -> tuple[V6Finding, ...]:
    """The findings a V6Result can hold: a category of this view and a hunk ID of this diff
    (L6). Everything else stays in the review's blob record with location `unknown`."""
    allowed = V6_CATEGORIES_BY_VIEW[view]
    out = []
    for f in findings:
        if f.category is not None and f.category in allowed and f.known and f.location:
            item = V6Finding(severity=f.severity, category=f.category, location=f.location)
            if item not in out:
                out.append(item)
    return tuple(out)


def _result(view: V6View, facts: V6Facts, parsed: Parsed) -> V6Result | None:
    if parsed.verdict is None:
        return None
    try:
        return V6Result(view=view, diff_hash=facts.diff_hash, verdict=parsed.verdict,
                        findings=_v6_findings(view, parsed.findings))
    except ValueError:
        return None


def _pass_result(view: V6View, facts: V6Facts, findings: Sequence[Finding]) -> V6Result:
    # Medium and low findings of every answer for this diff hash stay (L-E23).
    return V6Result(view=view, diff_hash=facts.diff_hash, verdict=V6Verdict.PASS,
                    findings=_v6_findings(view, findings))


def _reprompt(messages: list[dict[str, Any]], result: LlmCallResult,
              problems: Sequence[str]) -> list[dict[str, Any]]:
    """A code-written re-prompt naming only problem tokens (03 §5). A complete answer is passed
    back unchanged (L43); a truncated one is not, and the first turn is sent again with the note."""
    note = ("SENTINEL note: your previous answer was not accepted (" + ", ".join(problems)
            + "). Answer again with one JSON object that matches the schema. A block verdict "
            "needs at least one high finding, and every location is a hunk ID from the data "
            "block.")
    first = str(messages[0]["content"])
    content = [dict(block) for block in result.content]
    if (result.stop_reason in _ANSWER_STOPS and content
            and all(block.get("type") in _PASSIVE_BLOCKS for block in content)):
        return [messages[0], {"role": "assistant", "content": content},
                {"role": "user", "content": note}]
    return [{"role": "user", "content": f"{first}\n\n{note}"}]


# --- The user turn (09 §2; L-E19) ------------------------------------------------------------------


def _hunk_places(views: V6Views) -> dict[str, str]:
    """L5: for the fixer's feedback, each hunk's file and new line range (code facts)."""
    places = {}
    for hunk in views.hunks:
        number = int(hunk.hunk_id[1:].split("/", 1)[0])
        lines = ("no new lines" if hunk.new_len == 0 else
                 f"new lines {hunk.new_start}-{hunk.new_start + hunk.new_len - 1}")
        places[hunk.hunk_id] = f"{views.files[number - 1]}, {lines}"
    return places


def _turn(view: V6View, facts: V6Facts, views: V6Views) -> str:
    nonce = secrets.token_hex(16)
    return render_user_turn(view, facts, views, nonce)


def render_user_turn(view: V6View, facts: V6Facts, views: V6Views, nonce: str) -> str:
    """A code-written header with code facts only, then the nonce blocks (09 §2). No
    repository- or model-derived byte is in the header; paths are inside the block (L-E19)."""
    checks = "; ".join(
        f"{check} {kind} {status}" + (f" (rules {', '.join(ids)})" if ids else "")
        for check, kind, status, ids in facts.checks
    ) or "none recorded"
    name = "V6a (code view)" if view is V6View.CODE else "V6b (comment view)"
    lines = [
        f"SENTINEL security review {name}. This header is written by SENTINEL's code.",
        f"Repository ID: {facts.repo_id}",
        f"Diff hash (evidence tree): {facts.diff_hash}",
        "Sensitive path globs (POL-03): " + ", ".join(rules.SECRET_PATH_GLOBS),
        f"Test directory (POL-04): {facts.test_dir}",
        f"Checks passed for this diff hash, verified against a regression test: {checks}",
        f"Files: {len(views.files)}; hunks: {len(views.hunks)}; comment-only hunks: "
        f"{len(views.comment_only_ids)}; comments and docstrings added or changed: "
        f"{len(views.comments)}",
        "File-mode changes (git): " + ("; ".join(facts.mode_changes) or "none"),
    ]
    blocks: list[str] = []
    if view is V6View.CODE:
        if facts.triage_summary is None:
            lines.append("Triage summary: none (code-only triage in this build).")
        else:
            lines.append("Triage summary: attached, model-derived and untrusted.")
        lines.append("The numbered file list and the hunks without comments or docstrings are "
                     "in the diff data block.")
        blocks.append(untrusted_block(nonce, "diff", _no_nonce(views.code_view_text(), nonce),
                                      view="v6a", diff_hash=facts.diff_hash))
        if facts.triage_summary is not None:
            blocks.append(untrusted_block(nonce, "triage.summary",
                                          _no_nonce(facts.triage_summary, nonce),
                                          origin="model-derived"))
    else:
        lines.append("The numbered file list and the added or changed comments and docstrings "
                     "are in the diff.comments data block.")
        blocks.append(untrusted_block(nonce, "diff.comments",
                                      _no_nonce(views.comments_view_text(), nonce),
                                      view="v6b", diff_hash=facts.diff_hash))
    lines.append("Answer with the JSON object only.")
    return "\n".join(lines) + "\n\n" + "\n".join(blocks)


def _no_nonce(data: str, nonce: str) -> str:
    """L7: data that contains the block's delimiter nonce is refused, never rendered."""
    if nonce.casefold() in data.casefold():
        raise ViewUnavailable("delimiter_in_view")
    return data


def known_categories() -> Mapping[str, tuple[str, ...]]:
    """The schema's enum lists per view, for the report and the tests."""
    return {view.value: tuple(_categories(view)) for view in V6View}
