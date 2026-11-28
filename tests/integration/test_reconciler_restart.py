# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""K12 (P4-02 acceptance (f); REG T-25; 16 L-I10, L-I11, L-I50, L-I52): `kill -9` the runner
mid-run, then restart, once also while a child of the dead runner is still alive. The new
runner takes the lock; this instance's labelled containers are reaped before any work is
accepted; the run goes to `recover_interrupted` (P4-05's function, behind the L-I50 interface:
a recording double here, since P4-05 is not merged); every INTENT without COMMITTED is
reported IN_DOUBT; `startup.reconciled` is written.

Host rule (14 L193): the runner's container carries this session's instance label; every check
filters on it; the only processes signalled are the ones this test started.
"""

from __future__ import annotations

import json
import os
import secrets
import signal
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest

from sentinel.audit.writer import EventWriter
from sentinel.domain.run import RunState
from sentinel.killswitch.reconciler import OpenRun, run_startup
from sentinel.killswitch.runner_lock import RunnerLocked, acquire_runner_lock, runner_alive
from sentinel.storage.layout import StorageLayout

pytestmark = pytest.mark.docker
REPO_ROOT = Path(__file__).resolve().parents[2]

_RUNNER = textwrap.dedent(
    """
    import subprocess, sys, time
    sys.path.insert(0, sys.argv[7])
    from pathlib import Path
    from sentinel.audit.writer import EventWriter
    from sentinel.domain.common import Actor, Provenance, new_ulid, utc_now
    from sentinel.domain.events import (EventDraft, EventScope, EventType, LedgerEventData,
                                        RunCreatedData)
    from sentinel.domain.evidence import LedgerAction, LedgerEntry, LedgerStatus
    from sentinel.domain.run import RunState
    from sentinel.killswitch.runner_lock import acquire_runner_lock
    from sentinel.storage.layout import StorageLayout

    data, key, run_id, instance, image, with_child = sys.argv[1:7]
    lock = acquire_runner_lock(Path(data))
    writer = EventWriter(layout=StorageLayout(Path(data)), audit_key=key, redactor=str)
    created = RunCreatedData(work_item_id=new_ulid(), profile="judge",
                             trigger_actor=Actor.OPERATOR, trigger_channel="cli",
                             provenance=Provenance.SCRIPTED,
                             key_fingerprint="filled-by-writer")
    assert writer.write(EventDraft(scope=EventScope.RUN, run_id=run_id, state=RunState.QUEUED,
                                   type=EventType.RUN_CREATED, actor=Actor.OPERATOR,
                                   summary="K12 runner (scripted)",
                                   data=created.model_dump(mode="json"))).persisted
    now = utc_now()
    entry = LedgerEntry(run_id=run_id, action=LedgerAction.OPEN_PR, target="pr:k12",
                        idempotency_key="open_pr:k12:" + run_id, status=LedgerStatus.INTENT,
                        created_at=now, updated_at=now)
    assert writer.write(EventDraft(scope=EventScope.RUN, run_id=run_id,
                                   state=RunState.PROPOSING, type=EventType.LEDGER_INTENT,
                                   actor=Actor.SYSTEM, summary="open_pr INTENT (in flight)",
                                   data=LedgerEventData(entry=entry).model_dump(mode="json"))
                        ).persisted
    started = subprocess.run(
        ["docker", "run", "-d", "--label", "sentinel.run=" + run_id,
         "--label", "sentinel.instance=" + instance, "--network", "none", "--read-only",
         "--cap-drop", "ALL", "--user", "10001:10001", "--pull=never", image,
         "python", "-c", "import time; time.sleep(600)"],
        capture_output=True, text=True, timeout=60, check=True)
    child = "0"
    if with_child == "1":
        # The child inherits the lock's descriptor (P4-02r L10): a POSIX record lock belongs
        # to the process, so the restart must still take it while this child lives.
        child = str(subprocess.Popen(["sleep", "600"], start_new_session=True,
                                     stdin=subprocess.DEVNULL,
                                     pass_fds=(lock._fd,)).pid)
    print("ready", started.stdout.strip(), child, flush=True)
    time.sleep(600)
    """
)


class Runs:
    """The L-I50 interface as a recording double: P4-05 supplies `recover_interrupted`."""

    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        self.recovered: list[tuple[str, tuple[str, ...]]] = []

    def open_runs(self) -> list[OpenRun]:
        return [OpenRun(self.run_id, RunState.PROPOSING, True)]

    def recover_interrupted(self, run_id: str, reaped: tuple[str, ...]) -> object:
        self.recovered.append((run_id, reaped))
        return None

    def cancel_queued(self, run_id: str) -> object:
        raise AssertionError("an admitted run is recovered, never cancelled as queued")


def _labelled(rig: Any, run_id: str) -> list[str]:
    result = rig.docker(
        "ps", "--all", "--no-trunc", "--filter", f"label=sentinel.run={run_id}",
        "--filter", f"label=sentinel.instance={rig.session.instance_id}", "--format", "{{.ID}}",
    )  # fmt: skip
    assert result.ok, result.stderr
    return result.stdout.decode().split()


@pytest.mark.parametrize("with_child", [False, True], ids=["no-child", "child-alive"])
def test_k12_kill_9_the_runner_then_the_startup_sequence(
    docker_rig: Any, docker_session: Any, tmp_path: Path, with_child: bool
) -> None:
    from sentinel.domain.common import new_ulid
    from sentinel.sandbox.docker_sandbox import make_exempt_sandbox

    data, key, run_id = tmp_path / "data", secrets.token_hex(32), new_ulid()
    image = docker_rig.sandbox.health_check().image_id
    script = tmp_path / "runner.py"
    script.write_text(_RUNNER)
    runner = subprocess.Popen(
        [
            sys.executable, "-I", str(script), str(data), key, run_id,
            docker_session.instance_id, image, "1" if with_child else "0", str(REPO_ROOT / "src"),
        ],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )  # fmt: skip
    child_pid = 0
    try:
        assert runner.stdout is not None
        line = runner.stdout.readline().split()
        assert line and line[0] == "ready", runner.stderr.read() if runner.stderr else ""
        container, child_pid = line[1], int(line[2])
        assert runner_alive(data)
        os.kill(runner.pid, signal.SIGKILL)  # only the process this test started
        runner.wait(timeout=30)
        assert runner.returncode == -signal.SIGKILL
        assert _labelled(docker_rig, run_id) == [container], "the orphan container still runs"
        if with_child:
            assert os.path.exists(f"/proc/{child_pid}"), "the runner's child outlives it"

        # The restart: the single startup sequence, holding the lock, before any work.
        writer = EventWriter(layout=StorageLayout(data), audit_key=key, redactor=str)
        runs = Runs(run_id)
        try:
            outcome = run_startup(
                data_dir=data, reaper=make_exempt_sandbox(docker_session.settings),
                ledger_reader=writer.index, state_store=writer.state_store, event_sink=writer,
                runs=runs, stop_file=data / "STOP", host_stop_file=tmp_path / "host" / "STOP",
            )  # fmt: skip
            try:
                assert outcome.ok, outcome.result.errors
                assert outcome.lock.held
                with pytest.raises(RunnerLocked):
                    acquire_runner_lock(data)  # a second runner refuses (L-I11)
                assert _labelled(docker_rig, run_id) == [], "reaped before any work"
                assert len(outcome.result.containers_reaped) >= 1
                assert runs.recovered and runs.recovered[0][0] == run_id
                assert [e.idempotency_key for e in outcome.result.in_doubt] == [
                    f"open_pr:k12:{run_id}"
                ]
                system = [
                    json.loads(raw)
                    for raw in writer.layout.system_trace_path.read_text().splitlines()
                    if raw.strip()
                ]
                types = [e["type"] for e in system]
                assert types == ["ledger.in_doubt", "startup.reconciled"]
                assert system[-1]["data"]["runs_interrupted"] == [run_id]
                print(
                    f"SCRIPTED K12 ({'child alive' if with_child else 'no child'}): reaped "
                    f"{len(outcome.result.containers_reaped)}, IN_DOUBT "
                    f"{len(outcome.result.in_doubt)}, interrupted {len(runs.recovered)}"
                )
            finally:
                outcome.lock.release()
        finally:
            writer.close()
    finally:
        if runner.poll() is None:
            os.kill(runner.pid, signal.SIGKILL)
            runner.wait(timeout=30)
        if child_pid:
            try:
                os.kill(child_pid, signal.SIGKILL)  # the test's own grandchild, by PID
            except ProcessLookupError:
                pass
        leftovers = _labelled(docker_rig, run_id)
        if leftovers:
            docker_rig.docker("rm", "--force", *leftovers)
