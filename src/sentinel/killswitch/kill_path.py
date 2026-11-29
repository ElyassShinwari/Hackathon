# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Kill path v0: the seven steps of 04 §7, in order, each one timed (P2-16).

Sources: 04 §7 (sequence, "why this order", KS-I1-KS-I6, latency targets), §9; 03 §3.2, §4,
§10; 02 §5; 05 §5 (K14); 13 §2 L18, L29, L58, L61; 14 L139; REG T-07, T-23.

1. Close the gate: engage the in-memory kill flag and cancel every run's token. No I/O.
2. Persist the kill record (StateStore) and write `kill.requested` and `kill.acknowledged`,
   on one ordered writer thread, waiting at most `KILL_RECORD_WAIT_S` (200 ms, a fixed
   constant, L29). On failure or timeout the flag stays set and the kill continues.
3. Signal each run's tasks to cancel (in-flight model streams close with them); never awaited.
4. Kill this instance's labelled containers through the permit-exempt label kill (L18, L139).
5. Report every ledger INTENT without COMMITTED as IN_DOUBT (minimal in v0, L29).
6. Mark the runs CANCELLED: `state.transition` to ENDED and `run.outcome` CANCELLED (ST-12).
7. Write the plain-text kill report, then `kill.completed` with each step's latency, then
   `report.written` and the closing of each run's trace (L58).

The kill thread never awaits the event loop, and each of its writes is bounded, so a stuck
writer delays neither the container sweep nor the end of the kill path (K14). Latencies are
measured here, never assumed: the request time comes from the channel (the `stop` call, the
STOP file, the signal handler or the persisted record), the time it was seen from the wall
clock, and every later step from the monotonic clock (04 §7 step 7; KS-I6).

P4-02 (16 L-I12, L-I15, L-I28, L-I35): the same seven steps for one run (scope `run`): step 1
cancels only that run's token (the global flag stays as it is), step 2 persists the per-run
request, step 4 sweeps `sentinel.run=<id>`, step 5 reports that run's open intents, step 6
cancels that run. Every kill marks itself in progress on disk from step 2 to the end of step 7
(one marker per kill in `KILLS_IN_PROGRESS/`, with its scope), so `rearm` can refuse during a live kill and the next startup can
finish a kill that a dead process left (L-I15). The report lists the actions already
COMMITTED, with the compensation a human may run (KS-I4; 03 §9; never run here).
"""

from __future__ import annotations

import contextlib
import errno
import importlib
import os
import queue
import secrets
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Generic, Protocol, TypeVar

from sentinel.domain.common import Actor, Provenance, is_ulid, sha256_hex
from sentinel.domain.events import (
    EventDraft,
    EventScope,
    EventSink,
    EventType,
    KillAcknowledgedData,
    KillCompletedData,
    KillRequestedData,
    KillStepTiming,
    RunOutcomeData,
    StateTransitionData,
    WriteResult,
)
from sentinel.domain.evidence import LedgerEntry, LedgerReader
from sentinel.domain.run import (
    CancellationToken,
    KillChannel,
    KillFlag,
    KillScope,
    KillSwitchRecord,
    Outcome,
    ReasonCode,
    RunState,
    StateStore,
)
from sentinel.domain.sandbox import ContainerScope, LabelKillReport
from sentinel.killswitch.inflight import CallFate, CallRecord, InFlightRegistry, fate_of
from sentinel.killswitch.reconciler import (
    MarkerContent,
    committed_entries,
    compensation_for,
    in_doubt_draft,
    new_marker_path,
    open_intents_as_in_doubt,
)

if TYPE_CHECKING:
    from sentinel.killswitch.children import ProcessGroupRegistry

#: The longest the kill path waits for the kill record before it goes on (04 §7 step 2;
#: 13 §2 L29). A fixed constant, enforced by the ordered writer thread; not configurable.
KILL_RECORD_WAIT_S: Final = 0.200
#: During a kill the GIL switch interval is lowered to this (CPython's default is 5 ms), so the
#: kill path's threads wait less for a CPU-bound thread at each handoff (K10); restored when
#: the last concurrent kill ends.
KILL_SWITCH_INTERVAL_S: Final = 0.0005
#: The longest the kill path waits for any one later write (steps 5-7).
LATER_WRITE_WAIT_S: Final = 0.200
#: The most the kill path waits for all later writes together, so a stuck writer ends the
#: kill path in bounded time; unconfirmed writes stay queued in order and are reported.
LATER_WRITES_BUDGET_S: Final = 1.0
#: asyncio's own message when a closed loop is asked to schedule (`BaseEventLoop._check_closed`).
_LOOP_CLOSED: Final = "Event loop is closed"
#: The longest the kill path waits for the ledger read of step 5.
LEDGER_READ_WAIT_S: Final = 1.0
#: The label kill is retried once when it raised or reported containers that remain (KS-I2).
LABEL_KILL_ATTEMPTS: Final = 2
#: Step 4 keeps sweeping until no labelled container remains or this many seconds pass (L210).
LABEL_KILL_DEADLINE_S: Final = 3.0
#: How long step 7 lets the calls in flight at the close settle before it records their
#: fates (L-I35); a call still running then is recorded as it stands.
PENDING_SETTLE_S: Final = 0.5

#: A run's directory under the worktree root, `sentinel-run-<run_id>/` (P2-05b). Mirrored
#: here because only the Sandbox class module may import the worktree manager (14 L187,
#: L189 N8); a unit test pins it to `sandbox.worktree.RUN_DIR_PREFIX`.
KEPT_WORKTREE_PREFIX: Final = "sentinel-run-"

#: The step names of `kill.completed`, in the order of 04 §7.
STEP_NAMES: Final = (
    "gate_closed",
    "record_persisted",
    "tasks_cancelled",
    "containers_killed",
    "in_doubt_reported",
    "runs_cancelled",
    "report_written",
)

_REASON_MAX = 500
_DETAIL_MAX = 300
_MEASURED_HOW_MAX = 300
_SUMMARY_MAX = 300

#: How a kill names a container it listed that someone else removed (RT-AUD-03; KS-I6). The
#: cause is not known here (another kill path, the daemon's auto-remove, a person), so the
#: wording claims none (review H1, the lead's round 2).
ALREADY_GONE: Final = "already gone when this path swept"
#: Step 4 waits at most this long for an `rm` of the runs' own sandbox that is still returning:
#: its container is already gone, so the call ends at once (RT-AUD-03 round 2).
SANDBOX_STOP_WAIT_S: Final = 0.5

T = TypeVar("T")


# --- Small helpers ------------------------------------------------------------------------------


def clean_text(value: str, limit: int) -> str:
    """One line of printable text, capped: control characters become `?` (TERM-01), so a
    reason cannot break a summary line or a terminal that prints the report."""
    cleaned = "".join("?" if (ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F) else ch for ch in value)
    return cleaned[:limit]


def ns_to_datetime(epoch_ns: int) -> datetime:
    """Epoch nanoseconds as an aware UTC datetime (microsecond precision)."""
    seconds, rest = divmod(epoch_ns, 1_000_000_000)
    return datetime.fromtimestamp(seconds, tz=UTC).replace(microsecond=rest // 1000)


def datetime_to_ns(value: datetime) -> int:
    value = value.astimezone(UTC)
    whole = int(value.replace(microsecond=0).timestamp())
    return whole * 1_000_000_000 + value.microsecond * 1000


def container_counts(containers: LabelKillReport | None, *, short: bool = False) -> str:
    """The KS-I6 count: "N container(s) killed", plus "; M already gone when this path swept"
    when someone else removed M of the containers this path listed (RT-AUD-03). Each container
    is counted once, by the kill whose `rm`, or whose cancel of the run's token, removed it.
    `short` keeps only "M already gone", for a line that must keep room for its failed steps."""
    killed = len(containers.killed) if containers is not None else 0
    gone = len(containers.already_gone) if containers is not None else 0
    text = f"{killed} container(s) killed"
    if gone:
        text += f"; {gone} " + ("already gone" if short else ALREADY_GONE)
    return text


def merge_sweeps(earlier: LabelKillReport | None, later: LabelKillReport) -> LabelKillReport:
    """One kill's retried label sweeps as one report (RT-AUD-03): what any of its sweeps
    killed, what someone else removed first, and what the last sweep still lists (the
    remaining-containers check reads the last sweep, as before). A container that one sweep of
    this kill removed is never `already_gone`. A non-report answer still crashes the caller."""
    if earlier is None:
        return later
    killed = set(earlier.killed) | set(later.killed)
    return LabelKillReport(
        scope=later.scope,
        killed=tuple(sorted(killed)),
        remaining=later.remaining,
        duration_seconds=earlier.duration_seconds + later.duration_seconds,
        already_gone=tuple(sorted((set(earlier.already_gone) | set(later.already_gone)) - killed)),
    )


def with_sandbox_stops(
    report: LabelKillReport,
    run_ids: Collection[str],
    since_mono_ns: int,
    *,
    wait_s: float = SANDBOX_STOP_WAIT_S,
) -> LabelKillReport:
    """This kill's step 1 cancelled these runs' tokens; each run's own sandbox then stops its
    command and removes the container (the supervisor's stop-on-cancel), often before step 4
    gets to it (review H1). Those removals, logged by `sandbox.labels.REMOVALS` for these runs
    with an `rm` begun at or after the gate closed, are this kill's kills: added to `killed` and
    taken out of `already_gone`. A container still listed stays `remaining` (KS-I2). Only an
    in-process kill that cancelled the tokens calls this; a stop from another process cannot see
    the log and keeps its own `rm` output."""
    if not run_ids:
        return report
    from sentinel.sandbox.labels import REMOVALS  # the sandbox's process-wide log, no I/O

    names = set(REMOVALS.removed_since(run_ids, since_mono_ns, wait_s=wait_s))
    names -= set(report.remaining)
    if names <= set(report.killed):
        return report
    killed = set(report.killed) | names
    return LabelKillReport(
        scope=report.scope,
        killed=tuple(sorted(killed)),
        remaining=report.remaining,
        duration_seconds=report.duration_seconds,
        already_gone=tuple(sorted(set(report.already_gone) - killed)),
    )


# --- Interfaces the kill path uses ----------------------------------------------------------------


class LabelKiller(Protocol):
    """The permit-exempt label kill of the Sandbox (13 §2 L18; P2-05a). Idempotent,
    synchronous, thread-safe and bounded; it needs neither the event loop nor the EventSink."""

    def kill_by_label(
        self, scope: ContainerScope, run_id: str | None = None
    ) -> LabelKillReport: ...


@dataclass(frozen=True)
class KillRequest:
    """One kill request as the kill thread or `stop` received it."""

    channel: KillChannel
    actor: Actor
    reason: str
    #: Wall clock (ns since the epoch) of the request: the `stop` call, the STOP file's
    #: creation, the signal handler, or the persisted record's `engaged_at`.
    requested_at_ns: int
    #: Where `requested_at_ns` came from, for the report (CL rule 3).
    time_source: str
    #: Global (the whole instance) or one run (P4-02; L-I12, L-I28).
    scope: KillScope = KillScope.GLOBAL
    #: The killed run, for scope `run` only.
    run_id: str | None = None
    #: The container sweep this request asks for (14 L139): `run` exactly for a run kill.
    containers: ContainerScope = ContainerScope.INSTANCE
    #: The `request_id` of the `KillReceipt` that `request_kill` returned (L-I50; P4-10a item
    #: 7), written into `kill.requested`; None for channels that issue no receipt.
    request_id: str | None = None

    def __post_init__(self) -> None:
        if self.request_id is not None and not is_ulid(self.request_id):
            raise ValueError("a kill request ID is a ULID")
        if self.scope is KillScope.RUN:
            if self.run_id is None or not is_ulid(self.run_id):
                raise ValueError("a run kill names the run's ULID")
            if self.containers is not ContainerScope.RUN:
                raise ValueError("a run kill sweeps only that run's containers (L-I28)")
        else:
            if self.run_id is not None:
                raise ValueError("a global kill names no run")
            if self.containers is ContainerScope.RUN:
                raise ValueError("a global kill sweeps an instance or every instance (14 L139)")
        object.__setattr__(self, "reason", clean_text(self.reason, _REASON_MAX))

    @property
    def is_run_kill(self) -> bool:
        return self.scope is KillScope.RUN


@dataclass(frozen=True)
class RunRegistration:
    """What a run registers with the kill switch before its first gate call (P2-08).

    `cancel_tasks` is step 3: it only signals, for example
    `loop.call_soon_threadsafe(main_task.cancel)`, and must not block; it is never awaited.
    `current_state` is a thread-safe read of the run's state, for the CANCELLED transition.

    P4-02 watchdog (L-I13, L-I22, L-I37): `max_wall_seconds` is the run's POL-16 wall-clock
    limit (None: not watched for an overrun); `heartbeats` says the run's heartbeat task calls
    `KillSwitch.heartbeat(run_id)` every 2 s, so its stale clock starts at registration (False:
    not counted by the stalled-loop check until its first beat).
    """

    run_id: str
    token: CancellationToken
    current_state: Callable[[], RunState]
    cancel_tasks: Callable[[], object] | None
    provenance: Provenance
    max_wall_seconds: float | None = None
    heartbeats: bool = False

    def __post_init__(self) -> None:
        if not is_ulid(self.run_id):
            raise ValueError("a run registers with its ULID")
        if self.max_wall_seconds is not None and not self.max_wall_seconds > 0:
            raise ValueError("max_wall_seconds is positive")


@dataclass
class StepResult:
    step: str
    #: Monotonic time when the step completed; None when it did not complete.
    mono_ns: int | None
    ok: bool
    detail: str = ""


@dataclass
class RunCancelResult:
    run_id: str
    provenance: Provenance
    from_state: RunState | None
    #: True when `run.outcome` CANCELLED was confirmed persisted.
    outcome_written: bool
    detail: str


@dataclass
class KillOutcome:
    """Everything the kill path did, with raw clock marks (for the report and the tests)."""

    request: KillRequest
    detected_wall_ns: int
    detected_mono_ns: int
    gate_closed_mono_ns: int
    #: Monotonic time just before step 1 cancelled the first token or engaged the flag; None
    #: when not known. A removal by the runs' own sandbox begun after it is this kill's
    #: (RT-AUD-03 round 2). `gate_closed_mono_ns` is taken after step 1 and keeps its meaning.
    gate_closing_mono_ns: int | None = None
    step2_started_mono_ns: int = 0
    step3_started_mono_ns: int = 0
    steps: dict[str, StepResult] = field(default_factory=dict)
    record_persisted: bool = False
    containers: LabelKillReport | None = None
    in_doubt: tuple[LedgerEntry, ...] = ()
    runs: tuple[RunCancelResult, ...] = ()
    report_path: Path | None = None
    report_text: str = ""
    failures: list[str] = field(default_factory=list)
    completed_event_written: bool = False
    #: kill.completed was DEFERRED by the audit writer (trace lock busy): pending, in order.
    completed_event_deferred: bool = False
    #: Parse-child process groups killed at step 4 (P2-16b; 15 L-G6).
    children_killed: tuple[str, ...] = ()
    #: Host subprocess groups (git, for example the local push) killed at step 4 (P4-10a; K15).
    host_killed: tuple[str, ...] = ()
    #: Worktrees of the affected runs that remain on disk (14 L130; R1b-07).
    kept_worktrees: tuple[str, ...] = ()
    #: Ledger entries of the affected runs already COMMITTED: reported as done, with the
    #: compensation a human may run (KS-I4; 03 §9). None when the ledger could not be read.
    committed: tuple[LedgerEntry, ...] | None = ()
    #: This data directory's instance ID, for the report (KS-I6); None when unknown.
    instance_id: str | None = None
    #: This kill's in-progress marker (L-I15): step 2's durable small-file record, removed
    #: once the SQLite record (global kill) and kill.completed are persisted. The planned path,
    #: set also when the file missed the 200 ms bound: it is removed when it lands (K3).
    marker: Path | None = None
    #: The SQLite copy of the record and kill.requested/kill.acknowledged, written after the
    #: file in order; None until step 7 has checked them.
    record_events_persisted: bool | None = None
    #: The calls in flight at the close (taken right after step 1), and their fates (L-I35).
    pending_snapshot: tuple[CallRecord, ...] = ()
    pending: tuple[tuple[CallRecord, CallFate], ...] = ()

    def ms_after_request(self, mono_ns: int | None) -> int | None:
        """Milliseconds from the request to a monotonic mark: the wall clock covers request ->
        seen (it may span two processes), the monotonic clock everything after."""
        if mono_ns is None:
            return None
        delta = (self.detected_wall_ns - self.request.requested_at_ns) + (
            mono_ns - self.detected_mono_ns
        )
        return max(0, round(delta / 1_000_000))

    @property
    def seen_ms(self) -> int:
        """Request -> seen by the kill thread (the STOP-file target is <= 250 ms, 04 §7)."""
        return max(0, round((self.detected_wall_ns - self.request.requested_at_ns) / 1_000_000))

    def timings(self) -> tuple[KillStepTiming, ...]:
        result = []
        for name in STEP_NAMES:
            step = self.steps.get(name) or StepResult(name, None, False, "not reached")
            result.append(
                KillStepTiming(
                    step=name,  # type: ignore[arg-type]
                    at_ms=self.ms_after_request(step.mono_ns),
                    ok=step.ok,
                    detail=clean_text(step.detail, _DETAIL_MAX),
                )
            )
        return tuple(result)

    @property
    def ok(self) -> bool:
        """Every step ok, and the SQLite record and kill.requested/kill.acknowledged not failed
        (P4-02r K1; a write still queued or deferred is pending, not failed)."""
        return (
            all(s.ok for s in self.steps.values())
            and len(self.steps) == len(STEP_NAMES)
            and self.record_events_persisted is not False
        )


# --- The ordered writer -----------------------------------------------------------------------------


class Job(Generic[T]):
    """One unit of work on a helper thread; the caller waits with a bound."""

    __slots__ = ("_done", "_fn", "error", "finished_mono_ns", "result")

    def __init__(self, fn: Callable[[], T]) -> None:
        self._fn = fn
        self._done = threading.Event()
        self.result: T | None = None
        self.error: BaseException | None = None
        self.finished_mono_ns: int | None = None

    def run(self) -> None:
        try:
            self.result = self._fn()
        except BaseException as exc:  # a failing job never kills its thread
            self.error = exc
        finally:
            self.finished_mono_ns = time.monotonic_ns()
            self._done.set()

    def wait(self, timeout: float) -> bool:
        return self._done.wait(max(0.0, timeout))

    @property
    def done(self) -> bool:
        return self._done.is_set()


class OrderedWriter:
    """One daemon thread that performs the kill path's writes in submission order (13 §2 L29:
    "a helper thread around the P2-03 writer"). The kill thread submits and waits with a
    bound; a write it gave up on still runs, in order, when the writer frees up."""

    def __init__(self, name: str = "sentinel-kill-writer") -> None:
        self._queue: queue.SimpleQueue[Job[Any] | None] = queue.SimpleQueue()
        self._thread = threading.Thread(target=self._loop, name=name, daemon=True)
        self._started = False
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if not self._started:
                self._thread.start()
                self._started = True

    def submit(self, fn: Callable[[], T]) -> Job[T]:
        self.start()
        job: Job[T] = Job(fn)
        self._queue.put(job)
        return job

    def close(self) -> None:
        """Let the thread finish the queued jobs and exit; never blocks the caller."""
        self._queue.put(None)

    def _loop(self) -> None:
        while True:
            job = self._queue.get()
            if job is None:
                return
            job.run()


_SWITCH_LOCK = threading.Lock()
_SWITCH_STATE: dict[str, Any] = {"users": 0, "saved": None}


@contextlib.contextmanager
def fast_gil_handoff() -> Any:
    """Lower `sys.setswitchinterval` while a kill runs, and restore it after the last one
    (reference-counted: run kills may overlap). Not I/O; changes only thread scheduling."""
    with _SWITCH_LOCK:
        if _SWITCH_STATE["users"] == 0:
            saved = sys.getswitchinterval()
            _SWITCH_STATE["saved"] = saved
            if saved > KILL_SWITCH_INTERVAL_S:
                sys.setswitchinterval(KILL_SWITCH_INTERVAL_S)
        _SWITCH_STATE["users"] += 1
    try:
        yield
    finally:
        with _SWITCH_LOCK:
            _SWITCH_STATE["users"] -= 1
            if _SWITCH_STATE["users"] == 0 and _SWITCH_STATE["saved"] is not None:
                sys.setswitchinterval(_SWITCH_STATE["saved"])
                _SWITCH_STATE["saved"] = None


def atomic_small_write(path: Path, data: bytes) -> None:
    """Step 2's critical path (K10): a small owner-only file made durable with the fewest
    syscalls and almost no Python: mkdir, open, write, fsync, close, rename, directory fsync."""
    directory = path.parent
    try:
        os.mkdir(directory, 0o700)
    except FileExistsError:
        pass
    tmp = directory / f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    # O_TRUNC, not O_EXCL: a temp left by a crashed write of the same process and thread ID is
    # reused instead of failing the record; O_NOFOLLOW refuses a planted symlink.
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_CLOEXEC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(tmp, flags, 0o600)
    try:
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view) :]
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    dir_fd = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | os.O_CLOEXEC)
    try:
        os.fsync(dir_fd)
    except OSError as exc:  # some file systems cannot sync a directory; the file itself is synced
        if exc.errno not in (errno.EINVAL, errno.EBADF):
            raise
    finally:
        os.close(dir_fd)


def call_bounded(fn: Callable[[], T], name: str) -> Job[T]:
    """Run one call on its own daemon thread (for reads that must not queue behind writes)."""
    job: Job[T] = Job(fn)
    threading.Thread(target=job.run, name=name, daemon=True).start()
    return job


# --- Production dependencies (14 L80: a missing one is never a silent no-op) ----------------------


@dataclass(frozen=True)
class Dependencies:
    """What the kill path and `stop` use. A None field is missing; `missing` says why."""

    state_store: StateStore | None
    event_sink: EventSink | None
    label_killer: LabelKiller | None
    ledger_reader: LedgerReader | None
    missing: tuple[str, ...] = ()


#: The production factories this package calls in the lead's `sentinel.wiring` (14 L142, L200):
#: (dependency, factory). `open_trace_reader` returns P2-03's SqliteIndex, which serves the
#: LedgerReader (14 L78). `make_label_killer(settings, kill_flag=...)` is requested from the
#: lead: a P2-05a Sandbox built with the refuse-all permit registry (14 L189 N7, L191).
WIRING_FACTORIES: Final = (
    ("state_store", "open_state_store"),
    ("ledger_reader", "open_trace_reader"),
    ("event_sink", "make_event_sink"),
    ("label_killer", "make_label_killer"),
)


def load_dependencies(settings: Any, *, kill_flag: KillFlag) -> Dependencies:
    """Build the production dependencies from the lead's factories. Each missing or failing
    factory is listed in `missing`; nothing is replaced by a fake or a no-op (14 L80)."""
    built: dict[str, Any] = {}
    missing: list[str] = []
    try:
        wiring = importlib.import_module("sentinel.wiring")
    except Exception as exc:
        wiring = None
        missing.append(f"sentinel.wiring not importable: {type(exc).__name__}")
    for part, name in WIRING_FACTORIES:
        factory = getattr(wiring, name, None) if wiring is not None else None
        if factory is None:
            missing.append(f"sentinel.wiring.{name} is not built yet")
            continue
        try:
            if part == "label_killer":
                built[part] = factory(settings, kill_flag=kill_flag)
            else:
                built[part] = factory(settings)
        except Exception as exc:
            missing.append(f"{name}: {type(exc).__name__}: {clean_text(str(exc), 200)}")
    return Dependencies(
        state_store=built.get("state_store"),
        event_sink=built.get("event_sink"),
        label_killer=built.get("label_killer"),
        ledger_reader=built.get("ledger_reader"),
        missing=tuple(missing),
    )


# --- Event drafts -----------------------------------------------------------------------------------


def kill_record_for(request: KillRequest) -> KillSwitchRecord:
    """The persisted kill record (scope, reason, actor, channel, time; 04 §7 step 2)."""
    return KillSwitchRecord(
        scope=request.scope,
        run_id=request.run_id,
        engaged=True,
        reason=request.reason,
        actor=request.actor,
        channel=request.channel,
        engaged_at=ns_to_datetime(request.requested_at_ns),
    )


def scope_label(request: KillRequest) -> str:
    if request.run_id is not None:
        return f"run {request.run_id}"
    return f"global ({request.containers.value})"


def kill_requested_draft(request: KillRequest, *, origin: str) -> EventDraft:
    payload = KillRequestedData(
        channel=request.channel,
        scope=request.scope,
        run_id=request.run_id,
        containers=request.containers,
        actor=request.actor,
        reason=request.reason,
        requested_at=ns_to_datetime(request.requested_at_ns),
        request_id=request.request_id,
    )
    return EventDraft(
        scope=EventScope.SYSTEM,
        type=EventType.KILL_REQUESTED,
        actor=request.actor,
        summary=clean_text(
            f"kill requested via {request.channel.value} ({origin}); scope {scope_label(request)}",
            300,
        ),
        data=payload.model_dump(mode="json"),
    )


def kill_acknowledged_draft(*, persisted: bool, latency_ms: int, origin: str) -> EventDraft:
    payload = KillAcknowledgedData(record_persisted=persisted, latency_ms=latency_ms)
    state = "persisted" if persisted else "NOT persisted"
    return EventDraft(
        scope=EventScope.SYSTEM,
        type=EventType.KILL_ACKNOWLEDGED,
        actor=Actor.SYSTEM,
        summary=f"kill acknowledged ({origin}): kill record {state}",
        data=payload.model_dump(mode="json"),
    )


def kill_completed_draft(
    *,
    steps: tuple[KillStepTiming, ...],
    containers: LabelKillReport | None,
    measured_how: str,
    origin: str,
    request: KillRequest | None = None,
    instance_id: str | None = None,
) -> EventDraft:
    payload = KillCompletedData(
        backend="docker",
        steps=steps,
        containers_killed=containers.killed if containers else (),
        containers_remaining=containers.remaining if containers else (),
        measured_how=clean_text(measured_how, _MEASURED_HOW_MAX),
        # KS-I6 as fields (contract A2; P4-10a item 7): None only where this writer does not
        # know the value, never a guess.
        channel=request.channel if request is not None else None,
        scope=request.scope if request is not None else None,
        run_id=request.run_id if request is not None else None,
        instance_id=instance_id if instance_id else None,
    )
    failed = [s.step for s in steps if not s.ok]

    # KS-I6: channel, scope, instance and the number killed, in the one line the contract has
    # room for until `KillCompletedData` carries them as fields (requested from the lead).
    # RT-AUD-03: only this path's kills are counted (and named in `containers_killed`); the
    # containers someone else removed first are counted as already gone.
    def line(short: bool) -> str:
        facts = ""
        if request is not None:
            facts = (
                f"; via {request.channel.value}; scope {scope_label(request)}; "
                f"instance {instance_id or 'unknown'}; {container_counts(containers, short=short)}"
            )
        return f"kill completed ({origin}){facts}" + (
            f"; failed steps: {', '.join(failed)}" if failed else ""
        )

    summary = line(short=False)
    if len(summary) > _SUMMARY_MAX:
        summary = line(short=True)  # every failed step stays in the line
    return EventDraft(
        scope=EventScope.SYSTEM,
        type=EventType.KILL_COMPLETED,
        actor=Actor.SYSTEM,
        summary=clean_text(summary, _SUMMARY_MAX),
        data=payload.model_dump(mode="json"),
    )


def write_event(event_sink: EventSink, draft: EventDraft) -> WriteResult | None:
    """The sink never raises by contract; a raising sink counts as not persisted."""
    try:
        return event_sink.write(draft)
    except Exception:
        return None


def _persisted(result: WriteResult | None) -> bool:
    return result is not None and result.persisted


def write_status(result: WriteResult | None) -> str:
    """One of "persisted", "deferred" (queued in order for a bounded retry: pending, never a
    failure; contract A7) or "failed" (a raising sink, None, included)."""
    if result is None:
        return "failed"
    if result.persisted:
        return "persisted"
    if getattr(result, "deferred", False):
        return "deferred"
    return "failed"


# --- The kill path ------------------------------------------------------------------------------------


class _MarkerClear:
    """This kill's in-progress marker is removed once the kill is finished, whenever its file
    lands (P4-02r K3): a file job that missed the 200 ms bound still lands later, and the one
    of the two (the file job, the finished kill) that comes last removes it. Never blocks."""

    __slots__ = ("_files_done", "_finished", "_lock", "_unlink")

    def __init__(self, unlink: Callable[[], None]) -> None:
        self._lock = threading.Lock()
        self._unlink = unlink
        self._files_done = False
        self._finished = False

    def files_done(self) -> None:
        """The file job ended (written or failed): nothing more can land."""
        with self._lock:
            self._files_done = True
            go = self._finished
        if go:
            self._unlink()

    def finish(self) -> None:
        """The kill is finished: kill.completed and the durable record are persisted."""
        with self._lock:
            self._finished = True
            go = self._files_done
        if go:
            self._unlink()


@dataclass
class _RecordStep:
    persisted: bool = False
    error: str = ""
    persisted_mono_ns: int | None = None
    requested_written: bool = False
    acknowledged_written: bool = False
    #: `write_status` of kill.requested and kill.acknowledged (a deferred one is pending).
    requested_status: str = "failed"
    acknowledged_status: str = "failed"


class KillPath:
    """The seven steps, run on the kill thread (04 §7; 03 §3.2). One instance per kill switch."""

    def __init__(
        self,
        *,
        flag: KillFlag,
        state_store: StateStore,
        event_sink: EventSink,
        label_killer: LabelKiller,
        ledger_reader: LedgerReader,
        report_dir: Path,
        writer: OrderedWriter,
        origin: str = "kill thread",
        children: ProcessGroupRegistry | None = None,
        worktree_root: Path | None = None,
        stop_file: Path | None = None,
        instance_id: str | None = None,
        inflight: InFlightRegistry | None = None,
    ) -> None:
        self._flag = flag
        self._state_store = state_store
        self._event_sink = event_sink
        self._label_killer = label_killer
        self._ledger_reader = ledger_reader
        self._report_dir = report_dir
        self._writer = writer
        self._origin = origin
        self._children = children
        self._worktree_root = worktree_root
        #: The instance STOP file: its directory holds the per-run requests and the marker.
        self._stop_file = stop_file
        self._instance_id = instance_id
        #: The gate registers each executing call here (M4; L-I35); None: no fate list.
        self._inflight = inflight

    # Step 1 ------------------------------------------------------------------------------------

    def close_gate(
        self,
        runs: Sequence[RunRegistration],
        reason: str,
        *,
        scope: KillScope = KillScope.GLOBAL,
    ) -> int:
        """Step 1: engage the flag (global kill only), cancel the affected runs' tokens. No
        I/O (04 §7); the token's callbacks only signal (P2-02 CancellationToken). A run kill
        passes only its own run and leaves the flag and the parse-child registry as they are.
        Returns the monotonic time."""
        if scope is KillScope.GLOBAL:
            self._flag.engage()
            if self._children is not None:
                self._children.close()  # later parse children are refused (04 §7 step 4)
        for run in runs:
            run.token.cancel(reason)
        return time.monotonic_ns()

    # Steps 2-7 ---------------------------------------------------------------------------------

    def execute(
        self,
        request: KillRequest,
        runs: Sequence[RunRegistration],
        *,
        detected_wall_ns: int,
        detected_mono_ns: int,
        gate_closed_mono_ns: int | None = None,
        gate_closing_mono_ns: int | None = None,
    ) -> KillOutcome:
        if request.is_run_kill:
            # A run kill acts on its own run only, whatever else is registered (L-I28).
            runs = tuple(r for r in runs if r.run_id == request.run_id)
        if gate_closed_mono_ns is None:
            closing = time.monotonic_ns()
            gate_closed_mono_ns = self.close_gate(
                runs, f"kill switch: {request.channel.value}", scope=request.scope
            )
            if gate_closing_mono_ns is None or closing < gate_closing_mono_ns:
                gate_closing_mono_ns = closing
        outcome = KillOutcome(
            request=request,
            detected_wall_ns=detected_wall_ns,
            detected_mono_ns=detected_mono_ns,
            gate_closed_mono_ns=gate_closed_mono_ns,
            gate_closing_mono_ns=gate_closing_mono_ns,
            instance_id=self._instance_id,
        )
        if self._inflight is not None:  # no I/O: a copy under the registry's lock
            # The window opens at the request (on the monotonic clock), so a call that ended
            # between the request and the close is `finished_before_kill` (L-I35).
            requested_mono = detected_mono_ns - max(0, detected_wall_ns - request.requested_at_ns)
            outcome.pending_snapshot = self._inflight.snapshot(
                {request.run_id} if request.run_id else None,
                since_mono_ns=min(requested_mono, gate_closed_mono_ns),
            )
        outcome.steps["gate_closed"] = StepResult(
            "gate_closed",
            gate_closed_mono_ns,
            True,
            f"request seen at {outcome.seen_ms} ms via {request.channel.value}",
        )
        with fast_gil_handoff():
            step2 = self._guarded(outcome, "record_persisted", self._step2, outcome, runs)
            record_job, marker = step2 if step2 is not None else (None, None)
            self._guarded(outcome, "tasks_cancelled", self._step3, outcome, runs)
            self._guarded(outcome, "containers_killed", self._step4, outcome, runs)
            budget_end = time.monotonic_ns() + int(LATER_WRITES_BUDGET_S * 1e9)
            self._guarded(outcome, "in_doubt_reported", self._step5, outcome, runs, budget_end)
            self._guarded(outcome, "runs_cancelled", self._step6, outcome, runs, budget_end)
            self._guarded(
                outcome, "report_written", self._step7, outcome, runs, record_job, budget_end,
                marker,
            )  # fmt: skip
        return outcome

    @staticmethod
    def _guarded(outcome: KillOutcome, step: str, fn: Callable[..., T], *args: Any) -> T | None:
        """Run one step; an unexpected error is recorded and the kill goes on (fail closed: the
        gate stays closed from step 1, 03 §3.2)."""
        try:
            return fn(*args)
        except Exception as exc:
            detail = f"step crashed: {type(exc).__name__}"
            outcome.failures.append(f"{step}: {detail}")
            outcome.steps[step] = StepResult(step, None, False, detail)
            return None

    def _wait(self, job: Job[Any], budget_end: int) -> bool:
        remaining = (budget_end - time.monotonic_ns()) / 1e9
        return job.wait(min(LATER_WRITE_WAIT_S, remaining))

    def _clear_in_progress(self, outcome: KillOutcome) -> None:
        marker = outcome.marker
        if marker is None:
            return
        try:
            os.unlink(marker)
        except FileNotFoundError:
            pass
        except OSError as exc:
            outcome.failures.append(f"step 7: kill-in-progress marker not removed: {exc.strerror}")

    def _record_files(self, request: KillRequest) -> list[tuple[Path, bytes]]:
        """Step 2's small files, rendered on the kill thread so the write job does no Python
        model work: the kill marker (scope, channel, actor, time) and, for a run kill, the
        per-run request when it is not on disk yet (L-I12)."""
        from sentinel.killswitch.stop_request import RunStopContent, run_stop_path, run_stop_present

        if self._stop_file is None:
            raise RuntimeError("no data directory for the kill record")
        files: list[tuple[Path, bytes]] = []
        if request.is_run_kill:
            assert request.run_id is not None
            if not run_stop_present(self._stop_file, request.run_id):
                content = RunStopContent(
                    run_id=request.run_id, requested_at_ns=request.requested_at_ns,
                    channel=request.channel, actor=request.actor,
                )  # fmt: skip
                files.append(
                    (run_stop_path(self._stop_file, request.run_id), content.model_dump_json().encode())
                )
        marker = MarkerContent(
            scope=request.scope, run_id=request.run_id, channel=request.channel,
            actor=request.actor, requested_at_ns=request.requested_at_ns,
        )  # fmt: skip
        path = new_marker_path(self._stop_file.parent, request.requested_at_ns)
        files.append((path, marker.model_dump_json().encode()))
        return files

    def _step2(
        self, outcome: KillOutcome, runs: Sequence[RunRegistration]
    ) -> tuple[Job[_RecordStep], _MarkerClear]:
        """Persist the kill record, then acknowledge (04 §7 step 2). The record is first made
        durable as a small file, with the fewest syscalls and no model work on a thread of its
        own (K10: under GIL contention a SQLite write and the HMAC-chained events took over
        200 ms). The kill is acknowledged on that file, which the next startup re-engages from
        (L-I15, L4) and `refuse_if_stopped` reads. Only then are the SQLite record and
        kill.requested/kill.acknowledged queued, in order, on the ordered writer; step 7 checks
        them and the report names any that did not land (K14)."""
        request = outcome.request
        record = kill_record_for(request)
        requested = kill_requested_draft(request, origin=self._origin)
        outcome.step2_started_mono_ns = time.monotonic_ns()
        files = self._record_files(request)
        # P4-02r K3: the marker's planned path in every case, so a file that lands after the
        # bound is still removed once the kill is finished (`_MarkerClear`).
        outcome.marker = files[-1][0]
        marker = _MarkerClear(lambda: self._clear_in_progress(outcome))
        # P4-02r K4: a run kill's record is its per-run request file (L-I12). It is durable when
        # it was on disk before this kill (then only the marker is written) or once written here.
        run_record = files[0][0] if request.is_run_kill and len(files) > 1 else None
        landed: list[Path] = []

        def write_files() -> None:
            try:
                for path, data in files:
                    atomic_small_write(path, data)
                    landed.append(path)
            finally:
                marker.files_done()

        file_job = call_bounded(write_files, "sentinel-kill-record")
        file_ok = file_job.wait(KILL_RECORD_WAIT_S) and file_job.error is None
        if file_ok:
            outcome.record_persisted = True
            outcome.steps["record_persisted"] = StepResult(
                "record_persisted",
                file_job.finished_mono_ns,
                True,
                "kill record persisted as a small file; the SQLite record, kill.requested and "
                "kill.acknowledged follow in order",
            )
        else:
            if not file_job.done:
                detail = (
                    f"kill record not confirmed within {int(KILL_RECORD_WAIT_S * 1000)} ms; "
                    "the kill went on"
                )
            else:
                detail = f"kill record file not written: {type(file_job.error).__name__}"
            outcome.steps["record_persisted"] = StepResult("record_persisted", None, False, detail)
            outcome.failures.append(f"step 2: {detail}")
        ack_mono = file_job.finished_mono_ns if file_ok else time.monotonic_ns()
        ack_latency = outcome.ms_after_request(ack_mono) or 0

        def persist() -> _RecordStep:
            result = _RecordStep()
            if request.is_run_kill:
                # No SQLite row: the record is the per-run request file. Persisted only when it
                # is on disk (K4); a failure or a late file is named by step 2 already.
                result.persisted = run_record is None or run_record in landed
            else:
                try:
                    self._state_store.engage_kill(record)
                    result.persisted = True
                except Exception as exc:
                    result.error = f"SQLite kill record not persisted: {type(exc).__name__}"
            result.persisted_mono_ns = time.monotonic_ns()
            result.requested_status = write_status(write_event(self._event_sink, requested))
            result.requested_written = result.requested_status == "persisted"
            ack = kill_acknowledged_draft(
                persisted=file_ok, latency_ms=ack_latency, origin=self._origin
            )
            result.acknowledged_status = write_status(write_event(self._event_sink, ack))
            result.acknowledged_written = result.acknowledged_status == "persisted"
            return result

        return self._writer.submit(persist), marker

    def _step3(self, outcome: KillOutcome, runs: Sequence[RunRegistration]) -> None:
        outcome.step3_started_mono_ns = time.monotonic_ns()
        errors = []
        signalled = 0
        ended = 0
        for run in runs:
            if run.cancel_tasks is None:
                continue
            try:
                run.cancel_tasks()
                signalled += 1
            except RuntimeError as exc:
                if str(exc) == _LOOP_CLOSED:
                    # P4-02b F1 / RT-OPS-04: the run's loop has closed, so its tasks have
                    # ended: nothing is left to cancel, which is not a failed step.
                    ended += 1
                    continue
                errors.append(f"{run.run_id}: {type(exc).__name__}")
            except Exception as exc:
                errors.append(f"{run.run_id}: {type(exc).__name__}")
        detail = f"{signalled} run(s) signalled; never awaited"
        if ended:
            detail += f"; {ended} run(s) already ended (event loop closed)"
        if errors:
            detail = f"cancel signal failed for {', '.join(errors)}"
            outcome.failures.append(f"step 3: {detail}")
        outcome.steps["tasks_cancelled"] = StepResult(
            "tasks_cancelled", time.monotonic_ns(), not errors, detail
        )

    def _step4(self, outcome: KillOutcome, runs: Sequence[RunRegistration] = ()) -> None:
        # Sweep at least LABEL_KILL_ATTEMPTS times, then keep sweeping with a short backoff until
        # no labelled container remains or LABEL_KILL_DEADLINE_S passes (L210). Under host load
        # a container that is already being removed can still be listed for a moment, so two
        # back-to-back sweeps could report a false "remaining".
        request = outcome.request
        host_error = ""
        try:
            # Host git processes (the local push, fetches, reads) and GitHub requests in flight:
            # every one for a global kill, the run's own for a run kill (P4-10a; K15; 16 L-K14
            # KILL-5), with what the runs' tokens already stopped at step 1 (R2-M1).
            from sentinel.killswitch.children import host_processes

            if request.is_run_kill:
                assert request.run_id is not None
                outcome.host_killed = host_processes().kill_run(request.run_id)
            else:
                outcome.host_killed = host_processes().kill_all(r.run_id for r in runs)
        except Exception as exc:
            host_error = f"host processes not killed: {type(exc).__name__}"
        if self._children is not None and not request.is_run_kill:
            try:
                outcome.children_killed = self._children.kill_all()
            except Exception as exc:
                outcome.failures.append(f"step 4: parse children not killed: {type(exc).__name__}")
        report: LabelKillReport | None = None
        error = ""
        deadline = time.monotonic() + LABEL_KILL_DEADLINE_S
        sweeps = 0
        delay = 0.05
        while True:
            sweeps += 1
            try:
                if request.is_run_kill:  # `sentinel.run=<id>` only (L-I28)
                    swept = self._label_killer.kill_by_label(ContainerScope.RUN, request.run_id)
                else:
                    swept = self._label_killer.kill_by_label(request.containers)
                error = ""
            except Exception as exc:
                error = f"label kill failed: {type(exc).__name__}"
            else:
                # A non-report answer crashes the step on purpose (reported as "step crashed").
                # Every sweep's kills are kept (RT-AUD-03); `remaining` is the last sweep's.
                report = merge_sweeps(report, swept)
                if not report.remaining:
                    break
            if sweeps >= LABEL_KILL_ATTEMPTS and time.monotonic() >= deadline:
                break
            time.sleep(delay)
            delay = min(delay * 2, 0.5)
        if report is not None:
            # Review H1: what the runs' own sandbox removed because step 1 cancelled their
            # tokens is this kill's kill, never "already gone".
            since = outcome.gate_closing_mono_ns
            report = with_sandbox_stops(
                report,
                [r.run_id for r in runs],
                outcome.gate_closed_mono_ns if since is None else since,
            )
        outcome.containers = report
        ok = report is not None and not report.remaining and not error and not host_error
        if ok and report is not None:
            detail = (
                f"{container_counts(report)}; remaining 0 ({report.scope.value}); "
                f"parse process groups killed {len(outcome.children_killed)}; "
                f"host processes and requests stopped {len(outcome.host_killed)}"
            )
        elif report is not None and report.remaining:
            detail = f"{len(report.remaining)} container(s) remain after {sweeps} sweeps"
        else:
            detail = error or host_error or "label kill failed"
        if not ok:
            outcome.failures.append(f"step 4: {detail}")
        outcome.steps["containers_killed"] = StepResult(
            "containers_killed", time.monotonic_ns() if ok else None, ok, detail
        )

    def _step5(
        self, outcome: KillOutcome, runs: Sequence[RunRegistration], budget_end: int
    ) -> None:
        request = outcome.request
        affected = sorted({r.run_id for r in runs} | ({request.run_id} if request.run_id else set()))
        committed = call_bounded(
            lambda: committed_entries(self._ledger_reader, affected), "sentinel-kill-ledger-done"
        )
        read = call_bounded(
            lambda: open_intents_as_in_doubt(self._ledger_reader), "sentinel-kill-ledger-read"
        )
        if not read.wait(LEDGER_READ_WAIT_S) or read.error is not None or read.result is None:
            why = "timed out" if not read.done else type(read.error).__name__
            detail = f"ledger not read ({why}); open intents unknown"
            outcome.failures.append(f"step 5: {detail}")
            outcome.steps["in_doubt_reported"] = StepResult(
                "in_doubt_reported", None, False, detail
            )
            outcome.committed = None
            return
        in_doubt = read.result
        if request.is_run_kill:  # a run kill reports its own run's open intents only
            in_doubt = tuple(e for e in in_doubt if e.run_id == request.run_id)
        outcome.in_doubt = in_doubt
        if committed.wait(max(0.0, LEDGER_READ_WAIT_S / 2)) and committed.error is None:
            outcome.committed = committed.result
        else:
            outcome.committed = None
            outcome.failures.append("step 5: COMMITTED entries not read; done actions unknown")
        drafts = [in_doubt_draft(entry) for entry in outcome.in_doubt]
        jobs = [
            self._writer.submit(lambda d=draft: write_event(self._event_sink, d))
            for draft in drafts
        ]
        confirmed = sum(1 for job in jobs if self._wait(job, budget_end) and _persisted(job.result))
        ok = confirmed == len(jobs)
        detail = f"{len(jobs)} entr(ies) reported IN_DOUBT"
        if not ok:
            detail += f"; {len(jobs) - confirmed} ledger.in_doubt event(s) not confirmed"
            outcome.failures.append(f"step 5: {detail}")
        outcome.steps["in_doubt_reported"] = StepResult(
            "in_doubt_reported", time.monotonic_ns() if ok else None, ok, detail
        )

    def _step6(
        self, outcome: KillOutcome, runs: Sequence[RunRegistration], budget_end: int
    ) -> None:
        results = []
        for run in runs:
            try:
                state: RunState | None = run.current_state()
            except Exception:
                state = None
            if state is RunState.ENDED:
                results.append(
                    RunCancelResult(run.run_id, run.provenance, state, False, "already ended")
                )
                continue
            drafts = []
            if state is not None:
                drafts.append(
                    EventDraft(
                        scope=EventScope.RUN,
                        run_id=run.run_id,
                        state=state,
                        type=EventType.STATE_TRANSITION,
                        actor=Actor.SYSTEM,
                        summary=f"{state.value} -> ENDED: kill switch",
                        data=StateTransitionData(
                            from_state=state, to_state=RunState.ENDED, guard="kill switch (ST-12)"
                        ).model_dump(mode="json"),
                    )
                )
            drafts.append(
                EventDraft(
                    scope=EventScope.RUN,
                    run_id=run.run_id,
                    state=RunState.ENDED,
                    type=EventType.RUN_OUTCOME,
                    actor=Actor.SYSTEM,
                    summary="run CANCELLED by the kill switch (ST-12)",
                    data=RunOutcomeData(
                        outcome=Outcome.CANCELLED, reason=ReasonCode.ST_12, rule_ids=("POL-18",)
                    ).model_dump(mode="json"),
                )
            )
            jobs = [
                self._writer.submit(lambda d=draft: write_event(self._event_sink, d))
                for draft in drafts
            ]
            for job in jobs:
                self._wait(job, budget_end)
            last = jobs[-1].result if jobs[-1].done else None
            if _persisted(last):
                results.append(
                    RunCancelResult(run.run_id, run.provenance, state, True, "CANCELLED")
                )
            elif last is not None and last.error_class == "trace_closed":
                # The run reached another terminal outcome first; CANCELLED never overwrites it.
                results.append(
                    RunCancelResult(run.run_id, run.provenance, state, False, "already ended")
                )
            else:
                why = "not confirmed" if last is None else f"failed ({last.error_class})"
                results.append(
                    RunCancelResult(run.run_id, run.provenance, state, False, f"run.outcome {why}")
                )
        outcome.runs = tuple(results)
        failed = [r for r in results if not r.outcome_written and r.detail != "already ended"]
        ok = not failed
        detail = f"{sum(r.outcome_written for r in results)} run(s) CANCELLED"
        if failed:
            detail += "; " + ", ".join(f"{r.run_id}: {r.detail}" for r in failed)
            outcome.failures.append(f"step 6: {detail}")
        outcome.steps["runs_cancelled"] = StepResult(
            "runs_cancelled", time.monotonic_ns() if ok else None, ok, detail
        )

    def _kept_worktrees(self, runs: Sequence[RunRegistration]) -> tuple[str, ...]:
        """The affected runs' worktree directories that still exist. A killed run's worktree
        is kept (14 L130: `release` needs a permit and the gate is closed); computed from the
        settings' worktree root, with no new exempt method (R1b-07)."""
        if self._worktree_root is None:
            return ()
        kept = []
        for run in runs:
            path = self._worktree_root / f"{KEPT_WORKTREE_PREFIX}{run.run_id}"
            if os.path.lexists(path):
                kept.append(str(path))
        return tuple(kept)

    def _check_record_job(
        self, outcome: KillOutcome, record_job: Job[_RecordStep] | None, budget_end: int
    ) -> None:
        """Step 2's SQLite record and events, written after the file (K14: a failed or slow
        record is named in the report; the kill never waited on it).

        P4-02r K1 (P4-10a item 6): a SQLite record, kill.requested or kill.acknowledged that
        FAILED fails step 2 (`record_persisted` not ok, so `ok` is False and kill.completed lists
        the step); the step keeps the time of the durable small-file record. A write that is
        still queued, or that the audit writer DEFERRED for a busy trace lock (contract A7), is
        pending: it lands in order, so it is named, never counted as failed. The record job is
        first in the writer's queue, so it gets the rest of the later-writes budget."""
        remaining = max(0.0, (budget_end - time.monotonic_ns()) / 1e9)
        landed = record_job is not None and record_job.wait(remaining)
        result = record_job.result if landed and record_job is not None else None
        if result is None:
            outcome.record_events_persisted = None  # pending: still queued in order
            outcome.failures.append(
                "step 2: the SQLite kill record, kill.requested and kill.acknowledged were not "
                "confirmed in time (still queued in order)"
            )
            return
        failed = [result.error] if result.error else []
        pending: list[str] = []
        for name, status in (
            ("kill.requested", result.requested_status),
            ("kill.acknowledged", result.acknowledged_status),
        ):
            if status == "failed":
                failed.append(f"{name} not persisted")
            elif status == "deferred":
                pending.append(f"{name} deferred (trace lock busy; queued in order)")
        step = outcome.steps.get("record_persisted")
        if failed:
            outcome.record_events_persisted = False
            outcome.failures.append("step 2: " + "; ".join([*failed, *pending]))
            outcome.steps["record_persisted"] = StepResult(
                "record_persisted",
                step.mono_ns if step is not None else None,
                False,
                (f"{step.detail}; " if step is not None else "") + "FAILED: " + "; ".join(failed),
            )
            return
        if pending:
            outcome.record_events_persisted = None
            if step is not None:
                step.detail += "; pending: " + "; ".join(pending)
            return
        outcome.record_events_persisted = True
        if step is not None and not outcome.request.is_run_kill:  # a run kill has no SQLite row
            at = outcome.ms_after_request(result.persisted_mono_ns)
            step.detail += f"; SQLite record at {at} ms"

    def _settle_pending(self, outcome: KillOutcome, budget_end: int) -> None:
        """Give the calls in flight at the close a short bounded time to end, then record one
        fate each (L-I35). The registry is in memory, so this never waits on a disk."""
        registry, snapshot = self._inflight, outcome.pending_snapshot
        if registry is None or not snapshot:
            return
        ids = [record.call_id for record in snapshot]
        deadline = min(time.monotonic_ns() + int(PENDING_SETTLE_S * 1e9), budget_end)
        while registry.any_running(ids) and time.monotonic_ns() < deadline:
            time.sleep(0.01)
        latest = [registry.current(record.call_id) or record for record in snapshot]
        outcome.pending = tuple(
            (record, fate_of(record, outcome.gate_closed_mono_ns)) for record in latest
        )

    def _step7(
        self,
        outcome: KillOutcome,
        runs: Sequence[RunRegistration],
        record_job: Job[_RecordStep] | None,
        budget_end: int,
        marker: _MarkerClear | None = None,
    ) -> None:
        self._check_record_job(outcome, record_job, budget_end)
        outcome.kept_worktrees = self._kept_worktrees(runs)
        self._settle_pending(outcome, budget_end)
        # The system-trace head after this kill's own records, read on the ordered writer thread
        # (so it follows them) and bounded like every later write: an anchor that
        # `trace verify --system` checks (14 L184; P2-12b C-02). Unknown is said, never guessed.
        head_job = self._writer.submit(lambda: self._event_sink.head(EventScope.SYSTEM))
        system_head = head_job.result if self._wait(head_job, budget_end) else None
        text = render_report(outcome, system_head=system_head)
        path: Path | None = None
        try:
            path = write_report_file(self._report_dir, text)
            report_mono: int | None = time.monotonic_ns()
            detail = f"plain-text report {path.name}"
        except OSError as exc:
            report_mono = None
            detail = f"report file not written: {type(exc).__name__}"
            outcome.failures.append(f"step 7: {detail}")
        outcome.report_path, outcome.report_text = path, text
        outcome.steps["report_written"] = StepResult(
            "report_written", report_mono, report_mono is not None, detail
        )
        completed = kill_completed_draft(
            steps=outcome.timings(),
            containers=outcome.containers,
            measured_how=measured_how(outcome),
            origin=self._origin,
            request=outcome.request,
            instance_id=self._instance_id,
        )
        job = self._writer.submit(lambda: write_event(self._event_sink, completed))

        def clear_marker() -> None:
            # Only a kill whose kill.completed is persisted is finished (L-I15). Queued after it
            # on the ordered writer, so a write that missed the bound still clears the marker
            # once it lands; otherwise the marker stays and the next startup finishes the kill.
            # A global kill also needs its SQLite record: until then the marker is its durable
            # record (startup re-engages it, KS-I5). A run kill's record is its per-run request,
            # written before the marker in the same job. A marker file that lands after this
            # is removed when it lands (P4-02r K3).
            record = record_job.result if record_job is not None and record_job.done else None
            recorded = record is not None and (record.persisted or outcome.request.is_run_kill)
            if marker is not None and job.done and _persisted(job.result) and recorded:
                marker.finish()

        clear_job = self._writer.submit(clear_marker)
        landed = self._wait(job, budget_end)
        status = write_status(job.result) if landed else "pending"
        outcome.completed_event_written = status == "persisted"
        outcome.completed_event_deferred = status == "deferred"
        if status == "persisted":
            self._wait(clear_job, budget_end)
        elif status != "deferred":  # a deferred write is pending, in order (contract A7)
            outcome.failures.append("step 7: kill.completed not confirmed")
        digest = sha256_hex(text.encode("utf-8"))
        for run in runs:
            result = next((r for r in outcome.runs if r.run_id == run.run_id), None)
            if result is None or result.detail == "already ended":
                continue  # a run that ended on its own keeps its outcome and its closed trace
            if not result.outcome_written and not result.detail.endswith("not confirmed"):
                continue  # run.outcome was refused: the trace is not closed over it
            # Persisted, or still queued behind a slow writer: these follow it in order.
            written = EventDraft(
                scope=EventScope.RUN,
                run_id=run.run_id,
                state=RunState.ENDED,
                type=EventType.REPORT_WRITTEN,
                actor=Actor.SYSTEM,
                summary="CANCELLED kill report written",
                data={
                    "kind": "kill_report",
                    "file": path.name if path else None,
                    "sha256": digest,
                },
            )
            jobs = [
                self._writer.submit(lambda d=written: write_event(self._event_sink, d)),
                self._writer.submit(
                    lambda r=run.run_id: self._event_sink.close_run(r, Outcome.CANCELLED)
                ),
            ]
            for item in jobs:
                if not (self._wait(item, budget_end) and _persisted(item.result)):
                    outcome.failures.append(f"step 7: {run.run_id}: trace write not confirmed")


# --- Report -------------------------------------------------------------------------------------------


def measured_how(outcome: KillOutcome) -> str:
    provenances = sorted({r.provenance.value for r in outcome.runs}) or ["no run"]
    return (
        f"request time from {outcome.request.time_source}; seen on the wall clock; later steps on "
        f"the monotonic clock; ms after the request; runs: {'/'.join(provenances)}"
    )


def system_head_line(head: object) -> str:
    """The report line that anchors the system trace's head (14 L184; P2-12b C-02).

    `head` is the sink's `TraceHead` for the system trace, read after this kill's records; the
    hash is the event's own HMAC chain hash, so `trace verify --system` can check that the head
    is an event of the system trace. Anything else is reported as unknown."""
    seq = getattr(head, "seq", None)
    digest = getattr(head, "hash", None)
    if (
        isinstance(seq, int)
        and seq > 0
        and isinstance(digest, str)
        and len(digest) == 64
        and all(c in "0123456789abcdef" for c in digest)
    ):
        return f"system trace head: seq {seq} hash {digest}"
    return "system trace head: unknown (not read within the bound)"


def render_report(outcome: KillOutcome, *, system_head: object = None) -> str:
    """The plain-text CANCELLED kill report (02 §5: latency, interrupted work, side effects),
    with the system-trace head as an anchor for `trace verify --system` (14 L184)."""
    request = outcome.request
    lines = [
        "SENTINEL kill report (v2)",
        "outcome: CANCELLED (ST-12)",
        f"channel: {request.channel.value}; actor: {request.actor.value}; scope: "
        f"{scope_label(request)}; containers: {request.containers.value}",
        f"backend: docker; instance: {outcome.instance_id or 'unknown'}",
        "reason: in kill.requested in the system trace (redacted by the event sink, L64)",
        f"requested at: {ns_to_datetime(request.requested_at_ns).isoformat()} "
        f"(from {request.time_source})",
        f"measured how: {measured_how(outcome)}",
        system_head_line(system_head),
        "",
        "runs:",
    ]
    if not outcome.runs:
        lines.append("  none registered in this process")
    for run in outcome.runs:
        state = run.from_state.value if run.from_state else "unknown"
        lines.append(f"  {run.run_id} [{run.provenance.value}] from {state}: {run.detail}")
    lines += ["", "latency per step (ms after the request; '-' = not completed):"]
    lines.append(f"  {'request seen':<20} {outcome.seen_ms}")
    for timing in outcome.timings():
        if timing.step == "report_written":
            lines.append(f"  {'report_written':<20} (this file; see kill.completed)")
            continue
        at = "-" if timing.at_ms is None else str(timing.at_ms)
        mark = "ok" if timing.ok else "FAILED"
        lines.append(f"  {timing.step:<20} {at:<6} {mark}  {timing.detail}")
    containers = outcome.containers
    lines += [
        "",
        f"containers: {container_counts(containers)}"
        if containers is not None
        else "containers: unknown (label kill failed)",
        "containers killed: "
        + (", ".join(containers.killed) if containers and containers.killed else "none"),
        f"containers {ALREADY_GONE}: "
        + (
            ", ".join(containers.already_gone) if containers and containers.already_gone else "none"
        ),
        "containers remaining: "
        + (
            ", ".join(containers.remaining)
            if containers and containers.remaining
            else ("unknown (label kill failed)" if containers is None else "none")
        ),
        "",
        "side effects (ledger INTENT without COMMITTED, reported IN_DOUBT; not checked against the forge, D12):",
    ]
    if (
        outcome.steps.get("in_doubt_reported")
        and not outcome.steps["in_doubt_reported"].ok
        and not outcome.in_doubt
    ):
        lines.append("  unknown: the ledger could not be read")
    elif not outcome.in_doubt:
        lines.append("  none")
    for entry in outcome.in_doubt:
        lines.append(
            f"  {entry.run_id} {entry.action.value} {clean_text(entry.target, 200)} "
            f"key {clean_text(entry.idempotency_key, 120)}"
        )
    lines += [
        "",
        "done before the kill (ledger COMMITTED, accepted remotely; KS-I4). Compensation runs "
        "only on a human command (03 §9) and is never run by SENTINEL:",
    ]
    if outcome.committed is None:
        lines.append("  unknown: the ledger could not be read")
    elif not outcome.committed:
        lines.append("  none")
    for entry in outcome.committed or ():
        ref = f" ({clean_text(entry.external_ref, 200)})" if entry.external_ref else ""
        lines.append(
            f"  {entry.run_id} {entry.action.value} {clean_text(entry.target, 200)}{ref}: DONE"
        )
        lines.append(f"    compensation: {clean_text(compensation_for(entry), 300)}")
    lines += [
        "",
        "calls pending at the close, one fate each (L-I35; R-16: cancelled, not finished):",
    ]
    for record, fate in outcome.pending:
        lines.append(
            f"  {record.run_id} {clean_text(record.action, 60)} ({record.kind.value}): "
            f"{fate.value}"
        )
    if not outcome.pending:
        lines.append("  none in flight")
    lines.append(
        "  calls refused after the close: POL-18 at gate step 2 or 7 in the run's trace "
        "(not_started, L63)"
    )
    lines += ["", "parse children killed (process groups, 04 §7 step 4):"]
    lines += [f"  {clean_text(c, 200)}" for c in outcome.children_killed] or ["  none"]
    lines += [
        "",
        "host processes and outbound requests stopped (each line says what was confirmed; a "
        "forge effect in flight stays IN_DOUBT above):",
    ]
    lines += [f"  {clean_text(c, 200)}" for c in outcome.host_killed] or ["  none"]
    lines += ["", "kept worktrees (inert files, kept after the kill; 14 L130):"]
    for path in outcome.kept_worktrees:
        lines.append(f"  {clean_text(path, 400)}")
        lines.append(
            "    WARNING: do not run git, or a git-aware shell prompt or tool, inside it: the "
            "files came from the repository and may carry git configuration (R1b-01, R1b-07)"
        )
    if not outcome.kept_worktrees:
        lines.append("  none")
    lines += ["", "failures:"]
    lines += [f"  {clean_text(f, 300)}" for f in outcome.failures] or ["  none"]
    lines.append("")
    return "\n".join(lines)


def write_report_file(report_dir: Path, text: str) -> Path:
    """Write the report atomically, owner-only (03 §10 data directory rules)."""
    report_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    final = report_dir / f"kill-{stamp}-{secrets.token_hex(4)}.txt"
    fd, tmp = tempfile.mkstemp(dir=report_dir, prefix=".kill-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(text.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, final)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return final
