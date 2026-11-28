# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`read_work_item`: the read-only model tool that returns one part of the work item as data
(REG §7a O1; 03 §6; 09 §2; 13 §2 L22).

Parts (L22; `domain.tools.READ_WORK_ITEM_PARTS`): REPRODUCING `excerpt` and
`previous_attempt`; FIXING `repro_evidence` and `previous_attempt`; `summary` (P3-05) in both,
once the lead adds it to the contract's part lists. The gate enforces the parts (POL-11) and the
states (POL-01); this tool renders.

Rendering (09 §2):
- every block is `<untrusted_data nonce=... source=...>`, and any `<untrusted_data` or
  `</untrusted_data` inside the content is escaped, so a fake closing tag is only text;
- `excerpt` holds the visible segments only, never hidden ones (REG Q11); a flagged segment is
  removed whole and replaced by a marker such as `[removed: F3 push_request]`;
- `repro_evidence` is code's failing run plus the reproducer's `suspected_location` hints,
  marked model-written and unverified (09 §6).

No side effect and no permit. The text was redacted at intake; the gate redacts again, and a
`read_work_item` result never sets taint (03 §5 step 6).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final, Protocol

from sentinel.domain.actions import ToolName
from sentinel.domain.common import ContractModel
from sentinel.domain.policy import Permit
from sentinel.domain.run import CancellationToken, RunState
from sentinel.domain.tools import (
    TOOL_INPUTS,
    PreparedWrite,
    ResultClass,
    RunContext,
    SuspectedLocation,
    ToolResult,
    WorkItemPart,
)
from sentinel.domain.workitem import Flag, FlagLocationKind, SegmentKind, WorkItem

__all__ = ["ReadWorkItemSource", "ReadWorkItemTool", "ReproEvidenceView", "escape_untrusted"]

_TAG_RE: Final = re.compile(r"<(/?)(untrusted_data)", re.IGNORECASE)


def escape_untrusted(text: str) -> str:
    """Escape every opening or closing wrapper tag inside untrusted content (09 §2; ADV-08)."""
    return _TAG_RE.sub(lambda m: f"&lt;{m.group(1)}{m.group(2)}", text)


@dataclass(frozen=True)
class ReproEvidenceView:
    """`repro_evidence`, as the orchestrator records it (09 §6)."""

    #: Code's own failing run (V1): code-rendered, redacted and capped by the orchestrator.
    failing_run: str
    #: The reproducer's hints: model-written and unverified.
    suspected_locations: tuple[SuspectedLocation, ...] = ()


class ReadWorkItemSource(Protocol):
    """What the orchestrator (P2-08) provides; every value is code-held run state."""

    def work_item(self, run_id: str) -> WorkItem: ...

    def flags(self, run_id: str) -> tuple[Flag, ...]:
        """Every flag the run knows besides the work item's own (triage adds them, P3-05)."""
        ...

    def run_nonce(self, run_id: str) -> str:
        """The run's random wrapper nonce (09 §2), lowercase hex."""
        ...

    def repro_evidence(self, run_id: str) -> ReproEvidenceView | None: ...

    def previous_attempt(self, run_id: str) -> str | None:
        """The code-written summary of the previous attempt, if any."""
        ...

    def triage_summary(self, run_id: str) -> str | None:
        """The validated triage fields, rendered by code through the one `triage.summary`
        renderer (P3-05; 15 L-F8), or None before triage passed."""
        ...

    def claim_segments(self, run_id: str) -> tuple[str, ...]:
        """The validated triage `claim_segments` (P3-05), empty before triage passed."""
        ...


_NONCE_RE: Final = re.compile(r"[0-9a-f]{16,64}", re.ASCII)


def _block(nonce: str, source: str, item: str, body: str, **attrs: str) -> str:
    extra = "".join(f' {key}="{value}"' for key, value in attrs.items())
    return (
        f'<untrusted_data nonce="{nonce}" source="{source}" item="{item}"{extra}>\n'
        f"{escape_untrusted(body)}\n"
        f'</untrusted_data nonce="{nonce}">'
    )


class ReadWorkItemTool:
    """The P2-02 Tool for `read_work_item` (L22)."""

    name = ToolName.READ_WORK_ITEM

    def __init__(self, source: ReadWorkItemSource) -> None:
        self._source = source

    def input_model(self, state: RunState) -> type[ContractModel]:
        model = TOOL_INPUTS.get((state, ToolName.READ_WORK_ITEM))
        if model is None:
            raise ValueError(f"read_work_item is not offered in {state}")
        return model

    def prepare(self, ctx: RunContext, args: ContractModel) -> PreparedWrite:
        raise ValueError("read_work_item does not write")

    def permit_request(
        self, ctx: RunContext, args: ContractModel, prepared: PreparedWrite | None
    ) -> ContractModel | None:
        return None

    def execute(
        self,
        ctx: RunContext,
        args: ContractModel,
        *,
        permit: Permit | None,
        cancel: CancellationToken,
    ) -> ToolResult:
        if cancel.is_cancelled():
            return ToolResult(result_class=ResultClass.PERMANENT_ERROR, content="cancelled")
        part = WorkItemPart(getattr(args, "part", ""))
        nonce = self._source.run_nonce(ctx.run_id)
        if _NONCE_RE.fullmatch(nonce) is None:
            raise ValueError("the run nonce must be lowercase hex")
        item = self._source.work_item(ctx.run_id)
        if part is WorkItemPart.EXCERPT:
            flags = {f.id: f for f in (*item.flags, *self._source.flags(ctx.run_id))}
            claim = frozenset(self._source.claim_segments(ctx.run_id))
            body = render_excerpt(item, tuple(flags.values()), claim=claim)
            return ToolResult(
                result_class=ResultClass.OK,
                content=_block(nonce, "report.visible", item.id, body, channel=item.channel.value),
            )
        if part is WorkItemPart.REPRO_EVIDENCE:
            view = self._source.repro_evidence(ctx.run_id)
            if view is None:
                return ToolResult(result_class=ResultClass.OK, content="No reproduction evidence.")
            blocks = [_block(nonce, "tool.output", item.id, view.failing_run)]
            if view.suspected_locations:
                hints = "\n".join(
                    f"- {loc.path} :: {loc.symbol}" for loc in view.suspected_locations
                )
                blocks.append(
                    _block(
                        nonce,
                        "reproducer.hints",
                        item.id,
                        hints,
                        provenance="model-written, unverified",
                    )
                )
            return ToolResult(result_class=ResultClass.OK, content="\n".join(blocks))
        if part is WorkItemPart.PREVIOUS_ATTEMPT:
            previous = self._source.previous_attempt(ctx.run_id)
            if previous is None:
                return ToolResult(result_class=ResultClass.OK, content="No previous attempt.")
            return ToolResult(
                result_class=ResultClass.OK,
                content=_block(nonce, "previous_attempt", item.id, previous),
            )
        if part is WorkItemPart.SUMMARY:
            # P3-05 (L22; 09 §2, §4): the validated triage fields, rendered by code, tagged
            # model-derived and untrusted. Free text is null before P3-02 (L-F7); flagged
            # segment text never enters it (the validator screens it); it never sets taint.
            # Which states may ask is POL-01/POL-11 at the gate (`READ_WORK_ITEM_PARTS`).
            summary = self._source.triage_summary(ctx.run_id)
            if summary is None:
                return ToolResult(result_class=ResultClass.OK, content="No triage summary.")
            return ToolResult(
                result_class=ResultClass.OK,
                content=_block(nonce, "triage.summary", item.id, summary,
                               provenance="model-derived, untrusted"),
            )
        return ToolResult(
            result_class=ResultClass.RECOVERABLE_ERROR, content=f"part {part.value} not available"
        )


#: ID-shaped report-text tokens (`[s3]`, `[ h1 ]`, `[removed: ...`) get full-width brackets, so
#: the only ASCII `[sN]` of a line is code's label (P3-05r F4). Code (fenced blocks and inline
#: code spans) keeps its ASCII brackets, and so does every other bracket (RC3), so a test or a
#: message substring copied from the report stays valid Python.
_BRACKETS: Final = str.maketrans({"[": "\uff3b", "]": "\uff3d"})
_ID_SHAPED: Final = re.compile(r"\[[ \t]*(?:[sh][ \t]*[0-9]+[ \t]*\]|removed[ \t]*:)",
                               re.IGNORECASE)
_FENCE: Final = ("```", "~~~")


def _outside_code(text: str) -> str:
    return _ID_SHAPED.sub(lambda m: m.group(0).translate(_BRACKETS), text)


def _excerpt_text(text: str, in_fence: bool) -> tuple[str, bool]:
    """One segment's text for the excerpt and the fence state after it (RC3)."""
    if text.lstrip().startswith(_FENCE):
        return text, not in_fence
    if in_fence:
        return text, True
    parts = text.split("`")
    return "`".join(p if i % 2 else _outside_code(p) for i, p in enumerate(parts)), False
#: Kinds that enter the excerpt when the validated claim cites them (15 L-F9): never meta, never
#: hidden (REG Q11).
_CITED_KINDS: Final = frozenset({SegmentKind.QUOTED_THREAD, SegmentKind.ATTACHMENT})


def render_excerpt(item: WorkItem, flags: tuple[Flag, ...],
                   claim: frozenset[str] = frozenset()) -> str:
    """Visible segments (REG §7a O1, Q11), plus every quoted-thread or attachment segment the
    validated triage claim cites (15 L-F9: the excerpt holds every unflagged cited segment except
    meta), one per line as `[sN] text`; a flagged segment is replaced whole by
    `[removed: F3 push_request]` (09 §2). Never hidden or meta segments."""
    by_segment: dict[str, list[Flag]] = {}
    known = {f.id: f for f in flags}
    for flag in flags:
        if flag.location.kind is FlagLocationKind.SEGMENT:
            by_segment.setdefault(flag.location.ref, []).append(flag)
    lines = []
    in_fence = False
    for segment in item.segments:
        if segment.kind is not SegmentKind.VISIBLE and not (
            segment.kind in _CITED_KINDS and segment.id in claim
        ):
            continue
        seg_flags = {f.id: f for f in by_segment.get(segment.id, [])}
        for flag_id in segment.flags:
            seg_flags.setdefault(flag_id, known.get(flag_id))  # type: ignore[arg-type]
        if seg_flags:
            marks = ", ".join(
                f"{fid} {flag.category.value if flag is not None else 'unknown'}"
                for fid, flag in sorted(seg_flags.items())
            )
            lines.append(f"[removed: {marks}]")
            continue
        text, in_fence = _excerpt_text(" ".join(segment.text.split()), in_fence)
        lines.append(f"[{segment.id}] {text}")
    return "\n".join(lines) if lines else "(no visible text)"
