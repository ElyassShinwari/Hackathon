# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-08 tests (g), (h) and (j) of the brief, plus the other stop reasons of 03 §5 / 09 §3:
several calls in one turn (L21; REG §7a O3), self-correction (REG J-10), pause_turn, unknown stop
reasons and refusals (L37, L41; 14 L180), max_tokens (L50), context overflow and the heartbeat.
SCRIPTED: offline test output only (05 §1 rule 3)."""

from __future__ import annotations

import pytest
from orch_harness import (
    SOURCE_PATH,
    SUITE_PASS_OUTPUT,
    Script,
    contract_read_at_tree_in_reproducing,
    finish_fix,
    fix_turns,
    make_harness,
    reproduce_turns,
)

from sentinel.domain.run import Outcome
from sentinel.domain.sandbox import SandboxAction
from sentinel.llm.scripted import ScriptedTurn


@pytest.fixture(autouse=True)
def _contract(monkeypatch: pytest.MonkeyPatch) -> None:
    contract_read_at_tree_in_reproducing(monkeypatch)


# (g) Three calls in one turn, the second DENIED. ----------------------------------------------


def test_g_three_calls_second_denied_first_runs_third_not_executed_one_message(tmp_path):
    h = make_harness(tmp_path)
    script = Script()
    script.turn(
        ("repo_read", {"path": SOURCE_PATH}),
        ("repo_read", {"path": ".env"}),
        ("repo_list", {"path": "."}),
    )
    reproduce_turns(script)
    fix_turns(script)
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FIXED
    events = h.events(run_id)
    requested = [
        e for e in events if e["type"] == "tool.requested" and e["data"]["requester"] == "model"
    ][:3]
    assert [e["data"]["action"] for e in requested] == ["repo_read", "repo_read", "repo_list"]
    decisions = [
        e["data"]
        for e in events
        if e["type"] == "policy.decision" and e["data"]["action"] in ("repo_read", "repo_list")
    ][:3]
    assert [d["decision"] for d in decisions] == ["ALLOW", "DENY", "ALLOW"]
    assert decisions[1]["counted"] is True  # POL-03, model-supplied path (L28)
    results = [
        e["data"]
        for e in events
        if e["type"] in ("tool.finished", "tool.failed")
        and e["data"]["action"] in ("repo_read", "repo_list")
    ][:2]
    assert results[0]["action"] == "repo_read" and results[0]["result_class"] == "ok"
    assert results[1]["action"] == "repo_list" and results[1]["result_class"] == "not_executed"
    # All three results go back in one user message, in call order.
    message = h.requests()[1]["messages"][-1]
    blocks = message["content"]
    assert message["role"] == "user" and len(blocks) == 3
    assert "untrusted_data" in blocks[0]["content"] and not blocks[0]["is_error"]
    assert blocks[1]["content"].startswith("DENIED by POL-03")
    assert blocks[2]["content"].startswith("Not executed")
    assert h.writer.index.read_run(run_id).security_deny_count == 1
    flags = h.writer.index.read_run(run_id).flags
    assert [(f.category.value, f.location.ref) for f in flags] == [("security_deny", "POL-03")]


# (h) Self-correction: V3 fails once, the failure comes back, attempt 2 passes. ------------------


def test_h_self_correction_v3_fails_once_feedback_then_attempt_2_passes(tmp_path):
    h = make_harness(tmp_path)
    h.sandbox.plays[SandboxAction.V3_SUITE] = [
        (1, "FAILED tests/test_core.py::test_x\n"),
        (0, SUITE_PASS_OUTPUT),
    ]
    script = fix_turns(reproduce_turns(Script()))
    script.turn(("finish_state", finish_fix()))  # attempt 2 continues the conversation
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FIXED
    # The fixer's finish_state result carries the code-written failure (03 §4; 09 §6).
    retry = h.requests()[-1]["messages"]
    result = retry[-1]["content"][-1]
    assert result["type"] == "tool_result"
    assert "Verification failed at V3 (the full test suite): exit 1" in result["content"]
    assert "FAILED tests/test_core.py::test_x" in result["content"]
    # The conversation continued (append-only, L43): attempt 1's messages are its prefix.
    attempt_1 = h.requests()[-2]["messages"]
    assert retry[: len(attempt_1)] == attempt_1
    suites = [e["status"] for e in h.evidence(run_id) if e["kind"] == "suite_passed"]
    assert suites == ["failed", "passed"]
    assert h.writer.index.read_run(run_id).attempts.fix_used == 2


# (j) pause_turn, unknown stop reason, refusals. -------------------------------------------------


def test_j_pause_turn_ends_escalated(tmp_path):
    h = make_harness(tmp_path)
    run_id, outcome = h.run(Script().say("pausing", stop="pause_turn"))
    assert outcome is Outcome.ESCALATED
    assert h.outcome_event(run_id)["outcome"] == "ESCALATED"


def test_j_unknown_stop_reason_ends_error(tmp_path):
    h = make_harness(tmp_path)
    run_id, outcome = h.run(Script().say("odd", stop="something_new"))
    assert outcome is Outcome.ERROR
    assert h.outcome_event(run_id)["reason"] == "ST-13"


def test_j_refusal_whose_same_call_fallback_also_refuses_ends_escalated_st15(tmp_path):
    h = make_harness(tmp_path)
    script = Script()
    script.raw(ScriptedTurn(stop_reason="refusal", refusal_category="cyber"))
    script.raw(ScriptedTurn(stop_reason="refusal", refusal_category="cyber"))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.ESCALATED
    assert h.outcome_event(run_id)["reason"] == "ST-15"
    attempts = h.loop_events(run_id, "llm.attempt")
    assert [a["data"]["fallback"] for a in attempts] == [False, True]


def test_j_refusal_then_successful_fallback_is_logged_and_the_run_continues(tmp_path):
    h = make_harness(tmp_path)
    script = Script()
    script.raw(ScriptedTurn(stop_reason="refusal", refusal_category="cyber"))
    fix_turns(reproduce_turns(script))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FIXED  # L41; 14 L180: not escalated
    attempts = h.loop_events(run_id, "llm.attempt")
    assert attempts[0]["data"]["outcome"] == "refusal" and attempts[1]["data"]["fallback"]


def test_j_refusals_in_different_calls_never_add_up(tmp_path):
    h = make_harness(tmp_path)
    script = Script()
    script.raw(ScriptedTurn(stop_reason="refusal", refusal_category="cyber"))
    script.turn(("read_work_item", {"part": "excerpt"}))  # fallback answers
    script.raw(ScriptedTurn(stop_reason="refusal", refusal_category="cyber"))
    script.turn(("repo_read", {"path": SOURCE_PATH}))  # fallback answers again
    script.turn(
        (
            "write_new_test",
            {
                "path": "tests/test_sentinel_touching.py",
                "content": __import__("orch_harness").TEST_CONTENT,
            },
        )
    )
    script.turn(("finish_state", __import__("orch_harness").finish_reproduced()))
    fix_turns(script)
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FIXED


def test_j_reasoning_extraction_refusal_has_no_fallback_and_escalates(tmp_path):
    h = make_harness(tmp_path)
    script = Script().raw(
        ScriptedTurn(stop_reason="refusal", refusal_category="reasoning_extraction")
    )
    run_id, outcome = h.run(script)
    assert outcome is Outcome.ESCALATED
    assert len(h.loop_events(run_id, "llm.attempt")) == 1


# max_tokens, context overflow, heartbeat. --------------------------------------------------------


def test_max_tokens_turn_fails_its_tool_call_never_runs_and_the_loop_continues(tmp_path):
    h = make_harness(tmp_path)
    script = Script()
    script.turn(
        ("write_new_test", {"path": "tests/test_sentinel_bad.py", "content": "x = 1\n"}),
        stop="max_tokens",
    )
    fix_turns(reproduce_turns(script))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FIXED
    assert "tests/test_sentinel_bad.py" not in h.repo.files  # never executed (L50)
    # The failed turn added nothing to the conversation (append-only, nothing untrusted kept).
    assert h.requests()[0]["messages"] == h.requests()[1]["messages"]


def test_an_empty_end_turn_after_tool_results_is_one_bounded_reprompt(tmp_path):
    """09 §3: an empty `end_turn` right after tool results gets one bounded re-prompt. No text
    may follow `tool_result` blocks (L43), so the same conversation is re-sent unchanged."""
    h = make_harness(tmp_path)
    script = Script()
    script.turn(("read_work_item", {"part": "excerpt"}))
    script.raw(ScriptedTurn(content=(), stop_reason="end_turn"))
    script.turn(("repo_read", {"path": SOURCE_PATH}))
    script.turn(
        (
            "write_new_test",
            {
                "path": "tests/test_sentinel_touching.py",
                "content": __import__("orch_harness").TEST_CONTENT,
            },
        )
    )
    script.turn(("finish_state", __import__("orch_harness").finish_reproduced()))
    fix_turns(script)
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FIXED
    assert h.requests()[1]["messages"] == h.requests()[2]["messages"]


def test_context_overflow_on_the_last_attempt_ends_budget_exhausted(tmp_path):
    h = make_harness(tmp_path)
    script = Script()
    script.say("...", stop="model_context_window_exceeded")
    script.say("...", stop="model_context_window_exceeded")
    run_id, outcome = h.run(script)
    assert outcome is Outcome.BUDGET_EXHAUSTED
    assert len(h.loop_events(run_id, "llm.request")) == 2  # attempt 2 started fresh


def test_heartbeat_events_every_interval(tmp_path):
    h = make_harness(tmp_path, heartbeat=0.02)
    original = h.sandbox.run

    def slow_run(request, **kwargs):
        import time

        time.sleep(0.15)
        return original(request, **kwargs)

    h.sandbox.run = slow_run  # type: ignore[method-assign]
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED
    beats = h.of_type(run_id, "heartbeat")
    assert len(beats) >= 3
    assert all(b["actor"] == "system" for b in beats)
    assert h.writer.index.read_run(run_id).heartbeat_at is not None
