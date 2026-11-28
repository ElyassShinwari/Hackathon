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
import itertools
import os
import signal
import subprocess
import threading
import weakref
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
    """The call a host subprocess or request belongs to: one gated action of a run, a forge call
    with the run's token, or a thread outside both. `killed` is set by the kill path when it
    stopped something of this scope; from then on the scope starts nothing (the outcome of the
    call is unknown, D12).

    With a `token` (the run's CancellationToken), cancelling it kills the scope's processes and
    aborts its requests at once, on the cancelling thread: that is kill step 1 of a run kill and
    of a global kill (RT-OPS-01). The callback only signals (`killpg`, a transport close)."""

    __slots__ = ("__weakref__", "_armed", "killed", "run_id", "stopped", "token")

    def __init__(
        self,
        run_id: str | None,
        stopped: Callable[[], bool] | None = None,
        token: Any = None,
    ) -> None:
        self.run_id = run_id
        self.stopped = stopped
        self.token = token
        self.killed = False
        self._armed = False

    def refusal(self) -> str | None:
        """Why nothing new may start in this scope; None if it may. Never blocks."""
        if self.killed:
            return "a kill stopped a host process of this call"
        try:
            if self.token is not None and self.token.is_cancelled():
                return "the run is cancelled"
            if self.stopped is not None and self.stopped():
                return "the kill switch is engaged for this run"
        except Exception:
            return "the kill state cannot be read"
        return None


_SCOPE: contextvars.ContextVar[HostCallScope | None] = contextvars.ContextVar(
    "sentinel_host_call_scope", default=None
)
_THREAD_SCOPE = threading.local()


def current_host_scope() -> HostCallScope:
    """The innermost scope set for this call (gate or forge), else this thread's own scope."""
    scope = _SCOPE.get()
    if scope is not None:
        return scope
    scope = getattr(_THREAD_SCOPE, "scope", None)
    if scope is None:
        scope = HostCallScope(None)
        _THREAD_SCOPE.scope = scope
    return scope


@contextlib.contextmanager
def host_call_scope(
    run_id: str | None, stopped: Callable[[], bool], token: Any = None
) -> Iterator[HostCallScope]:
    """Set by the ToolGate around the execute of one action (after its step-7 re-check), and by
    the forges around a side effect, so the host processes and requests of that call carry its
    run, its stop test and its token."""
    scope = HostCallScope(run_id, stopped, token)
    var_token = _SCOPE.set(scope)
    try:
        yield scope
    finally:
        _SCOPE.reset(var_token)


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


class _Entry:
    __slots__ = ("abort", "label", "scope")

    def __init__(self, abort: Callable[[], bool], label: str, scope: HostCallScope) -> None:
        self.abort = abort
        self.label = label
        self.scope = scope


class HostProcessRegistry:
    """Host subprocesses (git) and outbound requests (the GitHub API) in flight (P4-10a;
    RT-OPS-01..03). Thread-safe; the lock covers dictionary work only, never a signal or I/O."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        self._live: dict[int, _Entry] = {}

    # --- registration ----------------------------------------------------------------------

    def _add(self, entry: _Entry) -> int:
        key = next(self._ids)
        with self._lock:
            self._live[key] = entry
        scope = entry.scope
        if scope.token is not None and not scope._armed:
            scope._armed = True
            ref = weakref.ref(scope)

            def on_cancel() -> None:  # kill step 1 (run's token): only signals
                target = ref()
                if target is not None:
                    self._kill_where(lambda e: e.scope is target)

            # Outside the lock: an already-cancelled token runs the callback at once.
            scope.token.add_callback(on_cancel)
        return key

    def register(self, process: subprocess.Popen[Any], label: str, scope: HostCallScope) -> int:
        """Register a started process that leads its own process group. If the scope is
        stopped by then, or the process does not lead its own group, it is killed at once and
        KillEngaged (stopped) or ValueError (not killable as a group) is raised. Returns the
        key for `unregister`."""
        try:
            leads = os.getpgid(process.pid) == process.pid != os.getpgrp()
        except ProcessLookupError:
            leads = True  # already gone: nothing is left to signal
        if not leads:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                process.kill()
            raise ValueError("a host process must lead its own process group")
        key = self._add(_Entry(lambda: _kill_host_group(process), _label(label), scope))
        # Registered first, then tested: a kill either sees this process at its sweep (or its
        # token callback) or has already stopped the scope (step 1 precedes step 4).
        reason = scope.refusal()
        if reason is not None:
            self.unregister(key)
            _kill_host_group(process)
            raise KillEngaged(f"the host process was stopped: {reason}")
        return key

    def register_abort(self, abort: Callable[[], object], label: str, scope: HostCallScope) -> int:
        """Register an outbound request in flight with the function that aborts it (for example
        closing its HTTP client). Raises KillEngaged, after aborting, when the scope is already
        stopped. Returns the key for `unregister`."""

        def run() -> str | bool:
            said = abort()
            return said if isinstance(said, str) and said else True

        key = self._add(_Entry(run, _label(label), scope))
        reason = scope.refusal()
        if reason is not None:
            self.unregister(key)
            with contextlib.suppress(Exception):
                abort()
            raise KillEngaged(f"the request was stopped: {reason}")
        return key

    def unregister(self, key: int) -> None:
        with self._lock:
            self._live.pop(key, None)

    # --- the kill path -------------------------------------------------------------------

    def _kill_where(self, keep: Callable[[_Entry], bool]) -> tuple[str, ...]:
        with self._lock:
            entries = [(key, e) for key, e in self._live.items() if keep(e)]
            for _key, entry in entries:
                entry.scope.killed = True  # before the signal: the owner reads it after its wait
        stopped = []
        for key, entry in entries:
            try:
                said = entry.abort()
            except Exception:
                stopped.append(f"{entry.label} (#{key}): abort raised; NOT confirmed")
                continue
            if isinstance(said, str):
                stopped.append(f"{entry.label} (#{key}): {said}")
            elif said:
                stopped.append(f"{entry.label} (#{key}): process group killed")
        return tuple(stopped)

    def kill_all(self) -> tuple[str, ...]:
        """Global kill, step 4: SIGKILL every registered group and abort every registered
        request. Returns what was stopped."""
        return self._kill_where(lambda _e: True)

    def kill_run(self, run_id: str) -> tuple[str, ...]:
        """Run kill, step 4: the processes and requests started by that run's calls."""
        return self._kill_where(lambda e: e.scope.run_id == run_id)

    def live(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(f"{e.label} (#{key})" for key, e in self._live.items())


_HOST_REGISTRY = HostProcessRegistry()


def host_processes() -> HostProcessRegistry:
    """The process-wide registry of host subprocesses and outbound requests in flight
    (`sentinel.hostgit` and the GitHub API client register here)."""
    return _HOST_REGISTRY
