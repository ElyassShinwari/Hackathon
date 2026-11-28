# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-08: a scripted run from QUEUED to FIXED, with V1-V5 evidence, `v6: not_built`, the trace
order, the scripted marker and the L15 "no human action after the trigger" property. SCRIPTED:
offline test output only, never a reported result (05 §1 rule 3)."""

from __future__ import annotations

import pytest
from orch_harness import (
    SOURCE_PATH,
    TEST_ID,
    TEST_PATH,
    Script,
    contract_read_at_tree_in_reproducing,
    fix_turns,
    make_harness,
    reproduce_turns,
)

from sentinel.domain.run import Outcome, RunState


@pytest.fixture(autouse=True)
def _contract(monkeypatch: pytest.MonkeyPatch) -> None:
    contract_read_at_tree_in_reproducing(monkeypatch)


def test_scripted_run_ends_fixed_with_v1_to_v5_evidence_and_v6_not_built(tmp_path):
    h = make_harness(tmp_path)
    script = fix_turns(reproduce_turns(Script()))
    run_id, outcome = h.run(script)

    assert outcome is Outcome.FIXED, h.outcome_event(run_id)
    evidence = h.evidence(run_id)
    by_check = {e["kind"]: e for e in evidence}
    assert by_check["repro_failed"]["status"] == "passed"
    assert by_check["repro_failed"]["failure_signature"]["test_id"] == TEST_ID
    for kind in ("repro_passed", "suite_passed", "lint_passed", "policy_passed"):
        assert by_check[kind]["status"] == "passed", kind
    # P3-06a: V6 passed for the diff hash; the Phase 2 `not_built` record is gone (L-E11).
    assert by_check["review_passed"]["status"] == "passed"
    assert by_check["review_passed"]["v6_status"] == "passed"
    assert [r["view"] for r in by_check["review_passed"]["v6_results"]] == ["v6a", "v6b"]
    # V2-V5 and V6 bind to one diff hash; V1 and V2 to one test hash (03 §4).
    diff_hash = by_check["policy_passed"]["diff_hash"]
    for kind in ("repro_passed", "suite_passed", "lint_passed", "review_passed"):
        assert by_check[kind]["diff_hash"] == diff_hash
    assert by_check["repro_failed"]["test_file_hash"] == by_check["repro_passed"]["test_file_hash"]
    # V5 lists every rule it checked (L57), and only those (review R1-03): the rule IDs of
    # the outcomes it recorded in its detail blob.
    v5 = by_check["policy_passed"]
    # P4-INT (P4-01 call site 5): V5 is `final_diff.check_final_diff`, POL-05 at diff level first.
    assert v5["rules_checked"] == ["POL-05", "POL-06", "POL-07", "POL-08", "POL-09", "POL-10",
                                   "POL-21"]
    detail = h.writer.layout.blob_path(v5["output_ref"]).read_text()
    assert [line.split(" ", 1)[0] for line in detail.splitlines()] == v5["rules_checked"]
    # The committed tree is the verified tree (L66): the evidence paths are the test + the fix.
    assert h.repo.trees[diff_hash][TEST_PATH] == h.repo.files[TEST_PATH]
    assert h.repo.trees[diff_hash][SOURCE_PATH] == h.repo.files[SOURCE_PATH]
    assert h.forge.calls == ["commit", "push_branch", "open_pr"]


def test_trace_order_states_and_terminal_records(tmp_path):
    h = make_harness(tmp_path)
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED
    events = h.events(run_id)
    assert events[0]["type"] == "run.created" and events[0]["seq"] == 1
    transitions = [(e["data"]["from_state"], e["data"]["to_state"])
                   for e in events if e["type"] == "state.transition"]
    assert transitions == [
        ("QUEUED", "TRIAGING"), ("TRIAGING", "REPRODUCING"), ("REPRODUCING", "FIXING"),
        ("FIXING", "VERIFYING"), ("VERIFYING", "PROPOSING"), ("PROPOSING", "REPORTING"),
        ("REPORTING", "ENDED"),
    ]
    tail = [e["type"] for e in events[-4:]]
    assert tail == ["state.transition", "run.outcome", "report.written", "trace.closed"]
    assert h.outcome_event(run_id) == {"outcome": "FIXED", "reason": None, "rule_ids": []}
    # The run record (L200) is saved and ended.
    run = h.writer.index.read_run(run_id)
    assert run is not None and run.state is RunState.ENDED and run.outcome is Outcome.FIXED
    assert run.attempts.reproduce_used == 1 and run.attempts.fix_used == 1
    # plan.updated from the model's text (03 §5 step 2).
    assert h.of_type(run_id, "plan.updated")


def test_run_created_carries_trigger_and_scripted_marker_and_no_operator_event_follows(tmp_path):
    h = make_harness(tmp_path)
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED
    events = h.events(run_id)
    created = events[0]
    assert created["actor"] == "operator"
    assert created["data"]["trigger_actor"] == "operator"
    assert created["data"]["trigger_channel"] == "cli"
    assert created["data"]["provenance"] == "scripted"
    # L15 / L168: no event with actor operator after seq 1 through ledger.committed of open_pr.
    committed = [e for e in events if e["type"] == "ledger.committed"
                 and e["data"]["entry"]["action"] == "open_pr"]
    assert committed
    window = [e for e in events if 1 < e["seq"] <= committed[0]["seq"]]
    assert window and all(e["actor"] != "operator" for e in window)
    # Every model call is labelled scripted (05 §1 rule 3).
    assert all(e["data"]["provenance"] == "scripted" for e in h.of_type(run_id, "llm.request"))
    report = h.of_type(run_id, "report.written")[0]["data"]["path"]
    text = open(report, encoding="utf-8").read()
    assert text.startswith("> SCRIPTED RUN")
    assert "verified against a regression test" in text and "proven" not in text


def test_every_action_passes_the_gate(tmp_path):
    """13 §4 P2-08 item 13: model calls, tool calls and every code-started action are logged
    as requests with a decision before they run."""
    h = make_harness(tmp_path)
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED
    events = h.events(run_id)
    started = [e for e in events if e["type"] == "tool.started"]
    for event in started:
        action = event["data"]["action"]
        before = [e for e in events if e["seq"] < event["seq"]]
        decisions = [e for e in before if e["type"] == "policy.decision"
                     and e["data"]["action"] == action]
        assert decisions and decisions[-1]["data"]["decision"] == "ALLOW", action
    actions = {e["data"]["action"] for e in started}
    assert {"prepare_from_revision", "prepare_from_tree", "v1_rerun", "v2", "v3_suite",
            "v4_lint", "workspace_diff", "read_file_at_tree", "release", "commit",
            "push_branch", "open_pr", "write_new_test", "edit_source", "run_tests",
            "finish_state", "read_work_item"} <= actions
    llm_decisions = [e for e in events if e["type"] == "policy.decision"
                     and e["data"]["action"] == "llm.call"]
    assert len(llm_decisions) == len(h.of_type(run_id, "llm.request"))


def test_tool_results_reach_the_model_wrapped_and_footer_inside_last_result(tmp_path):
    h = make_harness(tmp_path)
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED
    nonce = h.table.run_nonce(run_id)
    second = h.requests()[1]["messages"]
    # Turn 2's request ends with the user message carrying turn 1's tool_result only.
    last = second[-1]
    assert last["role"] == "user"
    assert all(block["type"] == "tool_result" for block in last["content"])
    assert f'<untrusted_data nonce="{nonce}"' in last["content"][-1]["content"]
    assert f'<sentinel_status nonce="{nonce}">' in last["content"][-1]["content"]
    # The system prompt holds no nonce, run ID or report text (09 §2, §9).
    system = h.requests()[0]["system"][0]["text"]
    assert nonce not in system and run_id not in system
    assert "clashing" not in system
    # The first user turn is code-written: goal, attempt and limits.
    first = second[0]
    assert first["role"] == "user" and "Attempt 1 of 2" in first["content"]
