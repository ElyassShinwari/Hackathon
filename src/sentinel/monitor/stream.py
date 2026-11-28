# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The server-sent-event streams of the dashboard (P4-03; 03 §12; 04 §8; 16 L-J2, L-J21).

Every stream is a view over the stored trace (never in-memory state), so a reconnect with
`Last-Event-ID` resumes from the stored events. A `status` frame carries the server's own
reading of how long the run has been quiet: it is display-only and sits below the watchdog's
kill threshold (L-J2). A comment line keeps the connection open at least every 15 s.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from sentinel.domain.events import Event, EventScope, EventType, TraceReader

BATCH = 200
POLL_S = 0.5
STATUS_EVERY_S = 1.0
KEEPALIVE_S = 15.0
HEARTBEAT_S = 2.0
STALE_AFTER_BEATS = 3
RUNS_EVERY_S = 2.0

#: The events a system-trace stream shows (L-J21): the instance's global kill state, a rearm,
#: a budget stop and the startup reconciliation, each only from its own event.
SYSTEM_TYPES = frozenset(
    {
        EventType.KILL_REQUESTED,
        EventType.KILL_ACKNOWLEDGED,
        EventType.KILL_COMPLETED,
        EventType.KILL_REARMED,
        EventType.BUDGET_STOP,
        EventType.STARTUP_RECONCILED,
    }
)
_TERMINAL_TYPES = frozenset({EventType.RUN_OUTCOME, EventType.TRACE_CLOSED})

Clock = Callable[[], float]
Sleep = Callable[[float], Awaitable[None]]
Disconnected = Callable[[], Awaitable[bool]]


def stale_after_s(settings: Any) -> float:
    """3 missed 2 s beats by default; `monitor.stale_after_beats` once the lead adds the key."""
    beats = getattr(getattr(settings, "monitor", None), "stale_after_beats", STALE_AFTER_BEATS)
    return float(beats) * HEARTBEAT_S


def public(event: Event, received_ms: int) -> dict[str, Any]:
    dumped = event.model_dump(mode="json")
    return {
        "seq": event.seq,
        "ts": dumped["ts"],
        "rx": received_ms,  # the server's receipt time, never the browser's clock (L-J2)
        "type": event.type.value,
        "state": event.state.value if event.state is not None else None,
        "actor": event.actor.value,
        "summary": event.summary,
        "data": dumped["data"],
    }


def frame(event: Event, received_ms: int) -> bytes:
    # One JSON object per message; json.dumps escapes newlines and U+2028/9, so no field can
    # change the framing (P7).
    payload = json.dumps(public(event, received_ms), separators=(",", ":"), ensure_ascii=True)
    return f"id: {event.seq}\ndata: {payload}\n\n".encode("ascii")


def named(name: str, body: Any) -> bytes:
    payload = json.dumps(body, separators=(",", ":"), ensure_ascii=True)
    return f"event: {name}\ndata: {payload}\n\n".encode("ascii")


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _is_final(source: TraceReader, run_id: str | None) -> bool:
    head = getattr(source, "head", None)
    scope = EventScope.RUN if run_id is not None else EventScope.SYSTEM
    return bool(head is not None and head(scope, run_id).final)


async def run_stream(
    source: TraceReader,
    run_id: str,
    after: int,
    *,
    disconnected: Disconnected,
    clock: Clock = time.monotonic,
    sleep: Sleep = asyncio.sleep,
    stale_s: float = STALE_AFTER_BEATS * HEARTBEAT_S,
) -> AsyncIterator[bytes]:
    """Events of one run from `after`, status frames while it is quiet, `end` when closed."""
    last = after
    quiet_since = clock()  # the receipt time of the last event of this run
    last_status = clock() - STATUS_EVERY_S
    last_sent = clock()
    terminal = False
    while True:
        try:
            final = await asyncio.to_thread(_is_final, source, run_id)
            batch = await asyncio.to_thread(
                source.events_since, EventScope.RUN, run_id, last, BATCH
            )
        except Exception:  # fail closed; nothing of the request or the error is sent
            return
        for event in batch:
            yield frame(event, int(time.time() * 1000))
            last = event.seq
            terminal = terminal or event.type in _TERMINAL_TYPES
        if batch:
            quiet_since = clock()
            last_sent = clock()
            continue
        if final:
            yield b"event: end\ndata: {}\n\n"
            return
        if await disconnected():
            return
        now = clock()
        if now - last_status >= STATUS_EVERY_S:
            last_status = now
            last_sent = now
            quiet = now - quiet_since
            yield named(
                "status",
                {
                    "server_time": _now_iso(),
                    "quiet_s": round(quiet, 1),
                    "stale_after_s": stale_s,
                    # A run with a recorded outcome shows no staleness (L-J2).
                    "unresponsive": (not terminal) and quiet >= stale_s,
                    "terminal": terminal,
                },
            )
        elif now - last_sent >= KEEPALIVE_S:
            last_sent = now
            yield b": keepalive\n\n"
        await sleep(POLL_S)


async def system_stream(
    source: TraceReader,
    after: int,
    *,
    disconnected: Disconnected,
    stop_files: tuple[Any, ...] = (),
    sleep: Sleep = asyncio.sleep,
    clock: Clock = time.monotonic,
) -> AsyncIterator[bytes]:
    """The system trace, filtered to the instance-level events of L-J21, plus a `state` frame
    with the presence of the STOP files (read only; `lstat`, nothing is opened)."""
    last = after
    last_state: str | None = None
    last_sent = clock()
    while True:
        try:
            batch = await asyncio.to_thread(
                source.events_since, EventScope.SYSTEM, None, last, BATCH
            )
        except Exception:
            return
        for event in batch:
            last = event.seq
            if event.type in SYSTEM_TYPES:
                yield frame(event, int(time.time() * 1000))
                last_sent = clock()
        if batch:
            continue
        if await disconnected():
            return
        present = [await asyncio.to_thread(_present, p) for p in stop_files]
        state = json.dumps(present)
        if state != last_state:
            last_state = state
            last_sent = clock()
            yield named("state", {"stop_files": present})
        elif clock() - last_sent >= KEEPALIVE_S:
            last_sent = clock()
            yield b": keepalive\n\n"
        await sleep(POLL_S)


def _present(path: Any) -> bool:
    try:
        os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True  # cannot tell: treat as present, as the kill thread does (fail closed)
    return True


def run_row(run: Any) -> dict[str, Any]:
    dumped = run.model_dump(mode="json")
    return {
        "id": run.id,
        "state": run.state.value,
        "outcome": run.outcome.value if run.outcome is not None else None,
        "started_at": dumped["created_at"],
        "scripted": run.scripted,
    }


def run_detail(run: Any) -> dict[str, Any]:
    """The run record as the page shows it: counters and labels, nothing the model wrote."""
    dumped = run.model_dump(mode="json")
    keep = (
        "id",
        "state",
        "outcome",
        "reason",
        "profile",
        "attempts",
        "limits",
        "usage",
        "sandbox_level",
        "flags",
        "risk",
        "taint",
        "security_deny_count",
        "created_at",
        "updated_at",
        "ended_at",
        "heartbeat_at",
        "cancel_request",
        "scripted",
    )
    return {key: dumped.get(key) for key in keep}


async def runs_stream(
    source: TraceReader,
    *,
    disconnected: Disconnected,
    sleep: Sleep = asyncio.sleep,
    clock: Clock = time.monotonic,
) -> AsyncIterator[bytes]:
    """The run list, sent when it changes."""
    last_digest = ""
    last_sent = clock()
    while True:
        try:
            found = await asyncio.to_thread(source.list_runs)
        except Exception:
            return
        ordered = sorted(found, key=lambda r: (r.created_at, r.id), reverse=True)
        rows = [run_row(r) for r in ordered]
        digest = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
        if digest != last_digest:
            last_digest = digest
            last_sent = clock()
            yield named("runs", rows)
        elif clock() - last_sent >= KEEPALIVE_S:
            last_sent = clock()
            yield b": keepalive\n\n"
        if await disconnected():
            return
        await sleep(RUNS_EVERY_S)
