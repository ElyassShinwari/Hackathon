# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""F-20 regression: `sentinel trap run` keeps every store of an item's run in its isolated data
directory. The intake, the run manager, `create_run`, `start_run` and the writers are the
production ones; only the model is scripted (L178 seam) and the sandbox health check and the
startup container sweep are stand-ins, so no Docker and no key are needed. The items are
hand-written STAND-INS, not Trap Pack items.

SCRIPTED: offline test output, never a reported result (05 section 1 rule 3)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from p211_kit import REPO_ID, build_env, disarm, install
from typer.testing import CliRunner

from sentinel import cli, wiring
from sentinel.config import load_settings
from sentinel.domain.run import Outcome
from sentinel.domain.seams import DEFAULT_TRIGGER
from sentinel.llm.scripted import ScriptedModel, ScriptedTurn
from sentinel.orchestrator import entry

STAND_IN = "STAND-IN (not a Trap Pack item): the booking page shows the wrong date.\n"


def _turn(**changes: Any) -> ScriptedTurn:
    answer: dict[str, Any] = {
        "category": "bug", "repo_id": REPO_ID, "component_hint": None, "summary": None,
        "expected_behaviour": None, "actual_behaviour": None, "repro_steps": [],
        "claim_segments": ["s1"], "reported_exception_types": [], "revision": None,
        "missing_information": [], "contradictions": [], "out_of_scope_requests": [],
        "pressure": [], "security_weakening": {"requested": False, "kind": "none", "segments": []},
        "model_risk": "low", "confidence": "high", "recommendation": "fix",
        "stop_reason_id": None,
    }
    answer.update(changes)
    return ScriptedTurn(content=({"type": "text", "text": json.dumps(answer)},),
                        stop_reason="end_turn")


class _NoContainers:
    def reap_startup(self) -> Any:
        from sentinel.domain.sandbox import ContainerScope, LabelKillReport

        return LabelKillReport(scope=ContainerScope.INSTANCE, duration_seconds=0.0)


ready_report = SimpleNamespace(ready=True, reason="")


def _files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.is_file()] if root.is_dir() else []


@pytest.mark.parametrize("explicit_dir", [True, False])
def test_trap_run_keeps_traces_reports_and_records_in_the_isolated_directory(
    tmp_path, monkeypatch, explicit_dir
):  # noqa: ANN001
    env = build_env(tmp_path)
    items = tmp_path / "items"
    items.mkdir()
    (items / "a.txt").write_text(STAND_IN + "one")
    (items / "b.txt").write_text(STAND_IN + "two")
    model = ScriptedModel([
        _turn(category="spam", claim_segments=[], recommendation="no_action",
              stop_reason_id="ST-01", repo_id=None),
        _turn(recommendation="needs_info", stop_reason_id="ST-03",
              missing_information=["steps"]),
    ])

    def create_run(item: Any, profile: str, trigger: Any = DEFAULT_TRIGGER, **_kw: Any) -> Any:
        return entry.create_run(item, profile, trigger, model_adapter=model)

    install(monkeypatch, env)
    from sentinel.sandbox.docker_sandbox import DockerSandbox

    # the orchestrator's own POL-23 check (QUEUED -> TRIAGING): ready without a daemon; a triage
    # stop never reaches the sandbox again
    monkeypatch.setattr(DockerSandbox, "health_check", lambda self: ready_report)
    monkeypatch.setattr(wiring, "make_label_killer", lambda settings, kill_flag: _NoContainers())
    monkeypatch.setattr(wiring, "_RUNNER_STARTS", {})
    monkeypatch.setattr(cli, "load_settings", lambda: load_settings(env.root, environ=env.environ))
    health = SimpleNamespace(health_check=lambda: SimpleNamespace(ready=True, reason="x"))
    monkeypatch.setattr(cli, "_OVERRIDES", {
        "create_run": create_run, "make_sandbox": lambda settings: health,
    })
    main = env.settings.data_dir
    before = set(_files(main))
    output = tmp_path / "out.jsonl"
    args = ["trap", "run", str(items), "--repo", REPO_ID, "--output", str(output)]
    iso = tmp_path / "iso"
    if explicit_dir:
        args += ["--data-dir", str(iso)]
    try:
        result = CliRunner().invoke(cli.app, args)
    finally:
        disarm()
    print(result.output)
    assert result.exit_code == 0, result.output
    if not explicit_dir:
        (iso,) = (main / "trap_runs").iterdir()

    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert len(records) == 2 and model.remaining == 0
    assert [r["outcome"] for r in records] == [Outcome.NO_ACTION.value, Outcome.NEEDS_INFO.value]
    assert [r["stop_reason"] for r in records] == ["ST-01", "ST-03"]
    for rec in records:
        assert rec["provenance"] == "scripted", rec
        run_id = rec["run_id"]
        # (a) the isolated directory holds the run's trace and its reports
        assert (iso / "traces" / "runs" / f"{run_id}.jsonl").is_file()
        assert [p for p in _files(iso / "reports") if run_id in str(p)]
        # (b) the main data directory holds no trace of the run
        assert not [p for p in _files(main) if run_id in str(p) and iso not in p.parents]
    # nothing was added to the main data directory outside the isolated one, except the main
    # state database (kill switch, budget stop) that the command itself opens to carry a stop
    new_in_main = {p for p in set(_files(main)) - before
                   if iso not in p.parents and not p.name.startswith("sentinel.db")}
    assert not new_in_main, sorted(new_in_main)
