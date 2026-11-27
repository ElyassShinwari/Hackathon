# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Kill registration for parse children (P2-16b; 15 L-G6, L-G27).

04 §7 step 4: "a global kill also kills intake parser children and refuses new triggers".

- A parse child (P3-01) starts in its own process group, with `KILLABLE_POPEN_KWARGS`
  (`start_new_session=True`). It registers here while it runs, for example with
  `with parse_children().track(process, "pdf parser"):`.
- The kill path closes the registry at step 1. That is no I/O: a later registration is
  refused, and its group is killed at once.
- At step 4 the kill path sends SIGKILL to every registered group, before the container sweep.
- The child keeps its own CPU limit and alarm as a backstop (L-G6).

Only registered children of this process are signalled, never this process's own group. A
child that has exited and been reaped is never signalled, because its PID may have been reused
(the bpo-38630 rule of `Popen.send_signal`). One window remains: the owner reaps the child
between that check and the signal. To close it, the owner leaves the `track` block before it
waits for the child.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import threading
from collections.abc import Iterator
from types import MappingProxyType
from typing import Any, Final

from sentinel.killswitch.stop_request import KillEngaged

#: How a parse child must be started so that the kill path can stop it and its descendants.
KILLABLE_POPEN_KWARGS: Final = MappingProxyType({"start_new_session": True})

_LABEL_MAX = 80


def _label(text: str) -> str:
    cleaned = "".join("?" if (ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F) else ch for ch in text)
    return cleaned[:_LABEL_MAX] or "parse child"


def _kill_group(process: subprocess.Popen[Any]) -> bool:
    """SIGKILL the child's process group unless the child is already reaped. True if sent."""
    if process.poll() is not None:
        return False
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        return False
    return True


class ProcessGroupRegistry:
    """Process groups the kill path stops (L-G6). Thread-safe; it never blocks on I/O."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._children: dict[int, tuple[subprocess.Popen[Any], str]] = {}
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def register(self, process: subprocess.Popen[Any], label: str) -> None:
        """Register a running child that leads its own process group. Raises ValueError for a
        child that does not (it could not be stopped safely), and KillEngaged once the kill has
        begun; in that case its group is killed first (fail closed)."""
        if process.poll() is not None:
            raise ValueError("the parse child has already exited")
        try:
            pgid = os.getpgid(process.pid)
        except ProcessLookupError:
            raise ValueError("the parse child has already exited") from None
        if pgid != process.pid or pgid == os.getpgrp():
            raise ValueError(
                "a parse child must lead its own process group (KILLABLE_POPEN_KWARGS)"
            )
        with self._lock:
            closed = self._closed
            if not closed:
                self._children[process.pid] = (process, _label(label))
        if closed:
            _kill_group(process)
            raise KillEngaged("the kill switch is engaged; the parse child was stopped")

    def unregister(self, process: subprocess.Popen[Any]) -> None:
        with self._lock:
            self._children.pop(process.pid, None)

    @contextlib.contextmanager
    def track(self, process: subprocess.Popen[Any], label: str) -> Iterator[None]:
        """Registered for the block; leave it before reaping the child (see module notes)."""
        self.register(process, label)
        try:
            yield
        finally:
            self.unregister(process)

    def close(self) -> None:
        """Kill-path step 1: refuse every later registration. No I/O."""
        with self._lock:
            self._closed = True

    def kill_all(self) -> tuple[str, ...]:
        """Kill-path step 4: SIGKILL every registered group. Returns what was signalled."""
        with self._lock:
            self._closed = True
            children = list(self._children.values())
        return tuple(
            f"{label} (process group {process.pid})"
            for process, label in children
            if _kill_group(process)
        )


_PROCESS_REGISTRY = ProcessGroupRegistry()


def parse_children() -> ProcessGroupRegistry:
    """The process-wide registry that `arm()` hands to the kill path. P3-01 registers here; it
    works before `arm()` too (`ingest` parses before it arms, 14 L140)."""
    return _PROCESS_REGISTRY
