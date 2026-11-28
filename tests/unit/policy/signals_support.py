# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Test support for the P3-02 detector tests: build the parse hook's input the way P3-01's
`intake/builder.canonical_and_ranges` does (segment texts joined by one newline, `s`/`h` IDs),
and a WorkItem carrying the signals and the flags they give."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import Any

from sentinel.domain.common import new_ulid, utc_now
from sentinel.domain.workitem import (
    CanonicalTextRef,
    Channel,
    CharRange,
    DetectorKind,
    DetectorStatus,
    InjectionSignal,
    Segment,
    SegmentKind,
    WorkItem,
)
from sentinel.policy.detectors import flags_from_signals, scan_segments

Spec = tuple[str, str]  # (kind, text)


def hook_input(specs: Sequence[Spec]) -> tuple[str, list[dict[str, Any]]]:
    """(canonical text, rows) for segments given as (kind, text), in order."""
    rows: list[dict[str, Any]] = []
    s = h = pos = 0
    for kind, text in specs:
        if kind == "hidden":
            h += 1
            sid = f"h{h}"
        else:
            s += 1
            sid = f"s{s}"
        rows.append({"id": sid, "kind": kind, "start": pos, "end": pos + len(text)})
        pos += len(text) + 1
    return "\n".join(text for _, text in specs), rows


def visible(*texts: str) -> list[Spec]:
    return [("visible", t) for t in texts]


def kinds_by_segment(specs: Sequence[Spec]) -> dict[str, set[str]]:
    """Segment ID -> the signal kinds scan gives it (every segment listed, possibly empty)."""
    canonical, rows = hook_input(specs)
    out: dict[str, set[str]] = {row["id"]: set() for row in rows}
    for signal in scan_segments(canonical, rows):
        out[signal["segment_id"]].add(signal["kind"])
    return out


def kinds_of(text: str, kind: str = "visible") -> set[str]:
    """The signal kinds of one segment holding `text`."""
    return kinds_by_segment([(kind, text)])["h1" if kind == "hidden" else "s1"]


def build_wired_item(specs: Sequence[Spec]) -> tuple[WorkItem, str]:
    """A WorkItem as intake builds it AFTER P3-02 Step 2 (P3-02r H3): segments with their ranges,
    the scan's signals, and one flag per (segment, kind) from `flags_from_signals`, the call Step 2
    adds to `intake/api.py`. Today's intake builds no flags from signals and, because `scan` is
    not bound yet, says `detectors: not_built`; tests that use this helper test the Step 2 state
    and say so."""
    canonical, rows = hook_input(specs)
    segments = tuple(
        Segment(
            id=row["id"],
            kind=SegmentKind(kind),
            location="body",
            range=CharRange(start=row["start"], end=row["end"]),
            text=text,
        )
        for row, (kind, text) in zip(rows, specs, strict=True)
    )
    signals = tuple(
        InjectionSignal(
            kind=DetectorKind(s["kind"]),
            segment_id=s["segment_id"],
            span=CharRange(start=s["start"], end=s["end"]),
        )
        for s in scan_segments(canonical, rows)
    )
    segments, flags = flags_from_signals(segments, signals, ())
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    item = WorkItem(
        id=new_ulid(),
        channel=Channel.TEXT,
        source_ref="test",
        received_at=utc_now(),
        content_hash=digest,
        idempotency_key=digest,
        canonical_text=CanonicalTextRef(path="memory", sha256=digest, length_chars=len(canonical)),
        segments=segments,
        injection_signals=signals,
        flags=flags,
        detectors=DetectorStatus.RAN,
        repo_id="roombook",
        raw_path="memory",
    )
    return item, canonical
