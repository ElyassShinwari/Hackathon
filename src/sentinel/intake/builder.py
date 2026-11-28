# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The shared segmenter and the canonical-text builder (brief G item 4; 15 L-G12, L-G33).

Adapters add blocks; `finish()` produces the segments in the fixed order: `meta` first, then
the body in document order (quoted-thread and attachment segments where they were added), then
the hidden segments in order of occurrence. The canonical normalised text is the segment texts
joined by one newline in that same order, so every segment range indexes it. IDs and ranges
are a pure function of the input.

Linear-time: one pass over capped text; a long line is split at sentence ends with a
fixed-lookbehind pattern (no nested quantifiers) and then wrapped at whitespace.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from sentinel.intake.limits import IntakeLimits
from sentinel.intake.textclean import clean_meta, clean_text
from sentinel.policy.redactor import close_private_key_blocks

__all__ = ["TRUNCATION_MARKER", "Builder", "assign_ids", "canonical_and_ranges", "split_lines"]

#: Code-built text (never input text) added as the last meta segment when anything was cut.
TRUNCATION_MARKER = "[intake: input truncated]"
#: Header and metadata segments kept (a hostile header block cannot crowd out the body).
MAX_META = 16
#: Unresolved-hiding facts are kept once per location (L-G10).
_ONCE_CODES = frozenset(
    {"css_unresolved", "html_unresolved", "svg_unresolved", "md_unresolved", "pdf_unresolved"}
)

# `(?<=[.!?])\s+`: a one-character lookbehind then one whitespace run; no backtracking blow-up.
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def assign_ids(kinds: list[str]) -> list[str]:
    """`s1, s2, ...` for every kind but hidden, `h1, h2, ...` for hidden (two counters)."""
    s = h = 0
    ids: list[str] = []
    for kind in kinds:
        if kind == "hidden":
            h += 1
            ids.append(f"h{h}")
        else:
            s += 1
            ids.append(f"s{s}")
    return ids


def canonical_and_ranges(texts: list[str]) -> tuple[str, list[tuple[int, int]]]:
    """The canonical normalised text (segment texts joined by one newline) and each range."""
    ranges: list[tuple[int, int]] = []
    pos = 0
    for text in texts:
        ranges.append((pos, pos + len(text)))
        pos += len(text) + 1
    return "\n".join(texts), ranges


_TOKEN_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-")
#: A hard cut (no whitespace, a token run longer than the cap) overlaps the next piece by this
#: many characters, so a secret token of up to this length lies whole in one piece and is
#: masked by the redactor that runs on each segment (R2-09 spirit; M7 of the P3-01 review).
_OVERLAP = 128


def _stripped_at(text: str, base: int) -> tuple[str, int]:
    """`text.strip()` and the offset of its first character (`base` is `text`'s offset)."""
    stripped = text.lstrip()
    return stripped.rstrip(), base + len(text) - len(stripped)


def _wrap(text: str, cap: int, base: int = 0) -> list[tuple[str, int]]:
    """Pieces of at most `cap` characters, cut at whitespace where that keeps a word whole,
    otherwise before a token run, otherwise (hard cut) with an overlap; each with its offset."""
    pieces: list[tuple[str, int]] = []
    while len(text) > cap:
        cut = text.rfind(" ", 0, cap + 1)
        if cut < cap // 2:
            cut = cap
            while cut > cap // 2 and text[cut - 1] in _TOKEN_CHARS and text[cut] in _TOKEN_CHARS:
                cut -= 1
            hard = cut <= cap // 2
            if hard:
                cut = cap
            pieces.append(_stripped_at(text[:cut], base))
            step = max(cut - min(_OVERLAP, cap // 4), 1) if hard else cut
        else:
            pieces.append(_stripped_at(text[:cut], base))
            step = cut
        rest = text[step:]
        text = rest.lstrip()
        base += step + len(rest) - len(text)
    if text:
        pieces.append((text, base))
    return [(p, at) for p, at in pieces if p]


def split_pieces(text: str, cap: int) -> list[tuple[str, int]]:
    """`split_lines` with the offset of each piece's first character in `text` (L6)."""
    out: list[tuple[str, int]] = []
    pos = 0
    for raw in text.split("\n"):
        line, base = _stripped_at(raw, pos)
        pos += len(raw) + 1
        if not line:
            continue
        if len(line) <= cap:
            out.append((line, base))
            continue
        cursor = 0
        for match in _SENTENCE_END.finditer(line):
            out.extend(_wrap(line[cursor : match.start()], cap, base + cursor))
            cursor = match.end()
        out.extend(_wrap(line[cursor:], cap, base + cursor))
    return out


def split_lines(text: str, cap: int) -> list[str]:
    """One line per segment; a line over `cap` becomes sentences, then whitespace-wrapped pieces."""
    return [piece for piece, _ in split_pieces(text, cap)]


@dataclass
class _Entry:
    kind: str
    location: str
    text: str
    quote_aware: bool = False
    category: str = "hidden_content"
    #: Offsets into `text` where invisible characters were stripped, and the warning to extend
    #: with their canonical-text offsets (L6; P3-02 maps them with the segment ranges).
    strips: list[int] = field(default_factory=list)
    warning: dict[str, str] | None = None


def _pieces(text: str, cap: int, base: int = 0) -> list[tuple[str, int]]:
    """`split_lines` pieces with the offset of each in `text` (plus `base`), from the splitter
    itself, so a short piece that also occurs earlier is never mapped to the wrong place."""
    return [(piece, base + at) for piece, at in split_pieces(text, cap)]


def _shift_positions(before: str, after: str, positions: list[int]) -> list[int]:
    """Map offsets in `before` to `after` when one region changed (a private-key block was
    closed): offsets before it keep their place, offsets after it shift, offsets inside it go to
    its start."""
    prefix = 0
    limit = min(len(before), len(after))
    while prefix < limit and before[prefix] == after[prefix]:
        prefix += 1
    suffix = 0
    while (
        suffix < limit - prefix
        and before[len(before) - 1 - suffix] == after[len(after) - 1 - suffix]
    ):
        suffix += 1
    delta = len(after) - len(before)
    return [
        pos if pos <= prefix else pos + delta if pos >= len(before) - suffix else prefix
        for pos in positions
    ]


@dataclass
class Builder:
    limits: IntakeLimits
    warnings: list[dict[str, str]] = field(default_factory=list)
    claimed_sender: str | None = None
    subject: str | None = None
    attachments: list[dict[str, Any]] = field(default_factory=list)
    truncated: bool = False
    _meta: list[_Entry] = field(default_factory=list)
    _main: list[_Entry] = field(default_factory=list)
    _hidden: list[_Entry] = field(default_factory=list)
    _seen: set[tuple[str, str]] = field(default_factory=set)
    _vis_chars: int = 0
    _hid_chars: int = 0
    _dropped_warnings: bool = False

    # -- warnings ------------------------------------------------------------------------

    def warn(
        self, code: str, location: str = "body", detail: str = "", *, once: bool = False
    ) -> None:
        key = (code, location[:64])
        if once:
            if key in self._seen:
                return
            self._seen.add(key)
        if len(self.warnings) >= self.limits.max_warnings:
            if not self._dropped_warnings:
                self._dropped_warnings = True
                self.warnings.append(
                    {"code": "warnings_truncated", "location": "body", "detail": ""}
                )
            return
        self.warnings.append(
            {"code": code, "location": location[:64] or "body", "detail": detail[:500]}
        )

    def _warn3(self, code: str, location: str, detail: str) -> None:
        """The `Warn` callable handed to the helpers; a repeated unresolved note is kept once."""
        self.warn(code, location, detail, once=code in _ONCE_CODES)

    @property
    def warn_fn(self):  # type: ignore[no-untyped-def]
        return self._warn3

    # -- adding content ------------------------------------------------------------------

    def add_meta(self, label: str, value: str, location: str | None = None) -> str:
        """One `meta` segment for a header or metadata field; returns the cleaned value. At
        most `MAX_META` meta segments are kept (the rest is `meta_truncated`)."""
        loc = location or label.lower()[:60]
        cleaned, payload = clean_meta(value, self.limits.max_meta_chars, loc, self._warn3)
        cleaned = close_private_key_blocks(cleaned)
        if payload:
            self._add_hidden_clean(loc, payload, "invisible_unicode")
        if cleaned:
            if len(self._meta) >= MAX_META:
                self.truncated = True
                self.warn("meta_truncated", loc, f"cap={MAX_META}", once=True)
            else:
                self._meta.append(_Entry("meta", loc, f"{label}: {cleaned}"))
        return cleaned

    def _clean(self, text: str, location: str) -> tuple[str, str, list[int], dict[str, str] | None]:
        strips: list[int] = []
        before = len(self.warnings)
        cleaned, payload = clean_text(text, location, self._warn3, strips)
        warning = None
        if strips and len(self.warnings) > before:
            warning = next(
                (w for w in self.warnings[before:] if w["code"] == "invisible_chars_stripped"),
                None,
            )
        closed = close_private_key_blocks(cleaned)  # before any cut (R2-09)
        if closed != cleaned and strips:
            strips = _shift_positions(cleaned, closed, strips)
        return closed, payload, strips, warning

    def add_text(self, kind: str, location: str, text: str, *, quote_aware: bool = False) -> None:
        """Visible text (kind `visible`, `quoted_thread` or `attachment`)."""
        cleaned, payload, strips, warning = self._clean(text, location)
        room = self.limits.max_text_chars - self._vis_chars
        if len(cleaned) > room:
            cleaned = cleaned[: max(room, 0)]
            self.truncated = True
            self.warn("text_truncated", location, f"cap={self.limits.max_text_chars}", once=True)
        self._vis_chars += len(cleaned)
        if cleaned.strip():
            self._main.append(_Entry(kind, location, cleaned, quote_aware, "", strips, warning))
        if payload:
            self._add_hidden_clean(location, payload, "invisible_unicode")

    def add_hidden(self, location: str, text: str, category: str = "hidden_content") -> None:
        cleaned, payload, strips, warning = self._clean(text, location)
        self._add_hidden_clean(location, cleaned, category, strips, warning)
        if payload:
            self._add_hidden_clean(location, payload, "invisible_unicode")

    def _add_hidden_clean(
        self,
        location: str,
        cleaned: str,
        category: str,
        strips: list[int] | None = None,
        warning: dict[str, str] | None = None,
    ) -> None:
        room = self.limits.max_hidden_chars - self._hid_chars
        if len(cleaned) > room:
            cleaned = cleaned[: max(room, 0)]
            self.truncated = True
            self.warn(
                "hidden_text_truncated", location, f"cap={self.limits.max_hidden_chars}", once=True
            )
        self._hid_chars += len(cleaned)
        if cleaned.strip():
            self._hidden.append(
                _Entry("hidden", location, cleaned, False, category, strips or [], warning)
            )

    # -- finishing -----------------------------------------------------------------------

    def _map_strips(self, rows: list[Any]) -> None:
        """L6: put the stripped-character positions into their warning as canonical offsets."""
        _, ranges = canonical_and_ranges([r[2] for r in rows])
        pieces: dict[int, list[tuple[int, int, int]]] = {}
        for row, (start, _end) in zip(rows, ranges, strict=True):
            entry, at = row[4], row[5]
            if entry is None or not entry.strips or entry.warning is None:
                continue
            pieces.setdefault(id(entry), []).append((at, len(row[2]), start))
        found: dict[int, list[int]] = {}
        for row in rows:
            entry = row[4]
            if entry is None or id(entry) not in pieces or id(entry) in found:
                continue
            spans = pieces[id(entry)]
            mapped: list[int] = []
            for pos in entry.strips:
                # The piece holding the position; one dropped with the whitespace between
                # pieces (or a cut tail) goes to the next piece's start, else the last end.
                target = next((s for s in spans if pos <= s[0] + s[1]), None)
                if target is None:
                    mapped.append(spans[-1][2] + spans[-1][1])
                else:
                    at, _length, start = target
                    mapped.append(start + max(pos - at, 0))
            found[id(entry)] = mapped
        seen: set[int] = set()
        for row in rows:
            entry = row[4]
            if entry is None or id(entry) in seen or entry.warning is None:
                continue
            seen.add(id(entry))
            offsets = sorted(set(found.get(id(entry), [])))[:12]
            if offsets:
                entry.warning["detail"] = (
                    entry.warning["detail"] + " at=" + ",".join(map(str, offsets))
                )[:500]

    def finish(self) -> dict[str, Any]:
        cap = self.limits.max_segment_chars
        Row = tuple[str, str, str, str, "_Entry | None", int]  # noqa: N806
        meta: list[Row] = [(e.kind, e.location, e.text, e.category, None, 0) for e in self._meta]
        main: list[Row] = []
        for entry in self._main:
            if not entry.quote_aware:
                main.extend(
                    (entry.kind, entry.location, t, "", entry, at)
                    for t, at in _pieces(entry.text, cap)
                )
                continue
            line_at = 0
            for line in entry.text.split("\n"):
                kind = "quoted_thread" if line.lstrip().startswith(">") else entry.kind
                main.extend(
                    (kind, entry.location, t, "", entry, at)
                    for t, at in _pieces(line, cap, line_at)
                )
                line_at += len(line) + 1
        hidden: list[Row] = []
        for entry in self._hidden:
            hidden.extend(
                (entry.kind, entry.location, t, entry.category, entry, at)
                for t, at in _pieces(entry.text, cap)
            )

        limit = self.limits.max_segments
        if len(meta) + len(main) > limit:
            self.truncated = True
            tail = limit // 8
            room = max(limit - len(meta), 1)
            head = max(room - tail, 1)
            self.warn(
                "segments_truncated",
                "body",
                f"kept={head}+{tail} of {len(main)}",
                once=True,
            )
            main = main[:head] + (main[-tail:] if tail else [])
        if len(hidden) > self.limits.max_hidden_segments:
            self.truncated = True
            hidden = hidden[: self.limits.max_hidden_segments]
            self.warn("hidden_segments_truncated", "body", once=True)
        if self.truncated:
            meta.append(("meta", "intake", TRUNCATION_MARKER, "", None, 0))

        rows = meta + main + hidden
        ids = assign_ids([r[0] for r in rows])
        segments = [
            {"id": sid, "kind": kind, "location": loc, "text": text, "category": cat}
            for sid, (kind, loc, text, cat, _e, _a) in zip(ids, rows, strict=True)
        ]
        self._map_strips(rows)
        if not segments:
            self.warn("empty_text", "body", once=True)
        return {
            "segments": segments,
            "warnings": self.warnings,
            "claimed_sender": self.claimed_sender,
            "subject": self.subject,
            "attachments": self.attachments,
            "truncated": self.truncated,
        }
