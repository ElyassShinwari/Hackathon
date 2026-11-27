# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Kill switch v0 with real Docker containers: K02 subject, K07 channels, `stop` after a dead
run process, and the measured latency of each step (P2-16 acceptance (d), (e); 13 §2 L31).

What is real here: the Docker daemon, labelled containers, the kill thread, the STOP file,
signals and `stop`. What is a double: P2-05a's label kill (a CLI sweep below, filtered by this
session's instance ID), and P2-03's StateStore, EventSink and LedgerReader (in memory). The
numbers are therefore scripted measurements with fakes, never the G2 figure, which comes from
`stop` against a live run in P2-13 (05 §1 rule 3; 13 §4 P2-16 item 6). No Docker target is
claimed before K03 (04 §7).

Host rule (14 L193): every container here is started by this test with `sentinel.run` and
`sentinel.instance` labels and a fresh instance ID; every sweep and check filters on that
instance ID, and the all-instances scope is refused. Nothing else on the host is touched.
"""

from __future__ import annotations

import os
import secrets
import shutil
import signal
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from sentinel.domain.common import Actor, Provenance, new_ulid
from sentinel.domain.events import (
    EventDraft,
    EventScope,
    EventType,
    WriteResult,
    WriteStatus,
)
from sentinel.domain.evidence import LedgerEntry
from sentinel.domain.run import CancellationToken, KillSwitchRecord, Outcome, RunState
from sentinel.domain.sandbox import ContainerScope, LabelKillReport
from sentinel.killswitch import KillSwitch, RunRegistration
from sentinel.killswitch.kill_path import STEP_NAMES, Dependencies
from sentinel.killswitch.stop_request import execute_stop

pytestmark = pytest.mark.docker

#: The base of the sandbox image (14 L95); used only if already present: this test never pulls.
IMAGE = "python:3.12-slim"
#: Kills per channel for the latency table.
N_PER_CHANNEL = 5
_DOCKER_ENV_ALLOWLIST = (
    "PATH",
    "HOME",
    "DOCKER_HOST",
    "DOCKER_CONTEXT",
    "DOCKER_CONFIG",
    "DOCKER_CERT_PATH",
    "DOCKER_TLS_VERIFY",
)
_ENV = {name: os.environ[name] for name in _DOCKER_ENV_ALLOWLIST if name in os.environ}
_DOCKER = shutil.which("docker", path=_ENV.get("PATH")) or "docker"
_RESULTS: dict[str, list[dict[str, Any]]] = defaultdict(list)


def docker(*args: str, timeout: float = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [_DOCKER, *args],
        env=_ENV,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


class SessionLabelKiller:
    """Double of P2-05a's permit-exempt `kill_by_label` on the real daemon. Only this test
    session's instance is ever swept (14 L139, L164, L193)."""

    def __init__(self, instance_id: str) -> None:
        self.instance_id = instance_id

    def ids(self, run_id: str | None = None) -> tuple[str, ...]:
        run_filter = f"label=sentinel.run={run_id}" if run_id else "label=sentinel.run"
        result = docker(
            "ps",
            "-aq",
            "--no-trunc",
            "--filter",
            f"label=sentinel.instance={self.instance_id}",
            "--filter",
            run_filter,
        )
        assert result.returncode == 0, result.stderr
        return tuple(sorted(set(result.stdout.split())))

    def kill_by_label(self, scope: ContainerScope, run_id: str | None = None) -> LabelKillReport:
        if scope is ContainerScope.ALL_INSTANCES:
            raise AssertionError("tests never sweep other instances (14 L193)")
        start = time.monotonic()
        target = run_id if scope is ContainerScope.RUN else None
        found = self.ids(target)
        if found:
            docker("rm", "-f", *found)  # an already-removed container is not an error here
        remaining = self.ids(target)
        return LabelKillReport(
            scope=scope,
            killed=tuple(c for c in found if c not in remaining),
            remaining=remaining,
            duration_seconds=time.monotonic() - start,
        )


class MemoryStateStore:
    def __init__(self) -> None:
        self.record: KillSwitchRecord | None = None

    def read_kill_switch(self) -> KillSwitchRecord | None:
        return self.record

    def engage_kill(self, record: KillSwitchRecord) -> None:
        self.record = record


class MemorySink:
    def __init__(self) -> None:
        self.events: list[EventDraft] = []
        self.closed: dict[str, Outcome] = {}
        self.seq = 0

    def write(self, draft: EventDraft) -> WriteResult:
        if draft.scope is EventScope.RUN and draft.run_id in self.closed:
            return WriteResult(status=WriteStatus.FAILED, error_class="trace_closed")
        self.seq += 1
        self.events.append(draft)
        return WriteResult(status=WriteStatus.PERSISTED, seq=self.seq, hash="a" * 64)

    def close_run(self, run_id: str, outcome: Outcome) -> WriteResult:
        self.closed[run_id] = outcome
        self.seq += 1
        return WriteResult(status=WriteStatus.PERSISTED, seq=self.seq, hash="b" * 64)


class EmptyLedger:
    def open_intents(self) -> tuple[LedgerEntry, ...]:
        return ()


def host_processes_in_container(container_id: str) -> list[int]:
    """Host PID scan (K02, K11): processes whose cgroup names the container. Read-only."""
    pids = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if container_id in (entry / "cgroup").read_text():
                pids.append(int(entry.name))
        except OSError:
            continue
    return pids


def start_long_run_tests_container(instance_id: str, run_id: str) -> str:
    """Stand-in for a long `run_tests`: a labelled container that sleeps (03 §8 flags kept
    where they matter here: no network, read-only, no capabilities)."""
    result = docker(
        "run",
        "-d",
        "--rm",
        "--init",
        "--pull=never",
        "--network",
        "none",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--label",
        f"sentinel.run={run_id}",
        "--label",
        f"sentinel.instance={instance_id}",
        IMAGE,
        "sleep",
        "600",
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.fixture
def instance_id():
    if docker("image", "inspect", IMAGE).returncode != 0:
        pytest.skip(f"test image {IMAGE} not present locally; this test never pulls")
    value = secrets.token_hex(16)
    print(f"\ninstance ID of this test: {value}")
    yield value
    leftovers = SessionLabelKiller(value).ids()  # safety net: only this instance's containers
    if leftovers:
        docker("rm", "-f", *leftovers)
    assert not leftovers, f"containers left behind: {leftovers}"


def _trigger(channel: str, switch: KillSwitch, stop_file: Path, deps: Dependencies) -> Any:
    if channel == "stop_file":
        stop_file.touch()
        return None
    if channel == "cli":
        return execute_stop(
            "integration stop",
            Actor.OPERATOR,
            ContainerScope.INSTANCE,
            stop_file=stop_file,
            deps=deps,
        )
    signum = signal.SIGINT if channel == "sigint" else signal.SIGTERM
    signal.raise_signal(signum)
    return None


@pytest.mark.parametrize("channel", ["stop_file", "cli", "sigint"])
def test_k02_k07_kill_during_long_run_tests_leaves_no_container(
    tmp_path: Path, instance_id: str, channel: str
) -> None:
    """(d) and K07: a kill through each channel during a long `run_tests` leaves no
    `sentinel.run` container of this instance, no host process in it, and the run CANCELLED."""
    killer = SessionLabelKiller(instance_id)
    for index in range(N_PER_CHANNEL):
        data_dir = tmp_path / f"{channel}-{index}"
        data_dir.mkdir(mode=0o700)
        stop_file = data_dir / "STOP"
        store, sink, exits = MemoryStateStore(), MemorySink(), []
        run_id, token = new_ulid(), CancellationToken()
        container = start_long_run_tests_container(instance_id, run_id)
        assert host_processes_in_container(container), "the container is not running"
        switch = KillSwitch(
            stop_file=stop_file,
            state_store=store,
            event_sink=sink,
            label_killer=killer,
            ledger_reader=EmptyLedger(),
            report_dir=data_dir / "reports",
            signal_exit_grace_s=0.01,
            exit_fn=exits.append,
        )
        switch.register_run(
            RunRegistration(
                run_id=run_id,
                token=token,
                current_state=lambda: RunState.FIXING,
                cancel_tasks=lambda: None,
                provenance=Provenance.SCRIPTED,
            )
        )
        switch.start()
        if channel == "sigint":
            switch.install_signal_handlers()
        deps = Dependencies(
            state_store=store, event_sink=sink, label_killer=killer, ledger_reader=EmptyLedger()
        )
        try:
            # The kill lands mid-run at a random phase of the 100 ms STOP-file poll, so "seen"
            # samples the poll delay instead of one fixed offset.
            time.sleep(0.1 + secrets.randbelow(200) / 1000)
            stop_report = _trigger(channel, switch, stop_file, deps)
            outcome = switch.wait_done(30)
        finally:
            switch.shutdown()
        assert outcome is not None, "the kill path did not finish"
        assert killer.ids() == (), "a sentinel.run container of this instance remains"
        assert host_processes_in_container(container) == [], "orphan process on the host"
        assert token.is_cancelled() and switch.flag.is_engaged()
        assert sink.closed == {run_id: Outcome.CANCELLED}
        assert [d for d in sink.events if d.type is EventType.RUN_OUTCOME][0].data["outcome"] == (
            "CANCELLED"
        )
        assert outcome.ok, outcome.failures
        if stop_report is not None:
            assert stop_report.flag_persisted and not stop_report.errors
        row: dict[str, Any] = {"seen": outcome.seen_ms}
        for timing in outcome.timings():
            row[timing.step] = timing.at_ms
        if stop_report is not None:
            row["stop_containers_killed_by_stop"] = len(stop_report.containers.killed)
        _RESULTS[channel].append(row)
        print(f"LATENCY {channel} #{index + 1}: " + ", ".join(f"{k}={v}" for k, v in row.items()))


def test_e_stop_after_the_run_process_is_killed_leaves_no_container(
    tmp_path: Path, instance_id: str
) -> None:
    """(e): the run process dies by `kill -9` while its container runs; `stop`, from another
    process, still leaves no `sentinel.run` container (KS-I2; 13 §2 L29)."""
    run_id = new_ulid()
    script = (
        "import subprocess, sys, time\n"
        "r = subprocess.run(sys.argv[1:], capture_output=True, text=True)\n"
        "print(r.stdout.strip(), flush=True)\n"
        "time.sleep(600)\n"
    )
    argv = [
        _DOCKER, "run", "-d", "--rm", "--init", "--pull=never", "--network", "none",
        "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--label", f"sentinel.run={run_id}", "--label", f"sentinel.instance={instance_id}",
        IMAGE, "sleep", "600",
    ]  # fmt: skip
    run_process = subprocess.Popen(
        [sys.executable, "-I", "-c", script, *argv],
        env=_ENV,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert run_process.stdout is not None
        container = run_process.stdout.readline().strip()
        assert container, "the run process did not start its container"
    finally:
        run_process.send_signal(signal.SIGKILL)  # the process this test started, only it
        run_process.wait(10)
    killer = SessionLabelKiller(instance_id)
    assert killer.ids(run_id) == (container,), "the orphan container should still run"

    data_dir = tmp_path / "data"
    store, sink = MemoryStateStore(), MemorySink()
    start = time.monotonic()
    report = execute_stop(
        "stop after kill -9",
        Actor.OPERATOR,
        ContainerScope.INSTANCE,
        stop_file=data_dir / "STOP",
        deps=Dependencies(
            state_store=store, event_sink=sink, label_killer=killer, ledger_reader=EmptyLedger()
        ),
    )
    took_ms = round((time.monotonic() - start) * 1000)
    assert killer.ids() == (), "a sentinel.run container of this instance remains"
    assert host_processes_in_container(container) == []
    assert report.containers.killed == (container,) and not report.errors
    assert report.flag_persisted and report.stop_file_written and (data_dir / "STOP").exists()
    completed = [d for d in sink.events if d.type is EventType.KILL_COMPLETED]
    steps = {s["step"]: s["at_ms"] for s in completed[0].data["steps"]}
    print(
        f"LATENCY stop-after-kill-9: total={took_ms} ms, "
        + ", ".join(f"{k}={v}" for k, v in steps.items())
    )


def test_zz_print_latency_table() -> None:
    """Prints the per-channel summary of the measurements above (n, median, max)."""
    if not _RESULTS:
        pytest.skip("no latency measurements in this session (run the whole module)")
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ")
    print(f"\nLATENCY TABLE ({stamp}; scripted, fakes for P2-03 and P2-05a; ms after the request)")
    for channel, rows in _RESULTS.items():
        for step in ("seen", *STEP_NAMES):
            values = [r[step] for r in rows if r.get(step) is not None]
            if values:
                print(
                    f"LATENCY {channel:<9} {step:<18} n={len(values)} "
                    f"median={statistics.median(values):.0f} max={max(values)}"
                )
