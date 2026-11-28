# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The inbox watcher and the dispatcher loop (P3-03; 15 L-G3, L-G4, L-G7, L-G22, L-G28).

The watcher polls one inbox folder (one inbox per repo ID, L-G28), never follows a link, never
reads a file twice, and reads nothing while a kill is engaged or the queue is full. File
checks here are the minimum (regular, not linked, within the size cap, same file after open);
the P3-01 hardened opener replaces `_safe_read` when it lands. Every directory operation uses a
directory descriptor opened on the inbox, so no name can reach outside it.
"""

from __future__ import annotations

import fcntl
import os
import stat
import threading
from collections.abc import Callable
from pathlib import Path

from sentinel.domain.seams import Trigger
from sentinel.domain.workitem import WorkItem
from sentinel.orchestrator.manager.core import RunManager, SubmitStatus

PROCESSED_DIR = "processed"
LOCK_NAME = "manager.lock"

#: ingest(path) -> WorkItem. Closes over the inbox's repo_id, the channel rule and the settings.
IngestFn = Callable[[Path], WorkItem]


class AlreadyRunning(RuntimeError):
    """A second watcher was started on one data directory."""


class InstanceLock:
    """One watcher per data directory: an exclusive `flock`, released by the kernel when the
    process dies, so a crash never leaves a stale lock."""

    def __init__(self, data_dir: Path) -> None:
        self._path = Path(data_dir) / LOCK_NAME
        self._fd: int | None = None

    def acquire(self) -> None:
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
        self._lock = InstanceLock(manager.store.data_dir)
        self._prev: dict[str, tuple[int, int, int, int]] = {}
        self._backpressure = False
        self.reads = 0  # files whose content was opened (tests: zero under a kill)

    def start(self) -> None:
        self._lock.acquire()
        self.inbox.mkdir(mode=0o700, parents=True, exist_ok=True)
        (self.inbox / PROCESSED_DIR).mkdir(mode=0o700, exist_ok=True)

    def close(self) -> None:
        self._lock.release()

    def poll_once(self) -> int:
        """One pass. Returns the number of items submitted. Reads nothing while a kill is
        engaged (L-G22) or the queue is full (backpressure, one note per episode)."""
        mgr = self.manager
        if mgr._kill_refusal():
            return 0
        if mgr.store.count("PENDING", "QUEUED") >= mgr.config.max_queue:
            if not self._backpressure:
                self._backpressure = True
                mgr.store.add_note("backpressure", "inbox reads paused: queue full")
            return 0
        self._backpressure = False
        done = 0
        dir_fd = os.open(self.inbox, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            names = []
            with os.scandir(dir_fd) as it:
                for entry in it:
                    if entry.name == PROCESSED_DIR:
                        continue
                    names.append(entry.name)
                    if len(names) >= self.max_files_per_poll:
                        break
            names.sort()
            current: dict[str, tuple[int, int, int, int]] = {}
            for name in names:
                try:
                    st = os.lstat(name, dir_fd=dir_fd)
                except OSError:
                    continue
                key = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
                current[name] = key
                taken = mgr.store.seen_row(key)
                if taken is not None:
                    if taken:  # a crash left a processed file behind: finish the rename
                        self._move_processed(dir_fd, name, key, taken)
                    continue  # (a rejected file stays in the inbox, L-G7)
                if self._prev.get(name) != key:
                    continue  # not stable across two polls (half-written files wait)
                if not stat.S_ISREG(st.st_mode):
                    mgr.store.add_rejection("not_regular", key)
                    continue
                if st.st_nlink != 1:
                    mgr.store.add_rejection("hard_link", key)
                    continue
                if st.st_size > self.max_file_bytes:
                    mgr.store.add_rejection("oversize", key)
                    continue
                if self._submit_file(dir_fd, name, key):
                    done += 1
                if mgr.store.count("PENDING", "QUEUED") >= mgr.config.max_queue:
                    break
            self._prev = current
        finally:
            os.close(dir_fd)
        return done

    def _submit_file(self, dir_fd: int, name: str, key: tuple[int, int, int, int]) -> bool:
        mgr = self.manager
        if not self._safe_read(dir_fd, name, key):
            mgr.store.add_rejection("changed_or_unreadable", key)
            return False
        self.reads += 1
        try:
            item = self.ingest(self.inbox / name)
        except Exception:
            mgr.store.add_rejection("ingest_failed", key)
            return False
        result = mgr.submit(item, self.profile, self.trigger, seen_key=key)
        if result.status is SubmitStatus.REFUSED_KILL:
            return False  # nothing recorded: the file is read again after a rearm
        if result.status is SubmitStatus.REFUSED_FULL:
            return False
        self._move_processed(dir_fd, name, key, result.item_id)
        return result.status is not SubmitStatus.ERROR

    def _safe_read(self, dir_fd: int, name: str, key: tuple[int, int, int, int]) -> bool:
        """Open without following a link or blocking, check it is still the same regular file,
        and read at most the cap (the content itself is parsed by `ingest`)."""
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        try:
            fd = os.open(name, flags, dir_fd=dir_fd)
        except OSError:
            return False
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                return False
            if (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns) != key:
                return False
            os.read(fd, self.max_file_bytes + 1)
        except OSError:
            return False
        finally:
            os.close(fd)
        return True

    def _move_processed(self, dir_fd: int, name: str, key: tuple[int, int, int, int],
                        item_id: str | None = None) -> None:
        """Rename into `processed/` under a name that is not derived from the input."""
        from sentinel.domain.common import new_ulid

        target = f"{PROCESSED_DIR}/{item_id or new_ulid()}"
        try:
            os.rename(name, target, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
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
        self.manager.startup()
        if self.watcher is not None:
            self.watcher.start()
        self._main.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._main.join(timeout)
        for thread in list(self._threads):
            thread.join(timeout)
        if self.watcher is not None:
            self.watcher.close()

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
            self._stop.wait(self.poll_s)
