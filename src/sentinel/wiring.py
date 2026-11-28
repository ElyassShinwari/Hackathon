# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The lead's production factories (14 L142). Only the lead edits this file.

`make_event_sink(settings)` is the only production EventSink factory: P2-03's writer with
P2-06c's redactor (every `.env` value registered, `Settings.redaction_values`) and the audit key
(`Settings.audit_key`), all from the settings object (13 §2 L34, L64). Until P2-03 and P2-06c
landed it raised `NotBuiltError` (kept for other unbuilt pieces): never a silent no-op and never
a test double.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from sentinel.audit.chain import SYSTEM_TRACE_ID
from sentinel.audit.writer import EventWriter
from sentinel.config import Settings
from sentinel.domain.policy import RefuseAllPermitRegistry
from sentinel.domain.run import KillFlag
from sentinel.policy.redactor import Redactor
from sentinel.report import hooks as report_hooks
from sentinel.sandbox.docker_sandbox import DockerSandbox
from sentinel.storage.db import Database
from sentinel.storage.index import SqliteIndex
from sentinel.storage.layout import StorageLayout
from sentinel.storage.state import SqliteStateStore

__all__ = [
    "NotBuiltError",
    "make_event_sink",
    "make_label_killer",
    "open_state_store",
    "install_report_hooks",
    "open_trace_reader",
    "trace_path",
]


class NotBuiltError(RuntimeError):
    """A production component that this factory needs is not on `main` yet."""


def make_event_sink(settings: Settings) -> EventWriter:
    """The seam `sentinel.domain.seams.MakeEventSink` (14 L142): P2-03's writer with P2-06c's
    redactor (every non-empty `.env` value, from the settings object only) and the audit key.
    The writer refuses a missing or short audit key itself; `sentinel doctor` creates one."""
    layout = StorageLayout(settings.data_dir)
    layout.ensure_dirs()
    return EventWriter(
        layout=layout,
        audit_key=settings.audit_key,
        redactor=Redactor.from_settings(settings),
        busy_timeout_s=settings.storage.busy_timeout_s,
        max_event_bytes=settings.storage.max_event_bytes,
    )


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


# --- The kill switch's container killer (P2-16 request; 14 L189 N7, L191, L207) ------------------


def make_label_killer(settings: Settings, *, kill_flag: KillFlag) -> DockerSandbox:
    """P2-05a's DockerSandbox with the real, empty refuse-all permit registry: the kill path may
    call only the permit-exempt `kill_by_label` (and the health check); every action method
    refuses (L18, L157). `kill_flag` is the kill switch's own process flag."""
    return DockerSandbox(settings, permits=RefuseAllPermitRegistry(), kill_flag=kill_flag)


# --- The report hooks (P3-14; 15 L-G14, L-G31) -------------------------------------------------


def install_report_hooks(settings: Settings) -> report_hooks.Checks:
    """Install the secret scan of the sanitiser's step 7 from the run's own redactor (every
    non-empty `.env` value registered, plus the provider token shapes). P3-02's flagged-span
    and free-text checks are left exactly as installed. Returns the previous checks."""
    scan = report_hooks.secret_scan_from_redactor(Redactor.from_settings(settings))
    return report_hooks.install(replace(report_hooks.current(), secret_scan=scan))
