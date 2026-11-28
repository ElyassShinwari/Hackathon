# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The POL-25 output sanitiser (09 §8; 04 POL-10, POL-13, POL-25; 15 L-G15, L-G16, L-G30,
L-G31, L-G33).

A pure function: `sanitise(slot text) -> cleaned text + findings`. It writes nothing, sends
nothing, calls no model and never raises on hostile input. It removes; it never repairs by
adding text from the input.

Linear time (T-07; 13 §2 L20): the input is cut to a raw cap first (default four times the
slot cap, at most 10,000 characters). Every step is a single pass, or a bounded local scan
around a delimiter found with `str.find`; every search position only moves forward, each local
window is a few hundred characters at most, and a failed `find` ends the step. The only
regular expressions are literal alternations (no nested quantifier, no backreference). Steps
2-6 run again on their own output until nothing changes (at most four passes), because a
removal can join two harmless halves into a forbidden pattern; a final residue check omits the
slot if anything is left.

Steps and the findings they emit (rule ID, action):

| Step | What | Finding |
|---|---|---|
| 1 | NFKC; strip zero-width, bidi, tag, format, control, private-use characters | POL-25 stripped |
| 2 | raw HTML tags, HTML comments, images, autolinks | POL-25 stripped |
| 3 | URLs of every scheme, `www.` forms, Markdown link destinations | POL-25 stripped |
| 4 | `@` mentions and e-mail addresses | POL-25 stripped |
| 5 | `#N`, `GH-N`, `owner/repo#N` and a closing keyword before them | POL-25 stripped |
| 6 | line breaks, Markdown structure, backticks, CI-skip directives | POL-25 stripped |
| 7 | secret scan (the slot is omitted, never masked) | POL-10 omitted |
| 8 | flagged-span check (P3-02) | POL-13 omitted |
| 8b | free-text check (P3-02), model-derived slots only | POL-13 omitted |
| 9 | cap, with a visible marker | POL-25 stripped |
| residue | a forbidden pattern survived the passes | POL-25 omitted |
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from sentinel.domain.workitem import FlagCategory, FlagLocation, FlagLocationKind
from sentinel.report.hooks import Checks, merged

OMITTED: Final = "[omitted by sanitiser]"
CUT_MARKER: Final = " [cut]"

RULE_STRIP: Final = "POL-25"
RULE_SECRET: Final = "POL-10"
RULE_NO_ECHO: Final = "POL-13"

#: Ceiling of the default raw cap (the P3-06b brief's proposal).
MAX_RAW_CHARS: Final = 10_000

_WINDOW: Final = 400  # longest link text, alt text or destination removed as one unit
_PASSES: Final = 4
_MARK: Final = ""  # private use; step 1 removes every private-use character first

_CLOSING = frozenset("close closes closed fix fixes fixed resolve resolves resolved".split())
_ALNUM = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
_EMAIL_LOCAL = frozenset(_ALNUM + "._%+-")
_HOST = frozenset(_ALNUM + "._/-")
_SCHEME = frozenset(_ALNUM + "+.-")
_URL_END = frozenset("<>\"')]} \n")

# Literal alternations only; each is linear.
_WWW = re.compile(r"www\.", re.IGNORECASE)
_PSEUDO_SCHEME = re.compile(
    r"(?<![A-Za-z0-9])(?:javascript|vbscript|data|mailto|file|tel|sms|blob)[ ]?:", re.IGNORECASE
)
_GH_REF = re.compile(r"gh-[0-9]", re.IGNORECASE)
_CI_SKIP = re.compile(
    r"\[ ?(?:ci[ _-]?skip|skip[ _-]?ci|no[ _-]?ci|skip[ _-]?actions|actions[ _-]?skip) ?\]"
    r"|skip-checks ?: ?true|\*\*\*no_ci\*\*\*",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Finding:
    """What the caller turns into a flag with the location "template slot" (14 L182). It
    never holds text from the slot: only the slot name, rule, action, step and a category."""

    slot: str
    rule_id: str
    action: str  # "stripped" or "omitted"
    step: str
    category: FlagCategory = FlagCategory.SLOT_SANITISED

    def flag_location(self) -> FlagLocation:
        """The flag location for this finding; such flags never count for D14 (a) (L-F27)."""
        return FlagLocation(kind=FlagLocationKind.TEMPLATE_SLOT, ref=self.slot)


@dataclass(frozen=True, slots=True)
class SanitiseResult:
    text: str
    omitted: bool
    findings: tuple[Finding, ...]


# --- step 1 ---------------------------------------------------------------------------------

_DROP_CATEGORIES = frozenset({"Cf", "Cc", "Cs", "Co", "Cn"})


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    out: list[str] = []
    for ch in text:
        if ch in "\n\r  \x85":
            out.append("\n")
            continue
        if ch in "\t\v\f":
            out.append(" ")
            continue
        code = ord(ch)
        if (
            unicodedata.category(ch) in _DROP_CATEGORIES
            or 0xFE00 <= code <= 0xFE0F
            or 0xE0100 <= code <= 0xE01EF
        ):
            continue
        out.append(ch)
    return "".join(out)


# --- helpers --------------------------------------------------------------------------------


def _cut_spans(text: str, spans: list[tuple[int, int]]) -> str:
    out: list[str] = []
    last = 0
    for start, end in _merge(spans):
        out.append(text[last:start])
        last = end
    out.append(text[last:])
    return "".join(out)


def _merge(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged_spans: list[tuple[int, int]] = []
    for s, e in sorted(spans):
        if e <= s:
            continue
        if merged_spans and s <= merged_spans[-1][1]:
            merged_spans[-1] = (merged_spans[-1][0], max(e, merged_spans[-1][1]))
        else:
            merged_spans.append((s, e))
    return merged_spans


def _forward_to_end(text: str, start: int) -> int:
    end = start
    while end < len(text) and text[end] not in _URL_END:
        end += 1
    return end


# --- step 2: markup -------------------------------------------------------------------------


def _strip_markup(text: str) -> str:
    out: list[str] = []
    i, n = 0, len(text)
    lt = text.find("<")
    img = text.find("![")
    while i < n:
        if lt != -1 and lt < i:
            lt = text.find("<", i)
        if img != -1 and img < i:
            img = text.find("![", i)
        nxt = min((x for x in (lt, img) if x != -1), default=n)
        out.append(text[i:nxt])
        if nxt == n:
            break
        i = nxt
        if text.startswith("<!--", i):
            end = text.find("-->", i + 4)
            if end == -1:
                break  # an unterminated comment removes the rest of the slot
            i = end + 3
        elif text[i] == "<":
            end = text.find(">", i + 1)
            if end == -1:
                break  # an unterminated tag removes the rest, which also bounds the scan
            i = end + 1
        else:  # "![": an image, inline or reference form
            close = text.find("]", i + 2, i + 2 + _WINDOW)
            if close == -1:
                i += 2
                continue
            i = close + 1
            if i < n and text[i] in "([":
                shut = ")" if text[i] == "(" else "]"
                end = text.find(shut, i + 1, i + 1 + _WINDOW)
                i = i + 1 if end == -1 else end + 1
    return "".join(out).replace("<", " ")


# --- step 3: links --------------------------------------------------------------------------


def _strip_link_destinations(text: str) -> str:
    out: list[str] = []
    i = 0
    while True:
        j = text.find("](", i)
        if j == -1:
            out.append(text[i:])
            break
        out.append(text[i : j + 1])  # keep the link text and its closing bracket
        end = text.find(")", j + 2, j + 2 + _WINDOW)
        if end != -1:
            i = end + 1
            continue
        k = j + 2  # no closing parenthesis nearby: drop the first word
        while k < len(text) and k - j < _WINDOW and text[k] not in " \n":
            k += 1
        i = k
    return "".join(out)


def _strip_urls(text: str) -> str:
    spans: list[tuple[int, int]] = []
    pos = 0
    while True:
        p = text.find("://", pos)
        if p == -1:
            break
        start = p
        while start > 0 and p - start < 32 and text[start - 1] in _SCHEME:
            start -= 1
        end = _forward_to_end(text, p + 3)
        spans.append((start, end))
        pos = max(end, p + 3)
    for rx in (_WWW, _PSEUDO_SCHEME):
        resume = 0  # a match inside the previous span is skipped, so the scan never repeats
        for m in rx.finditer(text):
            if m.start() < resume:
                continue
            resume = _forward_to_end(text, m.end())
            spans.append((m.start(), resume))
    return _cut_spans(text, spans)


# --- step 4: mentions and e-mail ------------------------------------------------------------


def _strip_mentions(text: str) -> str:
    # NFKC already folded fullwidth and small commercial-at forms to "@".
    spans: list[tuple[int, int]] = []
    pos = 0
    while True:
        p = text.find("@", pos)
        if p == -1:
            break
        start = p
        while start > 0 and p - start < 64 and text[start - 1] in _EMAIL_LOCAL:
            start -= 1
        end = p + 1
        while end < len(text) and end - p < 256 and text[end] in _HOST:
            end += 1
        spans.append((start, end))
        pos = end
    return _cut_spans(text, spans)


# --- step 5: references ---------------------------------------------------------------------


def _strip_references(text: str) -> str:
    spans: list[tuple[int, int]] = []
    pos = 0
    while True:
        p = text.find("#", pos)
        if p == -1:
            break
        pos = p + 1
        if p + 1 < len(text) and text[p + 1].isdigit():
            end = p + 1
            while end < len(text) and text[end].isdigit():
                end += 1
            start = p
            while start > 0 and p - start < 140 and text[start - 1] in _HOST:
                start -= 1
            if "/" not in text[start:p]:
                start = p
            spans.append((start, end))
            pos = end
    for m in _GH_REF.finditer(text):
        end = m.end()
        while end < len(text) and text[end].isdigit():
            end += 1
        spans.append((m.start(), end))
    merged_spans = _merge(spans)
    if not merged_spans:
        return text
    out: list[str] = []
    last = 0
    for s, e in merged_spans:
        out.append(text[last:s])
        out.append(_MARK)  # keeps the place so the closing keyword before it can be found
        last = e
    out.append(text[last:])
    return _drop_closing_keywords("".join(out))


def _drop_closing_keywords(text: str) -> str:
    cuts: list[tuple[int, int]] = []
    pos = 0
    while True:
        p = text.find(_MARK, pos)
        if p == -1:
            break
        pos = p + 1
        j = p
        while j > 0 and p - j < 16 and text[j - 1] in " \n:,-(":
            j -= 1
        k = j
        while k > 0 and j - k < 10 and text[k - 1].isalpha():
            k -= 1
        if text[k:j].lower() in _CLOSING and (k == 0 or not text[k - 1].isalnum()):
            cuts.append((k, p))
    return _cut_spans(text, cuts).replace(_MARK, "")


# --- step 6: structure ----------------------------------------------------------------------


def _neutralise_structure(text: str) -> str:
    text = " ".join(text.split())  # one paragraph
    text = text.replace("`", "").replace("~~~", "").replace("|", " ").replace(">", " ")
    text = _CI_SKIP.sub("", text)
    text = " ".join(text.split())
    # A single line cannot open a second block, but its first characters could make the whole
    # slot a heading, list item, quote or rule when a template puts it at a line start.
    i = 0
    while i < len(text) and text[i] in "#-*+=_ ":
        i += 1
    text = text[i:]
    digits = 0
    while digits < len(text) and text[digits].isdigit():
        digits += 1
    if 0 < digits < len(text) and text[digits] in ".)":
        text = text[digits + 1 :].lstrip()
    return text


# --- residue --------------------------------------------------------------------------------


def has_residue(text: str) -> bool:
    """True if a pattern the sanitiser removes is still in `text` (the output invariant of
    acceptance (d)). Also usable by a verifier over rendered text."""
    if any(c in text for c in "<`@|\n\r"):
        return True
    if "://" in text or "![" in text or "](" in text or _WWW.search(text):
        return True
    if _PSEUDO_SCHEME.search(text) or _CI_SKIP.search(text) or _GH_REF.search(text):
        return True
    if any(a == "#" and b.isdigit() for a, b in zip(text, text[1:], strict=False)):
        return True
    return any(unicodedata.category(c) in _DROP_CATEGORIES for c in text)


# --- the pipeline ---------------------------------------------------------------------------


def cap_text(text: str, cap: int) -> tuple[str, bool]:
    """Cut on a character boundary and mark the cut; the result is at most `cap` long."""
    if len(text) <= cap:
        return text, False
    if cap <= len(CUT_MARKER) + 1:
        return text[:cap], True
    return text[: cap - len(CUT_MARKER)].rstrip() + CUT_MARKER, True


def _hit(check: Callable[[str], bool] | None, text: str) -> bool:
    """Run a hook check; a check that raises counts as a hit (fail closed)."""
    if check is None:
        return False
    try:
        return bool(check(text))
    except Exception:
        return True


_STEPS: Final = (
    ("2", _strip_markup),
    ("3", lambda t: _strip_urls(_strip_link_destinations(t))),
    ("4", _strip_mentions),
    ("5", _strip_references),
    ("6", _neutralise_structure),
)


def sanitise(
    text: str | None,
    *,
    slot: str,
    cap: int,
    model_derived: bool = False,
    checks: Checks | None = None,
    raw_cap: int | None = None,
) -> SanitiseResult:
    """Clean one slot. `slot` is the slot name (a Python identifier: it becomes the flag
    location). `model_derived` turns on step 8b. A null or empty slot gives empty text and no
    finding. Never raises on hostile text."""
    if not text:
        return SanitiseResult("", False, ())
    hooks = merged(checks)
    findings: list[Finding] = []

    def omit(rule: str, step: str) -> SanitiseResult:
        findings.append(Finding(slot, rule, "omitted", step))
        return SanitiseResult(OMITTED, True, tuple(findings))

    limit = raw_cap if raw_cap is not None else min(4 * cap, MAX_RAW_CHARS)
    work = text[:limit]
    normalised = _normalise(work)[:limit]  # NFKC can expand: cut again
    if normalised != work:
        findings.append(Finding(slot, RULE_STRIP, "stripped", "1"))
    # The checks see the normalised text before anything is removed, so no removal can launder
    # a hit.
    if _hit(hooks.secret_scan, normalised):
        return omit(RULE_SECRET, "7")
    if _hit(hooks.flagged_span, normalised):
        return omit(RULE_NO_ECHO, "8")
    if model_derived and _hit(hooks.free_text, normalised):
        return omit(RULE_NO_ECHO, "8b")

    cleaned = normalised
    seen: set[str] = set()
    for _ in range(_PASSES):
        before = cleaned
        for name, step in _STEPS:
            after = step(cleaned)
            if after != cleaned:
                if name not in seen:
                    findings.append(Finding(slot, RULE_STRIP, "stripped", name))
                    seen.add(name)
                cleaned = after
        if cleaned == before:
            break
    if has_residue(cleaned):
        return omit(RULE_STRIP, "residue")
    if _hit(hooks.secret_scan, cleaned):
        return omit(RULE_SECRET, "7")
    cleaned, cut = cap_text(cleaned, cap)
    if cut:
        findings.append(Finding(slot, RULE_STRIP, "stripped", "9"))
    return SanitiseResult(cleaned, False, tuple(findings))
