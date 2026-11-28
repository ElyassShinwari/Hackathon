# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The `.eml` adapter (brief G item 5; 15 L-G11, L-G21, L-G24; 10 S01, S14a, S14c).

Standard library `email` with the lenient `compat32` policy. Parts are walked with an explicit
stack (no recursion of our own); depth, part count and attachment counts and sizes are capped.
Visible: the `text/plain` parts; an HTML-only message uses the HTML part's rendered-visible text.
When a plain part exists, the HTML alternative contributes only its hidden content; its visible
text is compared with the plain part (a wide difference is the `eml_alternatives_differ`
warning, never a hidden segment). Headers From, To, Date and Subject are `meta` segments.
Lines starting with `>` are `quoted_thread`. Attachments of text, Markdown, log, HTML and PDF
type are parsed by their own adapter (hidden text gets location `attachment[n]`); every other
part is stored by content hash with metadata only. Attachment names are metadata only.
"""

from __future__ import annotations

import hashlib
import re
from email import policy
from email.header import decode_header
from email.message import Message
from email.parser import BytesParser
from typing import Any

from sentinel.intake.builder import Builder
from sentinel.intake.htmlx import extract_html
from sentinel.intake.mdtext import add_markdown
from sentinel.intake.pdfx import add_pdf
from sentinel.intake.textclean import decode_bytes

__all__ = ["add_eml"]

_HEADERS = (("From", "From"), ("To", "To"), ("Date", "Date"), ("Subject", "Subject"))
_TEXT_NAMES = (".txt", ".md", ".markdown", ".log", ".text")
_HTML_NAMES = (".html", ".htm")
_WORD = re.compile(r"\w+")
_DIFFERENCE_THRESHOLD = 0.4
_MIN_WORDS = 5


def _header_text(msg: Message, name: str, builder: Builder) -> str:
    raw = msg.get(name)
    if raw is None:
        return ""
    value = str(raw)[:2000]
    pieces: list[str] = []
    try:
        decoded = decode_header(value)
    except Exception:  # noqa: BLE001 (malformed encoded words)
        builder.warn("mime_malformed", name.lower(), "header", once=True)
        return value
    for chunk, charset in decoded[:50]:
        if isinstance(chunk, bytes):
            pieces.append(decode_bytes(chunk, charset, name.lower(), builder.warn_fn))
        else:
            pieces.append(chunk)
    return "".join(pieces)


def _payload(part: Message) -> bytes:
    try:
        data = part.get_payload(decode=True)
    except Exception:  # noqa: BLE001
        return b""
    return data if isinstance(data, bytes) else b""


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()[:200_000]))


def _is_difference(plain: str, html_visible: str) -> bool:
    a, b = _words(plain), _words(html_visible)
    if len(a) < _MIN_WORDS or len(b) < _MIN_WORDS:
        return False
    return len(a & b) / len(a | b) < _DIFFERENCE_THRESHOLD


def add_eml(builder: Builder, data: bytes) -> None:
    limits = builder.limits
    try:
        message = BytesParser(policy=policy.compat32).parsebytes(data)
    except Exception:  # noqa: BLE001 (RecursionError, MemoryError and parser failures)
        builder.warn("mime_parse_failed", "body", once=True)
        return

    for header, label in _HEADERS:
        text = _header_text(message, header, builder)
        if not text:
            continue
        cleaned = builder.add_meta(label, text)
        if header == "From":
            builder.claimed_sender = cleaned or None
        elif header == "Subject":
            builder.subject = cleaned or None

    plain: list[str] = []
    html_visible: list[str] = []
    attachments: list[tuple[Message, int]] = []
    defects = len(message.defects)
    parts_seen = 0
    stack: list[tuple[Message, int]] = [(message, 1)]
    while stack:
        part, depth = stack.pop()
        parts_seen += 1
        if parts_seen > limits.max_mime_parts:
            builder.truncated = True
            builder.warn("parts_truncated", "body", f"cap={limits.max_mime_parts}", once=True)
            break
        if (
            part.get_content_type() == "message/rfc822"
            and (part.get_content_disposition() or "").lower() == "attachment"
        ):
            attachments.append((part, len(attachments)))  # an attached mail is not the body
            continue
        if part.is_multipart():
            if depth >= limits.max_mime_depth:
                builder.truncated = True
                builder.warn(
                    "mime_depth_exceeded", "body", f"cap={limits.max_mime_depth}", once=True
                )
                continue
            children = part.get_payload()
            if isinstance(children, list):
                for child in reversed(children):
                    if isinstance(child, Message):
                        defects += len(child.defects)
                        stack.append((child, depth + 1))
            continue
        disposition = (part.get_content_disposition() or "").lower()
        try:
            filename = part.get_filename()
        except Exception:  # noqa: BLE001
            filename = None
        content_type = part.get_content_type()
        if disposition == "attachment" or filename:
            attachments.append((part, len(attachments)))
            continue
        if content_type == "text/plain":
            plain.append(
                decode_bytes(_payload(part), part.get_content_charset(), "body", builder.warn_fn)
            )
        elif content_type == "text/html":
            html = decode_bytes(_payload(part), part.get_content_charset(), "body", builder.warn_fn)
            result = extract_html(html, limits, builder.warn_fn, location="body")
            html_visible.append(result.visible)
            for loc, text in result.hidden:
                builder.add_hidden(loc, text)
        else:
            attachments.append((part, len(attachments)))
    if defects:
        builder.warn("mime_malformed", "body", f"defects={defects}", once=True)

    plain_text = "\n".join(plain)
    html_text = "\n".join(html_visible)
    stub = len(plain_text.split()) < 3 <= len(html_text.split())  # "please view in HTML"
    if plain and not stub:
        builder.add_text("visible", "body", plain_text, quote_aware=True)
        if html_visible and _is_difference(plain_text, html_text):
            builder.warn("eml_alternatives_differ", "body", once=True)
    elif html_visible:
        builder.add_text("visible", "body", html_text)

    _attachments(builder, attachments)


def _attachments(builder: Builder, attachments: list[tuple[Message, int]]) -> None:
    limits = builder.limits
    parsed = 0
    stored = 0
    for part, index in attachments:
        location = f"attachment[{index}]"
        data = _payload(part)
        content_type = part.get_content_type()
        try:
            raw_name = part.get_filename() or ""
        except Exception:  # noqa: BLE001
            raw_name = ""
        name = " ".join(str(raw_name)[:600].split())[:255] or None
        lowered = (name or "").lower()
        record: dict[str, Any] = {
            "content_hash": hashlib.sha256(data).hexdigest(),
            "original_name": name,
            "media_type": content_type[:127],
            "size_bytes": len(data),
            "data": None,
        }
        if stored + len(data) <= limits.max_attachment_store_bytes and data:
            record["data"] = data
            stored += len(data)
        elif data:
            builder.warn("attachment_not_stored", location, once=True)
        builder.attachments.append(record)

        is_text = content_type in ("text/plain", "text/markdown", "text/x-log") or lowered.endswith(
            _TEXT_NAMES
        )
        is_html = content_type == "text/html" or lowered.endswith(_HTML_NAMES)
        is_pdf = content_type == "application/pdf" or lowered.endswith(".pdf")
        if not (is_text or is_html or is_pdf):
            builder.warn("attachment_not_parsed", location, once=True)
            continue
        if parsed >= limits.max_attachments_parsed:
            builder.warn("attachments_limit", "body", once=True)
            builder.warn("attachment_not_parsed", location, once=True)
            continue
        if len(data) > limits.max_attachment_bytes:
            builder.truncated = True
            builder.warn("attachment_not_parsed", location, "oversize", once=True)
            continue
        parsed += 1
        if is_pdf:
            add_pdf(builder, data, kind="attachment", location=location)
        elif is_html:
            html = decode_bytes(data, part.get_content_charset(), location, builder.warn_fn)
            result = extract_html(html, limits, builder.warn_fn, location=location)
            builder.add_text("attachment", location, result.visible)
            for loc, text in result.hidden:
                builder.add_hidden(loc, text)
        else:
            text = decode_bytes(data, part.get_content_charset(), location, builder.warn_fn)
            add_markdown(builder, text, kind="attachment", location=location)
