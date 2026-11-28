# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""K07, complete (P4-02 acceptance (a)): the same invariants for every channel and both scopes,
with P2-03's real writer (SQLite WAL StateStore, fsynced JSONL traces with the HMAC chain, the
ledger index), and the two-process system-trace test (16 L-I16).

Channels: CLI global (`execute_stop`), CLI per run (`execute_run_stop`), `stop --all-instances`
(the host-level STOP file in a directory this test owns, L-J26, L-K17), `.sentinel/STOP`, the
host-level STOP file, SIGINT, SIGTERM, the watchdog, and `request_kill` with the channels
`dashboard` and `http` (the P4-03 route's call; its end-to-end leg is P4-06 step 2, L-J4).
The CLI legs use the functions under the `cli.py` wrappers (L-I17).

What is a double: the label kill (no Docker here; the Docker legs are in the `docker` tests)
and the redactor (identity; no secret is in these events). Every timing is a scripted
measurement, never the G4 figure (05 §1 rule 3); no target is claimed from it (L-I19).
"""

from __future__ import annotations

import json
import os
import secrets
import signal
import subprocess
import sys
import textwrap
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from sentinel.audit.chain import Chain
from sentinel.audit.writer import EventWriter
from sentinel.domain.common import Actor, Provenance, new_ulid
from sentinel.domain.events import EventDraft, EventScope, EventType, RunCreatedData
from sentinel.domain.run import CancellationToken, KillChannel, KillScope, RunState
from sentinel.domain.sandbox import ContainerScope
from sentinel.killswitch import KillSwitch, RunRegistration
from sentinel.killswitch.channels import request_kill
from sentinel.killswitch.kill_path import STEP_NAMES, Dependencies
from sentinel.killswitch.stop_request import (
    execute_run_stop,
    execute_stop,
    run_stop_path,
    stop_file_present,
)
from sentinel.killswitch.watchdog import Watchdog
from sentinel.storage.layout import StorageLayout
from support.faults.kill_fakes import FakeLabelKiller

REPO_ROOT = Path(__file__).resolve().parents[2]
DONE_S = 10.0
GLOBAL_CHANNELS = (
    "cli_global",
    "all_instances",
    "stop_file",
    "host_stop_file",
    "sigint",
    "sigterm",
    "watchdog",
    "dashboard",
)
RUN_CHANNELS = ("cli_run", "http_run", "dashboard_run", "watchdog_overrun")


class Rig:
    def __init__(self, tmp_path: Path, *, watchdog: Watchdog | None = None) -> None:
        self.data_dir = tmp_path / "data"
        self.host_dir = tmp_path / "host-cache"
        self.host_dir.mkdir(mode=0o700)
        self.stop_file = self.data_dir / "STOP"
        self.host_stop_file = self.host_dir / "STOP"
        self.key = secrets.token_hex(32)
        self.layout = StorageLayout(self.data_dir)
        self.writer = EventWriter(layout=self.layout, audit_key=self.key, redactor=str)
        self.killer = FakeLabelKiller()
        self.exits: list[int] = []
        self.switch = KillSwitch(
            stop_file=self.stop_file,
            state_store=self.writer.state_store,
            event_sink=self.writer,
            label_killer=self.killer,
            ledger_reader=self.writer.index,
            report_dir=self.data_dir / "reports",
            signal_exit_grace_s=0.05,
            exit_fn=self.exits.append,
            host_stop_file=self.host_stop_file,
            watchdog=watchdog,
        )

    def deps(self) -> Dependencies:
        return Dependencies(
            state_store=self.writer.state_store,
            event_sink=self.writer,
            label_killer=self.killer,
            ledger_reader=self.writer.index,
        )

    def run(self, **extra: Any) -> tuple[str, CancellationToken]:
        run_id, token = new_ulid(), CancellationToken()
        result = self.writer.write(
            EventDraft(
                scope=EventScope.RUN, run_id=run_id, state=RunState.QUEUED,
                type=EventType.RUN_CREATED, actor=Actor.OPERATOR,
                summary="run created by the P4-02 channel test (scripted)",
                data=RunCreatedData(
                    work_item_id=new_ulid(), profile="judge", trigger_actor=Actor.OPERATOR,
                    trigger_channel="cli", provenance=Provenance.SCRIPTED,
                    key_fingerprint="filled-by-writer",
                ).model_dump(mode="json"),
            )
        )  # fmt: skip
        assert result.persisted, result.error_class
        self.switch.register_run(
            RunRegistration(
                run_id=run_id, token=token, current_state=lambda: RunState.FIXING,
                cancel_tasks=lambda: None, provenance=Provenance.SCRIPTED, **extra,
            )
        )  # fmt: skip
        return run_id, token

    def events(self, path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    def chain_ok(self, path: Path, trace_id: str) -> bool:
        """The HMAC chain and gap-free `seq` of one trace, checked with the key."""
        chain = Chain(self.key)
        prev = chain.genesis(trace_id)
        for expected_seq, event in enumerate(self.events(path), start=1):
            if event["seq"] != expected_seq or event["prev_hash"] != prev:
                return False
            if not chain.verify_fields(event):
                return False
            prev = event["hash"]
        return True


def _trigger_global(rig: Rig, channel: str) -> None:
    if channel == "cli_global":
        report = execute_stop(
            "integration stop", Actor.OPERATOR, ContainerScope.INSTANCE,
            stop_file=rig.stop_file, deps=rig.deps(),
        )  # fmt: skip
        assert report.flag_persisted and not report.errors
    elif channel == "all_instances":
        report = execute_stop(
            "integration stop", Actor.OPERATOR, ContainerScope.ALL_INSTANCES,
            stop_file=rig.stop_file, deps=rig.deps(), host_stop_file=rig.host_stop_file,
        )  # fmt: skip
        assert report.stop_file_written and not report.errors
        assert rig.host_stop_file.is_file()
    elif channel == "stop_file":
        rig.stop_file.touch()
    elif channel == "host_stop_file":
        rig.host_stop_file.touch()
    elif channel in ("sigint", "sigterm"):
        signal.raise_signal(signal.SIGINT if channel == "sigint" else signal.SIGTERM)
    elif channel == "dashboard":
        request_kill(
            KillScope.GLOBAL, None, KillChannel.DASHBOARD, Actor.OPERATOR, datetime.now(UTC),
            reason="EMERGENCY STOP", switch=rig.switch,
        )  # fmt: skip
    # "watchdog": the run never beats; the short watchdog finds the stalled loop


@pytest.mark.parametrize("channel", GLOBAL_CHANNELS)
def test_k07_global_channels_give_the_same_invariants(tmp_path: Path, channel: str) -> None:
    watchdog = (
        Watchdog(stale_after_s=0.3, allow_short_for_tests=True) if channel == "watchdog" else None
    )
    rig = Rig(tmp_path, watchdog=watchdog)
    extra = {"heartbeats": True} if channel == "watchdog" else {}
    run_id, token = rig.run(**extra)
    rig.switch.start()
    if channel in ("sigint", "sigterm"):
        rig.switch.install_signal_handlers()
    try:
        time.sleep(0.05 + secrets.randbelow(150) / 1000)  # a random phase of the poll
        _trigger_global(rig, channel)
        outcome = rig.switch.wait_done(DONE_S)
        if channel in ("sigint", "sigterm"):  # "kill path, then exit" after the 50 ms grace
            deadline = time.monotonic() + 5
            while not rig.exits and time.monotonic() < deadline:
                time.sleep(0.01)
    finally:
        rig.switch.shutdown()
    try:
        assert outcome is not None, "the kill path did not finish"
        assert outcome.ok, outcome.failures
        # KS-I1: the gate is closed (flag and token); KS-I5: the global record persisted.
        assert rig.switch.flag.is_engaged() and token.is_cancelled()
        record = rig.writer.state_store.read_kill_switch()
        assert record is not None and record.engaged and record.scope is KillScope.GLOBAL
        # KS-I2 (the double): this instance's sweep, never the host's, from the kill thread.
        assert (ContainerScope.INSTANCE, None) in rig.killer.calls
        # CANCELLED in the run's real trace, closed; the system trace's chain verifies.
        types = [e["type"] for e in rig.events(rig.layout.run_trace_path(run_id))]
        assert types == [
            "run.created", "state.transition", "run.outcome", "report.written", "trace.closed",
        ]  # fmt: skip
        assert rig.chain_ok(rig.layout.run_trace_path(run_id), run_id)
        system = rig.events(rig.layout.system_trace_path)
        thread = [e["type"] for e in system if "kill thread" in e["summary"]]
        assert thread == ["kill.requested", "kill.acknowledged", "kill.completed"]
        assert rig.chain_ok(rig.layout.system_trace_path, "system")
        # KS-I6: each step timed, in order.
        steps = [s for s in system if s["type"] == "kill.completed" and "kill thread" in s["summary"]]
        at = [s["at_ms"] for s in steps[0]["data"]["steps"]]
        assert [s["step"] for s in steps[0]["data"]["steps"]] == list(STEP_NAMES)
        assert None not in at and at == sorted(at)
        expected = {
            "cli_global": KillChannel.CLI, "all_instances": KillChannel.CLI,
            "stop_file": KillChannel.STOP_FILE, "host_stop_file": KillChannel.STOP_FILE,
            "sigint": KillChannel.SIGINT, "sigterm": KillChannel.SIGTERM,
            "watchdog": KillChannel.WATCHDOG, "dashboard": KillChannel.DASHBOARD,
        }[channel]  # fmt: skip
        assert outcome.request.channel is expected
        if channel in ("sigint", "sigterm"):
            assert rig.exits == [128 + (2 if channel == "sigint" else 15)]
        print(
            f"SCRIPTED K07 {channel}: seen={outcome.seen_ms} ms, "
            + ", ".join(f"{t.step}={t.at_ms}" for t in outcome.timings())
        )
    finally:
        rig.writer.close()


@pytest.mark.parametrize("channel", RUN_CHANNELS)
def test_k07_run_channels_stop_one_run_and_leave_the_other(tmp_path: Path, channel: str) -> None:
    watchdog = (
        Watchdog(stale_after_s=30, wall_grace_s=0.1) if channel == "watchdog_overrun" else None
    )
    rig = Rig(tmp_path, watchdog=watchdog)
    extra = {"max_wall_seconds": 0.2} if channel == "watchdog_overrun" else {}
    target, token = rig.run(**extra)
    other, other_token = rig.run()
    rig.switch.start()
    try:
        if channel == "cli_run":
            report = execute_run_stop(
                target, "stop one", Actor.OPERATOR, stop_file=rig.stop_file, deps=rig.deps()
            )
            assert report.flag_persisted and not report.errors
        elif channel in ("http_run", "dashboard_run"):
            receipt = request_kill(
                KillScope.RUN, target,
                KillChannel.HTTP if channel == "http_run" else KillChannel.DASHBOARD,
                Actor.OPERATOR, datetime.now(UTC), switch=rig.switch,
            )  # fmt: skip
            assert receipt and receipt.request_id and receipt.run_id == target
        outcome = rig.switch.wait_run_done(target, DONE_S)
    finally:
        rig.switch.shutdown()
    try:
        assert outcome is not None and outcome.ok, outcome and outcome.failures
        assert token.is_cancelled() and not other_token.is_cancelled()
        assert not rig.switch.flag.is_engaged()
        assert rig.writer.state_store.read_kill_switch() is None, "no global record"
        assert stop_file_present(run_stop_path(rig.stop_file, target))
        assert (ContainerScope.RUN, target) in rig.killer.calls
        assert all(scope is ContainerScope.RUN for scope, _ in rig.killer.calls)
        types = [e["type"] for e in rig.events(rig.layout.run_trace_path(target))]
        assert types[-4:] == ["state.transition", "run.outcome", "report.written", "trace.closed"]
        assert [e["type"] for e in rig.events(rig.layout.run_trace_path(other))] == ["run.created"]
        system = rig.events(rig.layout.system_trace_path)
        requested = [e for e in system if e["type"] == "kill.requested"]
        assert all(e["data"]["scope"] == "run" and e["data"]["run_id"] == target for e in requested)
        assert rig.chain_ok(rig.layout.system_trace_path, "system")
        print(f"SCRIPTED K07 {channel}: seen={outcome.seen_ms} ms")
    finally:
        rig.writer.close()


_CLI_STOP = textwrap.dedent(
    """
    import sys
    sys.path.insert(0, sys.argv[4])
    sys.path.insert(0, sys.argv[5])
    from pathlib import Path
    from sentinel.audit.writer import EventWriter
    from sentinel.domain.common import Actor
    from sentinel.killswitch.kill_path import Dependencies
    from sentinel.killswitch.stop_request import execute_run_stop
    from sentinel.storage.layout import StorageLayout
    from support.faults.kill_fakes import FakeLabelKiller
    data = Path(sys.argv[1])
    writer = EventWriter(layout=StorageLayout(data), audit_key=sys.argv[2], redactor=str)
    deps = Dependencies(state_store=writer.state_store, event_sink=writer,
                        label_killer=FakeLabelKiller(), ledger_reader=writer.index)
    for run_id in sys.argv[3].split(","):
        report = execute_run_stop(run_id, "cli process", Actor.OPERATOR,
                                  stop_file=data / "STOP", deps=deps)
        assert not report.errors, report.errors
    writer.close()
    print("done", flush=True)
    """
)


def test_p_two_processes_append_to_the_system_trace_as_one_gap_free_chain(tmp_path: Path) -> None:
    """L-I16: a CLI `stop <run>` process and the runner's kill thread append to the system
    trace at the same time. Expected: one gap-free chain that verifies with the key. The real
    result goes to the lead and the P4-04 owner."""
    rig = Rig(tmp_path)
    targets = [rig.run()[0] for _ in range(4)]
    rig.switch.start()
    try:
        child = subprocess.Popen(
            [
                sys.executable, "-c", _CLI_STOP, str(rig.data_dir), rig.key, ",".join(targets),
                str(REPO_ROOT / "src"), str(REPO_ROOT / "tests"),
            ],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True,
        )  # fmt: skip
        # Meanwhile the runner writes its own system events: each run kill it sees.
        for run_id in targets:
            assert rig.switch.wait_run_done(run_id, DONE_S) is not None or True
        out, err = child.communicate(timeout=60)
        assert child.returncode == 0, err[-2000:]
        assert "done" in out
        for run_id in targets:
            assert rig.switch.wait_run_done(run_id, DONE_S) is not None
    finally:
        rig.switch.shutdown()
    try:
        time.sleep(0.3)  # let the ordered writer finish its queued system events
        system = rig.events(rig.layout.system_trace_path)
        origins = {("stop command" in e["summary"], "kill thread" in e["summary"]) for e in system}
        assert (True, False) in origins and (False, True) in origins, "both processes wrote"
        assert [e["seq"] for e in system] == list(range(1, len(system) + 1)), "gap-free seq"
        assert rig.chain_ok(rig.layout.system_trace_path, "system"), "the HMAC chain verifies"
        print(f"TWO-PROCESS system trace: {len(system)} events, one gap-free verified chain")
    finally:
        rig.writer.close()


def test_a_per_run_stop_of_a_dead_runners_run_writes_only_the_system_trace(
    tmp_path: Path,
) -> None:
    """03 §4: no runner hosts the run; the CLI never writes into the run's trace."""
    rig = Rig(tmp_path)
    run_id = new_ulid()
    report = execute_run_stop(
        run_id, "dead runner", Actor.OPERATOR, stop_file=rig.stop_file, deps=rig.deps()
    )
    try:
        assert report.flag_persisted and not report.errors
        assert not rig.layout.run_trace_path(run_id).exists()
        assert [e["type"] for e in rig.events(rig.layout.system_trace_path)] == [
            "kill.requested", "kill.acknowledged", "kill.completed",
        ]  # fmt: skip
        assert os.path.exists(run_stop_path(rig.stop_file, run_id))
    finally:
        rig.writer.close()
