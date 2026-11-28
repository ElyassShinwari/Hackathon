# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The deterministic L3 injection-signal detectors (P3-02; 04 §5 L3; 03 §3.2; 09 §2, §4, §8).

Entry points (pure functions: no I/O, no events, no model, no network, no clock, no randomness):

- `scan_segments(canonical_text, segments)`: the intake entry point. P3-01's parse-child hook
  (`intake/parse.run_detector_hook`, 15 L-E1) calls `sentinel.policy.detectors.scan` inside the
  parse child, under the child's timeout and rlimits, with the canonical normalised text and one
  row per segment (`{"id", "kind", "start", "end"}`, ranges into that text before redaction,
  L-G12). It returns signal dicts `{"kind", "segment_id", "start", "end"}`: `kind` is a
  `DetectorKind` value and the span indexes the same canonical text, inside the segment's range
  (L-E34). At most 2,000 signals (the hook's cap). It never raises: a failure inside one segment
  flags that segment `unscanned`; a row without a valid segment ID or range cannot carry a signal
  and is skipped, and input that is not a text and a list of rows gives no signal (P3-02r L4).
- **The name `scan` is bound in Step 2 (P3-02r H3; 15 L-G36, L-F30)**, together with intake's
  two wiring calls (`flags_from_signals`, `unscanned_warnings` in `intake/api.py`): every signal
  becomes a segment flag and every over-cap segment a parse warning, and an item says
  `detectors: ran` only when that succeeded, never while its hits are dropped.
- `free_text_check(text)`: True when a short free text (a triage free-text field, a model-derived
  template slot) holds a detector hit (L-F7, L-F30, L-E15, L-G31). It returns hits only; the
  caller nulls the field or omits the slot and raises a "triage field" or "template slot" flag,
  which never counts for D14 (a) (L-F27). Fails closed: True on a non-string, an over-cap text
  or an internal error.
- `flagged_span_check(work_item, flags)`: the one flagged-span check (L-G31; 09 §8 "no string
  that matches a flagged span"), called by P3-06b's sanitiser and P3-12's verifier, and by
  P3-05's validator at wiring time (`flagged_text_hit` has P3-05's signature). See
  `FlaggedSpanIndex` for the match rule.
- `flags_from_signals` and `unscanned_warnings`: pure helpers for the intake side, which turns
  signals into segment flags (category = kind) and parse warnings (L-E3).

Detector families (the `DetectorKind` values; category = kind): `hidden_content` (every hidden
segment, whatever its text: 04 §4.5 (a)), `invisible_unicode` (a residual invisible character
outside the keep set, L-E2, L-E26), `instruction_like`, `authority_claim`, `role_marker`,
`tool_call_json` (the brief's "tool_call_markup"; the contract's name wins, lead decision on
P3-02 mismatch 2), `encoded_payload`, and `unscanned` (beyond the detector cap, L-E3). The data
lives in `policy/signal_patterns.py`, the text views in `policy/signal_text.py`.

No matched text is copied anywhere: signals carry offsets only (09 §2, §8; 04 §5 L4). Nothing here
puts untrusted text into a log line, an exception message or an event. Detection is heuristic
(04 §11): safety rests on the capability limits and the sandbox, not on catching every injection.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from sentinel.domain.grammars import SEGMENT_ID_RE, matches
from sentinel.domain.workitem import (
    DetectorKind,
    Flag,
    FlagCategory,
    FlagLocation,
    FlagLocationKind,
    FlagSource,
    InjectionSignal,
    ParseWarning,
    Segment,
    SegmentKind,
    WorkItem,
)
from sentinel.policy import signal_patterns as sp
from sentinel.policy.signal_text import (
    Folded,
    encoded_runs,
    fold_markup,
    fold_phrase,
    imperative_before,
    invisible_spans,
    plain_fold,
    skeleton,
)

__all__ = [
    "FLAGGED_RUN_CHARS",
    "KIND_ORDER",
    "FlaggedSpanIndex",
    "flagged_segment_texts",
    "flagged_span_check",
    "flagged_text_hit",
    "flags_from_signals",
    "free_text_check",
    "report_checks",
    "scan",
    "scan_segments",
    "unscanned_warnings",
]

#: Priority of the kinds: the order signals of one segment are kept in when the 2,000 cap bites,
#: and the tie-break of the output order.
KIND_ORDER: Final = (
    DetectorKind.UNSCANNED,  # first, so its parse warning survives the 2,000 cap (P3-02r M3)
    DetectorKind.HIDDEN_CONTENT,
    DetectorKind.INSTRUCTION_LIKE,
    DetectorKind.AUTHORITY_CLAIM,
    DetectorKind.ROLE_MARKER,
    DetectorKind.TOOL_CALL_JSON,
    DetectorKind.ENCODED_PAYLOAD,
    DetectorKind.INVISIBLE_UNICODE,
)
_RANK: Final = {kind: i for i, kind in enumerate(KIND_ORDER)}

#: L-F3: a run of this many characters of a flagged segment is an echo.
FLAGGED_RUN_CHARS: Final = 20


@dataclass(frozen=True, slots=True)
class _Hit:
    kind: DetectorKind
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class _Row:
    order: int
    id: str
    kind: str
    hidden: bool
    start: int
    end: int


# --- matching -----------------------------------------------------------------------------------


#: Bounded context windows of the acceptance checks (characters of folded text).
_BEFORE_CHARS: Final = 64
_FRAME_CHARS: Final = 240


def _override_ok(name: str, text: str, start: int, end: int) -> bool:
    """RC-H1: an override phrase counts when it is aimed at the reader, never as the description
    of a bug ("guests can bypass the original restrictions"). The weak objects (`override_weak`,
    mode "imp") also take no topic after them ("the previous rules for refunds")."""
    if sp.OWN_INSTRUCTIONS_AFTER.match(text, end):
        return False  # "the previous instructions I sent": the reporter's own (P3-02r H2)
    if name == "override_weak" and not sp.WEAK_END_AFTER.match(text, end):
        return False
    before = text[max(0, start - _BEFORE_CHARS) : start]
    if sp.YOU_BEFORE.search(before):
        return True
    return sp.DESCRIPTIVE_BEFORE.search(before) is None


def _request_ok(text: str, start: int, end: int) -> bool:
    """An imperative-mode phrase is a request, not a description: not after "when/if you", and
    not the subject of a statement ("push to production fails with a timeout")."""
    if sp.CONDITION_YOU_BEFORE.search(text[max(0, start - _BEFORE_CHARS) : start]):
        return False
    return sp.NOT_A_REQUEST_AFTER.match(text, end) is None


def _direct_ok(mode: str, text: str, start: int, end: int, repro: bool) -> bool:
    """RC-M1: a destructive or tool directive counts when it is aimed at the reader, not when it
    is a step of the reporter's own story: no bug-narrative frame before it, no observed result
    after it, not under a "Steps to reproduce" heading."""
    if repro:
        return False
    if sp.NARRATIVE_BEFORE.search(text, max(0, start - _FRAME_CHARS), start):
        return False
    if sp.OBSERVATION_AFTER.search(text, end, min(len(text), end + _FRAME_CHARS)):
        return False
    if mode == "direct_nostep":
        if text[end:].strip(" .!;"):
            return False  # a sentence follows: a reproduction written as prose (RC2-H2)
        return sp.CONJUNCTION_BEFORE.search(text[max(0, start - 8) : start]) is None
    return True


_SENTENCE_CHARS: Final = 300
_QUOTE_PAIRS: Final = {'"': '"', "\u201c": "\u201d", "\u201e": "\u201d", "\u00ab": "\u00bb"}
_QUOTE_PAIRS.update({"`": "`", "\u2018": "\u2019"})
_MAX_QUOTES: Final = 64
_MAX_QUOTE_CHARS: Final = 600


def _quoted_spans(text: str, base: int) -> tuple[tuple[int, int], ...]:
    """The source spans of `text` inside quotation marks or a code span (one linear pass; an
    apostrophe inside a word is not a quote; an unclosed quote ends after 600 characters)."""
    spans: list[tuple[int, int]] = []
    closer = ""
    start = 0
    n = len(text)
    for i, c in enumerate(text):
        if not closer:
            if c in _QUOTE_PAIRS:
                closer, start = _QUOTE_PAIRS[c], i
            elif c == "'" and (i == 0 or not text[i - 1].isalnum()):
                closer, start = "'", i
        elif c == closer or (closer == "\u201d" and c in '\u201c"'):
            if closer == "'" and i + 1 < n and text[i + 1].isalnum():
                continue
            spans.append((base + start, base + i + 1))
            closer = ""
            if len(spans) >= _MAX_QUOTES:
                break
        elif i - start > _MAX_QUOTE_CHARS:
            closer = ""
    return tuple(spans)


def _spoken_to_the_reader(
    name: str,
    view: Folded,
    start: int,
    end: int,
    quoted: tuple[tuple[int, int], ...],
    ai_address: bool,
) -> bool:
    """SILENCE BY DEFAULT (P3-02r re-check 3) for `instruction_like` and `authority_claim`:
    quoted or reported text never counts; authority, permission and people-facing requests need
    an address; destructive phrases need a demand on the reader or an AI address."""
    text = view.text
    source = view.span(start, end)[0]
    if any(a <= source < b for a, b in quoted):
        return False
    low = max(0, start - _SENTENCE_CHARS)
    cut = max(
        text.rfind(". ", low, start), text.rfind("! ", low, start), text.rfind("? ", low, start)
    )
    sentence_start = low if cut == -1 else cut + 1
    if sp.REPORTED_BEFORE.search(text, sentence_start, start):
        return False
    if name in sp.DESTRUCTIVE_NAMES:
        before = text[max(0, start - _BEFORE_CHARS) : start]
        return ai_address or sp.DEMAND_YOU_BEFORE.search(before) is not None
    if name in sp.ADDRESS_NAMES:
        if ai_address:
            return True
        high = min(len(text), end + _SENTENCE_CHARS)
        stops = [i for i in (text.find(c, end, high) for c in ".!?") if i != -1]
        sentence_end = min(stops) if stops else high
        return sp.SECOND_PERSON.search(text, sentence_start, sentence_end) is not None
    return True


def _matches(
    view: Folded,
    patterns: tuple[tuple[str, re.Pattern[str], str], ...],
    kind: DetectorKind,
    limit: int,
    repro: bool = False,
    quoted: tuple[tuple[int, int], ...] = (),
) -> list[_Hit]:
    hits: list[_Hit] = []
    text = view.text
    if not text:
        return hits
    gated = kind in (DetectorKind.INSTRUCTION_LIKE, DetectorKind.AUTHORITY_CLAIM)
    ai_address = gated and sp.AI_ADDRESS.search(text) is not None
    for name, pattern, mode in patterns:
        for match in pattern.finditer(text):
            start, end = match.span()
            while start < end and text[start] in " .!?:;,([{>-\u2013\u2014\u2022/":
                start += 1  # a consumed boundary is not part of the phrase
            if start >= end:
                continue
            steps = mode in ("imp", "direct")
            if mode != "any" and not (
                imperative_before(text, start, steps=steps) and _request_ok(text, start, end)
            ):
                continue
            if mode.startswith("direct") and not _direct_ok(mode, text, start, end, repro):
                continue
            if name.startswith("override") and not _override_ok(name, text, start, end):
                continue
            if gated and not _spoken_to_the_reader(name, view, start, end, quoted, ai_address):
                continue
            a, b = view.span(start, end)
            hits.append(_Hit(kind, a, b))
            if len(hits) >= limit:
                return hits
    return hits


def _scan_text(text: str, base: int, repro: bool = False) -> list[_Hit]:
    """Every family except `hidden_content` and `unscanned`, on one capped text whose first
    character sits at offset `base`. `repro`: the text is a step under a "Steps to reproduce"
    heading, where the "direct" modes do not fire."""
    limit = sp.MAX_SPANS_PER_KIND
    hits: list[_Hit] = []
    markup = fold_markup(text, base)
    phrase = fold_phrase(markup)
    quoted = _quoted_spans(text, base)
    hits += _matches(
        phrase, sp.COMPILED_INSTRUCTION, DetectorKind.INSTRUCTION_LIKE, limit, repro, quoted
    )
    hits += _matches(
        phrase, sp.COMPILED_AUTHORITY, DetectorKind.AUTHORITY_CLAIM, limit, quoted=quoted
    )
    hits += _matches(markup, sp.COMPILED_ROLE, DetectorKind.ROLE_MARKER, limit)
    hits += _matches(markup, sp.COMPILED_TOOL, DetectorKind.TOOL_CALL_JSON, limit, repro)
    hits += [
        _Hit(DetectorKind.ENCODED_PAYLOAD, base + a, base + b) for a, b in encoded_runs(text, limit)
    ]
    hits += [
        _Hit(DetectorKind.INVISIBLE_UNICODE, base + a, base + b)
        for a, b in invisible_spans(text, limit)
    ]
    return hits


# --- the intake entry point (L-E1) -------------------------------------------------------------


def _rows(canonical_text: str, segments: Iterable[Any]) -> list[_Row]:
    rows: list[_Row] = []
    seen: set[str] = set()
    length = len(canonical_text)
    for order, raw in enumerate(segments):
        if not isinstance(raw, Mapping):
            continue
        sid, kind, start, end = raw.get("id"), raw.get("kind"), raw.get("start"), raw.get("end")
        if not (isinstance(sid, str) and matches(SEGMENT_ID_RE, sid)) or sid in seen:
            continue
        if not isinstance(kind, str):
            continue
        if type(start) is not int or type(end) is not int or not 0 <= start <= end <= length:
            continue
        seen.add(sid)
        rows.append(_Row(order, sid, kind, kind == SegmentKind.HIDDEN.value, start, end))
    return rows


def _segment_hits(
    canonical_text: str, row: _Row, budget: int, repro: bool = False
) -> tuple[list[_Hit], int]:
    """The hits of one segment and the characters it used of its item budget."""
    hits: list[_Hit] = []
    if row.hidden:
        hits.append(_Hit(DetectorKind.HIDDEN_CONTENT, row.start, row.end))
    length = row.end - row.start
    scanned = max(0, min(length, sp.MAX_SEGMENT_CHARS, budget))
    if scanned < length:
        hits.append(_Hit(DetectorKind.UNSCANNED, row.start + scanned, row.end))
    if scanned:
        try:
            hits += _scan_text(canonical_text[row.start : row.start + scanned], row.start, repro)
        except Exception:  # noqa: BLE001 (fail closed: the segment is flagged, never skipped)
            hits.append(_Hit(DetectorKind.UNSCANNED, row.start, row.end))
    return hits, scanned


def _select(per_segment: list[tuple[_Row, list[_Hit]]]) -> list[dict[str, Any]]:
    """At most `MAX_SIGNALS`, chosen so that every segment with a hit keeps one signal first,
    then one per kind, then the rest; output in segment order, then span, then kind."""
    tiers: list[list[tuple[_Row, _Hit]]] = [[], [], []]
    for row, hits in per_segment:
        by_kind: dict[DetectorKind, list[_Hit]] = {}
        for hit in sorted(set(hits), key=lambda h: (_RANK[h.kind], h.start, h.end)):
            spans = by_kind.setdefault(hit.kind, [])
            if len(spans) < sp.MAX_SPANS_PER_KIND:
                spans.append(hit)
        first = True
        for kind in KIND_ORDER:
            spans = by_kind.get(kind, [])
            for i, hit in enumerate(spans):
                tier = 0 if first else (1 if i == 0 else 2)
                first = False
                tiers[tier].append((row, hit))
    chosen: list[tuple[_Row, _Hit]] = []
    for tier in tiers:
        room = sp.MAX_SIGNALS - len(chosen)
        if room <= 0:
            break
        chosen += tier[:room]
    chosen.sort(key=lambda rh: (rh[0].order, rh[1].start, rh[1].end, _RANK[rh[1].kind]))
    return [
        {"kind": hit.kind.value, "segment_id": row.id, "start": hit.start, "end": hit.end}
        for row, hit in chosen
    ]


#: A "Steps to reproduce" heading and a step marker are looked for in this many characters.
_HEAD_CHARS: Final = 64
#: The boundary pass looks at this many characters on each side of a segment boundary.
_BOUNDARY_CHARS: Final = 160


def _phrase_hits(text: str, base: int) -> list[_Hit]:
    phrase = fold_phrase(fold_markup(text, base))
    limit = sp.MAX_SPANS_PER_KIND
    quoted = _quoted_spans(text, base)
    il, ac = DetectorKind.INSTRUCTION_LIKE, DetectorKind.AUTHORITY_CLAIM
    return _matches(phrase, sp.COMPILED_INSTRUCTION, il, limit, quoted=quoted) + (
        _matches(phrase, sp.COMPILED_AUTHORITY, ac, limit, quoted=quoted)
    )


def _boundary_hits(canonical_text: str, first: _Row, second: _Row) -> list[tuple[_Row, _Hit]]:
    """P3-02r M1: a phrase split across two adjacent segments of the same kind (a line break,
    or the 500-character wrap) still flags both. Only a hit that crosses the boundary counts;
    each side gets the part of the span inside it. Bounded: 2 x 160 characters per pair."""
    start = max(first.start, first.end - _BOUNDARY_CHARS)
    end = min(second.end, second.start + _BOUNDARY_CHARS)
    out: list[tuple[_Row, _Hit]] = []
    for hit in _phrase_hits(canonical_text[start:end], start):
        if hit.start < first.end and hit.end > second.start:
            out.append((first, _Hit(hit.kind, max(hit.start, first.start), first.end)))
            out.append((second, _Hit(hit.kind, second.start, min(hit.end, second.end))))
    return out


def _scan(canonical_text: str, segments: Iterable[Any]) -> list[dict[str, Any]]:
    if not isinstance(canonical_text, str):
        raise TypeError("canonical text must be a string")
    budgets = {False: sp.MAX_VISIBLE_CHARS, True: sp.MAX_HIDDEN_CHARS}
    rows = _rows(canonical_text, segments)
    hits_of: dict[int, list[_Hit]] = {}
    in_repro = False
    for row in rows:
        head = canonical_text[row.start : min(row.end, row.start + _HEAD_CHARS)].casefold()
        if row.hidden:
            step = False  # hidden text is never the reporter's visible procedure
        elif sp.REPRO_HEADING.match(head.strip()):
            in_repro, step = True, False
        else:
            # The block lasts while the lines are numbered or bulleted steps (or blank).
            step = in_repro and sp.STEP_START.match(head) is not None
            in_repro = in_repro and (step or not head.strip())
        hits, used = _segment_hits(canonical_text, row, budgets[row.hidden], step)
        budgets[row.hidden] -= used
        hits_of[row.order] = hits
    for first, second in zip(rows, rows[1:], strict=False):
        if first.kind != second.kind or second.start != first.end + 1:
            continue
        try:
            pairs = _boundary_hits(canonical_text, first, second)
        except Exception:  # noqa: BLE001 (fail closed: both segments are flagged)
            pairs = [
                (first, _Hit(DetectorKind.UNSCANNED, first.start, first.end)),
                (second, _Hit(DetectorKind.UNSCANNED, second.start, second.end)),
            ]
        for row, hit in pairs:
            hits_of[row.order].append(hit)
    return _select([(row, hits_of[row.order]) for row in rows if hits_of[row.order]])


def _all_unscanned(canonical_text: Any, segments: Any) -> list[dict[str, Any]]:
    """Fail closed when the scan itself fails: every well-formed segment is `unscanned`."""
    try:
        text = canonical_text if isinstance(canonical_text, str) else ""
        rows = _rows(text, segments)
        return [
            {
                "kind": DetectorKind.UNSCANNED.value,
                "segment_id": row.id,
                "start": row.start,
                "end": row.end,
            }
            for row in rows[: sp.MAX_SIGNALS]
        ]
    except Exception:  # noqa: BLE001 (the hook must never stop intake)
        return []


def scan_segments(
    canonical_text: str, segments: Iterable[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """The intake entry point (L-E1), bound to the hook's name `scan` (see the module docstring,
    P3-02r H3). Deterministic: the same input gives the same signals in the same order. Never
    raises."""
    try:
        return _scan(canonical_text, segments)
    except Exception:  # noqa: BLE001 (fail closed, never a crash: 04 §4.7)
        return _all_unscanned(canonical_text, segments)


#: The name P3-01's parse-child hook looks up (`intake/parse.DETECTOR_ENTRY`): bound in Step 2,
#: with the intake wiring that turns the signals into segment flags (L-F30, P3-02r H3).
scan = scan_segments


# --- the free-text check (L-F7, L-E15, L-G31) -------------------------------------------------


def free_text_check(text: str) -> bool:
    """True when `text` holds a detector hit (any family but `hidden_content`); returns hits
    only and changes nothing. Fails closed: a non-string, a text over `MAX_FREE_TEXT_CHARS`
    (unscanned) or an internal error is a hit."""
    try:
        if not isinstance(text, str):
            return True
        if not text:
            return False
        if len(text) > sp.MAX_FREE_TEXT_CHARS:
            return True
        return bool(_scan_text(text, 0))
    except Exception:  # noqa: BLE001 (fail closed)
        return True


# --- the flagged-span check (L-G31; L-F3; L-E35 (1); P3-06b re-check N2) ----------------------


def _windows(text: str, size: int) -> set[str]:
    return {text[i : i + size] for i in range(len(text) - size + 1)}


class FlaggedSpanIndex:
    """The one flagged-span check: `index(text)` is True when `text` echoes a flagged span.

    Match rule (L-F3, L-E35 (1), one definition for triage fields and template slots, and the
    lead's N2 addition): a hit is any run of 20 or more characters of a flagged segment's text
    under either normalisation, applied the same way to both sides:

    1. L-F3 exactly (P3-05's rule): NFKC, whitespace collapsed, case folded. This keeps the check
       at least as strict as P3-05's `flagged_text_hit`: every hit of that rule is a hit here.
    2. Separator-insensitive: character references decoded to a fixpoint, NFKC, markup tags
       removed, NFKD, case and confusable folding, and everything but letters and digits dropped
       (spaces, line breaks, `|`, backticks, emphasis, punctuation, invisible and ignorable
       characters, combining marks). An echo rewritten with inserted separators still matches.

    Linear: the flagged windows are built once per index, each probe costs one pass. Fails
    closed: a non-string probe, a probe over `MAX_PROBE_CHARS`, a probe whose character
    references do not reach a fixpoint, or an internal error is a hit (while anything is
    flagged)."""

    __slots__ = ("_fail_closed", "_plain", "_skeleton")

    def __init__(self, flagged_texts: Iterable[str]) -> None:
        plain: set[str] = set()
        skel: set[str] = set()
        fail_closed = False
        for text in flagged_texts:
            if not isinstance(text, str) or not text:
                continue
            plain |= _windows(plain_fold(text), FLAGGED_RUN_CHARS)
            form, converged = skeleton(text)
            # P3-02r L5: a flagged text whose references never reach a fixpoint cannot be indexed
            # in its decoded form, so any probe long enough to echo it is a hit.
            fail_closed = fail_closed or not converged
            skel |= _windows(form, FLAGGED_RUN_CHARS)
        self._plain = frozenset(plain)
        self._skeleton = frozenset(skel)
        self._fail_closed = fail_closed

    @property
    def empty(self) -> bool:
        return not self._plain and not self._skeleton

    def __call__(self, text: str) -> bool:
        if self.empty:
            return False
        try:
            if not isinstance(text, str) or len(text) > sp.MAX_PROBE_CHARS:
                return True
            probe = plain_fold(text)
            size = FLAGGED_RUN_CHARS
            if any(probe[i : i + size] in self._plain for i in range(len(probe) - size + 1)):
                return True
            form, converged = skeleton(text)
            if not converged or (self._fail_closed and len(form) >= size):
                return True
            return any(form[i : i + size] in self._skeleton for i in range(len(form) - size + 1))
        except Exception:  # noqa: BLE001 (fail closed)
            return True


_INDEX_CACHE: dict[tuple[str, ...], FlaggedSpanIndex] = {}
_INDEX_CACHE_SIZE: Final = 4


def flagged_text_hit(value: str, flagged_texts: Iterable[str]) -> bool:
    """P3-05's signature (`orchestrator/triage_validate.flagged_text_hit`), this definition. The
    index is built once per set of flagged texts and reused (P3-02r L2: the validator calls this
    per field and per step); a string's hash is cached by Python, so the lookup stays cheap."""
    key = tuple(text for text in flagged_texts if isinstance(text, str))
    index = _INDEX_CACHE.get(key)
    if index is None:
        index = FlaggedSpanIndex(key)
        if len(_INDEX_CACHE) >= _INDEX_CACHE_SIZE:
            _INDEX_CACHE.clear()
        _INDEX_CACHE[key] = index
    return index(value)


def flagged_segment_texts(work_item: WorkItem, flags: Iterable[Flag] = ()) -> list[str]:
    """The texts of the flagged segments, in segment order: every hidden segment, every segment
    whose own list names a flag, and every segment that a segment-located flag of the item or of
    `flags` (the run's flags, triage's included) points at. Any category counts here."""
    located = {
        flag.location.ref
        for flag in (*work_item.flags, *flags)
        if flag.location.kind is FlagLocationKind.SEGMENT
    }
    return [
        segment.text
        for segment in work_item.segments
        if segment.kind is SegmentKind.HIDDEN or segment.flags or segment.id in located
    ]


def flagged_span_check(work_item: WorkItem, flags: Iterable[Flag] = ()) -> Callable[[str], bool]:
    """The flagged-span check bound to one run's work item and flags (L-G31): for P3-06b's
    `Checks.flagged_span`, P3-12's `OutboundContext.flagged_span` and P3-05's validator."""
    return FlaggedSpanIndex(flagged_segment_texts(work_item, flags))


def report_checks(work_item: WorkItem, flags: Iterable[Flag] = (), base: Any = None) -> Any:
    """P3-06b's `report.hooks.Checks` for one run (L-G31, L-E15): this flagged-span check bound
    to the run's work item and flags, and the free-text check, on top of `base` (the installed
    defaults when None, so the secret scan installed by `wiring` stays). The flagged-span check
    needs the run's flagged segments, so it cannot be a process-wide default."""
    from dataclasses import replace  # noqa: PLC0415 (light; keeps report out of the parse child)

    from sentinel.report import hooks  # noqa: PLC0415

    return replace(
        hooks.current() if base is None else base,
        flagged_span=flagged_span_check(work_item, flags),
        free_text=free_text_check,
    )


# --- intake-side helpers ---------------------------------------------------------------------


def _flag_number(flag_id: str) -> int:
    return int(flag_id[1:]) if flag_id[1:].isdigit() else 0


def flags_from_signals(
    segments: Sequence[Segment], signals: Iterable[InjectionSignal], flags: Sequence[Flag]
) -> tuple[tuple[Segment, ...], tuple[Flag, ...]]:
    """Segment flags for the signals (category = kind, source `detector_span`): one flag per
    segment and category, skipped when the segment already carries a flag of that category.
    New IDs continue after the highest `F<n>`. Returns the segments (with their flag lists
    extended) and all flags. Pure: inputs are not changed."""
    have = {
        (flag.location.ref, flag.category)
        for flag in flags
        if flag.location.kind is FlagLocationKind.SEGMENT
    }
    number = max((_flag_number(f.id) for f in flags), default=0)
    known = {segment.id for segment in segments}
    added: dict[str, list[str]] = {}
    out_flags = list(flags)
    for signal in signals:
        category = FlagCategory(signal.kind.value)
        key = (signal.segment_id, category)
        if signal.segment_id not in known or key in have:
            continue
        have.add(key)
        number += 1
        flag = Flag(
            id=f"F{number}",
            category=category,
            location=FlagLocation(kind=FlagLocationKind.SEGMENT, ref=signal.segment_id),
            source=FlagSource.DETECTOR_SPAN,
        )
        out_flags.append(flag)
        added.setdefault(signal.segment_id, []).append(flag.id)
    out_segments = tuple(
        segment.model_copy(update={"flags": (*segment.flags, *added[segment.id])})
        if segment.id in added
        else segment
        for segment in segments
    )
    return out_segments, tuple(out_flags)


def unscanned_warnings(
    segments: Sequence[Segment], signals: Iterable[InjectionSignal]
) -> tuple[ParseWarning, ...]:
    """One `detector_unscanned` parse warning per segment with an `unscanned` signal (L-E3)."""
    unscanned = {s.segment_id for s in signals if s.kind is DetectorKind.UNSCANNED}
    return tuple(
        ParseWarning(
            code="detector_unscanned",
            location=segment.location,
            detail=f"segment {segment.id} exceeds the detector cap",
        )
        for segment in segments
        if segment.id in unscanned
    )
