# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The inbox watcher and the dispatcher loop (P3-03; 15 L-G3, L-G4, L-G7, L-G22, L-G28, L-G35).

The watcher polls one inbox folder (one inbox per repo ID, L-G28), never follows a link, never
reads a file twice, and reads nothing while a kill is engaged. Every file is opened ONCE,
through a descriptor opened on the inbox (`O_NOFOLLOW`, then `fstat`), and the bytes it checked
are what `ingest` receives: `ingest` never opens a path (H5). `processed/` is a descriptor
opened with `O_NOFOLLOW` and checked to be a real directory of this user (M1). The P3-01
hardened opener replaces `_read_checked` when it lands.

What is permanent and what is not: a verdict that cannot change (not a regular file, a hard
link, oversize) writes a "rejected" row in the seen table; anything that may be transient
(a file renamed during the poll, EMFILE, an `ingest` exception) only counts a bounded number of
retries before it becomes a rejection (M2), and so does a `create_run` error, which a
configuration error repeats on every try (N2). A refused-because-full file is never marked seen
(H1). Only the total and per-channel caps are backpressure: a file refused at its claimed
sender's cap is skipped, left for later and not read again while that sender stays at its cap,
so a spoofed sender stalls nobody else (N3). After a `rearm` only files newer than the rearm are
read (L-G35, KS-I5), judged by the older of mtime and ctime: a writer can set mtime, not ctime
(N4). Older files are listed in `held` and need a human to re-drop them.
"""

from __future__ import annotations

import os
import stat
import threading
from collections.abc import Callable
from pathlib import Path

from sentinel.domain.common import new_ulid
from sentinel.domain.events import (
    EventType,
    ManagerBackpressureData,
    ManagerRejectedData,
    ManagerSkippedData,
)
from sentinel.domain.seams import Trigger
from sentinel.domain.workitem import WorkItem
from sentinel.orchestrator.manager.core import RunManager, SubmitStatus
from sentinel.orchestrator.manager.store import AlreadyRunning, InstanceLock

__all__ = ["AlreadyRunning", "Dispatcher", "InstanceLock", "IngestFn", "Watcher"]

PROCESSED_DIR = "processed"
MAX_TRANSIENT_RETRIES = 5
MAX_SCAN_ENTRIES = 20_000

#: ingest(data, name) -> WorkItem. `data` are the bytes the watcher read from the checked
#: descriptor, `name` the file's name (for display only). It closes over the inbox's repo_id,
#: the channel rule and the settings.
IngestFn = Callable[[bytes, str], WorkItem]

Key = tuple[int, int, int, int]


class _Transient(Exception):
    """A failure that may not repeat: the file stays unseen and is retried."""


class _Permanent(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class Watcher:
    def __init__(
        self,
        manager: RunManager,
        inbox: Path,
        ingest: IngestFn,
        *,
        profile: str,
        trigger: Trigger,
        max_file_bytes: int = 2 * 1024 * 1024,
        max_files_per_poll: int = 100,
    ) -> None:
        self.manager = manager
        self.inbox = Path(inbox)
        self.ingest = ingest
        self.profile = profile
        self.trigger = trigger
        self.max_file_bytes = max_file_bytes
        self.max_files_per_poll = max_files_per_poll
        self._dir_fd: int | None = None
        self._processed_fd: int | None = None
        self._prev: dict[str, Key] = {}
        self._fails: dict[Key, int] = {}
        self._capped: dict[Key, str] = {}  # file -> its claimed sender, refused at its cap (N3)
        self._rejected: dict[str, int] = {}  # code -> rejections this pass: one event per code
        self._backpressure = False
        self.held: list[str] = []  # files older than the last rearm (L-G35)
        self.reads = 0  # files whose content was opened (tests: zero under a kill)

    # -- lifecycle ----------------------------------------------------------------------------

    def start(self) -> None:
        self.manager.acquire_runner_lock()  # idempotent; before anything else (M10)
        self.inbox.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._dir_fd = os.open(self.inbox, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            try:
                os.mkdir(PROCESSED_DIR, 0o700, dir_fd=self._dir_fd)
            except FileExistsError:
                pass
            fd = os.open(PROCESSED_DIR, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                         | os.O_CLOEXEC, dir_fd=self._dir_fd)
        except OSError as exc:
            self.close()
            raise ValueError("the inbox's processed/ is not a real directory (M1)") from exc
        st = os.fstat(fd)
        if st.st_uid != os.getuid():
            os.close(fd)
            self.close()
            raise ValueError("the inbox's processed/ belongs to another user")
        self._processed_fd = fd

    def close(self) -> None:
        for name in ("_processed_fd", "_dir_fd"):
            fd = getattr(self, name)
            if fd is not None:
                os.close(fd)
                setattr(self, name, None)
        self.manager.release_runner_lock()

    # -- one pass -----------------------------------------------------------------------------

    def poll_once(self) -> int:
        """One pass. Returns the number of files turned into items. Reads nothing while a
        kill is engaged (checked before every file, M4) or the queue is full."""
        mgr = self.manager
        assert self._dir_fd is not None, "start() first"
        if mgr.kill_engaged():
            return 0
        limit = min(mgr.config.max_queue, mgr.config.max_queue_per_channel)
        if mgr.store.count("PENDING", "QUEUED") >= limit:
            self._enter_backpressure()
            return 0
        try:
            rearmed_ns = mgr.rearmed_at_ns()
        except Exception:
            return 0  # an unreadable kill record: read nothing (fail closed)
        names = self._scan()
        current: dict[str, Key] = {}
        done = 0
        candidates = 0
        held: list[str] = []
        at_cap: dict[str, bool] = {}  # claimed sender -> still at its cap, for this pass (N3)
        complete = True
        for name in names:
            if mgr.kill_engaged():  # a kill that lands mid-pass stops the pass (M4)
                complete = False
                break
            try:
                st = os.lstat(name, dir_fd=self._dir_fd)
            except OSError:
                continue
            key: Key = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
            current[name] = key
            taken = mgr.store.seen_row(key)
            if taken is not None:
                if taken:  # a crash left a processed file behind: finish the rename
                    self._move_processed(name, taken)
                continue  # (a rejected file stays in the inbox, L-G7; it does not count below)
            if rearmed_ns is not None and min(st.st_mtime_ns, st.st_ctime_ns) <= rearmed_ns:
                held.append(name)  # older than the rearm: a human must re-drop it (L-G35, N4)
                continue
            sender = self._capped.get(key)
            if sender is not None:
                if sender not in at_cap:
                    at_cap[sender] = mgr.sender_at_cap(sender)
                if at_cap[sender]:
                    continue  # its sender is still at its cap: not read, left for later (N3)
                del self._capped[key]
            candidates += 1
            if candidates > self.max_files_per_poll:
                complete = False
                break
            if self._prev.get(name) != key:
                continue  # not stable across two polls (half-written files wait)
            verdict = self._classify(st)
            if verdict is not None:
                self._reject(verdict, key)
                continue
            outcome = self._submit_file(name, key)
            if outcome == "full":
                self._enter_backpressure()
                complete = False
                break
            if outcome == "sender_full":
                at_cap[self._capped[key]] = True
            elif outcome == "ok":
                done += 1
                self._backpressure = False
        self._prev = current
        self._flush_rejections()
        if complete or len(self._fails) + len(self._capped) > MAX_SCAN_ENTRIES:
            # Forget files that are gone or changed (a full pass saw every file): bounded.
            live = set(current.values()) if complete else set()
            self._fails = {k: v for k, v in self._fails.items() if k in live}
            self._capped = {k: v for k, v in self._capped.items() if k in live}
        if held != self.held:
            self.held = held
            if held:
                mgr.store.add_note("held_after_rearm", f"{len(held)} file(s) older than the rearm")
                mgr.system_event(EventType.MANAGER_REJECTED,
                                 f"manager: {len(held)} inbox file(s) held after the rearm",
                                 ManagerRejectedData, code="held_after_rearm", count=len(held))
        return done

    def _reject(self, code: str, key: Key) -> None:
        self.manager.store.add_rejection(code, key)
        self._rejected[code] = self._rejected.get(code, 0) + 1

    def _flush_rejections(self) -> None:
        """One `manager.rejected` system event per code and pass, with the count (M9)."""
        counts, self._rejected = self._rejected, {}
        for code, count in sorted(counts.items()):
            self.manager.system_event(EventType.MANAGER_REJECTED,
                                      f"manager: {count} inbox file(s) rejected ({code})",
                                      ManagerRejectedData, code=code, count=count)

    def _scan(self) -> list[str]:
        names: list[str] = []
        assert self._dir_fd is not None
        fd = os.dup(self._dir_fd)
        try:
            with os.scandir(fd) as it:
                for entry in it:
                    if entry.name == PROCESSED_DIR:
                        continue
                    names.append(entry.name)
                    if len(names) >= MAX_SCAN_ENTRIES:
                        break
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
        names.sort()
        return names

    def _classify(self, st: os.stat_result) -> str | None:
        """A verdict that cannot change by waiting, or None."""
        if not stat.S_ISREG(st.st_mode):
            return "not_regular"
        if st.st_nlink != 1:
            return "hard_link"
        if st.st_size > self.max_file_bytes:
            return "oversize"
        return None

    def _enter_backpressure(self) -> None:
        if not self._backpressure:
            self._backpressure = True
            mgr = self.manager
            mgr.store.add_note("backpressure", "inbox reads paused: queue full")
            mgr.system_event(EventType.MANAGER_BACKPRESSURE,
                             "manager: inbox reads paused, the queue is full",
                             ManagerBackpressureData,
                             queue_depth=mgr.store.count("PENDING", "QUEUED"),
                             max_queue=min(mgr.config.max_queue, mgr.config.max_queue_per_channel))

    def _submit_file(self, name: str, key: Key) -> str:
        """"ok" | "full" | "sender_full" | "skip". The file is opened once; `ingest` gets the
        bytes read from that descriptor."""
        mgr = self.manager
        try:
            data = self._read_checked(name, key)
            self.reads += 1
            item = self.ingest(data, name)
            result = mgr.submit(item, self.profile, self.trigger, seen_key=key)
        except _Permanent as exc:
            self._fails.pop(key, None)
            self._reject(exc.code, key)
            return "skip"
        except Exception:  # transient, or a poison file: bounded retries, then a rejection
            return self._failed(key, "ingest_failed")
        if result.status is SubmitStatus.ERROR:
            # `create_run` failed; a configuration error repeats on every try. The same bounded
            # retries, then ONE rejection: the file is not re-read on every poll (N2).
            return self._failed(key, "create_run_failed")
        self._fails.pop(key, None)
        if result.status is SubmitStatus.REFUSED_FULL:
            if result.refused_by == "sender" and item.claimed_sender is not None:
                self._capped[key] = item.claimed_sender  # not backpressure (N3)
                return "sender_full"
            return "full"
        if result.status is SubmitStatus.REFUSED_KILL:
            return "skip"  # nothing recorded: the file is read again later
        self._move_processed(name, result.item_id)
        return "ok"

    def _failed(self, key: Key, code: str) -> str:
        """Count one failed attempt; at `MAX_TRANSIENT_RETRIES` write one rejection."""
        count = self._fails.get(key, 0) + 1
        if count >= MAX_TRANSIENT_RETRIES:
            self._fails.pop(key, None)
            self._reject(code, key)
        else:
            self._fails[key] = count
        return "skip"

    def _read_checked(self, name: str, key: Key) -> bytes:
        """Open without following a link or blocking, check this very descriptor, and read at
        most the cap from it."""
        assert self._dir_fd is not None
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        try:
            fd = os.open(name, flags, dir_fd=self._dir_fd)
        except OSError as exc:
            raise _Transient from exc
        try:
            st = os.fstat(fd)
            verdict = self._classify(st)
            if verdict is not None:
                raise _Permanent(verdict)
            if (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns) != key:
                raise _Transient  # changed or renamed since the stable poll
            chunks: list[bytes] = []
            total = 0
            while total <= self.max_file_bytes:
                chunk = os.read(fd, min(65536, self.max_file_bytes + 1 - total))
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
            data = b"".join(chunks)
            if len(data) != st.st_size:
                raise _Transient
            return data
        except OSError as exc:
            raise _Transient from exc
        finally:
            os.close(fd)

    def _move_processed(self, name: str, item_id: str | None = None) -> None:
        """Rename into `processed/` (through its descriptor) under a name that is not derived
        from the input."""
        if self._processed_fd is None or self._dir_fd is None:
            return
        try:
            os.rename(name, item_id or new_ulid(), src_dir_fd=self._dir_fd,
                      dst_dir_fd=self._processed_fd)
        except OSError:
            pass  # the seen table still prevents a second read


class Dispatcher:
    """Admits and runs items until stopped. Threads are daemons and are joined by `stop`; the
    loop checks the gates through `admit_next`, so nothing is admitted during a kill."""

    def __init__(self, manager: RunManager, *, poll_s: float = 0.5,
                 watcher: Watcher | None = None) -> None:
        self.manager = manager
        self.poll_s = poll_s
        self.watcher = watcher
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._main = threading.Thread(target=self._loop, name="manager-dispatch", daemon=True)

    def start(self) -> None:
        """Start admitting. Startup recovery is NOT done here any more (P4-INT D; 16 L-I10,
        L-I39): the runner start (`serve --inbox`) runs the one startup sequence,
        `killswitch.reconciler.run_startup` under the data directory's runner lock, before it
        starts the dispatcher. The manager's periodic dead-owner sweep still runs during
        admission (`admit_next`)."""
        self.manager.acquire_runner_lock()  # first: a second watcher refuses before anything
        try:
            if self.watcher is not None:
                self.watcher.start()
        except BaseException:
            self.manager.release_runner_lock()
            raise
        self._main.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._main.join(timeout)
        for thread in list(self._threads):
            thread.join(timeout)
        if self.watcher is not None:
            self.watcher.close()
        self.manager.release_runner_lock()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                if self.watcher is not None:
                    self.watcher.poll_once()
                self._threads = [t for t in self._threads if t.is_alive()]
                while not self._stop.is_set():
                    adm = self.manager.admit_next()
                    if adm is None:
                        break
                    thread = threading.Thread(target=self.manager.run_admitted, args=(adm,),
                                              name="manager-run", daemon=True)
                    self._threads.append(thread)
                    thread.start()
            except Exception as exc:  # the loop must survive one bad pass
                try:
                    self.manager.store.add_note("loop_error", type(exc).__name__)
                except Exception:
                    pass
                self.manager.system_event(EventType.MANAGER_SKIPPED,
                                          "manager: one dispatcher pass failed",
                                          ManagerSkippedData, reason="loop_error")
            self._stop.wait(self.poll_s)
