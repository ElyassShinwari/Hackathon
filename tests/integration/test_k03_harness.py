# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""K03 harness (P4-02b; 05 §5 K03; REG J-21; 16 L-I19, L-I28): repeated kills during a Docker
command, in a throwaway project with its own data directory and instance ID, through the
production kill path AND the production permit-exempt label kill (`wiring.make_label_killer`,
P2-05a's DockerSandbox). Each kill's latencies come from its `kill.completed` event joined with
its kill report (`killswitch/latency.py`); the table prints n, p50 and p95 for each step and
channel, labelled with date, host, backend and provenance.

SCRIPTED: the run is a scripted registration (no model), so every row says `scripted`; the
daemon, the containers, the kill thread, the writer and the label kill are real. No number is
written as a target or a result here (L-I19): the lead writes the Docker target next to the
measured numbers at P4-10. n per channel is `SENTINEL_K03_N` (default 10, 02 §9 "K-tests x 10").

Host rule (14 L193): every container is started by this test with this session's own instance
ID, every check filters on it, and the all-instances scope is never used.
"""

from __future__ import annotations

import os
import secrets
import signal
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from p211_kit import build_env

from sentinel.audit.writer import EventWriter
from sentinel.domain.common import Actor, Provenance, new_ulid
from sentinel.domain.events import EventDraft, EventScope, EventType, RunCreatedData
from sentinel.domain.run import CancellationToken, KillChannel, KillFlag, RunState
from sentinel.domain.sandbox import ContainerScope
from sentinel.killswitch import KillSwitch, RunRegistration, latency
from sentinel.killswitch.drill import host_processes_in, read_events
from sentinel.killswitch.kill_path import Dependencies
from sentinel.killswitch.stop_request import execute_stop
from sentinel.storage.layout import StorageLayout
from sentinel.wiring import make_label_killer

pytestmark = pytest.mark.docker

IMAGE = "python:3.12-slim"  # the sandbox base (14 L95), used only if present: never pulled
N_PER_CHANNEL = int(os.environ.get("SENTINEL_K03_N", "10"))
CHANNELS = ("cli", "stop_file", "sigterm")
_SAMPLES: list[latency.KillSample] = []


def _docker(*args: str, timeout: float = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=False,
                          timeout=timeout, stdin=subprocess.DEVNULL)


def _ids(instance_id: str) -> list[str]:
    done = _docker("ps", "-aq", "--no-trunc", "--filter", f"label=sentinel.instance={instance_id}")
    assert done.returncode == 0, done.stderr
    return done.stdout.split()


@pytest.fixture(scope="module")
def project(tmp_path_factory: pytest.TempPathFactory, docker_session: Any) -> Any:  # noqa: ANN401
    if _docker("image", "inspect", IMAGE).returncode != 0:
        pytest.skip(f"{IMAGE} not present locally; this harness never pulls")
    env = build_env(tmp_path_factory.mktemp("k03"))
    print(f"\nK03 instance ID: {env.instance_id}")
    yield env
    leftovers = _ids(env.instance_id)  # safety net: only this instance's containers
    if leftovers:
        _docker("rm", "-f", *leftovers)
    assert not leftovers, f"containers left behind: {leftovers}"


def _kill_once(env: Any, data_dir: Path, channel: str) -> latency.KillSample:
    writer = EventWriter(layout=StorageLayout(data_dir), audit_key=secrets.token_hex(32),
                         redactor=str)
    flag = KillFlag()
    killer = make_label_killer(env.settings, kill_flag=flag)  # production, permit-exempt (L18)
    run_id, token, exits = new_ulid(), CancellationToken(), []
    assert writer.write(EventDraft(
        scope=EventScope.RUN, run_id=run_id, state=RunState.QUEUED, type=EventType.RUN_CREATED,
        actor=Actor.OPERATOR, summary="run created by the K03 harness (scripted)",
        data=RunCreatedData(work_item_id=new_ulid(), profile="judge", trigger_actor=Actor.OPERATOR,
                            trigger_channel="cli", provenance=Provenance.SCRIPTED,
                            key_fingerprint="filled-by-writer").model_dump(mode="json"),
    )).persisted
    started = _docker("run", "-d", "--rm", "--init", "--pull=never", "--network", "none",
                      "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                      "--label", f"sentinel.run={run_id}",
                      "--label", f"sentinel.instance={env.instance_id}", IMAGE, "sleep", "600")
    assert started.returncode == 0, started.stderr
    container = started.stdout.strip()
    assert host_processes_in([container]), "the Docker command is not running"
    switch = KillSwitch(stop_file=data_dir / "STOP", state_store=writer.state_store,
                        event_sink=writer, label_killer=killer, ledger_reader=writer.index,
                        report_dir=data_dir / "reports", flag=flag, signal_exit_grace_s=0.01,
                        exit_fn=exits.append, instance_id=env.instance_id)
    switch.register_run(RunRegistration(run_id=run_id, token=token,
                                        current_state=lambda: RunState.FIXING,
                                        cancel_tasks=lambda: None,
                                        provenance=Provenance.SCRIPTED))
    switch.start()
    if channel == "sigterm":
        switch.install_signal_handlers()
    try:
        time.sleep(0.1 + secrets.randbelow(200) / 1000)  # a random phase of the 100 ms poll
        if channel == "stop_file":
            (data_dir / "STOP").touch()
        elif channel == "sigterm":
            signal.raise_signal(signal.SIGTERM)
        else:
            deps = Dependencies(state_store=writer.state_store, event_sink=writer,
                                label_killer=killer, ledger_reader=writer.index)
            execute_stop("K03 harness", Actor.OPERATOR, ContainerScope.INSTANCE,
                         stop_file=data_dir / "STOP", deps=deps, channel=KillChannel.CLI)
        outcome = switch.wait_done(30)
    finally:
        switch.shutdown()
    try:
        assert outcome is not None and outcome.ok, outcome.failures if outcome else "no kill"
        assert _ids(env.instance_id) == [], "a container of this instance remains (KS-I2)"
        assert host_processes_in([container]) == [], "orphan host process (KS-I2)"
        assert outcome.report_path is not None
        report = outcome.report_path.read_text(encoding="utf-8")
        events = [e["data"] for e in read_events(writer.layout.system_trace_path)
                  if e["type"] == "kill.completed"]
        completed = latency.find_completed(report, events)
        assert completed is not None, "no kill.completed matches the kill report"
        return latency.sample_from_records(report, completed, provenance="scripted",
                                           source=f"kill report {outcome.report_path.name}")
    finally:
        writer.close()


@pytest.mark.parametrize("channel", CHANNELS)
def test_k03_repeated_kills_during_a_docker_command(
    project: Any, tmp_path: Path, channel: str
) -> None:
    for index in range(N_PER_CHANNEL):
        sample = _kill_once(project, tmp_path / f"{channel}-{index}", channel)
        assert sample.provenance == "scripted" and sample.backend == "docker"
        _SAMPLES.append(sample)
        print(f"K03 {channel} #{index + 1}: "
              + ", ".join(f"{k}={v}" for k, v in sample.steps.items()))


def test_k03_zz_print_the_table() -> None:
    """n, p50 and p95 per channel and step, labelled (run the whole module)."""
    if not _SAMPLES:
        pytest.skip("no K03 kill in this session (run the whole module)")
    table = latency.build_table(_SAMPLES, date=datetime.now(UTC).isoformat(timespec="seconds"),
                                host=latency.host_facts())
    assert table.label().startswith("SCRIPTED")
    assert all(r.provenance == "scripted" and r.backend == "docker" for r in table.rows)
    print("\n" + table.render())
