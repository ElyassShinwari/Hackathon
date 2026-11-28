# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Kill flag, budget stop and day spend: durable, atomic, visible from another process
(P2-03 acceptance (j); 13 §2 L29, L35, L46)."""

from __future__ import annotations

import multiprocessing
import threading
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from sentinel.domain.common import Actor, utc_now
from sentinel.domain.run import (
    BudgetStop,
    BudgetStopCause,
    KillChannel,
    KillScope,
    KillSwitchRecord,
    StateConflict,
)
from sentinel.storage.db import Database
from sentinel.storage.layout import StorageLayout
from sentinel.storage.state import SqliteStateStore
from sink_support import worker_read_state


@pytest.fixture
def layout(tmp_path: Path) -> StorageLayout:
    layout = StorageLayout(tmp_path / "data")
    layout.ensure_dirs()
    return layout


def open_store(layout: StorageLayout) -> tuple[Database, SqliteStateStore]:
    db = Database(layout.db_path, 5.0)
    return db, SqliteStateStore(db)


def kill_record(at=None) -> KillSwitchRecord:
    return KillSwitchRecord(
        scope=KillScope.GLOBAL,
        engaged=True,
        reason="operator stop",
        actor=Actor.OPERATOR,
        channel=KillChannel.CLI,
        engaged_at=at or utc_now(),
    )


def test_nothing_was_ever_written_reads_as_none_and_zero(layout: StorageLayout) -> None:
    _, store = open_store(layout)
    assert store.read_kill_switch() is None
    assert store.read_budget_stop() is None
    assert store.read_day_spend(date(2026, 11, 27)).usd == Decimal("0")


def test_j_state_survives_close_and_reopen(layout: StorageLayout) -> None:
    db, store = open_store(layout)
    record = kill_record()
    store.engage_kill(record)
    stop = BudgetStop(
        engaged=True, cause=BudgetStopCause.LIFETIME_CAP, detail="cap", engaged_at=utc_now()
    )
    store.engage_budget_stop(stop)
    store.add_day_spend(date(2026, 11, 27), Decimal("0.42"))
    db.close()

    _, again = open_store(layout)
    assert again.read_kill_switch() == record
    assert again.read_budget_stop() == stop
    assert again.read_day_spend(date(2026, 11, 27)).usd == Decimal("0.42")


def test_j_another_process_sees_a_change_without_a_restart(layout: StorageLayout) -> None:
    _, store = open_store(layout)
    day = date(2026, 11, 27)
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(1) as pool:
        before = pool.apply(worker_read_state, (str(layout.data_dir), day.isoformat()))
        assert before == {"kill_engaged": None, "stop_engaged": None, "spend": "0"}
        store.engage_kill(kill_record())
        store.engage_budget_stop(
            BudgetStop(engaged=True, cause=BudgetStopCause.LIFETIME_CAP, engaged_at=utc_now())
        )
        store.add_day_spend(day, Decimal("1.25"))
        after = pool.apply(worker_read_state, (str(layout.data_dir), day.isoformat()))
    assert after == {"kill_engaged": True, "stop_engaged": True, "spend": "1.25"}


def test_rearm_is_a_compare_and_set_and_engaging_always_wins(layout: StorageLayout) -> None:
    _, store = open_store(layout)
    first = kill_record()
    store.engage_kill(first)
    # A newer stop lands after the operator read `first`.
    newer = kill_record(first.engaged_at + timedelta(seconds=5))
    store.engage_kill(newer)
    with pytest.raises(StateConflict):
        store.rearm_kill(first.engaged_at, utc_now())
    assert store.read_kill_switch() == newer  # the rearm did not overwrite the newer stop
    cleared = store.rearm_kill(newer.engaged_at, utc_now())
    assert not cleared.engaged and cleared.rearmed_by is KillChannel.CLI
    assert store.read_kill_switch() == cleared
    with pytest.raises(StateConflict):  # nothing engaged any more
        store.rearm_kill(newer.engaged_at, utc_now())
    store.engage_kill(kill_record())  # engaging after a rearm always works
    assert store.read_kill_switch().engaged


def test_budget_stop_clear_is_a_compare_and_set(layout: StorageLayout) -> None:
    _, store = open_store(layout)
    stop = BudgetStop(engaged=True, cause=BudgetStopCause.SPEND_LIMIT_429, engaged_at=utc_now())
    store.engage_budget_stop(stop)
    with pytest.raises(StateConflict):
        store.clear_budget_stop(stop.engaged_at + timedelta(seconds=1), utc_now())
    cleared = store.clear_budget_stop(stop.engaged_at, utc_now())
    assert not cleared.engaged and cleared.cleared_by is KillChannel.CLI
    assert store.read_budget_stop() == cleared


def test_only_engaged_global_records_are_stored(layout: StorageLayout) -> None:
    _, store = open_store(layout)
    run_scoped = KillSwitchRecord(
        scope=KillScope.RUN,
        run_id="01HZZZZZZZZZZZZZZZZZZZZZZZ",
        engaged=True,
        reason="x",
        actor=Actor.OPERATOR,
        channel=KillChannel.CLI,
        engaged_at=utc_now(),
    )
    with pytest.raises(ValueError):
        store.engage_kill(run_scoped)
    cleared = KillSwitchRecord(
        scope=KillScope.GLOBAL,
        engaged=False,
        reason="x",
        actor=Actor.OPERATOR,
        channel=KillChannel.CLI,
        engaged_at=utc_now(),
        rearmed_at=utc_now(),
        rearmed_by=KillChannel.CLI,
    )
    with pytest.raises(ValueError):
        store.engage_kill(cleared)
    assert store.read_kill_switch() is None


def test_day_spend_adds_atomically_and_rolls_over_with_the_utc_date(layout: StorageLayout) -> None:
    db, store = open_store(layout)
    today, tomorrow = date(2026, 11, 27), date(2026, 11, 28)
    threads = [
        threading.Thread(
            target=lambda: [store.add_day_spend(today, Decimal("0.01")) for _ in range(20)]
        )
        for _ in range(5)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert store.read_day_spend(today).usd == Decimal("1.00")
    assert store.read_day_spend(tomorrow).usd == Decimal("0")  # a new UTC day starts at zero
    assert store.add_day_spend(tomorrow, Decimal("0.5")).usd == Decimal("0.5")
    assert store.read_day_spend(today).usd == Decimal("1.00")
    with pytest.raises(ValueError):
        store.add_day_spend(today, Decimal("-1"))
    with pytest.raises(ValueError):
        store.add_day_spend(today, Decimal("NaN"))
    db.close()


def test_a_read_that_cannot_complete_raises_it_never_returns_none(layout: StorageLayout) -> None:
    db, store = open_store(layout)
    store.engage_kill(kill_record())
    with db.transaction() as conn:
        conn.execute("UPDATE kill_switch SET doc = 'not json' WHERE id = 1")
    with pytest.raises(ValueError):
        store.read_kill_switch()


@pytest.mark.parametrize("attempt", range(3))
def test_racing_first_openers_of_a_fresh_database_lose_no_write(
    tmp_path: Path, attempt: int
) -> None:
    """L207: several connections opening a brand-new database at the same moment (separate
    Database objects, as separate processes would have) all succeed; no add is lost. Before the
    fix one opener could fail with "database is locked" during setup and drop its whole batch."""
    fresh = StorageLayout(tmp_path / f"fresh{attempt}")
    fresh.ensure_dirs()
    openers = 8
    barrier = threading.Barrier(openers)
    errors: list[BaseException] = []
    day = date(2026, 11, 27)

    def worker() -> None:
        try:
            db = Database(fresh.db_path, 5.0)
            store = SqliteStateStore(db)
            barrier.wait()
            for _ in range(10):
                store.add_day_spend(day, Decimal("0.01"))
            db.close()
        except BaseException as exc:  # noqa: BLE001 - collected and asserted below
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(openers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    db, store = Database(fresh.db_path, 5.0), None
    store = SqliteStateStore(db)
    assert store.read_day_spend(day).usd == Decimal("0.80")
    db.close()
