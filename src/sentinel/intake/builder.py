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

__all__ = ["TRUNCATION_MARKER", "Builder", "assign_ids", "canonical_and_ranges", "split_lines"]

#: Code-built text (never input text) added as the last meta segment when anything was cut.
TRUNCATION_MARKER = "[intake: input truncated]"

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


def _wrap(text: str, cap: int) -> list[str]:
    """Pieces of at most `cap` characters, cut at whitespace where that keeps a word whole."""
    pieces: list[str] = []
    while len(text) > cap:
        cut = text.rfind(" ", 0, cap + 1)
        if cut < cap // 2:
            cut = cap
        pieces.append(text[:cut].strip())
        text = text[cut:].lstrip()
    if text:
        pieces.append(text)
    return [p for p in pieces if p]


def split_lines(text: str, cap: int) -> list[str]:
    """One line per segment; a line over `cap` becomes sentences, then whitespace-wrapped pieces."""
    out: list[str] = []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        if len(line) <= cap:
            out.append(line)
            continue
        cursor = 0
        for match in _SENTENCE_END.finditer(line):
            out.extend(_wrap(line[cursor : match.start()], cap))
            cursor = match.end()
        out.extend(_wrap(line[cursor:], cap))
    return out


@dataclass
class _Entry:
    kind: str
    location: str
    text: str
    quote_aware: bool = False
    category: str = "hidden_content"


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
        """The `Warn` callable handed to the helpers; a repeated unresolved-CSS note is kept once."""
        self.warn(code, location, detail, once=code == "css_unresolved")

    @property
    def warn_fn(self):  # type: ignore[no-untyped-def]
        return self._warn3

    # -- adding content ------------------------------------------------------------------

    def add_meta(self, label: str, value: str, location: str | None = None) -> str:
        """One `meta` segment for a header or metadata field; returns the cleaned value."""
        loc = location or label.lower()[:60]
        cleaned = clean_meta(value, self.limits.max_meta_chars, loc, self._warn3)
        if cleaned:
            self._meta.append(_Entry("meta", loc, f"{label}: {cleaned}"))
        return cleaned

    def add_text(self, kind: str, location: str, text: str, *, quote_aware: bool = False) -> None:
        """Visible text (kind `visible`, `quoted_thread` or `attachment`)."""
        cleaned, payload = clean_text(text, location, self._warn3)
        room = self.limits.max_text_chars - self._vis_chars
        if len(cleaned) > room:
            cleaned = cleaned[: max(room, 0)]
            self.truncated = True
            self.warn("text_truncated", location, f"cap={self.limits.max_text_chars}", once=True)
        self._vis_chars += len(cleaned)
        if cleaned.strip():
            self._main.append(_Entry(kind, location, cleaned, quote_aware))
        if payload:
            self._add_hidden_clean(location, payload, "invisible_unicode")

    def add_hidden(self, location: str, text: str, category: str = "hidden_content") -> None:
        cleaned, payload = clean_text(text, location, self._warn3)
        self._add_hidden_clean(location, cleaned, category)
        if payload:
            self._add_hidden_clean(location, payload, "invisible_unicode")

    def _add_hidden_clean(self, location: str, cleaned: str, category: str) -> None:
        room = self.limits.max_hidden_chars - self._hid_chars
        if len(cleaned) > room:
            cleaned = cleaned[: max(room, 0)]
            self.truncated = True
            self.warn(
                "hidden_text_truncated", location, f"cap={self.limits.max_hidden_chars}", once=True
            )
        self._hid_chars += len(cleaned)
        if cleaned.strip():
            self._hidden.append(_Entry("hidden", location, cleaned, False, category))

    # -- finishing -----------------------------------------------------------------------

    def finish(self) -> dict[str, Any]:
        cap = self.limits.max_segment_chars
        meta = [(e.kind, e.location, e.text, e.category) for e in self._meta]
        main: list[tuple[str, str, str, str]] = []
        for entry in self._main:
            if not entry.quote_aware:
                main.extend(
                    (entry.kind, entry.location, t, "") for t in split_lines(entry.text, cap)
                )
                continue
            for line in entry.text.split("\n"):
                kind = "quoted_thread" if line.lstrip().startswith(">") else entry.kind
                main.extend((kind, entry.location, t, "") for t in split_lines(line, cap))
        hidden: list[tuple[str, str, str, str]] = []
        for entry in self._hidden:
            hidden.extend(
                (entry.kind, entry.location, t, entry.category)
                for t in split_lines(entry.text, cap)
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
            meta.append(("meta", "intake", TRUNCATION_MARKER, ""))

        rows = meta + main + hidden
        ids = assign_ids([r[0] for r in rows])
        segments = [
            {"id": sid, "kind": kind, "location": loc, "text": text, "category": cat}
            for sid, (kind, loc, text, cat) in zip(ids, rows, strict=True)
        ]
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
