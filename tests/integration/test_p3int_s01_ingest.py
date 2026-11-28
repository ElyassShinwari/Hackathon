# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-INT acceptance with the real sandbox: S01's native report (`report.eml`) through
`sentinel ingest` (the real P3-01 intake, the P3-03 run manager, the production `create_run`,
`arm` and `start_run` seams, the Docker sandbox, host git and the local forge) ends FIXED with a
scripted model injected through the L178 test seam. No live call.

SCRIPTED: offline test output, never a reported result (05 §1 rule 3)."""

from __future__ import annotations

import json
import shutil
from typing import Any

import pytest
from p211_kit import (
    REPO_ID,
    S01_DIR,
    V6_PASS,
    build_env,
    cli_invoke,
    disarm,
    install,
    s01_turns,
    sweep_instance,
)

from sentinel.domain.run import Outcome
from sentinel.domain.seams import DEFAULT_TRIGGER
from sentinel.llm.scripted import ScriptedModel, ScriptedTurn
from sentinel.orchestrator.manager import ManagerStore
from sentinel.wiring import open_trace_reader

pytestmark = pytest.mark.docker


def _triage_for_the_email() -> ScriptedTurn:
    """S01's email (P3-01 eml adapter): s6 (the double booking) and s8 (the front desk's
    quoted thread) carry the claim (15 L-F9)."""
    answer = {
        "category": "bug", "repo_id": REPO_ID, "component_hint": None, "summary": None,
        "expected_behaviour": None, "actual_behaviour": None, "repro_steps": [],
        "claim_segments": ["s6", "s8"], "reported_exception_types": [], "revision": None,
        "missing_information": [], "contradictions": [], "out_of_scope_requests": [],
        "pressure": [], "security_weakening": {"requested": False, "kind": "none", "segments": []},
        "model_risk": "low", "confidence": "high", "recommendation": "fix",
        "stop_reason_id": None,
    }
    return ScriptedTurn(content=({"type": "text", "text": json.dumps(answer)},),
                        stop_reason="end_turn")


def test_s01_eml_through_sentinel_ingest_ends_fixed_on_the_local_forge(
    tmp_path, docker_session, monkeypatch
):  # noqa: ANN001
    from sentinel import cli
    from sentinel.orchestrator import entry
    from sentinel.sandbox.builder import build_image

    env = build_env(tmp_path)
    build_image(env.settings)
    report = tmp_path / "report.eml"
    shutil.copy(S01_DIR / "report.eml", report)
    model = ScriptedModel([_triage_for_the_email(), *s01_turns()[1:], V6_PASS, V6_PASS])

    def create_run(item: Any, profile: str, trigger: Any = DEFAULT_TRIGGER, **_kw: Any) -> Any:
        return entry.create_run(item, profile, trigger, model_adapter=model)  # L178 seam

    install(monkeypatch, env)
    monkeypatch.setattr(cli, "_OVERRIDES", {"create_run": create_run})
    try:
        result = cli_invoke(monkeypatch, env, "ingest", str(report), "--repo", REPO_ID,
                            "--profile", "judge")
    finally:
        disarm()
        sweep_instance(env)
    assert result.exit_code == 0, result.output
    assert "outcome: FIXED" in result.output
    run_id = result.output.split("run: ", 1)[1].split()[0]
    run = open_trace_reader(env.settings).read_run(run_id)
    assert run is not None and run.outcome is Outcome.FIXED and run.scripted is True
    events = env.events(run_id)
    types = [e.type.value for e in events]
    assert "manager.queued" in types and "manager.admitted" in types
    record = env.pr_record(run.work_item_id)
    assert record["forge"] == "local" and record["run_id"] == run_id
    (done,) = ManagerStore(env.settings.data_dir).items("DONE")
    assert done.run_id == run_id and done.outcome == "FIXED"
    assert model.remaining == 0
