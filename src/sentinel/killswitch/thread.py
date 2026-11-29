# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The kill thread: STOP-file watcher, persisted-flag watcher, signal channels, `arm()` (P2-16),
plus the P4-02 per-run kills, the host-level STOP file, the watchdog and liveness.

Sources: 04 §7 (channels, kill thread, "why this order"); 03 §3.2; 13 §2 L5, L29, L30, L58;
14 L80, L139, L140; 16 L-I12, L-I13, L-I14, L-I28, L-I37; REG T-07, T-23.

- A dedicated thread with its own timer, independent of the asyncio loop. It polls the STOP
  files every `STOP_FILE_POLL_S` (100 ms; the 04 §7 bound is <= 250 ms): this instance's
  `.sentinel/STOP` and the host-level STOP file of `stop --all-instances` (L-I28). The standard
  library has no inotify and 03 §13 lists no package for it, so polling is the path without a
  new dependency (13 §2 L5). The value is fixed in code, not configurable.
- On the same timer it lists the per-run kill requests (`.sentinel/STOP.runs/`, L-I12) and runs
  the per-run kill path for each registered run that has one, and it runs the watchdog
  (`watchdog.py`): a stalled loop is a global kill, a wall-clock overrun a run kill.
- A second small thread polls the persisted global kill record (`stop` from another process
  sets it, 13 §2 L29), so a slow SQLite read can never delay the STOP-file watcher. A read
  that raises counts as engaged (StateStore contract): the kill runs, channel `watchdog`.
- In-process channels (SIGINT, SIGTERM, `request()`, `request_kill()`) only engage the flag
  or cancel the run's token and wake the kill thread (04 §7). After a signal-triggered kill the
  process exits once the run has had `SIGNAL_EXIT_GRACE_S` to return CANCELLED on its own
  ("kill path, then exit", 04 §7).
- The global kill path runs once per process; the in-memory flag is never cleared (KS-I5). A
  run kill runs once per run and is terminal: that run never registers again.
- `is_alive()` is the liveness the gate checks at step 2 (L-I14): False once the thread has
  died; it is never restarted silently.
"""

from __future__ import annotations

import os
import queue
import signal
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import FrameType
from typing import Any, Final

from sentinel.domain.common import Actor
from sentinel.domain.events import EventSink
from sentinel.domain.evidence import LedgerReader
from sentinel.domain.grammars import INSTANCE_ID_RE, matches
from sentinel.domain.run import KillChannel, KillFlag, KillScope, StateStore
from sentinel.domain.sandbox import ContainerScope
from sentinel.killswitch.children import ProcessGroupRegistry, parse_children
from sentinel.killswitch.inflight import InFlightRegistry
from sentinel.killswitch.kill_path import (
    KillOutcome,
    KillPath,
    KillRequest,
    LabelKiller,
    OrderedWriter,
    RunRegistration,
    datetime_to_ns,
    kill_record_for,
    load_dependencies,
)
from sentinel.killswitch.stop_request import (
    KillEngaged,
    RunStopContent,
    host_stop_file,
    read_run_stop,
    read_stop_file,
    run_stop_path,
    run_stop_present,
    stop_file_mtime_ns,
    stop_file_present,
    write_run_stop,
)
from sentinel.killswitch.watchdog import Watchdog, WatchedRun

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
    #: Set for a run kill (L-I12); None for the global kill.
    run_id: str | None = None
    #: Which STOP file a pending STOP-file trigger came from (attribution only).
    stop_path: Path | None = None
    #: Monotonic time step 1 already ran on the requesting thread (flag or token), if it did;
    #: the kill path's close time and the pending-call window start there (L-I35).
    closed_mono_ns: int | None = None
    #: The receipt's request ID from `request_kill` (L-I50; contract A7), for kill.requested.
    request_id: str | None = None
    #: Monotonic time just before that step 1 (RT-AUD-03 round 2): what the run's own sandbox
    #: removed after it is this kill's kill. `closed_mono_ns` is taken after step 1.
    closing_mono_ns: int | None = None


@dataclass
class _RunMeta:
    registered_mono_ns: int
    last_beat_mono_ns: int | None = None
    killed: bool = False
    outcome: KillOutcome | None = None
    done: threading.Event = field(default_factory=threading.Event)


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
        host_stop_file: Path | None = None,
        instance_id: str | None = None,
        watchdog: Watchdog | None = None,
    ) -> None:
        if not 0 < poll_s <= _MAX_POLL_S:
            raise ValueError("the STOP-file poll must be at most 250 ms (04 §7)")
        if not 0 < flag_poll_s <= 1.0 or signal_exit_grace_s <= 0:
            raise ValueError("poll intervals and the exit grace must be positive and short")
        self._stop_file = stop_file
        self._host_stop_file = host_stop_file
        self._state_store = state_store
        self._flag = flag if flag is not None else KillFlag()
        self._poll_s = poll_s
        self._flag_poll_s = flag_poll_s
        self._exit_grace_s = signal_exit_grace_s
        self._exit_fn = exit_fn
        self._watchdog = watchdog if watchdog is not None else Watchdog()
        self._ledger_reader = ledger_reader
        #: The in-flight call registry the gate registers into (M4; L-I35).
        self._inflight = InFlightRegistry()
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
            stop_file=stop_file,
            instance_id=instance_id,
            inflight=self._inflight,
        )
        self._lock = threading.Lock()
        self._runs: dict[str, RunRegistration] = {}
        self._meta: dict[str, _RunMeta] = {}
        self._wake = threading.Event()
        self._shutdown = threading.Event()
        self._done = threading.Event()
        self._global_done = threading.Event()
        self._triggered = False
        self._pending: _Trigger | None = None
        #: The first OS signal received (RT-OPS-09): "kill path, then exit" whatever channel's
        #: kill was running when it came.
        self._exit_signum: int | None = None
        #: Set once the fail-closed kill after a kill-thread crash has run (RT-OPS-05).
        self._fallback_done = threading.Event()
        self._flag_found: _Trigger | None = None
        #: In-process run kills (`request_kill`, the watchdog). SimpleQueue.put is reentrant.
        self._run_triggers: queue.SimpleQueue[_Trigger] = queue.SimpleQueue()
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
        """The global kill's outcome; None until it ran."""
        return self._outcome

    @property
    def inflight(self) -> InFlightRegistry:
        """The registry the production gate is built with (`ToolGate(inflight=...)`)."""
        return self._inflight

    def knows_run(self, run_id: str) -> bool | None:
        """P4-02r M2: True when the run is registered here or is in this data directory's run
        index; False when the index says it does not exist; None when that cannot be told."""
        with self._lock:
            if run_id in self._runs or run_id in self._meta:
                return True
        read_run = getattr(self._ledger_reader, "read_run", None)
        if read_run is None:
            return None
        try:
            return read_run(run_id) is not None
        except Exception:
            return None

    @property
    def stop_file(self) -> Path:
        """This instance's STOP file; the per-run requests live beside it."""
        return self._stop_file

    def is_alive(self) -> bool:
        """The kill thread's liveness, for gate step 2 (L-I14): started, not crashed, and
        still watching or finished with the global kill. Never restarts anything."""
        if not self._started or self.crash is not None:
            return False
        return self._thread.is_alive() or self._global_done.is_set()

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
        """Register a run before its first gate call. Refused once the global kill has
        started, while the host-level STOP file exists, and for a run with a per-run kill
        request (a killed run never resumes, KS-I5): the token is cancelled at once and
        KillEngaged is raised (fail closed)."""
        run_id = registration.run_id
        refused = ""
        try:
            if self._host_stop_file is not None and stop_file_present(self._host_stop_file):
                refused = "the host-level STOP file exists"
            elif run_stop_present(self._stop_file, run_id):
                refused = "this run has a per-run kill request"
        except Exception:
            refused = "the kill requests cannot be checked"
        with self._lock:
            meta = self._meta.get(run_id)
            if self._triggered or self._flag.is_engaged():
                refused = refused or "the kill switch is engaged"
            elif meta is not None and meta.killed:
                refused = refused or "this run was killed"
            if not refused:
                self._runs[run_id] = registration
                self._meta[run_id] = _RunMeta(registered_mono_ns=time.monotonic_ns())
        if refused:
            registration.token.cancel(f"kill switch: {refused} before the run started")
            raise KillEngaged(f"{refused}; the run may not start")

    def unregister_run(self, run_id: str) -> None:
        """Called when the run has reached a terminal outcome on its own."""
        with self._lock:
            self._runs.pop(run_id, None)
            meta = self._meta.get(run_id)
            if meta is not None and not meta.killed:
                self._meta.pop(run_id, None)

    def heartbeat(self, run_id: str) -> None:
        """The run's 2 s heartbeat task reports here (04 §8; L-I37): an in-memory monotonic
        mark, no I/O. The watchdog reads it on the kill thread's timer."""
        now = time.monotonic_ns()
        with self._lock:
            meta = self._meta.get(run_id)
            if meta is not None:
                meta.last_beat_mono_ns = now

    def request(self, channel: KillChannel, actor: Actor, reason: str) -> None:
        """An in-process channel: engage the flag (no I/O) and wake the kill thread (04 §7)."""
        self._request(_Trigger(channel, actor, reason, time.time_ns(), "the in-process request"))

    def request_kill(
        self,
        scope: KillScope,
        run_id: str | None,
        channel: KillChannel,
        actor: Actor,
        received_at_ns: int,
        reason: str,
        request_id: str | None = None,
    ) -> None:
        """The in-process kill entry for every channel and scope (`channels.request_kill`):
        step 1 at once, with no I/O (the flag, or the run's token), then wake the kill thread,
        which persists the request at step 2. Never blocks. `request_id` is the receipt's,
        written into kill.requested."""
        trigger = _Trigger(
            channel, actor, reason, received_at_ns, f"the {channel.value} request", run_id=run_id,
            request_id=request_id,
        )
        if scope is KillScope.GLOBAL:
            if run_id is not None:
                raise ValueError("a global kill names no run")
            self._request(trigger)
            return
        if run_id is None:
            raise ValueError("a run kill names its run")
        with self._lock:
            registration = self._runs.get(run_id)
        if registration is not None:
            closing = time.monotonic_ns()
            registration.token.cancel(f"kill switch: {channel.value}")
            trigger = replace(trigger, closed_mono_ns=time.monotonic_ns(), closing_mono_ns=closing)
        self._run_triggers.put(trigger)
        self._wake.set()

    def persist_request(
        self,
        scope: KillScope,
        run_id: str | None,
        channel: KillChannel,
        actor: Actor,
        received_at_ns: int,
        reason: str,
    ) -> None:
        """Put a request taken by `request_kill` on disk (L-I50: always persisted), after step
        1: the global kill record (engaging always wins, so the kill thread's own step-2 write
        of the same record is harmless) or the per-run request file. Raises on failure."""
        if scope is KillScope.RUN:
            if run_id is None:
                raise ValueError("a run kill names its run")
            write_run_stop(
                self._stop_file,
                RunStopContent(
                    run_id=run_id, requested_at_ns=received_at_ns, channel=channel, actor=actor
                ),
            )
            return
        self._state_store.engage_kill(
            kill_record_for(
                KillRequest(
                    channel=channel,
                    actor=actor,
                    reason=reason,
                    requested_at_ns=received_at_ns,
                    time_source=f"the {channel.value} request",
                    containers=ContainerScope.INSTANCE,
                )
            )
        )

    def wait_done(self, timeout: float | None = None) -> KillOutcome | None:
        """Wait for the global kill path to finish; None if it has not run."""
        self._done.wait(timeout)
        return self._outcome

    def wait_kill(self, run_id: str, timeout: float | None = None) -> KillOutcome | None:
        """The kill that ends this run: its run kill or the global kill, whichever finishes
        first (P4-02r M1, for P2-08's `_cancelled`); None when neither finished in time."""
        deadline = None if timeout is None else time.monotonic() + max(0.0, timeout)
        while True:
            if self._done.is_set():
                return self._outcome
            with self._lock:
                meta = self._meta.get(run_id)
            if meta is not None and meta.done.is_set():
                return meta.outcome
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                return None
            self._done.wait(0.02 if remaining is None else min(0.02, remaining))

    def wait_run_done(self, run_id: str, timeout: float | None = None) -> KillOutcome | None:
        """Wait for a run kill of `run_id` to finish; None if none ran (yet)."""
        with self._lock:
            meta = self._meta.get(run_id)
        if meta is None:
            return None
        meta.done.wait(timeout)
        return meta.outcome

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
        closing = time.monotonic_ns()
        self._flag.engage()
        if self._pending is None:
            self._pending = replace(
                trigger, closed_mono_ns=time.monotonic_ns(), closing_mono_ns=closing
            )
        self._wake.set()

    def _on_signal(self, signum: int, frame: FrameType | None) -> None:
        # The handler only engages the flag and wakes the thread (04 §7); it takes no lock.
        if signum == signal.SIGINT:
            channel, actor, name = KillChannel.SIGINT, Actor.OPERATOR, "SIGINT"
        else:
            channel, actor, name = KillChannel.SIGTERM, Actor.SYSTEM, "SIGTERM"
        if self._exit_signum is None:
            # RT-OPS-09: recorded first, so a kill that is already running (another channel's)
            # exits after its path; `_kill` reads it at its end.
            self._exit_signum = signum
        if self._global_done.is_set() or self._fallback_done.is_set():
            self._flag.engage()
            self._exit_fn(128 + signum)  # "kill path, then exit": the path already ran
            return
        self._request(
            _Trigger(
                channel, actor, f"{name} received", time.time_ns(), "the signal handler", signum
            )
        )
        if self._global_done.is_set():
            # The running kill ended between the check above and the record (RT-OPS-09).
            self._exit_fn(128 + signum)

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
                run_trigger = self._next_run_trigger()
                if run_trigger is not None:
                    # Step 1 here, steps 2-7 on the run kill's own thread (P4-02r M3), so the
                    # STOP files and the watchdog keep their 100 ms poll during a run kill.
                    self._start_run_kill(run_trigger, time.time_ns(), time.monotonic_ns())
                    continue  # look again at once: a global trigger may be waiting
                self._wake.wait(self._poll_s)
                self._wake.clear()
        except BaseException as exc:  # never die silently: the gate stays closed
            self.crash = exc
            self._flag.engage()
            self._fail_closed_after_crash(exc)

    def _fail_closed_after_crash(self, exc: BaseException) -> None:
        """RT-OPS-05 (L-I14; 04 §7; KS-I2): the kill thread died. The gate already denies
        everything (the flag is engaged and `is_alive` stays False: never restarted), and the
        global kill path runs ONCE more on a thread of its own, so the runs' tokens are
        cancelled, their containers and host processes killed and the kill recorded; a signal
        then still exits. Nothing watches again afterwards (no silent restart)."""
        if self._triggered:  # the crash came from a kill already running: nothing more to run
            self._fallback_done.set()
            self._done.set()
            return
        trigger = _Trigger(
            KillChannel.WATCHDOG,
            Actor.SYSTEM,
            f"the kill thread crashed ({type(exc).__name__}): fail closed (L-I14)",
            time.time_ns(),
            "the kill thread's crash",
        )

        def run() -> None:
            try:
                self._kill(trigger, time.time_ns(), time.monotonic_ns())
            except BaseException:
                pass  # the gate stays closed whatever happens here
            finally:
                self._fallback_done.set()
                self._done.set()
                signum = self._exit_signum
                if signum is not None and not self._shutdown.wait(self._exit_grace_s):
                    self._exit_fn(128 + signum)

        try:
            threading.Thread(target=run, name="sentinel-kill-fallback", daemon=True).start()
        except BaseException:
            self._fallback_done.set()
            self._done.set()

    def _next_trigger(self) -> tuple[_Trigger | None, int, int]:
        """The global trigger, if any: an in-process request, either STOP file, the persisted
        record, an unreadable per-run request directory, or a stalled loop."""
        pending = self._pending
        if pending is None and stop_file_present(self._stop_file):
            pending = _Trigger(
                KillChannel.STOP_FILE,
                Actor.OPERATOR,
                "STOP file present",
                0,
                "pending",
                stop_path=self._stop_file,
            )
        if (
            pending is None
            and self._host_stop_file is not None
            and stop_file_present(self._host_stop_file)
        ):
            pending = _Trigger(
                KillChannel.STOP_FILE,
                Actor.OPERATOR,
                "host-level STOP file present",
                0,
                "pending",
                stop_path=self._host_stop_file,
            )
        if pending is None:
            pending = self._flag_found
        if pending is None:
            pending = self._watchdog_global()
        return pending, time.time_ns(), time.monotonic_ns()

    def _watched(self) -> list[WatchedRun]:
        with self._lock:
            return [
                WatchedRun(
                    run_id=run_id,
                    registered_mono_ns=meta.registered_mono_ns,
                    last_beat_mono_ns=meta.last_beat_mono_ns,
                    heartbeats=self._runs[run_id].heartbeats,
                    max_wall_seconds=self._runs[run_id].max_wall_seconds,
                    active=not meta.killed,
                )
                for run_id, meta in self._meta.items()
                if run_id in self._runs
            ]

    def _watchdog_global(self) -> _Trigger | None:
        for finding in self._watchdog.check(self._watched(), time.monotonic_ns()):
            if finding.scope is KillScope.GLOBAL:
                return _Trigger(
                    KillChannel.WATCHDOG,
                    Actor.SYSTEM,
                    finding.reason,
                    time.time_ns(),
                    "the watchdog's detection time",
                )
            self._run_triggers.put(
                _Trigger(
                    KillChannel.WATCHDOG,
                    Actor.SYSTEM,
                    finding.reason,
                    time.time_ns(),
                    "the watchdog's detection time",
                    run_id=finding.run_id,
                )
            )
        return None

    def _next_run_trigger(self) -> _Trigger | None:
        """The next run kill: an in-process request first, then a per-run request file of a
        registered run not killed yet. An unreadable request directory is a global kill."""
        while True:
            try:
                trigger = self._run_triggers.get_nowait()
            except queue.Empty:
                break
            if self._run_pending(trigger.run_id):
                return trigger
        # One lstat per registered run not killed yet (P4-02r L3): O(active runs), and a
        # check that cannot complete counts as a request for that run (fail closed).
        with self._lock:
            candidates = [
                run_id
                for run_id, meta in self._meta.items()
                if run_id in self._runs and not meta.killed
            ]
        for run_id in candidates:
            if run_stop_present(self._stop_file, run_id):
                return self._attribute_run_file(run_id)
        return None

    def _run_pending(self, run_id: str | None) -> bool:
        if run_id is None:
            return False
        with self._lock:
            meta = self._meta.get(run_id)
            return run_id in self._runs and meta is not None and not meta.killed

    def _attribute_run_file(self, run_id: str) -> _Trigger:
        content = read_run_stop(self._stop_file, run_id)
        if content is not None:
            return _Trigger(
                content.channel,
                content.actor,
                f"stop requested via {content.channel.value} (per-run request)",
                content.requested_at_ns,
                "the per-run request's content (the stop call)",
                run_id=run_id,
            )
        mtime = stop_file_mtime_ns(run_stop_path(self._stop_file, run_id))
        return _Trigger(
            KillChannel.CLI,
            Actor.OPERATOR,
            "per-run kill request present",
            mtime if mtime is not None else time.time_ns(),
            "the per-run request's mtime" if mtime is not None else "the detection time",
            run_id=run_id,
        )

    def _start_run_kill(self, trigger: _Trigger, detected_wall: int, detected_mono: int) -> None:
        """A run kill (L-I12): claim the run and close its gate here (step 1, no I/O), then run
        steps 2-7 on a thread of its own. Run kills are disjoint from each other and from the
        global kill, which skips runs already claimed."""
        run_id = trigger.run_id
        if run_id is None:
            return
        with self._lock:
            registration = self._runs.get(run_id)
            meta = self._meta.get(run_id)
            if registration is None or meta is None or meta.killed:
                return
            meta.killed = True
        closing = time.monotonic_ns()
        gate_closed = self._path.close_gate(
            (registration,), f"kill switch: {trigger.channel.value}", scope=KillScope.RUN
        )
        if trigger.closed_mono_ns is not None:  # step 1 already ran on the requesting thread
            gate_closed = min(gate_closed, trigger.closed_mono_ns)
        if trigger.closing_mono_ns is not None:
            closing = min(closing, trigger.closing_mono_ns)
        threading.Thread(
            target=self._kill_run,
            args=(trigger, registration, meta, detected_wall, detected_mono, gate_closed, closing),
            name=f"sentinel-kill-run-{run_id}",
            daemon=True,
        ).start()

    def _kill_run(
        self,
        trigger: _Trigger,
        registration: RunRegistration,
        meta: _RunMeta,
        detected_wall: int,
        detected_mono: int,
        gate_closed: int,
        gate_closing: int | None = None,
    ) -> None:
        """Steps 2-7 of a run kill; a failure here escalates to the global kill (fail closed)."""
        run_id = registration.run_id
        runs = (registration,)
        try:
            request = KillRequest(
                channel=trigger.channel,
                actor=trigger.actor,
                reason=trigger.reason,
                requested_at_ns=trigger.requested_at_ns,
                time_source=trigger.time_source,
                scope=KillScope.RUN,
                run_id=run_id,
                containers=ContainerScope.RUN,
                request_id=trigger.request_id,
            )
            meta.outcome = self._path.execute(
                request,
                runs,
                detected_wall_ns=detected_wall,
                detected_mono_ns=detected_mono,
                gate_closed_mono_ns=gate_closed,
                gate_closing_mono_ns=gate_closing,
            )
        except BaseException as exc:  # never silently: the whole instance stops
            self._flag.engage()
            if self._pending is None:
                self._pending = _Trigger(
                    KillChannel.WATCHDOG,
                    Actor.SYSTEM,
                    f"a run kill failed ({type(exc).__name__}): fail closed",
                    time.time_ns(),
                    "the failed run kill",
                )
            self._wake.set()
        finally:
            meta.done.set()

    def _kill(self, trigger: _Trigger, detected_wall: int, detected_mono: int) -> None:
        # Step 1 first, with no I/O before it (04 §7): flag, then every run's token.
        closing = time.monotonic_ns()
        if trigger.closing_mono_ns is not None:  # the flag was engaged on the requesting thread
            closing = min(closing, trigger.closing_mono_ns)
        with self._lock:
            self._flag.engage()
            self._triggered = True
            runs = tuple(
                reg for run_id, reg in self._runs.items() if not self._meta[run_id].killed
            )
            swept = [self._meta[reg.run_id] for reg in runs]
            for run_id in self._runs:
                self._meta[run_id].killed = True
        gate_closed = self._path.close_gate(runs, f"kill switch: {trigger.channel.value}")
        if trigger.closed_mono_ns is not None:  # the flag was engaged on the requesting thread
            gate_closed = min(gate_closed, trigger.closed_mono_ns)
        request = self._attribute(trigger, detected_wall)
        try:
            self._outcome = self._path.execute(
                request,
                runs,
                detected_wall_ns=detected_wall,
                detected_mono_ns=detected_mono,
                gate_closed_mono_ns=gate_closed,
                gate_closing_mono_ns=closing,
            )
        finally:
            for meta in swept:  # `wait_run_done` returns for runs this kill ended too (M1)
                meta.outcome = self._outcome
                meta.done.set()
            self._global_done.set()
            self._done.set()
        # RT-OPS-09: a signal that came while another channel's kill ran exits too.
        signum = trigger.signum if trigger.signum is not None else self._exit_signum
        if (
            signum is not None
            and threading.current_thread().name != "sentinel-kill-fallback"
            and not self._shutdown.wait(self._exit_grace_s)
        ):
            self._exit_fn(128 + signum)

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
                request_id=trigger.request_id,
            )
        path = trigger.stop_path or self._stop_file
        which = "host-level STOP file" if path == self._host_stop_file else "STOP file"
        content = read_stop_file(path)
        if content is not None:
            return KillRequest(
                channel=content.channel,
                actor=content.actor,
                reason=f"stop requested via {content.channel.value} ({which})",
                requested_at_ns=content.requested_at_ns,
                time_source=f"the {which}'s content (the stop call)",
                containers=ContainerScope.INSTANCE,
            )
        mtime = stop_file_mtime_ns(path)
        return KillRequest(
            channel=KillChannel.STOP_FILE,
            actor=Actor.OPERATOR,
            reason=f"{which} present",
            requested_at_ns=mtime if mtime is not None else detected_wall,
            time_source=f"the {which}'s mtime" if mtime is not None else "the detection time",
            containers=ContainerScope.INSTANCE,
        )


# --- The process-wide kill switch and the `arm()` seam (14 L140) --------------------------------------

_ARMED: KillSwitch | None = None
_ARM_LOCK = threading.Lock()


def read_instance_id(path: Path) -> str | None:
    """`.sentinel/instance_id` (14 L139, L183), for the kill report only; None if unreadable."""
    try:
        with open(path, "rb") as handle:  # noqa: PTH123 - a small read with a size cap
            raw = handle.read(65).decode("ascii", "replace").strip()
    except OSError:
        return None
    return raw if matches(INSTANCE_ID_RE, raw) else None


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
        host_cache = getattr(settings, "host_cache_dir", None)
        instance_file = getattr(settings, "instance_id_file", None)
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
            host_stop_file=host_stop_file(host_cache) if host_cache is not None else None,
            instance_id=read_instance_id(instance_file) if instance_file is not None else None,
            watchdog=watchdog_from_settings(settings),
        )
        switch.start()
        try:
            switch.install_signal_handlers()
        except BaseException:
            switch.shutdown()
            raise
        _ARMED = switch


def watchdog_from_settings(settings: Any) -> Watchdog:
    """The `[watchdog]` keys as the kill thread uses them (P4-INTr M3; P4-10a item 5): the
    stale threshold and the wall-clock grace, so a configured value is never silently ignored
    (14 L80). The loader has checked them (L-J2: the page warns first); `Watchdog` refuses a
    threshold at or below the page warning again. A settings object without the section (a
    test double) gets the planning defaults (L-I22)."""
    section = getattr(settings, "watchdog", None)
    if section is None:
        return Watchdog()
    return Watchdog(
        stale_after_s=float(section.stale_after_s), wall_grace_s=float(section.wall_grace_s)
    )


def current() -> KillSwitch:
    """The armed kill switch, for `start_run` (register the run, hand `flag` to the gate and
    the sandbox). Raises KillSwitchUnavailable when `arm()` has not run: no run starts
    without a kill switch."""
    if _ARMED is None:
        raise KillSwitchUnavailable("the kill switch is not armed: ingest calls arm() first")
    return _ARMED
