# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Reading the end of a JSONL trace, and the cross-process lock around a trace.

The lock is an OS advisory lock (`flock`) on a sibling `.lock` file, taken together with an
in-process lock, for the whole read-head-and-append step (P2-03 brief item 4). The wait is
bounded: a timeout is a reported failed write, never an unbounded block (16 L-J22).
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import os
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

_BLOCK = 64 * 1024
_POLL_S = 0.0005


class LockTimeout(Exception):
    """The trace lock was not obtained within the bound."""


_registry_lock = threading.Lock()
_thread_locks: dict[str, threading.Lock] = {}


def _thread_lock(key: str) -> threading.Lock:
    with _registry_lock:
        lock = _thread_locks.get(key)
        if lock is None:
            lock = _thread_locks[key] = threading.Lock()
        return lock


@contextlib.contextmanager
def trace_lock(lock_path: Path, timeout_s: float) -> Iterator[None]:
    """Hold the in-process and the OS lock for `lock_path`, waiting at most `timeout_s`."""
    deadline = time.monotonic() + timeout_s
    local = _thread_lock(str(lock_path))
    if not local.acquire(timeout=max(0.0, timeout_s)):
        raise LockTimeout("in-process trace lock")
    try:
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
        try:
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EAGAIN, errno.EACCES):
                        raise
                    if time.monotonic() >= deadline:
                        raise LockTimeout("trace file lock") from None
                    time.sleep(_POLL_S)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
    finally:
        local.release()


@dataclass(frozen=True)
class TailInfo:
    """What the end of a trace file looks like.

    `last_line` is the last newline-terminated line (without its newline) and `last_offset` its
    byte offset; both are None when the file holds no complete line. `torn_bytes` counts the
    bytes after the last newline: a partial line that was never acknowledged (14 L83).
    """

    size: int
    last_line: bytes | None
    last_offset: int
    torn_bytes: int


def scan_tail(path: Path) -> TailInfo:
    """Read only the end of the file; cost is the length of the last line, not the trace."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
    except FileNotFoundError:
        return TailInfo(0, None, 0, 0)
    try:
        size = os.fstat(fd).st_size
        need = _BLOCK
        while True:
            start = max(0, size - need)
            buf = os.pread(fd, size - start, start)
            nl = buf.rfind(b"\n")
            if nl == -1:
                if start > 0:
                    need *= 2
                    continue
                return TailInfo(size, None, 0, len(buf))
            torn = len(buf) - (nl + 1)
            rest = buf[:nl]
            prev = rest.rfind(b"\n")
            if prev == -1 and start > 0:
                need *= 2
                continue
            return TailInfo(size, rest[prev + 1 :], start + prev + 1, torn)
    finally:
        os.close(fd)


def count_newlines(path: Path, upto: int) -> int:
    """Number of newline bytes in the first `upto` bytes (for a torn line's line number)."""
    total = 0
    with open(path, "rb") as handle:
        remaining = upto
        while remaining > 0:
            chunk = handle.read(min(_BLOCK, remaining))
            if not chunk:
                break
            total += chunk.count(b"\n")
            remaining -= len(chunk)
    return total
