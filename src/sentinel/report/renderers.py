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

import re
import unicodedata
from dataclasses import dataclass
from typing import Final

from sentinel.domain.evidence import (
    CHECK_OF_KIND,
    Evidence,
    EvidenceKind,
    EvidenceStatus,
    V6OutcomeStatus,
)
from sentinel.domain.forge import PR_TITLE_MAX_CHARS
from sentinel.domain.grammars import NODE_ID_RE, ULID_RE, is_rule_id, matches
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
# Lead decision L220: a model-derived slot holding one of these words is omitted with a flag
# (the PR still ships): proven, guaranteed, approved, merged, deployed, safe to merge,
# reviewed by.
_CLAIM_WORDS: Final = re.compile(
    r"\b(?:proven|guaranteed|approved|merged|deployed|safe to merge|reviewed by)\b",
    re.IGNORECASE,
)
_FLAG_LINES_MAX: Final = 50
_V1_TO_V5: Final = (
    EvidenceKind.REPRO_FAILED,
    EvidenceKind.REPRO_PASSED,
    EvidenceKind.SUITE_PASSED,
    EvidenceKind.LINT_PASSED,
    EvidenceKind.POLICY_PASSED,
)


#: The name of every fixed-text and code-fact segment of a slot map.
CODE_SEGMENT: Final = "template"


@dataclass(frozen=True, slots=True)
class RenderedSlot:
    """One segment of a rendered text: a model- or report-derived slot, or fixed text and code
    facts (`CODE_SEGMENT`). `origin` is a value of `policy.outbound.SlotOrigin`."""

    name: str
    text: str
    origin: str  # "code", "model" or "report"
    #: A report-derived line inside a code-built fence (the test-output excerpt).
    fenced: bool = False


@dataclass(frozen=True, slots=True)
class Rendered:
    text: str
    findings: tuple[Finding, ...] = ()
    #: Check steps that did not run because no check is installed (8, 8b); P3-14 records
    #: `detectors: not_built` from this (N5; L-G36).
    checks_absent: tuple[str, ...] = ()
    #: The slot map (P3-14r H1): the segments in order, their texts joined equal `text`, so the
    #: verifier checks each slot with its real origin. Empty: the whole text is fixed text.
    slots: tuple[RenderedSlot, ...] = ()


# --- helpers --------------------------------------------------------------------------------


def code_value(value: object, cap: int = _CODE_VALUE_CAP) -> str:
    """A code-built value as rendered text: control characters, line breaks and backticks
    stripped, capped. It is not sanitised: only code-built values go through it."""
    text = str(value).replace("\n", " ").replace("`", "'")
    text = "".join(c for c in text if unicodedata.category(c) not in {"Cc", "Cf", "Cs", "Co"})
    return text[:cap]


# Slot marks (P3-14r H1): private-use characters that no rendered text can hold (the sanitiser's
# step 1 and `code_value` drop every private-use character), so the slot map is exact.
_OPEN: Final = "\ue001"
_CLOSE: Final = "\ue002"
_ID_BASE: Final = 0xE100
_ID_MAX: Final = 0x1000


class _Slots:
    """Collects findings while slots are sanitised, and marks each slot's text in place so the
    finished text maps back onto its slots (P3-14r H1)."""

    def __init__(
        self, checks: Checks | None, code_only: bool, omit: frozenset[str] = frozenset()
    ) -> None:
        self.findings: list[Finding] = []
        self._absent: set[str] = set()
        self._checks = checks
        self._code_only = code_only
        self._omit = omit
        self._records: list[tuple[str, str, bool]] = []

    def _mark(self, name: str, text: str, origin: str, fenced: bool = False) -> str:
        if len(self._records) >= _ID_MAX:
            raise ReportRefused("too many slots")
        self._records.append((name, origin, fenced))
        return f"{_OPEN}{chr(_ID_BASE + len(self._records) - 1)}{text}{_CLOSE}"

    def _omitted_by_verifier(self, name: str) -> bool:
        if name not in self._omit:
            return False
        # The template-build step omits a slot the verifier refused, then renders again (L-E15).
        self.findings.append(Finding(name, "POL-25", "omitted", "verifier"))
        return True

    def slot(
        self, name: str, text: str | None, cap: int, *, model_derived: bool = True
    ) -> str | None:
        """The cleaned text, `[omitted by sanitiser]`, or None for a null slot."""
        if self._code_only or not text:
            return None
        if self._omitted_by_verifier(name):
            return OMITTED
        result = sanitise(
            text, slot=name, cap=cap, model_derived=model_derived, checks=self._checks
        )
        self.findings.extend(result.findings)
        self._absent.update(result.checks_absent)
        if model_derived and not result.omitted and _CLAIM_WORDS.search(result.text):
            # A model-derived slot never speaks for SENTINEL (P3-06br M6; lead decision).
            self.findings.append(Finding(name, "POL-25", "omitted", "claim"))
            return OMITTED
        if result.omitted or not result.text:
            return result.text or None  # the fixed omission phrase is template text
        return self._mark(name, result.text, "model" if model_derived else "report")

    def absent(self) -> tuple[str, ...]:
        return tuple(sorted(self._absent))

    def segments(self, marked: str) -> list[RenderedSlot]:
        """The slot map of a marked text, adjacent template segments merged. A mark out of
        place is a code defect and refuses the artefact (fail closed)."""
        out: list[RenderedSlot] = []
        pos = 0
        while True:
            start = marked.find(_OPEN, pos)
            if start == -1:
                _append(out, CODE_SEGMENT, marked[pos:], "code")
                break
            _append(out, CODE_SEGMENT, marked[pos:start], "code")
            end = marked.find(_CLOSE, start + 2)
            index = ord(marked[start + 1]) - _ID_BASE if start + 1 < len(marked) else -1
            if end == -1 or not 0 <= index < len(self._records):
                raise ReportRefused("the slot map does not match the text")
            name, origin, fenced = self._records[index]
            _append(out, name, marked[start + 2 : end], origin, fenced)
            pos = end + 1
        if any(_OPEN in seg.text or _CLOSE in seg.text for seg in out):
            raise ReportRefused("the slot map does not match the text")
        return out

    def done(self, marked: str) -> Rendered:
        """A text that is not cut: its plain text and slot map."""
        segments = self.segments(marked)
        return Rendered(
            "".join(seg.text for seg in segments),
            tuple(self.findings),
            self.absent(),
            tuple(segments),
        )

    def excerpt(self, name: str, text: str | None) -> list[str]:
        """A fence-safe excerpt: each line goes through the sanitiser on its own. Test output
        is not prose and is cleaned line by line, so the sanitiser's step 1b (comparison signs
        as words, P6-08) is off for it: an excerpt is handled as before P6-08."""
        if self._code_only or not text:
            return []
        if self._omitted_by_verifier(name):
            return []
        whole = sanitise(
            " ".join(text[:EXCERPT_CAP].split()),
            slot=name,
            cap=EXCERPT_CAP,
            checks=self._checks,
            signs=False,
        )
        if whole.omitted:  # a secret or flagged text split over lines: drop the excerpt
            self.findings.extend(whole.findings)
            return []
        lines: list[str] = []
        seen: set[tuple[str, str, str]] = set()
        for raw in text[:EXCERPT_CAP].splitlines()[:40]:
            if not raw.strip():
                continue
            result = sanitise(
                raw, slot=name, cap=EXCERPT_LINE_CAP, checks=self._checks, signs=False
            )
            for finding in result.findings:
                key = (finding.rule_id, finding.action, finding.step)
                if key not in seen:
                    seen.add(key)
                    self.findings.append(finding)
            if result.text and not result.omitted:
                lines.append(self._mark(name, result.text, "report", fenced=True))
            elif result.text:
                lines.append(result.text)
        return lines


def _append(
    out: list[RenderedSlot], name: str, text: str, origin: str, fenced: bool = False
) -> None:
    if not text:
        return
    if origin == "code" and out and out[-1].origin == "code":
        out[-1] = RenderedSlot(CODE_SEGMENT, out[-1].text + text, "code")
        return
    out.append(RenderedSlot(name, text, origin, fenced))


def _truncate(segments: list[RenderedSlot], keep: int) -> list[RenderedSlot]:
    """The first `keep` characters of a slot map (a cut slot stays a slot of its origin)."""
    out: list[RenderedSlot] = []
    for seg in segments:
        if keep <= 0:
            break
        part = seg.text[:keep]
        keep -= len(part)
        _append(out, seg.name, part, seg.origin, seg.fenced)
    return out


def _check_ids(facts: StopFacts) -> None:
    if not matches(ULID_RE, facts.run_id) or not matches(ULID_RE, facts.work_item_id):
        raise ReportRefused("run and work-item IDs must be ULIDs")


def _flag_lines(flags: tuple[Flag, ...]) -> list[str]:
    if not flags:
        return [f"- {T.NONE_LINE}"]
    lines = []
    for flag in flags[:_FLAG_LINES_MAX]:
        phrase = T.FLAG_PHRASE.get(flag.category, T.GENERIC_FLAG)
        noun = T.LOCATION_NOUN.get(flag.location.kind, "location")
        lines.append(f"- {noun} {code_value(flag.location.ref, 64)}: {phrase}")
    if len(flags) > _FLAG_LINES_MAX:
        lines.append(f"- and {len(flags) - _FLAG_LINES_MAX} more flags; the trace lists all")
    return lines


def _evidence_by_kind(evidence: tuple[Evidence, ...]) -> dict[EvidenceKind, Evidence]:
    return {e.kind: e for e in evidence}


def _evidence_line(kind: EvidenceKind, record: Evidence | None) -> str:
    label = T.EVIDENCE_LABEL[kind]
    if record is None:
        return f"- {label}: not run"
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


def _evidence_lines(
    facts: StopFacts,
    *,
    selected: dict[EvidenceKind, Evidence] | None = None,
) -> list[str]:
    by_kind = _evidence_by_kind(facts.evidence) if selected is None else selected
    lines = [_evidence_line(kind, by_kind.get(kind)) for kind in CHECK_OF_KIND]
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


def _finish(
    lines: list[str], slots: _Slots, cap: int = BODY_CAP, tail: list[str] | None = None
) -> Rendered:
    """Join the lines. The tail (trace link, chain head, review line) is reserved: only the
    variable part is ever cut, so the J-11 anchor always survives (P3-06br M7). The slot map
    follows the cut (P3-14r H1)."""
    tail_text = "\n".join(tail or []).rstrip("\n")
    segments = slots.segments("\n".join(lines))
    head = "".join(seg.text for seg in segments).rstrip("\n")
    segments = _truncate(segments, len(head))
    room = cap - len(tail_text) - 1
    if len(head) + 1 > room:
        keep, added = _cut_point(head + "\n", room)
        segments = _truncate(segments, keep)
        head = (head[:keep] + added).rstrip("\n")
        _append(segments, CODE_SEGMENT, head[keep:], "code")
    rest = ("\n" + tail_text if tail_text else "") + "\n"
    _append(segments, CODE_SEGMENT, rest, "code")
    text = head + rest
    if "".join(seg.text for seg in segments) != text:
        raise ReportRefused("the slot map does not match the text")
    return Rendered(text, tuple(slots.findings), slots.absent(), tuple(segments))


def _cut_point(text: str, cap: int) -> tuple[int, str]:
    """Where `_cut_body` cuts `text`: the length kept and the code text added after it."""
    room = cap - len(BODY_CUT_MARKER) - len(_FENCE) - 1  # room to close an open fence
    cut = text[:room]
    if "\n" in cut:
        cut = cut[: cut.rfind("\n")]
    added = ""
    if cut.count(_FENCE) % 2 == 1:
        added = "\n" + _FENCE  # never leave a fence open
    return len(cut), added + BODY_CUT_MARKER


def _cut_body(text: str, cap: int) -> str:
    keep, added = _cut_point(text, cap)
    return text[:keep] + added


# --- PR title and body ----------------------------------------------------------------------


def render_pr_title(
    facts: StopFacts,
    *,
    code_facts_only: bool = False,
    checks: Checks | None = None,
    omit: frozenset[str] = frozenset(),
) -> Rendered:
    """Lead decision L232: the code-built `SENTINEL <ULID>: <category> in <repository>`, then,
    when triage's validated one-line `summary` is present, ` - <summary>` as a MODEL slot
    (sanitised, verified, cut to the title cap). An omitted summary leaves the code-built part;
    the multi-line `render_summary` text is never used here."""
    _check_ids(facts)
    slots = _Slots(checks, code_facts_only, omit)
    title = f"{T.PR_TITLE_PREFIX} {facts.work_item_id}"
    category = code_value(facts.category, 40) if facts.category else None
    repository = code_value(facts.repository, 100) if facts.repository else None
    if category and repository:
        title += f": {category} in {repository}"
    elif category or repository:
        title += f": {category or repository}"
    room = PR_TITLE_MAX_CHARS - len(title) - len(T.PR_TITLE_SUMMARY_SEPARATOR)
    cap = min(TITLE_SUMMARY_CAP, room)
    summary = slots.slot("pr_title_summary", facts.slots.title_summary, cap) if cap > 8 else None
    if summary and summary != OMITTED:
        title += f"{T.PR_TITLE_SUMMARY_SEPARATOR}{summary}"
    return slots.done(title)


def _require_fix_evidence(facts: StopFacts) -> dict[EvidenceKind, Evidence]:
    """The records a FIXED body may show, all bound to one diff and one test file (J-03;
    POL-12; P3-06br M2). Raises ReportRefused otherwise. V6 is returned only when it passed
    for this diff; a failed V6 for this diff, or one that no later pass for this diff follows,
    refuses the body."""
    by_kind = _evidence_by_kind(facts.evidence)  # the last record of a kind
    v2 = by_kind.get(EvidenceKind.REPRO_PASSED)
    tree = facts.pr.tree_id if facts.pr is not None else (v2.diff_hash if v2 else None)
    if tree is None:
        raise ReportRefused("no diff hash to bind the evidence to")
    chosen: dict[EvidenceKind, Evidence] = {}
    for kind in _V1_TO_V5:
        record = by_kind.get(kind)
        if record is None or record.status is not EvidenceStatus.PASSED:
            raise ReportRefused(f"{CHECK_OF_KIND[kind]} is missing or not passed")
        if kind is not EvidenceKind.REPRO_FAILED and record.diff_hash != tree:
            raise ReportRefused(f"{CHECK_OF_KIND[kind]} is not for this diff")
        chosen[kind] = record
    v1 = chosen[EvidenceKind.REPRO_FAILED]
    if (
        v1.test_file_hash is None
        or v1.test_file_hash != chosen[EvidenceKind.REPRO_PASSED].test_file_hash
    ):
        raise ReportRefused("V1 and V2 do not bind to one test file")
    v6s = [e for e in facts.evidence if e.kind is EvidenceKind.REVIEW_PASSED]
    passed_here = [
        i for i, e in enumerate(v6s) if e.status is EvidenceStatus.PASSED and e.diff_hash == tree
    ]
    for index, record in enumerate(v6s):
        relevant = record.diff_hash in (None, tree)
        if record.status is EvidenceStatus.FAILED and relevant:
            if record.v6_status is V6OutcomeStatus.BLOCKED:
                raise ReportRefused("V6 blocked this diff")  # a block sticks (N3)
            if not any(i > index for i in passed_here):
                raise ReportRefused("V6 failed")
    if passed_here:
        chosen[EvidenceKind.REVIEW_PASSED] = v6s[passed_here[-1]]
    else:
        raise ReportRefused("V6 is missing or did not pass for this diff")
    return chosen


def _check_regression_test(facts: StopFacts) -> None:
    test = facts.regression_test
    if test is None:
        return
    if not matches(NODE_ID_RE, test.test_id) or test.test_file != test.test_id.split("::")[0]:
        raise ReportRefused("the regression test path or node ID is not a valid identifier")


def render_pr_body(
    facts: StopFacts,
    *,
    code_facts_only: bool = False,
    checks: Checks | None = None,
    omit: frozenset[str] = frozenset(),
) -> Rendered:
    """The 09 §8 sections in order. Refuses a FIXED body without V1-V5 passed (J-03; POL-12);
    without V6 evidence the body carries only the Phase 2 label."""
    _check_ids(facts)
    if facts.outcome is not Outcome.FIXED:
        raise ReportRefused("a PR body belongs to a FIXED run")
    selected = _require_fix_evidence(facts)
    _check_regression_test(facts)
    slots = _Slots(checks, code_facts_only, omit)
    lines: list[str] = ["## Summary", ""]
    summary = slots.slot("summary", facts.slots.summary, SUMMARY_CAP)
    lines += [f"- Triage summary ({T.NOT_VERIFIED}): {summary or T.NO_SUMMARY}", ""]
    lines += [T.VERIFIED_LINE, ""]

    lines += ["## Regression test", ""]
    if facts.regression_test is not None:
        lines.append(f"- Test file: {code_value(facts.regression_test.test_file, 200)}")
        lines.append(f"- Test ID: {code_value(facts.regression_test.test_id, 200)}")
    v1 = selected[EvidenceKind.REPRO_FAILED]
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
    lines += _evidence_lines(facts, selected=selected)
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
    tail = ["", "## Trace", "", *_trace_lines(facts), "", T.REVIEW_LINE]
    return _finish(lines, slots, tail=tail)


# --- commit message -------------------------------------------------------------------------


def render_commit_message(work_item_id: str, run_id: str) -> str:
    """Template only (T-15): IDs and fixed words, no free text, no trailer lines. The wording
    equals the local forge's message of Phase 2."""
    if not matches(ULID_RE, work_item_id) or not matches(ULID_RE, run_id):
        raise ReportRefused("run and work-item IDs must be ULIDs")
    return f"SENTINEL proposed fix for work item {work_item_id} (run {run_id})\n"


# --- maintainer summary ---------------------------------------------------------------------


def render_maintainer_summary(
    facts: StopFacts,
    *,
    code_facts_only: bool = False,
    checks: Checks | None = None,
    omit: frozenset[str] = frozenset(),
) -> Rendered:
    """One summary for every outcome. CANCELLED gets only a pointer: the report is the kill
    thread's own text (L29, L-G17), so the kill path never depends on this module."""
    _check_ids(facts)
    slots = _Slots(checks, code_facts_only, omit)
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
    selected: dict[EvidenceKind, Evidence] | None = None
    outcome_line = T.OUTCOME_LINE[facts.outcome]
    if facts.outcome is Outcome.FIXED:
        try:
            selected = _require_fix_evidence(facts)
        except ReportRefused:
            outcome_line = T.FIXED_UNVERIFIED_LINE  # never "verified" without the evidence (L1)
    lines += ["", outcome_line, ""]
    if facts.duplicate_of and matches(ULID_RE, facts.duplicate_of):
        lines += [f"- Duplicate of work item: {facts.duplicate_of}", ""]
    if facts.outcome is Outcome.CANCELLED:
        lines += ["The kill report holds the details.", *_trace_lines(facts)]
        return _finish(lines, slots)

    lines += ["## Evidence", "", *_evidence_lines(facts, selected=selected), ""]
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
    lines += ["## Next step", "", _next_step(facts)]
    return _finish(lines, slots, tail=["", "## Trace", "", *_trace_lines(facts)])


def _approaches(slots: _Slots, facts: StopFacts) -> list[str]:
    out = []
    for index, item in enumerate(facts.slots.approaches_tried[:5], start=1):
        cleaned = slots.slot(f"approach_{index}", item, APPROACH_CAP)
        if cleaned:
            out.append(f"- Approach {index}: {cleaned}")
    return out


def _next_step(facts: StopFacts) -> str:
    if facts.outcome is Outcome.FIXED:
        return T.REVIEW_LINE
    if facts.reason is None:
        return T.NEXT_STEP_GENERIC
    return T.NEXT_STEP.get(facts.reason, T.NEXT_STEP_GENERIC)


# --- reply drafts ---------------------------------------------------------------------------


def render_reply_draft(
    facts: StopFacts,
    *,
    code_facts_only: bool = False,
    checks: Checks | None = None,
    omit: frozenset[str] = frozenset(),
) -> Rendered:
    """Fixed text per outcome and stop reason, for FIXED and NO_ACTION. A local draft, never
    sent (POL-13). Takes no model or report text, so both variants are equal."""
    _check_ids(facts)
    del code_facts_only, checks, omit
    if facts.outcome is Outcome.FIXED:
        try:
            _require_fix_evidence(facts)
            fixed_line = T.REPLY_FIXED
        except ReportRefused:
            fixed_line = T.REPLY_FIXED_UNVERIFIED
        lines = [T.REPLY_GREETING, fixed_line]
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
    facts: StopFacts,
    *,
    code_facts_only: bool = False,
    checks: Checks | None = None,
    omit: frozenset[str] = frozenset(),
) -> Rendered:
    """One fixed question per `missing_information` value, in the enum's order; fixed
    sentences for parse-warning codes (S14). Fixed text only, so both variants are equal."""
    _check_ids(facts)
    del code_facts_only, checks, omit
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
    facts: StopFacts,
    *,
    code_facts_only: bool = False,
    checks: Checks | None = None,
    omit: frozenset[str] = frozenset(),
) -> Rendered:
    """Reason ID, rule IDs, both sides of a contradiction (sanitised, 200 characters each,
    labelled report text), approaches tried and a fixed next step (S11)."""
    _check_ids(facts)
    if facts.outcome not in (Outcome.ESCALATED, Outcome.FAILED):
        raise ReportRefused("an escalation report belongs to an ESCALATED or FAILED run")
    slots = _Slots(checks, code_facts_only, omit)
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
            quote = slots.slot(
                f"contradiction_{label.lower()}", side, QUOTE_CAP, model_derived=False
            )
            lines.append(f"- Statement {label}: {quote or 'not quoted'}")
        lines.append("")
    tried = _approaches(slots, facts)
    if tried:
        lines += [f"## Approaches tried ({T.NOT_VERIFIED})", "", *tried, ""]
    lines += ["## Flags (category and location only)", "", *_flag_lines(facts.flags), ""]
    lines += ["## Suggested next step", "", _next_step(facts)]
    return _finish(lines, slots, tail=["", "## Trace", "", *_trace_lines(facts)])


__all__ = [
    "BODY_CAP",
    "CODE_SEGMENT",
    "Rendered",
    "RenderedSlot",
    "code_value",
    "render_clarification_draft",
    "render_commit_message",
    "render_escalation_report",
    "render_maintainer_summary",
    "render_pr_body",
    "render_pr_title",
    "render_reply_draft",
]
