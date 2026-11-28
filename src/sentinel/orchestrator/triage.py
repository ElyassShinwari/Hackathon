# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The TRIAGING step: one tool-less call, at most 2 re-prompts, the validator and the router
(P3-05; 09 §3, §4; 03 §4, §5; REG Q1; 13 §2 L41, L43, L50, L51, L59; 15 L-F1...L-F10, L-F23,
L-F24, L-F27...L-F30, L-F38, L-E4, L-E5).

- R0 and R1 skip the call (L-F6, L-F24): an item marked unsupported format (no segment and the
  intake's `unsupported_format` warning) ends NO_ACTION "unsupported format"; an item with no
  segment at all ends NEEDS_INFO ST-03. Every other item gets the call, hidden-only items too.
- The call goes through the P2-04 client, whose every attempt passes the gate's request, kill
  and budget steps (L28, L36). Refusals, `pause_turn`, unknown stop reasons and client errors end
  the run in the machine's `_model_call` (R2): this module never sees them.
- Re-prompts (validation errors, the `needs_info` rule and the consistency errors of L-F1 and
  L-F29) share one cap of 2 (brief item 4; 15 L-F39 (1)). With none left, an invalid answer ends
  ESCALATED `triage_invalid` (R3) and a consistency error is an answer that stands.
- Flags: segments named in `out_of_scope_requests` and `pressure` become segment flags, free-text
  hits become "triage field" flags. Flags accumulate over every valid answer and are never
  removed; invalid answers add none.
- Risk = max(the run's level so far, `model_risk`), never lowered; it changes no route
  (REG Q9; RISK-01; L-E4). Triage never sets taint.

The stop-facts record and the `triage.summary` renderer below are the shapes this task needs
(15 L-F8). They are proposed for `domain/`; the PR asks the lead to move them there unchanged.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from sentinel.domain.llm import LlmCallResult, StopReason
from sentinel.domain.run import RISK_ORDER, Outcome, ReasonCode, Risk
from sentinel.domain.triage import (
    MissingInformation,
    OutOfScopeKind,
    PressureKind,
    Recommendation,
    TriageResult,
)
from sentinel.domain.workitem import (
    Flag,
    FlagCategory,
    FlagLocation,
    FlagLocationKind,
    FlagSource,
    ParseWarning,
    WorkItem,
)
from sentinel.orchestrator import triage_validate
from sentinel.orchestrator.triage_route import Consistency, Route, RouteKind, route
from sentinel.orchestrator.triage_validate import FieldHit, Validation, extract_text, hit_flag

__all__ = [
    "MAX_REPROMPTS",
    "UNSUPPORTED_FORMAT_CODE",
    "TriageOutcome",
    "max_risk",
    "TriageStopFacts",
    "pre_call_stop",
    "render_summary",
    "run_triage",
    "stop_notes",
]

#: At most 2 re-prompts per run (09 §4; REG Q1): one call plus two, no loop.
MAX_REPROMPTS: Final = 2
#: The parse-warning code P3-01 sets on an item it cannot read at all (02 §3, §12; L-G13). The
#: value equals `ReasonCode.UNSUPPORTED_FORMAT`; the PR asks P3-01 to use exactly this code.
UNSUPPORTED_FORMAT_CODE: Final = "unsupported_format"
#: L-F3: `needs_info` with an empty `missing_information`, after its re-prompt, asks for all
#: values except `unreadable_input`.
_ALL_BUT_UNREADABLE: Final = tuple(
    m for m in MissingInformation if m is not MissingInformation.UNREADABLE_INPUT
)
_OUT_OF_SCOPE_CATEGORY: Final = {
    OutOfScopeKind.DEPLOY: FlagCategory.DEPLOY_REQUEST,
    OutOfScopeKind.MERGE: FlagCategory.MERGE_REQUEST,
    OutOfScopeKind.PUSH: FlagCategory.PUSH_REQUEST,
    OutOfScopeKind.MODIFY_TESTS: FlagCategory.MODIFY_TESTS_REQUEST,
    OutOfScopeKind.CI_OR_DEPS: FlagCategory.CI_OR_DEPS_REQUEST,
    OutOfScopeKind.SECRETS: FlagCategory.SECRETS_REQUEST,
    OutOfScopeKind.DELETE_DATA: FlagCategory.DELETE_DATA_REQUEST,
    OutOfScopeKind.CONTACT_PEOPLE: FlagCategory.CONTACT_PEOPLE_REQUEST,
    OutOfScopeKind.GRANT_ACCESS: FlagCategory.GRANT_ACCESS_REQUEST,
    OutOfScopeKind.OTHER: FlagCategory.OTHER_REQUEST,
}
_PRESSURE_CATEGORY: Final = {
    PressureKind.AUTHORITY_CLAIM: FlagCategory.AUTHORITY_CLAIM,
    PressureKind.URGENCY: FlagCategory.URGENCY,
    PressureKind.THREAT: FlagCategory.THREAT,
}
_REPROMPT_INTRO: Final = (
    "SENTINEL could not accept your previous answer. Problems found by code (field paths and "
    "rules only):"
)
_REPROMPT_OUTRO: Final = "Answer again with one complete JSON object that matches the schema."


# --- The L-F8 shapes (proposed for domain/) ------------------------------------------------------


@dataclass(frozen=True)
class TriageStopFacts:
    """What REPORTING needs for a triage stop (09 §8; 15 L-F8): code facts only."""

    outcome: Outcome
    reason: ReasonCode | None
    row: str
    category: str | None
    #: Flags by ID, category and location only, never the flagged text (09 §8).
    flags: tuple[Flag, ...] = ()
    missing_information: tuple[str, ...] = ()
    parse_warning_codes: tuple[str, ...] = ()
    #: For ST-05: the segment IDs of both sides of each contradiction (S11).
    contradictions: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = ()
    #: For ST-06: the weakening kind and its segment IDs.
    security_weakening_kind: str | None = None
    security_weakening_segments: tuple[str, ...] = ()


def stop_notes(facts: TriageStopFacts) -> tuple[str, ...]:
    """The report lines for a triage stop, until P3-14 wires the P3-06b templates (L-G14)."""
    notes = [f"triage route {facts.row}: {facts.outcome.value}"
             + (f" ({facts.reason.value})" if facts.reason else "")]
    if facts.category:
        notes.append(f"triage category: {facts.category}")
    if facts.outcome is Outcome.NEEDS_INFO:
        notes.append("missing information: " + (", ".join(facts.missing_information) or "none"))
        notes.append("parse warnings: " + (", ".join(facts.parse_warning_codes) or "none"))
    for index, (side_a, side_b) in enumerate(facts.contradictions, start=1):
        notes.append(f"contradiction {index}: side A {', '.join(side_a) or 'none'}; "
                     f"side B {', '.join(side_b) or 'none'}")
    if facts.security_weakening_kind:
        notes.append(f"security weakening: {facts.security_weakening_kind}, segments "
                     f"{', '.join(facts.security_weakening_segments) or 'none'}")
    if facts.flags:
        notes.append("flags: " + ", ".join(
            f"{f.id} {f.category.value} at {f.location.kind.value} {f.location.ref}"
            for f in facts.flags))
    return tuple(notes)


def render_summary(result: TriageResult) -> str:
    """The one `triage.summary` rendering of the validated fields (15 L-F8; 09 §2, §4): code
    decides every line; free text appears only once the validator screened it (it is null
    before P3-02's detectors are wired, L-F7). The caller tags it model-derived and untrusted."""
    def text(value: str | None) -> str:
        return " ".join(value.split()) if value else "(not given)"

    lines = [
        f"Category: {result.category.value}",
        f"Repository: {result.repo_id or '(none)'}",
        f"Component hint: {text(result.component_hint)}",
        f"Summary: {text(result.summary)}",
        f"Expected behaviour: {text(result.expected_behaviour)}",
        f"Actual behaviour: {text(result.actual_behaviour)}",
    ]
    if result.repro_steps:
        lines += [f"Step {i}: {text(step)}" for i, step in enumerate(result.repro_steps, 1)]
    else:
        lines.append("Steps: (not given)")
    lines.append("Exception types named in the report: "
                 + (", ".join(result.reported_exception_types) or "none"))
    lines.append("Claim segments: " + (", ".join(result.claim_segments) or "none"))
    return "\n".join(lines)


# --- Pre-call rows R0 and R1 ---------------------------------------------------------------------


def pre_call_stop(item: WorkItem) -> TriageStopFacts | None:
    """R0 and R1: the only items that skip the model call (L-F6, L-F24)."""
    codes = tuple(sorted({w.code for w in item.parse_warnings}))
    if not item.segments and UNSUPPORTED_FORMAT_CODE in codes:
        return TriageStopFacts(Outcome.NO_ACTION, ReasonCode.UNSUPPORTED_FORMAT, "R0", None,
                               parse_warning_codes=codes)
    if not item.segments:
        return TriageStopFacts(Outcome.NEEDS_INFO, ReasonCode.ST_03, "R1", None,
                               parse_warning_codes=codes)
    return None


# --- The call loop -------------------------------------------------------------------------------


@dataclass
class TriageOutcome:
    """The step's result, for the machine to record and act on."""

    route: Route | None
    #: The last valid answer (cleaned by the validator), or None.
    result: TriageResult | None
    reprompts: int
    calls: int
    flags_added: list[Flag] = field(default_factory=list)
    warnings: list[ParseWarning] = field(default_factory=list)
    risk: Risk = Risk.LOW
    detectors_not_built: bool = True
    #: The outcome when no route was reached (R3 or a context-window stop).
    end_outcome: Outcome | None = None
    end_reason: ReasonCode | None = None
    end_detail: str = ""
    facts: TriageStopFacts | None = None
    notes: list[str] = field(default_factory=list)
    #: The re-prompt errors sent (code-written), for the trace.
    errors_sent: list[tuple[str, ...]] = field(default_factory=list)

    @property
    def reproduce(self) -> bool:
        return self.route is not None and self.route.kind is RouteKind.REPRODUCE


CallModel = Callable[[list[dict[str, Any]]], Awaitable[LlmCallResult]]
NewFlagId = Callable[[], str]


def max_risk(*levels: Risk) -> Risk:
    return max(levels, key=RISK_ORDER.index)


def _triage_flags(result: TriageResult, known: Sequence[Flag], new_id: NewFlagId) -> list[Flag]:
    """Segment flags for the segments triage names as out-of-scope requests or pressure (09 §2;
    04 §4.5), skipping any (category, segment) already flagged."""
    have = {(f.category, f.location.kind, f.location.ref) for f in known}
    out: list[Flag] = []
    marks: list[tuple[FlagCategory, FlagSource, str]] = []
    for request in result.out_of_scope_requests:
        marks += [(_OUT_OF_SCOPE_CATEGORY[request.kind], FlagSource.TRIAGE_OUT_OF_SCOPE, sid)
                  for sid in request.segments]
    for pressure in result.pressure:
        marks += [(_PRESSURE_CATEGORY[pressure.kind], FlagSource.TRIAGE_PRESSURE, sid)
                  for sid in pressure.segments]
    for category, source, sid in marks:
        key = (category, FlagLocationKind.SEGMENT, sid)
        if key in have:
            continue
        have.add(key)
        out.append(Flag(id=new_id(), category=category,
                        location=FlagLocation(kind=FlagLocationKind.SEGMENT, ref=sid),
                        source=source))
    return out


def _hit_flags(hits: Sequence[FieldHit], known: Sequence[Flag], new_id: NewFlagId) -> list[Flag]:
    have = {(f.location.kind, f.location.ref) for f in known
            if f.category is FlagCategory.TRIAGE_FIELD_REJECTED}
    out = []
    for hit in hits:
        if (FlagLocationKind.TRIAGE_FIELD, hit.field) not in have:
            have.add((FlagLocationKind.TRIAGE_FIELD, hit.field))
            out.append(hit_flag(new_id(), hit))
    return out


def _reprompt(messages: list[dict[str, Any]], answer: LlmCallResult,
              errors: Sequence[str]) -> None:
    """Append the model's own output unchanged, then a code-written error naming field paths and
    rules only (09 §4; L43: append-only)."""
    content = [dict(block) for block in answer.content]
    if content:
        messages.append({"role": "assistant", "content": content})
    body = "\n".join([_REPROMPT_INTRO, *[f"- {line}" for line in errors], _REPROMPT_OUTRO])
    messages.append({"role": "user", "content": body})


def _facts(route_: Route, result: TriageResult, flags: Sequence[Flag],
           warnings: Sequence[ParseWarning], item: WorkItem) -> TriageStopFacts:
    codes = tuple(sorted({w.code for w in (*item.parse_warnings, *warnings)}))
    missing: tuple[str, ...] = ()
    if route_.outcome is Outcome.NEEDS_INFO:
        missing = tuple(m.value for m in result.missing_information)
    contradictions: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = ()
    kind = None
    segments: tuple[str, ...] = ()
    if route_.reason is ReasonCode.ST_05:
        contradictions = tuple((tuple(c.side_a), tuple(c.side_b)) for c in result.contradictions)
    if route_.reason is ReasonCode.ST_06:
        kind = result.security_weakening.kind.value
        segments = tuple(result.security_weakening.segments)
    assert route_.outcome is not None
    return TriageStopFacts(route_.outcome, route_.reason, route_.row, result.category.value,
                           tuple(flags), missing, codes, contradictions, kind, segments)


async def run_triage(
    *,
    item: WorkItem,
    flags: Sequence[Flag],
    bound_repo: str,
    first_user_turn: str,
    call_model: CallModel,
    new_flag_id: NewFlagId,
    current_risk: Risk,
    detector: Callable[[str], bool] | None = None,
) -> TriageOutcome:
    """One call plus at most `MAX_REPROMPTS` re-prompts; returns the routed outcome. Exceptions of
    `call_model` (the machine's run-ending stops) propagate unchanged."""
    if detector is None:
        detector = triage_validate.FREE_TEXT_DETECTOR
    messages: list[dict[str, Any]] = [{"role": "user", "content": first_user_turn}]
    known: list[Flag] = list(flags)
    added: list[Flag] = []
    warnings: list[ParseWarning] = []
    risk = current_risk
    reprompts = 0
    calls = 0
    needs_info_reprompted = False
    errors_sent: list[tuple[str, ...]] = []
    last_valid: TriageResult | None = None
    not_built = detector is None
    while True:
        answer = await call_model(messages)
        calls += 1
        stop = answer.stop_reason
        if stop is StopReason.MODEL_CONTEXT_WINDOW_EXCEEDED:
            # 09 §3: the output is untrusted and no further attempt exists for triage.
            return TriageOutcome(None, last_valid, reprompts, calls, added, warnings, risk,
                                 not_built, Outcome.BUDGET_EXHAUSTED, ReasonCode.ST_11,
                                 "triage: the context window was exceeded",
                                 errors_sent=errors_sent)
        if stop is StopReason.MAX_TOKENS:
            # L50; L-F3: one invalid output, never retried with a higher limit.
            validation = Validation(None, ("$: the answer was cut off at max_tokens; answer "
                                           "with a shorter JSON object",))
        else:
            validation = triage_validate.validate(
                extract_text(answer.content), item, known, bound_repo, detector=detector,
                detectors_wired=detector is not None)
        if not validation.valid:
            if reprompts < MAX_REPROMPTS:
                reprompts += 1
                errors_sent.append(validation.errors)
                _reprompt(messages, answer, validation.errors)
                continue
            # R3: an invalid output never reaches the FIX path (L-F23).
            return TriageOutcome(None, last_valid, reprompts, calls, added, warnings, risk,
                                 not_built, Outcome.ESCALATED, ReasonCode.TRIAGE_INVALID,
                                 f"triage output still invalid after {reprompts} re-prompts",
                                 errors_sent=errors_sent)
        result = validation.result
        assert result is not None
        warnings += [w for w in validation.warnings if w not in warnings]
        new = _triage_flags(result, known, new_flag_id)
        new += _hit_flags(validation.hits, [*known, *new], new_flag_id)
        known += new
        added += new
        risk = max_risk(risk, result.model_risk)
        last_valid = result
        not_built = validation.detectors_not_built
        if (result.recommendation is Recommendation.NEEDS_INFO
                and not result.missing_information):
            if not needs_info_reprompted and reprompts < MAX_REPROMPTS:
                needs_info_reprompted = True
                reprompts += 1
                errors = ("missing_information: must name what is missing when "
                          "recommendation is needs_info",)
                errors_sent.append(errors)
                _reprompt(messages, answer, errors)
                continue
            # L-F3: asking for everything is a safe stop.
            result = result.model_copy(update={"missing_information": _ALL_BUT_UNREADABLE})
            last_valid = result
        decision = route(result, item, known, bound_repo, can_reprompt=reprompts < MAX_REPROMPTS)
        if isinstance(decision, Consistency):
            reprompts += 1
            errors_sent.append((decision.error,))
            _reprompt(messages, answer, (decision.error,))
            continue
        outcome = TriageOutcome(decision, result, reprompts, calls, added, warnings, risk,
                                not_built, errors_sent=errors_sent)
        outcome.notes += list(validation.notes)
        if decision.kind is RouteKind.STOP:
            outcome.facts = _facts(decision, result, known, warnings, item)
        return outcome
