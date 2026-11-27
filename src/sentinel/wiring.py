# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The lead's production factories (14 L142). Only the lead edits this file.

`make_event_sink(settings)` is the only production EventSink factory: P2-03's writer with
P2-06c's redactor (every `.env` value registered, `Settings.redaction_values`) and the audit key
(`Settings.audit_key`), all from the settings object (13 §2 L34, L64). Until P2-03 and P2-06c
are on `main` it raises `NotBuiltError`: never a silent no-op and never a test double. Callers
(P2-10) exit non-zero with the message.
"""

from __future__ import annotations

from pathlib import Path

from sentinel.audit.chain import SYSTEM_TRACE_ID
from sentinel.config import Settings
from sentinel.domain.events import EventSink
from sentinel.storage.db import Database
from sentinel.storage.index import SqliteIndex
from sentinel.storage.layout import StorageLayout
from sentinel.storage.state import SqliteStateStore

__all__ = [
    "NotBuiltError",
    "make_event_sink",
    "open_state_store",
    "open_trace_reader",
    "trace_path",
]


class NotBuiltError(RuntimeError):
    """A production component that this factory needs is not on `main` yet."""


def make_event_sink(settings: Settings) -> EventSink:
    """The seam `sentinel.domain.seams.MakeEventSink` (14 L142)."""
    raise NotBuiltError("event sink not built yet: needs P2-03 and P2-06c")


# --- Read-side factories for the CLI (P2-10 seams; 14 L78, L200 item 4) ------------------------


def _database(settings: Settings) -> tuple[StorageLayout, Database]:
    # The data directory may not exist yet on a fresh checkout: create it owner-only (04 §6) so
    # that `stop` can always persist the kill flag and `status` reads a real, empty state.
    layout = StorageLayout(settings.data_dir)
    layout.ensure_dirs()
    return layout, Database(layout.db_path, busy_timeout_s=settings.storage.busy_timeout_s)


def open_state_store(settings: Settings) -> SqliteStateStore:
    """P2-03's StateStore over this data directory (kill record, budget stop, day spend)."""
    _, database = _database(settings)
    return SqliteStateStore(database)


def open_trace_reader(settings: Settings) -> SqliteIndex:
    """P2-03's TraceReader and LedgerReader over this data directory; safe from any process."""
    layout, database = _database(settings)
    return SqliteIndex(database, layout)


def trace_path(settings: Settings, run_id: str | None) -> Path:
    """The JSONL trace file of a run, or the system trace when `run_id` is None."""
    return StorageLayout(settings.data_dir).trace_path(run_id or SYSTEM_TRACE_ID)
