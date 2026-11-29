# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The run manager: one `submit`, atomic admission, per-repository lock (POL-19), concurrency
limit, idempotency and dedupe, startup recovery (P3-03; 15 L-G1..L-G8, L-G22, L-G28, L-G29,
L-G33; 04 POL-19, TH-12; 02 §4, §5, §7).

Locking and recovery choices, stated so the review can check them:

1. **One lock, SQLite's.** Every decision is one `BEGIN IMMEDIATE` transaction on `manager.db`
   (see `store.py`). Two processes on one data directory therefore serialise; there is no
   in-memory lock that matters across processes, and no lock file besides the watcher's flock.
2. **Derived lock.** A repository is locked iff an item with its `repo_id` is ACTIVE. Every
   terminal path ends in `_finish`, which sets DONE in the same step; a dead owner's ACTIVE
   item is released by `recover_dead` (ACTIVE -> DONE/INTERRUPTED). Admission calls
   `recover_dead` first, so a lock held by a process that died while this one runs is freed
   without a restart.
3. **Dead means dead.** An owner is dead when its PID is gone, or its start time differs (PID
   reuse), or it is a zombie, or the owner is NULL (a recovery that failed half way releases its
   claim that way). A live owner is never touched, even if its run is slow (L-G29).
4. **Recovery claims by compare-and-set.** Two processes recovering the same item race on
   `UPDATE ... WHERE owner = <dead owner>`; exactly one wins and writes the INTERRUPTED records.
5. **No resume (02 §5; KS-I5).** `INTERRUPTED` is final. Recovery never calls `start_run`.
6. **Duplicates are decided before `create_run`** in the same transaction that claims the key,
   so only one of N simultaneous deliveries is FIRST. A duplicate reaches no code path that can
   call `start_run`: its item is DUPLICATE, never QUEUED.
7. **Gates before admission** (L-G22): the kill flag and STOP file, then the persisted budget
   stop, then the daily cap, each read fresh for every admission; an unreadable gate refuses.
8. **Kill cutoff** (KS-I5, N1): an item may start only if it was created after the
   `engaged_at` of the most recent global kill, judged by the persisted kill record in the same
   transaction that claims it. Every older QUEUED item is CANCELLED and reported as held for an
   explicit operator re-submit, also when no runner saw the kill (no daemon was up, or the
   kill and the rearm fell between two passes). An unreadable record admits nothing, and so
   does a pending global kill marker, whose kill the record may not show yet (P4-02r K2).
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from sentinel.domain.common import Actor, utc_now
from sentinel.domain.events import (
    EventType,
    ManagerAdmittedData,
    ManagerDuplicateData,
    ManagerQueuedData,
    ManagerRecoveredData,
    ManagerSkippedData,
)
from sentinel.domain.grammars import REPO_ID_RE, matches
from sentinel.domain.run import Outcome, ReasonCode
from sentinel.domain.seams import DEFAULT_TRIGGER, RunHandle, Trigger
from sentinel.domain.workitem import WorkItem
from sentinel.orchestrator.manager.store import (
    InstanceLock,
    Item,
    ManagerStore,
    _item,
    _now,
    _ts,
    pid_alive,
)
from sentinel.orchestrator.manager.terminal import TerminalWriter
from sentinel.orchestrator.recovery import (
    RecoveryTools,
    ResumeRefused,
    recover_interrupted,
    tools_from_writer,
)

__all__ = [
    "Admission",
    "Deps",
    "ManagerConfig",
    "RecoveryIncomplete",
    "RecoveryReport",
    "RunManager",
    "RunOwnerAlive",
    "SubmitResult",
    "SubmitStatus",
]


class RunOwnerAlive(RuntimeError):  # noqa: N818 - the name states the refusal
    """The startup reconciler found a run held by a live process (P4-INT D; H4): it is not
    recovered, and the runner refuses work."""


class RecoveryIncomplete(RuntimeError):  # noqa: N818 - the name states the refusal
    """A run's recovery records were not all written (P4-05): the next sweep retries it."""

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class SubmitStatus(StrEnum):
    QUEUED = "queued"
    DUPLICATE = "duplicate"  # a NO_ACTION ST-02 record was written
    DUPLICATE_COUNTED = "duplicate_counted"  # beyond the record cap: only the counter moved
    REFUSED_KILL = "refused_kill"  # kill flag or STOP file
    REFUSED_FULL = "refused_full"  # a queue cap
    DUPLICATE_FILE = "duplicate_file"  # the same file identity was already taken
    ERROR = "error"


#: Documented exit codes for `ingest` (L-G3, L-G22). 3, 4 and 5 are the CLI's `Exit.REFUSED`,
#: `Exit.OUTCOME` and `Exit.INTERNAL`; 10 and 11 are new (a busy repository, a full queue).
EXIT_CODES: dict[SubmitStatus, int] = {
    SubmitStatus.QUEUED: 0,
    SubmitStatus.DUPLICATE: 4,
    SubmitStatus.DUPLICATE_COUNTED: 4,
    SubmitStatus.DUPLICATE_FILE: 4,
    SubmitStatus.REFUSED_KILL: 3,
    SubmitStatus.REFUSED_FULL: 11,
    SubmitStatus.ERROR: 5,
}
EXIT_BUSY = 10  # QUEUED, but the repository or the limit is busy: not started yet


@dataclass(frozen=True)
class ManagerConfig:
    #: In-process default 1 (L-G5). Each process applies its own limit to the DB-wide count.
    max_concurrency: int = 1
    max_queue: int = 50
    max_queue_per_sender: int = 10
    max_queue_per_channel: int = 25
    max_duplicate_records: int = 3  # intake.max_duplicate_records (L-G4)
    #: The in-code daily cap (L46), the same figure `Budget` enforces. Required: a missing cap
    #: would fail open (M7), so there is no default and None is refused.
    day_cap_usd: Decimal = field(default=None)  # type: ignore[assignment]
    #: Seconds between dead-owner sweeps inside `admit_next` (startup always sweeps; L10).
    recover_interval_s: float = 5.0

    def __post_init__(self) -> None:
        if self.day_cap_usd is None or not Decimal(self.day_cap_usd) > 0:
            raise ValueError("ManagerConfig needs day_cap_usd > 0 (fail closed, M7)")
        if self.max_concurrency < 1 or self.max_queue < 1 or self.max_duplicate_records < 0:
            raise ValueError("manager limits must be positive")


@dataclass
class Deps:
    create_run: Callable[..., RunHandle]
    start_run: Callable[[RunHandle], Outcome]
    state_store: Any
    stop_file: Path
    writer: TerminalWriter
    #: Optional override for adopting a QUEUED item whose creating process is gone. The default
    #: re-creates the run through the public `create_run` from the persisted WorkItem JSON
    #: (H3) and closes the orphan run record; `entry.start_run` only knows runs created in its
    #: own process.
    adopt: Callable[[Item], RunHandle] | None = None
    #: The kill switch's in-process flag (`killswitch.current().flag.is_engaged`): once it is
    #: set it never clears in that process, so nothing is admitted that `start_run` could only
    #: cancel (H2).
    process_flag: Callable[[], bool] | None = None
    #: Called with the run IDs of QUEUED items cancelled by a kill (the kill path writes their
    #: CANCELLED records, M5).
    on_cancelled: Callable[[tuple[str, ...]], None] | None = None
    today: Callable[[], date] = lambda: utc_now().date()
    #: The recovery report's ledger section: a `LedgerReader`, or None (no entries listed).
    ledger: Any = None
    #: Settles the open reservations at their full value, once per call
    #: (`SpendLedger.settle_orphaned_reservations`), or None (nothing to settle; L-I10).
    settle_reservations: Callable[[str], Sequence[tuple[str, Decimal]]] | None = None
    #: Lists open reservations that have no recorded owner (never settled automatically).
    unattributed_reservations: Callable[[], Sequence[tuple[str, Decimal]]] | None = None
    keep_worktree_on_failure: bool = False


@dataclass(frozen=True)
class SubmitResult:
    status: SubmitStatus
    item_id: str | None = None
    run_id: str | None = None
    dup_of: str | None = None
    #: QUEUED only: the repository or the limit was busy when `submit` returned.
    busy: bool = False
    #: REFUSED_FULL only: the cap that refused, "total", "channel" or "sender". Only the first
    #: two are backpressure; the claimed sender is spoofable, so its cap stalls nobody else (N3).
    refused_by: str | None = None

    @property
    def exit_code(self) -> int:
        if self.status is SubmitStatus.QUEUED and self.busy:
            return EXIT_BUSY
        return EXIT_CODES[self.status]


@dataclass(frozen=True)
class Admission:
    item: Item
    handle: RunHandle


@dataclass
class RecoveryReport:
    interrupted: list[str] = field(default_factory=list)  # run IDs
    abandoned_pending: list[str] = field(default_factory=list)  # item IDs
    duplicates_closed: list[str] = field(default_factory=list)
    cancelled_queued: list[str] = field(default_factory=list)  # run IDs, for the kill thread
    #: Run IDs of QUEUED items older than the last kill that no runner had cancelled: CANCELLED,
    #: never started; an operator re-submits them explicitly (KS-I5, N1; L-G2).
    held_after_kill: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    #: One `InterruptedReport` per run ended INTERRUPTED in this pass (L-I10, L-I50).
    interrupted_reports: list[Any] = field(default_factory=list)


class RunManager:
    def __init__(self, data_dir: Path, deps: Deps, config: ManagerConfig) -> None:
        self.config = config
        self.deps = deps
        self.store = ManagerStore(data_dir)
        self.runner_lock = InstanceLock(self.store.data_dir)
        self._limit = self.config.max_concurrency
        self._mutex = threading.Lock()  # guards _limit, _last_skip, _retry only
        self._last_skip: str | None = None
        self._last_recover = time.monotonic()
        self._retry: set[str] = set()  # items whose recovery failed here; this process retries
        self._ramp_at: float | None = None  # monotonic time of the last ramp-limit signal

    # -- runner lock (M10) ----------------------------------------------------------------------

    def acquire_runner_lock(self) -> None:
        """One runner per data directory, taken BEFORE any recovery. Idempotent; raises
        `AlreadyRunning` for a second process."""
        self.runner_lock.acquire()

    def release_runner_lock(self) -> None:
        self.runner_lock.release()

    # -- events (L-G8; P3-LC, M9) ----------------------------------------------------------------

    def run_event(self, run_id: str | None, etype: EventType, model: type[BaseModel],
                  **fields: Any) -> bool:
        """A typed `manager.*` event in the run's trace. Never raises: an event that cannot be
        built or written is a missing record, never a failed admission."""
        if not run_id:
            return False
        try:
            return self.deps.writer.event(run_id, etype, f"manager: {etype.value[8:]}",
                                          model(**fields))
        except Exception:
            return False

    def system_event(self, etype: EventType, summary: str, model: type[BaseModel],
                     **fields: Any) -> bool:
        """A system-scope `manager.*` event (13 §2 L68). Never raises."""
        try:
            return self.deps.writer.system(etype, summary, model(**fields))
        except Exception:
            return False

    # -- limit --------------------------------------------------------------------------------

    @property
    def limit(self) -> int:
        with self._mutex:
            return self._limit

    def lower(self, to: int | None = None) -> int:
        """Reduce the concurrency limit (the LLM client calls it on a ramp-limit 429; L37).
        Never raises it, never below 1 (L-G33)."""
        with self._mutex:
            target = self._limit - 1 if to is None else min(self._limit, int(to))
            self._limit = max(1, target)
            return self._limit

    #: Planning defaults (L-I22): halve on a ramp-limit 429, restore one step after 5 minutes
    #: without another one. Never reported as measured.
    RAMP_RESTORE_AFTER_S = 300.0

    def note_ramp_limit(self) -> int:
        """A ramp-limit 429 (L37; the LLM client's `on_ramp_limit`): halve the global concurrency
        (minimum 1) and start the restore timer (L-I22). Returns the new limit."""
        with self._mutex:
            self._ramp_at = time.monotonic()
            self._limit = max(1, self._limit // 2)
            return self._limit

    def restore_concurrency(self) -> int:
        """Called from the admission sweep: one step back up (never above the configured
        maximum) once `RAMP_RESTORE_AFTER_S` passed without another ramp-limit 429."""
        with self._mutex:
            if self._ramp_at is not None and self._limit < self.config.max_concurrency and (
                    time.monotonic() - self._ramp_at >= self.RAMP_RESTORE_AFTER_S):
                self._limit += 1
                self._ramp_at = time.monotonic() if self._limit < self.config.max_concurrency \
                    else None
            elif self._limit >= self.config.max_concurrency:
                self._ramp_at = None
            return self._limit

    # -- gates --------------------------------------------------------------------------------

    def kill_engaged(self) -> bool:
        """The kill flag, the STOP file or the process flag. Unreadable = engaged."""
        from sentinel.killswitch import KillEngaged, refuse_if_stopped

        flag = self.deps.process_flag
        if flag is not None:
            try:
                if flag():
                    return True
            except Exception:
                return True
        try:
            refuse_if_stopped(stop_file=self.deps.stop_file, state_store=self.deps.state_store)
        except KillEngaged:
            return True
        return False

    _kill_refusal = kill_engaged  # earlier name, kept for the tests

    def gate_refusal(self) -> str | None:
        """Why nothing may start now, or None. Fresh reads each time; unreadable = refused."""
        if self.kill_engaged():
            return "kill"
        try:
            stop = self.deps.state_store.read_budget_stop()
        except Exception:
            return "budget_stop_unreadable"
        if stop is not None and stop.engaged:
            return "budget_stop"
        try:
            spent = self.deps.state_store.read_day_spend(self.deps.today()).usd
        except Exception:
            return "day_cap_unreadable"
        if spent >= Decimal(self.config.day_cap_usd):
            return "day_cap"
        return None

    def global_marker_pending(self) -> bool:
        """A global kill's in-progress marker, one that cannot be read, or a marker directory
        that cannot be listed (P4-02r K2): a kill whose SQLite record lags or failed (K10), or
        one a dead process left for the next startup to finish (L-I15). The rule is
        `global_kill_state`'s, the start guard's own; it never raises (an error = pending).

        Whatever the marker's time against the record's `rearmed_at` (N1), it counts as a kill
        until a startup or its own kill path clears it: these reads never clear a kill early.
        A marker is cleared only once its record is persisted (kill path) or re-engaged at
        startup, so the record's `engaged_at` covers that kill from then on."""
        from sentinel.killswitch.stop_request import global_kill_state

        try:
            return global_kill_state(
                stop_file=self.deps.stop_file, state_store=self.deps.state_store
            ).marker_pending
        except Exception:
            return True

    def _refuse_if_marker(self) -> None:
        from sentinel.killswitch import KillEngaged

        if self.global_marker_pending():
            raise KillEngaged("a global kill marker is pending: its kill counts as engaged")

    def rearmed_at_ns(self) -> int | None:
        """The last nanosecond of the millisecond in which the last `rearm` happened (ns since
        the epoch), or None if never. L-G35: the watcher reads only files newer than this. The
        record keeps milliseconds, so a file from the rearm's own millisecond counts as older
        (fail closed, N4). Raises when the record is unreadable, and while a global kill marker
        is pending (P4-02r K2): the watcher then reads nothing and the GitHub poller sends no
        request."""
        record = self.deps.state_store.read_kill_switch()
        self._refuse_if_marker()
        if record is None or record.engaged or record.rearmed_at is None:
            return None
        delta = record.rearmed_at - _EPOCH
        micros = (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds
        return micros * 1_000 + 999_999

    def kill_cutoff(self) -> str | None:
        """`engaged_at` of the most recent global kill, engaged or rearmed, as store text, or
        None if there never was one. An item created at or before it never starts (N1).
        Raises when the record is unreadable, and while a global kill marker is pending (its
        kill is not in the record yet, P4-02r K2); callers fail closed."""
        record = self.deps.state_store.read_kill_switch()
        self._refuse_if_marker()
        return None if record is None else _ts(record.engaged_at)

    def sender_at_cap(self, sender: str | None) -> bool:
        """Whether this claimed sender's PENDING and QUEUED items fill its cap (N3)."""
        if sender is None:
            return False
        row = self.store.connection().execute(
            "SELECT COUNT(*) FROM items WHERE state IN ('PENDING','QUEUED') AND sender=?",
            (sender,)).fetchone()
        return int(row[0]) >= self.config.max_queue_per_sender

    # -- submit -------------------------------------------------------------------------------

    def submit(
        self,
        work_item: WorkItem,
        profile: str,
        trigger: Trigger = DEFAULT_TRIGGER,
        *,
        model_adapter: Any = None,
        seen_key: tuple[int, int, int, int] | None = None,
    ) -> SubmitResult:
        """The single admission path (inbox, `ingest`, GitHub). `work_item.repo_id` is the
        trusted binding (L-G28); nothing in report text reaches it. Returns at once; it never
        starts a run (`admit_next`/`run_item_now` do)."""
        # Stamped BEFORE the kill check: a kill that engages after the check has an
        # `engaged_at` at or after this, so the kill cutoff holds the item (N1).
        now = _now()
        if self.kill_engaged():
            return SubmitResult(SubmitStatus.REFUSED_KILL)
        cfg = self.config
        item_id = work_item.id
        key = work_item.idempotency_key
        role = "first"
        first_item = item_id
        dup_records = 0
        try:
            with self.store.tx() as conn:
                row = conn.execute(
                    "SELECT first_item, dup_records, dup_counter FROM keys WHERE idem_key=?",
                    (key,),
                ).fetchone()
                if seen_key is not None and conn.execute(
                    "SELECT 1 FROM seen_files WHERE dev=? AND ino=? AND size=? AND mtime_ns=?",
                    seen_key,
                ).fetchone():
                    return SubmitResult(SubmitStatus.DUPLICATE_FILE)
                if row is None:
                    depth = conn.execute(
                        "SELECT COUNT(*), "
                        "SUM(sender IS NOT NULL AND sender = ?), SUM(channel = ?) "
                        "FROM items WHERE state IN ('PENDING','QUEUED')",
                        (work_item.claimed_sender, work_item.channel.value),
                    ).fetchone()
                    total, by_sender, by_channel = (int(depth[0]), int(depth[1] or 0),
                                                    int(depth[2] or 0))
                    refused_by = (
                        "total" if total >= cfg.max_queue
                        else "channel" if by_channel >= cfg.max_queue_per_channel
                        else "sender" if (work_item.claimed_sender is not None
                                          and by_sender >= cfg.max_queue_per_sender)
                        else None)
                    if refused_by is not None:
                        # Not taken: the file is NOT marked seen, so it is read again once
                        # the queue has room (H1; L-G4, L-G7).
                        return SubmitResult(SubmitStatus.REFUSED_FULL, refused_by=refused_by)
                    conn.execute("INSERT INTO keys (idem_key, first_item) VALUES (?,?)",
                                 (key, item_id))
                else:
                    first_item, dup_records, _counter = row[0], int(row[1]), int(row[2])
                    if dup_records >= cfg.max_duplicate_records:
                        conn.execute(
                            "UPDATE keys SET dup_counter = dup_counter + 1 WHERE idem_key=?",
                            (key,))
                        if seen_key is not None:
                            self._mark_seen(conn, seen_key, None)
                        return SubmitResult(SubmitStatus.DUPLICATE_COUNTED, dup_of=first_item)
                    conn.execute("UPDATE keys SET dup_records = dup_records + 1 WHERE idem_key=?",
                                 (key,))
                    role = "dup"
                conn.execute(
                    "INSERT INTO items (item_id, repo_id, channel, sender, idem_key, state, "
                    "profile, trigger_actor, trigger_chan, dup_of, work_item, creator_pid, "
                    "creator_start, created_at, updated_at) "
                    "VALUES (?,?,?,?,?,'PENDING',?,?,?,?,?,?,?,?,?)",
                    (item_id, work_item.repo_id, work_item.channel.value,
                     work_item.claimed_sender, key, profile, trigger.actor.value, trigger.channel,
                     None if role == "first" else first_item, work_item.model_dump_json(),
                     self.store.pid, self.store.start, now, now),
                )
                if seen_key is not None:
                    self._mark_seen(conn, seen_key, item_id)
        except sqlite3.IntegrityError as exc:
            raise ValueError("a work item is submitted once (its ID is its identity)") from exc

        try:
            kwargs = {} if model_adapter is None else {"model_adapter": model_adapter}
            handle = self.deps.create_run(work_item, profile, trigger, **kwargs)
        except Exception:
            self._abandon(item_id, key, release_key=role == "first")
            return SubmitResult(SubmitStatus.ERROR, item_id=item_id)

        handle_json = handle.model_dump_json()
        if role == "dup":
            self._set_run(item_id, handle.run_id, handle_json)
            self._close_duplicate(item_id, handle.run_id, first_item, record=dup_records + 1)
            return SubmitResult(SubmitStatus.DUPLICATE, item_id=item_id, run_id=handle.run_id,
                                dup_of=first_item)
        if not self._promote(item_id, handle.run_id, handle_json, now):
            # A kill landed while `create_run` ran (M8), or engaged and was rearmed since the
            # item was stamped (N1): the item is CANCELLED, never QUEUED. The new run is open
            # in the index; the kill path writes its CANCELLED record.
            self._report_cancelled((handle.run_id,))
            return SubmitResult(SubmitStatus.REFUSED_KILL, item_id=item_id, run_id=handle.run_id)
        self.run_event(handle.run_id, EventType.MANAGER_QUEUED, ManagerQueuedData,
                       repo_id=work_item.repo_id, channel=work_item.channel,
                       dedupe_sha256=key)
        return SubmitResult(SubmitStatus.QUEUED, item_id=item_id, run_id=handle.run_id,
                            busy=self._busy(work_item.repo_id, item_id))

    @staticmethod
    def _mark_seen(conn: sqlite3.Connection, seen_key: tuple[int, int, int, int],
                   item_id: str | None) -> None:
        conn.execute(
            "INSERT OR IGNORE INTO seen_files (dev, ino, size, mtime_ns, item_id) "
            "VALUES (?,?,?,?,?)", (*seen_key, item_id))

    def _set_run(self, item_id: str, run_id: str, handle_json: str) -> None:
        with self.store.tx() as conn:
            conn.execute("UPDATE items SET run_id=?, handle=?, updated_at=? WHERE item_id=?",
                         (run_id, handle_json, _now(), item_id))

    def _promote(self, item_id: str, run_id: str, handle_json: str, created_at: str) -> bool:
        """PENDING -> QUEUED, only if still PENDING, no kill is engaged and no kill engaged
        since the item was stamped (N1), in one transaction. Unreadable = CANCELLED."""
        with self.store.tx() as conn:
            engaged = self.kill_engaged()
            if not engaged:
                try:
                    cutoff = self.kill_cutoff()
                except Exception:
                    engaged = True
                else:
                    engaged = cutoff is not None and created_at <= cutoff
            new_state = "CANCELLED" if engaged else "QUEUED"
            n = conn.execute(
                "UPDATE items SET run_id=?, handle=?, state=?, outcome=?, updated_at=? "
                "WHERE item_id=? AND state='PENDING'",
                (run_id, handle_json, new_state, "CANCELLED" if engaged else None, _now(),
                 item_id)).rowcount
            if n != 1:
                conn.execute("UPDATE items SET run_id=? WHERE item_id=?", (run_id, item_id))
            return n == 1 and not engaged

    def _abandon(self, item_id: str, key: str, *, release_key: bool) -> None:
        """`create_run` failed (or its process died): no usable run. The key and the file's
        seen row are released, so a real report is never suppressed by a failed first attempt
        and the file is read again (M2); duplicates already recorded against it stay."""
        with self.store.tx() as conn:
            conn.execute("UPDATE items SET state='FAILED', updated_at=? WHERE item_id=?",
                         (_now(), item_id))
            conn.execute("DELETE FROM seen_files WHERE item_id=?", (item_id,))
            if release_key:
                conn.execute("DELETE FROM keys WHERE idem_key=? AND first_item=?", (key, item_id))

    def _close_duplicate(self, item_id: str, run_id: str, first_item: str,
                         record: int = 0) -> None:
        first = self.store.get(first_item)
        first_run = None if first is None else first.run_id
        dup = self.store.get(item_id)
        if dup is not None:
            if record < 1:  # recovery: the record number is the key's count so far
                row = self.store.key_row(dup.idem_key)
                record = row[1] if row is not None else 1
            # F-21: the repository of the duplicate's OWN item row (`submit` wrote it from this
            # delivery's `work_item.repo_id`), never the first item's: the key holds no
            # repository, so the two can differ. A row without a valid ID gives None, so the
            # event is still written and nothing is guessed.
            own_repo = dup.repo_id
            if not isinstance(own_repo, str) or not matches(REPO_ID_RE, own_repo):
                own_repo = None
            self.run_event(run_id, EventType.MANAGER_DUPLICATE, ManagerDuplicateData,
                           repo_id=own_repo,
                           first_work_item_id=first_item, first_run_id=first_run,
                           dedupe_sha256=dup.idem_key, duplicate_record=max(1, record))
        notes = (f"duplicate of work item {first_item}",)
        if first_run:
            notes += (f"first run {first_run}",)
        self.deps.writer.end(
            run_id, Outcome.NO_ACTION, ReasonCode.ST_02,
            "an identical report was already received (same bytes, same channel)",
            rule_ids=(), notes=notes)
        with self.store.tx() as conn:
            conn.execute(
                "UPDATE items SET state='DUPLICATE', outcome='NO_ACTION', updated_at=? "
                "WHERE item_id=?", (_now(), item_id))

    def _busy(self, repo_id: str, item_id: str) -> bool:
        conn = self.store.connection()
        if conn.execute("SELECT 1 FROM items WHERE repo_id=? AND state='ACTIVE'",
                        (repo_id,)).fetchone():
            return True
        active = int(conn.execute("SELECT COUNT(*) FROM items WHERE state='ACTIVE'").fetchone()[0])
        if active >= self.limit:
            return True
        return self.gate_refusal() is not None

    # -- admission ----------------------------------------------------------------------------

    def admit_next(self, only_item: str | None = None) -> Admission | None:
        """Atomically pick the oldest eligible QUEUED item and make it ACTIVE (it now holds its
        repository), or return None. Never starts the run. Items are taken in arrival order per
        repository: an item that cannot be started yet (live creator elsewhere, adoption
        failed) blocks its own repository for this pass and never blocks another one."""
        self._maybe_recover()
        self.restore_concurrency()
        self._sync_ended_queued()
        refusal = self.gate_refusal()
        if refusal is not None:
            if refusal == "kill":
                self._mark_kill_pending()
            self._skip_note(refusal)
            return None
        self._sweep_kill_pending()
        self._skip_note(None)
        excluded: set[str] = set()
        while True:
            held: list[str] = []
            chosen, waits = self._pick(only_item, excluded, held)
            self._report_cancelled(tuple(held), note="held_after_kill")
            self._note_waits(waits)
            if chosen is None:
                return None
            try:
                handle, chosen = self._handle_for(chosen)
            except Exception:
                self._release_to_queue(chosen.item_id)
                excluded.add(chosen.repo_id)
                self._safe_note("adopt_failed", chosen.item_id)
                self.system_event(EventType.MANAGER_SKIPPED,
                                  "manager: an orphaned item could not be adopted",
                                  ManagerSkippedData, reason="adopt_failed")
                continue
            self.run_event(chosen.run_id, EventType.MANAGER_ADMITTED, ManagerAdmittedData,
                           repo_id=chosen.repo_id,
                           active_runs=max(1, self.store.count("ACTIVE")),
                           concurrency_limit=self.limit)
            return Admission(item=chosen, handle=handle)

    def _pick(self, only_item: str | None, excluded: set[str], held: list[str]
              ) -> tuple[Item | None, list[tuple[Item, str]]]:
        waits: list[tuple[Item, str]] = []
        blocked = set(excluded)
        with self.store.tx() as conn:
            if self.gate_refusal() is not None:  # the gates, again, inside the transaction (L1)
                return None, waits
            ids = self._hold_pre_kill(conn)  # the kill cutoff, in the claiming transaction (N1)
            if ids is None:
                return None, waits  # the kill record is unreadable: admit nothing
            held.extend(ids)
            active = int(conn.execute(
                "SELECT COUNT(*) FROM items WHERE state='ACTIVE'").fetchone()[0])
            at_limit = active >= self.limit
            for row in conn.execute("SELECT * FROM items WHERE state='QUEUED' ORDER BY seq"):
                item = _item(row)
                if item.kill_pending or (only_item is not None and item.item_id != only_item):
                    continue
                mine = item.creator_pid == self.store.pid and item.creator_start == self.store.start
                if not mine and pid_alive(item.creator_pid, item.creator_start):
                    blocked.add(item.repo_id)  # another live process owns this run's slot
                    continue
                why = None
                if item.repo_id in blocked:
                    why = "an older item of this repository is waiting"
                else:
                    blocker = conn.execute(
                        "SELECT run_id, item_id FROM items WHERE repo_id=? AND state='ACTIVE' "
                        "ORDER BY seq LIMIT 1", (item.repo_id,)).fetchone()
                    if blocker is not None:
                        why = f"repository active run {blocker['run_id'] or blocker['item_id']}"
                    elif at_limit:
                        why = f"concurrency limit {self.limit}"
                if why is not None:
                    blocked.add(item.repo_id)
                    if not item.wait_noted:
                        waits.append((item, why))
                    continue
                conn.execute(
                    "UPDATE items SET state='ACTIVE', owner_pid=?, owner_start=?, updated_at=? "
                    "WHERE item_id=? AND state='QUEUED'",
                    (self.store.pid, self.store.start, _now(), item.item_id))
                return item, waits
        return None, waits

    def _handle_for(self, item: Item) -> tuple[RunHandle, Item]:
        """A startable handle. A run another process created cannot be started here
        (`entry.start_run` only knows its own process's runs), so for an item whose creator is
        gone the run is re-created through the public `create_run` from the persisted WorkItem
        JSON, and the old, never-started run record is closed NO_ACTION with a note (H3)."""
        if item.creator_pid == self.store.pid and item.creator_start == self.store.start:
            return RunHandle.model_validate_json(item.handle or ""), item
        if self.deps.adopt is not None:
            return self.deps.adopt(item), item
        work_item = WorkItem.model_validate_json(item.work_item)
        trigger = Trigger(actor=Actor(item.trigger_actor), channel=item.trigger_chan)
        handle = self.deps.create_run(work_item, item.profile, trigger)
        with self.store.tx() as conn:
            conn.execute(
                "UPDATE items SET run_id=?, handle=?, creator_pid=?, creator_start=?, "
                "updated_at=? WHERE item_id=?",
                (handle.run_id, handle.model_dump_json(), self.store.pid, self.store.start,
                 _now(), item.item_id))
        if item.run_id:
            self.deps.writer.end(
                item.run_id, Outcome.NO_ACTION, None,
                "this run never started: its creating process exited, so the item was "
                "re-created as a new run",
                notes=(f"superseded by run {handle.run_id}", "no automatic resume (02 §5)"))
        updated = self.store.get(item.item_id)
        return handle, updated or item

    def _note_waits(self, waits: list[tuple[Item, str]]) -> None:
        for item, why in waits:
            with self.store.tx() as conn:
                won = conn.execute("UPDATE items SET wait_noted=1 WHERE item_id=? AND "
                                   "wait_noted=0", (item.item_id,)).rowcount
            if won != 1 or not item.run_id:
                continue
            # POL-19 QUEUE, once per wait episode, as a real `policy.decision` on the code
            # action ADMIT (L27, L62, L63; P3-LC); the flag is reset when the record could not
            # be written, so a failure never loses the episode (M9).
            if not self.deps.writer.policy_queue(item.run_id, why):
                with self.store.tx() as conn:
                    conn.execute("UPDATE items SET wait_noted=0 WHERE item_id=?", (item.item_id,))

    def _release_to_queue(self, item_id: str) -> None:
        with self.store.tx() as conn:
            conn.execute("UPDATE items SET state='QUEUED', owner_pid=NULL, owner_start=NULL, "
                         "wait_noted=0, updated_at=? WHERE item_id=? AND state='ACTIVE'",
                         (_now(), item_id))

    def _skip_note(self, reason: str | None) -> None:
        with self._mutex:
            changed = reason != self._last_skip
            self._last_skip = reason
        if changed and reason is not None:
            self._safe_note("admission_skipped", reason)
            self.system_event(EventType.MANAGER_SKIPPED, f"manager: admission paused ({reason})",
                              ManagerSkippedData, reason=reason)

    def _safe_note(self, name: str, detail: str) -> None:
        with contextlib.suppress(Exception):
            self.store.add_note(name, detail)

    def run_admitted(self, admission: Admission) -> Outcome:
        """Run one admitted item in the calling thread; the repository is released on EVERY
        path, including KeyboardInterrupt and a failing error writer (M6)."""
        item = admission.item
        outcome = Outcome.ERROR
        pending: BaseException | None = None
        try:
            outcome = self.deps.start_run(admission.handle)
        except ResumeRefused:
            # An INTERRUPTED or CANCELLED run is never resumed (L-I25): keep its recorded
            # outcome; this is not an ERROR of the item (review L3).
            outcome = Outcome.ERROR
            with contextlib.suppress(Exception):
                ended = self.deps.writer.read_run(item.run_id) if item.run_id else None
                if ended is not None and ended.outcome is not None:
                    outcome = ended.outcome
        except BaseException as exc:
            pending = None if isinstance(exc, Exception) else exc
            outcome = Outcome.ERROR
            if item.run_id:
                with contextlib.suppress(Exception):
                    self.deps.writer.end(
                        item.run_id, Outcome.ERROR, ReasonCode.ST_13,
                        f"the run raised {type(exc).__name__}",
                        notes=("written by the run manager after start_run raised",))
        finally:
            self._finish(item.item_id, outcome)
        if pending is not None:
            raise pending
        return outcome

    def _finish(self, item_id: str, outcome: Outcome) -> None:
        delay = 0.05
        for attempt in range(8):
            try:
                with self.store.tx() as conn:
                    conn.execute(
                        "UPDATE items SET state='DONE', outcome=?, updated_at=? "
                        "WHERE item_id=? AND state='ACTIVE'", (outcome.value, _now(), item_id))
                return
            except sqlite3.Error:
                if attempt == 7:
                    with self._mutex:  # this process keeps ownership and retries at recovery
                        self._retry.add(item_id)
                    return
                time.sleep(delay)
                delay = min(delay * 2, 1.0)

    def run_item_now(self, item_id: str) -> tuple[bool, Outcome | None]:
        """`ingest`'s foreground path: admit this item only, run it, return (started, outcome).
        (False, None) means busy or gated; the item stays QUEUED (L-G3)."""
        adm = self.admit_next(only_item=item_id)
        if adm is None:
            return False, None
        return True, self.run_admitted(adm)

    def _sync_ended_queued(self) -> None:
        """A QUEUED item whose run record is already ENDED (the kill thread cancelled it) is
        indexed, never started. The manager writes no record for it (L29, L58)."""
        for item in self.store.items("QUEUED"):
            if not item.run_id:
                continue
            try:
                run = self.deps.writer.read_run(item.run_id)
            except Exception:
                continue
            if run is not None and run.outcome is not None:
                with self.store.tx() as conn:
                    conn.execute(
                        "UPDATE items SET state=?, outcome=?, updated_at=? "
                        "WHERE item_id=? AND state='QUEUED'",
                        ("CANCELLED" if run.outcome is Outcome.CANCELLED else "DONE",
                         run.outcome.value, _now(), item.item_id))

    # -- kill and recovery ----------------------------------------------------------------------

    def cancel_queued(self) -> tuple[str, ...]:
        """For the kill thread (16 L-I38): mark every QUEUED item (and every first item still
        PENDING) CANCELLED and return the run IDs, so the kill thread writes their CANCELLED
        records. The manager writes none itself. It returns every ID, also those the backstop
        already flagged, so no hand-off is lost (M5)."""
        with self.store.tx() as conn:
            rows = conn.execute(
                "SELECT run_id FROM items WHERE state='QUEUED' OR (state='PENDING' AND "
                "dup_of IS NULL) ORDER BY seq").fetchall()
            conn.execute("UPDATE items SET state='CANCELLED', outcome='CANCELLED', updated_at=? "
                         "WHERE state='QUEUED' OR (state='PENDING' AND dup_of IS NULL)",
                         (_now(),))
        return tuple(r[0] for r in rows if r[0])

    def _mark_kill_pending(self) -> None:
        """Backstop under a kill: only blocks admission. The items stay QUEUED so the kill
        thread's `cancel_queued()` still receives their run IDs (M5)."""
        with self.store.tx() as conn:
            conn.execute("UPDATE items SET kill_pending=1 WHERE state='QUEUED' AND kill_pending=0")

    def _sweep_kill_pending(self) -> None:
        """The kill is over (rearmed) and nobody collected these: CANCELLED, never started
        (KS-I5), their IDs reported in full, one note each (no truncation)."""
        if self.store.count("QUEUED") == 0:
            return
        with self.store.tx() as conn:
            rows = conn.execute("SELECT run_id FROM items WHERE state='QUEUED' AND "
                                "kill_pending=1 ORDER BY seq").fetchall()
            if not rows:
                return
            conn.execute("UPDATE items SET state='CANCELLED', outcome='CANCELLED', updated_at=? "
                         "WHERE state='QUEUED' AND kill_pending=1", (_now(),))
        self._report_cancelled(tuple(r[0] for r in rows if r[0]))

    def _hold_pre_kill(self, conn: sqlite3.Connection) -> list[str] | None:
        """Inside the caller's transaction: CANCEL every QUEUED item created at or before the
        most recent kill's `engaged_at` (persisted record), whether or not any runner saw that
        kill (N1; KS-I5; L-G7, L-G22). Returns their run IDs, or None when the kill record is
        unreadable or shows a kill engaged since the gate check (the caller then admits
        nothing, and the kill thread's `cancel_queued` still gets every ID, M5). The manager
        writes no CANCELLED record: the IDs go to `on_cancelled`, and a note marks each as held
        for an explicit operator re-submit (L-G2: a re-submit of the same bytes stays a
        duplicate until a re-ingest flag exists). A pending global kill marker is a kill whose
        record may not be written yet (P4-02r K2): None, as for an engaged record."""
        try:
            record = self.deps.state_store.read_kill_switch()
        except Exception:
            return None
        if self.global_marker_pending():
            return None
        if record is None:
            return []
        if record.engaged:
            return None
        cutoff = _ts(record.engaged_at)
        rows = conn.execute(
            "SELECT run_id FROM items WHERE state='QUEUED' AND created_at <= ? ORDER BY seq",
            (cutoff,)).fetchall()
        if rows:
            conn.execute(
                "UPDATE items SET state='CANCELLED', outcome='CANCELLED', updated_at=? "
                "WHERE state='QUEUED' AND created_at <= ?", (_now(), cutoff))
        return [r[0] for r in rows if r[0]]

    def _report_cancelled(self, run_ids: tuple[str, ...],
                          note: str = "kill_cancelled_queued") -> None:
        for run_id in run_ids:
            self._safe_note(note, run_id)
        if run_ids:  # one system event per hand-off, every ID in it (M5, M9)
            self.system_event(EventType.MANAGER_SKIPPED,
                              f"manager: {len(run_ids)} queued run(s) cancelled ({note})",
                              ManagerSkippedData, reason=note, cancelled_queued_runs=run_ids)
        if run_ids and self.deps.on_cancelled is not None:
            with contextlib.suppress(Exception):
                self.deps.on_cancelled(run_ids)

    def _maybe_recover(self) -> None:
        now = time.monotonic()
        if now - self._last_recover >= self.config.recover_interval_s:
            self._last_recover = now
            self.recover_dead()

    def recover_dead(
        self, reaped: Mapping[str, Sequence[str]] | Sequence[str] = ()
    ) -> RecoveryReport:
        """Free everything a dead process left behind (L-G7, L-G29). Safe to call often and
        from several processes at once. Live or unclear owners are never touched (H4). A dead
        run ends INTERRUPTED through `recovery.recover_interrupted` (L-I10, L-I50) and its
        recovery report is kept in `RecoveryReport.interrupted_reports`; `reaped` is the list of
        containers the reconciler removed."""
        report = RecoveryReport()
        tools = self.recovery_tools()
        conn = self.store.connection()
        for row in conn.execute(
                "SELECT item_id, run_id, owner_pid, owner_start FROM items WHERE state='ACTIVE'"
        ).fetchall():
            self._recover_active(row, reaped, tools, report, live="skip")
        for item in self.store.items("PENDING"):
            if pid_alive(item.creator_pid, item.creator_start):
                continue
            if item.dup_of is not None and item.run_id:
                self._close_duplicate(item.item_id, item.run_id, item.dup_of)
                report.duplicates_closed.append(item.item_id)
            else:
                self._abandon(item.item_id, item.idem_key, release_key=item.dup_of is None)
                with contextlib.suppress(Exception):
                    self.deps.writer.close_orphans(item.item_id)
                report.abandoned_pending.append(item.item_id)
        self._record_recovery(report)
        return report

    def recovery_tools(self) -> RecoveryTools:
        """The collaborators of `recovery.recover_interrupted` over this manager's writer,
        ledger and spend records (P4-05)."""
        return tools_from_writer(
            self.deps.writer, self.deps.ledger, self.deps.settle_reservations,
            keep_worktree_on_failure=self.deps.keep_worktree_on_failure,
            unattributed=self.deps.unattributed_reservations)

    def _record_recovery(self, report: RecoveryReport) -> None:
        if (report.interrupted or report.abandoned_pending or report.duplicates_closed
                or report.failures):  # only a pass that found something writes (M9)
            self.system_event(
                EventType.MANAGER_RECOVERED, "manager: recovery freed a dead process's work",
                ManagerRecoveredData, interrupted_runs=tuple(report.interrupted),
                abandoned_items=tuple(report.abandoned_pending),
                duplicates_closed=tuple(report.duplicates_closed),
                failed_items=tuple(report.failures))

    def _recover_active(
        self,
        row: Any,
        reaped: Mapping[str, Sequence[str]] | Sequence[str],
        tools: RecoveryTools,
        report: RecoveryReport,
        *,
        live: str,
    ) -> None:
        """One ACTIVE item of `recover_dead` (or of `recover_run`): its owner must be gone (H4).
        `live="skip"` leaves a live owner's item alone (the periodic sweep); `live="raise"`
        raises `RunOwnerAlive` (the startup reconciler, which holds the runner lock, so a live
        owner means a process that runs without it: refuse, fail closed)."""
        pid, start = row["owner_pid"], row["owner_start"]
        with self._mutex:
            retrying = row["item_id"] in self._retry
        if not retrying and pid is not None and pid_alive(int(pid), start or ""):
            if live == "raise":
                raise RunOwnerAlive(
                    f"run {row['run_id'] or row['item_id']} is held by a live process "
                    f"(PID {int(pid)}); it is not recovered")
            return
        with self.store.tx() as c:  # compare-and-set claim: one recoverer wins
            won = c.execute(
                "UPDATE items SET owner_pid=?, owner_start=? WHERE item_id=? AND state="
                "'ACTIVE' AND owner_pid IS ? AND owner_start IS ?",
                (self.store.pid, self.store.start, row["item_id"], pid, start)).rowcount
        if won != 1:
            if live == "raise":
                raise RunOwnerAlive(
                    f"run {row['run_id'] or row['item_id']} was claimed by another recoverer")
            return
        outcome = Outcome.INTERRUPTED
        ok = True
        if row["run_id"]:
            ended = None
            with contextlib.suppress(Exception):
                ended = self.deps.writer.read_run(row["run_id"])
            if ended is not None and ended.outcome is not None:
                outcome = ended.outcome  # the run did end; only the item row was stale (L3)
            else:
                interrupted = recover_interrupted(
                    row["run_id"],
                    reaped.get(row["run_id"], ()) if isinstance(reaped, Mapping) else reaped,
                    tools)
                ok = interrupted.ended
                report.interrupted_reports.append(interrupted)
        if ok:
            with self._mutex:
                self._retry.discard(row["item_id"])
            self._finish(row["item_id"], outcome)
            if outcome is Outcome.INTERRUPTED:
                report.interrupted.append(row["run_id"] or row["item_id"])
        else:
            # Keep this process as the owner (its own liveness now governs) and retry at
            # the next sweep; never null the owner (H4).
            with self._mutex:
                self._retry.add(row["item_id"])
            report.failures.append(row["item_id"])

    def recover_run(self, run_id: str, reaped: Sequence[str] = ()) -> RecoveryReport:
        """P4-INT D (16 L-I10, L-I39, L-I50): the startup reconciler's recovery of ONE admitted
        run, under the runner lock. The manager's ACTIVE item of that run goes through the
        same steps as `recover_dead` (INTERRUPTED through `recovery.recover_interrupted`, then
        its POL-19 claim freed), with only this run's reaped containers. A run of the index
        that no ACTIVE item holds ends INTERRUPTED through the same function. A run that has
        already ended is left as it is. Raises `RunOwnerAlive` when a live process owns it,
        and `RecoveryIncomplete` when a record could not be written; the reconciler lists
        either as an error and the runner refuses work."""
        report = RecoveryReport()
        tools = self.recovery_tools()
        rows = self.store.connection().execute(
            "SELECT item_id, run_id, owner_pid, owner_start FROM items WHERE state='ACTIVE' "
            "AND run_id=?", (run_id,)).fetchall()
        for row in rows:
            self._recover_active(row, {run_id: tuple(reaped)}, tools, report, live="raise")
        if not rows:
            run = self.deps.writer.read_run(run_id)
            if run is not None and run.outcome is None:
                interrupted = recover_interrupted(run_id, tuple(reaped), tools)
                report.interrupted_reports.append(interrupted)
                if interrupted.ended:
                    report.interrupted.append(run_id)
                else:
                    report.failures.append(run_id)
        self._record_recovery(report)
        if report.failures:
            raise RecoveryIncomplete(f"run {run_id}: a recovery record was not written; the "
                                     "next sweep retries it")
        return report

    def cancel_queued_run(self, run_id: str) -> bool:
        """P4-INT D (P4-02r L11; KS-I5; 15 L-G29): the startup reconciler's cancel of exactly
        ONE queued run (under a kill, a STOP file or its own per-run request): CANCELLED,
        never started, its records written through `on_cancelled`. Never `cancel_queued()`,
        which cancels every queued item. True when this call cancelled its manager item."""
        with self.store.tx() as conn:
            changed = conn.execute(
                "UPDATE items SET state='CANCELLED', outcome='CANCELLED', updated_at=? "
                "WHERE run_id=? AND (state='QUEUED' OR (state='PENDING' AND dup_of IS NULL))",
                (_now(), run_id)).rowcount
        if changed:
            self._report_cancelled((run_id,), note="startup_cancelled_queued")
        elif self.deps.on_cancelled is not None:
            # No manager item: the index's QUEUED run still gets its CANCELLED records (the
            # closer writes them only for a run that is QUEUED there).
            with contextlib.suppress(Exception):
                self.deps.on_cancelled((run_id,))
        return changed > 0

    def startup(
        self, reaped: Mapping[str, Sequence[str]] | Sequence[str] = ()
    ) -> RecoveryReport:
        """P3-03's startup recovery (04 §7 startup). Since P4-INT D no runner start calls it:
        `ingest`, `serve --inbox` and `demo` run `killswitch.reconciler.run_startup` through
        `wiring.start_runner` (16 L-I10, L-I39), which reaches `recover_run` and
        `cancel_queued_run` here. Kept for its tests. QUEUED items stay QUEUED, except under a
        persisted global kill, where they are CANCELLED so nothing starts by itself after a
        rearm (L-G29, KS-I5); their run IDs are returned for the kill thread to record. After a
        rearm, the items the kill should have cancelled but no runner saw (created at or before
        its `engaged_at`) are CANCELLED too and listed in `held_after_kill` (N1)."""
        report = self.recover_dead(reaped) if reaped else self.recover_dead()
        if self.kill_engaged():
            ids = self.cancel_queued()
            report.cancelled_queued.extend(ids)
            self._report_cancelled(ids)
            return report
        with self.store.tx() as conn:
            held = self._hold_pre_kill(conn) or []  # unreadable: `_pick` admits nothing anyway
        report.held_after_kill.extend(held)
        self._report_cancelled(tuple(held), note="held_after_kill")
        return report

    # -- introspection (tests, status) ------------------------------------------------------------

    def duplicate_counter(self, idem_key: str) -> int:
        row = self.store.key_row(idem_key)
        return 0 if row is None else row[2]

    def state_of(self, item_id: str) -> str | None:
        item = self.store.get(item_id)
        return None if item is None else item.state

    def handle_json(self, handle: RunHandle) -> str:
        return json.dumps(handle.model_dump(mode="json"))
