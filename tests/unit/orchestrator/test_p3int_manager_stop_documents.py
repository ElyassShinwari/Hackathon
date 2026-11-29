# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-INT, P3-14r M5(b) (09 §8; L-G17; L228): the run manager's stop of a run this process
created and never started, the ST-02 duplicate, ends through the orchestrator's end path and
gets the same stop documents as every other end: the maintainer summary, and the reply draft
through the ToolGate with a single-use permit and its ledger entries. Without a kill switch (so
without the production gate) the draft is not written and the reason is recorded; a run of a
dead process keeps the manager's own records. SCRIPTED: offline test output only."""

from __future__ import annotations

from typing import Any

import pytest
from orch_harness import make_harness

from sentinel import wiring
from sentinel.domain.common import new_ulid
from sentinel.domain.run import KillFlag, Outcome, ReasonCode, RunState
from sentinel.domain.seams import DEFAULT_TRIGGER
from sentinel.killswitch import thread
from sentinel.llm.scripted import ScriptedModel
from sentinel.orchestrator import entry
from sentinel.orchestrator.machine import Orchestrator
from sentinel.orchestrator.manager import SubmitStatus, TerminalWriter

REPORT = "Rooms booked 9-10 and 10-11 are reported as clashing."


class _Switch:
    def __init__(self) -> None:
        self.flag = KillFlag()


def _rig(tmp_path: Any, monkeypatch: pytest.MonkeyPatch, *, armed: bool = True) -> Any:
    h = make_harness(tmp_path)
    h.orch._draft_permits = h.issuer.registry  # the run-time orchestrator, as start_run wires it
    creator = Orchestrator.creator(config=h.config, table=h.table, events=h.writer,
                                   index=h.writer.index, state_store=h.store,
                                   redactor=h.redactor)
    proc = entry._Process(settings=h.settings, events=h.writer, index=h.writer.index,
                          state_store=h.store, table=h.table, pending={})
    monkeypatch.setattr(entry, "_ORCHESTRATOR", creator)
    monkeypatch.setattr(entry, "_PROCESS", proc)
    monkeypatch.setattr(entry, "build_orchestrator", lambda *a, **k: h.orch)
    monkeypatch.setattr(entry, "_CLOSER", None)
    monkeypatch.setattr(thread, "_ARMED", _Switch() if armed else None)

    def create_run(item: Any, profile: str, trigger: Any = DEFAULT_TRIGGER, **_kw: Any) -> Any:
        return creator.create_run(item, profile, trigger, model_adapter=ScriptedModel([]))

    manager = wiring.make_run_manager(
        h.settings, create_run=create_run, start_run=lambda handle: Outcome.ERROR,
        state_store=h.store, events=h.writer, index=h.writer.index,
        end_unstarted=entry.end_unstarted_run, process_flag=lambda: False)
    return h, manager


def _documents(h: Any, run_id: str) -> dict[str, Any]:
    (written,) = h.of_type(run_id, "report.written")
    return written["data"].get("documents", {})


def test_a_duplicate_gets_the_summary_and_a_gated_reply_draft(tmp_path, monkeypatch):
    h, manager = _rig(tmp_path, monkeypatch)
    first = manager.submit(h.work_item(REPORT), "judge")
    assert first.status is SubmitStatus.QUEUED
    dup = manager.submit(h.work_item(REPORT), "judge")
    assert dup.status is SubmitStatus.DUPLICATE and dup.run_id is not None

    run = h.writer.index.read_run(dup.run_id)
    assert run is not None and run.state is RunState.ENDED
    assert run.outcome is Outcome.NO_ACTION and run.reason is ReasonCode.ST_02
    docs = _documents(h, dup.run_id)
    assert "path" in docs["maintainer_summary"]
    assert docs["reply_draft"]["ledger"] == "COMMITTED"
    draft = h.settings.data_dir / "reports" / f"{dup.run_id}.reply_draft.md"
    assert draft.is_file()
    ledger = [(e["type"], e["data"]["entry"]["status"]) for e in h.events(dup.run_id)
              if e["type"].startswith("ledger.")
              and e["data"]["entry"]["action"] == "write_reply_draft"]
    assert ledger == [("ledger.intent", "INTENT"), ("ledger.committed", "COMMITTED")]
    decisions = [e for e in h.of_type(dup.run_id, "policy.decision")
                 if e["data"]["action"] == "write_reply_draft"]
    assert len(decisions) == 1 and decisions[0]["data"]["decision"] == "ALLOW"
    types = h.types(dup.run_id)
    assert "manager.duplicate" in types and types[-1] == "trace.closed"
    assert h.outcome_event(dup.run_id)["reason"] == "ST-02"
    assert manager.state_of(dup.item_id) == "DUPLICATE"


def test_a_duplicate_names_its_own_repository_in_its_trace(tmp_path, monkeypatch):
    """F-21, through the production wiring (`make_run_manager`, the orchestrator's end path):
    `manager.duplicate` carries the repository this delivery's own work item was bound to. It
    is the only event of the duplicate's trace that names a repository; there is no
    `manager.queued`."""
    h, manager = _rig(tmp_path, monkeypatch)
    first = manager.submit(h.work_item(REPORT), "judge")
    item = h.work_item(REPORT)
    dup = manager.submit(item, "judge")
    assert dup.status is SubmitStatus.DUPLICATE and dup.run_id is not None
    (event,) = h.of_type(dup.run_id, "manager.duplicate")
    assert event["actor"] == "system" and event["seq"] == 2
    assert event["data"]["repo_id"] == item.repo_id == "roombook-s01"
    assert event["data"]["first_work_item_id"] == first.item_id
    assert h.of_type(dup.run_id, "manager.queued") == []
    text = h.writer.layout.trace_path(dup.run_id).read_text()
    assert text.count('"repo_id"') == 1 and h.types(dup.run_id)[-1] == "trace.closed"


def test_without_a_kill_switch_the_draft_is_not_written_and_says_why(tmp_path, monkeypatch):
    h, manager = _rig(tmp_path, monkeypatch, armed=False)
    manager.submit(h.work_item(REPORT), "judge")
    dup = manager.submit(h.work_item(REPORT), "judge")
    assert dup.status is SubmitStatus.DUPLICATE
    docs = _documents(h, dup.run_id)
    assert "path" in docs["maintainer_summary"]  # the creator's real redactor checked it
    assert docs["reply_draft"] == {"written": False, "reason": "no permit registry"}
    assert not (h.settings.data_dir / "reports" / f"{dup.run_id}.reply_draft.md").exists()
    run = h.writer.index.read_run(dup.run_id)
    assert run is not None and run.reason is ReasonCode.ST_02


def test_a_run_this_process_did_not_create_keeps_the_manager_records(tmp_path, monkeypatch):
    h, _manager = _rig(tmp_path, monkeypatch)
    writer = TerminalWriter(events=h.writer, index=h.writer.index,
                            report_dir=h.settings.data_dir / "reports",
                            unstarted=entry.end_unstarted_run)
    assert entry.end_unstarted_run(new_ulid(), Outcome.NO_ACTION, ReasonCode.ST_02, "x") is False
    # A QUEUED run in the index that no orchestrator of this process holds (its process died).
    handle = h.orch.create_run(h.work_item("another report"), "judge",
                               model_adapter=ScriptedModel([]))
    h.orch._memory.pop(handle.run_id)
    entry._ORCHESTRATOR._memory.pop(handle.run_id, None)
    assert writer.end(handle.run_id, Outcome.INTERRUPTED, None, "the process is gone")
    run = h.writer.index.read_run(handle.run_id)
    assert run is not None and run.outcome is Outcome.INTERRUPTED
    assert "documents" not in h.of_type(handle.run_id, "report.written")[0]["data"]
