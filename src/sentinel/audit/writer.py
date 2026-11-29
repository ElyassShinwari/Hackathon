# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The one write path of the system: `EventSink` (03 §1 item 5, §10; 04 §9; REG J-12).

For each event, in this order: validate against the Event model; redact every string; take the
trace's lock (in-process and OS level); read the head from the end of the JSONL file; assign
`seq` and the chain fields; append one canonical JSON line; fsync (14 L83); apply the index, the
projections and the head to SQLite in one transaction; release the lock; hand the event to the
in-process bus. The JSONL is authoritative: the head comes from the file, never from SQLite or
memory, and SQLite is rebuilt from the file whenever it disagrees.

`write` and `put_blob` never raise for a write failure: they return FAILED with an error class,
and the caller (the gate) does not run the action (fail closed; K14). Error classes:

    invalid_event      the draft fails the Event model, or its projection data is inconsistent
    use_close_run      `trace.closed` is written only by `close_run`
    redaction_failed   the redactor raised or returned a non-string
    redaction_invalid  the redacted draft no longer validates
    too_large          the event line (or blob) is over the configured maximum, or one string
                       or blob is longer than the redactor's input cap: the redactor would cut
                       it, so it is refused, never stored cut short (16 L-J7; RT-REC-41)
    too_deep           the event line would nest deeper than `trace verify`, `replay` and the
                       export gate read (`audit.depth`, F-25): what the writer accepts, the
                       readers can read. Nothing is appended. The gate never sends such an
                       event for a model's arguments: it logs a marker in their place
    trace_closed       the run's trace is closed (14 L184)
    no_such_trace      `close_run` for a run with no trace
    trace_corrupt      the last complete line of the trace is not a valid event, or the index
                       cannot be made consistent with the file
    anchor_mismatch    SQLite is ahead of the file (the file was cut or replaced), or the anchor
                       row's keyed seal does not verify (the row was changed without the key)
    lock_timeout       the trace lock was not obtained in time (16 L-J22)
    deferred           NOT a failure report (P4-04r R-MED-1): a kill-path system-trace write
                       found the lock busy within its 0.2 s bound; it is queued and written in
                       order, and its final status follows (`deferred_results`, the log, and
                       the exit report). Its status is `WriteStatus.DEFERRED` (contract A7;
                       P4-10a); `persisted` is False, so a caller still fails closed
    retry_queue_full   the deferred-write queue is full: this write fails closed, visibly
    disk_full, io_error, db_error, internal_error, blob_not_text, invalid_blob

Every SQLite anchor row the writer moves carries a keyed seal, `Chain.anchor_mac` over the trace
ID, the head, `final` and `rebuilt` (14 L184; P2-12b C-01), so `trace verify` can tell a row it
wrote from one written without the key.

A torn last line (a crash mid-append) was never acknowledged. It stays in place; the next write
appends a `trace.torn_tail` marker on a new line, then the event (14 L83, L183; 16 L-I24).
"""

from __future__ import annotations

import atexit
import contextlib
import errno
import logging
import os
import sqlite3
import sys
import threading
import time
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final

from pydantic import SecretStr

from sentinel.audit.blobs import _fsync_dir, write_blob
from sentinel.audit.bus import EventBus
from sentinel.audit.catchup import (
    CatchUpReport,
    TornTail,
    TraceCatchUp,
    TraceDefect,
    reconcile_trace,
)
from sentinel.audit.chain import SYSTEM_TRACE_ID, Chain
from sentinel.audit.depth import MAX_EVENT_LINE_DEPTH, nests_within
from sentinel.audit.tracefile import LockTimeout, TailInfo, count_newlines, scan_tail, trace_lock
from sentinel.domain.common import Actor, canonical_json_bytes, is_ulid, utc_now
from sentinel.domain.events import (
    BlobWriteResult,
    Event,
    EventDraft,
    EventScope,
    EventType,
    EvidenceRecordedData,
    LedgerEventData,
    Outcome,
    TraceClosedData,
    TraceHead,
    TraceTornTailData,
    WriteResult,
    WriteStatus,
    untrusted_fields,
)
from sentinel.domain.run import RunState
from sentinel.policy.redactor import MAX_INPUT_CHARS as _REDACTOR_INPUT_CAP
from sentinel.storage.db import Database
from sentinel.storage.index import (
    LEDGER_EVENT_STATUS,
    SqliteIndex,
    apply_event,
    trace_id_of,
)
from sentinel.storage.layout import LOCK_SUFFIX, TRACE_SUFFIX, StorageLayout
from sentinel.storage.state import SqliteStateStore

log = logging.getLogger(__name__)

Redactor = Callable[[str], str]

_PLACEHOLDER_HASH: Final = "0" * 64
_DEFAULT_MAX_EVENT_BYTES: Final = 1024 * 1024
_DEFAULT_MAX_BLOB_BYTES: Final = 64 * 1024 * 1024
_DEFAULT_LOCK_TIMEOUT_S: Final = 10.0
_DEFAULT_MAX_RUN_BLOB_BYTES: Final = 512 * 1024 * 1024
#: The kill path appends these to the system trace inside its 200 ms record budget (04 section 7
#: step 2; 16 L-J22): their lock wait never exceeds `_SYSTEM_LOCK_TIMEOUT_S`, whatever
#: `lock_timeout_s` is. Other system writers (rearm, budget stop, reconciler, manager) keep the
#: configured wait and always get a final answer (P4-04r R-MED-1).
_KILL_PATH_TYPES: Final = frozenset(
    {EventType.KILL_REQUESTED, EventType.KILL_ACKNOWLEDGED, EventType.KILL_COMPLETED}
)
_SYSTEM_LOCK_TIMEOUT_S: Final = 0.2
#: A deferred write is retried, never dropped silently, for at most this long.
_SYSTEM_RETRY_TOTAL_S: Final = 30.0
_SYSTEM_RETRY_EVERY_S: Final = 0.05
#: At most this many deferred writes wait; one more fails closed for its caller, visibly.
_SYSTEM_RETRY_MAX_QUEUED: Final = 64
#: At process exit, deferred writes get at most this long to land; the rest are reported.
_EXIT_FLUSH_S: Final = 5.0


@dataclass
class _Deferred:
    draft: EventDraft
    event_type: str
    deadline: float
    result: WriteResult | None = None  # the final status, once known


class _Refused(Exception):
    """An event or blob that is refused, with its error class (nothing was written)."""

    def __init__(self, error_class: str) -> None:
        super().__init__(error_class)
        self.error_class = error_class


@dataclass(frozen=True)
class _Pending:
    event: Event
    line: bytes
    offset: int


def _failed(error_class: str) -> WriteResult:
    return WriteResult(status=WriteStatus.FAILED, error_class=error_class)


def _input_cap(redactor: object) -> int:
    """The most characters one call of `redactor` takes without cutting its input (RT-REC-41).
    P2-06c's redactor states it (`max_input_chars`); over it, the redactor keeps only the head
    and appends `[REDACTED:over_cap]`. A redactor that states no cap gets the production one,
    and no stated cap may be higher (fail closed: the stricter bound applies)."""
    try:
        cap = getattr(redactor, "max_input_chars", None)
    except Exception:
        cap = None
    if isinstance(cap, int) and not isinstance(cap, bool) and 0 < cap <= _REDACTOR_INPUT_CAP:
        return cap
    return _REDACTOR_INPUT_CAP


def _classify(exc: BaseException) -> str:
    if isinstance(exc, _Refused):
        return exc.error_class
    if isinstance(exc, LockTimeout):
        return "lock_timeout"
    if isinstance(exc, OSError):
        return "disk_full" if exc.errno in (errno.ENOSPC, errno.EDQUOT) else "io_error"
    if isinstance(exc, sqlite3.Error):
        return "db_error"
    if isinstance(exc, TraceDefect):
        return "trace_corrupt"
    return "internal_error"


class EventWriter:
    """P2-03's `EventSink`. Construct with explicit paths, the audit key and a redactor.

    The redactor takes a string and returns the redacted string (P2-06c in production). There is
    no default and no pass-through: `redactor=None` raises `TypeError`, and a missing or short
    audit key raises `ChainKeyError`.
    """

    def __init__(
        self,
        *,
        layout: StorageLayout,
        audit_key: SecretStr | bytes | str | None,
        redactor: Redactor,
        busy_timeout_s: float = 5.0,
        max_event_bytes: int = _DEFAULT_MAX_EVENT_BYTES,
        lock_timeout_s: float = _DEFAULT_LOCK_TIMEOUT_S,
        max_blob_bytes: int = _DEFAULT_MAX_BLOB_BYTES,
        max_run_blob_bytes: int = _DEFAULT_MAX_RUN_BLOB_BYTES,
        system_lock_timeout_s: float = _SYSTEM_LOCK_TIMEOUT_S,
        system_retry_total_s: float = _SYSTEM_RETRY_TOTAL_S,
        system_retry_max_queued: int = _SYSTEM_RETRY_MAX_QUEUED,
        untrusted_redactor: Redactor | None = None,
    ) -> None:
        """`untrusted_redactor` (P4-INT; 16 L-I48; P4-01 call site 10): when given, the `data`
        keys the event schema marks untrusted (`domain.events.untrusted_fields`) get it after
        the redactor; production passes `Redactor.redact_untrusted` (the entropy detector)."""
        if not callable(redactor):
            raise TypeError("an EventWriter needs a redactor; there is no pass-through (L64)")
        if untrusted_redactor is not None and not callable(untrusted_redactor):
            raise TypeError("the untrusted redactor takes a string and returns a string (L-I48)")
        self._chain = Chain(audit_key)  # raises ChainKeyError: no key, no writer (L82)
        self._redactor = redactor
        self._untrusted_redactor = untrusted_redactor
        #: A longer string or blob is refused `too_large`, never cut by a redactor (RT-REC-41).
        self._input_cap = min(
            _input_cap(redactor),
            _REDACTOR_INPUT_CAP if untrusted_redactor is None else _input_cap(untrusted_redactor),
        )
        self.layout = layout
        self._max_event_bytes = int(max_event_bytes)
        self._max_blob_bytes = int(max_blob_bytes)
        self._max_run_blob_bytes = int(max_run_blob_bytes)
        self._run_blob_bytes: dict[str, int] = {}
        self._blob_lock = threading.Lock()
        self._system_lock_timeout_s = float(system_lock_timeout_s)
        self._system_retry_total_s = float(system_retry_total_s)
        self._retry_max = max(1, int(system_retry_max_queued))
        self._retry_cv = threading.Condition()
        self._retry_queue: deque[_Deferred] = deque()
        self._retry_thread: threading.Thread | None = None
        self._retry_inflight = False
        self._retry_stopped = False
        self._deferred_done: list[_Deferred] = []
        self._exit_hook = False
        #: Kill-path writes that were not persisted after a deferral, or refused because the
        #: queue was full: their count, and the count per event type (the exit report).
        self.system_write_failures = 0
        self.unpersisted: Counter[str] = Counter()
        self._lock_timeout_s = float(lock_timeout_s)
        layout.ensure_dirs()
        self.database = Database(layout.db_path, busy_timeout_s)
        self.database.connection()  # creates the schema now, so a bad file fails at start
        self.index = SqliteIndex(self.database, layout)
        self.state_store = SqliteStateStore(self.database)
        self.bus = EventBus()

    def __repr__(self) -> str:
        return f"EventWriter(data_dir={str(self.layout.data_dir)!r})"

    def close(self) -> None:
        """Close the database. Deferred writes still waiting get the bounded exit flush first,
        and any that did not land are reported (by count and event type)."""
        if self._exit_hook:
            self._exit_report()
            atexit.unregister(self._exit_report)
            self._exit_hook = False
        self.database.close()

    # -- EventSink ----------------------------------------------------------------------------

    def write(self, draft: EventDraft) -> WriteResult:
        """Persist one event.

        A kill-path system-trace write (`_KILL_PATH_TYPES`) spends at most the 0.2 s lock bound
        here (16 L-J22). If it does not get the lock in time, or an earlier deferred write still
        waits, it is queued in order and the result is `deferred`, never a FAILED that is later
        persisted (P4-04r R-MED-1). Its final status follows in `deferred_results`, in the log
        and, for one that never lands, in the exit report. When the queue is full the write
        fails closed for the caller (`retry_queue_full`), visibly."""
        if not (
            isinstance(draft, EventDraft)
            and draft.run_id is None
            and draft.type in _KILL_PATH_TYPES
        ):
            return self._write_once(draft)
        deadline = time.monotonic() + self._system_lock_timeout_s
        with self._retry_cv:
            # keep the order: an earlier deferred write lands first; wait inside the bound
            while self._retry_queue and not self._retry_stopped:
                left = deadline - time.monotonic()
                if left <= 0:
                    return self._defer(draft)
                self._retry_cv.wait(left)
        result = self._write_once(draft, lock_timeout_s=max(0.0, deadline - time.monotonic()))
        if not result.persisted and result.error_class == "lock_timeout":
            with self._retry_cv:
                return self._defer(draft)
        return result

    def _defer(self, draft: EventDraft) -> WriteResult:
        """Queue one kill-path write (the caller holds `_retry_cv`)."""
        kind = draft.type.value
        if self._retry_stopped or len(self._retry_queue) >= self._retry_max:
            self.system_write_failures += 1
            self.unpersisted[kind] += 1
            why = "retries have stopped (exit)" if self._retry_stopped else "the queue is full"
            log.error(
                "a system-trace write was refused: %s (%s); the caller fails closed", why, kind
            )
            return _failed("lock_timeout" if self._retry_stopped else "retry_queue_full")
        self._retry_queue.append(
            _Deferred(draft, kind, time.monotonic() + self._system_retry_total_s)
        )
        if not self._exit_hook:
            self._exit_hook = True
            atexit.register(self._exit_report)
        if self._retry_thread is None or not self._retry_thread.is_alive():
            self._retry_thread = threading.Thread(
                target=self._retry_loop, name="sentinel-system-trace-retry", daemon=True
            )
            self._retry_thread.start()
        log.warning("a system-trace write was deferred: the trace lock is busy (%s)", kind)
        # Contract A7 (P4-10a item 7): DEFERRED, not FAILED: queued in order for a bounded
        # retry; `persisted` is still False, so every caller that needs a persisted write
        # still fails closed.
        return WriteResult(status=WriteStatus.DEFERRED, error_class="deferred")

    def _retry_loop(self) -> None:
        while True:
            with self._retry_cv:
                if not self._retry_queue or self._retry_stopped:
                    self._retry_thread = None
                    self._retry_cv.notify_all()
                    return
                item = self._retry_queue[0]
                self._retry_inflight = True
            result: WriteResult | None = None
            again = False
            try:
                result = self._write_once(item.draft)
                busy = not result.persisted and result.error_class == "lock_timeout"
                again = busy and time.monotonic() < item.deadline
            finally:
                # the outcome is recorded in the same step that ends the attempt, so a flush
                # never counts a write as lost that this attempt persisted
                with self._retry_cv:
                    self._retry_inflight = False
                    head = bool(self._retry_queue) and self._retry_queue[0] is item
                    if result is not None and not again and head:
                        self._retry_queue.popleft()
                        self._finish(item, result)
                    self._retry_cv.notify_all()
            if again:
                time.sleep(_SYSTEM_RETRY_EVERY_S)

    def _finish(self, item: _Deferred, result: WriteResult) -> None:
        """Record a deferred write's final status (the caller holds `_retry_cv`)."""
        item.result = result
        self._deferred_done.append(item)
        if result.persisted:
            log.info(
                "a deferred system-trace write was persisted: %s at seq %s",
                item.event_type,
                result.seq,
            )
            return
        self.system_write_failures += 1
        self.unpersisted[item.event_type] += 1
        log.error(
            "a deferred system-trace write was NOT persisted: %s (%s)",
            item.event_type,
            result.error_class,
        )

    def deferred_results(self) -> list[tuple[str, WriteResult | None]]:
        """(event type, final result or None while pending) of every deferred write, in order."""
        with self._retry_cv:
            done = [(d.event_type, d.result) for d in self._deferred_done]
            return done + [(d.event_type, None) for d in self._retry_queue]

    def wait_for_retries(self, timeout_s: float) -> bool:
        """Block until no deferred write is waiting (tests, shutdown); never longer than
        `timeout_s`. True when the queue is empty."""
        deadline = time.monotonic() + timeout_s
        with self._retry_cv:
            while self._retry_queue or self._retry_inflight:
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._retry_cv.wait(min(left, 0.05))
            return True

    def flush_deferred(self, timeout_s: float = _EXIT_FLUSH_S) -> Counter[str]:
        """Give the deferred writes at most `timeout_s` to land, then stop retrying and count
        every one still waiting as not persisted. Returns the unpersisted count per event type
        (every kill-path write this writer did not persist)."""
        self.wait_for_retries(timeout_s)
        with self._retry_cv:
            self._retry_stopped = True
            settle = time.monotonic() + self._system_lock_timeout_s + 1.0
            while self._retry_inflight and time.monotonic() < settle:
                self._retry_cv.wait(0.05)
            while self._retry_queue:
                self._finish(self._retry_queue.popleft(), _failed("not_persisted_at_exit"))
            self._retry_cv.notify_all()
            return Counter(self.unpersisted)

    def _exit_report(self) -> None:
        """At process exit (a CLI command included): flush with a bounded wait, then report
        every write that was not persisted, by count and event type (P4-04r R-MED-1)."""
        lost = self.flush_deferred(_EXIT_FLUSH_S)
        total = sum(lost.values())
        if total:
            detail = ", ".join(f"{kind} x{count}" for kind, count in sorted(lost.items()))
            message = f"sentinel: {total} system-trace write(s) were not persisted: {detail}"
            log.error(message)
            with contextlib.suppress(Exception):
                print(message, file=sys.stderr, flush=True)

    def _write_once(self, draft: EventDraft, *, lock_timeout_s: float | None = None) -> WriteResult:
        try:
            valid = self._validate(draft)
            if valid.type is EventType.TRACE_CLOSED:
                raise _Refused("use_close_run")
            self._check_projection(valid)
            redacted = self._redact(valid)
            trace_id = SYSTEM_TRACE_ID if redacted.run_id is None else redacted.run_id
            _marker, event = self._append(trace_id, redacted, lock_timeout_s=lock_timeout_s)
            assert event is not None
            return WriteResult(status=WriteStatus.PERSISTED, seq=event.seq, hash=event.hash)
        except Exception as exc:
            return _failed(_classify(exc))

    def close_run(self, run_id: str, outcome: Outcome) -> WriteResult:
        try:
            if not isinstance(run_id, str) or not is_ulid(run_id):
                raise _Refused("invalid_event")
            outcome = Outcome(outcome)

            def make(head_seq: int) -> EventDraft:
                return EventDraft(
                    scope=EventScope.RUN,
                    run_id=run_id,
                    type=EventType.TRACE_CLOSED,
                    state=RunState.ENDED,
                    actor=Actor.SYSTEM,
                    summary=f"trace closed at {outcome.value}",
                    data=TraceClosedData(final_seq=max(head_seq, 1), outcome=outcome).model_dump(
                        mode="json"
                    ),
                )

            _marker, event = self._append(run_id, make, must_exist=True)
            assert event is not None
            return WriteResult(status=WriteStatus.PERSISTED, seq=event.seq, hash=event.hash)
        except Exception as exc:
            return _failed(_classify(exc))

    def put_blob(self, data: bytes, *, run_id: str | None = None) -> BlobWriteResult:
        """Store one redacted blob. A blob over the per-blob cap, one that takes a run past its
        per-run cap (counted per writer instance, when `run_id` is given), or one whose text is
        longer than the redactor's input cap (1 Mi characters in production; the redactor would
        keep only its head, RT-REC-41) is refused with `too_large`: nothing is truncated or
        dropped, and the caller stops the run (K14; L-J7)."""
        try:
            if not isinstance(data, bytes | bytearray):
                raise _Refused("invalid_blob")
            if len(data) > self._max_blob_bytes:
                raise _Refused("too_large")
            try:
                text = bytes(data).decode("utf-8")
            except UnicodeDecodeError:
                raise _Refused("blob_not_text") from None
            redacted = self._redact_str(text).encode("utf-8")
            with self._blob_lock:  # one size is checked and counted: the stored (redacted) bytes
                used = self._run_blob_bytes.get(run_id, 0) if run_id is not None else 0
                if run_id is not None and used + len(redacted) > self._max_run_blob_bytes:
                    raise _Refused("too_large")
                sha = write_blob(self.layout, redacted)
                if run_id is not None:
                    self._run_blob_bytes[run_id] = used + len(redacted)
            return BlobWriteResult(status=WriteStatus.PERSISTED, sha256=sha)
        except Exception as exc:
            return BlobWriteResult(status=WriteStatus.FAILED, error_class=_classify(exc))

    def head(self, scope: EventScope, run_id: str | None = None) -> TraceHead:
        """The head of the trace as the JSONL file has it (the authoritative one)."""
        trace_id = self._trace_id_for(scope, run_id)
        tail = scan_tail(self.layout.trace_path(trace_id))
        event = self._parse_head(trace_id, tail)
        return TraceHead(
            scope=scope,
            run_id=run_id,
            seq=0 if event is None else event.seq,
            hash=None if event is None else event.hash,
            final=event is not None and event.type is EventType.TRACE_CLOSED,
        )

    # -- recovery -----------------------------------------------------------------------------

    def catch_up(self, *, force_rebuild: bool = False) -> CatchUpReport:
        """Startup recovery over every trace: replay what SQLite lacks, rebuild what disagrees,
        and mark a torn last line with a `trace.torn_tail` event. The torn line is reported in
        the return value and left in place. The startup reconciler calls this."""
        results: list[TraceCatchUp] = []
        seen: set[str] = set()
        for trace_id in self._trace_ids_on_disk():
            seen.add(trace_id)
            try:
                results.append(self._catch_up_trace(trace_id, force_rebuild))
            except Exception as exc:
                results.append(
                    TraceCatchUp(trace_id, "none", defects=(f"catch-up failed: {_classify(exc)}",))
                )
        rows = self.database.connection().execute("SELECT trace_id FROM traces").fetchall()
        for row in rows:
            if row["trace_id"] not in seen:
                results.append(
                    TraceCatchUp(
                        row["trace_id"], "anchor_ahead", defects=("trace file is missing",)
                    )
                )
        return CatchUpReport(tuple(results))

    def rebuild_index(self) -> CatchUpReport:
        """Rebuild every trace's index rows and projections from the JSONL files (J-12). The kill
        record, the budget stop, day spend and saved runs are primary state and are kept."""
        return self.catch_up(force_rebuild=True)

    # -- internals ----------------------------------------------------------------------------

    @staticmethod
    def _trace_id_for(scope: EventScope, run_id: str | None) -> str:
        if scope is EventScope.SYSTEM:
            if run_id is not None:
                raise ValueError("the system trace has no run_id")
            return SYSTEM_TRACE_ID
        if run_id is None or not is_ulid(run_id):
            raise ValueError("a run trace needs a run ULID")
        return run_id

    def _trace_ids_on_disk(self) -> list[str]:
        ids = []
        if self.layout.system_trace_path.exists():
            ids.append(SYSTEM_TRACE_ID)
        for path in sorted(self.layout.runs_dir.glob(f"*{TRACE_SUFFIX}")):
            if is_ulid(path.stem):
                ids.append(path.stem)
        return ids

    def _lock_path(self, trace_id: str) -> Any:
        path = self.layout.trace_path(trace_id)
        return path.with_name(path.name + LOCK_SUFFIX)

    @staticmethod
    def _validate(draft: EventDraft) -> EventDraft:
        if not isinstance(draft, EventDraft):
            raise _Refused("invalid_event")
        try:
            # Re-validate from the dump: a draft's `data` dict can be mutated after construction.
            return EventDraft.model_validate(draft.model_dump(mode="json"))
        except Exception:
            raise _Refused("invalid_event") from None

    @staticmethod
    def _check_projection(draft: EventDraft) -> None:
        payload = draft.payload()
        if isinstance(payload, EvidenceRecordedData):
            if draft.run_id is None or payload.evidence.run_id != draft.run_id:
                raise _Refused("invalid_event")
        elif isinstance(payload, LedgerEventData):
            if LEDGER_EVENT_STATUS[draft.type] is not payload.entry.status:
                raise _Refused("invalid_event")
            if draft.run_id is not None and payload.entry.run_id != draft.run_id:
                raise _Refused("invalid_event")

    def _redact_str(self, value: str) -> str:
        if len(value) > self._input_cap:
            # The redactor would cut it short (head + over-cap marker): refuse instead, so no
            # event field or blob is ever stored truncated (L-J7; RT-REC-41).
            raise _Refused("too_large")
        try:
            out = self._redactor(value)
        except Exception:
            raise _Refused("redaction_failed") from None
        if not isinstance(out, str):
            raise _Refused("redaction_failed")
        return out

    def _redact_value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self._redact_str(value)
        if isinstance(value, list):
            return [self._redact_value(item) for item in value]
        if isinstance(value, dict):
            return {self._redact_str(k): self._redact_value(v) for k, v in value.items()}
        return value

    def _redact_untrusted_str(self, value: str) -> str:
        """An untrusted field's string (16 L-I48): the redaction every field gets, then the
        untrusted redactor (the entropy detector in production) on the result."""
        first = self._redact_str(value)
        if len(first) > self._input_cap:  # masks can lengthen it: never cut in the second pass
            raise _Refused("too_large")
        try:
            out = self._untrusted_redactor(first)  # type: ignore[misc]
        except Exception:
            raise _Refused("redaction_failed") from None
        if not isinstance(out, str):
            raise _Refused("redaction_failed")
        return out

    def _redact_untrusted_value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self._redact_untrusted_str(value)
        if isinstance(value, list):
            return [self._redact_untrusted_value(item) for item in value]
        if isinstance(value, dict):
            return {
                self._redact_untrusted_str(k): self._redact_untrusted_value(v)
                for k, v in value.items()
            }
        return value

    def _redact_data(self, event_type: EventType, data: Any) -> Any:
        """Every string of `data`, keys included, with the redactor (L64). With an untrusted
        redactor, the top-level keys the event schema marks untrusted (`untrusted_fields`,
        16 L-I48) also get it, everything inside them included; other keys stay exactly as
        before. No system event type is marked, so kill-path writes never pay for it."""
        untrusted = (
            untrusted_fields(event_type) if self._untrusted_redactor is not None else frozenset()
        )
        if not untrusted or not isinstance(data, dict):
            return self._redact_value(data)
        return {
            self._redact_str(key): (
                self._redact_untrusted_value(value)
                if key in untrusted
                else self._redact_value(value)
            )
            for key, value in data.items()
        }

    def _redact(self, draft: EventDraft) -> EventDraft:
        """Redact the summary and every string in `data`, then validate again (L20, L64); the
        untrusted fields also with the untrusted redactor (L-I48)."""
        fields = draft.model_dump(mode="json")
        fields["summary"] = self._redact_str(fields["summary"])
        fields["data"] = self._redact_data(draft.type, fields["data"])
        if draft.type is EventType.RUN_CREATED:
            # P2-03 fills the key fingerprint (14 L185); the caller's value is replaced.
            fields["data"]["key_fingerprint"] = self._chain.fingerprint()
        try:
            redacted = EventDraft.model_validate(fields)
            self._check_projection(redacted)
        except _Refused:
            raise
        except Exception:
            raise _Refused("redaction_invalid") from None
        return redacted

    def _parse_head(self, trace_id: str, tail: TailInfo) -> Event | None:
        if tail.last_line is None:
            return None
        try:
            event = Event.model_validate_json(tail.last_line)
        except ValueError:
            raise _Refused("trace_corrupt") from None
        if trace_id_of(event) != trace_id:
            raise _Refused("trace_corrupt")
        return event

    def _make(
        self, trace_id: str, seq: int, prev_hash: str, draft: EventDraft
    ) -> tuple[Event, bytes]:
        fields = draft.model_dump(mode="json")
        fields.update(v=1, seq=seq, ts=utc_now(), prev_hash=prev_hash, hash=_PLACEHOLDER_HASH)
        try:
            event = Event.model_validate(fields)
        except ValueError:
            raise _Refused("invalid_event") from None
        dumped = event.model_dump(mode="json")
        if not nests_within(dumped, MAX_EVENT_LINE_DEPTH):
            # F-25: the readers could not read this line, and from about 200 levels neither
            # could `_parse_head`: refused before anything is appended.
            raise _Refused("too_deep")
        digest = self._chain.hash_fields(dumped)
        dumped["hash"] = digest
        line = canonical_json_bytes(dumped) + b"\n"
        if len(line) > self._max_event_bytes:
            raise _Refused("too_large")
        return event.model_copy(update={"hash": digest}), line

    def _write_bytes(self, fd: int, data: bytes) -> None:
        """Append `data` completely. A seam for the disk-full fault in tests."""
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            view = view[written:]

    def _torn_marker(self, path: Any, tail: TailInfo, head: Event) -> EventDraft:
        line_number = count_newlines(path, tail.size - tail.torn_bytes) + 1
        return EventDraft(
            scope=head.scope,
            run_id=head.run_id,
            type=EventType.TRACE_TORN_TAIL,
            state=head.state,
            actor=Actor.SYSTEM,
            summary="a torn last line was kept in place; this marker follows it",
            data=TraceTornTailData(
                torn_line_number=line_number, torn_bytes=tail.torn_bytes
            ).model_dump(mode="json"),
        )

    def _append(
        self,
        trace_id: str,
        draft: EventDraft | Callable[[int], EventDraft] | None,
        *,
        must_exist: bool = False,
        lock_timeout_s: float | None = None,
    ) -> tuple[Event | None, Event | None]:
        path = self.layout.trace_path(trace_id)
        timeout = self._lock_timeout_s
        if (
            trace_id == SYSTEM_TRACE_ID
            and isinstance(draft, EventDraft)
            and draft.type in _KILL_PATH_TYPES
        ):
            timeout = min(timeout, self._system_lock_timeout_s)  # the kill budget (16 L-J22)
        if lock_timeout_s is not None:
            timeout = min(timeout, lock_timeout_s)
        with trace_lock(self._lock_path(trace_id), timeout):
            return self._append_locked(trace_id, path, draft, must_exist=must_exist)

    def _append_locked(
        self,
        trace_id: str,
        path: Any,
        draft: EventDraft | Callable[[int], EventDraft] | None,
        *,
        must_exist: bool = False,
    ) -> tuple[Event | None, Event | None]:
        """With the trace lock held: append the torn-tail marker (if the file ends in a partial
        line) and then `draft`. Returns (marker event, draft event); either may be None."""
        tail = scan_tail(path)
        head = self._parse_head(trace_id, tail)
        if head is not None and head.type is EventType.TRACE_CLOSED:
            raise _Refused("trace_closed")
        if must_exist and head is None:
            raise _Refused("no_such_trace")
        head_seq = 0 if head is None else head.seq
        head_hash = self._chain.genesis(trace_id) if head is None else head.hash
        self._sync_index(trace_id, path, head_seq, None if head is None else head.hash)

        pending: list[_Pending] = []
        marker: Event | None = None
        prefix = b""
        offset = tail.size
        if tail.torn_bytes:
            prefix = b"\n"  # ends the torn line; its own bytes are never touched
            offset += 1
            if head is not None:
                marker_draft = self._torn_marker(path, tail, head)
                marker, m_line = self._make(trace_id, head_seq + 1, head_hash, marker_draft)
                pending.append(_Pending(marker, m_line, offset))
                offset += len(m_line)
                head_seq, head_hash = marker.seq, marker.hash
        event: Event | None = None
        if draft is not None:
            real = draft(head_seq) if callable(draft) else draft
            event, line = self._make(trace_id, head_seq + 1, head_hash, real)
            pending.append(_Pending(event, line, offset))
        if not pending:
            # Only a torn tail on a run trace with no valid event can land here: nothing can
            # mark it, and the file is left exactly as it is.
            return None, None
        self._append_durably(path, prefix + b"".join(p.line for p in pending), tail.size)
        self._index(pending)
        for p in pending:
            self.bus.publish(p.event)
        return marker, event

    def _append_durably(self, path: Any, payload: bytes, size_before: int) -> None:
        existed = path.exists()
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_CLOEXEC, 0o600)
        try:
            try:
                self._write_bytes(fd, payload)
                os.fsync(fd)
            except BaseException:
                # Nothing of this call is acknowledged: remove only our own bytes, so no partial
                # line is left behind. Bytes that were there before are never touched.
                try:
                    os.ftruncate(fd, size_before)
                except OSError:
                    log.error("could not roll back a failed append; the tail is now torn")
                raise
        finally:
            os.close(fd)
        if not existed:
            _fsync_dir(path.parent)

    def _index(self, pending: list[_Pending]) -> None:
        """The SQLite step. The JSONL already holds the events, so a failure here is not a failed
        write: the index lags and the next write or `catch_up` replays it (J-12)."""
        try:
            with self.database.transaction() as conn:
                for p in pending:
                    apply_event(conn, p.event, offset=p.offset, length=len(p.line), seal=self._seal)
        except Exception:
            log.error("event index update failed; the JSONL is intact and will be replayed")

    def _seal(
        self, trace_id: str, seq: int, head_hash: str | None, final: bool, rebuilt: bool
    ) -> str:
        return self._chain.anchor_mac(trace_id, seq, head_hash, final, rebuilt)

    def _sync_index(self, trace_id: str, path: Any, head_seq: int, head_hash: str | None) -> None:
        row = (
            self.database.connection()
            .execute(
                "SELECT seq, hash, final, rebuilt, mac FROM traces WHERE trace_id = ?",
                (trace_id,),
            )
            .fetchone()
        )
        if row is None and head_seq == 0:
            return
        if (
            row is not None
            and row["seq"] == head_seq
            and row["hash"] == head_hash
            and self._chain.anchor_ok(
                trace_id,
                row["seq"],
                row["hash"],
                bool(row["final"]),
                bool(row["rebuilt"]),
                row["mac"],
            )
        ):
            return
        action, _ = reconcile_trace(
            self.database, path, trace_id, head_seq, head_hash, seal=self._seal
        )
        if action in ("anchor_ahead", "anchor_tampered"):
            raise _Refused("anchor_mismatch")

    def _catch_up_trace(self, trace_id: str, force_rebuild: bool) -> TraceCatchUp:
        path = self.layout.trace_path(trace_id)
        with trace_lock(self._lock_path(trace_id), self._lock_timeout_s):
            tail = scan_tail(path)
            defects: list[str] = []
            head = self._parse_head(trace_id, tail)
            head_seq = 0 if head is None else head.seq
            head_hash = None if head is None else head.hash
            action, replayed = reconcile_trace(
                self.database,
                path,
                trace_id,
                head_seq,
                head_hash,
                force_rebuild=force_rebuild,
                verify=True,
                seal=self._seal,
            )
            if action == "anchor_ahead":
                defects.append("the SQLite anchor is ahead of the file: the file was cut")
            elif action == "anchor_tampered":
                defects.append(
                    "the SQLite anchor's keyed seal does not verify: the row was changed "
                    "without the key; it is kept as evidence"
                )
            torn: TornTail | None = None
            if tail.torn_bytes:
                line_number = count_newlines(path, tail.size - tail.torn_bytes) + 1
                marker_seq: int | None = None
                closed = head is not None and head.type is EventType.TRACE_CLOSED
                if (
                    head is not None
                    and not closed
                    and action not in ("anchor_ahead", "anchor_tampered")
                ):
                    marker, _ = self._append_locked(trace_id, path, None)
                    marker_seq = None if marker is None else marker.seq
                torn = TornTail(line_number, tail.torn_bytes, marker_seq)
                defects.append(f"torn last line at line {line_number} ({tail.torn_bytes} bytes)")
        return TraceCatchUp(trace_id, action, replayed, torn, tuple(defects))
