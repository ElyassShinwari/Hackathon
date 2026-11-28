# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The runner lock: one runner per data directory (P4-02; 16 L-I11, L-I52; 15 L-G5; K12).

- An exclusive POSIX record lock (`fcntl.lockf`) on `.sentinel/runner.lock`, opened with
  `O_CLOEXEC`. Record locks belong to the process: a child, forked or exec'd, never holds it,
  and the operating system releases it when the process dies, even by `kill -9` (K12).
- A second runner on the same data directory gets `RunnerLocked` with a clear message; runners
  on other data directories are not affected (15 L-G5).
- One record-lock caveat is handled here: closing *any* descriptor of the file releases the
  process's lock, so this process never opens the lock file again while it holds it
  (`runner_alive` answers from the in-process table first).
- The lock file holds the holder's PID, for the message only; it is never trusted.
"""

from __future__ import annotations

import errno
import fcntl
import os
import threading
from pathlib import Path
from typing import Final

RUNNER_LOCK_NAME: Final = "runner.lock"

_HELD: dict[str, RunnerLock] = {}
_HELD_LOCK = threading.Lock()


class RunnerLocked(RuntimeError):
    """Another runner holds this data directory (L-I11): this one refuses to start."""


def runner_lock_path(data_dir: Path) -> Path:
    return Path(data_dir) / RUNNER_LOCK_NAME


def _key(path: Path) -> str:
    return os.path.realpath(path)


class RunnerLock:
    """A held runner lock. `release()` is idempotent; process death releases it too."""

    def __init__(self, path: Path, fd: int, key: str) -> None:
        self.path = path
        self._fd: int | None = fd
        self._key = key

    @property
    def held(self) -> bool:
        return self._fd is not None

    def release(self) -> None:
        with _HELD_LOCK:
            fd, self._fd = self._fd, None
            if _HELD.get(self._key) is self:
                del _HELD[self._key]
        if fd is not None:
            try:
                fcntl.lockf(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    def __enter__(self) -> RunnerLock:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()


def acquire_runner_lock(data_dir: Path) -> RunnerLock:
    """Take the data directory's runner lock, or raise RunnerLocked. Never waits."""
    path = runner_lock_path(data_dir)
    key = _key(path)
    with _HELD_LOCK:
        if key in _HELD:
            raise RunnerLocked(
                f"this process already runs on this data directory ({path.parent}); "
                "one runner per data directory (L-I11)"
            )
        Path(data_dir).mkdir(mode=0o700, parents=True, exist_ok=True)
        flags = os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(path, flags, 0o600)
        except OSError as exc:
            raise RunnerLocked(f"the runner lock cannot be opened ({exc.strerror})") from None
        try:
            fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            holder = _holder(fd)
            os.close(fd)
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                raise RunnerLocked(
                    f"another SENTINEL runner{holder} holds this data directory "
                    f"({path.parent}): one runner per data directory (L-I11). Stop it, or "
                    "use another data directory."
                ) from None
            raise RunnerLocked(f"the runner lock cannot be taken ({exc.strerror})") from None
        try:
            os.ftruncate(fd, 0)
            os.write(fd, f"{os.getpid()}\n".encode("ascii"))
        except OSError:
            pass  # the PID is informational only
        lock = RunnerLock(path, fd, key)
        _HELD[key] = lock
        return lock


def _holder(fd: int) -> str:
    try:
        raw = os.pread(fd, 32, 0).decode("ascii", "replace").strip()
    except OSError:
        return ""
    return f" (PID {raw})" if raw.isdigit() else ""


def runner_alive(data_dir: Path) -> bool:
    """True when a runner holds the data directory's lock, this process or another. The probe
    takes the lock for an instant when it is free, so a runner starting in that instant
    refuses with RunnerLocked and can simply be started again (stated, not hidden)."""
    path = runner_lock_path(data_dir)
    with _HELD_LOCK:
        if _key(path) in _HELD:
            return True
        try:
            fd = os.open(path, os.O_RDWR | os.O_CLOEXEC | getattr(os, "O_NOFOLLOW", 0))
        except FileNotFoundError:
            return False
        try:
            try:
                fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                if exc.errno in (errno.EACCES, errno.EAGAIN):
                    return True
                raise
            fcntl.lockf(fd, fcntl.LOCK_UN)
            return False
        finally:
            os.close(fd)
