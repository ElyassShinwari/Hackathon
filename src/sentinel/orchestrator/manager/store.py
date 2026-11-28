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
import fcntl
import os
import sqlite3
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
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
    kill_pending  INTEGER NOT NULL DEFAULT 0,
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


def _ts(value: datetime) -> str:
    """The store's timestamp text: UTC, milliseconds, `Z`. Fixed width, so the text order of
    two values is their time order (the kill cutoff compares `created_at` as text, N1)."""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _now() -> str:
    return _ts(utc_now())


def _boot_id() -> str:
    try:
        with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def _read_stat(pid: int) -> tuple[list[str] | None, str]:
    """(fields, "ok") | (None, "gone") when /proc/<pid> certainly does not exist | (None,
    "error") for any other failure. Only "gone" is evidence of death."""
    try:
        with open(f"/proc/{pid}/stat", "rb") as handle:
            data = handle.read().decode("ascii", "replace")
        return data[data.rindex(")") + 2 :].split(), "ok"
    except FileNotFoundError:
        return None, "gone"
    except ProcessLookupError:
        return None, "gone"
    except (OSError, ValueError):
        return None, "error"


def _pid_ns(pid: int | None = None) -> str:
    """The PID namespace of `pid` (default: this process), `pid:[<inode>]`, or "" if unknown."""
    try:
        return os.readlink(f"/proc/{'self' if pid is None else pid}/ns/pid")
    except OSError:
        return ""


def process_start_token(pid: int) -> str:
    """Identifies one incarnation of `pid`: `<boot_id>/<pid namespace>/<start ticks>`
    (`/proc/<pid>/stat` field 22), so a reused PID, a PID from before a reboot or a PID of
    another namespace is never mistaken for the old owner."""
    fields, _ = _read_stat(pid)
    try:
        return "" if fields is None else f"{_boot_id()}/{_pid_ns(pid)}/{fields[19]}"
    except IndexError:
        return ""


def _parse_token(start: str) -> tuple[str, str | None, str]:
    """(boot, namespace, ticks). The namespace is None for a token from before the namespace
    field (judged as before); "" when the creator could not read its own."""
    parts = start.split("/")
    if len(parts) == 3:
        return parts[0], parts[1], parts[2]
    if len(parts) == 2:
        return parts[0], None, parts[1]
    return "", None, start


def pid_alive(pid: int, start: str) -> bool:
    """False only on positive evidence of death: the process is gone (/proc says so AND
    `kill(pid, 0)` agrees), it is a zombie, its start token differs, or it is from another
    boot. Every failed or unclear read counts as ALIVE (fail safe, the L119 pattern): the
    cost is a lock that waits, never a second run on a live repository (H4). An owner from
    another PID namespace, or one where only one side knows its namespace, cannot be judged
    from here (its PID means nothing in ours), so it counts as ALIVE (the H4 namespace
    residual). Equal namespaces, also both unknown (a host without `/proc/<pid>/ns`), are
    judged as before, so such a host never holds a dead owner's lock for good."""
    if pid <= 0:
        return False
    ticks = ""
    if start:
        boot, ns, ticks = _parse_token(start)
        here = _boot_id()
        if boot and here and boot != here:
            return False  # another boot: every process of every namespace is gone
        if ns is not None and ns != _pid_ns():
            return True
    fields, status = _read_stat(pid)
    if status == "ok" and fields is not None and len(fields) > 19:
        if fields[0] == "Z":
            return False
        if start:
            return ticks == fields[19]
        return True
    if status == "gone":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except OSError:
            return True
        return True  # /proc says gone but the PID answers: another namespace; unclear = alive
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
    kill_pending: bool = False


def _item(row: sqlite3.Row) -> Item:
    data = dict(row)
    data.pop("created_at")
    data.pop("updated_at")
    data["wait_noted"] = bool(data["wait_noted"])
    data["kill_pending"] = bool(data["kill_pending"])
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
        try:
            conn.execute("COMMIT")
        except BaseException:
            # A failed COMMIT must not leave the write lock held by this thread's connection.
            with contextlib.suppress(sqlite3.Error):
                conn.execute("ROLLBACK")
            with contextlib.suppress(sqlite3.Error):
                conn.close()
            self._local.conn = None
            raise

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


LOCK_NAME = "manager.lock"


class AlreadyRunning(RuntimeError):
    """A second watcher was started on one data directory."""


class InstanceLock:
    """One watcher per data directory: an exclusive `flock`, released by the kernel when the
    process dies, so a crash never leaves a stale lock."""

    def __init__(self, data_dir: Path) -> None:
        self._path = Path(data_dir) / LOCK_NAME
        self._fd: int | None = None

    def acquire(self) -> None:
        if self._fd is not None:
            return
        fd = os.open(self._path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            raise AlreadyRunning(
                "another SENTINEL inbox watcher already runs on this data directory"
            ) from None
        self._fd = fd

    def release(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None
