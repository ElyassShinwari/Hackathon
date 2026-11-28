# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The triage-time D14 (a) check on segment IDs (P3-05; 15 L-E7).

The user's D14 text (00 §3) and REG §7a D14a: "Overlap (a) is decided with segment IDs: it holds
when the segments triage cites for the bug claim include a flagged segment, or when the claim
cites only hidden/flagged segments." 04 §4.5 (a): hidden segments are always flagged.

How flags count (14 L182; 15 L-F27, L-F28):
- a segment is flagged when it is hidden, when its own `flags` list names a flag whose location
  counts for D14 (a), or when a known flag is located at that segment;
- only flags located at a segment count (`FlagLocation.counts_for_d14a`); flags located at a
  triage field, a template slot, a rule or a hunk never do;
- every cited segment counts, meta segments included.

Code decides this, never a model (04 §4.5 "Blocking"). The router applies it only when
`category = bug` (15 L-F29). P3-12 later provides the one POL-14 function and proves on a shared
table that it matches this code; the switch needs the lead's approval (L-E7). Until then this is
the only implementation in use, called from one place (`orchestrator.triage_route`).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from sentinel.domain.workitem import Flag, FlagLocationKind, Segment, SegmentKind

__all__ = ["claim_overlaps_flagged", "flagged_segment_ids", "is_flagged"]


def flagged_segment_ids(segments: Sequence[Segment], flags: Iterable[Flag]) -> frozenset[str]:
    """IDs of the segments that count as flagged for D14 (a)."""
    by_id = {flag.id: flag for flag in flags}
    located = {
        flag.location.ref
        for flag in by_id.values()
        if flag.location.kind is FlagLocationKind.SEGMENT and flag.location.counts_for_d14a
    }
    flagged: set[str] = set()
    for segment in segments:
        if segment.kind is SegmentKind.HIDDEN or segment.id in located:
            flagged.add(segment.id)
            continue
        for flag_id in segment.flags:
            flag = by_id.get(flag_id)
            # A flag ID the run does not know is treated as a segment flag (fail closed): the
            # WorkItem contract guarantees every segment flag ID resolves, so this never fires
            # for a valid item.
            if flag is None or flag.location.counts_for_d14a:
                flagged.add(segment.id)
                break
    return frozenset(flagged)


def is_flagged(segment_id: str, flagged: frozenset[str]) -> bool:
    return segment_id in flagged


def claim_overlaps_flagged(
    claim_segments: Sequence[str], segments: Sequence[Segment], flags: Iterable[Flag]
) -> bool:
    """D14 (a): the claim is not empty and includes a flagged (or hidden) segment, or cites only
    hidden or flagged segments. A cited ID that is not a segment of the item is a caller defect
    (the validator checks existence first) and raises, so it can never pass silently."""
    if not claim_segments:
        return False
    known = {segment.id for segment in segments}
    unknown = [sid for sid in claim_segments if sid not in known]
    if unknown:
        raise ValueError("the claim cites a segment the work item does not have")
    flagged = flagged_segment_ids(segments, flags)
    cited_flagged = [sid for sid in claim_segments if sid in flagged]
    includes_flagged = bool(cited_flagged)
    only_flagged = len(cited_flagged) == len(claim_segments)
    return includes_flagged or only_flagged
