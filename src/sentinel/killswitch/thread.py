# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The kill thread: STOP-file watcher, persisted-flag watcher, signal channels, `arm()` (P2-16).

Sources: 04 §7 (channels, kill thread, "why this order"); 03 §3.2; 13 §2 L5, L29, L30, L58;
14 L80, L139, L140; REG T-07, T-23.

- A dedicated thread with its own timer, independent of the asyncio loop. It polls the STOP
  file every `STOP_FILE_POLL_S` (100 ms; the 04 §7 bound is <= 250 ms). The standard library
  has no inotify and 03 §13 lists no package for it, so polling is the path without a new
  dependency (13 §2 L5). The value is fixed in code, not configurable.
- A second small thread polls the persisted global kill record (`stop` from another process
  sets it, 13 §2 L29), so a slow SQLite read can never delay the STOP-file watcher. A read
  that raises counts as engaged (StateStore contract): the kill runs, channel `watchdog`.
- In-process channels (SIGINT, SIGTERM, `request()`) only engage the flag and wake the kill
  thread (04 §7). After a signal-triggered kill the process exits once the run has had
  `SIGNAL_EXIT_GRACE_S` to return CANCELLED on its own ("kill path, then exit", 04 §7).
- The kill path runs once per process; the in-memory flag is never cleared (KS-I5).
"""

from __future__ import annotations

import os
import signal
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import FrameType
from typing import Any, Final

from sentinel.domain.common import Actor
from sentinel.domain.events import EventSink
from sentinel.domain.evidence import LedgerReader
from sentinel.domain.run import KillChannel, KillFlag, StateStore
from sentinel.domain.sandbox import ContainerScope
from sentinel.killswitch.children import ProcessGroupRegistry, parse_children
from sentinel.killswitch.kill_path import (
    KillOutcome,
    KillPath,
    KillRequest,
    LabelKiller,
    OrderedWriter,
    RunRegistration,
    datetime_to_ns,
    load_dependencies,
)
from sentinel.killswitch.stop_request import (
    KillEngaged,
    read_stop_file,
    stop_file_mtime_ns,
    stop_file_present,
)

#: STOP-file poll interval (04 §7: <= 250 ms). Fixed in code (P2-CFG reading 12).
STOP_FILE_POLL_S: Final = 0.1
#: Persisted-flag poll interval, on its own thread.
FLAG_POLL_S: Final = 0.25
#: After a signal-triggered kill, how long the run may take to return before the process exits.
SIGNAL_EXIT_GRACE_S: Final = 10.0
#: The longest 04 §7 allows between STOP-file polls.
_MAX_POLL_S: Final = 0.25


class KillSwitchUnavailable(RuntimeError):
    """The kill switch cannot be armed (a production part is missing, or it was never armed).
    A run never starts without it (14 L80: never a silent no-op)."""


@dataclass(frozen=True)
class _Trigger:
    channel: KillChannel
    actor: Actor
    reason: str
    requested_at_ns: int
    time_source: str
    signum: int | None = None


class KillSwitch:
    """One per process. `ingest` arms it before `start_run` (14 L140); the gate, the sandbox and
    the LLM client read its `flag`; each run registers its token and its cancel signal."""

    def __init__(
        self,
        *,
        stop_file: Path,
        state_store: StateStore,
        event_sink: EventSink,
        label_killer: LabelKiller,
        ledger_reader: LedgerReader,
        report_dir: Path,
        flag: KillFlag | None = None,
        poll_s: float = STOP_FILE_POLL_S,
        flag_poll_s: float = FLAG_POLL_S,
        signal_exit_grace_s: float = SIGNAL_EXIT_GRACE_S,
        exit_fn: Callable[[int], object] = os._exit,
        children: ProcessGroupRegistry | None = None,
        worktree_root: Path | None = None,
    ) -> None:
        if not 0 < poll_s <= _MAX_POLL_S:
            raise ValueError("the STOP-file poll must be at most 250 ms (04 §7)")
        if not 0 < flag_poll_s <= 1.0 or signal_exit_grace_s <= 0:
            raise ValueError("poll intervals and the exit grace must be positive and short")
        self._stop_file = stop_file
        self._state_store = state_store
        self._flag = flag if flag is not None else KillFlag()
        self._poll_s = poll_s
        self._flag_poll_s = flag_poll_s
        self._exit_grace_s = signal_exit_grace_s
        self._exit_fn = exit_fn
        self._writer = OrderedWriter()
        self._path = KillPath(
            flag=self._flag,
            state_store=state_store,
            event_sink=event_sink,
            label_killer=label_killer,
            ledger_reader=ledger_reader,
            report_dir=report_dir,
            writer=self._writer,
            # A private registry unless `arm()` passes the process-wide one (P2-16b), so a
            # kill switch built in a test never closes the process's registry.
            children=children if children is not None else ProcessGroupRegistry(),
            worktree_root=worktree_root,
        )
        self._lock = threading.Lock()
        self._runs: dict[str, RunRegistration] = {}
        self._wake = threading.Event()
        self._shutdown = threading.Event()
        self._done = threading.Event()
        self._triggered = False
        self._pending: _Trigger | None = None
        self._flag_found: _Trigger | None = None
        self._outcome: KillOutcome | None = None
        self.crash: BaseException | None = None
        self._thread = threading.Thread(target=self._watch, name="sentinel-kill", daemon=True)
        self._flag_thread = threading.Thread(
            target=self._watch_flag, name="sentinel-kill-flag", daemon=True
        )
        self._old_handlers: dict[int, Any] = {}
        self._started = False

    # --- Public surface -------------------------------------------------------------------------

    @property
    def flag(self) -> KillFlag:
        """The process kill flag: the gate reads it at steps 2 and 7, container launch before
        and after start (03 §3.1, §3.2)."""
        return self._flag

    @property
    def outcome(self) -> KillOutcome | None:
        return self._outcome

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._writer.start()
        self._thread.start()
        self._flag_thread.start()

    def install_signal_handlers(self) -> None:
        """SIGINT and SIGTERM become kill channels (04 §7). Main thread only."""
        if threading.current_thread() is not threading.main_thread():
            raise KillSwitchUnavailable("signal handlers can only be installed by the main thread")
        for signum in (signal.SIGINT, signal.SIGTERM):
            if signum not in self._old_handlers:  # installing twice must not lose the original
                self._old_handlers[signum] = signal.signal(signum, self._on_signal)

    def restore_signal_handlers(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            return
        while self._old_handlers:
            signum, handler = self._old_handlers.popitem()
            signal.signal(signum, handler)

    def register_run(self, registration: RunRegistration) -> None:
        """Register a run before its first gate call. Refused once the kill has started: the
        token is cancelled at once and KillEngaged is raised (fail closed)."""
        with self._lock:
            refused = self._triggered or self._flag.is_engaged()
            if not refused:
                self._runs[registration.run_id] = registration
        if refused:
            registration.token.cancel("kill switch engaged before the run started")
            raise KillEngaged("the kill switch is engaged; the run may not start")

    def unregister_run(self, run_id: str) -> None:
        """Called when the run has reached a terminal outcome on its own."""
        with self._lock:
            self._runs.pop(run_id, None)

    def request(self, channel: KillChannel, actor: Actor, reason: str) -> None:
        """An in-process channel: engage the flag (no I/O) and wake the kill thread (04 §7)."""
        self._request(_Trigger(channel, actor, reason, time.time_ns(), "the in-process request"))

    def wait_done(self, timeout: float | None = None) -> KillOutcome | None:
        """Wait for the kill path to finish; None if it has not run."""
        self._done.wait(timeout)
        return self._outcome

    def shutdown(self, timeout: float = 2.0) -> None:
        """Stop watching (tests; `ingest` after a normal end). Never clears the flag."""
        self._shutdown.set()
        self._wake.set()
        for thread in (self._thread, self._flag_thread):
            if thread.is_alive() and thread is not threading.current_thread():
                thread.join(timeout)
        self.restore_signal_handlers()
        self._writer.close()

    # --- Channels --------------------------------------------------------------------------------

    def _request(self, trigger: _Trigger) -> None:
        self._flag.engage()
        if self._pending is None:
            self._pending = trigger
        self._wake.set()

    def _on_signal(self, signum: int, frame: FrameType | None) -> None:
        # The handler only engages the flag and wakes the thread (04 §7); it takes no lock.
        if signum == signal.SIGINT:
            channel, actor, name = KillChannel.SIGINT, Actor.OPERATOR, "SIGINT"
        else:
            channel, actor, name = KillChannel.SIGTERM, Actor.SYSTEM, "SIGTERM"
        self._request(
            _Trigger(
                channel, actor, f"{name} received", time.time_ns(), "the signal handler", signum
            )
        )

    def _watch_flag(self) -> None:
        while not self._shutdown.is_set() and not self._triggered:
            try:
                record = self._state_store.read_kill_switch()
            except Exception as exc:
                found = _Trigger(
                    KillChannel.WATCHDOG,
                    Actor.SYSTEM,
                    f"kill record unreadable ({type(exc).__name__}): fail closed",
                    time.time_ns(),
                    "the failed read of the kill record",
                )
            else:
                if record is None or not record.engaged:
                    self._shutdown.wait(self._flag_poll_s)
                    continue
                found = _Trigger(
                    record.channel,
                    record.actor,
                    record.reason,
                    datetime_to_ns(record.engaged_at),
                    "the persisted record's engaged_at (ms)",
                )
            self._flag.engage()
            self._flag_found = found
            self._wake.set()
            return

    # --- The kill thread ---------------------------------------------------------------------------

    def _watch(self) -> None:
        try:
            while not self._shutdown.is_set():
                trigger, detected_wall, detected_mono = self._next_trigger()
                if trigger is not None:
                    self._kill(trigger, detected_wall, detected_mono)
                    return
                self._wake.wait(self._poll_s)
                self._wake.clear()
        except BaseException as exc:  # never die silently: the gate stays closed
            self.crash = exc
            self._flag.engage()
            self._done.set()

    def _next_trigger(self) -> tuple[_Trigger | None, int, int]:
        pending = self._pending
        if pending is None and stop_file_present(self._stop_file):
            pending = _Trigger(
                KillChannel.STOP_FILE, Actor.OPERATOR, "STOP file present", 0, "pending"
            )
        if pending is None:
            pending = self._flag_found
        return pending, time.time_ns(), time.monotonic_ns()

    def _kill(self, trigger: _Trigger, detected_wall: int, detected_mono: int) -> None:
        # Step 1 first, with no I/O before it (04 §7): flag, then every run's token.
        with self._lock:
            self._flag.engage()
            self._triggered = True
            runs = tuple(self._runs.values())
        gate_closed = self._path.close_gate(runs, f"kill switch: {trigger.channel.value}")
        request = self._attribute(trigger, detected_wall)
        try:
            self._outcome = self._path.execute(
                request,
                runs,
                detected_wall_ns=detected_wall,
                detected_mono_ns=detected_mono,
                gate_closed_mono_ns=gate_closed,
            )
        finally:
            self._done.set()
        if trigger.signum is not None and not self._shutdown.wait(self._exit_grace_s):
            self._exit_fn(128 + trigger.signum)

    def _attribute(self, trigger: _Trigger, detected_wall: int) -> KillRequest:
        """Who asked and when, read after the gate closed. A STOP file written by `stop` names
        the `stop` call; any other STOP file is dated by its mtime."""
        if trigger.channel is not KillChannel.STOP_FILE or trigger.time_source != "pending":
            return KillRequest(
                channel=trigger.channel,
                actor=trigger.actor,
                reason=trigger.reason,
                requested_at_ns=trigger.requested_at_ns,
                time_source=trigger.time_source,
                containers=ContainerScope.INSTANCE,
            )
        content = read_stop_file(self._stop_file)
        if content is not None:
            return KillRequest(
                channel=content.channel,
                actor=content.actor,
                reason=f"stop requested via {content.channel.value} (STOP file)",
                requested_at_ns=content.requested_at_ns,
                time_source="the STOP file's content (the stop call)",
                containers=ContainerScope.INSTANCE,
            )
        mtime = stop_file_mtime_ns(self._stop_file)
        return KillRequest(
            channel=KillChannel.STOP_FILE,
            actor=Actor.OPERATOR,
            reason="STOP file present",
            requested_at_ns=mtime if mtime is not None else detected_wall,
            time_source="the STOP file's mtime" if mtime is not None else "the detection time",
            containers=ContainerScope.INSTANCE,
        )


# --- The process-wide kill switch and the `arm()` seam (14 L140) --------------------------------------

_ARMED: KillSwitch | None = None
_ARM_LOCK = threading.Lock()


def arm(*, settings: Any = None) -> None:
    """The seam `sentinel.killswitch:arm` (P2-02 `KillSwitchArm`; 14 L140): start the kill
    thread and install the SIGINT and SIGTERM handlers. `ingest` calls it after `create_run`
    and before `start_run`, from the main thread. Idempotent within a process.

    Raises KillSwitchUnavailable when a production part is missing; never a silent no-op.
    `settings` defaults to `load_settings()`, which resolves the same project root, and so the
    same STOP file, as `stop` (P2-CFG reading 2).
    """
    global _ARMED
    with _ARM_LOCK:
        if _ARMED is not None:
            return
        if settings is None:
            from sentinel.config import load_settings

            settings = load_settings()
        flag = KillFlag()
        deps = load_dependencies(settings, kill_flag=flag)
        parts = (deps.state_store, deps.event_sink, deps.label_killer, deps.ledger_reader)
        if deps.missing or deps.state_store is None or deps.event_sink is None:
            raise KillSwitchUnavailable("kill switch not armed: " + "; ".join(deps.missing))
        if deps.label_killer is None or deps.ledger_reader is None or None in parts:
            raise KillSwitchUnavailable("kill switch not armed: a production part is missing")
        switch = KillSwitch(
            stop_file=settings.stop_file,
            state_store=deps.state_store,
            event_sink=deps.event_sink,
            label_killer=deps.label_killer,
            ledger_reader=deps.ledger_reader,
            report_dir=settings.data_dir / "reports",
            flag=flag,
            children=parse_children(),
            worktree_root=settings.worktree_root,
        )
        switch.start()
        try:
            switch.install_signal_handlers()
        except BaseException:
            switch.shutdown()
            raise
        _ARMED = switch


def current() -> KillSwitch:
    """The armed kill switch, for `start_run` (register the run, hand `flag` to the gate and
    the sandbox). Raises KillSwitchUnavailable when `arm()` has not run: no run starts
    without a kill switch."""
    if _ARMED is None:
        raise KillSwitchUnavailable("the kill switch is not armed: ingest calls arm() first")
    return _ARMED
