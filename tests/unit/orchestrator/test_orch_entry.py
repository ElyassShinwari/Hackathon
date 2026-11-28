# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The P2-02 seams `create_run` and `start_run` at `sentinel.orchestrator.entry` (SEAM_PATHS;
14 L140, L178): they resolve, `create_run` writes `run.created` through the process's sink, and
`start_run` never runs without an armed kill switch (P2-16). Tests use temporary data
directories only, never the checkout's `.sentinel/`."""

from __future__ import annotations

import importlib
import importlib.util

import pytest
from orch_harness import make_harness

from sentinel.domain.forge import ForgeKind
from sentinel.domain.run import Outcome, RunState
from sentinel.domain.seams import SEAM_PATHS
from sentinel.llm.scripted import ScriptedModel
from sentinel.orchestrator import entry
from sentinel.orchestrator.table import RunTable


def _resolve(seam: str):
    module, attribute = SEAM_PATHS[seam].split(":")
    return getattr(importlib.import_module(module), attribute)


def test_seams_resolve_to_the_entry_functions():
    assert _resolve("create_run") is entry.create_run
    assert _resolve("start_run") is entry.start_run


@pytest.fixture
def process(tmp_path, monkeypatch):
    h = make_harness(tmp_path)
    proc = entry._Process(settings=h.settings, events=h.writer, index=h.writer.index,
                          state_store=h.store, table=RunTable(evidence_source=h.writer.index),
                          pending={})
    monkeypatch.setattr(entry, "_PROCESS", proc)
    monkeypatch.setattr(entry, "_ORCHESTRATOR", None)
    return h, proc


def test_create_run_through_the_seam_writes_seq_1(process):
    h, proc = process
    handle = entry.create_run(h.work_item(), "judge", model_adapter=ScriptedModel([]))
    (event,) = h.events(handle.run_id)
    assert event["type"] == "run.created" and event["data"]["trigger_channel"] == "cli"
    assert proc.table.state(handle.run_id) is RunState.QUEUED


def test_start_run_without_an_armed_kill_switch_ends_error_and_closes_the_run(process,
                                                                             monkeypatch):
    h, proc = process
    import sentinel.killswitch.thread as thread

    monkeypatch.setattr(thread, "_ARMED", None)
    handle = entry.create_run(h.work_item(), "judge", model_adapter=ScriptedModel([]))
    outcome = entry.start_run(handle)
    assert outcome is Outcome.ERROR
    assert h.of_type(handle.run_id, "llm.request") == []
    report = open(h.of_type(handle.run_id, "report.written")[0]["data"]["path"]).read()
    assert "no kill switch" in report
    assert h.types(handle.run_id)[-1] == "trace.closed"


def test_the_create_only_orchestrator_cannot_act(process):
    h, proc = process
    creator = entry._creator(proc)
    with pytest.raises(RuntimeError, match="not wired"):
        creator._gate.run_model_turn(None, [])
    with pytest.raises(RuntimeError, match="not wired"):
        creator._sandbox.health_check()


def test_v1_static_check_fails_closed_until_the_contract_allows_the_read(tmp_path):
    """Contract request 1 of this PR: without `read_file_at_tree` in REPRODUCING the gate denies
    the V1 guard's base-revision read (POL-01, code-derived) and the run ends ERROR: fail closed,
    never a skipped check. With the line in the contract the same run is FIXED."""
    from orch_harness import Script, fix_turns, reproduce_turns

    from sentinel.domain.actions import CODE_ACTIONS_BY_STATE, CodeAction

    h = make_harness(tmp_path)
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    if CodeAction.READ_FILE_AT_TREE in CODE_ACTIONS_BY_STATE[RunState.REPRODUCING]:
        assert outcome is Outcome.FIXED
    else:
        assert outcome is Outcome.ERROR
        assert h.outcome_event(run_id)["rule_ids"] == ["POL-01"]
        assert h.sandbox.runs and all(r.action.value != "v1_rerun" for r in h.sandbox.runs)


def test_production_wiring_builds_every_collaborator_without_docker(process):
    """`build_orchestrator` wires the real gate, sandbox, forge, tools and client factory
    (construction only: no Docker call, no model call, temporary data directory)."""
    h, proc = process
    from sentinel.domain.actions import ToolName
    from sentinel.domain.run import KillFlag
    from sentinel.sandbox.docker_sandbox import DockerSandbox
    from sentinel.tools.gate import ToolGate

    flag = KillFlag()
    orch = entry.build_orchestrator(h.settings, events=h.writer, index=h.writer.index,
                                    state_store=h.store, table=proc.table, kill_flag=flag,
                                    kill_switch=None)
    assert isinstance(orch._gate, ToolGate)
    assert set(orch._gate._tools) == set(ToolName)
    assert isinstance(orch._sandbox, DockerSandbox)
    assert orch._kill_flag is flag and orch._gate._kill_flag is flag


def test_production_repo_tools_are_wired_or_refused_loudly(process):
    h, _proc = process
    from sentinel.wiring import NotBuiltError

    built = importlib.util.find_spec("sentinel.tools.repo_tools") is not None
    from sentinel.policy.engine import ChangeSetWritePolicy, PolicyEngine
    from sentinel.tools.permits import PermitIssuer

    engine = PolicyEngine(repos=h.settings.repos, write_policy=ChangeSetWritePolicy(),
                          forge_kind=ForgeKind.LOCAL)
    if not built:
        with pytest.raises(NotBuiltError, match="P2-06b"):
            entry._repo_tools(h.settings, engine, h.sandbox, PermitIssuer(), None)
    else:
        from sentinel.hostgit import HostGit

        git = HostGit(h.settings.hostgit_state_dir, timeout_s=h.settings.hostgit.timeout_s)
        tools, workspace = entry._repo_tools(h.settings, engine, h.sandbox, PermitIssuer(), git)
        assert len(tools) == 7 and workspace is not None
