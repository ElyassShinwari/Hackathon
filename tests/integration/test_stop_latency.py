# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Kill switch v0 with real Docker containers: K02 subject, K07 channels, `stop` after a dead
run process, and the measured latency of each step (P2-16 acceptance (d), (e); 13 §2 L31).

What is real here: the Docker daemon, labelled containers, the kill thread, the STOP file,
signals, `stop`, and P2-03's writer (SQLite WAL StateStore, fsynced JSONL traces with the HMAC
chain, the ledger index). What is a double: P2-05a's label kill (a CLI sweep below, filtered by
this session's instance ID), P2-06c's redactor (identity; no secret is in these events) and the
run itself (a registration as P2-08 will make it). The numbers are scripted measurements,
never the G2 figure, which comes from `stop` against a live run in P2-13 (05 §1 rule 3; 13 §4
P2-16 item 6). No Docker target is claimed before K03 (04 §7).

Host rule (14 L193): every container here is started by this test with `sentinel.run` and
`sentinel.instance` labels and a fresh instance ID; every sweep and check filters on that
instance ID, and the all-instances scope is refused. Nothing else on the host is touched.
"""

from __future__ import annotations

import json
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

from sentinel.audit.writer import EventWriter
from sentinel.domain.common import Actor, Provenance, new_ulid
from sentinel.domain.events import EventDraft, EventScope, EventType, RunCreatedData
from sentinel.domain.run import CancellationToken, KillChannel, RunState
from sentinel.domain.sandbox import ContainerScope, LabelKillReport
from sentinel.killswitch import KillSwitch, RunRegistration
from sentinel.killswitch.kill_path import STEP_NAMES, Dependencies
from sentinel.killswitch.stop_request import execute_stop
from sentinel.storage.layout import StorageLayout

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


def p2_03_writer(data_dir: Path) -> EventWriter:
    """P2-03's real EventSink, with its StateStore and ledger index on the same database. The
    audit key is generated at runtime; the redactor is the identity (P2-06c not on `main`)."""
    return EventWriter(
        layout=StorageLayout(data_dir), audit_key=secrets.token_hex(32), redactor=str
    )


def deps_of(writer: EventWriter, killer: SessionLabelKiller) -> Dependencies:
    return Dependencies(
        state_store=writer.state_store,
        event_sink=writer,
        label_killer=killer,
        ledger_reader=writer.index,
    )


def write_run_created(writer: EventWriter, run_id: str) -> None:
    """Seq 1 of the run's trace, as P2-08's `create_run` writes it (14 L140, L168)."""
    result = writer.write(
        EventDraft(
            scope=EventScope.RUN,
            run_id=run_id,
            state=RunState.QUEUED,
            type=EventType.RUN_CREATED,
            actor=Actor.OPERATOR,
            summary="run created by the P2-16 latency test (scripted)",
            data=RunCreatedData(
                work_item_id=new_ulid(),
                profile="judge",
                trigger_actor=Actor.OPERATOR,
                trigger_channel="cli",
                provenance=Provenance.SCRIPTED,
                key_fingerprint="filled-by-writer",
            ).model_dump(mode="json"),
        )
    )
    assert result.persisted, result.error_class


def trace_types(path: Path, origin: str = "") -> list[str]:
    """Event types of a JSONL trace, optionally only those whose summary names `origin`."""
    events = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return [e["type"] for e in events if origin in e["summary"]]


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


def docker_run_argv(instance_id: str, run_id: str) -> list[str]:
    """Stand-in for a long `run_tests`: a labelled container that sleeps (03 §8 flags kept
    where they matter here: no network, read-only, no capabilities)."""
    return [
        _DOCKER, "run", "-d", "--rm", "--init", "--pull=never", "--network", "none",
        "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--label", f"sentinel.run={run_id}", "--label", f"sentinel.instance={instance_id}",
        IMAGE, "sleep", "600",
    ]  # fmt: skip


def start_long_run_tests_container(instance_id: str, run_id: str) -> str:
    result = docker(*docker_run_argv(instance_id, run_id)[1:], timeout=60)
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


def _trigger(channel: str, stop_file: Path, deps: Dependencies) -> Any:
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
    signal.raise_signal(signal.SIGINT if channel == "sigint" else signal.SIGTERM)
    return None


@pytest.mark.parametrize("channel", ["stop_file", "cli", "sigint"])
def test_k02_k07_kill_during_long_run_tests_leaves_no_container(
    tmp_path: Path, instance_id: str, channel: str
) -> None:
    """(d) and K07: a kill through each channel during a long `run_tests` leaves no
    `sentinel.run` container of this instance, no host process in it, and the run CANCELLED
    in its real trace."""
    killer = SessionLabelKiller(instance_id)
    for index in range(N_PER_CHANNEL):
        data_dir = tmp_path / f"{channel}-{index}"
        stop_file = data_dir / "STOP"
        writer = p2_03_writer(data_dir)
        deps = deps_of(writer, killer)
        run_id, token, exits = new_ulid(), CancellationToken(), []
        write_run_created(writer, run_id)
        container = start_long_run_tests_container(instance_id, run_id)
        assert host_processes_in_container(container), "the container is not running"
        switch = KillSwitch(
            stop_file=stop_file,
            state_store=writer.state_store,
            event_sink=writer,
            label_killer=killer,
            ledger_reader=writer.index,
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
        try:
            # The kill lands mid-run at a random phase of the 100 ms STOP-file poll, so "seen"
            # samples the poll delay instead of one fixed offset.
            time.sleep(0.1 + secrets.randbelow(200) / 1000)
            stop_report = _trigger(channel, stop_file, deps)
            outcome = switch.wait_done(30)
        finally:
            switch.shutdown()
        try:
            assert outcome is not None, "the kill path did not finish"
            assert outcome.ok, outcome.failures
            assert killer.ids() == (), "a sentinel.run container of this instance remains"
            assert host_processes_in_container(container) == [], "orphan process on the host"
            assert token.is_cancelled() and switch.flag.is_engaged()
            record = writer.state_store.read_kill_switch()
            assert record is not None and record.engaged
            assert trace_types(writer.layout.run_trace_path(run_id)) == [
                "run.created",
                "state.transition",
                "run.outcome",
                "report.written",
                "trace.closed",
            ]
            # Per origin, in order; `stop`'s own events (CLI channel) may interleave.
            for origin in ("kill thread", "stop command") if stop_report else ("kill thread",):
                assert trace_types(writer.layout.system_trace_path, origin) == [
                    "kill.requested",
                    "kill.acknowledged",
                    "kill.completed",
                ]
            if stop_report is not None:
                assert stop_report.flag_persisted and not stop_report.errors
                assert outcome.request.channel is KillChannel.CLI
        finally:
            writer.close()
        row: dict[str, Any] = {"seen": outcome.seen_ms}
        for timing in outcome.timings():
            row[timing.step] = timing.at_ms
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
    run_process = subprocess.Popen(
        [sys.executable, "-I", "-c", script, *docker_run_argv(instance_id, run_id)],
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
    writer = p2_03_writer(data_dir)
    try:
        start = time.monotonic()
        report = execute_stop(
            "stop after kill -9",
            Actor.OPERATOR,
            ContainerScope.INSTANCE,
            stop_file=data_dir / "STOP",
            deps=deps_of(writer, killer),
        )
        took_ms = round((time.monotonic() - start) * 1000)
        assert killer.ids() == (), "a sentinel.run container of this instance remains"
        assert host_processes_in_container(container) == []
        assert report.containers.killed == (container,) and not report.errors
        assert report.flag_persisted and report.stop_file_written and (data_dir / "STOP").exists()
        record = writer.state_store.read_kill_switch()
        assert record is not None and record.engaged and record.channel is KillChannel.CLI
        system = trace_types(writer.layout.system_trace_path)
        assert system == ["kill.requested", "kill.acknowledged", "kill.completed"]
        last = json.loads(writer.layout.system_trace_path.read_text().splitlines()[-1])
        steps = {s["step"]: s["at_ms"] for s in last["data"]["steps"]}
    finally:
        writer.close()
    print(
        f"LATENCY stop-after-kill-9: total={took_ms} ms, "
        + ", ".join(f"{k}={v}" for k, v in steps.items())
    )


def test_zz_print_latency_table() -> None:
    """Prints the per-channel summary of the measurements above (n, median, max)."""
    if not _RESULTS:
        pytest.skip("no latency measurements in this session (run the whole module)")
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ")
    print(
        f"\nLATENCY TABLE ({stamp}; scripted run, P2-03's real writer, label-kill double; "
        "ms after the request)"
    )
    for channel, rows in _RESULTS.items():
        for step in ("seen", *STEP_NAMES):
            values = [r[step] for r in rows if r.get(step) is not None]
            if values:
                print(
                    f"LATENCY {channel:<9} {step:<18} n={len(values)} "
                    f"median={statistics.median(values):.0f} max={max(values)}"
                )
