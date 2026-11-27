# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`StateStore` (P2-02 contract) on SQLite: the kill record, the budget stop and day spend.

Every operation is one SQLite transaction, so another process sees it on its next read with no
restart (13 §2 L29). Reads never return a default on failure: a SQLite or parse error raises,
and callers treat a raised read as engaged (the contract's fail-closed rule). Setting the kill
record never touches the event writer (04 §7 step 2).
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sentinel.domain.common import utc_now
from sentinel.domain.run import (
    BudgetStop,
    DaySpend,
    KillChannel,
    KillScope,
    KillSwitchRecord,
    StateConflict,
)
from sentinel.storage.db import Database


def _same_instant(a: datetime, b: datetime) -> bool:
    # Contract timestamps are UTC with millisecond precision; compare as instants.
    return a == b


class SqliteStateStore:
    def __init__(self, database: Database) -> None:
        self._db = database

    # -- kill record --------------------------------------------------------------------------

    def read_kill_switch(self) -> KillSwitchRecord | None:
        row = self._db.connection().execute("SELECT doc FROM kill_switch WHERE id = 1").fetchone()
        return None if row is None else KillSwitchRecord.model_validate_json(row["doc"])

    def engage_kill(self, record: KillSwitchRecord) -> None:
        if not record.engaged:
            raise ValueError("engage_kill takes an engaged record")
        if record.scope is not KillScope.GLOBAL:
            raise ValueError("only the global kill record is stored in v0 (13 §2 L29)")
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO kill_switch (id, doc) VALUES (1, ?) "
                "ON CONFLICT (id) DO UPDATE SET doc = excluded.doc",
                (record.model_dump_json(),),
            )

    def rearm_kill(self, expected_engaged_at: datetime, rearmed_at: datetime) -> KillSwitchRecord:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT doc FROM kill_switch WHERE id = 1").fetchone()
            current = None if row is None else KillSwitchRecord.model_validate_json(row["doc"])
            if (
                current is None
                or not current.engaged
                or not _same_instant(current.engaged_at, expected_engaged_at)
            ):
                raise StateConflict("the kill record changed since it was read")
            cleared = KillSwitchRecord(
                scope=current.scope,
                run_id=current.run_id,
                engaged=False,
                reason=current.reason,
                actor=current.actor,
                channel=current.channel,
                engaged_at=current.engaged_at,
                rearmed_at=rearmed_at,
                rearmed_by=KillChannel.CLI,
            )
            conn.execute(
                "UPDATE kill_switch SET doc = ? WHERE id = 1", (cleared.model_dump_json(),)
            )
        return cleared

    # -- budget stop --------------------------------------------------------------------------

    def read_budget_stop(self) -> BudgetStop | None:
        row = self._db.connection().execute("SELECT doc FROM budget_stop WHERE id = 1").fetchone()
        return None if row is None else BudgetStop.model_validate_json(row["doc"])

    def engage_budget_stop(self, stop: BudgetStop) -> None:
        if not stop.engaged:
            raise ValueError("engage_budget_stop takes an engaged stop")
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO budget_stop (id, doc) VALUES (1, ?) "
                "ON CONFLICT (id) DO UPDATE SET doc = excluded.doc",
                (stop.model_dump_json(),),
            )

    def clear_budget_stop(self, expected_engaged_at: datetime, cleared_at: datetime) -> BudgetStop:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT doc FROM budget_stop WHERE id = 1").fetchone()
            current = None if row is None else BudgetStop.model_validate_json(row["doc"])
            if (
                current is None
                or not current.engaged
                or not _same_instant(current.engaged_at, expected_engaged_at)
            ):
                raise StateConflict("the budget stop changed since it was read")
            cleared = BudgetStop(
                engaged=False,
                cause=current.cause,
                detail=current.detail,
                engaged_at=current.engaged_at,
                cleared_at=cleared_at,
                cleared_by=KillChannel.CLI,
            )
            conn.execute(
                "UPDATE budget_stop SET doc = ? WHERE id = 1", (cleared.model_dump_json(),)
            )
        return cleared

    # -- day spend ----------------------------------------------------------------------------

    def read_day_spend(self, utc_day: date) -> DaySpend:
        row = (
            self._db.connection()
            .execute("SELECT usd FROM day_spend WHERE utc_day = ?", (utc_day.isoformat(),))
            .fetchone()
        )
        return DaySpend(utc_day=utc_day, usd=Decimal("0") if row is None else Decimal(row["usd"]))

    def add_day_spend(self, utc_day: date, usd: Decimal) -> DaySpend:
        amount = Decimal(usd)
        if not amount.is_finite() or amount < 0:
            raise ValueError("spend to add must be a finite, non-negative amount")
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT usd FROM day_spend WHERE utc_day = ?", (utc_day.isoformat(),)
            ).fetchone()
            total = (Decimal("0") if row is None else Decimal(row["usd"])) + amount
            conn.execute(
                "INSERT INTO day_spend (utc_day, usd) VALUES (?, ?) "
                "ON CONFLICT (utc_day) DO UPDATE SET usd = excluded.usd",
                (utc_day.isoformat(), format(total, "f")),
            )
        return DaySpend(utc_day=utc_day, usd=total)


def utc_today() -> date:
    """The current UTC date: the key of `day_spend` (13 §2 L35)."""
    return utc_now().date()
