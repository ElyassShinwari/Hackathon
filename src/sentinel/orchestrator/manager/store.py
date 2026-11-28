# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The run manager's own SQLite file (P3-03; 15 L-G4, L-G29; 04 POL-19, TH-12).

Why a second file: the P2-03 schema (`storage/db.py`) has no place for the queue, the seen-file
table or the duplicate counters, and this task may not edit it (brief item 9). So the manager
keeps `<data_dir>/manager.db`. It is NOT rebuildable from the JSONL traces: losing it loses the
queue, the dedupe memory and the seen-file table (the traces and the `runs` table stay intact).

Every state change is one `BEGIN IMMEDIATE` transaction, so two processes on one data directory
serialise on SQLite's write lock: the check-and-claim of admission is atomic across processes.

Item states: PENDING (key claimed, run not yet created), QUEUED, ACTIVE (admitted: holds the
repository), DONE (ended; `outcome` set), DUPLICATE (an ST-02 record; never started), CANCELLED
(a global kill took it while QUEUED). A rejected file is not an item (see `rejections`).
A repository is locked iff it has an ACTIVE item: there is no separate lock record that could go
stale (brief item 4). Process liveness is the owner's PID plus its start time.
"""

from __future__ import annotations

import contextlib
import os
import sqlite3
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from sentinel.domain.common import utc_now

DB_NAME = "manager.db"
SCHEMA_VERSION = 1
MAX_SYSTEM_NOTES = 500
MAX_REJECTIONS = 2000

_SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    seq           INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id       TEXT NOT NULL UNIQUE,
    run_id        TEXT,
    repo_id       TEXT NOT NULL,
    channel       TEXT NOT NULL,
    sender        TEXT,
    idem_key      TEXT NOT NULL,
    state         TEXT NOT NULL,
    outcome       TEXT,
    profile       TEXT NOT NULL,
    trigger_actor TEXT NOT NULL,
    trigger_chan  TEXT NOT NULL,
    dup_of        TEXT,
    work_item     TEXT NOT NULL,
    handle        TEXT,
    creator_pid   INTEGER NOT NULL,
    creator_start TEXT NOT NULL,
    owner_pid     INTEGER,
    owner_start   TEXT,
    wait_noted    INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS items_by_state ON items (state, seq);
CREATE INDEX IF NOT EXISTS items_by_repo ON items (repo_id, state);
CREATE TABLE IF NOT EXISTS keys (
    idem_key    TEXT PRIMARY KEY,
    first_item  TEXT NOT NULL,
    dup_records INTEGER NOT NULL DEFAULT 0,
    dup_counter INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS seen_files (
    dev INTEGER NOT NULL, ino INTEGER NOT NULL, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL,
    item_id TEXT, PRIMARY KEY (dev, ino, size, mtime_ns)
);
CREATE TABLE IF NOT EXISTS rejections (
    id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS system_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, detail TEXT NOT NULL, at TEXT NOT NULL
);
"""


def _now() -> str:
    return utc_now().strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _stat_fields(pid: int) -> list[str] | None:
    try:
        with open(f"/proc/{pid}/stat", "rb") as handle:
            data = handle.read().decode("ascii", "replace")
        # The command name sits in parentheses and may hold spaces: split after the last ")".
        return data[data.rindex(")") + 2 :].split()
    except (OSError, ValueError):
        return None


def process_start_token(pid: int) -> str:
    """A string that identifies one incarnation of `pid` (its start time, `/proc/<pid>/stat`
    field 22), so a reused PID is never mistaken for the old owner. Empty where /proc is absent
    (liveness then rests on the PID alone; the PR notes the limit)."""
    fields = _stat_fields(pid)
    try:
        return "" if fields is None else fields[19]
    except IndexError:
        return ""


def pid_alive(pid: int, start: str) -> bool:
    """True when that exact process incarnation still exists. A zombie counts as dead."""
    if pid <= 0:
        return False
    fields = _stat_fields(pid)
    if fields is not None and len(fields) > 19:
        if fields[0] == "Z":
            return False
        return not start or fields[19] == start
    if os.path.isdir("/proc/self"):  # /proc exists but this PID does not
        return False
    try:  # no /proc: the PID alone
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@dataclass(frozen=True)
class Item:
    seq: int
    item_id: str
    run_id: str | None
    repo_id: str
    channel: str
    sender: str | None
    idem_key: str
    state: str
    outcome: str | None
    profile: str
    trigger_actor: str
    trigger_chan: str
    dup_of: str | None
    work_item: str
    handle: str | None
    creator_pid: int
    creator_start: str
    owner_pid: int | None
    owner_start: str | None
    wait_noted: bool


def _item(row: sqlite3.Row) -> Item:
    data = dict(row)
    data.pop("created_at")
    data.pop("updated_at")
    data["wait_noted"] = bool(data["wait_noted"])
    return Item(**data)


class ManagerStore:
    def __init__(self, data_dir: Path, busy_timeout_s: float = 10.0) -> None:
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / DB_NAME
        self.busy_timeout_s = float(busy_timeout_s)
        self._local = threading.local()
        self.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.pid = os.getpid()
        self.start = process_start_token(self.pid)
        self.connection()  # create the schema now

    def connection(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is not None and self._local.pid == os.getpid():
            return conn
        conn = sqlite3.connect(
            self.path, timeout=self.busy_timeout_s, isolation_level=None, check_same_thread=False
        )
        conn.row_factory = sqlite3.Row
        conn.execute(f"PRAGMA busy_timeout = {int(self.busy_timeout_s * 1000)}")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = FULL")
        if conn.execute("PRAGMA user_version").fetchone()[0] < SCHEMA_VERSION:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("PRAGMA user_version").fetchone()[0] < SCHEMA_VERSION:
                for statement in _SCHEMA.split(";"):
                    if statement.strip():
                        conn.execute(statement)
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.execute("COMMIT")
        with contextlib.suppress(OSError):
            os.chmod(self.path, 0o600)
        self._local.conn = conn
        self._local.pid = os.getpid()
        return conn

    @contextlib.contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        conn = self.connection()
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            with contextlib.suppress(sqlite3.Error):
                conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")

    # -- reads --------------------------------------------------------------------------------

    def get(self, item_id: str) -> Item | None:
        row = self.connection().execute("SELECT * FROM items WHERE item_id=?", (item_id,)).fetchone()
        return None if row is None else _item(row)

    def by_run(self, run_id: str) -> Item | None:
        row = self.connection().execute("SELECT * FROM items WHERE run_id=?", (run_id,)).fetchone()
        return None if row is None else _item(row)

    def count(self, *states: str) -> int:
        marks = ",".join("?" * len(states))
        row = self.connection().execute(
            f"SELECT COUNT(*) FROM items WHERE state IN ({marks})", states
        ).fetchone()
        return int(row[0])

    def items(self, *states: str) -> list[Item]:
        marks = ",".join("?" * len(states))
        rows = self.connection().execute(
            f"SELECT * FROM items WHERE state IN ({marks}) ORDER BY seq", states
        )
        return [_item(r) for r in rows]

    def key_row(self, idem_key: str) -> tuple[str, int, int] | None:
        row = self.connection().execute(
            "SELECT first_item, dup_records, dup_counter FROM keys WHERE idem_key=?", (idem_key,)
        ).fetchone()
        return None if row is None else (row[0], row[1], row[2])

    def seen(self, key: tuple[int, int, int, int]) -> bool:
        row = self.connection().execute(
            "SELECT 1 FROM seen_files WHERE dev=? AND ino=? AND size=? AND mtime_ns=?", key
        ).fetchone()
        return row is not None

    def seen_row(self, key: tuple[int, int, int, int]) -> str | None:
        """None: never seen. "": seen and rejected (no item). Else the item ID it became."""
        row = self.connection().execute(
            "SELECT item_id FROM seen_files WHERE dev=? AND ino=? AND size=? AND mtime_ns=?", key
        ).fetchone()
        return None if row is None else (row[0] or "")

    def notes(self) -> list[tuple[str, str]]:
        rows = self.connection().execute("SELECT name, detail FROM system_notes ORDER BY id")
        return [(r[0], r[1]) for r in rows]

    def rejection_codes(self) -> list[str]:
        return [r[0] for r in self.connection().execute("SELECT code FROM rejections ORDER BY id")]

    # -- bounded side tables --------------------------------------------------------------------

    def add_note(self, name: str, detail: str) -> None:
        with self.tx() as conn:
            conn.execute(
                "INSERT INTO system_notes (name, detail, at) VALUES (?,?,?)",
                (name[:80], detail[:200], _now()),
            )
            conn.execute(
                "DELETE FROM system_notes WHERE id <= (SELECT MAX(id) FROM system_notes) - ?",
                (MAX_SYSTEM_NOTES,),
            )

    def add_rejection(self, code: str, seen_key: tuple[int, int, int, int] | None) -> None:
        with self.tx() as conn:
            conn.execute("INSERT INTO rejections (code, at) VALUES (?,?)", (code[:40], _now()))
            conn.execute(
                "DELETE FROM rejections WHERE id <= (SELECT MAX(id) FROM rejections) - ?",
                (MAX_REJECTIONS,),
            )
            if seen_key is not None:
                conn.execute(
                    "INSERT OR IGNORE INTO seen_files (dev, ino, size, mtime_ns, item_id) "
                    "VALUES (?,?,?,?,NULL)",
                    seen_key,
                )
