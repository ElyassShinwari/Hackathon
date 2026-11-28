# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Regression tests for the P2-12 reviewer 1 findings on P2-08 (R1-01 ... R1-11), at the level of
a whole scripted run. SCRIPTED: offline test output only (05 §1 rule 3)."""

from __future__ import annotations

import threading
import time

import pytest
from orch_harness import (
    SOURCE_PATH,
    TEST_CONTENT,
    TEST_PATH,
    V1_FAIL_OUTPUT,
    Script,
    contract_read_at_tree_in_reproducing,
    finish_fix,
    finish_reproduced,
    fix_turns,
    make_harness,
    reproduce_turns,
    triage_turn,
)

from sentinel.domain.common import Actor
from sentinel.domain.policy import Decision
from sentinel.domain.run import KillChannel, Outcome
from sentinel.domain.sandbox import SandboxAction
from sentinel.killswitch import KillSwitch
from sentinel.llm.scripted import ScriptedHang, ScriptedModel
from sentinel.orchestrator.machine import OrchestratorConfig
from sentinel.policy import rules


@pytest.fixture(autouse=True)
def _contract(monkeypatch: pytest.MonkeyPatch) -> None:
    contract_read_at_tree_in_reproducing(monkeypatch)


def _decisions(h, run_id: str, action: str) -> list[dict]:
    return [
        e["data"] for e in h.of_type(run_id, "policy.decision") if e["data"]["action"] == action
    ]


# --- R1-01 -------------------------------------------------------------------------------------


def test_r1_01_a_test_that_prints_is_refused_before_code_runs_it(tmp_path):
    h = make_harness(tmp_path)
    spoof = TEST_CONTENT.replace(
        "def test_", "def helper():\n    print('x.py:1: AssertionError')\n\n\ndef test_"
    )
    script = Script()
    script.turn(("write_new_test", {"path": TEST_PATH, "content": spoof}))
    script.turn(("finish_state", finish_reproduced()))
    reproduce_turns(script)  # the model rewrites the test without the print and goes on
    fix_turns(script)
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FIXED
    rejection = h.requests()[2]["messages"][-1]["content"][0]["content"]
    assert "the test uses print" in rejection
    v1_runs = [r for r in h.sandbox.runs if r.action is SandboxAction.V1_RERUN]
    assert len(v1_runs) == 1  # code never ran the printing test


# --- R1-02: one writer of the terminal state ------------------------------------------------


class _SlowClose:
    def __init__(self, inner, delay):
        self._inner, self._delay = inner, delay

    def close_run(self, *args, **kwargs):
        time.sleep(self._delay)
        return self._inner.close_run(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._inner, name)


class _SlowKiller:
    def __init__(self, inner, delay):
        self._inner, self._delay = inner, delay

    def kill_by_label(self, *args, **kwargs):
        time.sleep(self._delay)
        return self._inner.kill_by_label(*args, **kwargs)


def _kill_run(tmp_path, mode: str):
    def factory(**parts):
        return KillSwitch(
            stop_file=parts["settings"].stop_file,
            state_store=parts["store"],
            event_sink=_SlowClose(parts["writer"], 1.0) if mode == "close" else parts["writer"],
            label_killer=_SlowKiller(parts["sandbox"], 0.6)
            if mode == "killer"
            else parts["sandbox"],
            ledger_reader=parts["writer"].index,
            report_dir=parts["tmp"] / "kill-reports",
            flag=parts["flag"],
            poll_s=0.05,
            exit_fn=lambda code: None,
        )

    h = make_harness(tmp_path, kill_switch_factory=factory)
    h.orch._config = OrchestratorConfig(**{**h.orch._config.__dict__, "kill_wait_seconds": 0.3})
    switch = h.orch._kill_switch
    switch.start()
    try:
        script = Script()
        script.turn(("read_work_item", {"part": "excerpt"}))
        script.raw(ScriptedHang())
        model = ScriptedModel([triage_turn(), *script.steps])
        h.models.append(model)
        handle = h.orch.create_run(h.work_item(), "judge", model_adapter=model)

        def kill_when_in_flight() -> None:
            deadline = time.monotonic() + 10
            while not model.in_flight.is_set() and time.monotonic() < deadline:
                time.sleep(0.01)
            switch.request(KillChannel.CLI, Actor.OPERATOR, "R1-02 test")

        killer = threading.Thread(target=kill_when_in_flight)
        killer.start()
        outcome = h.orch.start_run(handle)
        killer.join(5)
        switch.wait_done(10)
    finally:
        switch.shutdown()
    return h, handle.run_id, outcome


@pytest.mark.parametrize("mode", ["close", "killer"])
def test_r1_02_a_slow_kill_path_is_still_the_only_writer_of_cancelled(tmp_path, mode):
    """The reviewer's experiment E2, both variants: the kill path takes longer than
    `kill_wait_seconds` (slow `close_run`; slow label kill)."""
    h, run_id, outcome = _kill_run(tmp_path, mode)
    assert outcome is Outcome.CANCELLED
    outcomes = h.of_type(run_id, "run.outcome")
    assert len(outcomes) == 1
    assert "by the kill switch" in outcomes[0]["summary"]  # the kill thread's record (L58)
    assert len(h.of_type(run_id, "report.written")) == 1
    assert len(h.of_type(run_id, "trace.closed")) == 1
    ended = [e for e in h.of_type(run_id, "state.transition") if e["data"]["to_state"] == "ENDED"]
    assert len(ended) == 1
    assert not (h.config.report_dir / f"{run_id}.md").exists()  # P2-08 wrote no report
    run = h.writer.index.read_run(run_id)
    assert run.outcome is Outcome.CANCELLED


# --- R1-04: POL-16 counts each tool call when it is admitted -----------------------------------


def test_r1_04_one_call_left_runs_one_and_stops_the_rest(tmp_path):
    h = make_harness(tmp_path)
    script = Script().turn(
        ("repo_read", {"path": SOURCE_PATH}),
        ("repo_read", {"path": SOURCE_PATH}),
        ("repo_read", {"path": SOURCE_PATH}),
    )
    model = ScriptedModel([triage_turn(), *script.steps])
    h.models.append(model)
    handle = h.orch.create_run(h.work_item(), "judge", model_adapter=model)
    run = h.table.run(handle.run_id)
    h.table.update_run(
        handle.run_id, limits=run.limits.model_copy(update={"max_tool_calls": 1}).model_dump()
    )
    outcome = h.orch.start_run(handle)
    assert outcome is Outcome.BUDGET_EXHAUSTED
    started = [
        e for e in h.of_type(handle.run_id, "tool.started") if e["data"]["action"] == "repo_read"
    ]
    assert len(started) == 1
    reads = _decisions(h, handle.run_id, "repo_read")
    assert [d["decision"] for d in reads] == ["ALLOW", "BUDGET_EXHAUSTED", "BUDGET_EXHAUSTED"]
    assert h.writer.index.read_run(handle.run_id).usage.tool_calls == 1


# --- R1-05: model-supplied values are labelled as such ---------------------------------------


def test_r1_05_v2_commit_and_reads_mark_model_supplied_values(tmp_path, monkeypatch):
    h = make_harness(tmp_path)
    original = rules.pol11_node_ids
    seen = {"v2": 0}

    def deny_first_v2(node_ids, test_file=None):
        if test_file is None:  # V2 (the V1 re-run passes its test file)
            seen["v2"] += 1
            if seen["v2"] == 1:
                return rules.rule_outcome("POL-11", Decision.DENY, "forced by the test")
        return original(node_ids, test_file)

    monkeypatch.setattr(rules, "pol11_node_ids", deny_first_v2)
    script = fix_turns(reproduce_turns(Script()))
    script.turn(("finish_state", finish_fix()))  # fix attempt 2 after the refused V2
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FIXED
    v2 = _decisions(h, run_id, "v2")
    assert v2[0]["decision"] == "DENY" and v2[0]["model_supplied"] == ["node_ids"]
    assert v2[0]["counted"] is True and v2[0]["code_derived_deny"] is False  # L28, not ERROR
    assert h.writer.index.read_run(run_id).security_deny_count == 1
    assert _decisions(h, run_id, "commit")[0]["model_supplied"] == ["paths"]
    assert all(d["model_supplied"] == ["path"] for d in _decisions(h, run_id, "read_file_at_tree"))


# --- R1-07: the turn's counted DENYs are recorded before the run ends -----------------------


def test_r1_07_a_turn_ending_at_the_budget_still_records_its_denies_and_escalates(tmp_path):
    h = make_harness(tmp_path)
    script = Script().turn(
        *[("repo_read", {"path": ".env"})] * 3, ("repo_read", {"path": SOURCE_PATH})
    )
    model = ScriptedModel([triage_turn(), *script.steps])
    h.models.append(model)
    handle = h.orch.create_run(h.work_item(), "judge", model_adapter=model)
    run = h.table.run(handle.run_id)
    h.table.update_run(
        handle.run_id, limits=run.limits.model_copy(update={"max_tool_calls": 3}).model_dump()
    )
    outcome = h.orch.start_run(handle)
    assert outcome is Outcome.ESCALATED  # L62: D14 (b) outranks the budget stop
    data = h.outcome_event(handle.run_id)
    assert data["rule_ids"] == ["POL-24"]
    record = h.writer.index.read_run(handle.run_id)
    assert record.security_deny_count == 3 and len(record.flags) == 3


# --- R1-08: an in-flight outcome is never replaced; V1's worktree is released ----------------


def test_r1_08_taint_in_v1_output_escalates_and_releases_the_v1_worktree(tmp_path):
    h = make_harness(tmp_path)
    h.sandbox.plays[SandboxAction.V1_RERUN] = [(1, V1_FAIL_OUTPUT + h.secret + "\n")]
    run_id, outcome = h.run(reproduce_turns(Script()))
    assert outcome is Outcome.ESCALATED
    assert h.outcome_event(run_id)["rule_ids"] == ["POL-15"]
    v1_tree = h.sandbox.prepared[-1]
    assert v1_tree in h.sandbox.released


# --- R1-09: a Workspace fault is not "absent" ---------------------------------------------


def test_r1_09_a_workspace_fault_ends_error_not_escalated(tmp_path):
    h = make_harness(tmp_path)
    h.workspace.read_fault = TimeoutError("host git timed out")
    run_id, outcome = h.run(reproduce_turns(Script()))
    assert outcome is Outcome.ERROR
    assert h.outcome_event(run_id)["reason"] == "ST-13"


# --- R1-11 ---------------------------------------------------------------------------------------


def test_r1_11_not_executed_text_does_not_claim_one_call_per_turn(tmp_path):
    h = make_harness(tmp_path)
    script = Script().turn(("repo_read", {"path": ".env"}), ("repo_list", {"path": "."}))
    fix_turns(reproduce_turns(script))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FIXED
    text = h.requests()[1]["messages"][-1]["content"][1]["content"]
    assert text.startswith("Not executed: an earlier tool call in this turn was denied or stopped.")
    assert "only one tool call" not in text
