# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The `.md` and `.txt` adapter, and the shared path for `normalise_text` (brief G item 5;
15 L-G26).

Visible: the text, split by the shared segmenter. Hidden: HTML comments, link-reference comment
tricks (`[//]: # (text)` and `[x]: <> (text)`), raw HTML elements run through the HTML rules,
and invisible-character payloads (handled by the builder). Link destinations are not
segmented. No Markdown rendering library. Linear: one pass over lines with `str` methods.
"""

from __future__ import annotations

from sentinel.intake.builder import Builder
from sentinel.intake.htmlx import extract_html, looks_like_html

__all__ = ["add_markdown"]

_REF_DESTINATIONS = ("#", "<>", "<#>", "<//>")


def _reference_comment(line: str) -> str | None:
    """The hidden text of a link-reference definition used as a comment, else None."""
    stripped = line.strip()
    if not stripped.startswith("[") or len(stripped) > 4000:
        return None
    close = stripped.find("]:")
    if close == -1:
        return None
    rest = stripped[close + 2 :].strip()
    for dest in _REF_DESTINATIONS:
        if rest.startswith(dest):
            title = rest[len(dest) :].strip()
            if len(title) >= 2 and title[0] in "(\"'" and title[-1] in ")\"'":
                title = title[1:-1]
            return title
    return None


def add_markdown(
    builder: Builder, text: str, *, kind: str = "visible", location: str = "body"
) -> None:
    """Add `text` (decoded, capped) to `builder`."""
    kept: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        hidden = _reference_comment(line)
        if hidden is None:
            kept.append(line)
        elif hidden.strip():
            builder.add_hidden(location, hidden)
    body = "\n".join(kept)
    if looks_like_html(body):
        result = extract_html(
            body, builder.limits, builder.warn_fn, location=location, md_mode=True
        )
        for loc, hidden_text in result.hidden:
            builder.add_hidden(loc, hidden_text)
        body = result.visible
    builder.add_text(kind, location, body)
