# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Intake caps (15 L-G33; brief G item 6).

The four caps that exist in `[intake]` of `sentinel.toml` come from `settings.intake`; the
others are proposals that live here as defaults until the lead adds the keys (see the PR
description for the requested key names). Every cap is hard: exceeding one truncates with a
warning, never silently (02 §4 step 2; 04 §4.7).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import Any

__all__ = ["IntakeLimits"]


@dataclass(frozen=True, slots=True)
class IntakeLimits:
    max_raw_bytes: int = 2 * 1024 * 1024
    #: Visible text (characters, after cleaning), head kept.
    max_text_chars: int = 200_000
    #: Hidden text, a separate budget; visible text is kept first (L-G33).
    max_hidden_chars: int = 50_000
    #: Script and style text up to this many characters becomes a hidden segment; beyond it only
    #: a count and a hash are kept (L-G33).
    script_style_budget_chars: int = 300
    max_segments: int = 400
    max_hidden_segments: int = 100
    max_segment_chars: int = 500
    #: Header and metadata values (one `meta` segment each).
    max_meta_chars: int = 300
    max_attachments_parsed: int = 5
    max_attachment_bytes: int = 2 * 1024 * 1024
    #: Unparsed attachment bytes handed back for storage by content hash, in total.
    max_attachment_store_bytes: int = 4 * 1024 * 1024
    max_mime_depth: int = 5
    max_mime_parts: int = 50
    max_pdf_pages: int = 20
    max_pdf_page_chars: int = 20_000
    max_json_depth: int = 20
    max_json_nodes: int = 20_000
    max_html_depth: int = 100
    max_html_nodes: int = 50_000
    max_css_rules: int = 500
    max_warnings: int = 100
    child_timeout_s: float = 10.0
    child_address_space_mib: int = 512
    max_child_output_bytes: int = 8 * 1024 * 1024

    @classmethod
    def from_settings(cls, settings: Any) -> IntakeLimits:
        """The four configured caps from `settings.intake`; the rest are the defaults."""
        intake = settings.intake
        return cls(
            max_raw_bytes=intake.max_raw_bytes,
            max_text_chars=intake.max_text_chars,
            max_segments=intake.max_segments,
            max_segment_chars=intake.max_segment_chars,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IntakeLimits:
        """Rebuild inside the child. Unknown keys are ignored."""
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})
