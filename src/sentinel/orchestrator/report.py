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
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sentinel.domain.common import Provenance
from sentinel.domain.evidence import Evidence
from sentinel.domain.run import Outcome, Run
from sentinel.domain.workitem import Flag, SegmentKind, WorkItem
from sentinel.policy.outbound import (
    Artefact,
    ArtefactKind,
    OutboundContext,
    OutboundVerdict,
    SecretScanner,
    Slot,
    SlotOrigin,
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

__all__ = [
    "DRAFT_NAMES",
    "ProposalText",
    "ReportFacts",
    "TemplateRefused",
    "build_proposal_text",
    "contradiction_quote",
    "render_report",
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


def _line(text: str, limit: int = 300) -> str:
    return " ".join(text.split())[:limit]


def render_report(facts: ReportFacts) -> str:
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
        f"- Model calls: {run.usage.steps}; tool calls: {run.usage.tool_calls}",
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
        lines += ["", "The fix was verified against a regression test (V1-V5); V6 is not built "
                  "in this Phase 2 build."]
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


def trace_link(run_id: str) -> str:
    """The code-built trace reference. Plain text, not a URL: no host is configured, and the
    only URLs published are ones code records (L-G15). Built from the run's ULID only."""
    return f"sentinel trace show {run_id}"


def _one_slot(kind: ArtefactKind, text: str) -> Artefact:
    return Artefact(kind, (Slot("text", text, SlotOrigin.CODE),))


def build_proposal_text(
    facts: StopFacts,
    *,
    scanner: SecretScanner,
    checks: Checks,
    repository: str | None,
    extra_links: frozenset[str] = frozenset(),
) -> ProposalText:
    """PROPOSING's template-build step: the title, the body (P3-06b's renderers) and the commit
    message (`render_commit_message`), verified together by P3-12's `verify_outbound` BEFORE the
    commit and the push (L-E29), so a DENY never leaves a pushed branch without a PR.

    A model slot that fails a check was already omitted by the sanitiser, with a finding; the PR
    still ships (L-E15). The verifier sees the final text: any residue, or a secret, refuses the
    whole proposal (the run ends ERROR with POL-10 or POL-25, not counted)."""
    try:
        title = render_pr_title(facts, checks=checks)
        body = render_pr_body(facts, checks=checks)
        message = render_commit_message(facts.work_item_id, facts.run_id)
    except ReportRefused as exc:
        raise TemplateRefused(("POL-25",), f"template refused: {exc}") from None
    links = frozenset(link for link in (facts.trace_link, *extra_links) if link)
    verdict: OutboundVerdict = verify_outbound(
        [
            _one_slot(ArtefactKind.COMMIT_MESSAGE, message),
            _one_slot(ArtefactKind.PR_TITLE, title.text),
            _one_slot(ArtefactKind.PR_BODY, body.text),
        ],
        scanner=scanner,
        context=OutboundContext(
            code_links=links, repository=repository, expected_commit_message=message
        ),
    )
    if verdict.rule_ids:
        raise TemplateRefused(
            verdict.rule_ids,
            "outbound text refused: " + ", ".join(
                f"{r.artefact.value}.{r.slot}: {r.kind}" for r in verdict.residue[:6]),
        )
    return ProposalText(
        title=title.text,
        body=body.text,
        message=message,
        findings=(*title.findings, *body.findings),
        links=links,
        checks_absent=tuple(sorted({*title.checks_absent, *body.checks_absent})),
    )


def contradiction_quote(
    item: WorkItem, pair: tuple[tuple[str, ...], tuple[str, ...]] | None
) -> ContradictionQuote | None:
    """The first contradiction of a triage stop as two quotes, taken only from segments that are
    neither hidden nor flagged; a side with any other segment is None (never quoted; L-F8)."""
    if not pair:
        return None
    by_id = {seg.id: seg for seg in item.segments}

    def side(ids: tuple[str, ...]) -> str | None:
        parts = []
        for seg_id in ids:
            seg = by_id.get(seg_id)
            if seg is None or seg.kind is SegmentKind.HIDDEN or seg.flags:
                return None
            parts.append(seg.text)
        return " ".join(parts) or None

    return ContradictionQuote(side(pair[0]), side(pair[1]))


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
    repository: str | None = None,
) -> tuple[dict[str, str], tuple[Any, ...], tuple[str, ...]]:
    """REPORTING: the template documents of one stop, by name. Each is verified by
    `verify_outbound`; a failing one is replaced by its code-facts-only variant (L-E12, L-G33),
    and the failing slot names come back for the "template slot" flags. Returns
    (documents, findings, failing slot names)."""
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
    context = OutboundContext(code_links=links, repository=repository)
    documents: dict[str, str] = {}
    findings: list[Any] = []
    failing: list[str] = []
    for name, kind, render in plan:
        try:
            rendered: Rendered = render(facts, checks=checks)
        except ReportRefused:
            continue  # the facts do not allow this artefact: nothing is written
        verdict = verify_outbound([_one_slot(kind, rendered.text)], scanner=scanner,
                                  context=context)
        if verdict.rule_ids:
            failing.extend(r.slot for r in verdict.residue)
            rendered = render(facts, code_facts_only=True, checks=checks)
            again = verify_outbound([_one_slot(kind, rendered.text)], scanner=scanner,
                                    context=context)
            if again.rule_ids:  # even the code-facts-only text fails: write nothing of it
                continue
        documents[name] = rendered.text
        findings.extend(rendered.findings)
    return documents, tuple(findings), tuple(dict.fromkeys(failing))
