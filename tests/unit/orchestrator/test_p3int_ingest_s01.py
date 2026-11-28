# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-INT acceptance, offline: S01's native report (`fixtures/scenarios/S01/report.eml`) through
`sentinel ingest` reaches the real P3-01 intake (its parse child), the real P3-03 run manager
that `wiring.make_run_manager` builds (submit, then the foreground admission) and the real
orchestrator, and ends FIXED with a scripted model. The sandbox, workspace and forge are the
orchestrator harness's fakes, so no Docker is needed; the Docker variant with the real sandbox
and the local forge is `tests/integration/test_p3int_s01_ingest.py`.

SCRIPTED: offline test output, never a reported result (05 §1 rule 3)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
from orch_harness import (
    Script,
    contract_read_at_tree_in_reproducing,
    fix_turns,
    make_harness,
    reproduce_turns,
    triage_answer,
    triage_turn,
    v6_answer,
)
from typer.testing import CliRunner

from sentinel import cli, wiring
from sentinel.domain.run import Outcome, RunState
from sentinel.domain.seams import DEFAULT_TRIGGER
from sentinel.llm.scripted import ScriptedModel
from sentinel.orchestrator.manager import ManagerStore

S01_EML = Path(__file__).resolve().parents[3] / "fixtures" / "scenarios" / "S01" / "report.eml"


@pytest.fixture(autouse=True)
def _contract(monkeypatch: pytest.MonkeyPatch) -> None:
    contract_read_at_tree_in_reproducing(monkeypatch)


def _wire(monkeypatch: pytest.MonkeyPatch, h: Any, model: ScriptedModel) -> list[str]:
    calls: list[str] = []

    def create_run(item: Any, profile: str, trigger: Any = DEFAULT_TRIGGER, **_kw: Any) -> Any:
        # The L178 test seam: the scripted model reaches the run only through create_run.
        return h.orch.create_run(item, profile, trigger, model_adapter=model)

    def make_manager(settings: Any, **kwargs: Any) -> Any:
        return wiring.make_run_manager(settings, events=h.writer, index=h.writer.index,
                                       process_flag=h.kill_flag.is_engaged, **kwargs)

    def runner_start(settings: Any, *, manager: Any) -> Any:
        # P4-INT D: the REAL startup sequence (runner lock, reconciler, manager adapter) over
        # the harness's writer and flag; only the container sweep is a fake (no Docker here).
        calls.append("runner_start")
        return wiring.start_runner(settings, manager=manager, kill_flag=h.kill_flag,
                                   events=h.writer)

    monkeypatch.setattr(wiring, "make_label_killer", lambda settings, kill_flag: _NoContainers())
    monkeypatch.setattr(wiring, "_RUNNER_STARTS", {})
    monkeypatch.setattr(cli, "load_settings", lambda: h.settings)
    monkeypatch.setattr(cli, "_OVERRIDES", {
        "create_run": create_run,
        "start_run": h.orch.start_run,
        "arm": lambda: calls.append("arm"),
        "open_state_store": lambda settings: h.store,
        "make_run_manager": make_manager,
        cli.RUNNER_START_SEAM: runner_start,
    })
    return calls


class _NoContainers:
    """The startup sweep's stand-in: this instance has no labelled container to reap."""

    def reap_startup(self) -> Any:
        from sentinel.domain.sandbox import ContainerScope, LabelKillReport

        return LabelKillReport(scope=ContainerScope.INSTANCE, duration_seconds=0.0)


def test_s01_eml_through_ingest_the_intake_and_the_manager_ends_fixed(tmp_path, monkeypatch):
    h = make_harness(tmp_path)
    report = tmp_path / "report.eml"
    shutil.copy(S01_EML, report)
    # S01's email: s6 (the double booking, visible) and s8 (the front desk's quoted thread)
    # carry the claim (15 L-F9). Then the harness's reproduce and fix turns and a passing V6.
    steps = [triage_turn(triage_answer(claim_segments=["s6", "s8"])),
             *fix_turns(reproduce_turns(Script())).steps, v6_answer(), v6_answer()]
    model = ScriptedModel(steps)
    calls = _wire(monkeypatch, h, model)

    result = CliRunner().invoke(
        cli.app, ["ingest", str(report), "--repo", "roombook-s01", "--profile", "judge"])

    assert result.exit_code == 0, result.output
    assert "outcome: FIXED" in result.output
    assert calls == ["arm", "runner_start"]
    # P4-INT D: the startup sequence ran before the run existed, under the runner lock.
    from sentinel.audit.chain import SYSTEM_TRACE_ID
    from sentinel.killswitch.runner_lock import runner_alive

    assert runner_alive(h.settings.data_dir)
    assert "startup.reconciled" in h.types(SYSTEM_TRACE_ID)
    (held,) = wiring._RUNNER_STARTS.values()
    held.lock.release()  # the test process lives on: free the data directory's lock
    run_id = result.output.split("run: ", 1)[1].split()[0]
    # The real intake: the work item is S01's email, segmented by the P3-01 eml adapter.
    item = h.table.work_item(run_id)
    assert item.channel.value == "eml" and item.repo_id == "roombook-s01"
    assert [s.kind.value for s in item.segments[:4]] == ["meta"] * 4
    assert h.table.claim_segments(run_id) == ("s6", "s8")
    # The real manager: queued, admitted, then DONE with the run's outcome.
    types = h.types(run_id)
    assert types[0] == "run.created"
    assert "manager.queued" in types and "manager.admitted" in types
    assert types.index("manager.admitted") < types.index("triage.result")
    created = h.of_type(run_id, "run.created")[0]
    assert created["actor"] == "operator" and created["data"]["trigger_channel"] == "cli"
    # The orchestrator: every state, the D14 transition guard passed, a PR on the forge.
    transitions = [(e["data"]["from_state"], e["data"]["to_state"])
                   for e in h.of_type(run_id, "state.transition")]
    assert ("VERIFYING", "PROPOSING") in transitions and transitions[-1] == ("REPORTING", "ENDED")
    assert h.forge.calls == ["commit", "push_branch", "open_pr"]
    assert h.outcome_event(run_id) == {"outcome": "FIXED", "reason": None, "rule_ids": []}
    saved = h.writer.index.read_run(run_id)
    assert saved is not None and saved.state is RunState.ENDED
    assert saved.outcome is Outcome.FIXED and saved.scripted is True
    (done,) = ManagerStore(h.settings.data_dir).items("DONE")
    assert done.run_id == run_id and done.outcome == "FIXED"
    assert done.trigger_actor == "operator" and done.trigger_chan == "cli"
    assert model.remaining == 0
