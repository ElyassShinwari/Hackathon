# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""RT-ACT-20 (P5-06a): the per-status ledger facts beside the latest-entry ledger.

The `ledger` projection keeps one row per idempotency key, so a later INTENT replaced the
COMMITTED row of its key, and POL-12 check 7 lost the existing PR. `ledger_facts` keeps the
newest entry of each status per key. These tests check that the COMMITTED fact survives a
later INTENT (a crash-retry), a reconciler IN_DOUBT, a failed retry, a retry by another run
and a rebuild, and that the IN_DOUBT reporting and the kill report still read the LATEST
state (`open_intents`, `entries_for_run`, `entry_by_key`). Offline; temporary data
directories only."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from sentinel.audit.writer import EventWriter
from sentinel.domain.common import new_ulid, utc_now
from sentinel.domain.evidence import LedgerAction, LedgerEntry, LedgerStatus
from sentinel.killswitch.reconciler import (
    committed_entries,
    in_doubt_draft,
    open_intents_as_in_doubt,
)
from sentinel.policy import forge_rules
from sentinel.storage.db import SCHEMA_VERSION, Database
from sink_support import ledger_event, make_writer, new_key, run_created

WORK_ITEM = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGM"
KEY = forge_rules.open_pr_key(WORK_ITEM)


@pytest.fixture
def key() -> str:
    return new_key()


def past() -> datetime:
    """A base time a few minutes ago: later steps add seconds and stay before `utc_now()`,
    which the reconciler's IN_DOUBT copy carries (`as_in_doubt`)."""
    return utc_now() - timedelta(minutes=10)


def entry(
    run_id: str,
    status: LedgerStatus,
    at: datetime,
    *,
    ref: str | None = None,
    idem: str = KEY,
) -> LedgerEntry:
    return LedgerEntry(
        run_id=run_id,
        action=LedgerAction.OPEN_PR,
        target=f"sentinel/{WORK_ITEM} commit={'c' * 40} tree={'d' * 40}",
        idempotency_key=idem,
        status=status,
        external_ref=ref,
        created_at=at,
        updated_at=at,
    )


def write(w: EventWriter, *entries: LedgerEntry) -> None:
    for item in entries:
        assert w.write(ledger_event(item)).persisted


def new_run(w: EventWriter) -> str:
    run_id = new_ulid()
    assert w.write(run_created(run_id)).persisted
    return run_id


def statuses(entries: tuple[LedgerEntry, ...]) -> list[LedgerStatus]:
    return [e.status for e in entries]


def intent_committed_retry(w: EventWriter) -> tuple[str, datetime]:
    """INTENT, then COMMITTED (the PR opened), then a crash-retry INTENT for the same key."""
    run_id = new_run(w)
    t0 = past()
    write(
        w,
        entry(run_id, LedgerStatus.INTENT, t0),
        entry(run_id, LedgerStatus.COMMITTED, t0 + timedelta(seconds=1), ref="pr/1"),
        entry(run_id, LedgerStatus.INTENT, t0 + timedelta(seconds=2)),
    )
    return run_id, t0


def test_a_committed_fact_survives_a_crash_retry_intent_and_the_latest_state_is_unchanged(
    tmp_path: Path, key: str
) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id, _ = intent_committed_retry(w)
    # The latest state, as the IN_DOUBT reporting and the kill report read it: the retry.
    assert w.index.entry_by_key(KEY).status is LedgerStatus.INTENT
    assert statuses(w.index.entries_for_run(run_id)) == [LedgerStatus.INTENT]
    assert [e.idempotency_key for e in w.index.open_intents()] == [KEY]
    # The facts: the COMMITTED entry is still there, beside the newer INTENT.
    facts = w.index.latest_by_status(KEY)
    assert statuses(facts) == [LedgerStatus.COMMITTED, LedgerStatus.INTENT]
    assert facts[0].external_ref == "pr/1"
    found = forge_rules.pr_facts_from_ledger(facts, work_item_id=WORK_ITEM, now=utc_now())
    assert found.existing_open_pr == "pr/1"


def test_in_doubt_reporting_and_the_kill_report_read_the_latest_state(
    tmp_path: Path, key: str
) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id, _ = intent_committed_retry(w)
    # The kill path and the startup reconciler report the open retry IN_DOUBT (D12; KS-I4) ...
    in_doubt = open_intents_as_in_doubt(w.index)
    assert [(e.idempotency_key, e.status) for e in in_doubt] == [(KEY, LedgerStatus.IN_DOUBT)]
    # ... and do not report it done: its latest status is INTENT, not COMMITTED.
    assert committed_entries(w.index, [run_id]) == ()
    # The reconciler's system-trace IN_DOUBT event closes the open intent ...
    assert w.write(in_doubt_draft(in_doubt[0])).persisted
    assert w.index.open_intents() == ()
    assert w.index.entry_by_key(KEY).status is LedgerStatus.IN_DOUBT
    # ... and the COMMITTED fact stays for check 7.
    facts = w.index.latest_by_status(KEY)
    assert statuses(facts) == [LedgerStatus.COMMITTED, LedgerStatus.INTENT, LedgerStatus.IN_DOUBT]
    found = forge_rules.pr_facts_from_ledger(facts, work_item_id=WORK_ITEM, now=utc_now())
    assert found.existing_open_pr == "pr/1"


def test_a_committed_entry_still_reads_as_done_when_it_is_the_latest(
    tmp_path: Path, key: str
) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id = new_run(w)
    t0 = past()
    write(w, entry(run_id, LedgerStatus.INTENT, t0),
          entry(run_id, LedgerStatus.COMMITTED, t0 + timedelta(seconds=1), ref="pr/1"))
    assert [e.idempotency_key for e in committed_entries(w.index, [run_id])] == [KEY]
    assert w.index.open_intents() == ()
    assert open_intents_as_in_doubt(w.index) == ()


def test_the_facts_are_the_same_after_a_rebuild_and_after_the_file_is_lost(
    tmp_path: Path, key: str
) -> None:
    data = tmp_path / "data"
    w = make_writer(data, key)
    first, t0 = intent_committed_retry(w)
    # A retry by a second run of the same work item, in its own trace.
    second = new_run(w)
    write(w, entry(second, LedgerStatus.INTENT, t0 + timedelta(seconds=3)),
          entry(second, LedgerStatus.FAILED, t0 + timedelta(seconds=4)))
    before = w.index.latest_by_status(KEY)
    assert statuses(before) == [LedgerStatus.COMMITTED, LedgerStatus.INTENT, LedgerStatus.FAILED]
    assert before[0].run_id == first and before[1].run_id == second
    assert w.index.entry_by_key(KEY).status is LedgerStatus.FAILED

    w.rebuild_index()  # every trace rebuilt from the JSONL, one by one (J-12)
    assert w.index.latest_by_status(KEY) == before
    assert w.index.entry_by_key(KEY).status is LedgerStatus.FAILED

    w.close()
    (data / "sentinel.db").unlink()  # the index file is lost: rebuilt from the JSONL alone
    for suffix in ("-wal", "-shm"):
        (data / f"sentinel.db{suffix}").unlink(missing_ok=True)
    w = make_writer(data, key)
    w.catch_up()
    assert w.index.latest_by_status(KEY) == before
    found = forge_rules.pr_facts_from_ledger(before, work_item_id=WORK_ITEM, now=utc_now())
    assert found.existing_open_pr == "pr/1"


def test_an_older_event_never_replaces_a_newer_fact(tmp_path: Path, key: str) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id = new_run(w)
    t0 = past()
    newer = entry(run_id, LedgerStatus.COMMITTED, t0 + timedelta(seconds=5), ref="pr/2")
    older = entry(run_id, LedgerStatus.COMMITTED, t0, ref="pr/1")
    write(w, newer, older)  # written out of order
    assert w.index.latest_by_status(KEY) == (newer,)


def test_a_compensated_pr_is_no_existing_pr_and_a_later_commit_is(
    tmp_path: Path, key: str
) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id = new_run(w)
    t0 = past()
    write(w, entry(run_id, LedgerStatus.INTENT, t0),
          entry(run_id, LedgerStatus.COMMITTED, t0 + timedelta(seconds=1), ref="pr/1"),
          entry(run_id, LedgerStatus.COMPENSATED, t0 + timedelta(seconds=2), ref="pr/1"),
          entry(run_id, LedgerStatus.INTENT, t0 + timedelta(seconds=3)))
    facts = w.index.latest_by_status(KEY)
    found = forge_rules.pr_facts_from_ledger(facts, work_item_id=WORK_ITEM, now=utc_now())
    assert found.existing_open_pr is None  # closed by the compensation, no new PR yet
    write(w, entry(run_id, LedgerStatus.COMMITTED, t0 + timedelta(seconds=4), ref="pr/2"))
    facts = w.index.latest_by_status(KEY)
    found = forge_rules.pr_facts_from_ledger(facts, work_item_id=WORK_ITEM, now=utc_now())
    assert found.existing_open_pr == "pr/2"


def test_keys_do_not_mix(tmp_path: Path, key: str) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id = new_run(w)
    other = forge_rules.open_pr_key("01JDQ8Z5V3W6X7Y8Z9ABCDEFGN")
    t0 = past()
    write(w, entry(run_id, LedgerStatus.COMMITTED, t0, ref="pr/9", idem=other))
    assert w.index.latest_by_status(KEY) == ()
    assert statuses(w.index.latest_by_status(other)) == [LedgerStatus.COMMITTED]


# --- the schema change (schema 3, P5-06a-ledgerr L1) -------------------------------------------


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def test_a_new_file_has_the_table_at_schema_3(tmp_path: Path) -> None:
    database = Database(tmp_path / "sentinel.db")
    conn = database.connection()
    assert "ledger_facts" in _tables(conn)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 3
    database.close()


def test_a_schema_2_file_without_the_table_gets_it_filled_from_the_ledger_rows(
    tmp_path: Path, key: str
) -> None:
    data = tmp_path / "data"
    w = make_writer(data, key)
    run_id = new_run(w)
    t0 = past()
    pushed = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGN"
    write(w, entry(run_id, LedgerStatus.INTENT, t0),
          entry(run_id, LedgerStatus.COMMITTED, t0 + timedelta(seconds=1), ref="pr/1"),
          entry(run_id, LedgerStatus.INTENT, t0, idem=forge_rules.open_pr_key(pushed)))
    w.close()
    conn = sqlite3.connect(data / "sentinel.db")
    conn.execute("DROP TABLE ledger_facts")  # a schema-2 file written before this change
    conn.execute("PRAGMA user_version = 2")
    conn.commit()
    conn.close()

    w = make_writer(data, key)  # opening it adds the table, filled from the ledger rows
    conn = w.database.connection()
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 3  # upgraded 2 -> 3
    assert statuses(w.index.latest_by_status(KEY)) == [LedgerStatus.COMMITTED]
    assert statuses(w.index.latest_by_status(forge_rules.open_pr_key(pushed))) == [
        LedgerStatus.INTENT
    ]
    # From now on a later INTENT keeps the COMMITTED fact.
    write(w, entry(run_id, LedgerStatus.INTENT, t0 + timedelta(seconds=2)))
    assert statuses(w.index.latest_by_status(KEY)) == [LedgerStatus.COMMITTED, LedgerStatus.INTENT]


def test_a_fact_replaced_before_the_upgrade_comes_back_with_a_rebuild(
    tmp_path: Path, key: str
) -> None:
    data = tmp_path / "data"
    w = make_writer(data, key)
    intent_committed_retry(w)
    w.close()
    conn = sqlite3.connect(data / "sentinel.db")
    conn.execute("DROP TABLE ledger_facts")
    conn.commit()
    conn.close()
    w = make_writer(data, key)
    # The upgrade fills the table from the ledger row, the latest entry only ...
    assert statuses(w.index.latest_by_status(KEY)) == [LedgerStatus.INTENT]
    # ... and a rebuild from the JSONL restores the COMMITTED fact (J-12).
    w.rebuild_index()
    assert statuses(w.index.latest_by_status(KEY)) == [LedgerStatus.COMMITTED, LedgerStatus.INTENT]


def test_a_newer_schema_is_still_refused(tmp_path: Path) -> None:
    from sentinel.storage.db import SchemaVersionError

    path = tmp_path / "sentinel.db"
    conn = sqlite3.connect(path)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    conn.commit()
    conn.close()
    with pytest.raises(SchemaVersionError):
        Database(path).connection()


def test_an_older_build_refuses_a_schema_3_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """P5-06a-ledgerr L1: a build that knows only schema 2 must refuse the file, never skip the
    ledger_facts table and let a later INTENT hide a COMMITTED again."""
    from sentinel.storage import db as db_mod

    database = Database(tmp_path / "sentinel.db")
    database.connection()
    database.close()
    monkeypatch.setattr(db_mod, "SCHEMA_VERSION", 2)
    with pytest.raises(db_mod.SchemaVersionError):
        Database(tmp_path / "sentinel.db").connection()

