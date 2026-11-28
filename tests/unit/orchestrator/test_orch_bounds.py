# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-08 loop-bound and termination tests (a)-(f) of the brief (13 §4 P2-08 acceptance; L13 G2
conditions), with the configured limits of `sentinel.toml`: 12 reproduce turns, 20 fix turns,
N = 2, K = 3, 3 consecutive tool errors, 2 re-prompts, 2 guard rejections. SCRIPTED: offline
test output only (05 §1 rule 3)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from orch_harness import (
    SOURCE_PATH,
    TEST_PATH,
    Script,
    contract_read_at_tree_in_reproducing,
    finish_fix,
    finish_not_reproduced,
    fix_turns,
    make_harness,
    reproduce_turns,
)

from sentinel.domain.run import Outcome
from sentinel.domain.sandbox import SandboxAction
from sentinel.orchestrator.conversation import REPROMPT_TEXT


@pytest.fixture(autouse=True)
def _contract(monkeypatch: pytest.MonkeyPatch) -> None:
    contract_read_at_tree_in_reproducing(monkeypatch)


def _llm_calls(h, run_id: str) -> int:
    """Model calls of the tool loops (P3-05: the one triage call in TRIAGING is not counted)."""
    return len([e for e in h.of_type(run_id, "llm.request") if e["state"] != "TRIAGING"])


def test_limits_come_from_the_configuration(tmp_path):
    h = make_harness(tmp_path)
    loop = h.config.loop
    assert (loop.reproduce_turns, loop.fix_turns) == (12, 20)
    assert (loop.reproduce_attempts, loop.fix_attempts) == (2, 3)
    assert (loop.consecutive_tool_errors, loop.finish_state_reprompts, loop.guard_rejections) == (
        3,
        2,
        2,
    )


# (a) The 12-turn and 20-turn caps end the attempt. -------------------------------------------


def test_a_the_12_turn_reproduce_cap_ends_each_attempt(tmp_path):
    h = make_harness(tmp_path)
    script = Script()
    for _ in range(2 * 12):
        script.turn(("repo_read", {"path": SOURCE_PATH}))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.NEEDS_INFO
    assert h.outcome_event(run_id)["reason"] == "ST-04"
    assert _llm_calls(h, run_id) == 24  # exactly 12 per attempt, then the attempt ended
    assert h.models[-1].remaining == 0
    # Attempt 2 was a fresh conversation: its first request holds only the first user turn.
    second_attempt_first = h.requests()[12]["messages"]
    assert len(second_attempt_first) == 1 and "Attempt 2 of 2" in second_attempt_first[0]["content"]


def test_a_the_20_turn_fix_cap_ends_the_attempt_and_the_next_starts_fresh(tmp_path):
    h = make_harness(tmp_path)
    script = reproduce_turns(Script())
    for _ in range(20):
        script.turn(("repo_read", {"path": SOURCE_PATH}))
    fix_turns(script)  # attempt 2 fixes it
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FIXED
    assert _llm_calls(h, run_id) == 5 + 20 + 3
    fix_attempt_2 = h.requests()[25]["messages"]
    assert len(fix_attempt_2) == 1 and "Fix attempt 2 of 3" in fix_attempt_2[0]["content"]
    run = h.writer.index.read_run(run_id)
    assert run.attempts.fix_used == 2


# (b) N attempts used -> NEEDS_INFO (ST-04) with the combined missing_information. ----------------


def test_b_n_attempts_used_needs_info_with_combined_missing_information(tmp_path):
    h = make_harness(tmp_path)
    script = Script()
    script.turn(("finish_state", finish_not_reproduced("steps", "version")))
    script.turn(("read_work_item", {"part": "previous_attempt"}))
    script.turn(("finish_state", finish_not_reproduced("version", "error_output")))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.NEEDS_INFO
    assert h.outcome_event(run_id)["reason"] == "ST-04"
    report = open(h.of_type(run_id, "report.written")[0]["data"]["path"]).read()
    assert "missing information (combined): steps, version, error_output" in report
    # Attempt 2 is seeded only by the code-written previous_attempt (09 §5).
    finished = [
        e for e in h.of_type(run_id, "tool.finished") if e["data"]["action"] == "read_work_item"
    ]
    assert finished
    seeded = h.requests()[2]["messages"][-1]["content"][0]["content"]
    assert "Previous reproduce attempt 1 ended: finished." in seeded
    assert "could not reproduce" not in seeded  # model prose is never carried forward


# (c) K attempts used -> FAILED (ST-10). -----------------------------------------------------------


def test_c_k_attempts_used_failed(tmp_path):
    h = make_harness(tmp_path)
    h.sandbox.plays[SandboxAction.V3_SUITE] = [(1, "1 failed, 2 passed\n")]
    script = fix_turns(reproduce_turns(Script()))
    script.turn(("finish_state", finish_fix()))  # attempt 2, the conversation continues
    script.turn(("finish_state", finish_fix()))  # attempt 3
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FAILED
    assert h.outcome_event(run_id)["reason"] == "ST-10"
    run = h.writer.index.read_run(run_id)
    assert run.attempts.fix_used == 3
    suites = [e for e in h.evidence(run_id) if e["kind"] == "suite_passed"]
    assert [e["status"] for e in suites] == ["failed", "failed", "failed"]
    assert h.forge.calls == []  # nothing proposed


# (d) The limit of 3 consecutive tool errors is enforced. -----------------------------------------


def test_d_three_consecutive_tool_errors_end_the_attempt(tmp_path):
    h = make_harness(tmp_path)
    script = Script()
    for _ in range(2 * 3):
        script.turn(("repo_read", {"path": "roombook/missing.py"}))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.NEEDS_INFO
    assert _llm_calls(h, run_id) == 6  # 3 per attempt
    failed = [e for e in h.of_type(run_id, "tool.failed") if e["data"]["action"] == "repo_read"]
    assert len(failed) == 6


def test_d_a_successful_call_resets_the_error_streak(tmp_path):
    h = make_harness(tmp_path)
    script = Script()
    script.turn(("repo_read", {"path": "roombook/missing.py"}))
    script.turn(("repo_read", {"path": "roombook/missing.py"}))
    script.turn(("repo_read", {"path": SOURCE_PATH}))
    script.turn(("repo_read", {"path": "roombook/missing.py"}))
    script.turn(("repo_read", {"path": "roombook/missing.py"}))
    script.turn(("repo_read", {"path": "roombook/missing.py"}))
    for _ in range(3):
        script.turn(("repo_read", {"path": "roombook/missing.py"}))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.NEEDS_INFO
    assert _llm_calls(h, run_id) == 6 + 3


# (e) At most 2 finish_state re-prompts and 2 guard rejections per attempt. ------------------------


def test_e_two_reprompts_then_the_attempt_ends(tmp_path):
    h = make_harness(tmp_path)
    script = Script()
    for _ in range(3):
        script.say("I think the bug is in the overlap check.")
    for _ in range(3):
        script.say("Still thinking.")
    run_id, outcome = h.run(script)
    assert outcome is Outcome.NEEDS_INFO
    assert _llm_calls(h, run_id) == 6  # 1 + 2 re-prompts per attempt
    third = h.requests()[2]["messages"]
    assert third[-1] == {"role": "user", "content": REPROMPT_TEXT}


def test_e_schema_invalid_finish_state_counts_as_a_reprompt(tmp_path):
    h = make_harness(tmp_path)
    script = Script()
    for _ in range(2 * 3):
        script.turn(("finish_state", {"outcome": "reproduced"}))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.NEEDS_INFO
    assert _llm_calls(h, run_id) == 6
    # A schema error is returned to the model and never counted (03 §5; L208 reading 1).
    assert h.writer.index.read_run(run_id).security_deny_count == 0


def test_e_two_guard_rejections_then_the_attempt_ends(tmp_path):
    h = make_harness(tmp_path)
    script = Script()
    # The test file was never written by write_new_test: guard check (1) rejects it.
    for _ in range(2 * 3):
        script.turn(
            (
                "finish_state",
                {
                    "outcome": "reproduced",
                    "test_file": TEST_PATH,
                    "failure_signature": {
                        "test_id": f"{TEST_PATH}::test_x",
                        "exception_type": "AssertionError",
                        "message_substring": None,
                    },
                    "evidence": "e",
                    "suspected_location": [],
                    "missing_information": [],
                    "escalate_reason": None,
                    "actions_summary": [],
                },
            )
        )
    run_id, outcome = h.run(script)
    assert outcome is Outcome.NEEDS_INFO
    assert _llm_calls(h, run_id) == 6  # rejections 1 and 2 returned, the 3rd ends the attempt
    second = h.requests()[1]["messages"][-1]["content"][0]["content"]
    assert "was not written by write_new_test in this run" in second


# (f) A tiny budget -> BUDGET_EXHAUSTED with a partial report (05 §4 row 14). -----------------------


def test_f_tiny_budget_ends_budget_exhausted_with_a_partial_report(tmp_path):
    h = make_harness(tmp_path, run_usd=Decimal("0.001"))
    run_id, outcome = h.run(reproduce_turns(Script()))
    assert outcome is Outcome.BUDGET_EXHAUSTED
    assert h.outcome_event(run_id)["reason"] == "ST-11"
    assert h.models[-1].requests == []  # the reservation refused the first call: nothing sent
    report = h.of_type(run_id, "report.written")
    assert report and report[0]["data"]["outcome"] == "BUDGET_EXHAUSTED"
    assert h.types(run_id)[-1] == "trace.closed"


def test_f_budget_runs_out_mid_run_partial_report_keeps_the_evidence(tmp_path):
    h = make_harness(tmp_path, run_usd=Decimal("0.13"))
    script = reproduce_turns(Script())
    for _ in range(20):
        script.turn(("repo_read", {"path": SOURCE_PATH}))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.BUDGET_EXHAUSTED
    text = open(h.of_type(run_id, "report.written")[0]["data"]["path"]).read()
    assert "V1 repro_failed: passed" in text  # the partial report lists what was done
