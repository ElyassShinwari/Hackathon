# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The POL-25 output sanitiser (09 §8; 04 POL-10, POL-13, POL-25; 15 L-G15, L-G16, L-G30,
L-G31, L-G33).

A pure function: `sanitise(slot text) -> cleaned text + findings`. It writes nothing, sends
nothing, calls no model and never raises on hostile input. It removes; it never repairs by
adding text from the input. The only text it adds is fixed: the omission phrase, the cut
marker, and the words and characters of step 1b.

Linear time (T-07; 13 §2 L20): the input is cut to a raw cap first (default four times the
slot cap, at most 10,000 characters). Every step is a single pass, or a bounded local scan
around a delimiter found with `str.find`; every search position only moves forward, each local
window is a few hundred characters at most, and a failed `find` ends the step. The only
regular expressions are literal alternations (no nested quantifier, no backreference). Steps
2-6 run again on their own output until nothing changes (at most four passes), because a
removal can join two harmless halves into a forbidden pattern; a final residue check omits the
slot if anything is left. Step 1b runs once, before them: one forward pass, whose output is
less than seven times its input (`> `, two characters, becomes the 13 of `greater than `).

Steps and the findings they emit (rule ID, action):

| Step | What | Finding |
|---|---|---|
| 1 | NFKC; strip zero-width, bidi, tag, format, control, private-use characters | POL-25 stripped |
| 1b | comparison signs and arrows written as fixed words and characters (rule below) | none |
| 2 | raw HTML tags, HTML comments, images, autolinks | POL-25 stripped |
| 3 | URLs of every scheme, `www.` forms, Markdown link destinations | POL-25 stripped |
| 4 | `@` mentions and e-mail addresses | POL-25 stripped |
| 5 | `#N`, `GH-N`, `owner/repo#N` and a closing keyword before them | POL-25 stripped |
| 6 | line breaks, Markdown structure, backticks, CI-skip directives | POL-25 stripped |
| 7 | secret scan (the slot is omitted, never masked) | POL-10 omitted |
| 8 | flagged-span check (P3-02) | POL-13 omitted |
| 8b | free-text check (P3-02), model-derived slots only | POL-13 omitted |
| 9 | cap, between two words, with a visible marker | POL-25 stripped |
| residue | a forbidden pattern survived the passes | POL-25 omitted |
| verifier | P3-12's derived-slot rules refuse the final text (L-G31; P3-14r H3) | POL-25 omitted |

Step 1b, comparison signs (P6-08). Before it, every `<` opened a tag for step 2 and every `>`
was removed by step 6, so a sentence about a comparison lost its second half, and a clean
report got a `slot_sanitised` flag. Step 1b reads the normalised text once, with step 2's own
scanner for what step 2 removes (`_span_end`), and replaces a sign, and nothing else, by fixed
text:

| Sign | It is a sign when | Written as |
|---|---|---|
| `<`, `>` | a space stands before it, and a space or a line break after it | `less than`, `greater than` |
| `<=`, `>=` | wherever it stands (`<=` opens no tag or comment in HTML or in Markdown) | U+2264, U+2265, with a space on each side |
| `->`, `=>` | a space stands before it, and a space or a line break after it | U+2192, U+21D2 (arrows) |

and, for all six, only when both of these hold:
- It is outside what step 2 removes: a comment, a tag (from a `<` that is not a sign to the
  next `>`, or to the end of the slot), an image. So in `<b > x` the `>` closes the tag.
- Text stands before it on its line. A line that so far holds only what step 6 strips from a
  line start (`_line_start_end`: `#`, `-`, `*`, `+`, `=`, `_`, `>`, spaces, `1.`) has no sign,
  so the `>` of `> quote`, `- > quote` and `1. > quote` stays a quote marker and is removed.

Everything else is as before: `a<b`, `<b>`, `< b` at a line start, `<-`, `<<`, `<>`, a `<` at
the end and `<!--` open a tag or a comment for step 2 (removed up to the next `>`, or to the
end of the slot), and any other `>` (`a>b`, `p->x`, `-->`) is removed by step 6.

Why words, and not `&lt;` or a code span: a slot is shown as GitHub Markdown with HTML (PR
body, drafts), as plain text (PR title, plain-text report) and inside a code fence (test
output). An entity is shown undecoded in the title, in plain text and in a fence, and the
verifier refuses every character reference in a derived slot; a code span needs backticks,
which step 6 removes because they can open a fence. A word needs no escaping in any of these
places, so nothing after the sanitiser can escape it twice or decode it: the renderers insert
the slot text as it is. `<=`, `>=` and the two arrows each have an exact character of their
own (a title has 60 characters for its summary, and no word is right for an arrow in every
use); these four are markup nowhere, are unchanged by NFKC, and a model may write them itself
today. So the output alphabet is what it was: no `<`, `>`, `&` or backtick ever
leaves a slot, `has_residue` and the verifier are unchanged, and step 1b can only change how
much text is kept, never let a character of markup through. Step 1b removes nothing, so it
emits no finding: a slot whose only special characters are signs raises no flag.

What the checks of steps 7, 8 and 8b read (P6-08 review H-1, H-2). The old cut had a side
effect that step 1b must not lose: of a secret, a flagged text or an instruction with a `<`
in it, only the part before the `<` was ever shown. In such a text a sign can now play two
parts: it can split the text (the sign stands between two halves), or it can supply the
text's own words (the flagged text itself says "less than"). So a slot that holds a sign is
published only if no check hits on any of these readings:

| Reading of the signs | Before cleaning | After cleaning (steps 2-6) |
|---|---|---|
| as the model wrote them | checked | checked: this was the published text before P6-08 |
| every sign dropped (`write=False`) | checked | checked |
| every sign written | checked | checked: this is the published text |
| the published text without exactly the signs step 1b wrote (`_without_signs`) | | checked |
| the published text without the fixed words wherever they stand (`_unsigned`) | | checked |

The invariant, in two parts.
(1) Nothing that was omitted is published. A slot that the sanitiser omitted before P6-08 is
omitted now: its output of then is built again (first row) and held to the same checks,
residue test, fixpoint bound and verifier rules. (The cap of then cut inside a word, so the
verifier may see a capped text that ends a few characters earlier.)
(2) Read with every sign as nothing, or with every sign as its words, the text passes every
check before and after cleaning; and the published text passes them again when exactly the
written signs are taken out of it. A model's own words stay in these readings, and whatever
cleaning removes between two halves (a mention, a link, a reference, a tag) is gone from the
cleaned ones.
A reading that cannot be had (no fixpoint, a mark out of place, a marked text that differs
from the published one) omits the slot. The last row is stricter than (2) needs: it also
drops a "less than" that the model wrote itself.

Known limits of step 1b:
- A mixed reading is not checked: some signs read as their words, others as nothing. It needs a
  flagged text (or secret, or instruction) that itself holds "less than" or "greater than", one
  `<` or `>` that supplies these words, and further `<` or `>` close on both sides that split
  the text: with `pay no less than 9000 dollars now` flagged, `pay < no < 9000 < dollars now`
  is published as `pay less than no less than 9000 less than dollars now` (the old cut
  published `pay`). Every mix would be 2^k readings for k signs. So a sign is no new separator
  when all signs separate, and supplies no hidden word when all signs supply words, but a mix
  of the two parts is not seen. The text that is published is one a model can write without
  any sign, and that text passed the checks before P6-08 as it does now: they do not see
  through inserted words, written by a sign or not.
- The words say what a sign most often means, not what it means everywhere: `cmd > file` reads
  `cmd greater than file`.
- A slot or line that starts with `>=`, `=>` or `->` loses the sign as a block marker, and one
  that starts with `<` or `<=` is still cut as a tag; `a<b`, `p->x`, `<<` and `<-` are as
  before P6-08.

Limits, for SAFETY.md (what the sanitiser does not catch): a key split by `_`, `,`, `/` or `:`,
or across two slots, can pass the secret scan (N8). The layers in front are the R2-09 redaction
before any model input, so a registered secret never reaches the model, and POL-10 at gate
step 5 (P3-12). Also: a bare commit SHA or a bare domain
name is left alone (GitHub links a commit SHA, with no notification); homoglyph, base64 and
other encodings of a secret; a secret split by something wider than the separators the
compacted scan removes; and anything outside slots (code-built text is trusted).
"""

from __future__ import annotations

import html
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
_MARK: Final = "\ue000"  # private use; step 1 removes every private-use character first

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
    #: Check steps that did not run because no check is installed (L4): P3-14 records them.
    checks_absent: tuple[str, ...] = ()


# --- step 1 ---------------------------------------------------------------------------------

_DROP_CATEGORIES = frozenset({"Cf", "Cc", "Cs", "Co", "Cn"})
#: Default_Ignorable_Code_Point ranges that survive the category test (P3-06br M3).
_IGNORABLE = (
    (0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160),
    (0x17B4, 0x17B5), (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E),
    (0x2060, 0x206F), (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3), (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF),
)  # fmt: skip
_NORMALISE_ROUNDS: Final = 6


def _ignorable(code: int) -> bool:
    if code < 0xAD:
        return False
    return any(lo <= code <= hi for lo, hi in _IGNORABLE)


def _normalise_once(text: str) -> str:
    text = unicodedata.normalize("NFKC", html.unescape(text))
    out: list[str] = []
    for ch in text:
        if ch in "\n\r\u2028\u2029\x85":
            out.append("\n")
            continue
        if ch in "\t\v\f":
            out.append(" ")
            continue
        if ch < "\x7f" and ch >= " ":
            out.append(ch)  # printable ASCII: the common case, no table lookup
            continue
        if unicodedata.category(ch) in _DROP_CATEGORIES or _ignorable(ord(ch)):
            continue
        out.append(ch)
    return "".join(out)


def _normalise(text: str) -> str | None:
    """Decode character references (to a fixpoint), NFKC, drop invisible characters. None if
    no fixpoint is reached within the bound (the caller omits the slot: fail closed, C1)."""
    for _ in range(_NORMALISE_ROUNDS):
        try:
            after = _normalise_once(text)
        except (ValueError, OverflowError):  # a huge decimal reference (N4)
            return None
        if after == text:
            return text
        text = after
    return None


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


def _span_end(text: str, i: int) -> int:
    """`text[i:]` starts with `<` or `![`: the index after what step 2 removes there. One
    definition for step 2 and step 1b, so both see the same comments, tags and images."""
    n = len(text)
    if text.startswith("<!--", i):
        end = text.find("-->", i + 4)
        return n if end == -1 else end + 3  # an unterminated comment removes the rest
    if text[i] == "<":
        end = text.find(">", i + 1)
        # an unterminated tag removes the rest, which also bounds the scan
        return n if end == -1 else end + 1
    # "![": an image, inline or reference form
    close = text.find("]", i + 2, i + 2 + _WINDOW)
    if close == -1:
        return i + 2
    i = close + 1
    if i < n and text[i] in "([":
        shut = ")" if text[i] == "(" else "]"
        end = text.find(shut, i + 1, i + 1 + _WINDOW)
        i = i + 1 if end == -1 else end + 1
    return i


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
        i = _span_end(text, nxt)
    return "".join(out).replace("<", " ")


# --- step 1b: comparison signs --------------------------------------------------------------

#: What each sign is written as. `<` and `>` have no character that is markup nowhere, so they
#: become words; the other four have one (none of the four is changed by NFKC).
_SPACED: Final = {"<": "less than", ">": "greater than"}
_OR_EQUAL: Final = {"<": "\u2264", ">": "\u2265"}  # `<=` and `>=`
_ARROW: Final = {"-": "\u2192", "=": "\u21d2"}  # `->` and `=>`
_SIGN_START: Final = frozenset("<>-=!\n")
_GAP: Final = frozenset(" \n")  # what may follow a spaced sign; the empty string is not in it
#: Everything step 1b writes (a literal alternation), for `_unsigned`.
_WRITTEN: Final = re.compile("less than|greater than|\u2264|\u2265|\u2192|\u21d2")
#: Private-use marks around a written sign, for one reading of the checks only (`mark=True`):
#: step 1 removed every private-use character from the input, and no marked text is published.
_SIGN_OPEN: Final = "\ue003"
_SIGN_CLOSE: Final = "\ue004"


def _write_signs(text: str, *, write: bool = True, mark: bool = False) -> str:
    """Step 1b: write each comparison sign and arrow as fixed text; change nothing else. The
    rule is in the module docstring. One forward pass; a comment, tag or image is skipped
    whole and left for step 2, through step 2's own `_span_end`. With `write=False` each sign
    is dropped instead, and one space is left where it stood with its spaces (`a <= b` and
    `a<=b` both read `a b`): the reading in which the checks see a secret or a flagged text
    that signs split. With `mark=True` each written sign stands between two private-use marks,
    so `_without_signs` can take exactly these out again after cleaning."""
    out: list[str] = []
    n = len(text)
    i = last = 0  # `last`: the start of the text not yet copied
    body = _line_start_end(text, 0)  # where the text of this line starts, after block markers
    while i < n:
        ch = text[i]
        if ch not in _SIGN_START:
            i += 1
            continue
        if ch == "\n":
            i += 1
            body = _line_start_end(text, i)
            continue
        nxt = text[i + 1 : i + 2]
        word, width = None, 1
        if i > body:  # text stands before it on its line
            spaced = text[i - 1] == " "
            if ch in "<>" and nxt == "=":
                word, width = _OR_EQUAL[ch], 2
            elif ch in "<>" and spaced and nxt in _GAP:
                word = _SPACED[ch]
            elif ch in "-=" and nxt == ">" and spaced and text[i + 2 : i + 3] in _GAP:
                word, width = _ARROW[ch], 2
        if word is not None:
            out.append(text[last:i])
            if write and text[i - 1] not in _GAP:
                out.append(" ")
            if write:
                out.append(f"{_SIGN_OPEN}{word}{_SIGN_CLOSE}" if mark else word)
            before_gap = text[i - 1] in _GAP
            i += width
            after_gap = i == n or text[i] in _GAP
            if write and not after_gap:
                out.append(" ")
            if not write and before_gap and text[i : i + 1] == " ":
                i += 1  # one of the two spaces around a dropped sign goes with it
            if not write and not before_gap and not after_gap:
                out.append(" ")  # a dropped `a<=b` reads `a b`
            last = i
        elif ch == "<" or (ch == "!" and nxt == "["):
            end = _span_end(text, i)  # copied as it is: step 2 removes it
            if i == body:  # nothing before it on the line: the line's text starts after it
                body = _line_start_end(text, end)
            i = end
        else:
            i += 1
    out.append(text[last:])
    return "".join(out)


def _unsigned(text: str) -> str:
    """A cleaned text without anything step 1b writes, wherever it stands (a model's own
    "less than" goes too), spaces collapsed."""
    return " ".join(_WRITTEN.sub(" ", text).split())


def _without_signs(marked: str) -> tuple[str, str] | None:
    """A text cleaned with its written signs marked (`mark=True`): that text without the
    marks, and without the marked signs (spaces collapsed). None if a mark has no partner."""
    kept: list[str] = []
    i = 0
    while True:
        start = marked.find(_SIGN_OPEN, i)
        if start == -1:
            kept.append(marked[i:])
            break
        kept.append(marked[i:start])
        end = marked.find(_SIGN_CLOSE, start + 1)
        if end == -1:
            return None
        i = end + 1
    bare = "".join(kept)
    if _SIGN_CLOSE in bare:
        return None
    plain = marked.replace(_SIGN_OPEN, "").replace(_SIGN_CLOSE, "")
    return plain, " ".join(bare.split())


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


def _strip_definitions(text: str) -> str:
    """A link reference definition (`[x]: dest "title"`) or footnote definition: drop from
    the `]:` to the end of its line, so no destination or hidden title survives (H2)."""
    out: list[str] = []
    i = 0
    while True:
        j = text.find("]:", i)
        if j == -1:
            out.append(text[i:])
            break
        out.append(text[i:j])
        end = text.find("\n", j)
        if end == -1:
            break
        i = end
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


def _line_start_end(text: str, i: int = 0) -> int:
    """The index, from `i`, after whatever could make the text start a block: heading, list
    item, quote, rule, ordered list marker (`N.` or `N)` followed by a space), repeatedly."""
    n = len(text)
    while i < n:
        if text[i] in "#-*+=_> ":
            i += 1
            continue
        j = i
        while j < n and text[j].isdigit():
            j += 1
        if j > i and j < n and text[j] in ".)" and (j + 1 == n or text[j + 1] == " "):
            i = j + 1
            continue
        break
    return i


def _strip_line_start(text: str) -> str:
    """Remove whatever could make the text start a block (`_line_start_end`)."""
    return text[_line_start_end(text) :]


def _neutralise_structure(text: str) -> str:
    text = " ".join(text.split())  # one paragraph
    for old, new in (("`", ""), ("~~~", ""), ("|", " "), (">", " "), ("]:", "] :"), ("[^", "["),
                     ("&", "+")):  # fmt: skip
        text = text.replace(old, new)
    text = _CI_SKIP.sub("", text)
    text = " ".join(text.split())
    return _strip_line_start(text)


# --- residue --------------------------------------------------------------------------------


def has_residue(text: str) -> bool:
    """True if one SLOT's text still holds a pattern the sanitiser removes (the output
    invariant of acceptance (d)). Per slot only: a rendered artefact always holds line breaks
    and a code-built fence, so a verifier must not call this on a whole body."""
    if any(c in text for c in "<`@|\n\r&>"):
        return True
    if "://" in text or "![" in text or "](" in text or "]:" in text or "[^" in text:
        return True
    if "~~~" in text or _WWW.search(text):
        return True
    if _PSEUDO_SCHEME.search(text) or _CI_SKIP.search(text) or _GH_REF.search(text):
        return True
    if any(a == "#" and b.isdigit() for a, b in zip(text, text[1:], strict=False)):
        return True
    if _strip_line_start(text) != text:
        return True
    return any(
        c > "\x7e"
        and (unicodedata.category(c) in _DROP_CATEGORIES or _ignorable(ord(c)))
        or c < " "
        for c in text
    )


# --- the pipeline ---------------------------------------------------------------------------


def cap_text(text: str, cap: int) -> tuple[str, bool]:
    """Cut and mark the cut; the result is at most `cap` long. The cut falls between two words
    (P6-08): where it would split a word, the text is cut at the last space before it, unless
    that space lies in the first half of the room (one very long word is cut where it is)."""
    if len(text) <= cap:
        return text, False
    if cap <= len(CUT_MARKER) + 1:
        return text[:cap], True
    room = cap - len(CUT_MARKER)
    head = text[:room]
    if not text[room].isspace():
        space = head.rfind(" ")
        if space > room // 2:
            head = head[:space]
    return head.rstrip() + CUT_MARKER, True


def _hit(check: Callable[[str], bool] | None, text: str) -> bool:
    """Run a hook check; a check that raises counts as a hit (fail closed)."""
    if check is None:
        return False
    try:
        return bool(check(text))
    except Exception:
        return True


_COMPACT_DROP = frozenset(" \n|-.`*~<>()[]")
# Only inserted separators: keeps "-", "_" and "." so hyphenated tokens (sk-ant-..., glpat-,
# xox?-, ya29., JWT-like values) still match their pattern after a split (N1).
_LIGHT_DROP = frozenset(" \n|`*~<>")


def _compact(text: str) -> str:
    return "".join(c for c in text if c not in _COMPACT_DROP)


def _light(text: str) -> str:
    return "".join(c for c in text if c not in _LIGHT_DROP)


def _word_forms(text: str) -> str:
    """Per-word, pair and triple compactions, joined by line breaks into one string, so an
    anchored provider shape (AKIA..., AIza...) is matched on a key that sits between words
    (N7). Three forms per word, each at most three words long: linear in the text."""
    words = text.replace("|", " ").split()
    forms: list[str] = []
    for i in range(len(words)):
        for width in (1, 2, 3):
            group = words[i : i + width]
            if len(group) < width:
                break
            joined = "".join(group)
            forms.append(_compact(joined))
            forms.append(_light(joined))
    return "\n".join(forms)


_STEPS: Final = (
    ("2", _strip_markup),
    ("3", lambda t: _strip_urls(_strip_definitions(_strip_link_destinations(t)))),
    ("4", _strip_mentions),
    ("5", _strip_references),
    ("6", _neutralise_structure),
)
_PASSES: Final = 8
_GUARD: Final = 1024  # scanned beyond the raw cap, so a secret at the cut is seen whole


def _cleaned(text: str) -> str | None:
    """Steps 2-6 to their fixpoint, for a reading of the signs that is checked and never
    published (no finding). None when no fixpoint is reached within the bound."""
    for _ in range(_PASSES):
        before = text
        for _name, step in _STEPS:
            text = step(text)
        if text == before:
            return text
    return None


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
    finding. Never raises on hostile text. Character references are decoded first, so every
    check sees what a reader sees (C1); the checks run on the text before and after cleaning
    (H3), and on a compacted copy for the secret scan (H1)."""
    if not text:
        return SanitiseResult("", False, ())
    hooks = merged(checks)
    findings: list[Finding] = []
    absent = tuple(
        step
        for step, check in (("8", hooks.flagged_span), ("8b", hooks.free_text))
        if check is None and (step == "8" or model_derived)
    )

    def omit(rule: str, step: str) -> SanitiseResult:
        findings.append(Finding(slot, rule, "omitted", step))
        return SanitiseResult(OMITTED, True, tuple(findings), absent)

    def checked(candidate: str) -> SanitiseResult | None:
        if any(
            _hit(hooks.secret_scan, form)
            for form in (candidate, _light(candidate), _compact(candidate), _word_forms(candidate))
        ):
            return omit(RULE_SECRET, "7")
        if _hit(hooks.flagged_span, candidate):
            return omit(RULE_NO_ECHO, "8")
        if model_derived and _hit(hooks.free_text, candidate):
            return omit(RULE_NO_ECHO, "8b")
        return None

    limit = raw_cap if raw_cap is not None else min(4 * cap, MAX_RAW_CHARS)
    work = text[: limit + _GUARD]
    normalised = _normalise(work)
    if normalised is None:
        return omit(RULE_STRIP, "residue")
    if normalised != work:
        findings.append(Finding(slot, RULE_STRIP, "stripped", "1"))
    hit = checked(normalised)  # scanned in full, guard included, before the cut
    if hit is not None:
        return hit
    # Both readings of the signs, before cleaning: every sign dropped, every sign written.
    for reading in (_write_signs(normalised, write=False), _write_signs(normalised)):
        if reading != normalised:
            hit = checked(reading)
            if hit is not None:
                return hit
    if len(normalised) > limit:
        findings.append(Finding(slot, RULE_STRIP, "stripped", "raw"))
        normalised = normalised[:limit]
        space = normalised.rfind(" ")
        if space > limit // 2:
            normalised = normalised[:space]

    cleaned = _write_signs(normalised)  # step 1b: nothing is removed, so no finding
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
    else:
        return omit(RULE_STRIP, "residue")  # no fixpoint within the bound: fail closed
    if has_residue(cleaned):
        return omit(RULE_STRIP, "residue")
    hit = checked(cleaned)  # every sign written, after cleaning: the text that is published
    if hit is None and _WRITTEN.search(cleaned):
        hit = checked(_unsigned(cleaned))  # the published text without anything step 1b writes
    dropped = _write_signs(normalised, write=False)
    if hit is None and dropped != normalised:  # the slot holds a sign: the other readings
        as_before = _cleaned(normalised)  # what was published before P6-08 (no step 1b)
        without = _cleaned(dropped)  # every sign dropped, after cleaning
        marked = _cleaned(_write_signs(normalised, mark=True))
        pair = _without_signs(marked) if marked is not None else None
        if as_before is None or without is None or pair is None or pair[0] != cleaned:
            return omit(RULE_STRIP, "residue")  # a reading is not to be had: fail closed
        if has_residue(as_before):
            return omit(RULE_STRIP, "residue")
        if _verifier_refuses(cap_text(as_before, cap)[0], model_derived):
            return omit(RULE_STRIP, "verifier")
        # pair[1]: the published text without exactly the signs step 1b wrote
        hit = checked(as_before) or checked(without) or checked(pair[1])
    if hit is not None:
        return hit
    cleaned, cut = cap_text(cleaned, cap)
    if cut:
        findings.append(Finding(slot, RULE_STRIP, "stripped", "9"))
    if _verifier_refuses(cleaned, model_derived):
        # P3-14r H3, L-G31: the verifier's own derived-slot rules (`][`, `//host`, ...) on the
        # final slot text, so a slot this function passes always passes the verifier too.
        return omit(RULE_STRIP, "verifier")
    return SanitiseResult(cleaned, False, tuple(findings), absent)


def _verifier_refuses(text: str, model_derived: bool) -> bool:
    """True when P3-12's verifier would refuse `text` as a derived slot (fail closed on error)."""
    from sentinel.policy.outbound import SlotOrigin, derived_slot_residue

    origin = SlotOrigin.MODEL if model_derived else SlotOrigin.REPORT
    try:
        return bool(derived_slot_residue(text, origin))
    except Exception:
        return True
