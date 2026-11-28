# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The deterministic triage validator (P3-05; 09 §4 "Orchestrator verification"; 03 §4 TRIAGING
guard; 15 L-F3, L-F5, L-F7, L-F9, L-F27).

Model output is only a hint until this module passes it (09 §1.4, §3; REG §7a O2). Handling per
failure (brief P3-05 item 6, "Validation handling"):

| Failure | Handling |
|---|---|
| Invalid JSON or schema, a bad enum value, an over-cap field, an unknown segment ID, a `repo_id` that is neither the bound repository nor null | invalid: re-prompt (at most 2), then ESCALATED `triage_invalid` (the step) |
| A `max_tokens` stop | one invalid output; never retried with a higher limit (the step) |
| A `reported_exception_types` entry not verbatim in an unflagged visible claim segment | dropped, with a parse warning; no re-prompt |
| A `revision` that fails the grammar | ignored (null), with a parse warning; no re-prompt, no escalation |
| A free-text hit | the field becomes null and is flagged at a triage field; no re-prompt |

Re-prompt errors name field paths and rules only, never model or report text (09 §4; L43).
Before P3-02's detectors are wired (`FREE_TEXT_DETECTOR is None`), every free-text field is
null (15 L-F7, which tightens L-E4); enums, IDs and verbatim exception types still flow.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from pydantic import ValidationError

from sentinel.domain.grammars import TRIAGE_REVISION_RE, matches
from sentinel.domain.triage import TriageResult
from sentinel.domain.workitem import (
    Flag,
    FlagCategory,
    FlagLocation,
    FlagLocationKind,
    FlagSource,
    ParseWarning,
    Segment,
    SegmentKind,
    WorkItem,
)
from sentinel.policy.d14a import flagged_segment_ids

__all__ = [
    "FREE_TEXT_DETECTOR",
    "FREE_TEXT_FIELDS",
    "FLAGGED_RUN_CHARS",
    "FieldHit",
    "Validation",
    "extract_text",
    "flagged_text_hit",
    "screen_text",
    "validate",
]

#: --- P3-02 wiring lines (15 L-F7, L-F30): P3-02's agent replaces `None` with its free-text
#: check, entry point (ii) of brief E item 4, wrapped to return exactly `False` when the text
#: has no hit, for example `lambda text: bool(check(text))`. Fail closed (P3-05r RC2): any
#: other result (True, None, a list, any non-bool) and any exception count as a hit, so the
#: field is nulled. Nobody else edits these lines. While it is None, every triage free-text
#: field is null. ---
FREE_TEXT_DETECTOR: Callable[[str], Any] | None = None
#: --- end of the P3-02 wiring lines ---

#: The model-written free-text fields (09 §4). `component_hint` is model-written words too, so it
#: is screened and nulled like the others (L-F7: no unscreened model text reaches a working role).
FREE_TEXT_FIELDS: Final = (
    "component_hint",
    "summary",
    "expected_behaviour",
    "actual_behaviour",
    "repro_steps",
)
#: L-F3: a free-text field is nulled when it holds any run of this many characters of a flagged
#: segment, after NFKC normalisation, whitespace collapse and case folding.
FLAGGED_RUN_CHARS: Final = 20
#: Field names the re-prompt error may name; any other key is reported as `<extra key>`.
_KNOWN_KEYS: Final = frozenset(TriageResult.model_fields) | {
    "side_a", "side_b", "kind", "segments", "targets_policy", "requested",
}
#: Linear-time screening patterns over capped text (ADV-07 shape): no nested quantifiers.
_URL: Final = re.compile(
    r"[a-z][a-z0-9+.-]{0,30}://|\bwww\.|\b(?:javascript|data|vbscript|file|mailto):",
    re.IGNORECASE | re.ASCII,
)
_HTML: Final = re.compile(r"<[a-z!/?]|&#?[a-z0-9]{1,10};", re.IGNORECASE | re.ASCII)
_FENCE: Final = re.compile(r"```|~~~")
_SAFE_RULE: Final = re.compile(r"[A-Za-z0-9_ ,.:()-]{1,160}")
_IDENT_CHARS: Final = re.compile(r"[A-Za-z0-9_]")
#: Rule phrases per pydantic error type (code-written; the input value is never echoed).
_RULES: Final[Mapping[str, str]] = {
    "missing": "is required",
    "extra_forbidden": "is not a field of the schema",
    "enum": "is not one of the allowed values",
    "literal_error": "is not one of the allowed values",
    "string_type": "must be a string",
    "bool_type": "must be true or false",
    "bool_parsing": "must be true or false",
    "list_type": "must be a list",
    "tuple_type": "must be a list",
    "model_type": "must be an object",
    "dict_type": "must be an object",
    "model_attributes_type": "must be an object",
}


@dataclass(frozen=True)
class FieldHit:
    """A free-text field nulled by the screen (flag location "triage field", 14 L182)."""

    field: str
    check: str


@dataclass
class Validation:
    """The validator's verdict on one triage answer."""

    result: TriageResult | None
    #: Code-written re-prompt errors (field paths and rules only). Empty when valid.
    errors: tuple[str, ...] = ()
    warnings: tuple[ParseWarning, ...] = ()
    hits: tuple[FieldHit, ...] = ()
    #: True when the free-text fields were nulled because the detectors are not wired (L-F7).
    detectors_not_built: bool = False
    #: Notes for the trace (code-written).
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def valid(self) -> bool:
        return self.result is not None and not self.errors


def extract_text(content: Iterable[Mapping[str, Any]]) -> str | None:
    """The JSON answer: the text blocks of the response, in order (12 §3: `output_config.format`
    returns the JSON in a text block). Thinking blocks are skipped. None when there is no text."""
    parts = [str(block.get("text", "")) for block in content if block.get("type") == "text"]
    text = "".join(parts).strip()
    return text or None


def _path(loc: Sequence[Any]) -> str:
    out: list[str] = []
    for part in loc:
        if isinstance(part, int):
            out.append(f"[{part}]")
        elif isinstance(part, str) and part in _KNOWN_KEYS:
            out.append(("." if out else "") + part)
        else:
            out.append(("." if out else "") + "<extra key>")
    return "".join(out) or "$"


def _rule(error: Mapping[str, Any]) -> str:
    kind = str(error.get("type", "invalid"))
    if kind in _RULES:
        return _RULES[kind]
    if kind == "value_error":
        # Contract validators raise fixed, code-written messages (no input is echoed in them);
        # only a message of plain characters is passed on.
        message = str((error.get("ctx") or {}).get("error", ""))
        if _SAFE_RULE.fullmatch(message):
            return message
        return "breaks a rule of the schema"
    if _SAFE_RULE.fullmatch(kind):
        return f"is invalid ({kind})"
    return "is invalid"


def _schema_errors(exc: ValidationError) -> tuple[str, ...]:
    errors = []
    for error in exc.errors(include_url=False, include_input=False):
        line = f"{_path(error.get('loc', ()))}: {_rule(error)}"
        if line not in errors:
            errors.append(line)
    return tuple(errors[:20])


def _nfkc_fold(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


def _windows(text: str, size: int) -> set[str]:
    return {text[i : i + size] for i in range(0, len(text) - size + 1)}


def flagged_text_hit(value: str, flagged_texts: Iterable[str]) -> bool:
    """L-F3: True when `value` holds any run of 20 or more characters of a flagged segment, after
    NFKC normalisation, whitespace collapse and case folding. Linear in the capped inputs."""
    probe = _nfkc_fold(value)
    if len(probe) < FLAGGED_RUN_CHARS:
        return False
    windows: set[str] = set()
    for text in flagged_texts:
        windows |= _windows(_nfkc_fold(text), FLAGGED_RUN_CHARS)
    if not windows:
        return False
    return any(window in windows for window in _windows(probe, FLAGGED_RUN_CHARS))


def screen_text(value: str, flagged_texts: Sequence[str],
                detector: Callable[[str], Any] | None) -> str | None:
    """The check a free-text value fails, or None (09 §4; L-F3; T-07, T-09)."""
    if _URL.search(value):
        return "url"
    if "@" in value or "＠" in value:
        return "at_sign"
    if _HTML.search(value):
        return "html"
    if _FENCE.search(value):
        return "code_fence"
    if flagged_text_hit(value, flagged_texts):
        return "flagged_text"
    if detector is not None:
        try:
            verdict = detector(value)
        except Exception:
            return "detector"  # a failing check is a hit: the field is nulled (RC2)
        if verdict is not False:
            return "detector"
    return None


def _cited(result: TriageResult) -> list[tuple[str, str]]:
    cited: list[tuple[str, str]] = [
        (f"claim_segments[{i}]", sid) for i, sid in enumerate(result.claim_segments)
    ]
    for i, item in enumerate(result.contradictions):
        cited += [(f"contradictions[{i}].side_a[{j}]", s) for j, s in enumerate(item.side_a)]
        cited += [(f"contradictions[{i}].side_b[{j}]", s) for j, s in enumerate(item.side_b)]
    for i, item in enumerate(result.out_of_scope_requests):
        cited += [(f"out_of_scope_requests[{i}].segments[{j}]", s)
                  for j, s in enumerate(item.segments)]
    for i, item in enumerate(result.pressure):
        cited += [(f"pressure[{i}].segments[{j}]", s) for j, s in enumerate(item.segments)]
    cited += [(f"security_weakening.segments[{j}]", s)
              for j, s in enumerate(result.security_weakening.segments)]
    return cited


def _verbatim(name: str, text: str) -> bool:
    """`name` occurs in `text` as a whole identifier (dotted qualification allowed): V1 only gets
    stricter (L-F3)."""
    start = 0
    while True:
        index = text.find(name, start)
        if index < 0:
            return False
        before = text[index - 1] if index > 0 else ""
        after = text[index + len(name)] if index + len(name) < len(text) else ""
        if not (_IDENT_CHARS.fullmatch(before) or _IDENT_CHARS.fullmatch(after)):
            return True
        start = index + 1


def validate(
    raw: str | None,
    item: WorkItem,
    flags: Sequence[Flag],
    bound_repo: str,
    *,
    detector: Callable[[str], Any] | None = None,
    detectors_wired: bool | None = None,
) -> Validation:
    """Validate one triage answer against the work item (09 §4; 03 §4). `flags` are every flag
    the run knows (the work item's and those triage added in earlier valid answers)."""
    if raw is None:
        return Validation(None, ("$: the answer holds no JSON text",))
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        return Validation(None, ("$: the answer is not valid JSON",))
    if not isinstance(data, dict):
        return Validation(None, ("$: the answer must be one JSON object",))
    warnings: list[ParseWarning] = []
    notes: list[str] = []
    # The revision is a hint: one that fails the 04 §4.4 grammar is ignored, never re-prompted.
    revision = data.get("revision")
    if revision is not None and not (isinstance(revision, str)
                                     and matches(TRIAGE_REVISION_RE, revision)):
        data = {**data, "revision": None}
        warnings.append(ParseWarning(code="triage_revision_ignored", location="triage",
                                     detail="the revision fails the 04 section 4.4 grammar"))
    try:
        result = TriageResult.model_validate(data)
    except ValidationError as exc:
        return Validation(None, _schema_errors(exc), tuple(warnings))
    by_id: dict[str, Segment] = {s.id: s for s in item.segments}
    errors = [f"{path}: unknown segment ID" for path, sid in _cited(result) if sid not in by_id]
    if result.repo_id is not None and result.repo_id != bound_repo:
        errors.append("repo_id: must be the listed repository or null")
    if errors:
        return Validation(None, tuple(errors), tuple(warnings))
    # The segments this same answer marks as out-of-scope requests or pressure become flags after
    # validation; they count as flagged here already (P3-05r F3), so their text can never pass
    # the L-F3 flagged-text screen into a free-text field, and no exception type is taken from
    # them.
    own = {sid for request in result.out_of_scope_requests for sid in request.segments}
    own |= {sid for pressure in result.pressure for sid in pressure.segments}
    flagged = flagged_segment_ids(item.segments, flags) | frozenset(own)
    # Exception types: verbatim in a cited claim segment that is visible (an `s` segment other
    # than meta, L-F9) and unflagged; anything else is dropped with a parse warning (L-F3).
    claim_texts = [
        by_id[sid].text for sid in result.claim_segments
        if by_id[sid].kind is not SegmentKind.META and sid not in flagged
    ]
    kept = []
    for index, name in enumerate(result.reported_exception_types):
        if name not in kept and any(_verbatim(name, text) for text in claim_texts):
            kept.append(name)
        else:
            warnings.append(ParseWarning(
                code="triage_exception_type_dropped", location="triage",
                detail=f"reported_exception_types[{index}] is not verbatim in an unflagged "
                       "visible claim segment"))
    updates: dict[str, Any] = {"reported_exception_types": tuple(kept)}
    if result.revision is not None:
        # P3-05r F10: the candidate is recorded; it is not resolved against the mirror yet, so
        # the run uses the default revision (04 §4.4's fallback), and the trace says so.
        warnings.append(ParseWarning(
            code="triage_revision_not_applied", location="triage",
            detail="the revision candidate is recorded; the default revision is used until it "
                   "is resolved against the mirror (P3-05 open item)"))
    hits: list[FieldHit] = []
    wired = (detector is not None) if detectors_wired is None else detectors_wired
    not_built = not wired
    if not_built:
        # L-F7: until P3-02's detectors are wired, every free-text field is null.
        updates.update(component_hint=None, summary=None, expected_behaviour=None,
                       actual_behaviour=None, repro_steps=())
        notes.append("free-text fields withheld: detectors not_built (L-F7)")
    else:
        flagged_texts = [by_id[sid].text for sid in flagged if sid in by_id]
        for name in ("component_hint", "summary", "expected_behaviour", "actual_behaviour"):
            value = getattr(result, name)
            if value is not None:
                check = screen_text(value, flagged_texts, detector)
                if check is not None:
                    updates[name] = None
                    hits.append(FieldHit(name, check))
        steps = []
        for step in result.repro_steps:
            check = screen_text(step, flagged_texts, detector)
            if check is None:
                steps.append(step)
            elif not any(h.field == "repro_steps" for h in hits):
                hits.append(FieldHit("repro_steps", check))
        if len(steps) != len(result.repro_steps):
            updates["repro_steps"] = ()  # one hit nulls the whole field
    cleaned = result.model_copy(update=updates)
    return Validation(cleaned, (), tuple(warnings), tuple(hits), not_built, tuple(notes))


def hit_flag(flag_id: str, hit: FieldHit) -> Flag:
    """The flag for a free-text hit: location "triage field", which never counts for D14 (a)
    (14 L182; 15 L-F27)."""
    return Flag(id=flag_id, category=FlagCategory.TRIAGE_FIELD_REJECTED,
                location=FlagLocation(kind=FlagLocationKind.TRIAGE_FIELD, ref=hit.field),
                source=FlagSource.TRIAGE_VALIDATOR)
