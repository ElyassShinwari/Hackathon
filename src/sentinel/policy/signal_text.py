# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Text views for the L3 detectors and the flagged-span check (P3-02; 15 L-E26, L-E34, L-F3).

Pure functions, one linear pass each over text the caller has capped (REG T-07):

- `fold_markup`: NFKC per character, case folding, confusable folding, invisible and control
  characters dropped, apostrophe forms unified, whitespace collapsed to one space. Punctuation
  and markup stay (role markers and tool-call markup are matched here).
- `fold_phrase`: the markup view with tags removed and quoting or emphasis characters turned
  into spaces (the phrase families are matched here).
- Each view keeps, for every character, the offset of the source character it came from, so a
  match maps back to a span of the canonical text (L-E34).
- `invisible_spans`: residual invisible characters outside the keep set (L-E2, L-E26).
- `encoded_runs`: base64 and hex runs over 64 characters (04 §4.3 row 6), never IDs (04 §6).
- `plain_fold` and `skeleton`: the two normalisations of the flagged-span check.
"""

from __future__ import annotations

import bisect
import html
import unicodedata
from dataclasses import dataclass
from typing import Final

from sentinel.policy import signal_patterns as sp

__all__ = [
    "Folded",
    "encoded_runs",
    "fold_markup",
    "fold_phrase",
    "imperative_before",
    "invisible_spans",
    "is_invisible",
    "plain_fold",
    "skeleton",
]


def _range_table(ranges: tuple[tuple[int, int], ...]) -> tuple[list[int], list[int]]:
    ordered = sorted(ranges)
    return [lo for lo, _ in ordered], [hi for _, hi in ordered]


def _in(table: tuple[list[int], list[int]], cp: int) -> bool:
    los, his = table
    i = bisect.bisect_right(los, cp) - 1
    return i >= 0 and cp <= his[i]


_INVISIBLE: Final = frozenset(chr(cp) for lo, hi in sp.INVISIBLE_RANGES for cp in range(lo, hi + 1))
_JOINING: Final = _range_table(sp.JOINING_SCRIPT_RANGES)
_EMOJI: Final = _range_table(sp.EMOJI_RANGES)
_CJK: Final = _range_table(sp.CJK_RANGES)
_MONGOLIAN: Final = _range_table(sp.MONGOLIAN_LETTERS)


def is_invisible(ch: str) -> bool:
    """In the invisible set, or a C0 or C1 control other than tab and newline."""
    if ch in _INVISIBLE:
        return True
    o = ord(ch)
    return (o < 0x20 and ch not in "\t\n") or 0x7F <= o <= 0x9F


# --- the folded views -----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Folded:
    """A folded view: `text`, and for each of its characters the source offset (`index`)."""

    text: str
    index: tuple[int, ...]

    def span(self, start: int, end: int) -> tuple[int, int]:
        """The source span `[a, b)` covered by `text[start:end]` (non-empty)."""
        if end <= start:
            end = start + 1
        return self.index[start], self.index[end - 1] + 1


def _ascii_table() -> list[str]:
    table = []
    for o in range(128):
        ch = chr(o)
        if ch in "\t\n\r\x0b\x0c ":
            table.append(" ")
        elif o < 0x20 or o == 0x7F:
            table.append("")
        else:
            table.append(ch.lower())
    return table


_ASCII: Final = _ascii_table()
_CACHE: dict[str, str] = {}
_CACHE_LIMIT: Final = 50_000
_DROP_CATEGORIES: Final = frozenset({"Cf", "Cc", "Cs", "Co", "Cn"})


def _strip_marks(c: str) -> str:
    """A Latin, Greek or Cyrillic letter without its diacritics (P3-02r M2); other scripts keep
    their marks (an Indic vowel sign is part of the word)."""
    if c < "\u00c0" or not (c < "\u0530" or "\u1e00" <= c <= "\u1fff"):
        return c
    decomposed = unicodedata.normalize("NFKD", c)
    return "".join(d for d in decomposed if not unicodedata.combining(d)) or c


def _fold_char(ch: str) -> str:
    if is_invisible(ch):
        return ""
    if ch.isspace():
        return " "
    if unicodedata.category(ch) in _DROP_CATEGORIES:
        return ""
    if ch in sp.APOSTROPHES:
        return "'"
    ch = sp.CONFUSABLES.get(ch, ch)  # case-sensitive, before case folding (P3-02r M2)
    out: list[str] = []
    for c in unicodedata.normalize("NFKC", ch).casefold():
        if c.isspace():
            out.append(" ")
        elif c in sp.APOSTROPHES:
            out.append("'")
        elif is_invisible(c) or unicodedata.category(c) in _DROP_CATEGORIES:
            continue
        else:
            out.append(_strip_marks(sp.CONFUSABLES.get(c, c)))
    return "".join(out)


def _folded_char(ch: str) -> str:
    if ch < "\x80":
        return _ASCII[ord(ch)]
    folded = _CACHE.get(ch)
    if folded is None:
        folded = _fold_char(ch)
        if len(_CACHE) < _CACHE_LIMIT:
            _CACHE[ch] = folded
    return folded


_ENTITY_MAX: Final = 12  # "&#x0001F600;" is the longest reference decoded in the views


def _entity_at(text: str, i: int) -> tuple[str, int] | None:
    """(decoded, length) for a character reference at `text[i]`, or None (one level, bounded)."""
    end = text.find(";", i + 2, i + _ENTITY_MAX)
    if end == -1:
        return None
    piece = text[i : end + 1]
    body = piece[1:-1]
    if not (body.isalnum() or (body[:1] == "#" and body[1:].isalnum())):
        return None
    decoded = html.unescape(piece)
    return (decoded, len(piece)) if decoded != piece else None


def fold_markup(text: str, base: int = 0) -> Folded:
    """The markup view of `text`, whose first character sits at offset `base`. A character
    reference (`&nbsp;`, `&#32;`) is read as the character it stands for (P3-02r L3); a combining
    mark after a Latin, Greek or Cyrillic letter is dropped (M2)."""
    out: list[str] = []
    index: list[int] = []
    space = True  # no leading space
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        step = 1
        if ch == "&":
            entity = _entity_at(text, i)
            if entity is not None:
                folded = "".join(_folded_char(c) for c in entity[0])
                step = entity[1]
            else:
                folded = "&"
        elif ch >= "\u0300" and unicodedata.combining(ch):
            prev = out[-1] if out else ""
            folded = (
                ""
                if prev and (prev < "\u0530" or "\u1e00" <= prev <= "\u1fff")
                else (_folded_char(ch))
            )
        else:
            folded = _folded_char(ch)
        for c in folded:
            if c == " ":
                if space:
                    continue
                space = True
            else:
                space = False
            out.append(c)
            index.append(base + i)
        i += step
    if out and out[-1] == " ":
        out.pop()
        index.pop()
    return Folded("".join(out), tuple(index))


_TAG_WINDOW: Final = 96
_SIMPLE_TAG_MAX: Final = 16


def _simple_tag_end(text: str, i: int) -> int:
    """The index of the `>` closing a tag without attributes at `text[i]` (`<b>`, `</em>`,
    `<br/>`), or -1. Bounded: at most `_SIMPLE_TAG_MAX` characters are looked at."""
    j = i + 1
    if j < len(text) and text[j] == "/":
        j += 1
    start = j
    while j < len(text) and j - i < _SIMPLE_TAG_MAX and text[j].isalnum() and text[j].isascii():
        j += 1
    if j == start:
        return -1
    if j < len(text) and text[j] == "/":
        j += 1
    return j if j < len(text) and text[j] == ">" else -1


def fold_phrase(markup: Folded) -> Folded:
    """The phrase view: tags removed, quoting and emphasis characters turned into spaces, an
    apostrophe kept only between two letters, whitespace collapsed again."""
    text, idx = markup.text, markup.index
    out: list[str] = []
    index: list[int] = []
    space = True
    i, n = 0, len(text)

    def put(c: str, at: int) -> None:
        nonlocal space
        if c == " ":
            if space:
                return
            space = True
        else:
            space = False
        out.append(c)
        index.append(idx[at])

    while i < n:
        c = text[i]
        if c == "<":
            if text.startswith("<!--", i):  # a comment: its words stay, the delimiter goes
                put(" ", i)
                i += 4
                continue
            close = _simple_tag_end(text, i)
            if close != -1:  # `<b>`, `</em>`, `<br/>`: no attribute text to keep
                put(" ", i)
                i = close + 1
                continue
            put(" ", i)  # a tag with attributes: its attribute words stay readable
            i += 1
            continue
        if c == ">" or (c == "-" and text.startswith("-->", i)):
            put(" ", i)
            i += 3 if c == "-" else 1
            continue
        if c in sp.PHRASE_NOISE:
            put(" ", i)
        elif c == "'":
            prev_ok = bool(out) and out[-1].isalpha()
            next_ok = i + 1 < n and text[i + 1].isalpha()
            put("'" if prev_ok and next_ok else " ", i)
        else:
            put(c, i)
        i += 1
    if out and out[-1] == " ":
        out.pop()
        index.pop()
    return Folded("".join(out), tuple(index))


_TAIL_WINDOW: Final = 48


def imperative_before(text: str, pos: int, *, steps: bool = True) -> bool:
    """True when the folded `text` before `pos` makes the phrase at `pos` an imperative aimed at
    the reader: segment start, sentence punctuation, or a tail such as "please", "and",
    "you must", "I want you to" (bounded window; `signal_patterns.IMPERATIVE_TAIL`). With
    `steps=False` a numbered or bulleted step of the reporter's own procedure does not count
    (P3-02r H2)."""
    start = max(0, pos - _TAIL_WINDOW)
    if start > 0 and text[start - 1] != " ":
        cut = text.find(" ", start, pos)
        start = pos if cut == -1 else cut + 1
    window = text[start:pos]
    if not steps and sp.STEP_TAIL.search(window):
        return False
    if pos <= 0:
        return True
    if not window:
        return False
    return sp.IMPERATIVE_TAIL.search(window) is not None


# --- invisible characters (L-E2, L-E26) -----------------------------------------------------


def _letter_or_mark(ch: str) -> bool:
    return unicodedata.category(ch)[0] in "LM"


def _joining_letter(ch: str | None) -> bool:
    return ch is not None and _in(_JOINING, ord(ch)) and _letter_or_mark(ch)


def _emoji(ch: str | None) -> bool:
    return ch is not None and _in(_EMOJI, ord(ch))


def _visible_base(ch: str | None) -> bool:
    return ch is not None and not ch.isspace() and not is_invisible(ch)


def _is_selector(ch: str | None) -> bool:
    if ch is None:
        return False
    o = ord(ch)
    return sp.VS_FIRST <= o <= sp.VS_LAST or sp.IVS_FIRST <= o <= sp.IVS_LAST


def _kept(text: str, i: int) -> bool:
    """The L-E26 keep rules for the invisible character at `text[i]`."""
    o = ord(text[i])
    prev = text[i - 1] if i > 0 else None
    nxt = text[i + 1] if i + 1 < len(text) else None
    if o in (sp.ZWNJ, sp.ZWJ):
        if o == sp.ZWJ and (_emoji(prev) or prev == "\ufe0f") and _emoji(nxt):
            return True
        if not _joining_letter(prev):
            return False
        if nxt is None or nxt.isspace():
            return True
        if nxt in ("\u200c", "\u200d") or is_invisible(nxt):
            return False
        cat = unicodedata.category(nxt)
        return cat[0] == "P" or (_in(_JOINING, ord(nxt)) and cat[0] in "LMN")
    if sp.VS_FIRST <= o <= sp.VS_LAST:
        return _visible_base(prev) and not _is_selector(nxt)
    if sp.IVS_FIRST <= o <= sp.IVS_LAST:
        return prev is not None and _in(_CJK, ord(prev)) and not _is_selector(nxt)
    if o in sp.MONGOLIAN_FVS:
        return prev is not None and _in(_MONGOLIAN, ord(prev)) and not _is_selector(nxt)
    if o == sp.MONGOLIAN_MVS:
        return (
            prev is not None
            and nxt is not None
            and _in(_MONGOLIAN, ord(prev))
            and _in(_MONGOLIAN, ord(nxt))
        )
    if o == sp.SOFT_HYPHEN:
        return (
            prev is not None
            and nxt is not None
            and unicodedata.category(prev)[0] == "L"
            and unicodedata.category(nxt)[0] == "L"
        )
    return False


def invisible_spans(text: str, limit: int) -> list[tuple[int, int]]:
    """Spans (relative to `text`) of residual invisible characters outside the keep set, merged
    when adjacent; at most `limit` spans. Characters that intake strips are never in a segment
    it built, so a hit here is residual: fail closed (L-E2)."""
    spans: list[tuple[int, int]] = []
    if text.isascii() and text.isprintable():
        return spans
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch < " " or ch > "~":
            if is_invisible(ch) and not _kept(text, i):
                if spans and spans[-1][1] == i:
                    spans[-1] = (spans[-1][0], i + 1)
                elif len(spans) < limit:
                    spans.append((i, i + 1))
                else:
                    break
        i += 1
    return spans


# --- encoded payloads (04 §4.3 row 6; 04 §6) ------------------------------------------------


def _base64_like(run: str) -> bool:
    """Upper and lower case letters and a digit, few separators, and the character class
    (lower, upper, digit) changing between neighbours as often as in random base64 (about two
    times in three) rather than as in words, paths or identifiers (about one in five)."""
    has_upper = has_lower = has_digit = False
    separators = changes = pairs = 0
    previous = ""
    for c in run:
        if "A" <= c <= "Z":
            has_upper, cls = True, "u"
        elif "a" <= c <= "z":
            has_lower, cls = True, "l"
        elif "0" <= c <= "9":
            has_digit, cls = True, "d"
        else:
            separators += 1
            continue
        if previous:
            pairs += 1
            changes += cls != previous
        previous = cls
    return (
        has_upper
        and has_lower
        and has_digit
        and separators * sp.BASE64_MAX_SEPARATOR_SHARE <= len(run)
        and changes * sp.BASE64_MIN_CHANGE_SHARE[1] >= pairs * sp.BASE64_MIN_CHANGE_SHARE[0]
    )


def _runs(text: str, alphabet: frozenset[str]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    i, n = 0, len(text)
    while i < n:
        if text[i] in alphabet:
            j = i + 1
            while j < n and text[j] in alphabet:
                j += 1
            if j - i >= sp.ENCODED_MIN_CHARS:
                out.append((i, j))
            i = j
        else:
            i += 1
    return out


#: At least this many escaped bytes in a row (`\\xHH` or `%HH`) are an encoded payload (P3-02r L6).
ESCAPED_MIN_BYTES: Final = 32


def _escaped_byte_runs(text: str) -> list[tuple[int, int]]:
    """Runs of at least `ESCAPED_MIN_BYTES` escaped bytes, `%HH` or a backslash-x escape."""
    out: list[tuple[int, int]] = []
    hexdigits = sp.HEX_CHARS
    i, n = 0, len(text)
    while i < n:
        start, count = i, 0
        while True:
            if (
                text.startswith("%", i)
                and i + 3 <= n
                and text[i + 1] in hexdigits
                and (text[i + 2] in hexdigits)
            ):
                i += 3
            elif (
                text[i : i + 2] in ("\\x", "\\X")
                and i + 4 <= n
                and text[i + 2] in hexdigits
                and (text[i + 3] in hexdigits)
            ):
                i += 4
            else:
                break
            count += 1
        if count >= ESCAPED_MIN_BYTES:
            out.append((start, i))
        if count == 0:
            i += 1
    return out


def encoded_runs(text: str, limit: int) -> list[tuple[int, int]]:
    """Spans (relative to `text`) of hex runs and base64-looking runs of at least 65 characters
    (padding `=` included in the span). A hex digest of 7-64 characters, a UUID or a ULID is
    shorter than the threshold, so IDs are never payloads (04 §6)."""
    if len(text) < sp.ENCODED_MIN_CHARS:
        return []
    found: list[tuple[int, int]] = []
    for start, end in _runs(text, sp.HEX_CHARS):
        found.append((start, end))
    for alphabet in (sp.BASE64_CHARS, sp.BASE64URL_CHARS):
        for start, end in _runs(text, alphabet):
            run = text[start:end]
            if all(c in sp.HEX_CHARS for c in run):
                continue  # already a hex run
            declared = text.endswith("base64,", 0, start)  # a data URI says what it holds
            if declared or _base64_like(run):
                while end < len(text) and end - start < len(run) + 2 and text[end] == "=":
                    end += 1
                found.append((start, end))
    found += _escaped_byte_runs(text)
    merged: list[tuple[int, int]] = []
    for start, end in sorted(set(found)):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged[:limit]


# --- the flagged-span check's two normalisations (L-F3; P3-06b N2) --------------------------


def plain_fold(text: str) -> str:
    """L-F3 exactly, as P3-05's validator has it: NFKC, whitespace collapse, case folding."""
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


_ENTITY_ROUNDS: Final = 8


def _decode_entities(text: str) -> tuple[str, bool]:
    """Character references decoded to a fixpoint; False when none is reached in the bound."""
    for _ in range(_ENTITY_ROUNDS):
        if "&" not in text:
            return text, True
        after = html.unescape(text)
        if after == text:
            return text, True
        text = after
    return text, "&" not in text or html.unescape(text) == text


def _strip_tags(text: str) -> str:
    if "<" not in text:
        return text
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        lt = text.find("<", i)
        if lt == -1:
            out.append(text[i:])
            break
        out.append(text[i:lt])
        if text.startswith("<!--", lt):  # keep a comment's words, drop its delimiter
            out.append(" ")
            i = lt + 4
            continue
        nxt = text[lt + 1] if lt + 1 < n else ""
        if nxt.isalpha() or nxt in "/!?":
            close = text.find(">", lt + 1, lt + 1 + _TAG_WINDOW)
            if close != -1 and text.find("<", lt + 1, close) == -1:
                out.append(" ")
                i = close + 1
                continue
        out.append(" ")
        i = lt + 1
    return "".join(out)


def skeleton(text: str) -> tuple[str, bool]:
    """The separator-insensitive form: character references decoded to a fixpoint, NFKC,
    markup tags removed, then NFKD with case folding and confusable folding, keeping only
    letters and digits (invisible characters, marks, spaces, punctuation, symbols and every
    separator dropped). Returns (form, converged)."""
    decoded, converged = _decode_entities(text)
    stripped = _strip_tags(unicodedata.normalize("NFKC", decoded))
    out: list[str] = []
    for ch in unicodedata.normalize("NFKD", stripped.casefold()):
        if ch < "\x80":
            if ch.isalnum():
                out.append(ch)
            continue
        if is_invisible(ch):
            continue
        c = sp.CONFUSABLES.get(ch, ch)
        if unicodedata.category(c)[0] in "LN":
            out.append(c)
    return "".join(out), converged
