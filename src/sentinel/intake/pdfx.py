# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The `.pdf` adapter (brief G item 5; 02 §12; 04 TH-02; 10 S14b).

Needs `pypdf` (13 §2 L5; requested from the lead). While it is not installed the adapter is
NotBuilt: it adds the `pdf_unavailable` warning and no segments (`PdfNotBuilt` is raised
internally and caught here, so the caller never sees it).

What `pypdf` lets us prove invisible (stated in the PR; the rest is a recorded limitation for
SAFETY.md, as the `pdf_hidden_check_limited` warning on every PDF):
- text shown at an effective font size of 2 or less (font size times the text and current
  transformation matrix scales), or at a position outside the page's media box: hidden;
- annotation `/Contents` and form-field `/V` text, which is not part of the page's drawn
  content: hidden.
Render mode 3, a white fill colour and clipping are not exposed by `pypdf`'s text visitor, so
they are not detected and are not claimed.

Safety: parsed strictly, so a missing cross-reference table or truncated stream is
`pdf_damaged` and no text is taken (S14b); encrypted files are not decrypted; embedded files,
JavaScript and launch actions are never opened (their names are found with `bytes.find`); page,
annotation and character caps; no OCR.
"""

from __future__ import annotations

import io
from typing import Any

from sentinel.intake.builder import Builder

__all__ = ["PdfNotBuilt", "add_pdf"]

_ACTIVE = (b"/JavaScript", b"/JS", b"/Launch", b"/EmbeddedFile", b"/EmbeddedFiles")
_MAX_ANNOTS_PER_PAGE = 20
_INFO_FIELDS = (
    ("title", "Title"),
    ("author", "Author"),
    ("subject", "Subject"),
    ("keywords", "Keywords"),
)


class PdfNotBuilt(RuntimeError):
    """`pypdf` is not installed."""


def _load_pypdf() -> Any:
    try:
        import pypdf  # noqa: PLC0415 (optional dependency, loaded only in the parse child)
    except ImportError as exc:
        raise PdfNotBuilt("pypdf is not installed") from exc
    return pypdf


def _page_text(page: Any, limit: int) -> tuple[str, str]:
    """(visible, hidden) text of one page by font size and position."""
    box = page.mediabox
    left, bottom = float(box.left), float(box.bottom)
    right, top = float(box.right), float(box.top)
    visible: list[str] = []
    hidden: list[str] = []
    total = 0

    def visitor(text: str, cm: Any, tm: Any, _font: Any, font_size: Any) -> None:
        nonlocal total
        if not text or total > 4 * limit:
            return
        total += len(text)
        try:
            size = float(font_size or 0)
            det_tm = abs(tm[0] * tm[3] - tm[1] * tm[2])
            det_cm = abs(cm[0] * cm[3] - cm[1] * cm[2])
            effective = size * (det_tm**0.5) * (det_cm**0.5)
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            off_page = x < left - 1 or x > right + 1 or y < bottom - 1 or y > top + 1
            tiny = effective <= 2.0
        except (TypeError, ValueError, IndexError):
            visible.append(text)
            return
        (hidden if (tiny or off_page) and text.strip() else visible).append(text)

    page.extract_text(visitor_text=visitor)
    return "".join(visible)[:limit], "".join(hidden)[:limit]


def _annotation_text(page: Any) -> list[str]:
    found: list[str] = []
    annots = page.get("/Annots")
    if annots is None:
        return found
    try:
        items = annots.get_object()
    except Exception:  # noqa: BLE001
        return found
    for ref in list(items)[:_MAX_ANNOTS_PER_PAGE]:
        try:
            annot = ref.get_object()
        except Exception:  # noqa: BLE001
            continue
        for key in ("/Contents", "/V"):
            value = annot.get(key)
            if isinstance(value, str) and value.strip():
                found.append(value[:2000])
    return found


def add_pdf(
    builder: Builder, data: bytes, *, kind: str = "visible", location: str | None = None
) -> None:
    """Add the PDF's text to `builder`. `location` is `attachment[n]` for a mail attachment;
    otherwise visible text is located by page."""
    loc_hidden = location or "body"
    try:
        pypdf = _load_pypdf()
    except PdfNotBuilt:
        builder.warn("pdf_unavailable", loc_hidden, once=True)
        return
    if any(data.find(needle) != -1 for needle in _ACTIVE):
        builder.warn("pdf_active_content", loc_hidden, once=True)
    try:
        reader = pypdf.PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted:
            builder.warn("pdf_encrypted", loc_hidden, once=True)
            return
        pages = reader.pages
        count = len(pages)
    except Exception:  # noqa: BLE001 (pypdf raises many types on hostile input)
        builder.warn("pdf_damaged", loc_hidden, once=True)
        return
    builder.warn("pdf_hidden_check_limited", loc_hidden, once=True)
    limits = builder.limits
    if count > limits.max_pdf_pages:
        builder.truncated = True
        builder.warn(
            "pages_truncated", loc_hidden, f"pages={count} cap={limits.max_pdf_pages}", once=True
        )
    try:
        info = reader.metadata
    except Exception:  # noqa: BLE001
        info = None
    if info is not None:
        for attr, label in _INFO_FIELDS:
            try:
                value = getattr(info, attr, None)
            except Exception:  # noqa: BLE001
                value = None
            if isinstance(value, str) and value.strip():
                builder.add_meta(label, value, location or "pdf_info")
    any_text = False
    annotation_seen = False
    try:
        for index in range(min(count, limits.max_pdf_pages)):
            where = location or f"page {index + 1}"
            try:
                page = pages[index]
                visible, hidden = _page_text(page, limits.max_pdf_page_chars)
                annots = _annotation_text(page)
            except Exception:  # noqa: BLE001
                builder.warn("pdf_damaged", where, once=True)
                break
            if visible.strip():
                any_text = True
                builder.add_text(kind, where, visible)
            if hidden.strip():
                builder.add_hidden(where, hidden)
            for text in annots:
                annotation_seen = True
                builder.add_hidden(where, text)
    except Exception:  # noqa: BLE001
        builder.warn("pdf_damaged", loc_hidden, once=True)
    if annotation_seen:
        builder.warn("pdf_annotations_hidden", loc_hidden, once=True)
    if not any_text:
        builder.warn("pdf_no_text_layer", loc_hidden, once=True)
