# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The `.md` and `.txt` adapter, and the shared path for `normalise_text` (brief G item 5;
15 L-G26).

Visible: the text, split by the shared segmenter. Hidden: HTML comments, the title of any
link-reference definition (`[label]: destination "title"`, also after `>` quote markers and with
the title on the next line: such a line is never rendered), raw HTML elements run through the
HTML rules, and invisible-character payloads (handled by the builder). Link destinations are not
segmented. Fenced code blocks and inline code spans are literal text in every viewer, so they
are cut out before the HTML rules run and put back as visible text. No Markdown rendering
library. Linear: one pass over lines with `str` methods.
"""

from __future__ import annotations

import re

from sentinel.intake.builder import Builder
from sentinel.intake.htmlx import extract_html, looks_like_html

__all__ = ["add_markdown"]

_PLACEHOLDER = re.compile("([0-9]{1,6})")
_MAX_CODE_PIECES = 5000
_CLOSERS = {'"': '"', "'": "'", "(": ")"}


def _strip_quote_markers(line: str) -> str:
    return line.lstrip(" \t>")


def _definition(line: str, next_line: str | None) -> tuple[bool, str | None, bool]:
    """(is_definition, title, title_on_next_line)."""
    text = _strip_quote_markers(line)
    if not text.startswith("[") or len(text) > 4000:
        return False, None, False
    close = text.find("]:")
    if close <= 1:
        return False, None, False
    rest = text[close + 2 :].strip()
    if not rest:
        return False, None, False
    if rest.startswith("<"):
        end = rest.find(">")
        if end == -1:
            return False, None, False
        rest = rest[end + 1 :].strip()
    else:
        parts = rest.split(None, 1)
        rest = parts[1].strip() if len(parts) == 2 else ""
    if not rest:
        following = _strip_quote_markers(next_line or "").strip()
        if (
            len(following) >= 2
            and following[0] in _CLOSERS
            and following[-1] == _CLOSERS[following[0]]
        ):
            return True, following[1:-1], True
        return True, None, False
    if len(rest) >= 2 and rest[0] in _CLOSERS and rest[-1] == _CLOSERS[rest[0]]:
        return True, rest[1:-1], False
    return False, None, False


def _stash(piece: str, store: list[str]) -> str:
    """A placeholder for `piece`, or the piece itself once the store is full."""
    if len(store) >= _MAX_CODE_PIECES:
        return piece
    store.append(piece)
    return f"{len(store) - 1}"


def _mask_inline(line: str, store: list[str]) -> str:
    """Replace inline code spans by placeholders (linear; bounded work per line)."""
    if "`" not in line:
        return line
    out: list[str] = []
    i = 0
    n = len(line)
    attempts = 0
    while i < n:
        if line[i] != "`":
            nxt = line.find("`", i)
            out.append(line[i:] if nxt == -1 else line[i:nxt])
            i = n if nxt == -1 else nxt
            continue
        j = i
        while j < n and line[j] == "`":
            j += 1
        ticks = line[i:j]
        k = j
        found = -1
        while attempts < 200:
            attempts += 1
            k = line.find(ticks, k)
            if k == -1:
                break
            end = k + len(ticks)
            if (k > 0 and line[k - 1] == "`") or (end < n and line[end] == "`"):
                k = end
                continue
            found = k
            break
        if found == -1:
            out.append(ticks)
            i = j
            continue
        out.append(_stash(line[i : found + len(ticks)], store))
        i = found + len(ticks)
    return "".join(out)


def _restore(text: str, store: list[str]) -> str:
    def put(match: re.Match[str]) -> str:
        index = int(match.group(1))
        return store[index] if index < len(store) else ""

    return _PLACEHOLDER.sub(put, text)


def _mask_code(body: str, store: list[str]) -> str:
    masked: list[str] = []
    fence = ""
    for line in body.split("\n"):
        stripped = line.lstrip(" ")
        indent_ok = len(line) - len(stripped) < 4
        marker = stripped[:3]
        if fence:
            masked.append(_stash(line, store))
            if indent_ok and marker == fence and not stripped.strip(fence[0]):
                fence = ""
        elif indent_ok and marker in ("```", "~~~"):
            fence = marker
            masked.append(_stash(line, store))
        else:
            masked.append(_mask_inline(line, store))
    return "\n".join(masked)


def add_markdown(
    builder: Builder, text: str, *, kind: str = "visible", location: str = "body"
) -> None:
    """Add `text` (decoded, capped) to `builder`."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    kept: list[str] = []
    skip_next = False
    for index, line in enumerate(lines):
        if skip_next:
            skip_next = False
            continue
        following = lines[index + 1] if index + 1 < len(lines) else None
        is_def, title, on_next = _definition(line, following)
        if not is_def:
            kept.append(line)
            continue
        skip_next = on_next
        if title and title.strip():
            builder.add_hidden(location, title)
    body = "\n".join(kept)
    if looks_like_html(body):
        store: list[str] = []
        result = extract_html(
            _mask_code(body, store),
            builder.limits,
            builder.warn_fn,
            location=location,
            md_mode=True,
        )
        for loc, hidden_text in result.hidden:
            builder.add_hidden(loc, _restore(hidden_text, store))
        body = _restore(result.visible, store)
    builder.add_text(kind, location, body)
