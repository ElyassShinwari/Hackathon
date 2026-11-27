# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Minimal IN_DOUBT reporting (kill-path step 5) and the startup sweep (P2-16, v0).

Sources: 04 §7 (step 5, "Startup (same reconciler)", KS-I4); 03 §3.2 (Reconciler); 00 D12;
REG T-25; 13 §2 L29, L61; 14 L78, L139, L189 N7.

- Every ledger entry whose latest status is INTENT with no COMMITTED is *reported* IN_DOUBT
  as a `ledger.in_doubt` event in the system trace. Nothing is checked against the forge and
  nothing is claimed as done or undone (D12: the automatic forge check is P1; KS-I4).
- `reconcile_startup` is the same reconciler before work is accepted: it reaps this instance's
  labelled containers through the permit-exempt `reap_startup` (13 §2 L18), reports IN_DOUBT
  and records whether the global kill is still engaged. Marking runs INTERRUPTED belongs to
  the run manager (P3-03, P4-02); v0 records none.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from sentinel.domain.common import Actor, utc_now
from sentinel.domain.events import (
    EventDraft,
    EventScope,
    EventSink,
    EventType,
    LedgerEventData,
    StartupReconciledData,
    WriteResult,
)
from sentinel.domain.evidence import LedgerEntry, LedgerReader, LedgerStatus
from sentinel.domain.run import StateStore
from sentinel.domain.sandbox import LabelKillReport


class StartupReaper(Protocol):
    """The permit-exempt startup sweep of the Sandbox (13 §2 L18; 14 L139)."""

    def reap_startup(self) -> LabelKillReport: ...


def as_in_doubt(entry: LedgerEntry) -> LedgerEntry:
    """The entry as reported: status IN_DOUBT, everything else unchanged (D12; KS-I4)."""
    data = entry.model_dump()
    data["status"] = LedgerStatus.IN_DOUBT
    data["updated_at"] = utc_now()
    return LedgerEntry.model_validate(data)


def open_intents_as_in_doubt(ledger_reader: LedgerReader) -> tuple[LedgerEntry, ...]:
    """Every entry the reader lists as INTENT without COMMITTED, as an IN_DOUBT copy. Nothing
    it returns is filtered out. A read failure propagates: the caller reports that the check
    could not be made, never that nothing is in doubt."""
    return tuple(as_in_doubt(entry) for entry in ledger_reader.open_intents())


def in_doubt_draft(entry: LedgerEntry) -> EventDraft:
    """A system-trace `ledger.in_doubt` event for one entry (13 §2 L68: system scope)."""
    return EventDraft(
        scope=EventScope.SYSTEM,
        type=EventType.LEDGER_IN_DOUBT,
        actor=Actor.SYSTEM,
        summary=f"ledger {entry.action.value} reported IN_DOUBT: INTENT without COMMITTED",
        data=LedgerEventData(entry=entry).model_dump(mode="json"),
    )


@dataclass(frozen=True)
class StartupReconcileResult:
    """What `reconcile_startup` did. `kill_engaged` is True when the record could not be read
    (the StateStore rule: a raised read counts as engaged)."""

    containers_reaped: tuple[str, ...]
    containers_remaining: tuple[str, ...]
    in_doubt: tuple[LedgerEntry, ...]
    kill_engaged: bool
    event_written: bool
    errors: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.errors and not self.containers_remaining


def _write(event_sink: EventSink, draft: EventDraft) -> WriteResult | None:
    try:
        return event_sink.write(draft)
    except Exception:  # a sink must not raise (EventSink contract); count it as not written
        return None


def reconcile_startup(
    *,
    reaper: StartupReaper,
    ledger_reader: LedgerReader,
    state_store: StateStore,
    event_sink: EventSink,
    write: Callable[[EventDraft], WriteResult | None] | None = None,
) -> StartupReconcileResult:
    """Run before `start_run` accepts work (03 §3.2; 04 §7 Startup). Each part runs even when
    another fails, and every failure is listed; the caller refuses work unless `ok`."""
    writer = write or (lambda draft: _write(event_sink, draft))
    errors: list[str] = []

    reaped: tuple[str, ...] = ()
    remaining: tuple[str, ...] = ()
    try:
        report = reaper.reap_startup()
        reaped, remaining = report.killed, report.remaining
    except Exception as exc:
        errors.append(f"startup reaping failed: {type(exc).__name__}")

    in_doubt: tuple[LedgerEntry, ...] = ()
    try:
        in_doubt = open_intents_as_in_doubt(ledger_reader)
    except Exception as exc:
        errors.append(f"ledger not readable: {type(exc).__name__}")
    for entry in in_doubt:
        result = writer(in_doubt_draft(entry))
        if result is None or not result.persisted:
            errors.append(f"ledger.in_doubt not persisted for {entry.idempotency_key}")

    try:
        record = state_store.read_kill_switch()
        kill_engaged = record is not None and record.engaged
    except Exception as exc:
        kill_engaged = True  # StateStore rule: a raised read counts as engaged
        errors.append(f"kill record not readable: {type(exc).__name__}")

    payload = StartupReconciledData(
        containers_reaped=reaped,
        runs_interrupted=(),
        ledger_in_doubt=tuple(entry.idempotency_key for entry in in_doubt),
        kill_engaged=kill_engaged,
    )
    result = writer(
        EventDraft(
            scope=EventScope.SYSTEM,
            type=EventType.STARTUP_RECONCILED,
            actor=Actor.SYSTEM,
            summary=(
                f"startup reconciled: {len(reaped)} container(s) reaped, "
                f"{len(in_doubt)} ledger entr(ies) IN_DOUBT, kill engaged: {kill_engaged}"
            ),
            data=payload.model_dump(mode="json"),
        )
    )
    written = result is not None and result.persisted
    if not written:
        errors.append("startup.reconciled not persisted")
    return StartupReconcileResult(
        containers_reaped=reaped,
        containers_remaining=remaining,
        in_doubt=in_doubt,
        kill_engaged=kill_engaged,
        event_written=written,
        errors=tuple(errors),
    )
