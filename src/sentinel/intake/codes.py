# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The parse-warning code table (15 L-G12; brief G item 4). Codes are short stable tokens.

Triage sees only the codes (09 §4 header). Details are capped and never hold input text.
"""

from __future__ import annotations

from typing import Final

__all__ = ["CODES", "describe"]

CODES: Final[dict[str, str]] = {
    # Unsupported and rejected input
    "unsupported_format": "no adapter for this extension (audio, .docx, unknown); zero segments",
    "rejected_symlink": "the input is a symbolic link; not read",
    "rejected_hard_link": "the input has more than one hard link; not read",
    "rejected_not_regular": "the input is not a regular file (FIFO, device, directory); not read",
    "rejected_oversize": "the input is larger than the raw cap; not read",
    "rejected_unreadable": "the input could not be opened",
    "format_mismatch": "the content does not look like the extension's format; extension wins",
    # Truncation
    "text_truncated": "visible text over the character cap; head kept",
    "hidden_text_truncated": "hidden text over its separate cap",
    "segments_truncated": "more segments than the cap; head and tail kept",
    "hidden_segments_truncated": "more hidden segments than the cap",
    "segment_truncated": "one segment was cut at the length cap",
    "meta_truncated": "a header or metadata value was cut",
    "pages_truncated": "PDF pages over the cap",
    "parts_truncated": "MIME parts over the cap",
    "warnings_truncated": "more warnings than the cap",
    # Decoding
    "invalid_utf8": "bytes that are not UTF-8 were replaced",
    "decode_error": "a declared charset could not decode the bytes; replaced",
    "unknown_charset": "unknown charset label; decoded as UTF-8 with replacement",
    "control_chars_removed": "C0, C1 or surrogate control characters were removed",
    "invisible_chars_stripped": "zero-width, word-joiner, BOM or bidi characters stripped",
    "invisible_chars_residual": "other invisible format characters kept in the text; count in detail",
    "tag_chars_hidden": "Unicode tag characters decoded into a hidden segment",
    "empty_text": "no text was found",
    # Email
    "mime_malformed": "malformed or truncated headers, boundary or body",
    "mime_parse_failed": "the MIME parser failed (for example recursion)",
    "mime_depth_exceeded": "MIME nesting deeper than the cap; deeper parts ignored",
    "eml_alternatives_differ": "the plain and HTML parts differ widely (L-G21)",
    "attachment_not_parsed": "attachment stored by hash with metadata only",
    "attachment_not_stored": "attachment too large to hand back; metadata only",
    "attachments_limit": "more parseable attachments than the cap",
    # HTML and Markdown
    "css_unresolved": "hiding could not be evaluated (external sheet, @media, complex selector); text kept visible (L-G10)",
    "html_unresolved": "tree construction reopened or moved elements around hidden content, or a later html/body tag restyled the page; text classified as a browser would, fact recorded (L-G10)",
    "svg_unresolved": "SVG text position, transform or referenced content could not be evaluated; text kept visible (L-G10)",
    "md_unresolved": "the Markdown parser failed; the text is kept visible (L-G10)",
    "html_depth_exceeded": "HTML nesting deeper than the cap; rest ignored",
    "html_nodes_exceeded": "more HTML nodes than the cap; rest ignored",
    "html_parse_failed": "the HTML parser failed; partial text",
    "script_style_over_budget": "script or style text over its budget; count and hash kept",
    # PDF
    "pdf_unavailable": "the PDF library is not installed (NotBuilt); zero segments",
    "pdf_damaged": "the PDF could not be read; no text taken",
    "pdf_encrypted": "encrypted PDF; not decrypted",
    "pdf_no_text_layer": "no text layer; no OCR",
    "pdf_active_content": "embedded files, JavaScript or launch actions present; never opened",
    "pdf_hidden_check_limited": "invisible text is checked by render mode, paint, size, page box and optional content; clipping and covered text are not",
    "pdf_unresolved": "PDF visibility could not be evaluated (colour space, soft mask, blend mode, Type 3 font, partly off the page, optional content, mixed form run); text kept visible (L-G10)",
    "pdf_annotations_hidden": "annotation or form-field text not drawn on the page; hidden segment",
    # Transcripts
    "transcript_invalid": "invalid JSON, wrong shape, too deep or too large",
    "json_unknown_fields_ignored": "strings under unknown keys were not extracted; count in detail",
    "transcript_cue_malformed": "a cue block had no timing line",
    # Child process
    "child_timeout": "the parse child exceeded its wall-clock timeout",
    "child_failure": "the parse child crashed, was signalled or hit a resource limit",
    "child_output_invalid": "the parse child answer was invalid or over the cap",
}


def describe(code: str) -> str:
    return CODES[code]
