# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""EventSink fault wrappers for K13 and K14 (16 L-I41; 05 §5 K14; L-K13: simulate, never
inflict). A "full disk" is an ENOSPC-class failed write returned by a wrapper; no test fills a
host file system. A "slow writer" blocks each write until released, or holds the SQLite write
lock from a second connection the test owns."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any

from sentinel.domain.events import EventDraft, EventType, WriteResult, WriteStatus


class FailingSink:
    """Wraps an EventSink; every write of the selected types fails with `error_class` (the
    audit-disk-full case is `disk_full`, as P2-03's writer classifies ENOSPC). Other calls go
    through."""

    def __init__(
        self,
        inner: Any,
        *,
        error_class: str = "disk_full",
        types: frozenset[EventType] | None = None,
    ) -> None:
        self._inner = inner
        self.error_class = error_class
        self.types = types
        self.refused: list[EventDraft] = []

    def write(self, draft: EventDraft) -> WriteResult:
        if self.types is None or draft.type in self.types:
            self.refused.append(draft)
            return WriteResult(status=WriteStatus.FAILED, error_class=self.error_class)
        return self._inner.write(draft)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class SlowSink:
    """Wraps an EventSink; each write waits on `release` (at most `max_wait_s`) first."""

    def __init__(self, inner: Any, *, max_wait_s: float = 10.0) -> None:
        self._inner = inner
        self.release = threading.Event()
        self._max_wait_s = max_wait_s

    def write(self, draft: EventDraft) -> WriteResult:
        self.release.wait(self._max_wait_s)
        return self._inner.write(draft)

    def close_run(self, *args: Any, **kwargs: Any) -> Any:
        self.release.wait(self._max_wait_s)
        return self._inner.close_run(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class SqliteWriteLockHolder:
    """A second SQLite connection, owned by the test, that holds the database's write lock
    (`BEGIN IMMEDIATE`) until released: the K14 slow-writer case against P2-03's real store."""

    def __init__(self, database: Path) -> None:
        self._conn = sqlite3.connect(database, timeout=0.1, isolation_level=None)
        self._conn.execute("BEGIN IMMEDIATE")

    def release(self) -> None:
        try:
            self._conn.execute("ROLLBACK")
        finally:
            self._conn.close()
