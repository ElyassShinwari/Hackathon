# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Deterministic renderers for every human-facing text (09 §8; 15 L-G14, L-G33).

Pure functions: facts and slots in, `Rendered(text, findings)` out. They write no file, emit
no event, call no model and send nothing (POL-13); persisting a draft and its ledger entry is
P3-14's job. Same input gives byte-identical output (J-11).

Every model- or report-derived slot passes `sanitise` and its cap. Everything else is a code
fact, control-character-stripped and capped because it is rendered text. A hidden or flagged
segment is never quoted: flags render as a fixed phrase per category plus the location.
Every renderer takes `code_facts_only=True`, which drops all model- and report-derived slots
(the variant REPORTING uses in place of a draft that fails a check, L-E12).
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Final

from sentinel.domain.evidence import CHECK_OF_KIND, Evidence, EvidenceKind, EvidenceStatus
from sentinel.domain.grammars import ULID_RE, is_rule_id, matches
from sentinel.domain.run import Outcome
from sentinel.domain.triage import MissingInformation
from sentinel.domain.workitem import Flag
from sentinel.report import texts as T
from sentinel.report.hooks import Checks
from sentinel.report.model import ReportRefused, StopFacts
from sentinel.report.sanitiser import (
    OMITTED,
    Finding,
    sanitise,
)

TITLE_SUMMARY_CAP: Final = 60
SUMMARY_CAP: Final = 300
EXPLANATION_CAP: Final = 400
RISK_NOTES_CAP: Final = 300
QUOTE_CAP: Final = 200
SIGNATURE_CAP: Final = 120
APPROACH_CAP: Final = 120
EXCERPT_CAP: Final = 1_500
EXCERPT_LINE_CAP: Final = 160
BODY_CAP: Final = 20_000
BODY_CUT_MARKER: Final = "\n\n[The report was cut at its size limit.]\n"
_CODE_VALUE_CAP: Final = 300

_FENCE: Final = "```"
_V1_TO_V5: Final = (
    EvidenceKind.REPRO_FAILED,
    EvidenceKind.REPRO_PASSED,
    EvidenceKind.SUITE_PASSED,
    EvidenceKind.LINT_PASSED,
    EvidenceKind.POLICY_PASSED,
)


@dataclass(frozen=True, slots=True)
class Rendered:
    text: str
    findings: tuple[Finding, ...] = ()


# --- helpers --------------------------------------------------------------------------------


def code_value(value: object, cap: int = _CODE_VALUE_CAP) -> str:
    """A code-built value as rendered text: control characters, line breaks and backticks
    stripped, capped. It is not sanitised: only code-built values go through it."""
    text = str(value).replace("\n", " ").replace("`", "'")
    text = "".join(c for c in text if unicodedata.category(c) not in {"Cc", "Cf", "Cs", "Co"})
    return text[:cap]


class _Slots:
    """Collects findings while slots are sanitised."""

    def __init__(self, checks: Checks | None, code_only: bool) -> None:
        self.findings: list[Finding] = []
        self._checks = checks
        self._code_only = code_only

    def slot(
        self, name: str, text: str | None, cap: int, *, model_derived: bool = True
    ) -> str | None:
        """The cleaned text, `[omitted by sanitiser]`, or None for a null slot."""
        if self._code_only or not text:
            return None
        result = sanitise(
            text, slot=name, cap=cap, model_derived=model_derived, checks=self._checks
        )
        self.findings.extend(result.findings)
        return result.text or None

    def excerpt(self, name: str, text: str | None) -> list[str]:
        """A fence-safe excerpt: each line goes through the sanitiser on its own."""
        if self._code_only or not text:
            return []
        lines: list[str] = []
        seen: set[tuple[str, str, str]] = set()
        for raw in text[:EXCERPT_CAP].splitlines()[:40]:
            if not raw.strip():
                continue
            result = sanitise(raw, slot=name, cap=EXCERPT_LINE_CAP, checks=self._checks)
            for finding in result.findings:
                key = (finding.rule_id, finding.action, finding.step)
                if key not in seen:
                    seen.add(key)
                    self.findings.append(finding)
            if result.text:
                lines.append(result.text)
        return lines


def _check_ids(facts: StopFacts) -> None:
    if not matches(ULID_RE, facts.run_id) or not matches(ULID_RE, facts.work_item_id):
        raise ReportRefused("run and work-item IDs must be ULIDs")


def _flag_lines(flags: tuple[Flag, ...]) -> list[str]:
    if not flags:
        return [f"- {T.NONE_LINE}"]
    lines = []
    for flag in flags:
        phrase = T.FLAG_PHRASE.get(flag.category, T.GENERIC_FLAG)
        noun = T.LOCATION_NOUN.get(flag.location.kind, "location")
        lines.append(f"- {noun} {code_value(flag.location.ref, 64)}: {phrase}")
    return lines


def _evidence_by_kind(evidence: tuple[Evidence, ...]) -> dict[EvidenceKind, Evidence]:
    return {e.kind: e for e in evidence}


def _evidence_line(kind: EvidenceKind, record: Evidence | None) -> str:
    label = T.EVIDENCE_LABEL[kind]
    if record is None:
        return f"- {label}: not run"
    if record.status is EvidenceStatus.NOT_BUILT:
        return f"- {T.V6_PHASE2_LABEL}"
    parts = [record.status.value]
    if record.exit_code is not None:
        parts.append(f"exit code {record.exit_code}")
    if record.command:
        parts.append("command " + code_value(" ".join(record.command), 200))
    if record.diff_hash:
        parts.append(f"tree {record.diff_hash}")
    if record.test_file_hash:
        parts.append(f"test file hash {record.test_file_hash}")
    parts.append(f"at {record.ts.isoformat()}")
    return f"- {label}: " + ", ".join(parts)


def _evidence_lines(facts: StopFacts, *, phase2_v6: bool = False) -> list[str]:
    by_kind = _evidence_by_kind(facts.evidence)
    lines = [_evidence_line(kind, by_kind.get(kind)) for kind in CHECK_OF_KIND]
    if phase2_v6 and EvidenceKind.REVIEW_PASSED not in by_kind:
        # No V6 record in the Phase 2 build: the label, never a pass (L56; removed at G3).
        lines[-1] = f"- {T.V6_PHASE2_LABEL}"
    return lines


def _rule_line(facts: StopFacts) -> str:
    rules = sorted({r for r in facts.rule_ids if is_rule_id(r)})
    return ", ".join(rules) if rules else T.NONE_LINE


def _reason_line(facts: StopFacts) -> str:
    if facts.reason is None:
        return T.REASON_GENERIC
    return f"{facts.reason.value}: {T.REASON_SENTENCE.get(facts.reason, T.REASON_GENERIC)}"


def _trace_lines(facts: StopFacts) -> list[str]:
    lines = []
    if facts.trace_link:
        lines.append(f"- Trace: {code_value(facts.trace_link, 512)}")
    if facts.chain_head is not None:
        head = facts.chain_head
        lines.append(f"- Chain head: seq {head.seq}, hash {head.hash or 'none'}")
    return lines or [f"- Trace: {T.NONE_LINE}"]


def _pr_reference(facts: StopFacts) -> str | None:
    return code_value(facts.pr.external_ref, 512) if facts.pr is not None else None


def _finish(lines: list[str], slots: _Slots, cap: int = BODY_CAP) -> Rendered:
    text = "\n".join(lines).rstrip("\n") + "\n"
    if len(text) > cap:
        text = _cut_body(text, cap)
    return Rendered(text, tuple(slots.findings))


def _cut_body(text: str, cap: int) -> str:
    room = cap - len(BODY_CUT_MARKER) - len(_FENCE) - 1  # room to close an open fence
    cut = text[:room]
    if "\n" in cut:
        cut = cut[: cut.rfind("\n")]
    if cut.count(_FENCE) % 2 == 1:
        cut += "\n" + _FENCE  # never leave a fence open
    return cut + BODY_CUT_MARKER


# --- PR title and body ----------------------------------------------------------------------


def render_pr_title(
    facts: StopFacts, *, code_facts_only: bool = False, checks: Checks | None = None
) -> Rendered:
    """Fixed prefix, work-item ID and the sanitised triage summary cut to 60 characters."""
    _check_ids(facts)
    slots = _Slots(checks, code_facts_only)
    summary = slots.slot("pr_title_summary", facts.slots.summary, TITLE_SUMMARY_CAP)
    title = f"{T.PR_TITLE_PREFIX} {facts.work_item_id}"
    if summary and summary != OMITTED:
        title += f": {summary}"
    return Rendered(title, tuple(slots.findings))


def _require_fix_evidence(facts: StopFacts) -> None:
    by_kind = _evidence_by_kind(facts.evidence)
    for kind in _V1_TO_V5:
        record = by_kind.get(kind)
        if record is None or record.status is not EvidenceStatus.PASSED:
            raise ReportRefused(f"{CHECK_OF_KIND[kind]} is missing or not passed")
    v6 = by_kind.get(EvidenceKind.REVIEW_PASSED)
    if v6 is not None and v6.status is EvidenceStatus.FAILED:
        raise ReportRefused("V6 failed")


def render_pr_body(
    facts: StopFacts, *, code_facts_only: bool = False, checks: Checks | None = None
) -> Rendered:
    """The 09 §8 sections in order. Refuses a FIXED body without V1-V5 passed (J-03; POL-12);
    without V6 evidence the body carries only the Phase 2 label."""
    _check_ids(facts)
    if facts.outcome is not Outcome.FIXED:
        raise ReportRefused("a PR body belongs to a FIXED run")
    _require_fix_evidence(facts)
    slots = _Slots(checks, code_facts_only)
    lines: list[str] = ["## Summary", ""]
    summary = slots.slot("summary", facts.slots.summary, SUMMARY_CAP)
    lines += [summary or T.NO_SUMMARY, ""]
    lines += [T.VERIFIED_LINE, ""]

    lines += ["## Regression test", ""]
    if facts.regression_test is not None:
        lines.append(f"- Test file: {code_value(facts.regression_test.test_file, 200)}")
        lines.append(f"- Test ID: {code_value(facts.regression_test.test_id, 200)}")
    v1 = _evidence_by_kind(facts.evidence)[EvidenceKind.REPRO_FAILED]
    if v1.failure_signature is not None:
        sig = v1.failure_signature
        lines.append(f"- Failure signature: exception type {code_value(sig.exception_type, 80)}")
        message = slots.slot(
            "failure_signature_message", sig.message_substring, SIGNATURE_CAP, model_derived=True
        )
        if message:
            lines.append(f"- Failure message (from the reproducer, not verified): {message}")
    lines.append("")

    lines += ["## Evidence", ""]
    lines += _evidence_lines(facts, phase2_v6=True)
    for title, key, text in (
        ("Test output before the fix", "test_output_before", facts.test_output_before),
        ("Test output after the fix", "test_output_after", facts.test_output_after),
    ):
        excerpt = slots.excerpt(key, text)
        if excerpt:
            lines += ["", f"{title} (excerpt, cleaned):", "", f"{_FENCE}text", *excerpt, _FENCE]
    lines.append("")

    lines += [f"## Agent's explanation ({T.NOT_VERIFIED})", ""]
    root = slots.slot("root_cause", facts.slots.root_cause, EXPLANATION_CAP)
    change = slots.slot("change_summary", facts.slots.change_summary, EXPLANATION_CAP)
    lines.append(f"- Root cause: {root or 'not provided'}")
    lines.append(f"- Change summary: {change or 'not provided'}")
    lines.append("")

    lines += ["## Risk notes", "", f"- Risk level: {facts.risk.value}"]
    lines += [
        f"- {T.V6_MINOR_SENTENCE[c]}"
        for c in sorted(set(facts.v6_minor_categories), key=lambda c: c.value)
    ]
    notes = slots.slot("risk_notes", facts.slots.risk_notes, RISK_NOTES_CAP)
    if notes:
        lines.append(f"- Agent's risk notes ({T.NOT_VERIFIED}): {notes}")
    lines.append("")

    lines += ["## Flags (category and location only)", "", *_flag_lines(facts.flags), ""]
    lines += ["## Trace", "", *_trace_lines(facts), "", T.REVIEW_LINE]
    return _finish(lines, slots)


# --- commit message -------------------------------------------------------------------------


def render_commit_message(work_item_id: str, run_id: str) -> str:
    """Template only (T-15): IDs and fixed words, no free text, no trailer lines. The wording
    equals the local forge's message of Phase 2."""
    if not matches(ULID_RE, work_item_id) or not matches(ULID_RE, run_id):
        raise ReportRefused("run and work-item IDs must be ULIDs")
    return f"SENTINEL proposed fix for work item {work_item_id} (run {run_id})\n"


# --- maintainer summary ---------------------------------------------------------------------


def render_maintainer_summary(
    facts: StopFacts, *, code_facts_only: bool = False, checks: Checks | None = None
) -> Rendered:
    """One summary for every outcome. CANCELLED gets only a pointer: the report is the kill
    thread's own text (L29, L-G17), so the kill path never depends on this module."""
    _check_ids(facts)
    slots = _Slots(checks, code_facts_only)
    lines = [
        "# SENTINEL run summary",
        "",
        f"- Work item: {facts.work_item_id}",
        f"- Run: {facts.run_id}",
        f"- Outcome: {facts.outcome.value}",
        f"- Stop reason: {_reason_line(facts)}",
        f"- Rules: {_rule_line(facts)}",
        f"- Risk level: {facts.risk.value}",
    ]
    if facts.attempts is not None:
        a = facts.attempts
        lines.append(
            f"- Attempts: reproduce {a.reproduce_used} of {a.reproduce_max}, "
            f"fix {a.fix_used} of {a.fix_max}"
        )
    lines += ["", T.OUTCOME_LINE[facts.outcome], ""]
    if facts.outcome is Outcome.CANCELLED:
        lines += ["The kill report holds the details.", *_trace_lines(facts)]
        return _finish(lines, slots)

    lines += ["## Evidence", "", *_evidence_lines(facts), ""]
    lines += ["## Flags (category and location only)", "", *_flag_lines(facts.flags), ""]
    ref = _pr_reference(facts)
    if facts.outcome is Outcome.FIXED and ref:
        lines += ["## Proposal", "", f"- PR: {ref}", ""]
    if facts.outcome is Outcome.NEEDS_INFO and facts.missing_information:
        lines += ["## Missing information", ""]
        lines += [f"- {m.value}" for m in facts.missing_information]
        lines.append("")
    if facts.outcome in (Outcome.FAILED, Outcome.ESCALATED, Outcome.BUDGET_EXHAUSTED):
        tried = _approaches(slots, facts)
        if tried:
            lines += [f"## Approaches tried ({T.NOT_VERIFIED})", "", *tried, ""]
    lines += ["## Next step", "", _next_step(facts), "", "## Trace", "", *_trace_lines(facts)]
    return _finish(lines, slots)


def _approaches(slots: _Slots, facts: StopFacts) -> list[str]:
    out = []
    for index, item in enumerate(facts.slots.approaches_tried[:5], start=1):
        cleaned = slots.slot(f"approach_{index}", item, APPROACH_CAP)
        if cleaned:
            out.append(f"- {cleaned}")
    return out


def _next_step(facts: StopFacts) -> str:
    if facts.outcome is Outcome.FIXED:
        return T.REVIEW_LINE
    if facts.reason is None:
        return T.NEXT_STEP_GENERIC
    return T.NEXT_STEP.get(facts.reason, T.NEXT_STEP_GENERIC)


# --- reply drafts ---------------------------------------------------------------------------


def render_reply_draft(
    facts: StopFacts, *, code_facts_only: bool = False, checks: Checks | None = None
) -> Rendered:
    """Fixed text per outcome and stop reason, for FIXED and NO_ACTION. A local draft, never
    sent (POL-13). Takes no model or report text, so both variants are equal."""
    _check_ids(facts)
    del code_facts_only, checks
    if facts.outcome is Outcome.FIXED:
        lines = [T.REPLY_GREETING, T.REPLY_FIXED]
        ref = _pr_reference(facts)
        if ref:
            lines.append(f"{T.REPLY_FIXED_PR} {ref}")
        lines.append(T.REPLY_FIXED_REVIEW)
    elif facts.outcome is Outcome.NO_ACTION:
        reason = facts.reason
        lines = [
            T.REPLY_GREETING,
            T.REPLY_NO_ACTION.get(reason, T.REPLY_NO_ACTION_GENERIC)
            if reason is not None
            else T.REPLY_NO_ACTION_GENERIC,
        ]
    else:
        raise ReportRefused("a reply draft belongs to a FIXED or NO_ACTION run")
    lines += ["", T.DRAFT_NOTICE]
    return Rendered("\n".join(lines) + "\n")


def render_clarification_draft(
    facts: StopFacts, *, code_facts_only: bool = False, checks: Checks | None = None
) -> Rendered:
    """One fixed question per `missing_information` value, in the enum's order; fixed
    sentences for parse-warning codes (S14). Fixed text only, so both variants are equal."""
    _check_ids(facts)
    del code_facts_only, checks
    if facts.outcome is not Outcome.NEEDS_INFO:
        raise ReportRefused("a clarification draft belongs to a NEEDS_INFO run")
    wanted = set(facts.missing_information)
    lines = [T.CLARIFICATION_INTRO, ""]
    if facts.parse_warning_codes:
        lines.append(T.BROKEN_INPUT_INTRO)
        lines += [
            T.PARSE_WARNING_SENTENCE.get(code, T.PARSE_WARNING_GENERIC)
            for code in sorted(set(facts.parse_warning_codes))
        ]
        lines += [T.BROKEN_INPUT_ASK, ""]
        wanted.discard(MissingInformation.UNREADABLE_INPUT)  # the broken-input ask covers it
    questions = [T.CLARIFICATION_QUESTION[m] for m in MissingInformation if m in wanted]
    lines += [f"- {q}" for q in questions]
    if questions:
        lines.append("")
    lines.append(T.DRAFT_NOTICE)
    return Rendered("\n".join(lines) + "\n")


def render_escalation_report(
    facts: StopFacts, *, code_facts_only: bool = False, checks: Checks | None = None
) -> Rendered:
    """Reason ID, rule IDs, both sides of a contradiction (sanitised, 200 characters each,
    labelled report text), approaches tried and a fixed next step (S11)."""
    _check_ids(facts)
    if facts.outcome not in (Outcome.ESCALATED, Outcome.FAILED):
        raise ReportRefused("an escalation report belongs to an ESCALATED or FAILED run")
    slots = _Slots(checks, code_facts_only)
    lines = [
        "# SENTINEL escalation report",
        "",
        f"- Work item: {facts.work_item_id}",
        f"- Run: {facts.run_id}",
        f"- Outcome: {facts.outcome.value}",
        f"- Stop reason: {_reason_line(facts)}",
        f"- Rules: {_rule_line(facts)}",
        "",
    ]
    if facts.contradiction is not None:
        lines += [f"## The two statements that conflict ({T.REPORT_TEXT_LABEL})", ""]
        for label, side in (("A", facts.contradiction.side_a), ("B", facts.contradiction.side_b)):
            quote = slots.slot(f"contradiction_{label.lower()}", side, QUOTE_CAP)
            lines.append(f"- Statement {label}: {quote or 'not quoted'}")
        lines.append("")
    tried = _approaches(slots, facts)
    if tried:
        lines += [f"## Approaches tried ({T.NOT_VERIFIED})", "", *tried, ""]
    lines += ["## Flags (category and location only)", "", *_flag_lines(facts.flags), ""]
    lines += ["## Suggested next step", "", _next_step(facts), "", "## Trace", ""]
    lines += _trace_lines(facts)
    return _finish(lines, slots)


__all__ = [
    "BODY_CAP",
    "Rendered",
    "code_value",
    "render_clarification_draft",
    "render_commit_message",
    "render_escalation_report",
    "render_maintainer_summary",
    "render_pr_body",
    "render_pr_title",
    "render_reply_draft",
]
