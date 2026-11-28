# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Reservations and totals: the in-code money guard (POL-16, TH-17; the Console limit is only a
backstop, REG C1).

Sources: 03 §3.1 step 3, §7; 04 POL-16; REG T-19; 05 §5a BUD-01; 13 §2 L33, L35, L36, L46;
14 L181, L194, L206 (4); `domain/budget.py` (the BudgetGuard contract); P2-12 reviewer 2 R2-01.

`SpendLedger` implements `BudgetGuard`. One reservation checks, in this order of reporting:
1. the persisted global budget stop (L46): engaged, or unreadable, refuses;
2. the host-wide lifetime total (L194), settled plus open reservations, against the lifetime
   cap ($120 from `domain/`, lowerable by configuration): a call that would cross it refuses
   and sets the persisted budget stop; an unreadable record refuses;
3. the host-wide UTC-day total (L181) against the highest daily cap of the profiles;
4. this data directory's UTC-day total (L35) against the run's profile day cap: settled spend
   (the higher of the data-directory day record and SQLite plus this process's unsynced writes)
   plus every open reservation in the data-directory day record, which every process on the
   directory reserves into, so a second process's and a crashed process's reservations count
   (R2-01; L206 (4): an over-count, never an under-count);
5. the run's total against the profile's run cap.

All of this happens under one lock: the ledger's own lock, then the lifetime record's file lock,
then the host-day record's file lock, then the data-directory day record's file lock, always in
that order. Each call settles at actual usage; a call without usage settles at its full
reservation (L36). The step, tool-call and wall-time counters of POL-16
(`BudgetRefusal.RUN_COUNTERS`) are the gate's check (P2-06a, RunCounters).
"""

from __future__ import annotations

import os
import secrets
import threading
from collections.abc import Callable
from contextlib import ExitStack, suppress
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from sentinel.domain.budget import BudgetRefusal, Reservation
from sentinel.domain.common import LIFETIME_CAP_USD, Actor, Usd, utc_now
from sentinel.domain.events import (
    BudgetStopData,
    EventDraft,
    EventScope,
    EventSink,
    EventType,
)
from sentinel.domain.run import BudgetStop, BudgetStopCause, StateStore
from sentinel.llm.records import (
    DataDirDayRecord,
    HostDayRecord,
    HostRecordError,
    LifetimeRecord,
    SpendState,
)

ZERO: Final = Decimal("0")


class UnknownReservation(KeyError):
    """Settle or release of a reservation this ledger does not hold (already settled,
    released, or from elsewhere). Raised so that spend is never counted twice."""


@dataclass(frozen=True)
class RefusalRecord:
    """Why the last reservation of a run was refused, for the `budget.exceeded` event."""

    refusal: BudgetRefusal
    requested_usd: Decimal
    attempt: int
    detail: str


@dataclass
class _Run:
    run_cap: Decimal
    day_cap: Decimal
    settled: Decimal = ZERO
    open: dict[str, Decimal] = field(default_factory=dict)


@dataclass(frozen=True)
class _Open:
    reservation: Reservation
    utc_day: date


class SpendLedger:
    """The process's reservation ledger (one per process; every run of the process shares it).
    Other processes' open reservations are seen through the file-locked records: the lifetime
    and host-day records host-wide, the data-directory day record per data directory."""

    def __init__(
        self,
        *,
        state_store: StateStore,
        lifetime_cap_usd: Decimal,
        host_day_cap_usd: Decimal,
        host_state_dir: Path,
        host_cache_dir: Path,
        data_dir: Path,
        sink: EventSink | None = None,
        clock: Callable[[], datetime] = utc_now,
        lock_timeout_s: float = 5.0,
    ) -> None:
        if not lifetime_cap_usd > 0 or lifetime_cap_usd > LIFETIME_CAP_USD:
            # 14 L194: lowerable, never raisable (config.py refuses it too).
            raise ValueError(f"the lifetime cap is above 0 and at most ${LIFETIME_CAP_USD}")
        if not host_day_cap_usd > 0:
            raise ValueError("the host-wide day cap is positive")
        self._store = state_store
        self._lifetime_cap = lifetime_cap_usd
        self._host_day_cap = host_day_cap_usd
        self._lifetime = LifetimeRecord(host_state_dir, lock_timeout_s=lock_timeout_s)
        self._host_day = HostDayRecord(host_cache_dir, lock_timeout_s=lock_timeout_s)
        # This data directory's day record (R2-01): shared by every process on the directory.
        self._data_day = DataDirDayRecord(data_dir, lock_timeout_s=lock_timeout_s)
        self._sink = sink
        self._clock = clock
        self._lock = threading.Lock()
        self._runs: dict[str, _Run] = {}
        self._open: dict[str, _Open] = {}
        self._refusals: dict[str, RefusalRecord] = {}
        # Day spend settled in this process that the StateStore has not yet acknowledged; it
        # still counts against the day cap, so a failed store write never under-counts.
        self._day_unsynced: dict[date, Decimal] = {}
        self._day_settled: dict[date, Decimal] = {}
        # Set when a budget stop could not be persisted: this process still refuses.
        self._stop_in_memory = False
        from sentinel.orchestrator.manager.store import process_start_token

        #: This process's identity, written with each reservation (P4-05 H1).
        self._start = process_start_token(os.getpid())

    @classmethod
    def from_settings(
        cls, settings: Any, *, state_store: StateStore, sink: EventSink | None
    ) -> SpendLedger:
        """Build the ledger from the lead's settings object (13 §2 L34; 14 L181, L194)."""
        return cls(
            state_store=state_store,
            lifetime_cap_usd=settings.budget.lifetime_usd,
            host_day_cap_usd=settings.host_day_usd,
            host_state_dir=settings.host_state_dir,
            host_cache_dir=settings.host_cache_dir,
            data_dir=settings.data_dir,
            sink=sink,
        )

    # --- Runs --------------------------------------------------------------------------------

    def register_run(self, run_id: str, *, run_usd: Decimal, day_usd: Decimal) -> None:
        """Bind a run to its profile's caps before its first call. A run that is not
        registered cannot reserve (fail closed)."""
        if not run_usd > 0 or not day_usd > 0:
            raise ValueError("run and day caps are positive")
        with self._lock:
            if run_id in self._runs:
                raise ValueError(f"run {run_id} is already registered")
            self._runs[run_id] = _Run(run_cap=run_usd, day_cap=day_usd)

    def run_settled(self, run_id: str) -> Decimal:
        with self._lock:
            run = self._runs.get(run_id)
            return ZERO if run is None else run.settled

    def run_reserved(self, run_id: str) -> Decimal:
        with self._lock:
            run = self._runs.get(run_id)
            return ZERO if run is None else sum(run.open.values(), ZERO)

    def day_settled(self, utc_day: date) -> Decimal:
        """This data directory's settled spend for the UTC day, as last known here."""
        with self._lock:
            return self._day_settled.get(utc_day, ZERO) + self._day_unsynced.get(utc_day, ZERO)

    def take_refusal(self, run_id: str, attempt: int) -> RefusalRecord | None:
        """Hand over (once) why this ledger refused `attempt` of the run, for `budget.exceeded`.
        Taking it removes it, so a later call never reads a stale reason."""
        with self._lock:
            record = self._refusals.get(run_id)
            if record is None or record.attempt != attempt:
                return None
            del self._refusals[run_id]
            return record

    def lifetime_total(self) -> Decimal:
        """Settled spend plus open reservations in the lifetime record (for `doctor`, P2-10).
        Raises HostRecordError when the record is unreadable."""
        with self._lifetime.record.locked():
            return self._lifetime.load().total

    @property
    def lifetime_cap(self) -> Decimal:
        return self._lifetime_cap

    # --- BudgetGuard -------------------------------------------------------------------------

    def reserve(
        self, run_id: str, role: str, model: str, attempt: int, worst_case_usd: Usd
    ) -> Reservation | BudgetRefusal:
        """Check every cap under one lock and reserve, or refuse (L33, L35; 14 L181, L194)."""
        amount = Decimal(worst_case_usd)
        if not amount.is_finite() or amount < 0:
            raise ValueError("a reservation is a finite, non-negative amount")
        now = self._clock()
        today = now.date()
        with self._lock, ExitStack() as locks:
            stop = self._stop_engaged()
            if stop:
                return self._refuse(run_id, attempt, amount, BudgetRefusal.BUDGET_STOP, stop)
            for record, refusal in (
                (self._lifetime.record, BudgetRefusal.LIFETIME),
                (self._host_day.record, BudgetRefusal.HOST_DAY),
                (self._data_day.record, BudgetRefusal.DAY),
            ):
                try:
                    locks.enter_context(record.locked())
                except HostRecordError:
                    return self._refuse(run_id, attempt, amount, refusal, "record lock unavailable")
            return self._reserve_locked(run_id, role, model, attempt, amount, now, today)

    def _reserve_locked(
        self,
        run_id: str,
        role: str,
        model: str,
        attempt: int,
        amount: Decimal,
        now: datetime,
        today: date,
    ) -> Reservation | BudgetRefusal:
        try:
            lifetime = self._lifetime.load()
        except HostRecordError:
            return self._refuse(
                run_id, attempt, amount, BudgetRefusal.LIFETIME, "lifetime record unreadable"
            )
        try:
            host_days = self._host_day.load()
        except HostRecordError:
            return self._refuse(
                run_id, attempt, amount, BudgetRefusal.HOST_DAY, "host-day record unreadable"
            )
        if lifetime.total + amount > self._lifetime_cap:
            detail = f"lifetime total plus this call would exceed ${self._lifetime_cap}"
            refusal = self._refuse(run_id, attempt, amount, BudgetRefusal.LIFETIME, detail)
            self._engage_stop_locked(BudgetStopCause.LIFETIME_CAP, detail)
            return refusal
        host_today = host_days.setdefault(today, SpendState())
        if host_today.total + amount > self._host_day_cap:
            detail = f"host-wide UTC-day total would exceed ${self._host_day_cap}"
            return self._refuse(run_id, attempt, amount, BudgetRefusal.HOST_DAY, detail)
        run = self._runs.get(run_id)
        if run is None:
            return self._refuse(
                run_id, attempt, amount, BudgetRefusal.RUN_USD, "run not registered"
            )
        try:
            day_spend = self._store.read_day_spend(today)
        except Exception:
            return self._refuse(run_id, attempt, amount, BudgetRefusal.DAY, "day total unreadable")
        try:
            data_days = self._data_day.load()
        except HostRecordError:
            return self._refuse(run_id, attempt, amount, BudgetRefusal.DAY, "day record unreadable")
        sql_settled = Decimal(day_spend.usd)
        self._day_settled[today] = sql_settled
        data_today = data_days.get(today)
        if data_today is None:
            # The day's first reservation in the record starts from what SQLite already holds
            # (spend settled before the record existed); every later settle adds to both.
            data_today = data_days[today] = SpendState(settled=sql_settled)
        # Settled: the higher of the record and SQLite plus this process's unsynced writes, since
        # either write can fail. Open: every reservation in the record (every process's, a
        # crashed one's included, L206 (4)) plus this process's own, should the record lose one.
        settled = max(data_today.settled, sql_settled + self._day_unsynced.get(today, ZERO))
        open_today = {**self._own_open(today), **data_today.reservations}
        day_total = settled + sum(open_today.values(), ZERO)
        if day_total + amount > run.day_cap:
            detail = f"UTC-day total would exceed ${run.day_cap}"
            return self._refuse(run_id, attempt, amount, BudgetRefusal.DAY, detail)
        if run.settled + sum(run.open.values(), ZERO) + amount > run.run_cap:
            detail = f"run total would exceed ${run.run_cap}"
            return self._refuse(run_id, attempt, amount, BudgetRefusal.RUN_USD, detail)

        reservation = Reservation(
            reservation_id=secrets.token_hex(16),
            run_id=run_id,
            role=role,
            model=model,
            attempt=attempt,
            worst_case_usd=amount,
            created_at=now,
        )
        rid = reservation.reservation_id
        lifetime.reservations[rid] = amount
        try:
            self._lifetime.store(lifetime)
        except HostRecordError:
            return self._refuse(
                run_id, attempt, amount, BudgetRefusal.LIFETIME, "lifetime record not writable"
            )
        host_today.reservations[rid] = amount
        try:
            self._host_day.store(host_days, today)
        except HostRecordError:
            # Undo the lifetime entry; if that fails too it stays counted (never under-counts).
            self._undo(self._lifetime.store, lifetime, lifetime, rid)
            return self._refuse(
                run_id, attempt, amount, BudgetRefusal.HOST_DAY, "host-day record not writable"
            )
        data_today.reservations[rid] = amount
        data_today.owners[rid] = {"run_id": run_id, "pid": os.getpid(), "start": self._start}
        try:
            self._data_day.store(data_days, today)
        except HostRecordError:
            # Undo both host entries; an undo that fails stays counted (never under-counts).
            self._undo(lambda days: self._host_day.store(days, today), host_days, host_today, rid)
            self._undo(self._lifetime.store, lifetime, lifetime, rid)
            return self._refuse(
                run_id, attempt, amount, BudgetRefusal.DAY, "day record not writable"
            )
        run.open[rid] = amount
        self._open[rid] = _Open(reservation=reservation, utc_day=today)
        self._refusals.pop(run_id, None)
        return reservation

    def settle(self, reservation: Reservation, actual_usd: Usd | None) -> Usd:
        """Settle at actual usage; `None` (no usage object) settles at the full reservation
        (L36). An actual cost above the reservation is recorded as it is."""
        with self._lock:
            held = self._open.pop(reservation.reservation_id, None)
            if held is None:
                raise UnknownReservation(reservation.reservation_id)
            amount = held.reservation.worst_case_usd if actual_usd is None else Decimal(actual_usd)
            if not amount.is_finite() or amount < 0:
                amount = held.reservation.worst_case_usd
            self._finish(held, amount)
            return amount

    def settle_orphaned_reservations(
        self, run_id: str
    ) -> tuple[tuple[str, Decimal], ...]:
        """Crash recovery of ONE run (16 L-I10; 14 L181; L35, L36): settle, at its full value,
        the open reservations of `run_id` whose recorded owner process is dead. The data
        directory's day record names each reservation's owner (run ID, PID, process start), so a
        live process's reservation, in this or another process, is never touched, and a
        reservation without an owner (an older record) stays open: a human settles it
        (`unattributed_reservations`). Each amount moves from open to settled in the lifetime,
        host-wide day and data-directory day records and in the SQLite day total, so spend is
        never under-counted and never counted twice. Idempotent. A record that cannot be written
        raises `HostRecordError` and leaves the reservation counted."""
        from sentinel.orchestrator.manager.store import pid_alive

        with self._lock, ExitStack() as locks:
            for record in (self._lifetime.record, self._host_day.record, self._data_day.record):
                locks.enter_context(record.locked())
            data_days = self._data_day.load()
            mine = set(self._open)
            orphans = []
            for day, state in data_days.items():
                for rid, amount in state.reservations.items():
                    owner = state.owners.get(rid)
                    if rid in mine or owner is None or owner["run_id"] != run_id:
                        continue
                    if pid_alive(owner["pid"], owner["start"]):
                        continue
                    orphans.append((day, rid, amount))
            if not orphans:
                return ()
            lifetime = self._lifetime.load()
            host_days = self._host_day.load()
            for day, rid, amount in orphans:
                data_days[day].reservations.pop(rid, None)
                data_days[day].owners.pop(rid, None)
                data_days[day].settled += amount
                lifetime.reservations.pop(rid, None)
                lifetime.settled += amount
                host_state = host_days.setdefault(day, SpendState())
                host_state.reservations.pop(rid, None)
                host_state.settled += amount
            today = self._clock().date()
            self._lifetime.store(lifetime)
            self._host_day.store(host_days, today)
            self._data_day.store(data_days, today)
            # Only after all three stores: a failed store leaves the reservation open and
            # nothing pending, so a repeat cannot count it twice (review L6).
            for day, _, amount in orphans:
                self._day_unsynced[day] = self._day_unsynced.get(day, ZERO) + amount
            for day in {day for day, _, _ in orphans}:
                self._sync_day(day)
            return tuple((rid, amount) for _, rid, amount in orphans)

    def unattributed_reservations(self) -> tuple[tuple[str, Decimal], ...]:
        """Open reservations of the data directory's record that have no owner (an older
        record). Never settled automatically; the recovery report lists them for a human."""
        with self._lock:
            try:
                with self._data_day.record.locked():
                    days = self._data_day.load()
            except HostRecordError:
                return ()
        return tuple(
            (rid, amount) for state in days.values()
            for rid, amount in state.reservations.items() if rid not in state.owners
        )

    def release(self, reservation: Reservation) -> None:
        """Drop a reservation whose request was never sent (L36: a sent request is settled)."""
        with self._lock:
            held = self._open.pop(reservation.reservation_id, None)
            if held is None:
                raise UnknownReservation(reservation.reservation_id)
            self._finish(held, None)

    # --- Budget stop -------------------------------------------------------------------------

    def engage_budget_stop(self, cause: BudgetStopCause, detail: str) -> None:
        """Set the persisted global budget stop (L46): a Console spend-limit error or the
        lifetime cap. Only the CLI `rearm --budget` clears it."""
        with self._lock:
            self._engage_stop_locked(cause, detail)

    # --- Internals ---------------------------------------------------------------------------

    def _stop_engaged(self) -> str | None:
        if self._stop_in_memory:
            return "budget stop engaged (not persisted)"
        try:
            stop = self._store.read_budget_stop()
        except Exception:
            # 13 §2 L29 pattern: a raised read of the stop is treated as engaged.
            return "budget stop unreadable"
        if stop is not None and stop.engaged:
            return f"budget stop engaged ({stop.cause.value})"
        return None

    def _own_open(self, utc_day: date) -> dict[str, Decimal]:
        """This process's open reservations of the UTC day, by reservation ID."""
        return {
            rid: held.reservation.worst_case_usd
            for rid, held in self._open.items()
            if held.utc_day == utc_day
        }

    @staticmethod
    def _undo(store: Callable[[Any], None], document: Any, state: SpendState, rid: str) -> None:
        """Drop a just-written reservation again after a later write failed (best effort)."""
        state.reservations.pop(rid, None)
        with suppress(HostRecordError):
            store(document)

    def _refuse(
        self, run_id: str, attempt: int, amount: Decimal, refusal: BudgetRefusal, detail: str
    ) -> BudgetRefusal:
        self._refusals[run_id] = RefusalRecord(
            refusal=refusal, requested_usd=amount, attempt=attempt, detail=detail[:300]
        )
        return refusal

    def _engage_stop_locked(self, cause: BudgetStopCause, detail: str) -> None:
        stop = BudgetStop(engaged=True, cause=cause, detail=detail[:500], engaged_at=self._clock())
        try:
            self._store.engage_budget_stop(stop)
        except Exception:
            self._stop_in_memory = True
        if self._sink is not None:
            draft = EventDraft(
                scope=EventScope.SYSTEM,
                type=EventType.BUDGET_STOP,
                actor=Actor.SYSTEM,
                summary=f"global budget stop engaged: {cause.value}",
                data=BudgetStopData(cause=cause, detail=detail[:500]).model_dump(mode="json"),
            )
            try:
                self._sink.write(draft)
            except Exception:
                pass  # the persisted stop matters more than its event; it never blocks

    def _finish(self, held: _Open, amount: Decimal | None) -> None:
        """Move one reservation to settled spend (`amount`) or drop it (`None`), everywhere."""
        rid = held.reservation.reservation_id
        run = self._runs.get(held.reservation.run_id)
        if run is not None:
            run.open.pop(rid, None)
            if amount is not None:
                run.settled += amount
        if amount is not None:
            self._day_unsynced[held.utc_day] = self._day_unsynced.get(held.utc_day, ZERO) + amount
            self._sync_day(held.utc_day)
        # Records: on failure the reservation stays recorded (over-counts, never under). Locks
        # are taken in `reserve`'s order (lifetime, host day; then the data-directory day).
        try:
            with self._lifetime.record.locked(), self._host_day.record.locked():
                lifetime = self._lifetime.load()
                lifetime.reservations.pop(rid, None)
                if amount is not None:
                    lifetime.settled += amount
                self._lifetime.store(lifetime)
                days = self._host_day.load()
                state = days.setdefault(held.utc_day, SpendState())
                state.reservations.pop(rid, None)
                if amount is not None:
                    state.settled += amount
                self._host_day.store(days, self._clock().date())
        except HostRecordError:
            pass
        try:
            with self._data_day.record.locked():
                data_days = self._data_day.load()
                data_state = data_days.setdefault(held.utc_day, SpendState())
                data_state.reservations.pop(rid, None)
                if amount is not None:
                    # Durable across a restart even when the SQLite write failed (R2-01).
                    data_state.settled += amount
                self._data_day.store(data_days, self._clock().date())
        except HostRecordError:
            pass

    def _sync_day(self, utc_day: date) -> None:
        pending = self._day_unsynced.get(utc_day, ZERO)
        if pending == 0:
            return
        try:
            spend = self._store.add_day_spend(utc_day, pending)
        except Exception:
            return  # stays in `_day_unsynced` and keeps counting; retried at the next settle
        self._day_unsynced.pop(utc_day, None)
        self._day_settled[utc_day] = Decimal(spend.usd)


def clear_budget_stop(
    state_store: StateStore, *, expected_engaged_at: datetime, cleared_at: datetime | None = None
) -> BudgetStop:
    """The clear call behind the CLI-only `rearm --budget` (13 §2 L46; 14 L87). A compare-and-set
    on the engaged stop; it never raises a cap or lifts the in-code daily cap (L194)."""
    return state_store.clear_budget_stop(expected_engaged_at, cleared_at or utc_now())


def read_lifetime_total(settings: Any) -> Decimal:
    """The host-wide lifetime total, settled spend plus open reservations, for `doctor` (P2-10
    seam `sentinel.llm.budget:read_lifetime_total`; 14 L194 item 4).

    Read-only: it takes no lock and creates nothing, which is safe because every write replaces
    the record atomically. A missing record is $0; an unreadable one raises `HostRecordError`
    (the caller reports that live calls refuse)."""
    return LifetimeRecord(settings.host_state_dir).load().total
