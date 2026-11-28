# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Test doubles of the P2-02 interfaces for the P4-02 kill tests (16 L-I41: P4-02 owns
`tests/support/faults/kill_*.py`). Every timing a test takes with them is a scripted
measurement with fakes, never the G4 figure (05 §1 rule 3)."""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from pathlib import Path

from sentinel.domain.common import Provenance, new_ulid, utc_now
from sentinel.domain.events import EventDraft, EventScope, EventType, WriteResult, WriteStatus
from sentinel.domain.evidence import LedgerAction, LedgerEntry, LedgerStatus
from sentinel.domain.run import CancellationToken, KillSwitchRecord, Outcome, RunState
from sentinel.domain.sandbox import ContainerScope, LabelKillReport
from sentinel.killswitch import KillSwitch, RunRegistration
from sentinel.killswitch.kill_path import Dependencies
from sentinel.killswitch.watchdog import Watchdog


class FakeStateStore:
    """StateStore double: engaging always wins; optional failure on engage or read."""

    def __init__(self) -> None:
        self.record: KillSwitchRecord | None = None
        self.engage_error: Exception | None = None
        self.read_error: Exception | None = None
        self.block: threading.Event | None = None
        self._lock = threading.Lock()

    def read_kill_switch(self) -> KillSwitchRecord | None:
        if self.read_error is not None:
            raise self.read_error
        with self._lock:
            return self.record

    def engage_kill(self, record: KillSwitchRecord) -> None:
        if self.block is not None:
            self.block.wait(10)
        if self.engage_error is not None:
            raise self.engage_error
        with self._lock:
            self.record = record


class FakeSink:
    """EventSink double: per-trace gap-free seq; a closed run trace refuses writes with the
    `trace_closed` error class."""

    def __init__(self) -> None:
        self.events: list[tuple[str, int, EventDraft]] = []
        self.closed: dict[str, Outcome] = {}
        self._seq: dict[str, int] = defaultdict(int)
        self._lock = threading.Lock()

    def write(self, draft: EventDraft) -> WriteResult:
        key = "system" if draft.scope is EventScope.SYSTEM else str(draft.run_id)
        with self._lock:
            if key in self.closed:
                return WriteResult(status=WriteStatus.FAILED, error_class="trace_closed")
            self._seq[key] += 1
            self.events.append((key, self._seq[key], draft))
            return WriteResult(status=WriteStatus.PERSISTED, seq=self._seq[key], hash="a" * 64)

    def close_run(self, run_id: str, outcome: Outcome) -> WriteResult:
        with self._lock:
            self.closed[run_id] = outcome
            self._seq[run_id] += 1
            return WriteResult(status=WriteStatus.PERSISTED, seq=self._seq[run_id], hash="b" * 64)

    def head(self, scope: object, run_id: str | None = None) -> None:
        return None

    def types(self, key: str) -> list[EventType]:
        with self._lock:
            return [draft.type for k, _, draft in self.events if k == key]

    def of_type(self, kind: EventType) -> list[EventDraft]:
        with self._lock:
            return [draft for _, _, draft in self.events if draft.type is kind]


class FakeLabelKiller:
    """Label-kill double: records (scope, run_id) of every call; kills what it was given."""

    def __init__(self, containers: tuple[str, ...] = ("c0ffee",)) -> None:
        self.containers = containers
        self.calls: list[tuple[ContainerScope, str | None]] = []

    def kill_by_label(self, scope: ContainerScope, run_id: str | None = None) -> LabelKillReport:
        self.calls.append((scope, run_id))
        return LabelKillReport(scope=scope, killed=self.containers, duration_seconds=0.001)

    def reap_startup(self) -> LabelKillReport:
        self.calls.append((ContainerScope.INSTANCE, None))
        return LabelKillReport(
            scope=ContainerScope.INSTANCE, killed=self.containers, duration_seconds=0.001
        )


class FakeLedger:
    """LedgerReader double with INTENT and COMMITTED entries, and the run index's `read_run`
    (P2-03's SqliteIndex serves both) over `runs`, the run IDs this data directory holds."""

    def __init__(self, entries: tuple[LedgerEntry, ...] = ()) -> None:
        self.entries = entries
        self.error: Exception | None = None
        self.runs: set[str] = set()

    def read_run(self, run_id: str) -> object | None:
        return object() if run_id in self.runs else None

    def open_intents(self) -> tuple[LedgerEntry, ...]:
        if self.error is not None:
            raise self.error
        return tuple(e for e in self.entries if e.status is LedgerStatus.INTENT)

    def entries_for_run(self, run_id: str) -> tuple[LedgerEntry, ...]:
        if self.error is not None:
            raise self.error
        return tuple(e for e in self.entries if e.run_id == run_id)

    def entry_by_key(self, key: str) -> LedgerEntry | None:
        return next((e for e in self.entries if e.idempotency_key == key), None)


def ledger_entry(
    run_id: str,
    action: LedgerAction,
    status: LedgerStatus,
    *,
    external_ref: str | None = None,
) -> LedgerEntry:
    now = utc_now()
    return LedgerEntry(
        run_id=run_id,
        action=action,
        target=f"sentinel/{run_id.lower()}",
        idempotency_key=f"{action.value}:{run_id}",
        status=status,
        external_ref=external_ref,
        created_at=now,
        updated_at=now,
    )


def write_run_created(writer: object, run_id: str) -> None:
    """Seq 1 of a run's trace, as `create_run` writes it (14 L140, L168), so P2-03's real
    writer accepts the kill path's later run events."""
    from sentinel.domain.common import Actor
    from sentinel.domain.events import RunCreatedData

    result = writer.write(  # type: ignore[attr-defined]
        EventDraft(
            scope=EventScope.RUN,
            run_id=run_id,
            state=RunState.QUEUED,
            type=EventType.RUN_CREATED,
            actor=Actor.OPERATOR,
            summary="run created by a P4-02 kill test (scripted)",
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


class KillRig:
    """A KillSwitch on fakes in a temporary data directory, with a host cache directory the
    test owns (L-J26, L-K17): no test ever touches the real host-level STOP file."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        watchdog: Watchdog | None = None,
        ledger: FakeLedger | None = None,
    ) -> None:
        self.data_dir = tmp_path / "data"
        self.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.host_dir = tmp_path / "host-cache"
        self.host_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.stop_file = self.data_dir / "STOP"
        self.host_stop_file = self.host_dir / "STOP"
        self.store = FakeStateStore()
        self.sink = FakeSink()
        self.killer = FakeLabelKiller()
        self.ledger = ledger if ledger is not None else FakeLedger()
        self.exits: list[int] = []
        self.switch = KillSwitch(
            stop_file=self.stop_file,
            state_store=self.store,
            event_sink=self.sink,
            label_killer=self.killer,
            ledger_reader=self.ledger,
            report_dir=self.data_dir / "reports",
            signal_exit_grace_s=0.05,
            exit_fn=self.exits.append,
            host_stop_file=self.host_stop_file,
            instance_id="0123456789abcdef0123456789abcdef",
            watchdog=watchdog,
        )
        self.runs: dict[str, RunHandleDouble] = {}

    def deps(self) -> Dependencies:
        return Dependencies(
            state_store=self.store,
            event_sink=self.sink,
            label_killer=self.killer,
            ledger_reader=self.ledger,
        )

    def add_run(
        self,
        *,
        state: RunState = RunState.REPRODUCING,
        max_wall_seconds: float | None = None,
        heartbeats: bool = False,
    ) -> RunHandleDouble:
        run = RunHandleDouble(new_ulid(), state)
        self.switch.register_run(
            RunRegistration(
                run_id=run.run_id,
                token=run.token,
                current_state=lambda: run.state,
                cancel_tasks=lambda: run.cancel_calls.append(time.monotonic_ns()),
                provenance=Provenance.SCRIPTED,
                max_wall_seconds=max_wall_seconds,
                heartbeats=heartbeats,
            )
        )
        self.runs[run.run_id] = run
        return run


class RunHandleDouble:
    """One registered run as the orchestrator would hold it."""

    def __init__(self, run_id: str, state: RunState) -> None:
        self.run_id = run_id
        self.state = state
        self.token = CancellationToken()
        self.cancel_calls: list[int] = []
