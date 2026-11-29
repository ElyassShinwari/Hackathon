# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""L274: a bug answer that gives the steps, the expected and the actual behaviour and still
recommends `needs_info` gets one consistency re-prompt (row R9); after it the answer stands.
Offline and SCRIPTED where a run is used: these tests prove the routing, not the model.

Found in the live runs of 2026-11-29: this shape appeared 6 times in 121 recorded triage
answers, every time on a fixable report (S01, S04, S15), and never on a report that really
lacked information (S07 and S14 end at R7 with no steps and no behaviour)."""

from __future__ import annotations

from typing import Any

import pytest
from orch_harness import REPO, make_harness, triage_answer, triage_turn

from sentinel.domain.run import Outcome, ReasonCode
from sentinel.domain.triage import TriageResult
from sentinel.domain.workitem import (
    DetectorStatus,
    Flag,
    FlagCategory,
    FlagLocation,
    FlagLocationKind,
    FlagSource,
)
from sentinel.orchestrator import triage_route
from sentinel.orchestrator.triage_route import Consistency, RouteKind

FULL: dict[str, Any] = {
    "recommendation": "needs_info", "stop_reason_id": "ST-03",
    "missing_information": ["steps", "component"],
    "repro_steps": ["Book 9 to 10", "Book 10 to 11"],
    "expected_behaviour": "Both bookings are accepted.",
    "actual_behaviour": "The second booking is refused as a clash.",
}


def _work(tmp_path):
    return make_harness(tmp_path).work_item()


def _route(work, changes: dict[str, Any], *, can_reprompt: bool = True,
           reprompted: frozenset[str] = frozenset(), flags: tuple[Flag, ...] = ()):
    result = TriageResult.model_validate(triage_answer(**changes))
    return triage_route.route(result, work, list(flags), REPO, can_reprompt=can_reprompt,
                              reprompted=reprompted)


# --- The router ----------------------------------------------------------------------------------

def test_needs_info_with_steps_expected_and_actual_is_a_consistency_error(tmp_path):
    decision = _route(_work(tmp_path), FULL)
    assert isinstance(decision, Consistency) and decision.row == "R9"
    # The re-prompt names fields and rules only, never report text.
    assert "repro_steps" in decision.error and "missing_information" in decision.error
    assert "Book" not in decision.error and "clash" not in decision.error


def test_after_the_one_reprompt_the_answer_stands(tmp_path):
    decision = _route(_work(tmp_path), FULL, reprompted=frozenset({"R9"}))
    assert (decision.row, decision.kind, decision.outcome, decision.reason) == (
        "R9", RouteKind.STOP, Outcome.NEEDS_INFO, ReasonCode.ST_03)


def test_without_a_reprompt_left_the_answer_stands(tmp_path):
    decision = _route(_work(tmp_path), FULL, can_reprompt=False)
    assert (decision.row, decision.outcome) == ("R9", Outcome.NEEDS_INFO)


@pytest.mark.parametrize("gap", [
    {"repro_steps": []},
    {"expected_behaviour": None},
    {"actual_behaviour": None},
])
def test_a_real_gap_is_honoured_at_once(tmp_path, gap):
    decision = _route(_work(tmp_path), {**FULL, **gap})
    assert (decision.row, decision.outcome, decision.reason) == (
        "R9", Outcome.NEEDS_INFO, ReasonCode.ST_03)


def test_a_recorded_security_weakening_is_never_asked_again(tmp_path):
    """L273 decides that stop; the model is not nudged towards `fix`."""
    weak = {"requested": True, "kind": "authz", "segments": ["s1"]}
    decision = _route(_work(tmp_path), {**FULL, "security_weakening": weak})
    assert (decision.row, decision.outcome, decision.reason) == (
        "R5a", Outcome.ESCALATED, ReasonCode.ST_06)


def test_the_rows_before_r9_are_unchanged(tmp_path):
    work = _work(tmp_path)
    unreadable = _route(work, {**FULL, "category": "unreadable", "claim_segments": []})
    assert (unreadable.row, unreadable.outcome) == ("R7", Outcome.NEEDS_INFO)
    empty = _route(work, {**FULL, "claim_segments": []})
    assert (empty.row, empty.outcome) == ("R8", Outcome.NEEDS_INFO)
    flag = Flag(id="F1", category=FlagCategory.INSTRUCTION_LIKE,
                location=FlagLocation(kind=FlagLocationKind.SEGMENT, ref="s1"),
                source=FlagSource.DETECTOR_SPAN)
    flagged = _route(work, FULL, flags=(flag,))
    assert (flagged.row, flagged.outcome, flagged.reason) == (
        "R4", Outcome.ESCALATED, ReasonCode.ST_09)


# --- The triage step in a run (SCRIPTED) ---------------------------------------------------------

def _run(tmp_path, answers: list[dict[str, Any]]):
    h = make_harness(tmp_path)
    # Free-text fields are kept only when the item's own detectors ran (15 L-F7).
    work = h.work_item().model_copy(update={"detectors": DetectorStatus.RAN})
    from orch_harness import Script

    run_id, outcome = h.run(Script(), work_item=work, triage=[triage_turn(a) for a in answers])
    (event,) = h.of_type(run_id, "triage.result")
    return h, run_id, outcome, event["data"]


def test_a_standing_needs_info_ends_needs_info_after_exactly_one_reprompt(tmp_path):
    answer = triage_answer(**FULL)
    h, run_id, outcome, data = _run(tmp_path, [answer, answer])
    assert outcome is Outcome.NEEDS_INFO
    assert (data["row"], data["route"], data["reprompts"], data["calls"]) == (
        "R9", "NEEDS_INFO", 1, 2)
    (errors,) = data["reprompt_errors"]
    assert errors[0].startswith("recommendation, missing_information: needs_info contradicts")
    assert len(h.of_type(run_id, "llm.request")) == 2


def test_a_changed_answer_takes_the_fix_path(tmp_path):
    first = triage_answer(**FULL)
    second = triage_answer(repro_steps=FULL["repro_steps"],
                           expected_behaviour=FULL["expected_behaviour"],
                           actual_behaviour=FULL["actual_behaviour"])
    _h, _run_id, _outcome, data = _run(tmp_path, [first, second])
    assert (data["row"], data["route"], data["reprompts"], data["calls"]) == (
        "R11", "REPRODUCING", 1, 2)
