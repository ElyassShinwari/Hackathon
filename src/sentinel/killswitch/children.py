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

Host subprocesses (P4-10a; matrix F1, K15; 16 L-K14 KILL-5). `sentinel.hostgit` registers
every git process it starts (each in its own session, so its own process group) in a second,
process-wide registry, `host_processes()`, tagged with the call that started it:

- inside the ToolGate's execute of one action, `host_call_scope(run_id, stopped)` (set by the
  gate) names the run and its stop test (the kill flag or the run's token);
- outside the gate (startup, CLI reads, a test calling a forge directly), the thread's own scope.

The kill path kills every registered group at step 4 of a global kill, and the run's groups at
step 4 of a run kill. A killed process marks its scope: the call then starts no further git
process (a forge's "did the push land?" read after a killed push is refused, so the push stays
IN_DOUBT, D12). A scope whose stop test is true refuses a new process before it starts, and a
process that registers after the kill's sweep is killed at once (fail closed, KS-I1). Unlike the
parse-child registry, this one is never closed for good: a new process of a scope that was not
stopped still starts, so one test's kill cannot refuse another's git calls.
"""

from __future__ import annotations

import contextlib
import contextvars
import os
import signal
import subprocess
import threading
from collections.abc import Callable, Iterator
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


# --- Host subprocesses (P4-10a; K15) -------------------------------------------------------------


class HostCallScope:
    """The call a host subprocess belongs to: one gated action of a run, or a thread outside the
    gate. `killed` is set by the kill path when it killed a process of this scope; from then on
    the scope starts no process (the outcome of the call is unknown, D12)."""

    __slots__ = ("killed", "run_id", "stopped")

    def __init__(self, run_id: str | None, stopped: Callable[[], bool] | None = None) -> None:
        self.run_id = run_id
        self.stopped = stopped
        self.killed = False

    def refusal(self) -> str | None:
        """Why no new process may start in this scope; None if it may. Never blocks."""
        if self.killed:
            return "a kill stopped a host process of this call"
        if self.stopped is not None:
            try:
                if self.stopped():
                    return "the kill switch is engaged for this run"
            except Exception:
                return "the kill state cannot be read"
        return None


_SCOPE: contextvars.ContextVar[HostCallScope | None] = contextvars.ContextVar(
    "sentinel_host_call_scope", default=None
)
_THREAD_SCOPE = threading.local()


def current_host_scope() -> HostCallScope:
    """The gate's scope of the action being executed, else this thread's own scope."""
    scope = _SCOPE.get()
    if scope is not None:
        return scope
    scope = getattr(_THREAD_SCOPE, "scope", None)
    if scope is None:
        scope = HostCallScope(None)
        _THREAD_SCOPE.scope = scope
    return scope


@contextlib.contextmanager
def host_call_scope(run_id: str, stopped: Callable[[], bool]) -> Iterator[HostCallScope]:
    """Set by the ToolGate around the execute of one action (after its step-7 re-check), so the
    host processes the action starts carry its run and its stop test."""
    scope = HostCallScope(run_id, stopped)
    token = _SCOPE.set(scope)
    try:
        yield scope
    finally:
        _SCOPE.reset(token)


def _kill_host_group(process: subprocess.Popen[Any]) -> bool:
    """SIGKILL the group while its leader is not reaped (the owner reaps it; the group ID cannot
    belong to another process before that). True if sent."""
    if process.returncode is not None:
        return False
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        return False
    return True


class HostProcessRegistry:
    """Host subprocesses in flight (git, P4-10a). Thread-safe; no I/O under the lock."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._live: dict[int, tuple[subprocess.Popen[Any], str, HostCallScope]] = {}

    def register(self, process: subprocess.Popen[Any], label: str, scope: HostCallScope) -> None:
        """Register a started process that leads its own process group. If the scope is
        stopped by then, or the process does not lead its own group, it is killed at once and
        KillEngaged (stopped) or ValueError (not killable as a group) is raised."""
        try:
            leads = os.getpgid(process.pid) == process.pid != os.getpgrp()
        except ProcessLookupError:
            leads = True  # already gone: nothing is left to signal
        if not leads:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                process.kill()
            raise ValueError("a host process must lead its own process group")
        with self._lock:
            self._live[process.pid] = (process, _label(label), scope)
        # Registered first, then tested: a kill either sees this process at its sweep or has
        # already stopped the scope (step 1 precedes step 4), so nothing slips between them.
        reason = scope.refusal()
        if reason is not None:
            self.unregister(process)
            _kill_host_group(process)
            raise KillEngaged(f"the host process was stopped: {reason}")

    def unregister(self, process: subprocess.Popen[Any]) -> None:
        with self._lock:
            entry = self._live.get(process.pid)
            if entry is not None and entry[0] is process:
                del self._live[process.pid]

    def _kill(self, run_id: str | None, every: bool) -> tuple[str, ...]:
        with self._lock:
            entries = [
                e for e in self._live.values() if every or (run_id and e[2].run_id == run_id)
            ]
            for _process, _lbl, scope in entries:
                scope.killed = True  # before the signal: the owner reads it after its wait
        return tuple(
            f"{lbl} (process group {process.pid})"
            for process, lbl, _scope in entries
            if _kill_host_group(process)
        )

    def kill_all(self) -> tuple[str, ...]:
        """Global kill, step 4: SIGKILL every registered group. Returns what was signalled."""
        return self._kill(None, True)

    def kill_run(self, run_id: str) -> tuple[str, ...]:
        """Run kill, step 4: SIGKILL the groups started by that run's gated actions."""
        return self._kill(run_id, False)

    def live(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(f"{lbl} (process group {pid})" for pid, (_p, lbl, _s) in self._live.items())


_HOST_REGISTRY = HostProcessRegistry()


def host_processes() -> HostProcessRegistry:
    """The process-wide host-subprocess registry (`sentinel.hostgit` registers here)."""
    return _HOST_REGISTRY
