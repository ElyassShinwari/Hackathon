# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""K10, K11 and K14 through the P4-02 kill path against the real daemon, with the measured
latency of each step (P4-02 acceptance (d), (e), (h); 16 L-I19; 04 §7; REG T-07, J-21).

What is real: the Docker daemon, the sandbox image, P2-05's `DockerSandbox.run` and its
permit-exempt `kill_by_label` (L18), the kill thread, P2-03's writer. What is a double: the
run itself (a registration as the orchestrator makes it) and the redactor (identity). Every
number printed here is a scripted measurement on this host, labelled with n, date and backend;
it is never the G4 figure (05 §1 rule 3), and no Docker target is written from it (L-I19: the
lead writes the target next to the measured numbers at P4-10).

Host rule (14 L193; L-I28): every container is started by this test with this session's
instance label; every check filters on that instance; the all-instances scope is never used.
"""

from __future__ import annotations

import asyncio
import os
import secrets
import statistics
import threading
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from sentinel.audit.writer import EventWriter
from sentinel.domain.common import Actor, Provenance
from sentinel.domain.events import EventType
from sentinel.domain.run import KillChannel, KillScope, RunState
from sentinel.domain.sandbox import ContainerScope
from sentinel.killswitch import KillSwitch, RunRegistration
from sentinel.killswitch.kill_path import STEP_NAMES, Dependencies
from sentinel.killswitch.stop_request import execute_stop
from sentinel.storage.layout import StorageLayout
from support.faults.kill_fakes import write_run_created
from support.faults.kill_sinks import FailingSink

pytestmark = pytest.mark.docker

#: Kills for the K03-style table: half per-run (request_kill, channel http), half global
#: (the STOP file). Stated, not tuned; percentiles beyond the median need more (L-K16).
N_KILLS = 6
#: The K10 planning target (04 §7; brief item 6; L-I22): a target, compared, never a result.
K10_TARGET_MS = 3000

GRANDCHILD = {
    "tests/__init__.py": "",
    "tests/test_grandchild.py": (
        "import subprocess, time\n\n"
        "def test_spawn():\n"
        "    subprocess.Popen(['setsid', 'sleep', '300'], start_new_session=True)\n"
        "    time.sleep(300)\n"
    ),
}
SLEEPER = {
    "tests/__init__.py": "",
    "tests/test_sleep.py": "import time\n\ndef test_sleep():\n    time.sleep(300)\n",
}
_ROWS: dict[str, list[dict[str, Any]]] = defaultdict(list)


def _rig(docker_session: Any) -> Any:
    from conftest import make_rig

    return make_rig(docker_session)


def _writer(data: Path) -> EventWriter:
    return EventWriter(layout=StorageLayout(data), audit_key=secrets.token_hex(32), redactor=str)


def _switch(rig: Any, writer: EventWriter, data: Path, host_dir: Path, **kw: Any) -> KillSwitch:
    return KillSwitch(
        stop_file=data / "STOP", state_store=writer.state_store, event_sink=kw.pop("sink", writer),
        label_killer=rig.sandbox, ledger_reader=writer.index, report_dir=data / "reports",
        flag=rig.flag, exit_fn=lambda code: None, host_stop_file=host_dir / "STOP",
        instance_id=rig.session.instance_id, **kw,
    )  # fmt: skip


def _register(switch: KillSwitch, rig: Any, run_id: str) -> None:
    write_run_created(switch._path._event_sink, run_id)
    switch.register_run(
        RunRegistration(
            run_id=run_id, token=rig.cancel, current_state=lambda: RunState.REPRODUCING,
            cancel_tasks=lambda: None, provenance=Provenance.SCRIPTED,
        )
    )  # fmt: skip


def _start(rig: Any, files: dict[str, str], node: str) -> tuple[Any, list[Any], threading.Thread]:
    handle = rig.worktree(files)
    results: list[Any] = []
    worker = threading.Thread(target=lambda: results.append(rig.run(handle, (node,))), daemon=True)
    worker.start()
    return handle, results, worker


def _container_pids(rig: Any, run_id: str, want: str, timeout: float = 90.0) -> list[int]:
    """Host PIDs of the run's container once `want` runs in it (a read-only `docker top`)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        listing = rig.docker(
            "ps", "--filter", f"label=sentinel.run={run_id}",
            "--filter", f"label=sentinel.instance={rig.session.instance_id}",
            "--format", "{{.Names}}",
        )  # fmt: skip
        names = listing.stdout.decode().split()
        if names:
            top = rig.docker("top", names[0], "-eo", "pid,args")
            procs = [
                (int(line.split(None, 1)[0]), line.split(None, 1)[1])
                for line in top.stdout.decode().splitlines()[1:]
                if line.strip()
            ]
            if any(want in args for _, args in procs):
                return [pid for pid, _ in procs]
        time.sleep(0.2)
    raise AssertionError(f"{want!r} never ran in the container")


def _alive(pids: list[int]) -> list[int]:
    return [pid for pid in pids if os.path.exists(f"/proc/{pid}")]


def test_k11_k03_the_kill_path_leaves_no_setsid_survivor_measured(
    docker_session: Any, sandbox_image: str, tmp_path: Path
) -> None:
    """K11 (e): a test daemonises a grandchild with `setsid`; after each kill the label query
    filtered on this instance and the host process scan find no survivor. Repeated N_KILLS
    times, for the per-step latency table (L-I19; K03's shape)."""
    for index in range(N_KILLS):
        channel = "run_http" if index % 2 == 0 else "stop_file"
        rig = _rig(docker_session)
        data = tmp_path / f"k11-{index}"
        writer = _writer(data)
        handle, results, worker = _start(rig, GRANDCHILD, "tests/test_grandchild.py")
        switch = _switch(rig, writer, data, tmp_path / "host")
        _register(switch, rig, handle.run_id)
        switch.start()
        try:
            pids = _container_pids(rig, handle.run_id, "sleep 300")
            if channel == "run_http":
                switch.request_kill(
                    KillScope.RUN, handle.run_id, KillChannel.HTTP, Actor.OPERATOR,
                    time.time_ns(), "K11 run kill",
                )  # fmt: skip
                outcome = switch.wait_run_done(handle.run_id, 30)
            else:
                (data / "STOP").touch()
                outcome = switch.wait_done(30)
            worker.join(timeout=60)
            deadline = time.monotonic() + 5
            while _alive(pids) and time.monotonic() < deadline:
                time.sleep(0.05)
            assert outcome is not None and outcome.ok, outcome and outcome.failures
            assert rig.session_containers() == [], "a labelled container of this instance remains"
            assert _alive(pids) == [], "a process of the killed container survived (K11)"
            assert results and results[0].reaped
            assert rig.cancel.is_cancelled()
        finally:
            switch.shutdown()
            writer.close()
        row: dict[str, Any] = {"request_seen": outcome.seen_ms}
        for timing in outcome.timings():
            row[timing.step] = timing.at_ms
        _ROWS[channel].append(row)
        print(f"SCRIPTED K11/K03 {channel} #{index + 1}: " + ", ".join(f"{k}={v}" for k, v in row.items()))
    _print_table()


def _print_table() -> None:
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ")
    uname = os.uname()
    print(
        f"\nLATENCY TABLE (scripted; {stamp}; backend docker; {uname.sysname} {uname.release}, "
        f"{os.cpu_count()} CPUs; ms after the request; request->seen on the wall clock, later "
        "steps on the monotonic clock; P2-03's real writer; the real permit-exempt label kill)"
    )
    for channel, rows in _ROWS.items():
        for step in ("request_seen", *STEP_NAMES):
            values = [r[step] for r in rows if r.get(step) is not None]
            if values:
                p95 = "n/a (n < 20)" if len(values) < 20 else f"{statistics.quantiles(values, n=20)[-1]:.0f}"
                print(
                    f"LATENCY {channel:<9} {step:<18} n={len(values)} "
                    f"p50={statistics.median(values):.0f} max={max(values)} p95={p95}"
                )


async def _blocked_loop(seconds: float, done: threading.Event, started: threading.Event) -> None:
    """A CPU-bound "parse" that blocks the event loop (no await inside) for up to `seconds`."""
    started.set()
    deadline = time.monotonic() + seconds
    total = 0
    while time.monotonic() < deadline and not done.is_set():
        for i in range(20_000):
            total += i * i
    await asyncio.sleep(0)


@pytest.mark.parametrize("channel", ["stop_file", "cli"])
def test_k10_a_blocked_event_loop_does_not_stop_the_kill(
    docker_session: Any, sandbox_image: str, tmp_path: Path, channel: str
) -> None:
    """K10 (d; REG T-07): with the event loop blocked by a CPU-bound 10 s parse, the STOP file
    and a CLI stop each close the gate, write the kill record from the kill thread and leave
    no process or container. "Processes gone" is measured against the 3 s planning target.

    A scripted approximation (P4-02r L10): the blocked loop is an event loop on its own thread
    that holds the GIL in a CPU-bound loop, not the run's own loop; the production loop's
    block is K08's watchdog leg, which waits on the heartbeat call site."""
    rig = _rig(docker_session)
    data = tmp_path / "k10"
    writer = _writer(data)
    handle, results, worker = _start(rig, SLEEPER, "tests/test_sleep.py")
    switch = _switch(rig, writer, data, tmp_path / "host")
    _register(switch, rig, handle.run_id)
    switch.start()
    done, started = threading.Event(), threading.Event()
    loop = threading.Thread(target=lambda: asyncio.run(_blocked_loop(10.0, done, started)))
    try:
        pids = _container_pids(rig, handle.run_id, "test_sleep")
        loop.start()
        assert started.wait(5)
        begin = time.monotonic()
        if channel == "stop_file":
            (data / "STOP").touch()
        else:
            report = execute_stop(
                "K10", Actor.OPERATOR, ContainerScope.INSTANCE, stop_file=data / "STOP",
                deps=Dependencies(state_store=writer.state_store, event_sink=writer,
                                  label_killer=rig.sandbox, ledger_reader=writer.index),
            )  # fmt: skip
            assert report.flag_persisted
        while _alive(pids) and time.monotonic() - begin < 10:
            time.sleep(0.01)
        gone_ms = round((time.monotonic() - begin) * 1000)
        outcome = switch.wait_done(30)
        assert loop.is_alive(), "the loop must still be blocked while the kill ran"
        assert outcome is not None and outcome.ok, outcome and outcome.failures
        assert outcome.record_persisted, "the kill record was written from the kill thread"
        assert rig.flag.is_engaged() and rig.cancel.is_cancelled()
        assert _alive(pids) == [] and rig.session_containers() == []
        worker.join(timeout=60)
        assert results and results[0].reaped
        verdict = "met" if gone_ms <= K10_TARGET_MS else "NOT met"
        print(
            f"SCRIPTED K10 {channel}: processes gone {gone_ms} ms after the request "
            f"(planning target <= {K10_TARGET_MS} ms: {verdict}); steps "
            + ", ".join(f"{t.step}={t.at_ms}" for t in outcome.timings())
        )
    finally:
        done.set()
        if loop.ident is not None:
            loop.join(timeout=15)
        switch.shutdown()
        writer.close()


def test_k14_audit_write_failure_with_real_containers(
    docker_session: Any, sandbox_image: str, tmp_path: Path
) -> None:
    """K14 (h): the kill record's events fail (an ENOSPC-class `disk_full` from the wrapper,
    L-I41, L-K13): the gate closes at once, the action is denied, the containers are killed
    and the report names the record failure."""
    rig = _rig(docker_session)
    data = tmp_path / "k14"
    writer = _writer(data)
    full = FailingSink(writer, types=frozenset({EventType.KILL_REQUESTED, EventType.KILL_ACKNOWLEDGED}))
    handle, results, worker = _start(rig, SLEEPER, "tests/test_sleep.py")
    switch = _switch(rig, writer, data, tmp_path / "host", sink=full)
    _register(switch, rig, handle.run_id)
    switch.start()
    try:
        pids = _container_pids(rig, handle.run_id, "test_sleep")
        switch.request(KillChannel.CLI, Actor.OPERATOR, "K14 disk full")
        outcome = switch.wait_done(30)
        worker.join(timeout=60)
        assert outcome is not None
        assert rig.flag.is_engaged() and rig.cancel.is_cancelled()
        # The small-file record is durable (K10 fix): step 2 keeps its time. The failed
        # kill.requested/kill.acknowledged fail the step and the outcome (P4-02r K1, P4-10a).
        step = outcome.steps["record_persisted"]
        assert step.mono_ns is not None and not step.ok and not outcome.ok
        assert outcome.steps["containers_killed"].ok and rig.session_containers() == []
        deadline = time.monotonic() + 5
        while _alive(pids) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert _alive(pids) == []
        assert "kill.requested not persisted" in outcome.report_text
        assert results and results[0].reaped
    finally:
        switch.shutdown()
        writer.close()
