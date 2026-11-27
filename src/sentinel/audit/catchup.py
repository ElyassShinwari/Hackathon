# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Making the SQLite index agree with the JSONL, which wins (J-12; 03 §10; 14 L83, L184).

- `reconcile_trace`: one trace, called with the trace lock held. If SQLite lags behind the file,
  the missing events are replayed. If it disagrees in any other way, the trace's rows are
  deleted and rebuilt from the file and flagged `rebuilt` (an anchor check then reads REBUILT,
  never MATCH). If SQLite is *ahead* of the file, the file was cut or replaced: nothing is
  rewritten and the defect is reported, so the anchor still fails a check.
- The anchor seal (14 L184; P2-12b C-01). With the writer's `seal`, a row whose `mac` is present
  but wrong was changed without the key: it is left exactly as it is (`anchor_tampered`), so
  `trace verify` still fails it, and the writer refuses to write to that trace. A row with no
  `mac` (written before schema 2, or cleared) is rebuilt from the file and flagged REBUILT: it is
  never promoted to an independent anchor.
- The report types returned by `EventWriter.catch_up` and `EventWriter.rebuild_index`, which the
  startup reconciler (P2-16 / P2-08, `startup.reconciled`) calls.

Replay reads only newline-terminated lines. A line that is not a valid event (a torn line that
the writer has since marked) is skipped, and a torn line that happens to be complete JSON is
dropped when the next line has the same `seq`.
"""

from __future__ import annotations

import hmac
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from sentinel.domain.events import Event
from sentinel.storage.db import Database
from sentinel.storage.index import AnchorSeal, apply_event, delete_trace_rows, trace_id_of

Action = Literal["none", "replayed", "rebuilt", "anchor_ahead", "anchor_tampered"]


class TraceDefect(Exception):
    """The trace file cannot be indexed consistently (gap, wrong trace); fail closed."""


@dataclass(frozen=True)
class TornTail:
    """A partial last line found at open (14 L83; 16 L-I24). It stays in place."""

    line_number: int
    torn_bytes: int
    #: `seq` of the `trace.torn_tail` marker appended after it; None if no marker could be
    #: written (a run trace with no event yet, or a closed trace).
    marker_seq: int | None


@dataclass(frozen=True)
class TraceCatchUp:
    trace_id: str
    action: Action
    replayed: int = 0
    torn_tail: TornTail | None = None
    #: Short defect descriptions; empty when the trace is consistent.
    defects: tuple[str, ...] = ()


@dataclass(frozen=True)
class CatchUpReport:
    traces: tuple[TraceCatchUp, ...] = field(default_factory=tuple)

    @property
    def defects(self) -> tuple[str, ...]:
        return tuple(f"{t.trace_id}: {d}" for t in self.traces for d in t.defects)

    @property
    def torn_tails(self) -> tuple[tuple[str, TornTail], ...]:
        return tuple((t.trace_id, t.torn_tail) for t in self.traces if t.torn_tail is not None)

    @property
    def clean(self) -> bool:
        return not self.defects and not self.torn_tails


def _index_consistent(
    conn: sqlite3.Connection, trace_id: str, path: Path, row: sqlite3.Row
) -> bool:
    seq = row["seq"]
    count = conn.execute("SELECT COUNT(*) FROM events WHERE trace_id = ?", (trace_id,)).fetchone()[
        0
    ]
    if count != seq:
        return False
    if seq == 0:
        return True
    last = conn.execute(
        "SELECT hash, offset, length FROM events WHERE trace_id = ? AND seq = ?", (trace_id, seq)
    ).fetchone()
    if last is None or last["hash"] != row["hash"]:
        return False
    try:
        with open(path, "rb") as handle:
            handle.seek(last["offset"])
            line = handle.read(last["length"])
        stored = Event.model_validate_json(line)
    except (OSError, ValueError):
        return False
    return stored.seq == seq and stored.hash == row["hash"]


def _read_events(path: Path, offset: int) -> list[tuple[Event, int, int]]:
    """Valid events from `offset`, as (event, offset, length), newline-terminated lines only."""
    found: list[tuple[Event, int, int]] = []
    pending: tuple[Event, int, int] | None = None
    with open(path, "rb") as handle:
        handle.seek(offset)
        position = offset
        while True:
            line = handle.readline()
            if not line.endswith(b"\n"):
                break  # end of file, or the torn tail
            length = len(line)
            try:
                event = Event.model_validate_json(line)
            except ValueError:
                position += length
                continue
            if pending is not None:
                if event.seq != pending[0].seq:
                    found.append(pending)
                # same seq: `pending` was a complete-looking torn line; the later line is real
            pending = (event, position, length)
            position += length
    if pending is not None:
        found.append(pending)
    return found


def _replay(
    db: Database,
    path: Path,
    trace_id: str,
    offset: int,
    last_seq: int,
    *,
    rebuilt: bool,
    seal: AnchorSeal | None = None,
) -> int:
    events = _read_events(path, offset)
    with db.transaction() as conn:
        for event, off, length in events:
            if trace_id_of(event) != trace_id or event.seq != last_seq + 1:
                raise TraceDefect(f"event seq {event.seq} does not follow seq {last_seq}")
            apply_event(conn, event, offset=off, length=length, rebuilt=rebuilt, seal=seal)
            last_seq = event.seq
    return len(events)


def reconcile_trace(
    db: Database,
    path: Path,
    trace_id: str,
    head_seq: int,
    head_hash: str | None,
    *,
    force_rebuild: bool = False,
    verify: bool = False,
    seal: AnchorSeal | None = None,
) -> tuple[Action, int]:
    """Bring the SQLite rows of one trace in line with its file. Hold the trace lock.

    `head_seq` and `head_hash` are the head of the file's last complete line. `verify` also checks
    that the event rows are complete when the anchor already matches (startup; the write path
    only compares the anchor). `seal` is the writer's keyed anchor seal (module docstring).
    """
    conn = db.connection()
    row = conn.execute("SELECT * FROM traces WHERE trace_id = ?", (trace_id,)).fetchone()
    if row is not None and row["seq"] > head_seq:
        return "anchor_ahead", 0
    if row is not None and seal is not None and not force_rebuild:
        expected = seal(trace_id, row["seq"], row["hash"], bool(row["final"]), bool(row["rebuilt"]))
        if row["mac"] is None:
            force_rebuild = True  # unsealed: rebuilt from the file, flagged REBUILT
        elif not hmac.compare_digest(str(row["mac"]), expected):
            return "anchor_tampered", 0
    if (
        not force_rebuild
        and row is not None
        and row["seq"] == head_seq
        and row["hash"] == head_hash
        and (not verify or _index_consistent(conn, trace_id, path, row))
    ):
        return "none", 0
    if not force_rebuild and row is None and head_seq == 0:
        return "none", 0
    if not force_rebuild and row is not None and _index_consistent(conn, trace_id, path, row):
        if row["seq"] == 0:
            offset = 0
        else:
            last = conn.execute(
                "SELECT offset, length FROM events WHERE trace_id = ? AND seq = ?",
                (trace_id, row["seq"]),
            ).fetchone()
            offset = last["offset"] + last["length"]
        replayed = _replay(db, path, trace_id, offset, row["seq"], rebuilt=False, seal=seal)
        action: Action = "replayed"
    else:
        with db.transaction() as tx:
            delete_trace_rows(tx, trace_id)
        replayed = _replay(db, path, trace_id, 0, 0, rebuilt=True, seal=seal)
        action = "rebuilt"
    after = conn.execute("SELECT seq, hash FROM traces WHERE trace_id = ?", (trace_id,)).fetchone()
    if head_seq > 0 and (after is None or after["seq"] != head_seq or after["hash"] != head_hash):
        raise TraceDefect("the index does not reach the head of the file after replay")
    return action, replayed
