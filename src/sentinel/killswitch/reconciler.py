# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Minimal IN_DOUBT reporting (kill-path step 5) and the startup sweep (P2-16, v0).

Sources: 04 §7 (step 5, "Startup (same reconciler)", KS-I4); 03 §3.2 (Reconciler); 00 D12;
REG T-25; 13 §2 L29, L61; 14 L78, L139, L189 N7.

- Every ledger entry whose latest status is INTENT with no COMMITTED is *reported* IN_DOUBT
  as a `ledger.in_doubt` event in the system trace. Nothing is checked against the forge and
  nothing is claimed as done or undone (D12: the automatic forge check is P1; KS-I4).
- `reconcile_startup` is the same reconciler before work is accepted: it reaps this instance's
  labelled containers through the permit-exempt `reap_startup` (13 §2 L18), reports IN_DOUBT
  and records whether the global kill is still engaged.

P4-02 (16 L-I10, L-I11, L-I15, L-I39, L-I50; 15 L-G29; K06, K12): `run_startup` is the one
startup sequence. Holding the data directory's runner lock, before any work is accepted, it
- reaps every container labelled `sentinel.instance=<this instance>` (never another's, L-I28);
- finishes a kill that a dead process left unfinished (its in-progress marker): the reaping,
  the IN_DOUBT report and the run recovery below are that kill's missing steps; it then
  writes the kill's `kill.completed` and clears the marker (L-I15);
- reports every INTENT without COMMITTED as IN_DOUBT; keeps a persisted global kill engaged;
- calls `recover_interrupted(run_id, reaped)` (P4-05's function, behind `StartupRuns`, L-I50)
  for each admitted run left non-terminal, which writes INTERRUPTED and frees its claim; a
  QUEUED run stays QUEUED, except under a persisted global kill, a STOP file or its own
  per-run kill request, where it is CANCELLED (15 L-G29; KS-I5);
- writes `startup.reconciled` with the counts (L61).
"""

from __future__ import annotations

import os
import secrets
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from pydantic import Field, ValidationError

from sentinel.domain.common import Actor, ContractModel, utc_now
from sentinel.domain.events import (
    EventDraft,
    EventScope,
    EventSink,
    EventType,
    KillStepTiming,
    LedgerEventData,
    StartupReconciledData,
    WriteResult,
)
from sentinel.domain.evidence import LedgerAction, LedgerEntry, LedgerReader, LedgerStatus
from sentinel.domain.grammars import Ulid
from sentinel.domain.run import KillChannel, KillScope, KillSwitchRecord, RunState, StateStore
from sentinel.domain.sandbox import LabelKillReport
from sentinel.killswitch.runner_lock import RunnerLock, acquire_runner_lock


class StartupReaper(Protocol):
    """The permit-exempt startup sweep of the Sandbox (13 §2 L18; 14 L139)."""

    def reap_startup(self) -> LabelKillReport: ...


def as_in_doubt(entry: LedgerEntry) -> LedgerEntry:
    """The entry as reported: status IN_DOUBT, everything else unchanged (D12; KS-I4)."""
    data = entry.model_dump()
    data["status"] = LedgerStatus.IN_DOUBT
    data["updated_at"] = utc_now()
    return LedgerEntry.model_validate(data)


def open_intents_as_in_doubt(ledger_reader: LedgerReader) -> tuple[LedgerEntry, ...]:
    """Every entry the reader lists as INTENT without COMMITTED, as an IN_DOUBT copy. Nothing
    it returns is filtered out. A read failure propagates: the caller reports that the check
    could not be made, never that nothing is in doubt."""
    return tuple(as_in_doubt(entry) for entry in ledger_reader.open_intents())


def committed_entries(
    ledger_reader: LedgerReader, run_ids: Sequence[str]
) -> tuple[LedgerEntry, ...]:
    """The entries of these runs whose latest status is COMMITTED: external actions already
    accepted, reported as done (KS-I4). A read failure propagates (never "nothing done")."""
    found: list[LedgerEntry] = []
    for run_id in run_ids:
        found.extend(
            e for e in ledger_reader.entries_for_run(run_id) if e.status is LedgerStatus.COMMITTED
        )
    return tuple(found)


def compensation_for(entry: LedgerEntry) -> str:
    """The compensation a human may run for a COMMITTED action (03 §9; D12). Text only: the
    kill path never runs it, and nothing is claimed as undone."""
    ref = entry.external_ref or entry.target
    if entry.action is LedgerAction.OPEN_PR:
        return f"close the pull request {ref}, then delete its branch"
    if entry.action is LedgerAction.PUSH_BRANCH:
        return f"delete the pushed branch {entry.target}"
    return f"delete the reply draft {ref} if it should not be sent"


#: The markers of kills in progress, one file per kill, in the data directory (L-I15): written
#: at step 2, removed once the kill's kill.completed is persisted. One per kill, so concurrent
#: run kills never clear each other's marker (P4-02r M3).
KILLS_IN_PROGRESS_DIR = "KILLS_IN_PROGRESS"
#: The single marker file of the first P4-02 layout, read as a marker of unknown scope.
LEGACY_MARKER_NAME = "KILL_IN_PROGRESS"


class MarkerContent(ContractModel):
    """What a kill-in-progress marker holds (P4-02r L4): the scope, so a startup can re-engage a
    global kill whose record failed. No free text."""

    v: Literal[1] = 1
    scope: KillScope
    run_id: Ulid | None = None
    channel: KillChannel
    actor: Actor
    requested_at_ns: int = Field(ge=0)


def kill_markers_dir(data_dir: Path) -> Path:
    return Path(data_dir) / KILLS_IN_PROGRESS_DIR


def new_marker_path(data_dir: Path, requested_at_ns: int) -> Path:
    return kill_markers_dir(data_dir) / f"{requested_at_ns}-{secrets.token_hex(6)}"


def kill_markers(data_dir: Path) -> tuple[tuple[Path, MarkerContent | None], ...]:
    """Every kill-in-progress marker with its content (None: unreadable or the legacy file).
    Read without following a symlink, without blocking on a FIFO and size-capped (P4-02r L5).
    A listing that cannot complete raises; callers fail closed."""
    from sentinel.killswitch.stop_request import _read_small_regular, stop_file_present

    found: list[tuple[Path, MarkerContent | None]] = []
    try:
        names = sorted(os.listdir(kill_markers_dir(data_dir)))
    except FileNotFoundError:
        names = []
    for name in names:
        path = kill_markers_dir(data_dir) / name
        if name.startswith("."):
            continue  # an atomic write's temporary file
        data = _read_small_regular(path)
        try:
            content = MarkerContent.model_validate_json(data) if data is not None else None
        except ValidationError:
            content = None
        found.append((path, content))
    legacy = Path(data_dir) / LEGACY_MARKER_NAME
    if stop_file_present(legacy):
        found.append((legacy, None))
    return tuple(found)


def kill_in_progress(data_dir: Path) -> bool:
    """True while any kill marker exists; True when it cannot be told (fail closed)."""
    try:
        return bool(kill_markers(data_dir))
    except OSError:
        return True


def in_doubt_draft(entry: LedgerEntry) -> EventDraft:
    """A system-trace `ledger.in_doubt` event for one entry (13 §2 L68: system scope)."""
    return EventDraft(
        scope=EventScope.SYSTEM,
        type=EventType.LEDGER_IN_DOUBT,
        actor=Actor.SYSTEM,
        summary=f"ledger {entry.action.value} reported IN_DOUBT: INTENT without COMMITTED",
        data=LedgerEventData(entry=entry).model_dump(mode="json"),
    )


@dataclass(frozen=True)
class OpenRun:
    """A run the data directory holds that has no terminal outcome (15 L-G29)."""

    run_id: str
    state: RunState
    #: Past QUEUED or holding a claim: admitted to work (15 L-G29).
    admitted: bool


class StartupRuns(Protocol):
    """What the run manager and P4-05 give the reconciler (L-I10, L-I39, L-I50). The lead
    wires it; the reconciler is the only caller of `recover_interrupted` at startup."""

    def open_runs(self) -> Sequence[OpenRun]: ...

    def recover_interrupted(self, run_id: str, reaped: tuple[str, ...]) -> object:
        """P4-05: INTERRUPTED, the recovery report, the settled reservations and the freed
        POL-19 claim; never resumes the run (L-I25, L-I47)."""
        ...

    def cancel_queued_run(self, run_id: str) -> object:
        """This one QUEUED run must not start: CANCELLED, never started (KS-I5; L-I38). One
        item only: the manager's `cancel_queued()` cancels every queued item, so the adapter
        must not call that for one per-run request (P4-02r L11)."""
        ...


@dataclass(frozen=True)
class StartupReconcileResult:
    """What `reconcile_startup` did. `kill_engaged` is True when the record could not be read
    (the StateStore rule: a raised read counts as engaged)."""

    containers_reaped: tuple[str, ...]
    containers_remaining: tuple[str, ...]
    in_doubt: tuple[LedgerEntry, ...]
    kill_engaged: bool
    event_written: bool
    errors: tuple[str, ...]
    runs_interrupted: tuple[str, ...] = ()
    queued_cancelled: tuple[str, ...] = ()
    #: True when a kill left by a dead process was finished here (L-I15).
    unfinished_kill_finished: bool = False

    @property
    def ok(self) -> bool:
        return not self.errors and not self.containers_remaining


def _write(event_sink: EventSink, draft: EventDraft) -> WriteResult | None:
    try:
        return event_sink.write(draft)
    except Exception:  # a sink must not raise (EventSink contract); count it as not written
        return None


def _stopped(stop_file: Path | None, host_stop_file: Path | None) -> bool:
    from sentinel.killswitch.stop_request import stop_file_present

    return any(p is not None and stop_file_present(p) for p in (stop_file, host_stop_file))


def _run_requested(stop_file: Path | None, run_id: str) -> bool:
    from sentinel.killswitch.stop_request import run_stop_present

    return stop_file is not None and run_stop_present(stop_file, run_id)


def reconcile_startup(
    *,
    reaper: StartupReaper,
    ledger_reader: LedgerReader,
    state_store: StateStore,
    event_sink: EventSink,
    write: Callable[[EventDraft], WriteResult | None] | None = None,
    runs: StartupRuns | None = None,
    stop_file: Path | None = None,
    host_stop_file: Path | None = None,
) -> StartupReconcileResult:
    """Run before `start_run` accepts work (03 §3.2; 04 §7 Startup). Each part runs even when
    another fails, and every failure is listed; the caller refuses work unless `ok`. The
    caller holds the runner lock (`run_startup`). `stop_file` locates this data directory's
    kill marker and per-run requests; without `runs` no run is recovered (v0 behaviour)."""
    writer = write or (lambda draft: _write(event_sink, draft))
    errors: list[str] = []
    markers: tuple[tuple[Path, MarkerContent | None], ...] = ()
    if stop_file is not None:
        try:
            markers = kill_markers(Path(stop_file).parent)
        except OSError as exc:
            errors.append(f"kill markers not readable: {type(exc).__name__}")
    # P4-02r L4: a global kill (or one of unknown scope) that a dead process left with its
    # record not engaged is engaged again first, so it persists (KS-I5) and queued runs stop.
    _reengage_global(markers, state_store, errors)

    reaped: tuple[str, ...] = ()
    remaining: tuple[str, ...] = ()
    gone: tuple[str, ...] = ()
    reap_ok = False
    try:
        report = reaper.reap_startup()
        reaped, remaining = report.killed, report.remaining
        # RT-AUD-03 (review L4): listed, but removed by someone else before this sweep's rm.
        gone = tuple(getattr(report, "already_gone", ()))
        reap_ok = not remaining
    except Exception as exc:
        errors.append(f"startup reaping failed: {type(exc).__name__}")
    reaped_mono = time.monotonic_ns()
    from sentinel.killswitch.kill_path import ALREADY_GONE  # loaded by now; no import cycle

    gone_note = f"; {len(gone)} {ALREADY_GONE}" if gone else ""

    in_doubt: tuple[LedgerEntry, ...] = ()
    ledger_ok = False
    try:
        in_doubt = open_intents_as_in_doubt(ledger_reader)
        ledger_ok = True
    except Exception as exc:
        errors.append(f"ledger not readable: {type(exc).__name__}")
    for entry in in_doubt:
        result = writer(in_doubt_draft(entry))
        if result is None or not result.persisted:
            ledger_ok = False
            errors.append(f"ledger.in_doubt not persisted for {entry.idempotency_key}")
    in_doubt_mono = time.monotonic_ns()

    try:
        record = state_store.read_kill_switch()
        kill_engaged = record is not None and record.engaged
    except Exception as exc:
        kill_engaged = True  # StateStore rule: a raised read counts as engaged
        errors.append(f"kill record not readable: {type(exc).__name__}")

    interrupted: list[str] = []
    cancelled: list[str] = []
    if runs is not None:
        try:
            stopped = kill_engaged or _stopped(stop_file, host_stop_file)
        except Exception:
            stopped = True  # fail closed: nothing queued starts by itself
        try:
            open_runs = tuple(runs.open_runs())
        except Exception as exc:
            open_runs = ()
            errors.append(f"open runs not listed: {type(exc).__name__}")
        for run in open_runs:
            try:
                if run.admitted:
                    runs.recover_interrupted(run.run_id, reaped)
                    interrupted.append(run.run_id)
                elif stopped or _run_requested(stop_file, run.run_id):
                    runs.cancel_queued_run(run.run_id)
                    cancelled.append(run.run_id)
            except Exception as exc:
                errors.append(f"run {run.run_id} not recovered: {type(exc).__name__}")
    runs_mono = time.monotonic_ns()

    finished = bool(markers)
    for marker, content in markers:
        finished = _finish_unfinished_kill(
            writer,
            marker,
            content,
            marks=(
                (
                    "containers_killed",
                    reaped_mono,
                    reap_ok,
                    f"reaped {len(reaped)} at startup{gone_note}",
                ),
                ("in_doubt_reported", in_doubt_mono, ledger_ok, f"{len(in_doubt)} IN_DOUBT"),
                (
                    "runs_cancelled",
                    runs_mono,
                    runs is not None,
                    f"{len(interrupted)} run(s) INTERRUPTED at startup (03 §4), "
                    f"{len(cancelled)} queued run(s) CANCELLED",
                ),
            ),
            errors=errors,
        ) and finished

    payload = StartupReconciledData(
        containers_reaped=reaped,
        runs_interrupted=tuple(interrupted),
        ledger_in_doubt=tuple(entry.idempotency_key for entry in in_doubt),
        kill_engaged=kill_engaged,
    )
    result = writer(
        EventDraft(
            scope=EventScope.SYSTEM,
            type=EventType.STARTUP_RECONCILED,
            actor=Actor.SYSTEM,
            summary=(
                f"startup reconciled: {len(reaped)} container(s) reaped{gone_note}, "
                f"{len(in_doubt)} ledger entr(ies) IN_DOUBT, {len(interrupted)} run(s) "
                f"INTERRUPTED, {len(cancelled)} queued run(s) CANCELLED, kill engaged: "
                f"{kill_engaged}" + ("; an unfinished kill was finished" if finished else "")
            ),
            data=payload.model_dump(mode="json"),
        )
    )
    written = result is not None and result.persisted
    if not written:
        errors.append("startup.reconciled not persisted")
    return StartupReconcileResult(
        containers_reaped=reaped,
        containers_remaining=remaining,
        in_doubt=in_doubt,
        kill_engaged=kill_engaged,
        event_written=written,
        errors=tuple(errors),
        runs_interrupted=tuple(interrupted),
        queued_cancelled=tuple(cancelled),
        unfinished_kill_finished=finished,
    )


def _reengage_global(
    markers: Sequence[tuple[Path, MarkerContent | None]],
    state_store: StateStore,
    errors: list[str],
) -> None:
    """Engage the global kill again for a global (or unreadable) marker whose record is not
    engaged (P4-02r L4), unless a human rearmed AFTER that kill was requested (P4-02r N1;
    P4-10a item 9): a rearm is never undone by a restart. That marker is only finished and
    cleared. An unreadable marker has no request time, so it re-engages (fail closed)."""
    from sentinel.killswitch.kill_path import datetime_to_ns, ns_to_datetime

    for _, content in markers:
        if content is not None and content.scope is KillScope.RUN:
            continue
        try:
            record = state_store.read_kill_switch()
            if record is not None and record.engaged:
                return
            if (
                record is not None
                and record.rearmed_at is not None
                and content is not None
                and content.requested_at_ns > 0
                and datetime_to_ns(record.rearmed_at) > content.requested_at_ns
            ):
                continue  # rearmed after this kill: finish and clear the marker only
            state_store.engage_kill(
                KillSwitchRecord(
                    scope=KillScope.GLOBAL,
                    engaged=True,
                    reason="startup: a global kill left unfinished by a dead process",
                    actor=content.actor if content is not None else Actor.SYSTEM,
                    channel=content.channel if content is not None else KillChannel.WATCHDOG,
                    engaged_at=ns_to_datetime(content.requested_at_ns)
                    if content is not None and content.requested_at_ns > 0
                    else utc_now(),
                )
            )
            return
        except Exception as exc:
            errors.append(f"global kill not re-engaged at startup: {type(exc).__name__}")
            return


def _finish_unfinished_kill(
    writer: Callable[[EventDraft], WriteResult | None],
    marker: Path,
    content: MarkerContent | None,
    *,
    marks: tuple[tuple[str, int, bool, str], ...],
    errors: list[str],
) -> bool:
    """Write the dead process's missing `kill.completed` from what startup did, then clear the
    marker (L-I15). The times are wall clock from the marker's request time across the restart
    (unknown when the marker could not be read), and the event says so; it names the kill's
    channel and scope when the marker holds them (KS-I6; P4-02r L6)."""
    from sentinel.domain.sandbox import ContainerScope
    from sentinel.killswitch.kill_path import KillRequest, kill_completed_draft

    requested_at_ns = content.requested_at_ns if content is not None else 0
    request = None
    if content is not None:
        run_kill = content.scope is KillScope.RUN
        request = KillRequest(
            channel=content.channel,
            actor=content.actor,
            reason="finished at startup",
            requested_at_ns=content.requested_at_ns,
            time_source="the kill marker",
            scope=content.scope,
            run_id=content.run_id if run_kill else None,
            containers=ContainerScope.RUN if run_kill else ContainerScope.INSTANCE,
        )

    wall_now, mono_now = time.time_ns(), time.monotonic_ns()

    def at(mono: int) -> int | None:
        if requested_at_ns <= 0:
            return None
        return max(0, round((wall_now - (mono_now - mono) - requested_at_ns) / 1e6))

    steps = tuple(
        KillStepTiming(step=name, at_ms=at(mono) if ok else None, ok=ok, detail=detail)  # type: ignore[arg-type]
        for name, mono, ok, detail in marks
    )
    draft = kill_completed_draft(
        steps=steps,
        containers=None,
        measured_how=(
            "startup reconciler: finished a kill left by a dead process; wall clock from the "
            "marker's request time across the restart (unknown if unreadable)"
        ),
        origin="startup reconciler",
        request=request,
    )
    result = writer(draft)
    if result is None or not result.persisted:
        errors.append("kill.completed of the unfinished kill not persisted")
        return False
    if not all(ok for _, _, ok, _ in marks):
        errors.append("the unfinished kill is not finished: a step failed at startup")
        return False
    try:
        marker.unlink(missing_ok=True)
    except OSError as exc:
        errors.append(f"kill-in-progress marker not removed: {exc.strerror}")
        return False
    return True


@dataclass(frozen=True)
class StartupOutcome:
    """`run_startup`: the held runner lock and what reconciliation did."""

    lock: RunnerLock
    result: StartupReconcileResult

    @property
    def ok(self) -> bool:
        return self.result.ok


def run_startup(
    *,
    data_dir: Path,
    reaper: StartupReaper,
    ledger_reader: LedgerReader,
    state_store: StateStore,
    event_sink: EventSink,
    runs: StartupRuns | None,
    stop_file: Path,
    host_stop_file: Path | None,
) -> StartupOutcome:
    """The single startup sequence (L-I10): take the runner lock (RunnerLocked propagates: a
    second runner refuses, L-I11), then reconcile while holding it. The caller accepts work
    only when `ok`, and keeps the lock for the runner's life."""
    lock = acquire_runner_lock(data_dir)
    try:
        result = reconcile_startup(
            reaper=reaper,
            ledger_reader=ledger_reader,
            state_store=state_store,
            event_sink=event_sink,
            runs=runs,
            stop_file=stop_file,
            host_stop_file=host_stop_file,
        )
    except BaseException:
        lock.release()
        raise
    return StartupOutcome(lock=lock, result=result)
