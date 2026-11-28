# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-INT item 7: `entry.cancel_unstarted`, the in-process half of the manager's `on_cancelled`.
A run this process created and never started is closed CANCELLED (ST-12) through the
orchestrator's own unstarted-run path; any other run is left to its owner. SCRIPTED: offline."""

from __future__ import annotations

from orch_harness import make_harness

from sentinel import wiring
from sentinel.domain.common import new_ulid
from sentinel.domain.run import Outcome, RunState
from sentinel.llm.scripted import ScriptedModel
from sentinel.orchestrator import entry


def test_an_unstarted_run_of_this_process_closes_cancelled(tmp_path, monkeypatch):
    h = make_harness(tmp_path)
    monkeypatch.setattr(entry, "_ORCHESTRATOR", h.orch)
    handle = h.orch.create_run(h.work_item(), "judge", model_adapter=ScriptedModel([]))
    assert entry.cancel_unstarted(new_ulid(), "x") is False  # not created here
    closer = wiring.CancelledRunCloser(events=h.writer, index=h.writer.index,
                                       report_dir=h.settings.data_dir / "reports",
                                       cancel_unstarted=entry.cancel_unstarted)
    closer((handle.run_id,))
    assert closer.closed == [handle.run_id]
    run = h.writer.index.read_run(handle.run_id)
    assert run is not None and run.state is RunState.ENDED and run.outcome is Outcome.CANCELLED
    assert h.outcome_event(handle.run_id)["reason"] == "ST-12"
    assert h.types(handle.run_id)[-1] == "trace.closed"
    assert h.forge.calls == [] and "triage.result" not in h.types(handle.run_id)  # never ran
    closer((handle.run_id,))  # ended: left alone, nothing written twice
    assert closer.closed == [handle.run_id]
    assert h.types(handle.run_id).count("run.outcome") == 1
