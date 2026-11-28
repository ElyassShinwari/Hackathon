# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-08 run start and stop: `create_run` (14 L140, L168; L48), `start_run`'s refuse-if-stopped
hook (13 §2 L29, L46), QUEUED -> TRIAGING (POL-23, ST-14), code-only triage (L51), and K01 with
the scripted model against P2-16's real KillSwitch (L31; 05 §5). SCRIPTED: offline test output
only (05 §1 rule 3)."""

from __future__ import annotations

import threading
import time

import pytest
from orch_harness import (
    Script,
    contract_read_at_tree_in_reproducing,
    fix_turns,
    make_harness,
    reproduce_turns,
    triage_answer,
    triage_turn,
)

from sentinel.domain.common import Actor, Provenance, utc_now
from sentinel.domain.run import (
    BudgetStop,
    BudgetStopCause,
    KillChannel,
    Outcome,
    RunState,
)
from sentinel.domain.workitem import CharRange, Segment, SegmentKind
from sentinel.killswitch import KillSwitch
from sentinel.llm.scripted import ScriptedHang, ScriptedModel


@pytest.fixture(autouse=True)
def _contract(monkeypatch: pytest.MonkeyPatch) -> None:
    contract_read_at_tree_in_reproducing(monkeypatch)


# --- create_run --------------------------------------------------------------------------------


def test_create_run_writes_run_created_as_seq_1_and_saves_a_queued_run(tmp_path):
    h = make_harness(tmp_path)
    model = ScriptedModel([])
    handle = h.orch.create_run(h.work_item(), "judge", model_adapter=model)
    assert handle.provenance is Provenance.SCRIPTED and handle.profile == "judge"
    (event,) = h.events(handle.run_id)
    assert (event["seq"], event["type"], event["actor"]) == (1, "run.created", "operator")
    assert event["data"]["provenance"] == "scripted"
    run = h.writer.index.read_run(handle.run_id)
    assert run.state is RunState.QUEUED and run.scripted is True
    assert run.limits.max_usd == h.settings.profile("judge").run_usd


def test_create_run_refuses_unknown_profile_and_an_adapter_claiming_to_be_live(tmp_path):
    h = make_harness(tmp_path)
    with pytest.raises(ValueError):
        h.orch.create_run(h.work_item(), "nope", model_adapter=ScriptedModel([]))

    class Liar:
        provenance = Provenance.LIVE

    with pytest.raises(ValueError, match="scripted"):
        h.orch.create_run(h.work_item(), "judge", model_adapter=Liar())  # type: ignore[arg-type]


def test_start_run_twice_is_refused(tmp_path):
    h = make_harness(tmp_path)
    model = ScriptedModel([triage_turn(), *fix_turns(reproduce_turns(Script())).steps])
    handle = h.orch.create_run(h.work_item(), "judge", model_adapter=model)
    assert h.orch.start_run(handle) is Outcome.FIXED
    with pytest.raises(ValueError):
        h.orch.start_run(handle)


# --- start_run's refusals (L29, L46) and QUEUED -> TRIAGING ---------------------------------------


def _no_model_call(h, run_id: str) -> None:
    assert h.of_type(run_id, "llm.request") == []
    assert h.of_type(run_id, "tool.requested") == []


def test_start_refuses_while_the_stop_file_exists(tmp_path):
    h = make_harness(tmp_path)
    h.settings.stop_file.parent.mkdir(parents=True, exist_ok=True)
    h.settings.stop_file.write_text("stop\n")
    run_id, outcome = h.run(reproduce_turns(Script()))
    assert outcome is Outcome.CANCELLED
    _no_model_call(h, run_id)
    assert h.outcome_event(run_id)["reason"] == "ST-12"
    assert h.types(run_id)[-1] == "trace.closed"


def test_start_refuses_while_the_kill_flag_or_record_is_engaged(tmp_path):
    h = make_harness(tmp_path)
    h.kill_flag.engage()
    run_id, outcome = h.run(reproduce_turns(Script()))
    assert outcome is Outcome.CANCELLED
    _no_model_call(h, run_id)


def test_start_refuses_while_the_budget_stop_is_engaged(tmp_path):
    h = make_harness(tmp_path)
    h.store.engage_budget_stop(
        BudgetStop(engaged=True, cause=BudgetStopCause.LIFETIME_CAP, engaged_at=utc_now())
    )
    run_id, outcome = h.run(reproduce_turns(Script()))
    assert outcome is Outcome.BUDGET_EXHAUSTED
    _no_model_call(h, run_id)


def test_no_docker_sandbox_ends_error_st14(tmp_path):
    h = make_harness(tmp_path)
    h.sandbox.ready = False
    run_id, outcome = h.run(reproduce_turns(Script()))
    assert outcome is Outcome.ERROR
    data = h.outcome_event(run_id)
    assert (data["reason"], data["rule_ids"]) == ("ST-14", ["POL-23"])
    _no_model_call(h, run_id)


def test_a_hidden_only_item_gets_the_triage_call_and_an_empty_claim_needs_info(tmp_path):
    """P3-05 replaces L51's code-only rule: a hidden-only item still gets the triage call
    (15 L-F24); a bug answer with an empty claim ends NEEDS_INFO ST-03 (R8)."""
    h = make_harness(tmp_path)
    text = "hidden only"
    item = h.work_item(
        text,
        segments=[
            Segment(
                id="h1",
                kind=SegmentKind.HIDDEN,
                location="body",
                range=CharRange(start=0, end=len(text)),
                text=text,
            )
        ],
    )
    answer = triage_answer(
        claim_segments=[],
        recommendation="needs_info",
        stop_reason_id="ST-03",
        missing_information=["steps"],
    )
    run_id, outcome = h.run(Script(), work_item=item, triage=[triage_turn(answer)])
    assert outcome is Outcome.NEEDS_INFO
    assert h.outcome_event(run_id)["reason"] == "ST-03"
    assert len(h.triage_requests()) == 1 and h.requests() == []


# --- K01: a kill during an in-flight model call (L31; 05 §5) -------------------------------------


def _real_kill_switch(**parts):
    return KillSwitch(
        stop_file=parts["settings"].stop_file,
        state_store=parts["store"],
        event_sink=parts["writer"],
        label_killer=parts["sandbox"],
        ledger_reader=parts["writer"].index,
        report_dir=parts["tmp"] / "kill-reports",
        flag=parts["flag"],
        poll_s=0.05,
        exit_fn=lambda code: None,
    )


def test_k01_kill_during_an_in_flight_model_call_ends_cancelled(tmp_path):
    h = make_harness(tmp_path, kill_switch_factory=_real_kill_switch)
    switch = h.orch._kill_switch
    switch.start()
    try:
        script = Script()
        script.turn(("read_work_item", {"part": "excerpt"}))
        script.raw(ScriptedHang())
        script.turn(("repo_read", {"path": "roombook/core.py"}))
        model = ScriptedModel([triage_turn(), *script.steps])
        h.models.append(model)
        handle = h.orch.create_run(h.work_item(), "judge", model_adapter=model)

        def kill_when_in_flight() -> None:
            deadline = time.monotonic() + 10
            while not model.in_flight.is_set() and time.monotonic() < deadline:
                time.sleep(0.01)
            switch.request(KillChannel.CLI, Actor.OPERATOR, "K01 test")

        killer = threading.Thread(target=kill_when_in_flight)
        killer.start()
        outcome = h.orch.start_run(handle)
        killer.join(5)
    finally:
        switch.shutdown()
    run_id = handle.run_id
    assert outcome is Outcome.CANCELLED
    assert model.cancelled_calls == 1  # the in-flight stream was cancelled (C12)
    assert model.remaining == 1  # no model call after the kill
    outcomes = h.of_type(run_id, "run.outcome")
    assert len(outcomes) == 1 and outcomes[0]["data"]["outcome"] == "CANCELLED"
    assert outcomes[0]["actor"] == "system"
    assert h.types(run_id)[-1] == "trace.closed"
    # Nothing started after the kill: the repo_read of the script never ran.
    assert [
        e["data"]["action"]
        for e in h.of_type(run_id, "tool.started")
        if e["data"]["action"] == "repo_read"
    ] == []
    run = h.writer.index.read_run(run_id)
    assert run.state is RunState.ENDED and run.outcome is Outcome.CANCELLED


def test_without_a_kill_switch_a_cancelled_run_is_still_closed(tmp_path):
    """A run the kill switch never knew is closed here as CANCELLED, so it cannot stay open."""
    h = make_harness(tmp_path)
    script = Script()
    script.turn(("read_work_item", {"part": "excerpt"}))
    script.raw(ScriptedHang())
    model = ScriptedModel([triage_turn(), *script.steps])
    h.models.append(model)
    handle = h.orch.create_run(h.work_item(), "judge", model_adapter=model)

    def cancel_when_in_flight() -> None:
        deadline = time.monotonic() + 10
        while not model.in_flight.is_set() and time.monotonic() < deadline:
            time.sleep(0.01)
        h.table.cancellation_token(handle.run_id).cancel("test")

    thread = threading.Thread(target=cancel_when_in_flight)
    thread.start()
    outcome = h.orch.start_run(handle)
    thread.join(5)
    assert outcome is Outcome.CANCELLED
    assert h.outcome_event(handle.run_id)["outcome"] == "CANCELLED"
    assert h.types(handle.run_id)[-1] == "trace.closed"
