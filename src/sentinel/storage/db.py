# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The SQLite file: schema, pragmas and per-thread connections (03 §10; 13 §2 L29).

WAL mode, foreign keys on, a busy timeout from config and `synchronous=FULL`, because the kill
record and the budget stop must survive a crash. A connection belongs to one thread; the
database reopens itself if its file was deleted or replaced (the rebuild path, J-12).

Tables (`PRAGMA user_version` is the schema version):

- `traces`: one row per trace: the head anchor (`seq`, `hash`), `final` (closed at a terminal
  state, 03 §4), `rebuilt` (the row was rebuilt from the JSONL, so an anchor check must say
  REBUILT, never MATCH; 14 L184) and `mac`, the keyed seal of those four values written by the
  event writer (`Chain.anchor_mac`; schema 2, P2-12b C-01). A row without a valid `mac` is not
  evidence: `trace verify` reports it as MISMATCH.
- `events`: the index of every event: where its line sits in the JSONL file (offset, length).
- `runs`: the Run record as saved by the orchestrator (the contract's `Run`).
- `evidence`: projection of `evidence.recorded` events (14 L78).
- `ledger`: projection of `ledger.*` events, one row per idempotency key: its latest entry
  (14 L78). The IN_DOUBT reporting and the kill report read it.
- `ledger_facts`: projection of the same events, one row per (idempotency key, status): the
  newest entry that carried that status. A later status never replaces it, so a COMMITTED
  `open_pr` stays visible to POL-12 check 7 after a later INTENT of its key (RT-ACT-20).
  Additive within schema 2: a schema-2 file without the table gets it on open, filled from
  the `ledger` rows (an entry that a later one had already replaced is only in the JSONL;
  a rebuild of the index restores it, J-12).
- `kill_switch`: the one global KillSwitchRecord (13 §2 L29, L61).
- `budget_stop`: the one persisted global budget stop (13 §2 L46).
- `day_spend`: settled spend per UTC day (13 §2 L35).
"""

from __future__ import annotations

import contextlib
import os
import random
import sqlite3
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Final

SCHEMA_VERSION: Final = 3

_SCHEMA: Final = """
CREATE TABLE IF NOT EXISTS traces (
    trace_id   TEXT PRIMARY KEY,
    scope      TEXT NOT NULL CHECK (scope IN ('run', 'system')),
    run_id     TEXT,
    seq        INTEGER NOT NULL DEFAULT 0,
    hash       TEXT,
    final      INTEGER NOT NULL DEFAULT 0,
    rebuilt    INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    mac        TEXT
);
CREATE TABLE IF NOT EXISTS events (
    trace_id TEXT NOT NULL REFERENCES traces (trace_id),
    seq      INTEGER NOT NULL,
    ts       TEXT NOT NULL,
    type     TEXT NOT NULL,
    state    TEXT,
    actor    TEXT NOT NULL,
    hash     TEXT NOT NULL,
    offset   INTEGER NOT NULL,
    length   INTEGER NOT NULL,
    PRIMARY KEY (trace_id, seq)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS runs (
    run_id     TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    doc        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS evidence (
    trace_id TEXT NOT NULL REFERENCES traces (trace_id),
    seq      INTEGER NOT NULL,
    run_id   TEXT NOT NULL,
    kind     TEXT NOT NULL,
    status   TEXT NOT NULL,
    doc      TEXT NOT NULL,
    PRIMARY KEY (trace_id, seq)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS evidence_by_run ON evidence (run_id);
CREATE TABLE IF NOT EXISTS ledger (
    idempotency_key TEXT PRIMARY KEY,
    run_id          TEXT NOT NULL,
    action          TEXT NOT NULL,
    status          TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    trace_id        TEXT NOT NULL REFERENCES traces (trace_id),
    seq             INTEGER NOT NULL,
    doc             TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ledger_by_run ON ledger (run_id);
CREATE INDEX IF NOT EXISTS ledger_by_status ON ledger (status);
CREATE TABLE IF NOT EXISTS ledger_facts (
    idempotency_key TEXT NOT NULL,
    status          TEXT NOT NULL,
    run_id          TEXT NOT NULL,
    action          TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    trace_id        TEXT NOT NULL REFERENCES traces (trace_id),
    seq             INTEGER NOT NULL,
    doc             TEXT NOT NULL,
    PRIMARY KEY (idempotency_key, status)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS kill_switch (
    id  INTEGER PRIMARY KEY CHECK (id = 1),
    doc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS budget_stop (
    id  INTEGER PRIMARY KEY CHECK (id = 1),
    doc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS day_spend (
    utc_day TEXT PRIMARY KEY,
    usd     TEXT NOT NULL
);
"""

_LEDGER_FACTS: Final = "ledger_facts"
#: Runs once, when the table is created in a file that has a `ledger` table already: the
#: `ledger` key is unique, so each (key, status) pair is too.
_FILL_LEDGER_FACTS: Final = (
    "INSERT INTO ledger_facts (idempotency_key, status, run_id, action, created_at, updated_at, "
    "trace_id, seq, doc) SELECT idempotency_key, status, run_id, action, created_at, updated_at, "
    "trace_id, seq, doc FROM ledger"
)


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone()
    return row is not None


class SchemaVersionError(RuntimeError):
    """The database was written by a newer schema; refuse rather than guess."""


class Database:
    """One SQLite file. `connection()` gives the calling thread its own connection."""

    def __init__(self, path: Path, busy_timeout_s: float = 5.0) -> None:
        self.path = Path(path)
        self.busy_timeout_s = float(busy_timeout_s)
        self._local = threading.local()
        self._open: list[sqlite3.Connection] = []
        self._open_lock = threading.Lock()

    # -- connections --------------------------------------------------------------------------

    def _identity(self) -> tuple[int, int] | None:
        try:
            st = os.stat(self.path)
        except FileNotFoundError:
            return None
        return (st.st_dev, st.st_ino)

    def _connect(self) -> sqlite3.Connection:
        # Several connections (threads or processes, e.g. `stop` while a run starts) can open a
        # fresh database at the same moment. Switching to WAL and creating the schema can then
        # fail with "database is locked" without waiting for the busy handler. Setup is retried
        # until the busy timeout ends, so a racing opener never loses its work (L207).
        deadline = time.monotonic() + self.busy_timeout_s
        delay = 0.005
        while True:
            conn = sqlite3.connect(
                self.path,
                timeout=self.busy_timeout_s,
                isolation_level=None,  # autocommit; transactions are explicit
                check_same_thread=False,
            )
            try:
                conn.row_factory = sqlite3.Row
                conn.execute(f"PRAGMA busy_timeout = {int(self.busy_timeout_s * 1000)}")
                conn.execute("PRAGMA journal_mode = WAL")
                conn.execute("PRAGMA foreign_keys = ON")
                conn.execute("PRAGMA synchronous = FULL")
                self._ensure_schema(conn)
            except sqlite3.OperationalError as exc:
                conn.close()
                text = str(exc).lower()
                if ("locked" not in text and "busy" not in text) or time.monotonic() >= deadline:
                    raise
                time.sleep(delay + random.uniform(0, delay))
                delay = min(delay * 2, 0.1)
                continue
            except BaseException:
                conn.close()
                raise
            break
        with contextlib.suppress(OSError):
            os.chmod(self.path, 0o600)
        return conn

    @staticmethod
    def _schema_current(conn: sqlite3.Connection) -> bool:
        """The file has this schema in full, the additive `ledger_facts` table included. A
        newer schema is never changed here (the version check refuses it on open)."""
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA_VERSION:
            return version > SCHEMA_VERSION
        return _has_table(conn, _LEDGER_FACTS)

    @staticmethod
    def _ensure_schema(conn: sqlite3.Connection) -> None:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise SchemaVersionError(f"database schema {version} is newer than {SCHEMA_VERSION}")
        if Database._schema_current(conn):
            return
        conn.execute("BEGIN IMMEDIATE")
        # Re-read under the write lock: another opener may have created the schema meanwhile.
        if Database._schema_current(conn):
            conn.execute("COMMIT")
            return
        try:
            fill_facts = not _has_table(conn, _LEDGER_FACTS)
            for statement in _SCHEMA.split(";"):
                if statement.strip():
                    conn.execute(statement)
            # Schema 1 -> 2: the anchor seal. Old rows keep a NULL seal; the writer rebuilds
            # such a trace's rows (flagged REBUILT) before it next writes to it.
            columns = {row[1] for row in conn.execute("PRAGMA table_info(traces)")}
            if "mac" not in columns:
                conn.execute("ALTER TABLE traces ADD COLUMN mac TEXT")
            # Schema 2 -> 3 (RT-ACT-20; P5-06a-ledgerr L1): the per-status ledger facts start
            # from the ledger's rows, the latest entry of every key (empty in a new file). The
            # version bump makes an older build refuse this file instead of skipping the table.
            if fill_facts:
                conn.execute(_FILL_LEDGER_FACTS)
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")

    def connection(self) -> sqlite3.Connection:
        identity = self._identity()
        held = getattr(self._local, "conn", None)
        if (
            held is not None
            and identity is not None
            and self._local.pid == os.getpid()
            and self._local.identity == identity
        ):
            return held
        if held is not None:
            with contextlib.suppress(sqlite3.Error):
                held.close()
        conn = self._connect()
        self._local.conn = conn
        self._local.pid = os.getpid()
        self._local.identity = self._identity()
        with self._open_lock:
            self._open.append(conn)
        return conn

    @contextlib.contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """`BEGIN IMMEDIATE` ... commit, or rollback on any exception."""
        conn = self.connection()
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            with contextlib.suppress(sqlite3.Error):
                conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")

    def close(self) -> None:
        """Close every connection this object opened (call when no thread is using it)."""
        with self._open_lock:
            conns, self._open = self._open, []
        for conn in conns:
            with contextlib.suppress(sqlite3.Error):
                conn.close()
        self._local = threading.local()
