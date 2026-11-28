# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The event index and the projections, and their readers (03 §10; 14 L78, L79).

`apply_event` is the only code that fills `traces`, `events`, `evidence` and `ledger`. The writer
calls it inside its transaction, and the catch-up and rebuild functions call it while replaying
the JSONL, so the live path and the rebuilt path cannot diverge (J-12).

`SqliteIndex` is the read side for other processes (`status`, `trace show`, the live page): the
`TraceReader` and `LedgerReader` of the contracts, plus the evidence read, the trace head and the
anchor. It also holds `save_run`, which the orchestrator calls (see the PR description: the Run
record has fields that no event carries, so the contract has no other way to persist it).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sentinel.domain.common import utc_now
from sentinel.domain.events import Event, EventScope, EventType, TraceHead
from sentinel.domain.evidence import Evidence, LedgerAction, LedgerEntry, LedgerStatus
from sentinel.domain.run import Run
from sentinel.storage.db import Database
from sentinel.storage.layout import StorageLayout

#: `ledger.*` event type -> the status its entry must carry.
LEDGER_EVENT_STATUS: dict[EventType, LedgerStatus] = {
    EventType.LEDGER_INTENT: LedgerStatus.INTENT,
    EventType.LEDGER_COMMITTED: LedgerStatus.COMMITTED,
    EventType.LEDGER_FAILED: LedgerStatus.FAILED,
    EventType.LEDGER_IN_DOUBT: LedgerStatus.IN_DOUBT,
    EventType.LEDGER_COMPENSATED: LedgerStatus.COMPENSATED,
}


#: (trace_id, seq, hash, final, rebuilt) -> the keyed anchor seal (`Chain.anchor_mac`).
AnchorSeal = Callable[[str, int, "str | None", bool, bool], str]


def trace_id_of(event: Event) -> str:
    return "system" if event.run_id is None else event.run_id


def _now() -> str:
    return _stamp(utc_now())


def _stamp(value: datetime) -> str:
    """The stored form of a contract timestamp (`UtcDatetime`: UTC, milliseconds), so text
    order is time order in SQL."""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def apply_event(
    conn: sqlite3.Connection,
    event: Event,
    *,
    offset: int,
    length: int,
    rebuilt: bool = False,
    seal: AnchorSeal | None = None,
) -> None:
    """Index one event and update its projections. Call inside a transaction.

    `seal` is the writer's keyed anchor seal (14 L184). Without it the row's `mac` is cleared,
    so an anchor moved by code that does not hold the key never carries a valid seal."""
    trace_id = trace_id_of(event)
    conn.execute(
        "INSERT INTO traces (trace_id, scope, run_id, seq, hash, final, rebuilt, updated_at) "
        "VALUES (?, ?, ?, 0, NULL, 0, ?, ?) ON CONFLICT (trace_id) DO NOTHING",
        (trace_id, event.scope.value, event.run_id, int(rebuilt), _now()),
    )
    conn.execute(
        "INSERT INTO events (trace_id, seq, ts, type, state, actor, hash, offset, length) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            trace_id,
            event.seq,
            event.model_dump(mode="json")["ts"],
            event.type.value,
            None if event.state is None else event.state.value,
            event.actor.value,
            event.hash,
            offset,
            length,
        ),
    )
    if event.type is EventType.EVIDENCE_RECORDED:
        evidence = Evidence.model_validate(event.data["evidence"])
        conn.execute(
            "INSERT INTO evidence (trace_id, seq, run_id, kind, status, doc) VALUES (?,?,?,?,?,?)",
            (
                trace_id,
                event.seq,
                evidence.run_id,
                evidence.kind.value,
                evidence.status.value,
                evidence.model_dump_json(),
            ),
        )
    elif event.type in LEDGER_EVENT_STATUS:
        entry = LedgerEntry.model_validate(event.data["entry"])
        dumped = entry.model_dump(mode="json")
        row = (
            entry.idempotency_key,
            entry.run_id,
            entry.action.value,
            entry.status.value,
            dumped["created_at"],
            dumped["updated_at"],
            trace_id,
            event.seq,
            entry.model_dump_json(),
        )
        # Order-independent: an older update never overwrites a newer one (rebuild per trace).
        # `ledger` keeps the latest entry of the key; `ledger_facts` the newest entry of each
        # status, so a later INTENT never hides a COMMITTED entry (RT-ACT-20).
        for table, conflict in (("ledger", "idempotency_key"),
                                ("ledger_facts", "idempotency_key, status")):
            conn.execute(
                f"INSERT INTO {table} (idempotency_key, run_id, action, status, created_at, "
                "updated_at, trace_id, seq, doc) VALUES (?,?,?,?,?,?,?,?,?) "
                f"ON CONFLICT ({conflict}) DO UPDATE SET run_id = excluded.run_id, "
                "action = excluded.action, status = excluded.status, "
                "updated_at = excluded.updated_at, trace_id = excluded.trace_id, "
                "seq = excluded.seq, doc = excluded.doc "
                f"WHERE excluded.updated_at >= {table}.updated_at",
                row,
            )
    conn.execute(
        "UPDATE traces SET seq = ?, hash = ?, final = final OR ?, updated_at = ? "
        "WHERE trace_id = ?",
        (event.seq, event.hash, int(event.type is EventType.TRACE_CLOSED), _now(), trace_id),
    )
    mac: str | None = None
    if seal is not None:
        row = conn.execute(
            "SELECT seq, hash, final, rebuilt FROM traces WHERE trace_id = ?", (trace_id,)
        ).fetchone()
        mac = seal(trace_id, int(row[0]), row[1], bool(row[2]), bool(row[3]))
    conn.execute("UPDATE traces SET mac = ? WHERE trace_id = ?", (mac, trace_id))


def delete_trace_rows(conn: sqlite3.Connection, trace_id: str) -> None:
    """Drop one trace's index and projections before a rebuild. Call inside a transaction."""
    conn.execute("DELETE FROM ledger WHERE trace_id = ?", (trace_id,))
    conn.execute("DELETE FROM ledger_facts WHERE trace_id = ?", (trace_id,))
    conn.execute("DELETE FROM evidence WHERE trace_id = ?", (trace_id,))
    conn.execute("DELETE FROM events WHERE trace_id = ?", (trace_id,))
    conn.execute("DELETE FROM traces WHERE trace_id = ?", (trace_id,))


@dataclass(frozen=True)
class TraceAnchor:
    """The SQLite anchor of a trace, for `trace verify` (14 L184)."""

    trace_id: str
    seq: int
    hash: str | None
    final: bool
    #: True when the row was rebuilt from the JSONL: compare as REBUILT, never MATCH.
    rebuilt: bool


class SqliteIndex:
    """Readers over the index: safe from any process (WAL)."""

    def __init__(self, database: Database, layout: StorageLayout) -> None:
        self._db = database
        self._layout = layout

    # -- runs ---------------------------------------------------------------------------------

    def save_run(self, run: Run) -> None:
        """Insert or replace the Run record (the orchestrator's persistence call)."""
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO runs (run_id, created_at, doc) VALUES (?, ?, ?) "
                "ON CONFLICT (run_id) DO UPDATE SET doc = excluded.doc",
                (run.id, run.model_dump(mode="json")["created_at"], run.model_dump_json()),
            )

    def list_runs(self) -> tuple[Run, ...]:
        rows = self._db.connection().execute("SELECT doc FROM runs ORDER BY created_at, run_id")
        return tuple(Run.model_validate_json(row["doc"]) for row in rows)

    def read_run(self, run_id: str) -> Run | None:
        row = (
            self._db.connection()
            .execute("SELECT doc FROM runs WHERE run_id = ?", (run_id,))
            .fetchone()
        )
        return None if row is None else Run.model_validate_json(row["doc"])

    # -- events -------------------------------------------------------------------------------

    def events_since(
        self, scope: EventScope, run_id: str | None, after_seq: int, limit: int
    ) -> tuple[Event, ...]:
        """Validated events with `seq` > `after_seq`, oldest first, read from the JSONL file."""
        trace_id = self._trace_id(scope, run_id)
        rows = self._db.connection().execute(
            "SELECT offset, length FROM events WHERE trace_id = ? AND seq > ? ORDER BY seq LIMIT ?",
            (trace_id, after_seq, max(0, limit)),
        )
        found = rows.fetchall()
        if not found:
            return ()
        events = []
        with open(self._layout.trace_path(trace_id), "rb") as handle:
            for row in found:
                handle.seek(row["offset"])
                events.append(Event.model_validate_json(handle.read(row["length"])))
        return tuple(events)

    def head(self, scope: EventScope, run_id: str | None = None) -> TraceHead:
        """The head recorded in SQLite (updated with every event)."""
        anchor = self.anchor(scope, run_id)
        return TraceHead(
            scope=scope,
            run_id=run_id,
            seq=0 if anchor is None else anchor.seq,
            hash=None if anchor is None else anchor.hash,
            final=False if anchor is None else anchor.final,
        )

    def anchor(self, scope: EventScope, run_id: str | None = None) -> TraceAnchor | None:
        trace_id = self._trace_id(scope, run_id)
        row = (
            self._db.connection()
            .execute(
                "SELECT trace_id, seq, hash, final, rebuilt FROM traces WHERE trace_id = ?",
                (trace_id,),
            )
            .fetchone()
        )
        if row is None:
            return None
        return TraceAnchor(
            trace_id=row["trace_id"],
            seq=row["seq"],
            hash=row["hash"],
            final=bool(row["final"]),
            rebuilt=bool(row["rebuilt"]),
        )

    @staticmethod
    def _trace_id(scope: EventScope, run_id: str | None) -> str:
        if scope is EventScope.SYSTEM:
            if run_id is not None:
                raise ValueError("the system trace has no run_id")
            return "system"
        if run_id is None:
            raise ValueError("a run trace needs a run_id")
        return run_id

    # -- evidence and ledger ------------------------------------------------------------------

    def evidence_for_run(self, run_id: str) -> tuple[Evidence, ...]:
        rows = self._db.connection().execute(
            "SELECT doc FROM evidence WHERE run_id = ? ORDER BY trace_id, seq", (run_id,)
        )
        return tuple(Evidence.model_validate_json(row["doc"]) for row in rows)

    def entries_for_run(self, run_id: str) -> tuple[LedgerEntry, ...]:
        rows = self._db.connection().execute(
            "SELECT doc FROM ledger WHERE run_id = ? ORDER BY created_at, idempotency_key",
            (run_id,),
        )
        return tuple(LedgerEntry.model_validate_json(row["doc"]) for row in rows)

    def entry_by_key(self, idempotency_key: str) -> LedgerEntry | None:
        row = (
            self._db.connection()
            .execute("SELECT doc FROM ledger WHERE idempotency_key = ?", (idempotency_key,))
            .fetchone()
        )
        return None if row is None else LedgerEntry.model_validate_json(row["doc"])

    def latest_by_status(self, idempotency_key: str) -> tuple[LedgerEntry, ...]:
        """The newest entry of each status this key has carried, oldest first (RT-ACT-20).

        `entry_by_key` gives the latest entry only, so a later INTENT replaces a COMMITTED one
        there. Here the COMMITTED entry stays, beside the later ones: POL-12 check 7 reads it
        through the run table (any COMMITTED `open_pr` that no later COMPENSATED entry closed
        is an existing PR). `open_intents`, `entries_for_run` and `entry_by_key` still read
        the latest state."""
        rows = self._db.connection().execute(
            "SELECT doc FROM ledger_facts WHERE idempotency_key = ? ORDER BY updated_at, status",
            (idempotency_key,),
        )
        return tuple(LedgerEntry.model_validate_json(row["doc"]) for row in rows)

    def facts_since(self, action: LedgerAction, since: datetime) -> tuple[LedgerEntry, ...]:
        """The newest entry of each status, for every key of `action`, created or updated at
        or after `since`, oldest first (POL-12 check 8; RT-ACT-20). A key's newest entry is
        among them whenever any entry of it was updated in the window, so check 8 sees both
        its latest status and a COMMITTED entry in the window, whatever came after it. The
        run records are not needed to find the key."""
        stamp = _stamp(since)
        rows = self._db.connection().execute(
            "SELECT doc FROM ledger_facts WHERE action = ? AND (created_at >= ? "
            "OR updated_at >= ?) ORDER BY updated_at, idempotency_key, status",
            (action.value, stamp, stamp),
        )
        return tuple(LedgerEntry.model_validate_json(row["doc"]) for row in rows)

    def open_intents(self) -> tuple[LedgerEntry, ...]:
        rows = self._db.connection().execute(
            "SELECT doc FROM ledger WHERE status = ? ORDER BY created_at, idempotency_key",
            (LedgerStatus.INTENT.value,),
        )
        return tuple(LedgerEntry.model_validate_json(row["doc"]) for row in rows)
