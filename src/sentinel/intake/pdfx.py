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
- text render mode 3 or 7 and a white fill (via `visitor_operand_before`; L-G34): hidden. Note:
  OCR'd scans use mode 3 for their whole text layer, so such a PDF is hidden-only;
- annotation `/Contents` and form-field `/V` text, which is not part of the page's drawn
  content: hidden.
Clipping paths, covered text, ICC and pattern fills are not detected and not claimed.

Safety: parsed strictly, so a missing cross-reference table or truncated stream is
`pdf_damaged` and no text is taken (S14b); encrypted files are not decrypted; embedded files,
JavaScript and launch actions are never opened (their names are found with `bytes.find`); page,
annotation and character caps; no OCR.
"""

from __future__ import annotations

import io
from collections import deque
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


_SHOW_OPS = frozenset({b"Tj", b"TJ", b"'", b'"'})
_WHITE = 0.92


def _has_glyphs(args: Any) -> bool:
    """True when a text-showing operator carries anything but whitespace."""
    stack = [args]
    seen = 0
    while stack and seen < 10_000:
        seen += 1
        item = stack.pop()
        if isinstance(item, (bytes, bytearray)):
            if item.strip(b" \t\r\n\x00"):
                return True
        elif isinstance(item, str):
            if item.strip():
                return True
        elif isinstance(item, (list, tuple)):
            stack.extend(item)
    return False


def _white(operator: bytes, args: list[Any]) -> bool | None:
    """Is a fill-colour operator white (or None when it sets no usable device colour)?"""
    try:
        values = [float(a) for a in args]
    except (TypeError, ValueError):
        return None
    if operator in (b"rg",) or (operator in (b"sc", b"scn") and len(values) == 3):
        return len(values) == 3 and min(values) >= _WHITE
    if operator == b"g" or (operator in (b"sc", b"scn") and len(values) == 1):
        return len(values) == 1 and values[0] >= _WHITE
    if operator == b"k" or (operator in (b"sc", b"scn") and len(values) == 4):
        return len(values) == 4 and max(values) <= 1 - _WHITE
    return None


def _page_text(page: Any, limit: int) -> tuple[str, str, bool]:
    """(visible, hidden, cut) text of one page.

    Hidden: text shown at an effective font size of 2 or less, outside the media box, with text
    render mode 3 (invisible) or 7 (clip only), or with a white fill colour (DeviceGray, RGB or
    CMYK; `q`/`Q` are tracked). The operator state is snapshotted at each text-showing operator
    and matched to the visitor's text chunks in order (pypdf flushes a chunk later than the
    operator that shows it). Not detected: clipping paths, covered text, ICC or pattern fills.
    """
    box = page.mediabox
    left, bottom = float(box.left), float(box.bottom)
    right, top = float(box.right), float(box.top)
    visible: list[str] = []
    hidden: list[str] = []
    total = 0
    cut = False
    mode = 0
    white = False
    saved: list[tuple[int, bool]] = []
    snapshots: deque[bool] = deque()

    def before(operator: Any, args: Any, _cm: Any, _tm: Any) -> None:
        nonlocal mode, white
        if len(snapshots) > 100_000:
            return
        if operator == b"q":
            if len(saved) < 256:
                saved.append((mode, white))
        elif operator == b"Q":
            if saved:
                mode, white = saved.pop()
        elif operator == b"Tr":
            try:
                mode = int(args[0])
            except (TypeError, ValueError, IndexError):
                mode = 0
        elif operator in (b"rg", b"g", b"k", b"sc", b"scn"):
            result = _white(operator, list(args))
            if result is not None:
                white = result
        elif operator in _SHOW_OPS and _has_glyphs(args):
            snapshots.append(mode in (3, 7) or white)

    def visitor(text: str, cm: Any, tm: Any, _font: Any, font_size: Any) -> None:
        nonlocal total, cut
        if not text:
            return
        if total > 4 * limit:
            cut = True
            return
        total += len(text)
        flagged = bool(snapshots.popleft()) if text.strip() and snapshots else False
        try:
            size = float(font_size or 0)
            det_tm = abs(tm[0] * tm[3] - tm[1] * tm[2])
            det_cm = abs(cm[0] * cm[3] - cm[1] * cm[2])
            effective = size * (det_tm**0.5) * (det_cm**0.5)
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            off_page = x < left - 1 or x > right + 1 or y < bottom - 1 or y > top + 1
            flagged = flagged or effective <= 2.0 or off_page
        except (TypeError, ValueError, IndexError):
            pass
        (hidden if flagged and text.strip() else visible).append(text)

    page.extract_text(visitor_operand_before=before, visitor_text=visitor)
    vis, hid = "".join(visible), "".join(hidden)
    return vis[:limit], hid[:limit], cut or len(vis) > limit or len(hid) > limit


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
        root = reader.trailer["/Root"]
        names = root.get("/Names")
        names = names.get_object() if names is not None else {}
        if (
            "/OpenAction" in root
            or "/AA" in root
            or "/JavaScript" in names
            or "/EmbeddedFiles" in names
        ):
            builder.warn("pdf_active_content", loc_hidden, once=True)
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
                visible, hidden, cut = _page_text(page, limits.max_pdf_page_chars)
                annots = _annotation_text(page)
            except Exception:  # noqa: BLE001
                builder.warn("pdf_damaged", where, once=True)
                break
            if cut:
                builder.truncated = True
                builder.warn("text_truncated", where, f"cap={limits.max_pdf_page_chars}", once=True)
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
