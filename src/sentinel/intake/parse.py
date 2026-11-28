# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Format dispatch and the detector hook; this module runs INSIDE the parse child only.

`parse(request, payload)` returns a JSON-able answer: segments (ID, kind, location, text,
category), warnings, header facts, attachment records (bytes base64-encoded) and detector
signals. It never raises: any failure becomes a warning.

The detector hook (15 L-E1, L-E34): after segmentation, `run_detector_hook` calls the one
`policy/` entry point `sentinel.policy.detectors.scan(canonical_text, segments)` when that
module exists (P3-02). `segments` is a list of dicts with `id`, `kind`, `start` and `end`
indexing `canonical_text` before redaction; the entry point returns a list of dicts with
`kind`, `segment_id`, `start` and `end`. Until P3-02 merges the module is absent and the hook
is a no-op, so `injection_signals` stays empty and the item says `detectors=not_built`.
"""

from __future__ import annotations

import base64
import importlib
import json
from typing import Any

from sentinel.intake.builder import Builder, canonical_and_ranges
from sentinel.intake.eml import add_eml
from sentinel.intake.htmlx import extract_html
from sentinel.intake.limits import IntakeLimits
from sentinel.intake.mdtext import add_markdown
from sentinel.intake.pdfx import add_pdf
from sentinel.intake.textclean import decode_bytes
from sentinel.intake.transcript import add_cues, add_json

__all__ = ["parse", "run_detector_hook"]

#: Where the P3-02 entry point lives (module, function).
DETECTOR_ENTRY = ("sentinel.policy.detectors", "scan")


def run_detector_hook(
    canonical: str, segments: list[dict[str, Any]], builder: Builder
) -> tuple[bool, list[dict[str, Any]]]:
    """(ran, signals). A no-op returning (False, []) until the entry point exists."""
    try:
        module = importlib.import_module(DETECTOR_ENTRY[0])
        entry = getattr(module, DETECTOR_ENTRY[1])
    except (ImportError, AttributeError):
        return False, []
    try:
        signals = entry(canonical, segments)
        return True, [dict(s) for s in list(signals)[:2000]]
    except Exception:  # noqa: BLE001 (the hook must never stop intake)
        builder.warn("child_failure", "body", "detector hook failed", once=True)
        return False, []


def _dispatch(builder: Builder, request: dict[str, Any], payload: bytes) -> None:
    channel = request["channel"]
    warn = builder.warn_fn
    if channel == "eml":
        add_eml(builder, payload)
    elif channel == "html":
        text = decode_bytes(payload, "utf-8", "body", warn)
        result = extract_html(text, builder.limits, warn, location="body")
        builder.add_text("visible", "body", result.visible)
        for location, hidden in result.hidden:
            builder.add_hidden(location, hidden)
    elif channel == "pdf":
        add_pdf(builder, payload)
    elif channel == "transcript":
        variant = request.get("variant", "json")
        if variant == "json":
            add_json(builder, payload)
        else:
            text = decode_bytes(payload, "utf-8", "body", warn)
            add_cues(builder, text, srt=variant == "srt")
    else:  # text, markdown, github_issue: the same rules (15 L-G26)
        title = request.get("title")
        if title:
            builder.subject = builder.add_meta("Title", str(title)) or None
        text = decode_bytes(payload, "utf-8", "body", warn)
        add_markdown(builder, text)


def parse(request: dict[str, Any], payload: bytes) -> dict[str, Any]:
    limits = IntakeLimits.from_dict(request["limits"])
    builder = Builder(limits)
    try:
        _dispatch(builder, request, payload)
    except Exception:  # noqa: BLE001 (hostile input must never crash the run)
        builder.warn("child_failure", "body", "adapter failed", once=True)
    answer = builder.finish()
    texts = [s["text"] for s in answer["segments"]]
    canonical, ranges = canonical_and_ranges(texts)
    rows = [
        {"id": s["id"], "kind": s["kind"], "start": start, "end": end}
        for s, (start, end) in zip(answer["segments"], ranges, strict=True)
    ]
    ran, signals = run_detector_hook(canonical, rows, builder)
    answer["warnings"] = builder.warnings
    answer["detectors_ran"] = ran
    answer["signals"] = signals
    for record in answer["attachments"]:
        data = record.pop("data", None)
        record["data_b64"] = base64.b64encode(data).decode("ascii") if data else None
    return answer


def dumps(answer: dict[str, Any]) -> str:
    return json.dumps(answer, ensure_ascii=True, separators=(",", ":"))
