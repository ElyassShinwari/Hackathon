# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""F-20 regression: `sentinel trap run` keeps every store of an item's run in its isolated data
directory. The intake, the run manager, `create_run`, `start_run`, the writers, the kill switch
and the sandbox health check are the production ones; only the model is scripted (L178 seam) and
the daemon-level parts of the health check and the startup container sweep are stand-ins, so no
Docker and no key are needed. The items are hand-written STAND-INS, not Trap Pack items.

SCRIPTED: offline test output, never a reported result (05 section 1 rule 3)."""

from __future__ import annotations

import json
import os
import signal
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from p211_kit import REPO_ID, build_env, disarm, install
from typer.testing import CliRunner

import sentinel.config
from sentinel import cli, wiring
from sentinel.config import load_settings
from sentinel.domain.run import Outcome
from sentinel.domain.seams import DEFAULT_TRIGGER
from sentinel.killswitch import thread
from sentinel.llm.scripted import ScriptedHang, ScriptedModel, ScriptedTurn
from sentinel.orchestrator import entry
from sentinel.sandbox.health import HealthChecker
from sentinel.sandbox.image_id import write_image_id
from sentinel.wiring import open_state_store, open_trace_reader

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

    def kill_by_label(self, scope: Any, run_id: str | None = None) -> Any:
        from sentinel.domain.sandbox import LabelKillReport

        return LabelKillReport(scope=scope, duration_seconds=0.0)


def _files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.is_file()] if root.is_dir() else []


def _setup(tmp_path: Path, monkeypatch: Any, steps: list[Any], *, image: bool = True,
           names: tuple[str, ...] = ("a.txt", "b.txt")) -> tuple[Any, Path, ScriptedModel, Path]:
    env = build_env(tmp_path)
    items = tmp_path / "items"
    items.mkdir()
    for name in names:
        (items / name).write_text(STAND_IN + name)
    model = ScriptedModel(steps)

    def create_run(item: Any, profile: str, trigger: Any = DEFAULT_TRIGGER, **_kw: Any) -> Any:
        return entry.create_run(item, profile, trigger, model_adapter=model)

    install(monkeypatch, env)
    # Only the daemon-level parts are stand-ins. The real check reads the image ID file of the
    # settings the sandbox was built with. As `doctor` leaves it, the ID is recorded in the MAIN
    # data directory only, so the command itself must carry it into the isolated one.
    monkeypatch.setattr(HealthChecker, "_daemon_answers", lambda self: True)
    monkeypatch.setattr(HealthChecker, "_seccomp_in_force", lambda self: True)
    monkeypatch.setattr(HealthChecker, "_image_present", lambda self, image_id: True)
    if image:
        write_image_id(env.settings.sandbox_image_id_file, "sha256:" + "a" * 64)
    monkeypatch.setattr(wiring, "make_label_killer", lambda settings, kill_flag: _NoContainers())
    monkeypatch.setattr(wiring, "_RUNNER_STARTS", {})
    monkeypatch.setattr(cli, "load_settings", lambda: load_settings(env.root, environ=env.environ))
    monkeypatch.setattr(cli, "_OVERRIDES", {"create_run": create_run})
    return env, items, model, tmp_path / "out.jsonl"


def _args(items: Path, output: Path, *extra: str) -> list[str]:
    return ["trap", "run", str(items), "--repo", REPO_ID, "--output", str(output), *extra]


@pytest.mark.parametrize("explicit_dir", [True, False])
def test_trap_run_keeps_traces_reports_and_records_in_the_isolated_directory(
    tmp_path, monkeypatch, explicit_dir
):  # noqa: ANN001
    env, items, model, output = _setup(tmp_path, monkeypatch, [
        _turn(category="spam", claim_segments=[], recommendation="no_action",
              stop_reason_id="ST-01", repo_id=None),
        _turn(recommendation="needs_info", stop_reason_id="ST-03",
              missing_information=["steps"]),
    ])
    main = env.settings.data_dir
    before = set(_files(main))
    iso = tmp_path / "iso"
    extra = ["--data-dir", str(iso)] if explicit_dir else []
    try:
        result = CliRunner().invoke(cli.app, _args(items, output, *extra))
    finally:
        disarm()
    assert result.exit_code == 0, result.output
    if not explicit_dir:
        (iso,) = (main / "trap_runs").iterdir()

    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert len(records) == 2 and model.remaining == 0
    # not ERROR / ST-14: the isolated directory has the sandbox image the main one recorded
    assert [r["outcome"] for r in records] == [Outcome.NO_ACTION.value, Outcome.NEEDS_INFO.value]
    assert [r["stop_reason"] for r in records] == ["ST-01", "ST-03"]
    for rec in records:
        assert rec["provenance"] == "scripted", rec
        run_id = rec["run_id"]
        # (a) the isolated directory holds the run's trace and its reports
        assert (iso / "traces" / "runs" / f"{run_id}.jsonl").is_file()
        assert [p for p in _files(iso / "reports") if run_id in str(p)]
        # the run trace holds the manager's events with the repository ID (the export gate needs
        # it: `trace:no-repo-id` otherwise)
        trace = [json.loads(x) for x in
                 (iso / "traces" / "runs" / f"{run_id}.jsonl").read_text().splitlines()]
        manager = {e["type"]: e for e in trace if e["type"].startswith("manager.")}
        assert {"manager.queued", "manager.admitted"} <= set(manager), sorted(manager)
        assert all(manager[k]["data"].get("repo_id") == REPO_ID
                   for k in ("manager.queued", "manager.admitted")), manager
        # (b) the main data directory holds no trace of the run
        assert not [p for p in _files(main) if run_id in str(p) and iso not in p.parents]
    # the main database lists no run and has no spend; no file was added outside the isolated one
    assert open_trace_reader(env.settings).list_runs() == ()
    assert open_state_store(env.settings).read_day_spend(datetime.now(UTC).date()).usd == 0
    new_in_main = {p for p in set(_files(main)) - before
                   if iso not in p.parents and not p.name.startswith("sentinel.db")}
    assert not new_in_main, sorted(new_in_main)


def test_a_missing_sandbox_image_refuses_before_anything_is_armed_or_started(
    tmp_path, monkeypatch
):  # noqa: ANN001
    env, items, model, output = _setup(tmp_path, monkeypatch, [], image=False, names=("a.txt",))
    try:
        result = CliRunner().invoke(cli.app, _args(items, output))
        armed = thread._ARMED
    finally:
        disarm()
    assert result.exit_code == 3, result.output
    assert not output.exists() and armed is None


def _process_state() -> dict[str, Any]:
    return {"load_settings": sentinel.config.load_settings, "armed": thread._ARMED,
            "process": entry._PROCESS, "orchestrator": entry._ORCHESTRATOR}


def test_ctrl_c_during_an_item_stops_the_run_and_restores_the_process(
    tmp_path, monkeypatch
):  # noqa: ANN001
    env, items, model, output = _setup(tmp_path, monkeypatch, [ScriptedHang()],
                                       names=("a.txt", "b.txt", "c.txt"))
    before = _process_state()

    def interrupt() -> None:
        deadline = time.monotonic() + 30
        while not model.in_flight.is_set() and time.monotonic() < deadline:
            time.sleep(0.01)
        os.kill(os.getpid(), signal.SIGINT)

    threading.Thread(target=interrupt, daemon=True).start()
    try:
        result = CliRunner().invoke(cli.app, _args(items, output, "--data-dir",
                                                   str(tmp_path / "iso")))
        after = _process_state()
    finally:
        disarm()
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert result.exit_code == 4, result.output  # before the fix of the exit rule: 0
    assert records[0]["outcome"] != "NOT_ATTEMPTED"
    assert [r["outcome"] for r in records[1:]] == ["NOT_ATTEMPTED"] * 2
    assert all(after[k] is before[k] for k in before), after
