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
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any

from sentinel.domain.common import utc_now
from sentinel.domain.run import Outcome, ReasonCode
from sentinel.domain.seams import DEFAULT_TRIGGER, RunHandle, Trigger
from sentinel.domain.workitem import WorkItem
from sentinel.orchestrator.manager.store import (
    Item,
    ManagerStore,
    _now,
    pid_alive,
)
from sentinel.orchestrator.manager.terminal import TerminalWriter

__all__ = [
    "Admission",
    "Deps",
    "ManagerConfig",
    "RecoveryReport",
    "RunManager",
    "SubmitResult",
    "SubmitStatus",
]

POL19 = "POL-19"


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
    #: The in-code daily cap (L46); None disables the manager's own check.
    day_cap_usd: Decimal | None = None

    def __post_init__(self) -> None:
        if self.max_concurrency < 1 or self.max_queue < 1 or self.max_duplicate_records < 0:
            raise ValueError("manager limits must be positive")


@dataclass
class Deps:
    create_run: Callable[..., RunHandle]
    start_run: Callable[[RunHandle], Outcome]
    state_store: Any
    stop_file: Path
    writer: TerminalWriter
    #: Rebuilds a startable handle for a QUEUED run that another (dead or exited) process
    #: created: `entry.start_run` only knows runs created in its own process. None = such items
    #: stay QUEUED (PR request: an `entry` function for this).
    adopt: Callable[[Item], RunHandle] | None = None
    today: Callable[[], date] = lambda: utc_now().date()


@dataclass(frozen=True)
class SubmitResult:
    status: SubmitStatus
    item_id: str | None = None
    run_id: str | None = None
    dup_of: str | None = None
    #: QUEUED only: the repository or the limit was busy when `submit` returned.
    busy: bool = False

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
    failures: list[str] = field(default_factory=list)


class RunManager:
    def __init__(self, data_dir: Path, deps: Deps, config: ManagerConfig | None = None) -> None:
        self.config = config or ManagerConfig()
        self.deps = deps
        self.store = ManagerStore(data_dir)
        self._limit = self.config.max_concurrency
        self._mutex = threading.Lock()  # guards _limit and _last_skip only
        self._last_skip: str | None = None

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

    # -- gates --------------------------------------------------------------------------------

    def gate_refusal(self) -> str | None:
        """Why nothing may start now, or None. Fresh reads each time; unreadable = refused."""
        from sentinel.killswitch import KillEngaged, refuse_if_stopped

        try:
            refuse_if_stopped(stop_file=self.deps.stop_file, state_store=self.deps.state_store)
        except KillEngaged:
            return "kill"
        try:
            stop = self.deps.state_store.read_budget_stop()
        except Exception:
            return "budget_stop_unreadable"
        if stop is not None and stop.engaged:
            return "budget_stop"
        cap = self.config.day_cap_usd
        if cap is not None:
            try:
                spent = self.deps.state_store.read_day_spend(self.deps.today()).usd
            except Exception:
                return "day_cap_unreadable"
            if spent >= cap:
                return "day_cap"
        return None

    def _kill_refusal(self) -> bool:
        from sentinel.killswitch import KillEngaged, refuse_if_stopped

        try:
            refuse_if_stopped(stop_file=self.deps.stop_file, state_store=self.deps.state_store)
        except KillEngaged:
            return True
        return False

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
        if self._kill_refusal():
            return SubmitResult(SubmitStatus.REFUSED_KILL)
        cfg = self.config
        item_id = work_item.id
        key = work_item.idempotency_key
        now = _now()
        role = "first"
        first_item = item_id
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
                    if (
                        total >= cfg.max_queue
                        or (work_item.claimed_sender is not None
                            and by_sender >= cfg.max_queue_per_sender)
                        or by_channel >= cfg.max_queue_per_channel
                    ):
                        if seen_key is not None:
                            self._mark_seen(conn, seen_key, None)
                        return SubmitResult(SubmitStatus.REFUSED_FULL)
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
            self._set_run(item_id, handle.run_id, handle_json, None)
            self._close_duplicate(item_id, handle.run_id, first_item)
            return SubmitResult(SubmitStatus.DUPLICATE, item_id=item_id, run_id=handle.run_id,
                                dup_of=first_item)
        self._set_run(item_id, handle.run_id, handle_json, "QUEUED")
        self.deps.writer.note(handle.run_id, "queued", {
            "key_prefix": key[:16], "repo_id": work_item.repo_id,
            "channel": work_item.channel.value})
        return SubmitResult(SubmitStatus.QUEUED, item_id=item_id, run_id=handle.run_id,
                            busy=self._busy(work_item.repo_id, item_id))

    @staticmethod
    def _mark_seen(conn: sqlite3.Connection, seen_key: tuple[int, int, int, int],
                   item_id: str | None) -> None:
        conn.execute(
            "INSERT OR IGNORE INTO seen_files (dev, ino, size, mtime_ns, item_id) VALUES (?,?,?,?,?)",
            (*seen_key, item_id))

    def _set_run(self, item_id: str, run_id: str, handle_json: str, state: str | None) -> None:
        with self.store.tx() as conn:
            conn.execute(
                "UPDATE items SET run_id=?, handle=?, state=COALESCE(?, state), updated_at=? "
                "WHERE item_id=?", (run_id, handle_json, state, _now(), item_id))

    def _abandon(self, item_id: str, key: str, *, release_key: bool) -> None:
        """`create_run` failed: no run exists. The key is released (a real report must never be
        suppressed by a failed first attempt); duplicates already recorded against it stay."""
        with self.store.tx() as conn:
            conn.execute("UPDATE items SET state='FAILED', updated_at=? WHERE item_id=?",
                         (_now(), item_id))
            if release_key:
                conn.execute("DELETE FROM keys WHERE idem_key=? AND first_item=?", (key, item_id))

    def _close_duplicate(self, item_id: str, run_id: str, first_item: str) -> None:
        first = self.store.get(first_item)
        first_run = None if first is None else first.run_id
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
        repository), or return None. Never starts the run."""
        self.recover_dead()
        self._sync_ended_queued()
        refusal = self.gate_refusal()
        if refusal is not None:
            if refusal == "kill":
                # Nothing may start by itself after a rearm (KS-I5, L-G22). The kill thread
                # normally does this first; this is the backstop. The manager writes no
                # CANCELLED record: the run IDs are kept in the system notes for the kill path.
                ids = self.cancel_queued()
                if ids:
                    self.store.add_note("kill_cancelled_queued", ",".join(ids)[:200])
            self._skip_note(refusal)
            return None
        self._skip_note(None)
        waits: list[tuple[Item, str]] = []
        chosen: Item | None = None
        with self.store.tx() as conn:
            active = int(conn.execute(
                "SELECT COUNT(*) FROM items WHERE state='ACTIVE'").fetchone()[0])
            at_limit = active >= self.limit
            rows = conn.execute(
                "SELECT * FROM items WHERE state='QUEUED' ORDER BY seq").fetchall()
            from sentinel.orchestrator.manager.store import _item

            for row in rows:
                item = _item(row)
                if only_item is not None and item.item_id != only_item:
                    continue
                blocker = conn.execute(
                    "SELECT run_id, item_id FROM items WHERE repo_id=? AND state='ACTIVE' "
                    "ORDER BY seq LIMIT 1", (item.repo_id,)).fetchone()
                why = None
                if blocker is not None:
                    why = f"repository active run {blocker['run_id'] or blocker['item_id']}"
                elif at_limit:
                    why = f"concurrency limit {self.limit}"
                if why is not None:
                    if not item.wait_noted:
                        conn.execute("UPDATE items SET wait_noted=1 WHERE item_id=?",
                                     (item.item_id,))
                        waits.append((item, why))
                    continue
                if item.creator_pid != self.store.pid or item.creator_start != self.store.start:
                    if self.deps.adopt is None:
                        continue  # stays QUEUED: no way to start a run another process made
                conn.execute(
                    "UPDATE items SET state='ACTIVE', owner_pid=?, owner_start=?, updated_at=? "
                    "WHERE item_id=? AND state='QUEUED'",
                    (self.store.pid, self.store.start, _now(), item.item_id))
                chosen = item
                break
        for item, why in waits:
            if item.run_id:  # POL-19 QUEUE, once per wait episode (L27, L62, L63)
                self.deps.writer.note(item.run_id, "policy_queue", {
                    "rule_id": POL19, "decision": "QUEUE", "blocked_by": why})
        if chosen is None:
            return None
        try:
            if chosen.creator_pid == self.store.pid and chosen.creator_start == self.store.start:
                handle = RunHandle.model_validate_json(chosen.handle or "")
            else:
                assert self.deps.adopt is not None
                handle = self.deps.adopt(chosen)
        except Exception:
            self._release_to_queue(chosen.item_id)
            return None
        if chosen.run_id:
            self.deps.writer.note(chosen.run_id, "admitted", {"repo_id": chosen.repo_id})
        return Admission(item=chosen, handle=handle)

    def _release_to_queue(self, item_id: str) -> None:
        with self.store.tx() as conn:
            conn.execute("UPDATE items SET state='QUEUED', owner_pid=NULL, owner_start=NULL, "
                         "updated_at=? WHERE item_id=? AND state='ACTIVE'", (_now(), item_id))

    def _skip_note(self, reason: str | None) -> None:
        with self._mutex:
            changed = reason != self._last_skip
            self._last_skip = reason
        if changed and reason is not None:
            with contextlib.suppress(Exception):
                self.store.add_note("admission_skipped", reason)

    def run_admitted(self, admission: Admission) -> Outcome:
        """Run one admitted item in the calling thread; ALWAYS releases the repository."""
        item = admission.item
        outcome: Outcome
        try:
            outcome = self.deps.start_run(admission.handle)
        except Exception as exc:
            outcome = Outcome.ERROR
            if item.run_id:
                self.deps.writer.end(
                    item.run_id, Outcome.ERROR, ReasonCode.ST_13,
                    f"the run raised {type(exc).__name__}",
                    notes=("written by the run manager after start_run raised",))
        self._finish(item.item_id, outcome)
        return outcome

    def _finish(self, item_id: str, outcome: Outcome) -> None:
        with self.store.tx() as conn:
            conn.execute(
                "UPDATE items SET state='DONE', outcome=?, updated_at=? "
                "WHERE item_id=? AND state='ACTIVE'", (outcome.value, _now(), item_id))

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
        """For the kill thread (16 L-I38): mark every QUEUED item CANCELLED in the manager's
        table and return their run IDs, so the kill thread writes their CANCELLED records. The
        manager writes none itself."""
        with self.store.tx() as conn:
            rows = conn.execute(
                "SELECT run_id FROM items WHERE state='QUEUED' ORDER BY seq").fetchall()
            conn.execute("UPDATE items SET state='CANCELLED', outcome='CANCELLED', updated_at=? "
                         "WHERE state='QUEUED'", (_now(),))
        return tuple(r[0] for r in rows if r[0])

    def recover_dead(self) -> RecoveryReport:
        """Free everything a dead process left behind (L-G7, L-G29). Safe to call often and
        from several processes at once. Live owners are never touched."""
        report = RecoveryReport()
        conn = self.store.connection()
        # 1. ACTIVE items: owner NULL or not alive.
        for row in conn.execute(
                "SELECT item_id, run_id, owner_pid, owner_start FROM items WHERE state='ACTIVE'"
        ).fetchall():
            pid, start = row["owner_pid"], row["owner_start"]
            if pid is not None and pid_alive(int(pid), start or ""):
                continue
            with self.store.tx() as c:  # compare-and-set claim: one recoverer wins
                won = c.execute(
                    "UPDATE items SET owner_pid=?, owner_start=? WHERE item_id=? AND state="
                    "'ACTIVE' AND owner_pid IS ? AND owner_start IS ?",
                    (self.store.pid, self.store.start, row["item_id"], pid, start)).rowcount
            if won != 1:
                continue
            ok = True
            if row["run_id"]:
                ok = self.deps.writer.end(
                    row["run_id"], Outcome.INTERRUPTED, None,
                    "the process that was running this run is gone; it is not resumed",
                    notes=("recovery report: the owning process died before the run ended "
                           "(15 L-G29); no automatic resume (02 §5)",))
            if ok:
                self._finish_interrupted(row["item_id"])
                report.interrupted.append(row["run_id"] or row["item_id"])
            else:
                report.failures.append(row["item_id"])
                with self.store.tx() as c:  # release the claim so the next recovery retries
                    c.execute("UPDATE items SET owner_pid=NULL, owner_start=NULL WHERE item_id=?",
                              (row["item_id"],))
        # 2. PENDING items whose creator died.
        for item in self.store.items("PENDING"):
            if pid_alive(item.creator_pid, item.creator_start):
                continue
            if item.dup_of is not None and item.run_id:
                self._close_duplicate(item.item_id, item.run_id, item.dup_of)
                report.duplicates_closed.append(item.item_id)
            else:
                self._abandon(item.item_id, item.idem_key, release_key=item.dup_of is None)
                report.abandoned_pending.append(item.item_id)
        return report

    def _finish_interrupted(self, item_id: str) -> None:
        with self.store.tx() as conn:
            conn.execute("UPDATE items SET state='DONE', outcome='INTERRUPTED', updated_at=? "
                         "WHERE item_id=? AND state='ACTIVE'", (_now(), item_id))

    def startup(self) -> RecoveryReport:
        """Before accepting work (04 §7 startup). QUEUED items stay QUEUED, except under a
        persisted global kill, where they are CANCELLED so nothing starts by itself after a
        rearm (L-G29, KS-I5); their run IDs are returned for the kill thread to record."""
        report = self.recover_dead()
        if self._kill_refusal():
            report.cancelled_queued.extend(self.cancel_queued())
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
