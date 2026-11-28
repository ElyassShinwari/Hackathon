# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The `.md` and `.txt` adapter, and the shared path for `normalise_text` (brief G item 5;
15 L-G10, L-G26).

The block and inline structure comes from `markdown-it-py` with the CommonMark preset (the
P3-01-fix2 lead instruction replaces the brief's "no Markdown rendering library": the library
is used as a parser only; nothing is rendered, fetched or executed). So HTML comments, HTML
blocks, inline HTML, code and link-reference definitions are exactly what CommonMark (and so
GitHub) parses:
- Visible: the source text, line by line. Fenced and indented code, code spans and every
  paragraph without inline HTML, links or images are literal text and never reach the HTML
  rules.
- Hidden: HTML comments (GitHub hides them too), and whatever the HTML rules hide in HTML
  blocks and inline HTML; the title of an inline or reference link and the alt text and title
  of an image (R3-2: filed like the HTML `title` and `alt` attributes; the link text stays
  visible); the title of every link-reference definition (also inside block
  quotes, with the destination or the title on later lines, and duplicates of a label): a
  definition is never rendered. Invisible-character payloads are the builder's (L-G9).
- Not segmented: the destination of a link or image, and the label and destination of a
  definition. A "definition" line that
  continues a paragraph is paragraph text in CommonMark, so it stays visible.
HTML blocks and paragraphs with inline HTML are passed to the HTML adapter as one document in
source order, so an HTML block that opens a hidden element hides the Markdown paragraphs up to
its end tag, as a browser does with the rendered page. If the Markdown parser fails, the text
stays visible with `md_unresolved` (L-G10). Linear: the CommonMark parser is linear on capped
input (nesting capped at 20) and every other step is one pass over lines or tokens.
"""

from __future__ import annotations

from html import escape
from typing import Any

from markdown_it import MarkdownIt

from sentinel.intake.builder import Builder
from sentinel.intake.htmlx import extract_html

__all__ = ["add_markdown"]

#: Block structure only: inline parsing (slow on hostile bracket runs) is done per paragraph,
#: and only for a paragraph that can hold inline HTML, a link or an image (R2-1, R3-2).
_MD = MarkdownIt("commonmark", {"inline_definitions": True}).disable("inline")
_MD_INLINE = MarkdownIt("commonmark")
#: Inline parsing work bounds (characters): per paragraph and in total. Beyond them a paragraph
#: with such markup stays literal visible text with `md_unresolved` (L-G10).
_MAX_INLINE_PARAGRAPH = 20_000
_MAX_INLINE_TOTAL = 100_000
#: Link and image openers (`[`) per paragraph and in total: the inline parser's work grows
#: with the square of the openers of one paragraph (R3-2 keeps the R2-1 time bound).
_MAX_INLINE_BRACKETS = 300
_MAX_INLINE_BRACKETS_TOTAL = 10_000
#: What a paragraph must hold to have inline HTML (`<`), an inline link (`](`) or an image
#: (`![`): only such a paragraph is inline-parsed (R2-1, R3-2). A reference link `[text][ref]`
#: alone stays literal: its title is the definition's (hidden there), its text is shown.
_INLINE_MARKS = ("<", "](", "![")


def _text(value: str) -> str:
    return escape(value, quote=False)


def _attr(name: str, value: object) -> str:
    text = str(value or "")
    return f' {name}="{escape(text, quote=True)}"' if text.strip() else ""


def _hides(tok: Any) -> bool:
    """An inline token with content the reader does not see, or raw HTML."""
    return tok.type in ("html_inline", "image") or (
        tok.type == "link_open" and tok.markup != "autolink"
    )


def _inline_html(children: list[Any]) -> str:
    """A paragraph with inline HTML, links or images as HTML: the raw tags as written; a link
    as `<a title>` around its text and an image as `<img alt title>`, so the HTML rules file the
    title and the alt text as hidden; everything else escaped in close to its source form."""
    out: list[str] = []
    links: list[bool] = []
    for tok in children:
        kind = tok.type
        if kind == "html_inline":
            out.append(tok.content)
        elif kind == "text":
            out.append(_text(tok.content))
        elif kind == "code_inline":
            out.append(_text(tok.markup + tok.content + tok.markup))
        elif kind in ("softbreak", "hardbreak"):
            out.append("\n")
        elif kind == "image":
            # R3-2: an image shows neither its alt text nor its title: hidden, as in HTML.
            out.append(f"<img{_attr('alt', tok.content)}{_attr('title', tok.attrGet('title'))}>")
        elif kind == "link_open":
            auto = tok.markup == "autolink"
            links.append(auto)
            # R3-2: the link text stays visible; the title is hidden (an HTML `title`); the
            # destination is not segmented. An autolink shows its own URL as its text.
            out.append(_text("<") if auto else f"<a{_attr('title', tok.attrGet('title'))}>")
        elif kind == "link_close":
            auto = links.pop() if links else False
            out.append(_text(">") if auto else "</a>")
        else:
            out.append(_text(tok.markup or tok.content))
    return "".join(out)


def add_markdown(
    builder: Builder, text: str, *, kind: str = "visible", location: str = "body"
) -> None:
    """Add `text` (decoded, capped) to `builder`."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # R2-1: parse no more than the caps can keep (visible plus hidden text), marked as cut.
    cap = builder.limits.max_text_chars + builder.limits.max_hidden_chars
    if len(text) > cap:
        text = text[:cap]
        builder.truncated = True
        builder.warn("text_truncated", location, f"cap={cap}", once=True)
    lines = text.split("\n")
    #: The link-reference definitions, so `![alt][ref]` and `[text][ref]` resolve inline.
    env: dict[str, Any] = {}
    try:
        tokens = _MD.parse(text, env)
    except Exception:  # noqa: BLE001 (hostile input must never crash intake)
        builder.warn("md_unresolved", location, "markdown parser failed", once=True)
        builder.add_text(kind, location, text)
        return
    inline_budget = _MAX_INLINE_TOTAL
    bracket_budget = _MAX_INLINE_BRACKETS_TOTAL
    #: Per line: None keeps the source line as literal text; a string replaces it (HTML);
    #: "" drops it (a definition, or a later line of a replaced block).
    replaced: dict[int, str] = {}
    titles: list[str] = []
    html_seen = False
    for tok in tokens:
        if tok.map is None:
            continue
        first, last = tok.map
        if tok.type == "definition":
            title = str((tok.meta or {}).get("title") or "")
            if title.strip():
                titles.append(title)
            for line in range(first, last):
                replaced[line] = ""
        elif tok.type == "html_block":
            html_seen = True
            replaced[first] = tok.content.rstrip("\n")
            for line in range(first + 1, last):
                replaced[line] = ""
        elif tok.type == "inline" and any(mark in tok.content for mark in _INLINE_MARKS):
            brackets = tok.content.count("[")
            if (
                len(tok.content) > _MAX_INLINE_PARAGRAPH
                or len(tok.content) > inline_budget
                or brackets > _MAX_INLINE_BRACKETS
                or brackets > bracket_budget
            ):
                builder.warn("md_unresolved", location, "inline markup not evaluated", once=True)
                continue  # literal visible text, with the warning (L-G10)
            inline_budget -= len(tok.content)
            bracket_budget -= brackets
            try:
                children = list(_MD_INLINE.parseInline(tok.content, env)[0].children or ())
            except Exception:  # noqa: BLE001
                builder.warn("md_unresolved", location, "inline parser failed", once=True)
                continue
            if any(_hides(c) for c in children):
                html_seen = True
                replaced[first] = _inline_html(children)
                for line in range(first + 1, last):
                    replaced[line] = ""
    for title in titles:
        builder.add_hidden(location, title)
    if not html_seen:
        kept = [line for index, line in enumerate(lines) if replaced.get(index) != ""]
        builder.add_text(kind, location, "\n".join(kept))
        return
    document: list[str] = []
    for index, line in enumerate(lines):
        value = replaced.get(index)
        if value is None:
            document.append(_text(line))
        elif value:
            document.append(value)
    result = extract_html(
        "\n".join(document), builder.limits, builder.warn_fn, location=location, md_mode=True
    )
    for loc, hidden_text in result.hidden:
        builder.add_hidden(loc, hidden_text)
    builder.add_text(kind, location, result.visible)
