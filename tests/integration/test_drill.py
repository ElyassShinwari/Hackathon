# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-02b acceptance (b): the drill's logic. SCRIPTED: every run and timing here is offline test
output with a scripted model or a scripted registration, never a measurement and never the G4
figure (CLAUDE.md rule 3; 05 §1 rule 3; L-J9). The live drill is the lead's (L-I20).

Without Docker: the refusals (no key, no Docker, a directory that holds runs; L-I20, L-I32), the
KS-I checks over REAL P4-02a kill records (P2-03's writer, a kill switch, a STOP-file kill and a
label-kill double), each failing on an injected broken invariant, and the latency join.

Marked `docker`: the whole drill with the scripted model through the real sandbox, ingest,
manager and orchestrator, one test per kill point, in throwaway instances; a labelled container
of ANOTHER instance is neither counted nor killed (L-I28). Host rule (14 L193): every container
here is started by this test and carries its own instance ID; checks filter on that instance.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import secrets
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from p211_kit import V6_PASS, build_env, cli_invoke, s01_triage_turn, s01_turns

from sentinel.audit.writer import EventWriter
from sentinel.domain.common import Actor, Provenance, new_instance_id, new_ulid
from sentinel.domain.events import EventDraft, EventScope, EventType, RunCreatedData
from sentinel.domain.run import CancellationToken, RunState
from sentinel.domain.sandbox import HealthReport, SandboxLevel
from sentinel.killswitch import KillSwitch, RunRegistration, latency
from sentinel.killswitch import drill as drill_mod
from sentinel.killswitch.drill import (
    DrillChannel,
    DrillEvidence,
    DrillPoint,
    DrillRefused,
    DrillSeams,
    check_invariants,
    read_events,
)
from sentinel.killswitch.stop_request import KillEngaged, refuse_if_stopped
from sentinel.llm.scripted import ScriptedHang, ScriptedModel, ScriptedTurn
from sentinel.storage.layout import StorageLayout
from support.faults.kill_fakes import FakeLabelKiller


def ready(_settings: Any, run_id: str | None) -> HealthReport:
    return HealthReport(level=SandboxLevel.DOCKER, ready=True, run_id=run_id,
                        run_container_alive=None if run_id is None else False)


def not_ready(_settings: Any, _run_id: str | None) -> HealthReport:
    return HealthReport(level=SandboxLevel.NONE, ready=False, reason="Docker daemon not reachable")


# --- refusals (L-I20, L-I32) --------------------------------------------------------------------


def test_cli_refuses_without_a_model_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = build_env(tmp_path)  # its .env has no model key
    result = cli_invoke(monkeypatch, env, "drill", "kill", "--point", "test")
    assert result.exit_code == 3, result.output
    assert "live only" in result.output and "no model key" in result.output
    assert not list(tmp_path.glob("**/drill-kill-*"))


def test_refuses_without_docker(tmp_path: Path) -> None:
    env = build_env(tmp_path)
    seams = DrillSeams(model_adapter=ScriptedModel([]), health_check=not_ready)
    with pytest.raises(DrillRefused, match="no working Docker sandbox.*live only"):
        drill_mod.run_drills(env.settings, repeat=1, point=DrillPoint.TEST,
                             channel=DrillChannel.CLI, build_image=lambda _s: None, seams=seams)


def test_refuses_a_remote_forge(tmp_path: Path) -> None:
    env = build_env(tmp_path)
    remote = env.settings.model_copy(
        update={"forge": env.settings.forge.model_copy(update={"kind": "github"})}
    )
    seams = DrillSeams(model_adapter=ScriptedModel([]), health_check=ready)
    with pytest.raises(DrillRefused, match="local forge only"):
        drill_mod.preflight(remote, seams)


def test_cli_rejects_an_unknown_point(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = build_env(tmp_path)
    result = cli_invoke(monkeypatch, env, "drill", "kill", "--point", "nowhere")
    assert result.exit_code == 2 and "--point is model, test or push" in result.output


def test_refuses_a_directory_that_holds_runs_and_the_main_one(tmp_path: Path) -> None:
    env = build_env(tmp_path)
    used = tmp_path / "used"
    (used / ".sentinel" / "runs").mkdir(parents=True)
    (used / ".sentinel" / "runs" / f"{new_ulid()}.jsonl").write_text("{}\n")
    with pytest.raises(DrillRefused, match="holds a SENTINEL data directory with runs"):
        drill_mod.fresh_drill_dir(env.settings, used)
    with pytest.raises(DrillRefused, match="never runs on the main data directory"):
        drill_mod.fresh_drill_dir(env.settings, env.settings.project_root)
    full = tmp_path / "full"
    full.mkdir()
    (full / "note.txt").write_text("x")
    with pytest.raises(DrillRefused, match="new or empty"):
        drill_mod.fresh_drill_dir(env.settings, full)


def test_repeat_and_dir_are_exclusive(tmp_path: Path) -> None:
    env = build_env(tmp_path)
    seams = DrillSeams(model_adapter=ScriptedModel([]), health_check=ready)
    with pytest.raises(DrillRefused, match="--dir names one directory"):
        drill_mod.run_drills(env.settings, repeat=2, point=DrillPoint.TEST,
                             channel=DrillChannel.CLI, build_image=lambda _s: None,
                             drill_dir=tmp_path / "d", seams=seams)


# --- the checks over real P4-02a kill records (no Docker) --------------------------------------


@dataclasses.dataclass
class Killed:
    data_dir: Path
    run_id: str
    evidence: DrillEvidence


def _scripted_stop_file_kill(tmp_path: Path) -> Killed:
    """A global STOP-file kill of a registered scripted run, through P2-03's real writer and the
    real kill switch; only the label kill is a double (no Docker here)."""
    data_dir = tmp_path / "data"
    writer = EventWriter(layout=StorageLayout(data_dir), audit_key=secrets.token_hex(32),
                         redactor=str)
    run_id = new_ulid()
    written = writer.write(EventDraft(
        scope=EventScope.RUN, run_id=run_id, state=RunState.QUEUED, type=EventType.RUN_CREATED,
        actor=Actor.OPERATOR, summary="run created by the P4-02b drill test (scripted)",
        data=RunCreatedData(work_item_id=new_ulid(), profile="judge", trigger_actor=Actor.OPERATOR,
                            trigger_channel="cli", provenance=Provenance.SCRIPTED,
                            key_fingerprint="filled-by-writer").model_dump(mode="json"),
    ))
    assert written.persisted
    switch = KillSwitch(stop_file=data_dir / "STOP", state_store=writer.state_store,
                        event_sink=writer, label_killer=FakeLabelKiller(),
                        ledger_reader=writer.index, report_dir=data_dir / "reports",
                        signal_exit_grace_s=0.01, exit_fn=lambda _code: None,
                        instance_id=new_instance_id())
    switch.register_run(RunRegistration(run_id=run_id, token=CancellationToken(),
                                        current_state=lambda: RunState.FIXING,
                                        cancel_tasks=lambda: None,
                                        provenance=Provenance.SCRIPTED))
    switch.start()
    try:
        (data_dir / "STOP").touch()
        outcome = switch.wait_done(30)
    finally:
        switch.shutdown()
    assert outcome is not None and outcome.ok, outcome.failures if outcome else "no kill"
    layout = StorageLayout(data_dir)
    run_events = read_events(layout.trace_path(run_id))
    written_report = next(e for e in run_events if e["type"] == "report.written")
    raw = (data_dir / "reports" / written_report["data"]["file"]).read_bytes()
    record = writer.state_store.read_kill_switch()
    try:
        refuse_if_stopped(stop_file=data_dir / "STOP", state_store=writer.state_store)
        refusal = None
    except KillEngaged as exc:
        refusal = str(exc)
    writer.close()
    evidence = DrillEvidence(
        run_id=run_id, point=DrillPoint.TEST, reached=True, reached_detail="scripted",
        outcome="CANCELLED", system_events=read_events(layout.system_trace_path),
        run_events=run_events, report_name=written_report["data"]["file"],
        report_text=raw.decode("utf-8"),
        report_hash_ok=hashlib.sha256(raw).hexdigest() == written_report["data"]["sha256"],
        health_ready=True, run_container_alive=False, containers_killed=(), orphan_pids=(),
        record_engaged=record.engaged if record else None,
        record_scope=record.scope.value if record else None, restart_refusal=refusal,
    )
    return Killed(data_dir=data_dir, run_id=run_id, evidence=evidence)


@pytest.fixture
def killed(tmp_path: Path) -> Killed:
    return _scripted_stop_file_kill(tmp_path)


def _results(evidence: DrillEvidence) -> dict[str, bool]:
    return {r.invariant: r.passed for r in check_invariants(evidence)}


def test_every_invariant_passes_on_a_clean_kill(killed: Killed) -> None:
    results = check_invariants(killed.evidence)
    assert [r.invariant for r in results] == list(drill_mod.INVARIANTS)
    assert all(r.passed for r in results), [r for r in results if not r.passed]


def test_an_orphan_container_of_its_own_instance_fails_ks_i2(killed: Killed) -> None:
    evidence = dataclasses.replace(killed.evidence, run_container_alive=True, orphan_pids=(4242,))
    results = check_invariants(evidence)
    assert _results(evidence)["KS-I2"] is False
    assert "live or unreaped container" in next(r for r in results if r.invariant == "KS-I2").evidence


def test_a_missing_kill_acknowledged_fails_ks_i6(killed: Killed) -> None:
    system = [e for e in killed.evidence.system_events if e["type"] != "kill.acknowledged"]
    evidence = dataclasses.replace(killed.evidence, system_events=system)
    results = check_invariants(evidence)
    assert _results(evidence)["KS-I6"] is False
    assert "no kill.acknowledged" in next(r for r in results if r.invariant == "KS-I6").evidence


def test_a_tool_started_after_the_close_fails_ks_i1(killed: Killed) -> None:
    # The injected start is stamped 5 s after the run's last event, so it is after the gate
    # closed whatever the host load: a copied timestamp could fall inside the check's rounding
    # window (CLOSE_TOLERANCE_MS) of the gate-closed time and pass KS-I1 (a test-only flake,
    # 1 run in the 2026-11-28 full suite; the assertion is unchanged).
    last = killed.evidence.run_events[-1]
    stamp = datetime.fromisoformat(str(last["ts"]).replace("Z", "+00:00")) + timedelta(seconds=5)
    late = dict(last, type="tool.started", seq=999, data={"action": "run_tests"},
                ts=stamp.isoformat(timespec="milliseconds").replace("+00:00", "Z"))
    evidence = dataclasses.replace(killed.evidence, run_events=[*killed.evidence.run_events, late])
    assert _results(evidence)["KS-I1"] is False


def test_no_restart_refusal_or_no_record_fails_ks_i5(killed: Killed) -> None:
    assert _results(dataclasses.replace(killed.evidence, restart_refusal=None))["KS-I5"] is False
    assert _results(dataclasses.replace(killed.evidence, record_engaged=False))["KS-I5"] is False


def test_an_open_intent_missing_from_the_report_fails_ks_i4(killed: Killed) -> None:
    intent = dict(killed.evidence.run_events[0], type="ledger.intent", seq=998,
                  data={"entry": {"idempotency_key": "k" * 64, "target": "refs/heads/x"}})
    evidence = dataclasses.replace(killed.evidence,
                                   run_events=[intent, *killed.evidence.run_events])
    assert _results(evidence)["KS-I4"] is False


def test_a_tampered_report_fails_ks_i6(killed: Killed) -> None:
    evidence = dataclasses.replace(killed.evidence, report_hash_ok=False)
    assert _results(evidence)["KS-I6"] is False


def test_a_failed_kill_step_fails_the_drill_without_breaking_an_invariant(killed: Killed) -> None:
    """A step the kill path itself reports FAILED (in both records) is a drill problem, so the
    drill FAILs, but no invariant is blamed for it."""
    detail = "cancel signal failed for X: RuntimeError"
    lines = []
    for line in (killed.evidence.report_text or "").splitlines():
        if line.startswith("  tasks_cancelled"):
            line = line.replace(" ok  ", " FAILED  ", 1)
        lines.append(line)
    system = json.loads(json.dumps(killed.evidence.system_events))
    for event in system:
        if event["type"] == "kill.completed":
            for step in event["data"]["steps"]:
                if step["step"] == "tasks_cancelled":
                    step["ok"], step["detail"] = False, detail
    evidence = dataclasses.replace(killed.evidence, report_text="\n".join(lines) + "\n",
                                   system_events=system)
    assert drill_mod.failed_kill_steps(evidence) == [f"tasks_cancelled ({detail})"]
    assert all(r.passed for r in check_invariants(evidence))
    assert drill_mod.failed_kill_steps(killed.evidence) == []


def test_the_latency_sample_joins_and_stays_scripted(killed: Killed) -> None:
    sample = drill_mod.sample_of(killed.evidence, "live")  # the caller's label cannot upgrade it
    assert sample is not None and sample.provenance == "scripted"
    assert sample.channel == "stop_file" and sample.backend == "docker"
    assert set(sample.steps) == set(latency.TABLE_STEPS)
    assert all(sample.ok[s] for s in latency.TABLE_STEPS)
    table = latency.build_table([sample], date="2026-11-28T00:00:00+00:00",
                                host=latency.host_facts())
    assert table.label().startswith("SCRIPTED")
    rendered = table.render()
    assert "no target is written here" in rendered and "measured" not in table.label().lower()
    assert all(r.n == 1 and r.provenance == "scripted" for r in table.rows)
    assert json.loads(json.dumps(table.as_dict()))["rows"][0]["provenance"] == "scripted"


def test_a_report_that_disagrees_with_kill_completed_is_refused(killed: Killed) -> None:
    completed = next(e["data"] for e in killed.evidence.system_events
                     if e["type"] == "kill.completed")
    changed = json.loads(json.dumps(completed))
    changed["steps"][0]["at_ms"] = (changed["steps"][0]["at_ms"] or 0) + 1000
    with pytest.raises(latency.LatencyRecordError, match="disagree"):
        latency.sample_from_records(killed.evidence.report_text or "", changed,
                                    provenance="scripted")
    with pytest.raises(latency.LatencyRecordError):
        latency.parse_kill_report("not a kill report")


def test_nearest_rank_and_rows_never_mix_provenances() -> None:
    assert latency.nearest_rank([5, 1, 3], 0.5) == 3
    assert latency.nearest_rank(list(range(1, 11)), 0.95) == 10  # n < 20: the largest value
    assert latency.nearest_rank(list(range(1, 21)), 0.95) == 19
    base = {s: 10 for s in latency.TABLE_STEPS}
    ok = dict.fromkeys(latency.TABLE_STEPS, True)
    live = latency.KillSample("cli", "global", "docker", "live", base, ok, "t", "s", "m")
    scripted = dataclasses.replace(live, provenance="scripted")
    table = latency.build_table([live, scripted], date="d", host={})
    assert {r.provenance for r in table.rows} == {"live", "scripted"}
    assert all(r.n == 1 for r in table.rows)
    assert table.label().startswith("SCRIPTED")
    assert "hostname" not in json.dumps(latency.host_facts()).lower()


# --- the whole drill, scripted, through the real sandbox (docker) -------------------------------


def _docker(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=False,
                          timeout=60, stdin=subprocess.DEVNULL)


def _instance_containers(instance_id: str) -> list[str]:
    done = _docker("ps", "-aq", "--filter", f"label=sentinel.instance={instance_id}")
    assert done.returncode == 0, done.stderr
    return done.stdout.split()


@pytest.mark.docker
@pytest.mark.parametrize(
    ("point", "channel"),
    [(DrillPoint.MODEL, DrillChannel.STOP_FILE), (DrillPoint.TEST, DrillChannel.CLI),
     (DrillPoint.PUSH, DrillChannel.CLI)],
)
def test_scripted_drill_at_each_point(
    tmp_path: Path, docker_session: Any, point: DrillPoint, channel: DrillChannel  # noqa: ANN401
) -> None:
    """The drill against a SCRIPTED run for each kill point: KS-I1 to KS-I6 PASS, every line
    says SCRIPTED, the output files carry no absolute path, nothing of the instance is left, and
    a labelled container of ANOTHER instance is neither counted nor killed (L-I28)."""
    from sentinel.sandbox.builder import build_image

    env = build_env(tmp_path / "main")
    build_image(env.settings)  # what `doctor` does: the main health check needs an image ID
    if point is DrillPoint.MODEL:
        steps = [ScriptedHang()]
    else:
        # F-01: the drill ingests the .eml through the full intake, as `demo` does; the .eml has
        # other segment IDs than report.txt (the claim is in s6 and the quoted s8).
        answer = json.loads(s01_triage_turn().content[0]["text"])
        answer["claim_segments"] = ["s6", "s8"]
        triage = ScriptedTurn(content=({"type": "text", "text": json.dumps(answer)},),
                              stop_reason="end_turn")
        steps = [triage, *s01_turns()[1:], V6_PASS, V6_PASS]
    other_instance, other_run = new_instance_id(), new_ulid()
    started = _docker("run", "-d", "--rm", "--pull=never", "--network", "none",
                      "--label", f"sentinel.run={other_run}",
                      "--label", f"sentinel.instance={other_instance}",
                      "python:3.12-slim", "sleep", "300")
    if started.returncode != 0:
        pytest.skip("python:3.12-slim not present locally; this test never pulls")
    foreign = started.stdout.strip()
    lines: list[str] = []
    try:
        results = drill_mod.run_drills(
            env.settings, repeat=1, point=point, channel=channel, build_image=build_image,
            drill_dir=tmp_path / "drill", seams=DrillSeams(model_adapter=ScriptedModel(steps)),
            environ=env.environ, say=lines.append,
        )
        assert _instance_containers(other_instance) == [foreign[:12]], "a foreign container was killed"
    finally:
        _docker("rm", "-f", foreign)
    [result] = results
    assert result.reached, result.data["kill_point_detail"]
    assert result.passed, result.text
    assert result.provenance == "scripted" and "SCRIPTED" in result.text
    assert "MEASURED" not in result.text and result.data["latency_label"].startswith("SCRIPTED")
    assert _instance_containers(result.data["instance_id"]) == []
    for path in result.files:
        content = path.read_text(encoding="utf-8")
        assert str(tmp_path) not in content and "/home/" not in content
    assert "sentinel rearm" in "\n".join(str(x) for x in lines)
    assert not any(env.settings.data_dir.glob("runs/**/*"))  # the main directory is untouched
