# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Test-only stand-in for P3-01's `normalise_text` (the shared normaliser, L-G26), used by the
P3-09 tests until `sentinel.intake.api` merges. It builds the same shape (segments over the
canonical text, a raw store under the data directory) and honestly reports `detectors=not_built`.
It is NOT the production normaliser and does no hidden-text handling: the tests that need that
are skipped until the real one exists."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from sentinel.domain.common import new_ulid, utc_now
from sentinel.domain.workitem import (
    CanonicalTextRef,
    Channel,
    CharRange,
    DetectorStatus,
    ParseWarning,
    Segment,
    SegmentKind,
    WorkItem,
)
from sentinel.intake.text import _store, normalise_text, split_segments


def standin_normaliser(
    text: str,
    channel: Channel,
    *,
    repo_id: str,
    settings: Any,
    title: str | None = None,
    source_ref: str = "input",
) -> WorkItem:
    raw = text.encode("utf-8")
    canonical, warnings = normalise_text(raw)
    caps = settings.intake
    spans = split_segments(canonical, max_segment_chars=caps.max_segment_chars)
    extra: list[ParseWarning] = []
    truncated = False
    if len(spans) > caps.max_segments:
        head = caps.max_segments // 2
        spans = spans[:head] + spans[-(caps.max_segments - head) :]
        extra.append(ParseWarning(code="segments_cut", location="body"))
        truncated = True
    content_hash = hashlib.sha256(raw).hexdigest()
    raw_dir = Path(settings.data_dir) / "raw"
    raw_file = _store(raw_dir, content_hash, raw)
    canonical_file = _store(raw_dir, f"{content_hash}.canonical.txt", canonical.encode())
    segments = tuple(
        Segment(
            id=f"s{index}",
            kind=SegmentKind.VISIBLE,
            location="body",
            range=CharRange(start=start, end=end),
            text=canonical[start:end],
        )
        for index, (start, end) in enumerate(spans, start=1)
    )
    return WorkItem(
        id=new_ulid(),
        channel=channel,
        source_ref=source_ref,
        received_at=utc_now(),
        content_hash=content_hash,
        idempotency_key=hashlib.sha256(raw + b"\x00" + channel.value.encode()).hexdigest(),
        subject=title,
        canonical_text=CanonicalTextRef(
            path=str(canonical_file),
            sha256=hashlib.sha256(canonical.encode()).hexdigest(),
            length_chars=len(canonical),
        ),
        segments=segments,
        parse_warnings=(*warnings, *extra),
        detectors=DetectorStatus.NOT_BUILT,
        repo_id=repo_id,
        raw_path=str(raw_file),
        truncated=truncated,
    )
