# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The reply-draft write through the real ToolGate and the real EventSink (P3-LC2; lead decision
L228; 15 L-G14; 13 §2 L18; 14 L184; 04 POL-13, POL-18).

It runs in REPORTING and in ENDED, with a permit bound to its typed request; it is refused in every
other state (POL-01) and while a kill is engaged (POL-18); and once the run's `trace.closed` is
written no draft can be written: the sink refuses the gate's step-1 request log, and it refuses
the writer's ledger INTENT, which D12 puts before the file. The gate's other collaborators are
the gate tests' doubles."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit"))

from gate_fakes import REPO, REPO_ENTRY, RUN_ID, engaged_kill_record, make_world  # noqa: E402

from sentinel.domain.actions import CodeAction  # noqa: E402
from sentinel.domain.common import Actor, Requester, request_hash, utc_now  # noqa: E402
from sentinel.domain.events import (  # noqa: E402
    EventDraft,
    EventScope,
    EventType,
    LedgerEventData,
)
from sentinel.domain.evidence import (  # noqa: E402
    LedgerAction,
    LedgerEntry,
    LedgerStatus,
    ReplyDraftRequest,
)
from sentinel.domain.forge import ForgeKind  # noqa: E402
from sentinel.domain.policy import Decision, GateRequest, GateStage, binding_for  # noqa: E402
from sentinel.domain.run import Outcome, RunState  # noqa: E402
from sentinel.policy.engine import PolicyEngine  # noqa: E402
from sentinel.tools.gate import GateUsageError, ToolGate  # noqa: E402
from sink_support import make_writer, run_created  # noqa: E402

ITEM = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGJ"
ACTION = CodeAction.WRITE_REPLY_DRAFT
TYPED = ReplyDraftRequest(
    run_id=RUN_ID,
    work_item_id=ITEM,
    path=f"{RUN_ID}.reply_draft.md",
    text="Thank you for your report.\n\nDraft written by SENTINEL. It was not sent to anyone.\n",
)


class Rig:
    def __init__(self, tmp_path: Path) -> None:
        self.world = make_world(tmp_path)
        self.data_dir = tmp_path / "data"
        self.sink = make_writer(self.data_dir)
        assert self.sink.write(run_created(RUN_ID)).persisted
        engine = PolicyEngine(
            repos={REPO: REPO_ENTRY},
            write_policy=self.world.write_policy,
            forge_kind=ForgeKind.LOCAL,
        )
        self.gate = ToolGate(
            events=self.sink,
            permits=self.world.issuer,
            kill_flag=self.world.kill_flag,
            state_store=self.world.state,
            stop_file=self.world.stop_file,
            budget=self.world.budget,
            run_hooks=self.world.hooks,
            sandbox=self.world.sandbox,
            tools=self.world.tools,
            engine=engine,
            redactor=self.world.redactor,
        )
        self.written: list[str] = []

    def draft(self, state: RunState, typed: ReplyDraftRequest = TYPED):
        request = GateRequest(
            run_id=RUN_ID,
            state=state,
            requester=Requester.CODE,
            action=ACTION,
            arguments={"path": TYPED.path},
            permit_request_hash=request_hash(TYPED),
        )

        def execute(permit):
            # What the writer does first: consume the permit against its own typed request.
            self.world.issuer.registry.consume(permit, binding_for(ACTION, typed))
            self.written.append(typed.text)

        return self.gate.run_code_action(request, execute, typed_request=typed)

    def trace_types(self) -> list[str]:
        path = self.data_dir / "traces" / "runs" / f"{RUN_ID}.jsonl"
        return [json.loads(line)["type"] for line in path.read_text().splitlines() if line]


def _intent(state: RunState = RunState.ENDED) -> EventDraft:
    now = utc_now()
    entry = LedgerEntry(
        run_id=RUN_ID,
        action=LedgerAction.WRITE_REPLY_DRAFT,
        target=TYPED.path,
        idempotency_key=f"{ITEM}:write_reply_draft",
        status=LedgerStatus.INTENT,
        created_at=now,
        updated_at=now,
    )
    return EventDraft(
        scope=EventScope.RUN,
        run_id=RUN_ID,
        type=EventType.LEDGER_INTENT,
        state=state,
        actor=Actor.SYSTEM,
        summary="reply draft intent",
        data=LedgerEventData(entry=entry).model_dump(mode="json"),
    )


@pytest.mark.parametrize("state", [RunState.REPORTING, RunState.ENDED])
def test_the_draft_runs_in_reporting_and_ended_with_a_permit(tmp_path, state) -> None:
    rig = Rig(tmp_path)
    outcome = rig.draft(state)
    assert outcome.executed and outcome.end_run is None
    assert outcome.decisions[0].decision is Decision.ALLOW
    assert {r.rule_id for r in outcome.decisions[0].rules} >= {"POL-01", "POL-16", "POL-18"}
    assert rig.written == [TYPED.text] and rig.world.issuer.open_permits() == 0
    assert rig.trace_types()[1:] == [
        "tool.requested", "policy.decision", "tool.started", "tool.finished"
    ]  # fmt: skip


@pytest.mark.parametrize(
    "state", [s for s in RunState if s not in (RunState.REPORTING, RunState.ENDED)]
)
def test_the_draft_is_a_pol01_deny_in_every_other_state(tmp_path, state) -> None:
    rig = Rig(tmp_path)
    outcome = rig.draft(state)
    assert not outcome.executed and rig.written == []
    decision = outcome.decisions[-1]
    assert decision.stage is GateStage.ALLOWLIST and decision.deciding_rule_ids == {"POL-01"}
    assert decision.code_derived_deny and outcome.end_run is Outcome.ERROR  # L28: a bug


@pytest.mark.parametrize("how", ["flag", "stop_file", "record", "token"])
@pytest.mark.parametrize("state", [RunState.REPORTING, RunState.ENDED])
def test_the_kill_check_refuses_the_draft(tmp_path, state, how) -> None:
    rig = Rig(tmp_path)
    if how == "flag":
        rig.world.kill_flag.engage()
    elif how == "stop_file":
        rig.world.stop_file.write_text("")
    elif how == "record":
        rig.world.state.engage_kill(engaged_kill_record())
    else:
        rig.world.hooks.cancellation_token(RUN_ID).cancel("test")
    outcome = rig.draft(state)
    assert not outcome.executed and rig.written == []
    decision = outcome.decisions[-1]
    assert decision.stage is GateStage.KILL and decision.deciding_rule_ids == {"POL-18"}
    assert outcome.end_run is Outcome.CANCELLED and rig.world.issuer.open_permits() == 0


def test_no_draft_after_the_trace_is_closed(tmp_path) -> None:
    """L228: once `trace.closed` is written, the sink refuses the request log (gate step 1), so
    the gate fails closed before any permit exists and the effect never runs."""
    rig = Rig(tmp_path)
    assert rig.sink.close_run(RUN_ID, Outcome.NO_ACTION).persisted
    outcome = rig.draft(RunState.ENDED)
    assert not outcome.executed and rig.written == []
    assert outcome.decisions[-1].stage is GateStage.REQUEST_LOG
    assert outcome.end_run is Outcome.ERROR and rig.world.issuer.open_permits() == 0
    assert rig.trace_types()[-1] == "trace.closed"  # nothing was written after it


def test_the_writers_ledger_intent_is_refused_after_the_trace_is_closed(tmp_path) -> None:
    """The writer's own stop (D12: the INTENT event before the file): the sink persists it while
    the trace is open and refuses it with `trace_closed` afterwards (14 L184)."""
    rig = Rig(tmp_path)
    assert rig.sink.write(_intent()).persisted
    assert rig.sink.close_run(RUN_ID, Outcome.NO_ACTION).persisted
    refused = rig.sink.write(_intent())
    assert not refused.persisted and refused.error_class == "trace_closed"


def test_the_gate_refuses_a_typed_request_with_other_text(tmp_path) -> None:
    """The permit hash covers the text: a typed request whose text differs from the one the
    request was hashed over never reaches the policy steps."""
    rig = Rig(tmp_path)
    other = TYPED.model_copy(update={"text": TYPED.text + "P.S.\n"})
    with pytest.raises(GateUsageError):
        rig.draft(RunState.ENDED, typed=other)
    assert rig.written == [] and rig.trace_types() == ["run.created"]
