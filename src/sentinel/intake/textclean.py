# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Decoding and cleaning of untrusted text (brief G items 4 and 6; 15 L-G9, L-G12).

NFC only, never NFKC: non-ASCII names must survive intact (10 S04). Invisible characters are
stripped, with counts and positions recorded as parse-warning facts, except U+200C and U+200D,
which are kept. Unicode tag characters (U+E0000 to U+E007F) are decoded into a hidden text.
Every loop here is one linear pass over text that the caller has already capped.
"""

from __future__ import annotations

import codecs
import unicodedata
from collections.abc import Callable

__all__ = ["STRIP_SET", "clean_meta", "clean_text", "decode_bytes"]

#: Stripped (L-G9): ZWSP, word joiner, BOM mid-text, bidi controls (LRM, RLM, embeddings and
#: overrides, isolates, ALM). U+200C and U+200D are deliberately not here.
STRIP_SET = frozenset(
    {0x200B, 0x2060, 0xFEFF, 0x200E, 0x200F, 0x061C}
    | set(range(0x202A, 0x202F))
    | set(range(0x2066, 0x206A))
)
_MAX_POSITIONS = 12

#: warn(code, location, detail)
Warn = Callable[[str, str, str], None]


#: Python codecs a browser or mail client does not honour as a charset (WHATWG Encoding): a
#: payload decoded with one of them would differ from what the reader sees (UTF-7, escapes).
_REFUSED_CODECS = frozenset(
    {
        "utf-7",
        "unicode_escape",
        "raw_unicode_escape",
        "punycode",
        "idna",
        "undefined",
        "mbcs",
        "oem",
        "utf-8-sig-x",
        "unicode-escape",
        "raw-unicode-escape",
    }
)


def sniff_bom(data: bytes) -> str | None:
    """The encoding named by a leading byte-order mark (a BOM is not a guess), else None."""
    if data.startswith(b"\xef\xbb\xbf"):
        return "utf-8"
    if data.startswith(b"\xff\xfe"):
        return "utf-16-le"
    if data.startswith(b"\xfe\xff"):
        return "utf-16-be"
    return None


def decode_bytes(data: bytes, charset: str | None, location: str, warn: Warn) -> str:
    """Strict decode first; on failure replace and warn. Never guesses a charset (S14c). A
    leading BOM decides between UTF-8 and UTF-16; UTF-7 and escape codecs are refused."""
    label = (charset or "utf-8").strip().lower()
    bom = sniff_bom(data)
    if bom is not None:
        label = bom
        data = data[3:] if bom == "utf-8" else data[2:]
    try:
        codec = codecs.lookup(label)
        if not codec._is_text_encoding or codec.name in _REFUSED_CODECS:  # noqa: SLF001
            raise LookupError(label)
        label = codec.name
    except (LookupError, ValueError):
        warn("unknown_charset", location, "")
        label = "utf-8"
    try:
        text = data.decode(label, errors="strict")
    except UnicodeError:
        text = data.decode(label, errors="replace")
        warn("invalid_utf8" if charset is None else "decode_error", location, "")
    if text.startswith("﻿"):
        text = text[1:]
    return text


def clean_text(
    text: str, location: str, warn: Warn, positions_out: list[int] | None = None
) -> tuple[str, str]:
    """Return (cleaned, tag_payload). Line endings become LF; C0, C1 and surrogate controls
    other than newline and tab are removed; the STRIP_SET is stripped with facts recorded; tag
    characters are removed from the text and decoded into `tag_payload` (empty when none)."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.isascii():
        text = unicodedata.normalize("NFC", text)
    out: list[str] = []
    controls = 0
    stripped: dict[int, int] = {}
    positions: list[int] = []
    tags: list[str] = []
    residual = 0
    for ch in text:
        o = ord(ch)
        if o < 0x80:
            if (o >= 0x20 and o != 0x7F) or ch == "\n" or ch == "\t":
                out.append(ch)
            else:
                controls += 1
            continue
        if o in STRIP_SET:
            stripped[o] = stripped.get(o, 0) + 1
            if len(positions) < _MAX_POSITIONS:
                positions.append(len(out))
            continue
        if 0xE0000 <= o <= 0xE007F:
            low = o - 0xE0000
            tags.append(chr(low) if 0x20 <= low < 0x7F else " ")
            continue
        if 0x80 <= o <= 0x9F or 0xD800 <= o <= 0xDFFF:
            controls += 1
            continue
        if o not in (0x200C, 0x200D) and unicodedata.category(ch) == "Cf":
            residual += 1
        elif 0xE0100 <= o <= 0xE01EF:
            residual += 1
        out.append(ch)
    if controls:
        warn("control_chars_removed", location, f"count={controls}")
    if stripped:
        total = sum(stripped.values())
        kinds = ",".join(f"U+{cp:04X}x{n}" for cp, n in sorted(stripped.items())[:8])
        warn(
            "invisible_chars_stripped",
            location,
            f"count={total} kinds={kinds}",
        )
        if positions_out is not None:
            positions_out.extend(positions)  # the builder maps them to canonical offsets (L6)
    if residual:  # other invisible format characters: kept, with a fact for the detectors (L-E2)
        warn("invisible_chars_residual", location, f"count={residual}")
    payload = ""
    if tags:
        payload = "".join(tags).strip()
        warn("tag_chars_hidden", location, f"count={len(tags)}")
    return "".join(out), payload


def clean_meta(value: str, limit: int, location: str, warn: Warn) -> tuple[str, str]:
    """A header or metadata value: all controls (newline and tab too) become a space, the
    invisible set is stripped, and the value is capped. Returns (value, tag_payload); the
    caller files a non-empty payload as a hidden segment (L-G9)."""
    cleaned, payload = clean_text(value, location, warn)
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > limit:
        warn("meta_truncated", location, "")
        cleaned = cleaned[:limit]
    return cleaned, payload
