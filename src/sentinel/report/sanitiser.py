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
less than seven times its input (`> `, two characters, becomes the 13 of `greater than `). A
slot whose signs it writes is cleaned and checked once more for each reading of them: at most
27 readings (three states for each of at most `MAX_SIGNS` signs) of at most 600 characters
(`MAX_SIGNED_CHARS`), so this work has a fixed bound.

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

and, for all six, only when all of these hold:
- It is outside what step 2 removes: a comment, a tag (from a `<` that is not a sign to the
  next `>`, or to the end of the slot), an image. So in `<b > x` the `>` closes the tag.
- Text stands before it on its line. A line that so far holds only what step 6 strips from a
  line start (`_line_start_end`: `#`, `-`, `*`, `+`, `=`, `_`, `>`, spaces, `1.`) has no sign,
  so the `>` of `> quote`, `- > quote` and `1. > quote` stays a quote marker and is removed.
- The slot holds at most three signs (`MAX_SIGNS`), counted in the text that is cleaned and
  in that text with its guard. A slot with more is handled as before P6-08, all of it: no sign
  of it is written. Three, because every reading of the signs is checked (below), which is 3^k
  readings for k signs; no model-written field of the committed traces holds more than two.
- The slot's text, with its guard, is at most 600 characters long (`MAX_SIGNED_CHARS`), and
  the caller has not switched step 1b off (`signs=False`: the renderers do so for a
  test-output excerpt). A longer slot and an excerpt are handled as before P6-08. 600 is one
  and a half times the largest cap of a prose slot (400), so a text that runs over its cap
  still has its signs written before it is cut; the readings of a long text cost too much on
  the event loop (0.9 s for 6,000 characters), and the longest model-written field with a
  `<` or `>` in the committed traces has 191 characters. An excerpt is not prose, and its
  lines are cleaned one by one, so a reading of one line would not see a text that runs over
  two lines.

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

What the checks of steps 7, 8 and 8b read (P6-08 reviews H-1, H-2, and the two decisions
after them). The old cut had a side effect that step 1b must not lose: of a secret, a flagged
text or an instruction with a `<` in it, only the part before the `<` was ever shown. In such
a text a sign can now play three parts: it can stand between two words of the text (read it
as a space), it can stand inside a word (`rev <=eal`: read it as nothing), or it can supply
the text's own words (the flagged text itself says "less than"); and of several signs each
can play its own part. So a slot whose signs are written is published only if no check hits
on any reading of them. A reading gives each sign one of three states: nothing (the sign goes
with the spaces around it, its neighbours join), one space, or written. With k signs that is
3^k readings, at most 27:

| What is checked | Before cleaning | After cleaning (steps 2-6) |
|---|---|---|
| the text as the model wrote it | checked | checked: this was the published text before P6-08 |
| every reading: each sign nothing, a space, or written | checked | checked (all written: the published text) |
| the published text with each sign written in it left, taken out, or taken out with its spaces (`_without_signs`) | | checked |
| the published text without the fixed words wherever they stand (`_unsigned`) | | checked |

What holds, exactly:
(1) Nothing that was omitted is published. A slot that the sanitiser omitted before P6-08 is
omitted now: for a slot whose signs are written, its output of then is built again (first
row) and held to the same checks, residue test, fixpoint bound and verifier rules. (The cap
of then cut inside a word, so the verifier may see a capped text that ends a few characters
earlier.)
(2) For a slot whose signs are written: under every reading of the signs, the text passes
every check before and after cleaning; and so does the published text with each of its
written signs left, taken out, or taken out with the spaces around it (third row: cleaning
can treat a text differently when a sign is written in it, so both orders are read). So
whether a sign is read as a separator between words, as nothing inside a word, or as its
words, alone or mixed with the other signs, no check finds a secret, a flagged text or an
instruction. A model's own words stay in every reading, and whatever cleaning removes between
two halves (a mention, a link, a reference, a tag) is gone from the cleaned ones. A reading
that cannot be had (no fixpoint, a mark out of place, a marked text that differs from the
published one) omits the slot.
(3) A slot without a sign, with more than three, longer than 600 characters, or with step 1b
switched off (a test-output excerpt) goes through the steps of before P6-08 and no others,
but for the word boundary of the cap and for `_unsigned` (last row), which runs on every
slot and can only omit: it also drops a "less than" that the model wrote itself.

What does not follow from this: the checks themselves are as blind as before to words that a
model inserts into a flagged text. The text after a sign, which the old cut removed by
accident, is now published when it passes them.

Known limits of step 1b:
- More than three signs in a slot, a slot of more than 600 characters, a test-output excerpt:
  no sign is written, and the text is cut and flagged as before P6-08 (`E assert 3 < 2` in an
  excerpt still reads `E assert 3`).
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
import itertools
import re
import unicodedata
from collections.abc import Callable, Iterator, Sequence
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
#: The most signs a slot may hold for step 1b to write them: every reading of them (three
#: states for each sign, 3 to the power of this number) is checked before the slot is
#: published. A slot with more is handled as before P6-08. No model-written field of the
#: committed live and GitHub traces holds more than two (1,305 distinct fields, measured for
#: P6-08).
MAX_SIGNS: Final = 3
#: The longest text (normalised, with its guard) whose signs step 1b writes: one and a half
#: times the largest cap of a prose slot (400, `renderers.EXPLANATION_CAP`). A longer text is
#: handled as before P6-08; so the 27 readings are never read of more than this.
MAX_SIGNED_CHARS: Final = 600
#: The three states of a sign in a reading: read as nothing (its neighbours join), read as one
#: space, or written as its fixed text.
_JOINED: Final = 0
_SPACE: Final = 1
_WRITE: Final = 2
_STATES: Final = (_JOINED, _SPACE, _WRITE)


def _state(states: Sequence[int] | int, index: int) -> int:
    """The state of sign `index`: one state for all, or one each (a sign beyond: written)."""
    if isinstance(states, int):
        return states
    return states[index] if index < len(states) else _WRITE


def _signs(text: str, states: Sequence[int] | int = _WRITE, mark: bool = False) -> tuple[str, int]:
    """One reading of the signs of `text`, and how many signs it holds. The rule for what is a
    sign is in the module docstring; it looks at `text` only, so every reading finds the same
    signs. Each sign has one of three states: `_WRITE`, its fixed text (all signs: step 1b);
    `_SPACE`, one space where it stood with its spaces (`a <= b` and `a<=b` both read `a b`);
    `_JOINED`, nothing, and the spaces and line breaks around it go too (`rev <=eal` reads
    `reveal`). With `mark` each written sign stands between two private-use marks, so
    `_without_signs` can take it out again after cleaning. One forward pass; a comment, tag or
    image is skipped whole and left for step 2, through step 2's own `_span_end`."""
    out: list[str] = []
    n = len(text)
    i = last = 0  # `last`: the start of the text not yet copied
    tail = ""  # the last character written so far
    count = 0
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
            if last < i:
                out.append(text[last:i])
                tail = text[i - 1]
            state = _state(states, count)
            count += 1
            i += width
            if state == _JOINED:  # nothing: the gaps before and after it go with it
                while out:
                    kept = out[-1].rstrip(" \n")
                    if kept:
                        out[-1] = kept
                        break
                    out.pop()
                tail = out[-1][-1] if out else ""
                while i < n and text[i] in _GAP:
                    i += 1
                last = i
                continue
            after_gap = i == n or text[i] in _GAP
            if state == _WRITE:
                if tail not in _GAP:
                    out.append(" ")
                out.append(f"{_SIGN_OPEN}{word}{_SIGN_CLOSE}" if mark else word)
                tail = word[-1]
            elif tail in _GAP and text[i : i + 1] == " ":
                i += 1  # one of the two spaces around a sign read as a space goes with it
            if tail not in _GAP and not after_gap:
                out.append(" ")  # after a written sign, or where `a<=b` reads `a b`
                tail = " "
            last = i
        elif ch == "<" or (ch == "!" and nxt == "["):
            end = _span_end(text, i)  # copied as it is: step 2 removes it
            if i == body:  # nothing before it on the line: the line's text starts after it
                body = _line_start_end(text, end)
            i = end
        else:
            i += 1
    out.append(text[last:])
    return "".join(out), count


def _write_signs(text: str, *, states: Sequence[int] | int = _WRITE, mark: bool = False) -> str:
    """Step 1b (every sign written), or another reading of the signs (`_signs`)."""
    return _signs(text, states, mark)[0]


def _sign_count(text: str) -> int:
    return _signs(text, _SPACE)[1]


def _readings(signs: int) -> Iterator[tuple[int, ...]]:
    """Every reading of `signs` signs: one of the three states for each (3 ** signs)."""
    return itertools.product(_STATES, repeat=signs)


def _unsigned(text: str) -> str:
    """A cleaned text without anything step 1b writes, wherever it stands (a model's own
    "less than" goes too), spaces collapsed."""
    return " ".join(_WRITTEN.sub(" ", text).split())


def _without_signs(marked: str, states: Sequence[int] | int = _WRITE) -> str | None:
    """A text cleaned with its written signs marked (`mark=True`), without the marks, and with
    the j-th marked sign that is left in it in state j of `states`: `_WRITE` keeps it (all:
    the published text), `_SPACE` takes it out, `_JOINED` takes it out with the spaces around
    it. Spaces collapsed. None if a mark has no partner."""
    kept: list[str] = []
    i = j = 0
    n = len(marked)
    while True:
        start = marked.find(_SIGN_OPEN, i)
        if start == -1:
            kept.append(marked[i:])
            break
        kept.append(marked[i:start])
        end = marked.find(_SIGN_CLOSE, start + 1)
        if end == -1:
            return None
        state = _state(states, j)
        i, j = end + 1, j + 1
        if state == _WRITE:
            kept.append(marked[start + 1 : end])
        elif state == _JOINED:
            while kept:
                before = kept[-1].rstrip(" ")
                if before:
                    kept[-1] = before
                    break
                kept.pop()
            while i < n and marked[i] == " ":
                i += 1
    text = "".join(kept)
    if _SIGN_CLOSE in text or _SIGN_OPEN in text:
        return None
    return " ".join(text.split())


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
    signs: bool = True,
) -> SanitiseResult:
    """Clean one slot. `slot` is the slot name (a Python identifier: it becomes the flag
    location). `model_derived` turns on step 8b. A null or empty slot gives empty text and no
    finding. Never raises on hostile text. Character references are decoded first, so every
    check sees what a reader sees (C1); the checks run on the text before and after cleaning
    (H3), and on a compacted copy for the secret scan (H1). `signs=False` switches step 1b
    off: the slot is handled as before P6-08 (for text that is not prose: test output)."""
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

    seen_clean: set[str] = set()  # readings already checked without a hit

    def checked(candidate: str) -> SanitiseResult | None:
        if candidate in seen_clean:
            return None
        if any(
            _hit(hooks.secret_scan, form)
            for form in (candidate, _light(candidate), _compact(candidate), _word_forms(candidate))
        ):
            return omit(RULE_SECRET, "7")
        if _hit(hooks.flagged_span, candidate):
            return omit(RULE_NO_ECHO, "8")
        if model_derived and _hit(hooks.free_text, candidate):
            return omit(RULE_NO_ECHO, "8b")
        seen_clean.add(candidate)
        return None

    limit = raw_cap if raw_cap is not None else min(4 * cap, MAX_RAW_CHARS)
    work = text[: limit + _GUARD]
    full = _normalise(work)
    if full is None:
        return omit(RULE_STRIP, "residue")
    if full != work:
        findings.append(Finding(slot, RULE_STRIP, "stripped", "1"))
    hit = checked(full)  # scanned in full, guard included, before the cut
    if hit is not None:
        return hit
    normalised = full
    if len(full) > limit:
        findings.append(Finding(slot, RULE_STRIP, "stripped", "raw"))
        normalised = full[:limit]
        space = normalised.rfind(" ")
        if space > limit // 2:
            normalised = normalised[:space]

    # Step 1b writes the signs of a slot only if the text is short enough and holds few enough
    # of them to check every reading, in the text that is cleaned and in the text with its
    # guard, and the caller has not switched it off. Else: as before P6-08.
    written = False
    if signs and len(full) <= MAX_SIGNED_CHARS:
        count = _sign_count(normalised)
        signs_full = count if normalised is full else _sign_count(full)
        written = 0 < count <= MAX_SIGNS and signs_full <= MAX_SIGNS
    if written:  # every reading before cleaning: each sign nothing, a space, or written
        for states in _readings(signs_full):
            hit = checked(_write_signs(full, states=states))
            if hit is not None:
                return hit

    cleaned = _write_signs(normalised) if written else normalised  # step 1b: no finding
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
    hit = checked(cleaned)  # the text that is published
    if hit is None and _WRITTEN.search(cleaned):
        hit = checked(_unsigned(cleaned))  # and without the fixed words, wherever they stand
    if hit is not None:
        return hit
    if written:
        # What was published before P6-08 (no step 1b), held to what it was held to then.
        as_before = _cleaned(normalised)
        marked = _cleaned(_write_signs(normalised, mark=True))
        # Defensive: the marks are private-use characters, which step 1 removed from the input
        # and no step writes, and a marked sign stands between spaces like the unmarked one, so
        # the marked text without its marks is the published text. Were it not, fail closed.
        if as_before is None or marked is None or _without_signs(marked) != cleaned:
            return omit(RULE_STRIP, "residue")  # a reading is not to be had
        if has_residue(as_before):
            return omit(RULE_STRIP, "residue")
        if _verifier_refuses(cap_text(as_before, cap)[0], model_derived):
            return omit(RULE_STRIP, "verifier")
        hit = checked(as_before)
        if hit is not None:
            return hit
        for states in _readings(count):  # every reading after cleaning
            reading = _cleaned(_write_signs(normalised, states=states))
            if reading is None:
                return omit(RULE_STRIP, "residue")
            hit = checked(reading)
            if hit is not None:
                return hit
        # The published text with each sign step 1b wrote in it left, taken out, or taken out
        # with the spaces around it (all left: the published text, checked above).
        for states in _readings(marked.count(_SIGN_OPEN)):
            view = _without_signs(marked, states)
            if view is None:
                return omit(RULE_STRIP, "residue")
            hit = checked(view)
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
