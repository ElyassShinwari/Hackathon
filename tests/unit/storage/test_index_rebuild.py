# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""JSONL wins: catch-up and rebuild; projections; readers for other processes
(P2-03 acceptance (c); J-12; 14 L78, L184)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from sentinel.audit.chain import Chain
from sentinel.audit.writer import EventWriter
from sentinel.domain.common import new_ulid, utc_now
from sentinel.domain.events import EventScope
from sentinel.domain.evidence import LedgerStatus
from sentinel.domain.run import Run
from sink_support import (
    evidence_event,
    heartbeat,
    ledger_entry,
    ledger_event,
    make_writer,
    new_key,
    run_created,
    run_trace_path,
    system_event,
)


@pytest.fixture
def key() -> str:
    return new_key()


def populate(w: EventWriter) -> str:
    run_id = new_ulid()
    w.write(run_created(run_id))
    for _ in range(4):
        w.write(heartbeat(run_id))
    w.write(evidence_event(run_id))
    w.write(system_event())
    w.write(ledger_event(ledger_entry(run_id, "key-1", LedgerStatus.INTENT)))
    return run_id


def snapshot(w: EventWriter, run_id: str) -> dict:
    conn = w.database.connection()
    return {
        "anchor": w.index.anchor(EventScope.RUN, run_id),
        "system": w.index.anchor(EventScope.SYSTEM),
        "events": [
            tuple(r)
            for r in conn.execute(
                "SELECT trace_id, seq, ts, type, hash, offset, length FROM events ORDER BY 1, 2"
            )
        ],
        "evidence": w.index.evidence_for_run(run_id),
        "ledger": w.index.entries_for_run(run_id),
    }


def strip_rebuilt(snap: dict) -> dict:
    from dataclasses import replace

    return {
        **snap,
        "anchor": replace(snap["anchor"], rebuilt=False),
        "system": replace(snap["system"], rebuilt=False),
    }


def test_c_deleting_the_sqlite_file_is_repaired_from_the_jsonl(tmp_path: Path, key: str) -> None:
    data = tmp_path / "data"
    w = make_writer(data, key)
    run_id = populate(w)
    expected = snapshot(w, run_id)
    w.close()
    for suffix in ("", "-wal", "-shm"):
        Path(str(data / "sentinel.db") + suffix).unlink(missing_ok=True)

    w2 = make_writer(data, key)
    report = w2.catch_up()
    assert {t.trace_id: t.action for t in report.traces} == {run_id: "rebuilt", "system": "rebuilt"}
    assert report.clean
    rebuilt = snapshot(w2, run_id)
    assert rebuilt["anchor"].rebuilt and rebuilt["system"].rebuilt  # REBUILT, never MATCH
    assert strip_rebuilt(rebuilt) == strip_rebuilt(expected)
    assert w2.write(heartbeat(run_id)).seq == 8  # and the sequence continues


def test_c_a_deleted_file_is_also_repaired_by_the_next_write(tmp_path: Path, key: str) -> None:
    data = tmp_path / "data"
    w = make_writer(data, key)
    run_id = populate(w)
    for suffix in ("", "-wal", "-shm"):
        Path(str(data / "sentinel.db") + suffix).unlink(missing_ok=True)
    result = w.write(heartbeat(run_id))  # the same writer object, its database file gone
    assert result.persisted and result.seq == 8
    anchor = w.index.anchor(EventScope.RUN, run_id)
    assert anchor.seq == 8 and anchor.rebuilt
    assert len(w.index.events_since(EventScope.RUN, run_id, 0, 100)) == 8


def test_c_removed_last_rows_are_restored(tmp_path: Path, key: str) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id = populate(w)
    expected = snapshot(w, run_id)
    with w.database.transaction() as conn:
        conn.execute("DELETE FROM events WHERE trace_id = ? AND seq > 4", (run_id,))
        conn.execute("DELETE FROM evidence")
    report = w.catch_up()
    assert report.clean
    assert strip_rebuilt(snapshot(w, run_id)) == strip_rebuilt(expected)


def test_c_a_lagging_index_is_replayed_not_rebuilt(tmp_path: Path, key: str) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id = populate(w)
    with w.database.transaction() as conn:  # SQLite is consistent but two events behind
        conn.execute("DELETE FROM events WHERE trace_id = ? AND seq > 6", (run_id,))
        conn.execute("DELETE FROM ledger")
        last = conn.execute(
            "SELECT seq, hash FROM events WHERE trace_id = ? AND seq = 6", (run_id,)
        ).fetchone()
        # A real lag keeps the keyed seal of the older head (the failed SQLite step never
        # moved the row), so the simulated row carries that seal too (14 L184).
        conn.execute(
            "UPDATE traces SET seq = ?, hash = ?, mac = ? WHERE trace_id = ?",
            (6, last["hash"], Chain(key).anchor_mac(run_id, 6, last["hash"], False, False), run_id),
        )
    report = w.catch_up()
    result = next(t for t in report.traces if t.trace_id == run_id)
    assert result.action == "replayed" and result.replayed == 1
    anchor = w.index.anchor(EventScope.RUN, run_id)
    assert anchor.seq == 7 and not anchor.rebuilt
    assert w.index.entry_by_key("key-1").status is LedgerStatus.INTENT


def test_c_rebuild_index_forces_a_rebuild_and_keeps_primary_state(tmp_path: Path, key: str) -> None:
    from datetime import date
    from decimal import Decimal

    w = make_writer(tmp_path / "data", key)
    run_id = populate(w)
    w.state_store.add_day_spend(date(2026, 11, 27), Decimal("2"))
    report = w.rebuild_index()
    assert {t.action for t in report.traces} == {"rebuilt"}
    assert w.state_store.read_day_spend(date(2026, 11, 27)).usd == Decimal("2")
    assert w.index.anchor(EventScope.RUN, run_id).seq == 7


def test_a_cut_tail_is_reported_and_never_papered_over(tmp_path: Path, key: str) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id = populate(w)
    path = run_trace_path(tmp_path / "data", run_id)
    lines = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(b"".join(lines[:-2]))  # someone cut the last two events
    anchor_before = w.index.anchor(EventScope.RUN, run_id)

    report = w.catch_up()
    result = next(t for t in report.traces if t.trace_id == run_id)
    assert result.action == "anchor_ahead" and result.defects
    assert w.index.anchor(EventScope.RUN, run_id) == anchor_before  # the anchor is untouched
    assert w.write(heartbeat(run_id)).error_class == "anchor_mismatch"
    assert len(path.read_bytes().splitlines()) == len(lines) - 2  # nothing was appended


def test_a_missing_trace_file_is_reported(tmp_path: Path, key: str) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id = populate(w)
    run_trace_path(tmp_path / "data", run_id).unlink()
    report = w.catch_up()
    assert any("missing" in d for d in report.defects)


def test_projections_follow_ledger_and_evidence_events(tmp_path: Path, key: str) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id = new_ulid()
    w.write(run_created(run_id))
    assert w.write(evidence_event(run_id)).persisted
    assert [e.kind.value for e in w.index.evidence_for_run(run_id)] == ["lint_passed"]

    t0 = utc_now()
    assert w.write(ledger_event(ledger_entry(run_id, "k1", LedgerStatus.INTENT, when=t0))).persisted
    assert w.write(ledger_event(ledger_entry(run_id, "k2", LedgerStatus.INTENT, when=t0))).persisted
    assert {e.idempotency_key for e in w.index.open_intents()} == {"k1", "k2"}
    w.write(ledger_event(ledger_entry(run_id, "k1", LedgerStatus.COMMITTED)))
    assert {e.idempotency_key for e in w.index.open_intents()} == {"k2"}
    assert w.index.entry_by_key("k1").status is LedgerStatus.COMMITTED
    assert w.index.entry_by_key("missing") is None
    assert {e.idempotency_key for e in w.index.entries_for_run(run_id)} == {"k1", "k2"}
    # The reconciler reports k2 in doubt on the system trace; it is no longer an open intent.
    w.write(ledger_event(ledger_entry(run_id, "k2", LedgerStatus.IN_DOUBT), system=True))
    assert w.index.open_intents() == ()
    assert w.index.entry_by_key("k2").status is LedgerStatus.IN_DOUBT
    # Rebuilding from the JSONL gives the same ledger.
    w.rebuild_index()
    assert w.index.entry_by_key("k2").status is LedgerStatus.IN_DOUBT
    assert w.index.entry_by_key("k1").status is LedgerStatus.COMMITTED


def test_inconsistent_ledger_and_evidence_events_are_refused(tmp_path: Path, key: str) -> None:
    from sentinel.domain.events import EventDraft

    w = make_writer(tmp_path / "data", key)
    run_id = new_ulid()
    w.write(run_created(run_id))
    good = ledger_event(ledger_entry(run_id, "k", LedgerStatus.INTENT))
    wrong_type = EventDraft.model_validate(
        {**good.model_dump(mode="json"), "type": "ledger.committed"}
    )
    assert w.write(wrong_type).error_class == "invalid_event"
    other_run = ledger_event(ledger_entry(new_ulid(), "k", LedgerStatus.INTENT))
    mismatched = EventDraft.model_validate({**other_run.model_dump(mode="json"), "run_id": run_id})
    assert w.write(mismatched).error_class == "invalid_event"
    foreign_evidence = evidence_event(new_ulid()).model_dump(mode="json")
    foreign_evidence["run_id"] = run_id
    assert w.write(EventDraft.model_validate(foreign_evidence)).error_class == "invalid_event"
    assert w.head(EventScope.RUN, run_id).seq == 1


def test_readers_for_other_processes(tmp_path: Path, key: str) -> None:
    from sentinel.storage.db import Database
    from sentinel.storage.index import SqliteIndex
    from sentinel.storage.layout import StorageLayout

    w = make_writer(tmp_path / "data", key)
    run_id = populate(w)
    # A second reader object with its own connection, as another process would have.
    reader = SqliteIndex(Database(w.layout.db_path), StorageLayout(w.layout.data_dir))
    assert [e.seq for e in reader.events_since(EventScope.RUN, run_id, 0, 3)] == [1, 2, 3]
    assert [e.seq for e in reader.events_since(EventScope.RUN, run_id, 5, 100)] == [6, 7]
    assert reader.events_since(EventScope.RUN, run_id, 7, 100) == ()
    assert reader.head(EventScope.RUN, run_id).seq == 7
    assert reader.head(EventScope.SYSTEM).seq == 1
    assert reader.head(EventScope.RUN, new_ulid()).seq == 0
    assert [e.type.value for e in reader.events_since(EventScope.SYSTEM, None, 0, 10)] == [
        "kill.requested"
    ]
    with pytest.raises(ValueError):
        reader.events_since(EventScope.RUN, None, 0, 1)


def test_runs_are_saved_and_listed(tmp_path: Path, key: str) -> None:
    from sentinel.domain.run import Attempts, BudgetLimits, RunState, SandboxLevel, Usage

    w = make_writer(tmp_path / "data", key)
    now = utc_now()

    def make_run(run_id: str) -> Run:
        return Run(
            id=run_id,
            work_item_id=new_ulid(),
            repo_id="roombook",
            profile="judge",
            state=RunState.QUEUED,
            attempts=Attempts(reproduce_used=0, reproduce_max=2, fix_used=0, fix_max=3),
            limits=BudgetLimits(
                max_steps=40, max_tool_calls=60, max_tokens=1000, max_usd="1.5", max_wall_seconds=60
            ),
            usage=Usage(),
            models={"fixer": "m"},
            sandbox_level=SandboxLevel.DOCKER,
            created_at=now,
            updated_at=now,
            scripted=False,
        )

    a, b = make_run(new_ulid()), make_run(new_ulid())
    w.index.save_run(a)
    w.index.save_run(b)
    w.index.save_run(a)  # saving again replaces
    assert {r.id for r in w.index.list_runs()} == {a.id, b.id}
    assert w.index.read_run(a.id) == a
    assert w.index.read_run(new_ulid()) is None


def test_sqlite_holds_no_secret_even_in_the_wal(tmp_path: Path, key: str) -> None:
    from sink_support import FakeRedactor

    secret = "sv_" + new_key()[:24]
    redactor = FakeRedactor(secret)
    w = make_writer(tmp_path / "data", key, redactor)
    run_id = new_ulid()
    w.write(run_created(run_id, summary=f"x {secret}"))
    w.write(ledger_event(ledger_entry(run_id, f"k-{secret}", LedgerStatus.INTENT)))
    for suffix in ("", "-wal"):
        raw = Path(str(w.layout.db_path) + suffix)
        if raw.exists():
            assert secret.encode() not in raw.read_bytes()
    conn = sqlite3.connect(w.layout.db_path)
    assert not any(secret in str(row) for row in conn.execute("SELECT * FROM events"))
    assert not any(secret in str(row) for row in conn.execute("SELECT * FROM ledger"))
