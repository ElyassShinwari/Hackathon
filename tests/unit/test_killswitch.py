# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Kill switch v0 (P2-16): unit tests against fakes of the P2-02 interfaces (13 §2 L30).

P2-03 (StateStore, EventSink, LedgerReader), P2-05a (label kill), P2-06a (the gate) and P2-08
(the orchestrator) are built in parallel, so they are test doubles here. Every timing below
is a measurement of this test run, with fakes: scripted, never the G2 figure (05 §1 rule 3).
"""

from __future__ import annotations

import asyncio
import fcntl
import json
import os
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

import pytest

from sentinel.audit.writer import EventWriter
from sentinel.config import Settings, load_settings, load_stop_settings
from sentinel.domain.actions import ToolName
from sentinel.domain.common import Actor, Provenance, Requester, new_ulid, utc_now
from sentinel.domain.events import (
    EventDraft,
    EventScope,
    EventType,
    KillCompletedData,
    LedgerEventData,
    RunOutcomeData,
    WriteResult,
    WriteStatus,
)
from sentinel.domain.evidence import LedgerAction, LedgerEntry, LedgerStatus
from sentinel.domain.policy import Decision, GateStage, PolicyDecision, RuleOutcome
from sentinel.domain.run import (
    CancellationToken,
    KillChannel,
    KillFlag,
    KillScope,
    KillSwitchRecord,
    Outcome,
    RunState,
)
from sentinel.domain.sandbox import ContainerScope, LabelKillReport
from sentinel.killswitch import (
    KILL_RECORD_WAIT_S,
    KILLABLE_POPEN_KWARGS,
    STOP_FILE_POLL_S,
    KillEngaged,
    KillSwitch,
    KillSwitchUnavailable,
    ProcessGroupRegistry,
    RunRegistration,
    arm,
    current,
    refuse_if_stopped,
)
from sentinel.killswitch.kill_path import KEPT_WORKTREE_PREFIX, STEP_NAMES, Dependencies
from sentinel.killswitch.reconciler import reconcile_startup
from sentinel.killswitch.stop_request import (
    REASON_WITHHELD,
    STOP_FILE_MAX_BYTES,
    execute_stop,
    read_stop_file,
    stop_file_present,
    stop_request,
)
from sentinel.sandbox.worktree import RUN_DIR_PREFIX
from sentinel.storage.layout import StorageLayout
from sentinel.wiring import open_state_store

REPO_ROOT = Path(__file__).resolve().parents[2]

#: Scheduling tolerance on top of the fixed 200 ms bound (K14 clause), stated as required.
K14_TOLERANCE_S = 0.05
#: Tolerance on top of the 250 ms STOP-file target, for a loaded CI runner.
SEEN_TOLERANCE_MS = 100
DONE_TIMEOUT_S = 5.0


# --- Fakes of the P2-02 interfaces ------------------------------------------------------------------


class FakeStateStore:
    """StateStore double: engaging always wins; optional block or failure on engage/read."""

    def __init__(self) -> None:
        self.record: KillSwitchRecord | None = None
        self.block: threading.Event | None = None
        self.engage_error: Exception | None = None
        self.read_error: Exception | None = None
        self.engaged_at_mono: list[int] = []
        self.on_engage: list[object] = []
        self._lock = threading.Lock()

    def read_kill_switch(self) -> KillSwitchRecord | None:
        if self.read_error is not None:
            raise self.read_error
        with self._lock:
            return self.record

    def engage_kill(self, record: KillSwitchRecord) -> None:
        for hook in self.on_engage:
            hook()  # type: ignore[operator]
        if self.block is not None:
            self.block.wait(10)
        if self.engage_error is not None:
            raise self.engage_error
        with self._lock:
            self.record = record
            self.engaged_at_mono.append(time.monotonic_ns())


class FakeSink:
    """EventSink double: per-trace gap-free seq; a closed run trace refuses writes with the
    `trace_closed` error class; an optional block holds every write (the K14 writer hook)."""

    def __init__(self) -> None:
        self.block: threading.Event | None = None
        self.events: list[tuple[str, int, EventDraft]] = []
        self.closed: dict[str, Outcome] = {}
        self._seq: dict[str, int] = defaultdict(int)
        self._lock = threading.Lock()

    def write(self, draft: EventDraft) -> WriteResult:
        if self.block is not None:
            self.block.wait(10)
        key = "system" if draft.scope is EventScope.SYSTEM else str(draft.run_id)
        with self._lock:
            if key in self.closed:
                return WriteResult(status=WriteStatus.FAILED, error_class="trace_closed")
            self._seq[key] += 1
            self.events.append((key, self._seq[key], draft))
            return WriteResult(status=WriteStatus.PERSISTED, seq=self._seq[key], hash="a" * 64)

    def close_run(self, run_id: str, outcome: Outcome) -> WriteResult:
        if self.block is not None:
            self.block.wait(10)
        with self._lock:
            self.closed[run_id] = outcome
            self._seq[run_id] += 1
            return WriteResult(status=WriteStatus.PERSISTED, seq=self._seq[run_id], hash="b" * 64)

    def types(self, key: str) -> list[EventType]:
        with self._lock:
            return [draft.type for k, _, draft in self.events if k == key]

    def of_type(self, kind: EventType) -> list[EventDraft]:
        with self._lock:
            return [draft for _, _, draft in self.events if draft.type is kind]


class FakeLabelKiller:
    """Label-kill double: records each call with its monotonic time."""

    def __init__(self, containers: tuple[str, ...] = ("c0ffee",)) -> None:
        self.containers = containers
        self.calls: list[tuple[int, ContainerScope]] = []
        self.fail_first = 0
        self.remaining = ()

    def kill_by_label(self, scope: ContainerScope, run_id: str | None = None) -> LabelKillReport:
        self.calls.append((time.monotonic_ns(), scope))
        if self.fail_first > 0:
            self.fail_first -= 1
            raise TimeoutError("docker CLI timed out")
        return LabelKillReport(
            scope=scope,
            killed=self.containers,
            remaining=tuple(self.remaining),
            duration_seconds=0.001,
        )


class FakeLedger:
    def __init__(self, intents: tuple[LedgerEntry, ...] = ()) -> None:
        self.intents = intents
        self.error: Exception | None = None

    def open_intents(self) -> tuple[LedgerEntry, ...]:
        if self.error is not None:
            raise self.error
        return self.intents

    def entries_for_run(self, run_id: str) -> tuple[LedgerEntry, ...]:
        """P4-02: the kill report also lists the affected runs' COMMITTED entries (KS-I4)."""
        if self.error is not None:
            raise self.error
        return tuple(e for e in self.intents if e.run_id == run_id)


def gate_step2(flag: KillFlag, token: CancellationToken, run_id: str) -> PolicyDecision | None:
    """Double of gate step 2 (POL-18; 03 §3.1): the decision P2-06a writes when the flag or
    the token is set. P2-06a's real gate replaces it at integration."""
    if not (flag.is_engaged() or token.is_cancelled()):
        return None
    return PolicyDecision(
        decision=Decision.DENY,
        stage=GateStage.KILL,
        run_id=run_id,
        state=RunState.REPRODUCING,
        requester=Requester.MODEL,
        action=ToolName.REPO_READ,
        model_supplied=frozenset({"path"}),
        rules=(RuleOutcome(rule_id="POL-18", outcome=Decision.DENY, detail="kill switch"),),
        full_reason="kill switch engaged",
        short_reason="kill switch engaged",
        counted=False,
        code_derived_deny=False,
    )


def ledger_intent(run_id: str) -> LedgerEntry:
    now = utc_now()
    return LedgerEntry(
        run_id=run_id,
        action=LedgerAction.PUSH_BRANCH,
        target=f"sentinel/{new_ulid()}",
        idempotency_key=f"push:{run_id}",
        status=LedgerStatus.INTENT,
        created_at=now,
        updated_at=now,
    )


class Harness:
    def __init__(self, tmp_path: Path, worktree_root: Path | None = None) -> None:
        self.data_dir = tmp_path / "data"
        self.data_dir.mkdir(mode=0o700)
        self.stop_file = self.data_dir / "STOP"
        self.report_dir = self.data_dir / "reports"
        self.store = FakeStateStore()
        self.sink = FakeSink()
        self.killer = FakeLabelKiller()
        self.ledger = FakeLedger()
        self.exits: list[int] = []
        self.switch = KillSwitch(
            stop_file=self.stop_file,
            state_store=self.store,
            event_sink=self.sink,
            label_killer=self.killer,
            ledger_reader=self.ledger,
            report_dir=self.report_dir,
            signal_exit_grace_s=0.05,
            exit_fn=self.exits.append,
            worktree_root=worktree_root,
        )
        self.run_id = new_ulid()
        self.token = CancellationToken()
        self.state = RunState.REPRODUCING
        self.cancel_calls: list[int] = []

    def register(self, provenance: Provenance = Provenance.SCRIPTED) -> None:
        self.switch.register_run(
            RunRegistration(
                run_id=self.run_id,
                token=self.token,
                current_state=lambda: self.state,
                cancel_tasks=lambda: self.cancel_calls.append(time.monotonic_ns()),
                provenance=provenance,
            )
        )

    def deps(self) -> Dependencies:
        return Dependencies(
            state_store=self.store,
            event_sink=self.sink,
            label_killer=self.killer,
            ledger_reader=self.ledger,
        )

    def assert_invariants(self) -> None:
        """KS-I1, KS-I2, KS-I6 and CANCELLED, the same for every channel (K07)."""
        outcome = self.switch.wait_done(DONE_TIMEOUT_S)
        assert outcome is not None, "the kill path did not finish"
        assert self.switch.flag.is_engaged() and self.token.is_cancelled()
        decision = gate_step2(self.switch.flag, self.token, self.run_id)
        assert decision is not None and decision.decision is Decision.DENY
        assert decision.deciding_rule_ids == {"POL-18"} and decision.stage is GateStage.KILL
        assert self.store.record is not None and self.store.record.engaged
        assert self.killer.calls and outcome.containers is not None
        assert not outcome.containers.remaining
        assert self.cancel_calls, "step 3 did not signal the run"
        (run_outcome,) = self.sink.of_type(EventType.RUN_OUTCOME)
        payload = run_outcome.payload()
        assert isinstance(payload, RunOutcomeData) and payload.outcome is Outcome.CANCELLED
        assert self.sink.closed == {self.run_id: Outcome.CANCELLED}
        assert outcome.report_path is not None and outcome.report_path.is_file()
        # `stop` writes its own kill.completed too (CLI channel); this is the kill thread's.
        (completed,) = [
            d for d in self.sink.of_type(EventType.KILL_COMPLETED) if "kill thread" in d.summary
        ]
        timings = KillCompletedData.model_validate(completed.data).steps
        assert tuple(t.step for t in timings) == STEP_NAMES
        assert all(t.ok for t in timings), timings


@pytest.fixture(autouse=True)
def _short_label_kill_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    """The L210 bounded retry keeps sweeping for 3 s when the real label kill refuses (no
    instance ID in a test data directory); 0.2 s keeps these unit tests fast."""
    from sentinel.killswitch import kill_path

    monkeypatch.setattr(kill_path, "LABEL_KILL_DEADLINE_S", 0.2)


@pytest.fixture
def h(tmp_path: Path):
    harness = Harness(tmp_path)
    yield harness
    harness.switch.shutdown()


# --- Constants (13 §2 L29; 04 §7) ----------------------------------------------------------------------


def test_bounds_are_fixed_constants_and_not_config_keys() -> None:
    assert KILL_RECORD_WAIT_S == 0.200
    assert 0 < STOP_FILE_POLL_S <= 0.25
    names = " ".join(Settings.model_fields)
    assert "poll" not in names and "kill" not in names
    with pytest.raises(ValueError):
        KillSwitch(
            stop_file=Path("STOP"),
            state_store=FakeStateStore(),
            event_sink=FakeSink(),
            label_killer=FakeLabelKiller(),
            ledger_reader=FakeLedger(),
            report_dir=Path("r"),
            poll_s=0.3,
        )


# --- (a) STOP file -> flag, and the next gate call is DENIED with POL-18 (KS-I1) ------------------


def test_stop_file_sets_flag_and_next_gate_call_is_denied(h: Harness) -> None:
    h.register()
    h.switch.start()
    assert gate_step2(h.switch.flag, h.token, h.run_id) is None
    h.stop_file.touch()
    outcome = h.switch.wait_done(DONE_TIMEOUT_S)
    assert outcome is not None
    assert outcome.request.channel is KillChannel.STOP_FILE
    assert outcome.request.time_source == "the STOP file's mtime"
    # Detection time recorded; target <= 250 ms (04 §7), tolerance stated above.
    assert outcome.seen_ms <= 250 + SEEN_TOLERANCE_MS
    assert "request seen at" in outcome.steps["gate_closed"].detail
    h.assert_invariants()


# --- (b) The system trace shows the seven steps in order, with latencies (KS-I6) -------------------


def test_trace_shows_the_steps_in_order_with_latencies(h: Harness) -> None:
    h.ledger.intents = (ledger_intent(h.run_id),)
    h.register()
    h.switch.start()
    h.switch.request(KillChannel.CLI, Actor.OPERATOR, "test stop")
    h.assert_invariants()
    assert h.sink.types("system") == [
        EventType.KILL_REQUESTED,
        EventType.KILL_ACKNOWLEDGED,
        EventType.LEDGER_IN_DOUBT,
        EventType.KILL_COMPLETED,
    ]
    assert h.sink.types(h.run_id) == [
        EventType.STATE_TRANSITION,
        EventType.RUN_OUTCOME,
        EventType.REPORT_WRITTEN,
    ]
    (in_doubt,) = h.sink.of_type(EventType.LEDGER_IN_DOUBT)
    assert LedgerEventData.model_validate(in_doubt.data).entry.status is LedgerStatus.IN_DOUBT
    (completed,) = h.sink.of_type(EventType.KILL_COMPLETED)
    data = KillCompletedData.model_validate(completed.data)
    at = [t.at_ms for t in data.steps]
    assert None not in at and at == sorted(at)
    assert "scripted" in data.measured_how
    outcome = h.switch.outcome
    assert outcome is not None and outcome.ok
    text = outcome.report_path.read_text() if outcome.report_path else ""
    for name in STEP_NAMES[:-1]:
        assert name in text
    assert "IN_DOUBT" in text and h.run_id in text and "[scripted]" in text
    mode = stat.S_IMODE(outcome.report_path.stat().st_mode) if outcome.report_path else 0
    assert mode == 0o600


# --- (c) K14 clause: a blocked writer delays step 3 by at most 200 ms --------------------------------


@pytest.mark.parametrize("blocked", ["state_store", "event_writer"])
def test_k14_blocked_writer_step3_starts_within_200_ms(h: Harness, blocked: str) -> None:
    hold = threading.Event()
    if blocked == "state_store":
        h.store.block = hold
    else:
        h.sink.block = hold
    h.register()
    h.switch.start()
    try:
        h.switch.request(KillChannel.CLI, Actor.OPERATOR, "test stop")
        outcome = h.switch.wait_done(DONE_TIMEOUT_S)
        assert outcome is not None
        waited_s = (outcome.step3_started_mono_ns - outcome.step2_started_mono_ns) / 1e9
        assert waited_s <= KILL_RECORD_WAIT_S + K14_TOLERANCE_S, waited_s
        # P4-02 K10 fix: the kill is acknowledged on the durable small-file record, so a
        # blocked SQLite record or event writer no longer holds step 3 for 200 ms.
        assert outcome.steps["record_persisted"].ok and outcome.record_persisted
        assert h.cancel_calls and h.killer.calls, "steps 3 and 4 must still run"
        assert h.switch.flag.is_engaged() and h.token.is_cancelled()
        assert "not confirmed in time" in outcome.report_text  # the blocked part is named
        assert outcome.report_path is not None and outcome.report_path.is_file()
    finally:
        hold.set()
    # Once the writer frees up, the queued writes land in order and the trace is closed.
    deadline = time.monotonic() + DONE_TIMEOUT_S
    while h.run_id not in h.sink.closed and time.monotonic() < deadline:
        time.sleep(0.01)
    assert h.sink.closed == {h.run_id: Outcome.CANCELLED}
    assert h.sink.types(h.run_id) == [
        EventType.STATE_TRANSITION,
        EventType.RUN_OUTCOME,
        EventType.REPORT_WRITTEN,
    ]
    assert h.store.record is not None and h.store.record.engaged


def test_k14_with_p2_03_writer_whose_trace_lock_is_held(tmp_path: Path) -> None:
    """K14 against P2-03's real writer: another holder keeps the system trace's OS lock; the
    record still lands in SQLite, step 3 starts within 200 ms, and the queued events land in
    order once the lock is free."""
    layout = StorageLayout(tmp_path / "data")
    writer = EventWriter(
        layout=layout, audit_key=secrets.token_hex(32), redactor=str, lock_timeout_s=5.0
    )
    lock_path = layout.system_trace_path.with_name(layout.system_trace_path.name + ".lock")
    holder = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(holder, fcntl.LOCK_EX)
    switch = KillSwitch(
        stop_file=tmp_path / "data" / "STOP",
        state_store=writer.state_store,
        event_sink=writer,
        label_killer=FakeLabelKiller(),
        ledger_reader=writer.index,
        report_dir=tmp_path / "data" / "reports",
        exit_fn=lambda code: None,
    )
    switch.start()
    try:
        switch.request(KillChannel.CLI, Actor.OPERATOR, "held writer lock")
        outcome = switch.wait_done(DONE_TIMEOUT_S)
        assert outcome is not None
        waited_s = (outcome.step3_started_mono_ns - outcome.step2_started_mono_ns) / 1e9
        assert waited_s <= KILL_RECORD_WAIT_S + K14_TOLERANCE_S, waited_s
        assert switch.flag.is_engaged() and outcome.steps["record_persisted"].ok
        record = writer.state_store.read_kill_switch()
        assert record is not None and record.engaged  # SQLite, not behind the trace lock
    finally:
        fcntl.flock(holder, fcntl.LOCK_UN)
        os.close(holder)
        switch.shutdown()
    deadline = time.monotonic() + DONE_TIMEOUT_S
    lines: list[str] = []
    while time.monotonic() < deadline:
        if layout.system_trace_path.exists():
            lines = layout.system_trace_path.read_text().splitlines()
            if len(lines) >= 3:
                break
        time.sleep(0.02)
    types = [json.loads(line)["type"] for line in lines]
    assert types == ["kill.requested", "kill.acknowledged", "kill.completed"]
    writer.close()


def test_a_crashing_step_does_not_stop_the_later_steps(h: Harness) -> None:
    class BrokenKiller:
        def kill_by_label(self, scope: ContainerScope, run_id: str | None = None) -> object:
            return None  # not a LabelKillReport: step 4 crashes on it

    h.switch._path._label_killer = BrokenKiller()  # type: ignore[assignment]
    h.register()
    h.switch.start()
    h.switch.request(KillChannel.CLI, Actor.OPERATOR, "test stop")
    outcome = h.switch.wait_done(DONE_TIMEOUT_S)
    assert outcome is not None and not outcome.steps["containers_killed"].ok
    assert "step crashed: AttributeError" in outcome.steps["containers_killed"].detail
    assert h.sink.closed == {h.run_id: Outcome.CANCELLED}
    assert outcome.steps["report_written"].ok and outcome.report_path is not None


def test_k14_failing_record_write_is_reported_and_the_kill_goes_on(h: Harness) -> None:
    h.store.engage_error = OSError("disk full")
    h.register()
    h.switch.start()
    h.switch.request(KillChannel.CLI, Actor.OPERATOR, "test stop")
    outcome = h.switch.wait_done(DONE_TIMEOUT_S)
    # The kill record is durable as a small file first (K10 fix); the failing SQLite copy is
    # named, and the marker stays so the next startup re-engages the global kill (L-I15).
    assert outcome is not None and outcome.record_persisted
    assert "SQLite kill record not persisted: OSError" in outcome.report_text
    assert h.killer.calls and h.sink.closed == {h.run_id: Outcome.CANCELLED}
    (ack,) = h.sink.of_type(EventType.KILL_ACKNOWLEDGED)
    assert ack.data["record_persisted"] is True
    from sentinel.killswitch.reconciler import kill_markers

    assert kill_markers(h.data_dir), "the marker is kept while the SQLite record is missing"


# --- (f) start refuses while the flag or the STOP file is set --------------------------------------


def test_start_guard_refuses_while_stopped(tmp_path: Path) -> None:
    store = FakeStateStore()
    stop_file = tmp_path / "STOP"
    refuse_if_stopped(stop_file=stop_file, state_store=store)  # clean: no exception
    stop_file.touch()
    with pytest.raises(KillEngaged, match="STOP file"):
        refuse_if_stopped(stop_file=stop_file, state_store=store)
    stop_file.unlink()
    store.record = KillSwitchRecord(
        scope=KillScope.GLOBAL,
        engaged=True,
        reason="x",
        actor=Actor.OPERATOR,
        channel=KillChannel.CLI,
        engaged_at=utc_now(),
    )
    with pytest.raises(KillEngaged, match="engaged"):
        refuse_if_stopped(stop_file=stop_file, state_store=store)
    store.record, store.read_error = None, RuntimeError("database is locked")
    with pytest.raises(KillEngaged, match="cannot be read"):
        refuse_if_stopped(stop_file=stop_file, state_store=store)


def test_registration_after_the_kill_is_refused(h: Harness) -> None:
    h.switch.start()
    h.switch.request(KillChannel.CLI, Actor.OPERATOR, "test stop")
    assert h.switch.wait_done(DONE_TIMEOUT_S) is not None
    with pytest.raises(KillEngaged):
        h.register()
    assert h.token.is_cancelled()


# --- K07: CLI, STOP-file and signal channels give the same invariants ------------------------------


@pytest.mark.parametrize("channel", ["cli", "stop_file", "sigint", "sigterm"])
def test_k07_every_channel_gives_the_same_invariants(h: Harness, channel: str) -> None:
    h.register()
    h.switch.start()
    if channel == "cli":
        report = execute_stop(
            "operator stop",
            Actor.OPERATOR,
            ContainerScope.INSTANCE,
            stop_file=h.stop_file,
            deps=h.deps(),
        )
        assert report.flag_persisted and report.stop_file_written and not report.errors
        h.assert_invariants()
        outcome = h.switch.outcome
        assert outcome is not None and outcome.request.channel is KillChannel.CLI
        assert outcome.request.time_source.startswith("the STOP file's content")
        # The operator's free text reaches only the sink (redacted, L64), never the report.
        assert "operator stop" not in outcome.report_text
    elif channel == "stop_file":
        h.stop_file.write_text("")
        h.assert_invariants()
    else:
        signum = signal.SIGINT if channel == "sigint" else signal.SIGTERM
        before = signal.getsignal(signum)
        h.switch.install_signal_handlers()
        try:
            signal.raise_signal(signum)
            h.assert_invariants()
            deadline = time.monotonic() + DONE_TIMEOUT_S
            while not h.exits and time.monotonic() < deadline:
                time.sleep(0.01)
            assert h.exits == [128 + signum], "kill path, then exit (04 §7)"
        finally:
            h.switch.restore_signal_handlers()
        assert signal.getsignal(signum) == before


# --- K01 with a scripted in-flight model call -------------------------------------------------------


def test_k01_kill_during_an_in_flight_model_call_cancels_it(h: Harness) -> None:
    """K01 (scripted, against fakes): the in-flight call is cancelled through the loop, the
    next tool call is DENIED by POL-18, and the run ends CANCELLED. P2-08 re-proves it with the
    real orchestrator and P2-04's scripted model."""
    h.switch.start()
    executed: list[str] = []

    async def run() -> bool:
        loop = asyncio.get_running_loop()
        started = asyncio.Event()

        async def scripted_model_call() -> str:
            started.set()
            await asyncio.sleep(30)
            return "tool_use: repo_read"

        task = loop.create_task(scripted_model_call())
        h.switch.register_run(
            RunRegistration(
                run_id=h.run_id,
                token=h.token,
                current_state=lambda: RunState.REPRODUCING,
                cancel_tasks=lambda: loop.call_soon_threadsafe(task.cancel),
                provenance=Provenance.SCRIPTED,
            )
        )
        await started.wait()
        threading.Timer(0.05, h.stop_file.touch).start()
        try:
            await task
        except asyncio.CancelledError:
            cancelled = True
        else:
            cancelled = False
        if gate_step2(h.switch.flag, h.token, h.run_id) is None:
            executed.append("repo_read")
        return cancelled

    assert asyncio.run(run()) is True
    assert executed == []
    assert h.switch.wait_done(DONE_TIMEOUT_S) is not None
    (run_outcome,) = h.sink.of_type(EventType.RUN_OUTCOME)
    assert run_outcome.data["outcome"] == "CANCELLED"


# --- Persisted-flag channel and its fail-closed read -------------------------------------------------


def test_flag_set_by_another_process_triggers_the_kill(h: Harness) -> None:
    h.register()
    h.switch.start()
    h.store.record = KillSwitchRecord(
        scope=KillScope.GLOBAL,
        engaged=True,
        reason="stopped elsewhere",
        actor=Actor.OPERATOR,
        channel=KillChannel.CLI,
        engaged_at=utc_now(),
    )
    h.assert_invariants()
    outcome = h.switch.outcome
    assert outcome is not None and outcome.request.channel is KillChannel.CLI
    assert outcome.request.reason == "stopped elsewhere"


def test_unreadable_kill_record_counts_as_engaged(h: Harness) -> None:
    h.store.read_error = RuntimeError("database disk image is malformed")
    h.register()
    h.switch.start()
    outcome = h.switch.wait_done(DONE_TIMEOUT_S)
    assert outcome is not None and outcome.request.channel is KillChannel.WATCHDOG
    assert h.switch.flag.is_engaged() and h.token.is_cancelled()


# --- Runs that already ended, label-kill retries, IN_DOUBT failures --------------------------------


def test_an_ended_run_is_never_overwritten_with_cancelled(h: Harness) -> None:
    h.state = RunState.ENDED
    h.register()
    h.switch.start()
    h.switch.request(KillChannel.CLI, Actor.OPERATOR, "test stop")
    outcome = h.switch.wait_done(DONE_TIMEOUT_S)
    assert outcome is not None and outcome.runs[0].detail == "already ended"
    assert h.sink.of_type(EventType.RUN_OUTCOME) == [] and h.sink.closed == {}


def test_a_closed_trace_is_not_overwritten(h: Harness) -> None:
    h.register()
    h.sink.closed[h.run_id] = Outcome.FIXED  # the run ended FIXED just before the kill
    h.switch.start()
    h.switch.request(KillChannel.CLI, Actor.OPERATOR, "test stop")
    outcome = h.switch.wait_done(DONE_TIMEOUT_S)
    assert outcome is not None and outcome.runs[0].detail == "already ended"
    assert h.sink.closed == {h.run_id: Outcome.FIXED}


def test_label_kill_is_retried_once_and_remaining_containers_fail_the_step(h: Harness) -> None:
    h.killer.fail_first = 1
    h.switch.start()
    h.switch.request(KillChannel.CLI, Actor.OPERATOR, "test stop")
    outcome = h.switch.wait_done(DONE_TIMEOUT_S)
    assert outcome is not None and outcome.steps["containers_killed"].ok
    assert len(h.killer.calls) == 2


def test_remaining_containers_are_reported(h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    from sentinel.killswitch import kill_path

    monkeypatch.setattr(kill_path, "LABEL_KILL_DEADLINE_S", 0.2)  # keep the bounded retry short
    h.killer.remaining = ("deadbeef",)
    h.switch.start()
    h.switch.request(KillChannel.CLI, Actor.OPERATOR, "test stop")
    outcome = h.switch.wait_done(DONE_TIMEOUT_S)
    assert outcome is not None and not outcome.steps["containers_killed"].ok
    assert "containers remaining: deadbeef" in outcome.report_text


def test_unreadable_ledger_is_reported_as_unknown(h: Harness) -> None:
    h.ledger.error = RuntimeError("locked")
    h.switch.start()
    h.switch.request(KillChannel.CLI, Actor.OPERATOR, "test stop")
    outcome = h.switch.wait_done(DONE_TIMEOUT_S)
    assert outcome is not None and not outcome.steps["in_doubt_reported"].ok
    assert "unknown: the ledger could not be read" in outcome.report_text


# --- stop_request and the STOP file --------------------------------------------------------------------


def test_stop_request_refuses_the_run_scope_before_any_effect(tmp_path: Path) -> None:
    settings = SimpleNamespace(stop_file=tmp_path / "STOP", data_dir=tmp_path)
    with pytest.raises(ValueError, match="P4-02"):
        stop_request("x", Actor.OPERATOR, ContainerScope.RUN, settings=settings)
    assert not (tmp_path / "STOP").exists()


def test_r2_08_the_stop_file_is_written_before_any_dependency_is_built(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = SimpleNamespace(stop_file=tmp_path / "STOP", data_dir=tmp_path)
    seen: list[bool] = []

    def boom(*args: object, **kwargs: object) -> Dependencies:
        seen.append((tmp_path / "STOP").exists())
        raise RuntimeError("every factory raises")

    monkeypatch.setattr("sentinel.killswitch.stop_request.load_dependencies", boom)
    with pytest.raises(RuntimeError):
        stop_request("x", Actor.OPERATOR, settings=settings)
    assert seen == [True]
    assert read_stop_file(tmp_path / "STOP") is not None


def real_settings(tmp_path: Path) -> Settings:
    """Real settings over a temporary project, data directory and host directories."""
    root = tmp_path / "project"
    root.mkdir()
    shutil.copy(REPO_ROOT / "sentinel.toml", root / "sentinel.toml")
    shutil.copy(REPO_ROOT / ".gitignore", root / ".gitignore")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    environ = {name: str(tmp_path / name.lower()) for name in ("HOME", "XDG_STATE_HOME")}
    environ["XDG_CACHE_HOME"] = str(tmp_path / "cache")
    return load_settings(root, environ=environ)


def test_stop_request_with_the_real_state_store_and_missing_parts(tmp_path: Path) -> None:
    """With P2-03's real StateStore the flag is persisted in SQLite. Parts that cannot start in
    this bare data directory are reported (14 L80): the event sink has no audit key, and the
    real label kill (P2-05a, wired by the lead) has no readable instance ID, so it refuses
    instead of sweeping. `stop` never succeeds silently, and the STOP file is still written."""
    settings = real_settings(tmp_path)
    report = stop_request("operator stop", Actor.OPERATOR, settings=settings)
    assert report.stop_file_written and report.flag_persisted
    assert any("make_event_sink" in e for e in report.errors)
    assert any("label kill failed: InstanceIdUnavailable" in e for e in report.errors)
    content = read_stop_file(settings.stop_file)
    assert content is not None and content.channel is KillChannel.CLI
    assert content.actor is Actor.OPERATOR
    assert "operator stop" not in settings.stop_file.read_text()  # free text only via the sink
    assert stat.S_IMODE(settings.stop_file.stat().st_mode) == 0o600
    store = open_state_store(settings)  # another connection: what a run process would see
    record = store.read_kill_switch()
    assert record is not None and record.engaged and record.channel is KillChannel.CLI
    with pytest.raises(KillEngaged):
        refuse_if_stopped(stop_file=settings.stop_file, state_store=store)
    settings.stop_file.unlink()
    with pytest.raises(KillEngaged, match="kill is engaged"):
        refuse_if_stopped(stop_file=settings.stop_file, state_store=store)


def test_stop_request_production_path_with_an_audit_key(tmp_path: Path) -> None:
    """With an audit key (generated at runtime) the production sink is P2-03's writer with
    P2-06c's redactor: `stop` writes its kill events to the real system trace, and only the
    label kill (P2-05a) is still missing."""
    root = tmp_path / "project"
    settings = real_settings(tmp_path)
    env = root / ".env"
    env.write_text(f"SENTINEL_AUDIT_KEY={secrets.token_hex(32)}\n", encoding="utf-8")
    env.chmod(0o600)
    settings = load_settings(root, environ={"HOME": str(tmp_path / "home")})
    report = stop_request("operator stop", Actor.OPERATOR, settings=settings)
    assert report.stop_file_written and report.flag_persisted
    assert [
        e for e in report.errors if "label kill" not in e and "make_label_killer" not in e
    ] == []
    trace = StorageLayout(settings.data_dir).system_trace_path
    types = [json.loads(line)["type"] for line in trace.read_text().splitlines()]
    assert types == ["kill.requested", "kill.acknowledged", "kill.completed"]


def test_stop_writes_file_then_record_then_kills_containers(h: Harness) -> None:
    order: list[str] = []
    h.store.on_engage.append(lambda: order.append(f"engage:stop_file={h.stop_file.exists()}"))
    original = h.killer.kill_by_label

    def killer(scope: ContainerScope, run_id: str | None = None) -> LabelKillReport:
        order.append("kill_by_label")
        return original(scope, run_id)

    h.killer.kill_by_label = killer  # type: ignore[method-assign]
    report = execute_stop(
        "x", Actor.OPERATOR, ContainerScope.ALL_INSTANCES, stop_file=h.stop_file, deps=h.deps()
    )
    assert order == ["engage:stop_file=True", "kill_by_label"]
    assert report.containers.scope is ContainerScope.ALL_INSTANCES
    assert h.sink.types("system") == [
        EventType.KILL_REQUESTED,
        EventType.KILL_ACKNOWLEDGED,
        EventType.KILL_COMPLETED,
    ]


def test_stop_k14_kill_runs_within_200_ms_and_the_record_still_lands(h: Harness) -> None:
    hold = threading.Event()
    h.store.block = hold
    threading.Timer(0.5, hold.set).start()
    start = time.monotonic_ns()
    report = execute_stop(
        "x", Actor.OPERATOR, ContainerScope.INSTANCE, stop_file=h.stop_file, deps=h.deps()
    )
    first_kill_s = (h.killer.calls[0][0] - start) / 1e9
    assert first_kill_s <= KILL_RECORD_WAIT_S + K14_TOLERANCE_S, first_kill_s
    assert report.flag_persisted and h.store.record is not None
    assert not report.errors


def test_stop_file_checks_fail_closed_and_never_block(tmp_path: Path) -> None:
    fifo = tmp_path / "fifo" / "STOP"
    fifo.parent.mkdir()
    os.mkfifo(fifo)
    start = time.monotonic()
    assert stop_file_present(fifo) and read_stop_file(fifo) is None
    assert time.monotonic() - start < 1.0, "a FIFO named STOP must not block the kill thread"

    link = tmp_path / "link" / "STOP"
    link.parent.mkdir()
    target = tmp_path / "elsewhere.json"
    target.write_text('{"v":1,"requested_at_ns":1,"channel":"cli","actor":"operator"}')
    link.symlink_to(target)
    assert stop_file_present(link) and read_stop_file(link) is None

    big = tmp_path / "big" / "STOP"
    big.parent.mkdir()
    big.write_bytes(b" " * (STOP_FILE_MAX_BYTES + 1))
    assert stop_file_present(big) and read_stop_file(big) is None

    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        if os.access(locked, os.R_OK | os.X_OK):
            pytest.skip("running with privileges that bypass directory permissions")
        assert stop_file_present(locked / "STOP"), "an uncheckable STOP file counts as present"
    finally:
        locked.chmod(0o700)


# --- arm() and current(): never a silent no-op (14 L80) ---------------------------------------------


def test_arm_refuses_without_the_production_parts(tmp_path: Path) -> None:
    before = (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM))
    settings = real_settings(tmp_path)
    with pytest.raises(KillSwitchUnavailable, match="make_event_sink"):  # no audit key here
        arm(settings=settings)
    with pytest.raises(KillSwitchUnavailable):
        current()
    assert (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM)) == before


# --- Startup reconciler ---------------------------------------------------------------------------------


def test_reconcile_startup_reaps_reports_and_fails_closed() -> None:
    run_id = new_ulid()

    class Reaper:
        def reap_startup(self) -> LabelKillReport:
            return LabelKillReport(
                scope=ContainerScope.INSTANCE, killed=("abc123",), duration_seconds=0.01
            )

    store, sink = FakeStateStore(), FakeSink()
    store.read_error = RuntimeError("locked")
    result = reconcile_startup(
        reaper=Reaper(),
        ledger_reader=FakeLedger((ledger_intent(run_id),)),
        state_store=store,
        event_sink=sink,
    )
    assert result.containers_reaped == ("abc123",) and result.kill_engaged
    assert len(result.in_doubt) == 1 and result.in_doubt[0].status is LedgerStatus.IN_DOUBT
    assert sink.types("system") == [EventType.LEDGER_IN_DOUBT, EventType.STARTUP_RECONCILED]
    assert not result.ok and any("kill record" in e for e in result.errors)


# --- P2-12b pass 2, C-02: the kill report anchors the system-trace head (14 L184) ------------------


def test_c02_kill_report_carries_the_system_trace_head_and_verify_checks_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from pydantic import SecretStr

    from sentinel.audit.verify import verify_trace
    from sentinel.config import TraceSettings

    key = secrets.token_hex(32)
    layout = StorageLayout(tmp_path / "data")
    writer = EventWriter(layout=layout, audit_key=key, redactor=str)
    switch = KillSwitch(
        stop_file=tmp_path / "data" / "STOP",
        state_store=writer.state_store,
        event_sink=writer,
        label_killer=FakeLabelKiller(),
        ledger_reader=writer.index,
        report_dir=tmp_path / "data" / "reports",
        exit_fn=lambda code: None,
    )
    switch.start()
    try:
        switch.request(KillChannel.CLI, Actor.OPERATOR, "report head")
        outcome = switch.wait_done(DONE_TIMEOUT_S)
    finally:
        switch.shutdown()
    assert outcome is not None and outcome.report_path is not None
    text = outcome.report_path.read_text()
    (line,) = [x for x in text.splitlines() if x.startswith("system trace head: ")]
    events = [json.loads(x) for x in layout.system_trace_path.read_text().splitlines()]
    by_seq = {e["seq"]: e for e in events}
    _, _, _, _, seq, _, digest = line.split(" ")
    assert by_seq[int(seq)]["hash"] == digest
    assert by_seq[int(seq)]["type"] == "kill.acknowledged"  # read after this kill's records
    settings = SimpleNamespace(
        data_dir=tmp_path / "data", audit_key=SecretStr(key), trace=TraceSettings()
    )
    capsys.readouterr()
    assert verify_trace(settings, None, system=True) == 0
    assert f"Kill report anchor ({outcome.report_path.name}): MATCH" in capsys.readouterr().out
    writer.close()


def test_c02_kill_report_says_when_the_head_is_unknown(h: Harness) -> None:
    h.register()
    h.switch.start()
    h.switch.request(KillChannel.CLI, Actor.OPERATOR, "test stop")
    h.assert_invariants()
    outcome = h.switch.outcome
    assert outcome is not None
    # The FakeSink has no head(): the report says so and never makes one up (CL rule 3).
    assert "system trace head: unknown (not read within the bound)" in outcome.report_text


# --- P2-16 integration items (D18): L207 item 4, R1b-07, P2-16b ------------------------------------


def test_stop_request_redacts_the_reason_before_the_kill_record(tmp_path: Path) -> None:
    """14 L207 item 4: the reason passes through `Redactor.from_settings` before the SQLite
    record is built; no file of the data directory holds the registered value."""
    root = tmp_path / "project"
    real_settings(tmp_path)  # creates the project
    secret = "s-" + secrets.token_hex(16)
    env = root / ".env"
    env.write_text(
        f"ANTHROPIC_API_KEY={secret}\nSENTINEL_AUDIT_KEY={secrets.token_hex(32)}\n",
        encoding="utf-8",
    )
    env.chmod(0o600)
    settings = load_settings(root, environ={"HOME": str(tmp_path / "home")})
    stop_request(f"stop: leaked {secret}", Actor.OPERATOR, settings=settings)
    record = open_state_store(settings).read_kill_switch()
    assert record is not None and record.engaged
    assert secret not in record.reason and record.reason != REASON_WITHHELD
    assert record.reason.startswith("stop: leaked ")
    for path in settings.data_dir.rglob("*"):
        if path.is_file():
            assert secret.encode() not in path.read_bytes(), path


def test_minimal_settings_withhold_the_reason(tmp_path: Path) -> None:
    """With the stop-only settings (D-01) no `.env` value is known: the record keeps nothing."""
    settings = real_settings(tmp_path)
    minimal = load_stop_settings(settings.project_root, environ={"HOME": str(tmp_path / "home")})
    stop_request("operator stop", Actor.OPERATOR, settings=minimal)
    record = open_state_store(minimal).read_kill_switch()
    assert record is not None and record.reason == REASON_WITHHELD


def test_kill_report_lists_kept_worktrees_with_a_warning(tmp_path: Path) -> None:
    """R1b-07 (14 L130): the kill report names the run's kept worktree, with a warning."""
    assert KEPT_WORKTREE_PREFIX == RUN_DIR_PREFIX  # the mirrored name stays the sandbox's
    root = tmp_path / "worktrees"
    h = Harness(tmp_path, worktree_root=root)
    kept = root / f"{RUN_DIR_PREFIX}{h.run_id}"
    kept.mkdir(parents=True)
    try:
        h.register()
        h.switch.start()
        h.switch.request(KillChannel.CLI, Actor.OPERATOR, "test stop")
        outcome = h.switch.wait_done(DONE_TIMEOUT_S)
    finally:
        h.switch.shutdown()
    assert outcome is not None and outcome.kept_worktrees == (str(kept),)
    assert str(kept) in outcome.report_text
    assert "WARNING: do not run" in outcome.report_text


def _alive(pid: int) -> bool:
    """False once the process is gone or a zombie (read-only /proc check)."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except OSError:
        return False
    return fields[0] not in ("Z", "X")


def _parse_child() -> tuple[subprocess.Popen[str], int]:
    """A stand-in parse child in its own process group, with a grandchild in that group."""
    script = (
        "import subprocess, sys, time\n"
        "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "print(g.pid, flush=True)\n"
        "time.sleep(60)\n"
    )
    child = subprocess.Popen(
        [sys.executable, "-I", "-c", script],
        stdout=subprocess.PIPE,
        text=True,
        **KILLABLE_POPEN_KWARGS,
    )
    assert child.stdout is not None
    return child, int(child.stdout.readline())


def test_p2_16b_parse_child_group_is_killed_by_the_kill_path(h: Harness) -> None:
    """15 L-G6: a registered parse child and its descendants die at step 4; a later
    registration is refused and its group killed at once (fail closed)."""
    child, grandchild = _parse_child()
    late: subprocess.Popen[str] | None = None
    try:
        registry = h.switch._path._children
        assert registry is not None
        registry.register(child, "pdf parser (test)")
        h.switch.start()
        h.switch.request(KillChannel.CLI, Actor.OPERATOR, "test stop")
        outcome = h.switch.wait_done(DONE_TIMEOUT_S)
        assert outcome is not None
        assert child.wait(DONE_TIMEOUT_S) == -signal.SIGKILL
        deadline = time.monotonic() + DONE_TIMEOUT_S
        while _alive(grandchild) and time.monotonic() < deadline:
            time.sleep(0.02)
        assert not _alive(grandchild), "a descendant in the child's group survived"
        assert outcome.children_killed == (f"pdf parser (test) (process group {child.pid})",)
        assert "parse process groups killed 1" in outcome.steps["containers_killed"].detail
        late = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"], **KILLABLE_POPEN_KWARGS
        )
        with pytest.raises(KillEngaged):
            registry.register(late, "late parser")
        assert late.wait(DONE_TIMEOUT_S) == -signal.SIGKILL
    finally:
        for process in (child, late):  # only the processes this test started
            if process is not None and process.poll() is None:
                process.kill()
                process.wait(DONE_TIMEOUT_S)


def test_p2_16b_a_child_outside_its_own_group_is_refused() -> None:
    """A child in this process's group cannot be killed by group without killing us: refused."""
    registry = ProcessGroupRegistry()
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        with pytest.raises(ValueError, match="own process group"):
            registry.register(child, "parser without its own group")
        assert registry.kill_all() == ()
    finally:
        child.kill()
        child.wait(DONE_TIMEOUT_S)
    with pytest.raises(ValueError, match="already exited"):
        registry.register(child, "exited parser")
