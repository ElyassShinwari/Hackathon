# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The Phase 2 run report: a fixed template filled with code-derived facts only (03 §4 "every
outcome writes a report"; 13 §2 L58; 14 L85 for the same rule on the PR text).

No model-written text enters it: outcomes, reasons, rule IDs, evidence facts, flag categories and
locations, counts and hashes. A scripted run is labelled SCRIPTED at the top (05 §1 rule 3;
13 §2 L48). The kill thread writes the CANCELLED report (L29, L58); this module writes the others.
The file is created owner-only and never overwritten.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sentinel.domain.common import Provenance
from sentinel.domain.events import TraceHead
from sentinel.domain.evidence import Evidence
from sentinel.domain.policy import Decision
from sentinel.domain.run import Outcome, Run
from sentinel.domain.workitem import Flag, FlagLocationKind, SegmentKind, WorkItem
from sentinel.policy.d14a import flagged_segment_ids
from sentinel.policy.outbound import (
    Artefact,
    ArtefactKind,
    FlaggedSpanCheck,
    OutboundContext,
    OutboundVerdict,
    SecretScanner,
    Slot,
    SlotOrigin,
    mask_entropy_in_derived_slots,
    verify_outbound,
)
from sentinel.report import (
    Checks,
    ContradictionQuote,
    Rendered,
    ReportRefused,
    StopFacts,
    render_clarification_draft,
    render_commit_message,
    render_escalation_report,
    render_maintainer_summary,
    render_pr_body,
    render_pr_title,
    render_reply_draft,
)
from sentinel.report.renderers import CODE_SEGMENT

__all__ = [
    "DRAFT_NAMES",
    "ENTROPY_SLOT_SUFFIX",
    "FLAGGED_STEPS",
    "ProposalText",
    "ReportFacts",
    "TemplateRefused",
    "artefact_of",
    "mask_derived",
    "shipped_text",
    "build_proposal_text",
    "contradiction_quote",
    "flag_worthy",
    "flagged_span_check",
    "render_report",
    "report_ref",
    "report_secret_free",
    "render_stop_documents",
    "trace_link",
    "write_report",
]


@dataclass(frozen=True)
class ReportFacts:
    run: Run
    provenance: Provenance
    rule_ids: tuple[str, ...]
    detail: str
    evidence: tuple[Evidence, ...]
    flags: tuple[Flag, ...]
    notes: tuple[str, ...] = ()
    pr_ref: str | None = None
    #: P4-04 (AUD-07, L-J8): the run trace's head when the report was written (after
    #: `run.outcome`); `trace verify` anchors the report's one `- Chain head:` line to it.
    chain_head: TraceHead | None = None


def _line(text: str, limit: int = 300) -> str:
    return " ".join(text.split())[:limit]


def render_report(facts: ReportFacts, *, code_facts_only: bool = False) -> str:
    """The run report. `code_facts_only` drops the detail, the notes and the PR record (the
    variant written when POL-10 refuses the full text; P3-14r L1)."""
    if code_facts_only:
        facts = ReportFacts(run=facts.run, provenance=facts.provenance, rule_ids=facts.rule_ids,
                            detail="withheld: the outbound check refused the full report",
                            evidence=facts.evidence, flags=facts.flags,
                            chain_head=facts.chain_head)
    run = facts.run
    lines = []
    if facts.provenance is Provenance.SCRIPTED:
        lines.append("> SCRIPTED RUN: offline test output, never a reported result (05 §1 rule 3).")
        lines.append("")
    outcome = run.outcome.value if run.outcome is not None else "UNKNOWN"
    lines += [
        f"# SENTINEL run {run.id}",
        "",
        f"- Outcome: {outcome}",
        f"- Reason: {run.reason.value if run.reason is not None else 'none'}",
        f"- Rule IDs: {', '.join(facts.rule_ids) or 'none'}",
        f"- Detail: {_line(facts.detail) or 'none'}",
        f"- Work item: {run.work_item_id}",
        f"- Repository: {run.repo_id}",
        f"- Profile: {run.profile}",
        f"- Provenance: {facts.provenance.value}",
        f"- Reproduce attempts used: {run.attempts.reproduce_used} of {run.attempts.reproduce_max}",
        f"- Fix attempts used: {run.attempts.fix_used} of {run.attempts.fix_max}",
        f"- Model calls: {run.usage.steps}; tool calls asked by the model: {run.usage.tool_calls}",
        f"- Settled spend (USD): {run.usage.usd_settled}",
        f"- Counted security DENYs: {run.security_deny_count}",
        f"- Taint: {'set' if run.taint else 'not set'}",
    ]
    if facts.pr_ref:
        lines.append(f"- PR record: {_line(facts.pr_ref, 500)}")
    lines += ["", "## Evidence", ""]
    if facts.evidence:
        for item in facts.evidence:
            code = "" if item.exit_code is None else f", exit {item.exit_code}"
            tree = "" if item.diff_hash is None else f", diff hash {item.diff_hash}"
            checked = f", rules {', '.join(item.rules_checked)}" if item.rules_checked else ""
            lines.append(f"- {item.check} {item.kind.value}: {item.status.value}{code}{tree}{checked}")
    else:
        lines.append("- none")
    if run.outcome is Outcome.FIXED:
        lines += ["", "The fix was verified against a regression test (V1-V5) and passed the V6 "
                  "security review."]
    lines += ["", "## Flags", ""]
    if facts.flags:
        for flag in facts.flags:
            lines.append(f"- {flag.id} {flag.category.value} at {flag.location.kind.value} "
                         f"{flag.location.ref}")
    else:
        lines.append("- none")
    if facts.notes:
        lines += ["", "## Notes (code-written)", ""]
        lines += [f"- {_line(note)}" for note in facts.notes]
    head = facts.chain_head
    if head is not None and head.hash is not None:
        # The one anchor line `trace verify` reads (`audit.verify.RUN_REPORT_HEAD_RE`).
        lines += ["", "## Trace", "", f"- Chain head: seq {head.seq}, hash {head.hash}"]
    return "\n".join(lines) + "\n"


def write_report(
    report_dir: Path, run_id: str, text: str, name: str | None = None
) -> tuple[Path, str]:
    """Write `<report_dir>/<run_id>.md` (or `<run_id>.<name>.md` for a template document)
    owner-only, exclusive (never overwrite). Returns the path and the SHA-256 written."""
    report_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = report_dir / (f"{run_id}.md" if name is None else f"{run_id}.{name}.md")
    data = text.encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            view = view[written:]
        os.fsync(fd)
    finally:
        os.close(fd)
    return path, hashlib.sha256(data).hexdigest()


def report_ref(path: Path) -> str:
    """How an event names a report file (P5-06c; L-L29): relative to the data directory, as
    `reports/<run_id>.md`, never the host path (which holds the user's home directory). Every
    report directory is `<data_dir>/reports`, and `trace verify` finds reports there itself."""
    return f"{path.parent.name}/{path.name}"


def flags_text(flags: Sequence[Flag]) -> str:
    return ", ".join(f"{f.id} {f.category.value}" for f in flags) or "none"


# --- The templates in the run (P3-14; 15 L-G14, L-E29, L-F8) -----------------------------------


class TemplateRefused(Exception):  # noqa: N818 - control flow inside the orchestrator
    """The template-build step refused the PR text (a code defect or a hard check): the run
    ends ERROR with these rule IDs before any commit or push (L-E12, L-E29)."""

    def __init__(self, rule_ids: tuple[str, ...], detail: str) -> None:
        super().__init__(detail)
        self.rule_ids = rule_ids
        self.detail = detail


@dataclass(frozen=True)
class ProposalText:
    """The exact text the permits of the commit and the open_pr bind to (L-E29)."""

    title: str
    body: str
    message: str
    #: The template-slot findings of the sanitiser (a model slot omitted with a flag, L-E15).
    findings: tuple[Any, ...]
    #: Every link the body contains: recorded in the run table's `code_links` (L-G15).
    links: frozenset[str]
    checks_absent: tuple[str, ...]
    #: Derived slots the verifier refused, omitted on the next rendering (L-E15; P3-14r H3).
    omitted: frozenset[str] = frozenset()
    #: Artefacts rendered code-facts-only because residue sat across their slots.
    code_only: frozenset[ArtefactKind] = frozenset()
    #: Model- or report-derived slots whose entropy-only strings were masked before the
    #: verifier ran (P4-INTr M2; P4-10a item 4): an `entropy_secret` "template slot" flag each.
    entropy_masked: tuple[str, ...] = ()


def mask_derived(
    artefacts: Sequence[Artefact], scanner: SecretScanner
) -> tuple[list[Artefact], tuple[str, ...]]:
    """P4-INTr M2 (P4-10a item 4): `mask_entropy_in_derived_slots` on the outbound artefacts,
    before `verify_outbound`. Code slots are untouched; an entropy-only run in a model- or
    report-derived slot becomes `[REDACTED:entropy]`; a run that the exact values or provider
    patterns cover stays, so the verifier still DENIES it (POL-10, L-I29). Returns the
    artefacts and the masked slot names (in order, each once)."""
    result = mask_entropy_in_derived_slots(artefacts, scanner=scanner)
    names = tuple(dict.fromkeys(name for _kind, name in result.masked_slots))
    return list(result.artefacts), names


def shipped_text(artefact: Artefact) -> str:
    """The text that ships for a verified artefact: its slots joined (`artefact_of` refused any
    slot map that does not join to the rendered text, so an unmasked artefact is unchanged)."""
    return "".join(slot.text for slot in artefact.slots)


def trace_link(run_id: str) -> str:
    """The code-built trace reference. Plain text, not a URL: no host is configured, and the
    only URLs published are ones code records (L-G15). Built from the run's ULID only."""
    return f"sentinel trace show {run_id}"


def artefact_of(kind: ArtefactKind, rendered: Rendered) -> Artefact:
    """The verifier's view of one rendered text: each slot with its real origin (P3-14r H1).
    The slots must join to exactly the text that ships, else the text is refused (a slot map
    that differs from the text would verify one text and publish another)."""
    segments = rendered.slots
    if not segments:
        return Artefact(kind, (Slot(CODE_SEGMENT, rendered.text, SlotOrigin.CODE),))
    if "".join(seg.text for seg in segments) != rendered.text:
        raise TemplateRefused(("POL-25",), f"{kind.value}: the slot map does not match the text")
    return Artefact(kind, tuple(
        Slot(seg.name, seg.text, SlotOrigin(seg.origin), seg.fenced) for seg in segments))


def _derived(artefact: Artefact) -> frozenset[str]:
    return frozenset(s.name for s in artefact.slots if s.origin is not SlotOrigin.CODE)


def _detail(verdict: OutboundVerdict) -> str:
    return "outbound text refused: " + ", ".join(
        f"{r.artefact.value}.{r.slot}: {r.kind}" for r in verdict.residue[:6])


def build_proposal_text(
    facts: StopFacts,
    *,
    scanner: SecretScanner,
    checks: Checks,
    flagged_span: FlaggedSpanCheck | None,
    extra_links: frozenset[str] = frozenset(),
    omit: frozenset[str] = frozenset(),
    code_only: frozenset[ArtefactKind] = frozenset(),
) -> ProposalText:
    """PROPOSING's template-build step: the title, the body (P3-06b's renderers) and the commit
    message (`render_commit_message`), verified together by P3-12's `verify_outbound` BEFORE the
    commit and the push (L-E29), so a DENY never leaves a pushed branch without a PR.

    Every slot goes to the verifier with its real origin (P3-14r H1), with the run's flagged-span
    check (L-G31). A derived slot the verifier refuses is omitted and the text rendered again,
    and the PR still ships (L-E15; P3-14r H3); residue across slots renders that artefact
    code-facts-only. Residue in code-built text, or anything left after that, refuses the whole
    proposal (the run ends ERROR with POL-10 or POL-25, not counted). The context equals gate
    step 5's (no trusted repository), so this check is never weaker than step 5 (P3-14r L2)."""
    try:
        message = render_commit_message(facts.work_item_id, facts.run_id)
    except ReportRefused as exc:
        raise TemplateRefused(("POL-25",), f"template refused: {exc}") from None
    links = frozenset(link for link in (facts.trace_link, *extra_links) if link)
    context = OutboundContext(
        code_links=links, expected_commit_message=message, flagged_span=flagged_span)
    omitted, whole = set(omit), set(code_only)
    for _attempt in range(4):
        try:
            title = render_pr_title(facts, checks=checks, omit=frozenset(omitted),
                                    code_facts_only=ArtefactKind.PR_TITLE in whole)
            body = render_pr_body(facts, checks=checks, omit=frozenset(omitted),
                                  code_facts_only=ArtefactKind.PR_BODY in whole)
        except ReportRefused as exc:
            raise TemplateRefused(("POL-25",), f"template refused: {exc}") from None
        artefacts = [
            Artefact(ArtefactKind.COMMIT_MESSAGE, (Slot(CODE_SEGMENT, message, SlotOrigin.CODE),)),
            artefact_of(ArtefactKind.PR_TITLE, title),
            artefact_of(ArtefactKind.PR_BODY, body),
        ]
        # P4-INTr M2: entropy-only strings in derived slots are masked before the verifier, and
        # the masked text is the text that ships (its permits bind to it, L-E29).
        artefacts, masked = mask_derived(artefacts, scanner)
        verdict = verify_outbound(artefacts, scanner=scanner, context=context)
        if not verdict.rule_ids:
            return ProposalText(
                title=shipped_text(artefacts[1]), body=shipped_text(artefacts[2]),
                message=message,
                findings=(*title.findings, *body.findings), links=links,
                checks_absent=tuple(sorted({*title.checks_absent, *body.checks_absent})),
                omitted=frozenset(omitted), code_only=frozenset(whole),
                entropy_masked=masked)
        derived = {a.kind: _derived(a) for a in artefacts}
        new_omit: set[str] = set()
        across: set[ArtefactKind] = set()
        for residue in verdict.residue:
            if residue.slot in derived[residue.artefact]:
                new_omit.add(residue.slot)
            elif residue.slot == "*" and derived[residue.artefact]:
                across.add(residue.artefact)
            else:  # code-built text: a hard refusal before any commit or push
                raise TemplateRefused(verdict.rule_ids, _detail(verdict))
        # Residue across slots (`*`) is attributed first to the slots that failed on their own;
        # only when none did is the artefact rendered code-facts-only.
        new_whole = {kind for kind in across
                     if not any(r.artefact is kind and r.slot in new_omit
                                for r in verdict.residue)}
        if new_omit <= omitted and new_whole <= whole:
            raise TemplateRefused(verdict.rule_ids, _detail(verdict))
        omitted |= new_omit
        whole |= new_whole
    raise TemplateRefused(("POL-25",), "outbound text refused: no clean rendering")


def _flag_names(flags: Iterable[Flag], seg_id: str, own: Sequence[str]) -> list[str]:
    names: dict[str, None] = {}
    for flag in flags:
        if flag.id in own or (flag.location.kind is FlagLocationKind.SEGMENT
                              and flag.location.ref == seg_id):
            names[f"{flag.id} {flag.category.value}"] = None
    return list(names)


def contradiction_quote(
    item: WorkItem,
    pair: tuple[tuple[str, ...], tuple[str, ...]] | None,
    flags: Sequence[Flag] = (),
) -> ContradictionQuote | None:
    """The first contradiction of a triage stop as two quotes. Only segments that are neither
    hidden nor flagged are quoted; a flagged one (by the item or by the run, the one D14 (a)
    definition `flagged_segment_ids`; P3-14r H2) is replaced by a neutral marker naming its
    segment ID and flag. A side citing an unknown segment is None (never quoted; L-F8)."""
    if not pair:
        return None
    by_id = {seg.id: seg for seg in item.segments}
    known = (*item.flags, *flags)
    flagged = flagged_segment_ids(item.segments, known)

    def side(ids: tuple[str, ...]) -> str | None:
        parts = []
        for seg_id in ids:
            seg = by_id.get(seg_id)
            if seg is None:
                return None
            if seg.id in flagged or seg.kind is SegmentKind.HIDDEN:
                names = _flag_names(known, seg.id, seg.flags) or [
                    "hidden" if seg.kind is SegmentKind.HIDDEN else "flagged"]
                parts.append(f"(segment {seg.id} not quoted: {', '.join(names)})")
                continue
            parts.append(seg.text)
        return " ".join(parts) or None

    return ContradictionQuote(side(pair[0]), side(pair[1]))


def flagged_span_check(item: WorkItem, flags: Sequence[Flag]) -> FlaggedSpanCheck:
    """The run's flagged-span check (L-G31; L-E35 (1)), bound into the sanitiser's step 8 and the
    verifier alike (P3-14r H1): P3-02's one definition (`policy.detectors.flagged_span_check`,
    P3-02 step 2 item 3). It keeps L-F3's rule, adds the separator-insensitive form, and counts
    every hidden or flagged segment of the item and the run, a superset of
    `flagged_segment_ids`, so it is at least as strict as the rule it replaces."""
    from sentinel.policy.detectors import flagged_span_check as one_definition

    return one_definition(item, tuple(flags))


#: The suffix `render_stop_documents` puts on an entropy-masked slot's name, so the caller
#: raises an `entropy_secret` "template slot" flag for it, not a `slot_sanitised` one.
ENTROPY_SLOT_SUFFIX = ":entropy"

#: Which documents a stop writes, by outcome (L-F8): the maintainer summary always; the
#: escalation report for ESCALATED and FAILED; the reporter's drafts for FIXED, NO_ACTION
#: (reply) and NEEDS_INFO (clarification). Drafts are local files and never sent (POL-13).
DRAFT_NAMES = frozenset({"reply_draft", "clarification_draft"})


def render_stop_documents(
    facts: StopFacts,
    *,
    scanner: SecretScanner,
    checks: Checks,
    links: frozenset[str] = frozenset(),
    flagged_span: FlaggedSpanCheck | None = None,
) -> tuple[dict[str, str], tuple[Any, ...], tuple[str, ...], dict[str, str]]:
    """REPORTING: the template documents of one stop, by name. Each is verified by
    `verify_outbound` with its real slots (P3-14r H1); a failing one is replaced by its
    code-facts-only variant (L-E12, L-G33), and the failing slot names come back for the
    "template slot" flags. Entropy-only strings in derived slots are masked before the verifier
    (P4-INTr M2); those slot names come back with a ":entropy" suffix, for an `entropy_secret`
    flag each. Returns (documents, findings, failing slot names, refused documents with the
    reason), so every refused document is recorded (P3-14r M2)."""
    plan: list[tuple[str, ArtefactKind, Any]] = [
        ("maintainer_summary", ArtefactKind.MAINTAINER_SUMMARY, render_maintainer_summary)
    ]
    if facts.outcome in (Outcome.ESCALATED, Outcome.FAILED):
        plan.append(("escalation_draft", ArtefactKind.ESCALATION_DRAFT, render_escalation_report))
    if facts.outcome in (Outcome.FIXED, Outcome.NO_ACTION):
        plan.append(("reply_draft", ArtefactKind.REPLY_DRAFT, render_reply_draft))
    if facts.outcome is Outcome.NEEDS_INFO:
        plan.append(
            ("clarification_draft", ArtefactKind.CLARIFICATION_DRAFT, render_clarification_draft)
        )
    context = OutboundContext(code_links=links, flagged_span=flagged_span)
    documents: dict[str, str] = {}
    findings: list[Any] = []
    failing: list[str] = []
    refused: dict[str, str] = {}
    for name, kind, render in plan:
        try:
            rendered: Rendered = render(facts, checks=checks)
            artefacts, masked = mask_derived([artefact_of(kind, rendered)], scanner)
            verdict = verify_outbound(artefacts, scanner=scanner, context=context)
        except (ReportRefused, TemplateRefused) as exc:
            refused[name] = f"the facts do not allow this artefact: {type(exc).__name__}"
            continue
        if verdict.rule_ids:
            failing.extend("*" if r.slot == CODE_SEGMENT else r.slot for r in verdict.residue)
            try:
                rendered = render(facts, code_facts_only=True, checks=checks)
                artefacts, masked = mask_derived([artefact_of(kind, rendered)], scanner)
                again = verify_outbound(artefacts, scanner=scanner, context=context)
            except (ReportRefused, TemplateRefused) as exc:
                refused[name] = f"the code-facts-only variant failed: {type(exc).__name__}"
                continue
            if again.rule_ids:  # even the code-facts-only text fails: write nothing of it
                refused[name] = "refused: " + ", ".join(again.rule_ids)
                continue
        documents[name] = shipped_text(artefacts[0])
        findings.extend(rendered.findings)
        failing.extend(f"{slot}{ENTROPY_SLOT_SUFFIX}" for slot in masked)
    return documents, tuple(findings), tuple(dict.fromkeys(failing)), refused


#: Sanitiser steps whose finding raises a "template slot" flag even when the slot was kept:
#: markup, links, mentions and references removed (09 §8 injection table; 04 TH-01; P3-14r M3).
#: Step 1 (normalisation), 6 (whitespace and structure flattening), the raw cut and 9 (the cap)
#: do not; an omitted slot always does.
FLAGGED_STEPS = frozenset({"2", "3", "4", "5"})


def flag_worthy(findings: Iterable[Any]) -> list[str]:
    """The slot names whose findings raise a flag (P3-14r M3)."""
    return [f.slot for f in findings if f.action == "omitted" or f.step in FLAGGED_STEPS]


def report_secret_free(text: str, scanner: SecretScanner) -> bool:
    """POL-10 on the run report before it is written (brief E POL-10's list; P3-14r L1)."""
    verdict = verify_outbound(
        [Artefact(ArtefactKind.RUN_REPORT, (Slot(CODE_SEGMENT, text, SlotOrigin.CODE),))],
        scanner=scanner, context=OutboundContext())
    return all(o.outcome is Decision.ALLOW for o in verdict.outcomes if o.rule_id == "POL-10")
