# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`stop_request`, what P2-10's `sentinel stop` calls; the STOP file; the start guard (P2-16).

Sources: 13 §2 L18, L29; 14 L80, L139, L183, L189 N7, L191; 04 §7 (channels, step 2, K14);
03 §3.2, §10; seams `StopRequest` and `StopReport` (P2-02).

`stop`, run as its own process, works even when the run process is dead or stuck (KS-I2):
1. it writes the STOP file first: it needs no SQLite, and a run's kill thread sees it within
   one poll (<= 250 ms, 04 §7);
2. it persists the global kill record, with `kill.requested` and `kill.acknowledged`, waiting
   at most 200 ms before it goes on (K14 clause), and later waits for the write to finish so
   the record is durable before the process exits;
3. it kills the labelled containers itself through the permit-exempt label kill (L18), on a
   Sandbox built with the refuse-all permit registry (14 L189 N7, L191): this instance's, or
   every instance's for `stop --all-instances` (L139);
4. it writes `kill.completed` with the latency of what it did.
Every failure is listed in `StopReport.errors`; P2-10 exits non-zero when it is not empty.

P4-02 (16 L-I12, L-I15, L-I28, L-I55; 14 L183):
- `stop --all-instances` also writes the host-level STOP file in the host cache directory
  (`Settings.host_cache_dir`, `$XDG_CACHE_HOME/sentinel/STOP`), which every kill thread on the
  host watches, so one action stops every instance (R-16).
- `stop <run>` (`stop_run_request`) persists a per-run kill request, a file in
  `.sentinel/STOP.runs/<run id>`, that the run's kill thread polls with the STOP file (<= 250
  ms), and kills that run's labelled containers itself. It writes only to the system trace,
  never into the run's own trace (03 §4: a dead run becomes INTERRUPTED at the next startup).
  The request is a file, not a SQLite row, because the P2-03 StateStore stores only the global
  record and the L-I50 per-run read is not in `domain/` yet (requested from the lead).
- `rearm_blockers` lists why a rearm must be refused now: either STOP file, or a kill still in
  progress in a live runner (L29, L-I15, L-I55). The CLI's `rearm` calls it; it never rearms.
- `global_kill_state` reads every source of a global kill together (the flag, both STOP files,
  the kill markers, the SQLite record) for readers that must not see the SQLite record alone
  (P4-02r K2); it never raises, and an unreadable source counts as engaged.
"""

from __future__ import annotations

import errno
import os
import stat
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal

from pydantic import Field, ValidationError

from sentinel.domain.common import Actor, ContractModel, is_ulid
from sentinel.domain.events import KillStepTiming
from sentinel.domain.grammars import Ulid
from sentinel.domain.run import KillChannel, KillFlag, KillScope, KillSwitchRecord, StateStore
from sentinel.domain.sandbox import ContainerScope, LabelKillReport
from sentinel.domain.seams import StopReport
from sentinel.killswitch import kill_path
from sentinel.killswitch.kill_path import (
    KILL_RECORD_WAIT_S,
    LABEL_KILL_ATTEMPTS,
    Dependencies,
    KillRequest,
    OrderedWriter,
    clean_text,
    container_counts,
    kill_acknowledged_draft,
    kill_completed_draft,
    kill_record_for,
    kill_requested_draft,
    load_dependencies,
    merge_sweeps,
    ns_to_datetime,
    write_event,
    write_status,
)

#: The STOP file is read only up to this size; anything larger is still a STOP.
STOP_FILE_MAX_BYTES: Final = 4096
#: The per-run kill requests, one file per run ID, next to the STOP file (L-I12).
RUN_STOP_DIR_NAME: Final = "STOP.runs"
#: The host-level STOP file's name in the host cache directory (L-I28; L-J26).
HOST_STOP_FILE_NAME: Final = "STOP"
#: After the container sweep, how long `stop` still waits for a kill-record write that missed
#: the 200 ms bound, and for `kill.completed`, so the record is durable before it exits.
STOP_FINISH_WAIT_S: Final = 5.0

_ORIGIN = "stop command"

#: What the kill record holds instead of the operator's reason when it cannot be redacted.
REASON_WITHHELD: Final = "reason withheld"


class KillEngaged(RuntimeError):
    """A run may not start: the STOP file exists or the global kill record is engaged, or one
    of them cannot be read (fail closed; 13 §2 L29)."""


class StopFileContent(ContractModel):
    """What `stop` writes into the STOP file, so a run's kill thread can attribute the request
    and measure from the `stop` call. A STOP file with other content (for example made with
    `touch`) still stops everything; only its attribution falls back to the file's mtime.

    No free text: the operator's reason reaches the audit only through the EventSink, which
    redacts it (13 §2 L64); the STOP file is never redacted."""

    v: Literal[1] = 1
    requested_at_ns: int = Field(ge=0)
    channel: KillChannel
    actor: Actor


class RunStopContent(ContractModel):
    """A per-run kill request (L-I12): which run, when and through which channel. No free text,
    for the same reason as the STOP file."""

    v: Literal[1] = 1
    run_id: Ulid
    requested_at_ns: int = Field(ge=0)
    channel: KillChannel
    actor: Actor


# --- Paths ------------------------------------------------------------------------------------------


def host_stop_file(host_cache_dir: Path) -> Path:
    """The host-level STOP file (L-I28): `Settings.host_cache_dir` is already
    `$XDG_CACHE_HOME/sentinel`, outside every data directory."""
    return Path(host_cache_dir) / HOST_STOP_FILE_NAME


def run_stop_dir(stop_file: Path) -> Path:
    """`.sentinel/STOP.runs/`, beside the instance STOP file."""
    return Path(stop_file).parent / RUN_STOP_DIR_NAME


def run_stop_path(stop_file: Path, run_id: str) -> Path:
    if not is_ulid(run_id):
        raise ValueError("a per-run kill request names the run's ULID")
    return run_stop_dir(stop_file) / run_id


# --- The STOP file ---------------------------------------------------------------------------------


def stop_file_present(path: Path) -> bool:
    """True unless the STOP file is certainly absent. Any entry with that name counts (a
    symlink, a directory, a FIFO), and a check that cannot complete counts as present: only
    "no such file" means absent (fail closed)."""
    try:
        os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _read_small_regular(path: Path) -> bytes | None:
    """At most STOP_FILE_MAX_BYTES of a regular file; never follows a symlink, never blocks on
    a FIFO. None for anything else."""
    flags = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        data = os.read(fd, STOP_FILE_MAX_BYTES + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    return None if len(data) > STOP_FILE_MAX_BYTES else data


def read_stop_file(path: Path) -> StopFileContent | None:
    """The content of a regular STOP file, or None. Never follows a symlink and never blocks
    on a FIFO; reads at most STOP_FILE_MAX_BYTES."""
    data = _read_small_regular(path)
    if data is None:
        return None
    try:
        return StopFileContent.model_validate_json(data)
    except ValidationError:
        return None


def read_run_stop(stop_file: Path, run_id: str) -> RunStopContent | None:
    """The per-run request of `run_id`, or None when absent or unreadable. Presence alone is
    the request (`run_stop_present`); the content only attributes it."""
    data = _read_small_regular(run_stop_path(stop_file, run_id))
    if data is None:
        return None
    try:
        content = RunStopContent.model_validate_json(data)
    except ValidationError:
        return None
    return content if content.run_id == run_id else None


def run_stop_present(stop_file: Path, run_id: str) -> bool:
    """True unless the run's request is certainly absent (fail closed, like the STOP file)."""
    return stop_file_present(run_stop_path(stop_file, run_id))


def pending_run_stops(stop_file: Path) -> tuple[str, ...]:
    """The run IDs with a per-run kill request. Names that are not ULIDs are ignored (they can
    name no run). An absent directory means none; any other listing failure raises, and the
    kill thread then fails closed (a global kill, as for an unreadable kill record)."""
    try:
        names = os.listdir(run_stop_dir(stop_file))
    except FileNotFoundError:
        return ()
    return tuple(sorted(name for name in names if is_ulid(name)))


def write_run_stop(stop_file: Path, content: RunStopContent) -> Path:
    """Persist a per-run kill request atomically, owner-only, synced (the L-I12 transport)."""
    path = run_stop_path(stop_file, content.run_id)
    write_stop_file(path, content)
    return path


def stop_file_mtime_ns(path: Path) -> int | None:
    try:
        return os.lstat(path).st_mtime_ns
    except OSError:
        return None


def write_stop_file(path: Path, content: StopFileContent | RunStopContent) -> None:
    """Create or replace a STOP file (the instance's, the host's or a run's request)
    atomically, owner-only, and sync it to disk."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".STOP.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content.model_dump_json().encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    try:
        dir_fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError:
        return
    try:
        os.fsync(dir_fd)
    except OSError as exc:  # some filesystems cannot sync a directory; the file itself is synced
        if exc.errno not in (errno.EINVAL, errno.EBADF):
            raise
    finally:
        os.close(dir_fd)


# --- The start guard (13 §2 L29: start_run refuses while either is set) -----------------------------


def refuse_if_stopped(
    *,
    stop_file: Path,
    state_store: StateStore,
    host_stop_file: Path | None = None,
    run_id: str | None = None,
) -> None:
    """Raise KillEngaged while the STOP file exists or the persisted kill record is engaged.
    A record that cannot be read counts as engaged (StateStore contract). P2-08's `start_run`
    calls it before its first gate call; P2-10's `ingest` before `create_run`.

    P4-02: also while the host-level STOP file exists (L-I28, L-I55), and, with `run_id`,
    while that run has a per-run kill request (a per-run kill is terminal, L-I12)."""
    if stop_file_present(stop_file):
        raise KillEngaged("the STOP file exists: run `sentinel rearm` after removing it")
    if host_stop_file is not None and stop_file_present(host_stop_file):
        raise KillEngaged(
            "the host-level STOP file exists (stop --all-instances): remove it, then rearm"
        )
    if run_id is not None and run_stop_present(stop_file, run_id):
        raise KillEngaged("this run has a per-run kill request; a killed run never resumes")
    # A global kill's record is first a small file (step 2, K10); its SQLite copy follows. A
    # global marker (or one that cannot be read) refuses the start meanwhile (fail closed).
    from sentinel.killswitch.reconciler import kill_markers

    try:
        markers = kill_markers(Path(stop_file).parent)
    except OSError as exc:
        raise KillEngaged(f"the kill markers cannot be read ({type(exc).__name__})") from exc
    if any(content is None or content.scope is KillScope.GLOBAL for _, content in markers):
        raise KillEngaged("a global kill is in progress or unfinished: run `sentinel rearm` after it")
    try:
        record = state_store.read_kill_switch()
    except Exception as exc:
        raise KillEngaged(f"the kill record cannot be read ({type(exc).__name__})") from exc
    if record is not None and record.engaged:
        raise KillEngaged(
            f"the global kill is engaged (via {record.channel.value}): run `sentinel rearm`"
        )


@dataclass(frozen=True)
class GlobalKillState:
    """Every source of a global kill, read together (P4-02r K2), for a reader that must not see
    only the SQLite record: that record follows the durable small files (K10) and can fail while
    they hold, so `status`, the submit/ingest refusal, `rearm` and the run manager would lag the
    kill or miss it."""

    #: What engages it, in `refuse_if_stopped`'s order; fixed wording, never operator text.
    reasons: tuple[str, ...]
    #: A global kill marker, or one that cannot be read, is on disk: a kill in progress, or one
    #: a dead process left that the next startup finishes (L-I15). While the SQLite record is
    #: clear, `rearm` has nothing to rearm yet: start once, then rearm.
    marker_pending: bool
    #: The SQLite record as read; None when never set or unreadable.
    record: KillSwitchRecord | None

    @property
    def engaged(self) -> bool:
        return bool(self.reasons)


def global_kill_state(
    *,
    stop_file: Path,
    state_store: StateStore,
    host_stop_file: Path | None = None,
    flag: KillFlag | None = None,
) -> GlobalKillState:
    """The in-memory flag (when the caller holds it), both STOP files, the kill markers and the
    SQLite record. Never raises and never blocks on a FIFO: a source that cannot be read counts
    as engaged (fail closed)."""
    from sentinel.killswitch.reconciler import kill_markers

    reasons: list[str] = []
    if flag is not None:
        try:
            if flag.is_engaged():
                reasons.append("the in-memory kill flag is engaged")
        except Exception:
            reasons.append("the in-memory kill flag cannot be read")
    if stop_file_present(stop_file):
        reasons.append("the STOP file exists")
    if host_stop_file is not None and stop_file_present(host_stop_file):
        reasons.append("the host-level STOP file exists (stop --all-instances)")
    marker_pending = False
    try:
        markers = kill_markers(Path(stop_file).parent)
    except Exception as exc:
        marker_pending = True
        reasons.append(f"the kill markers cannot be read ({type(exc).__name__})")
    else:
        if any(content is None or content.scope is KillScope.GLOBAL for _, content in markers):
            marker_pending = True
            reasons.append("a global kill is in progress or unfinished (its marker is on disk)")
    record: KillSwitchRecord | None = None
    try:
        record = state_store.read_kill_switch()
    except Exception as exc:
        reasons.append(f"the kill record cannot be read ({type(exc).__name__})")
    else:
        if record is not None and record.engaged:
            reasons.append(f"the global kill is engaged (via {record.channel.value})")
    return GlobalKillState(tuple(reasons), marker_pending, record)


# --- stop ------------------------------------------------------------------------------------------


def record_reason(reason: str, settings: Any) -> str:
    """The operator's reason as the kill record may hold it (14 L207 item 4).

    The StateStore writes the record to SQLite without redaction, so the reason first passes
    through `Redactor.from_settings(settings)`, which masks every registered `.env` value and
    provider token pattern. With minimal settings (`load_stop_settings`, D-01) no `.env` value
    is known, so nothing of the text is kept; any failure withholds it too (fail closed).
    """
    if not getattr(settings, "env_file_found", False):
        return REASON_WITHHELD
    try:
        from sentinel.policy.redactor import Redactor

        return Redactor.from_settings(settings).redact(reason).text
    except Exception:
        return REASON_WITHHELD


def stop_request(
    reason: str,
    actor: Actor,
    scope: ContainerScope = ContainerScope.INSTANCE,
    *,
    settings: Any,
) -> StopReport:
    """The seam `sentinel.killswitch.stop_request:stop_request` (P2-02 `StopRequest`).

    Global in v0: scope `run` is refused before anything happens (13 §2 L29). Missing
    production parts (until P2-03 and P2-05a are wired) are listed in `errors`; whatever can
    still be done is done, and the STOP file needs nothing but the data directory.
    """
    if scope is ContainerScope.RUN:
        raise ValueError(
            "stop_request is the global stop; a per-run stop is stop_run_request (P4-02)"
        )
    requested_at_ns = time.time_ns()
    host_cache = getattr(settings, "host_cache_dir", None)
    host_file = host_stop_file(host_cache) if host_cache is not None else None
    # R2-08: the STOP file is the fastest, dependency-free channel, so it is written before
    # anything is built; execute_stop writes it again (atomic, idempotent) and reports a failure.
    # `--all-instances` writes the host-level file first: every instance's kill thread sees it.
    content = StopFileContent(requested_at_ns=requested_at_ns, channel=KillChannel.CLI, actor=actor)
    early = [settings.stop_file]
    if scope is ContainerScope.ALL_INSTANCES and host_file is not None:
        early.insert(0, host_file)
    for path in early:
        try:
            write_stop_file(path, content)
        except OSError:
            pass
    reason = record_reason(reason, settings)  # before the record is built (14 L207 item 4)
    deps = load_dependencies(settings, kill_flag=KillFlag())
    return execute_stop(
        reason,
        actor,
        scope,
        stop_file=settings.stop_file,
        deps=deps,
        requested_at_ns=requested_at_ns,
        host_stop_file=host_file if scope is ContainerScope.ALL_INSTANCES else None,
    )


def execute_stop(
    reason: str,
    actor: Actor,
    scope: ContainerScope,
    *,
    stop_file: Path,
    deps: Dependencies,
    requested_at_ns: int | None = None,
    host_stop_file: Path | None = None,
    channel: KillChannel = KillChannel.CLI,
    request_id: str | None = None,
) -> StopReport:
    """The body of `stop` with its dependencies passed in (the test seam). For
    `ALL_INSTANCES`, `host_stop_file` is the host-level STOP file to write (L-I28); tests pass
    a path in a directory they own (L-J26, L-K17); without it the report lists the omission."""
    if scope is ContainerScope.RUN:
        raise ValueError(
            "execute_stop is the global stop; a per-run stop is execute_run_stop (P4-02)"
        )
    if requested_at_ns is None:
        requested_at_ns = time.time_ns()
    start_mono = time.monotonic_ns()
    start_wall = time.time_ns()
    errors: list[str] = list(deps.missing)
    request = KillRequest(
        channel=channel,
        actor=actor,
        reason=reason,
        requested_at_ns=requested_at_ns,
        time_source="the stop call",
        containers=scope,
        request_id=request_id,
    )

    def ms(mono_ns: int) -> int:
        return max(0, round(((start_wall - requested_at_ns) + (mono_ns - start_mono)) / 1e6))

    steps: list[KillStepTiming] = []
    content = StopFileContent(
        requested_at_ns=requested_at_ns, channel=request.channel, actor=request.actor
    )

    # 1a. `--all-instances`: the host-level STOP file, which every kill thread watches (L-I28).
    host_written = True
    if scope is ContainerScope.ALL_INSTANCES:
        if host_stop_file is None:
            host_written = False
            errors.append("host-level STOP file not written: no path given")
        else:
            try:
                write_stop_file(host_stop_file, content)
            except OSError as exc:
                host_written = False
                errors.append(f"host-level STOP file not written: {type(exc).__name__}")

    # 1. The STOP file: the gate signal every run process of this data directory watches.
    try:
        write_stop_file(stop_file, content)
        file_written = host_written
        steps.append(
            KillStepTiming(
                step="gate_closed",
                at_ms=ms(time.monotonic_ns()),
                ok=True,
                detail="STOP file written; each run's kill thread closes its gate on sight",
            )
        )
    except OSError as exc:
        file_written = False
        errors.append(f"STOP file not written: {type(exc).__name__}")
        steps.append(
            KillStepTiming(step="gate_closed", at_ms=None, ok=False, detail="STOP file not written")
        )

    # 2. The kill record and its events, bounded by 200 ms before the containers are killed.
    writer = OrderedWriter(name="sentinel-stop-writer")
    record = kill_record_for(request)
    state_store, sink = deps.state_store, deps.event_sink
    record_state: dict[str, Any] = {"persisted": False, "mono": None, "error": ""}

    def persist() -> None:
        if state_store is None:
            record_state["error"] = "no StateStore"
        else:
            try:
                state_store.engage_kill(record)
                record_state["persisted"] = True
            except Exception as exc:
                record_state["error"] = f"kill record not persisted: {type(exc).__name__}"
        record_state["mono"] = time.monotonic_ns()
        if sink is not None:
            write_event(sink, kill_requested_draft(request, origin=_ORIGIN))
            write_event(
                sink,
                kill_acknowledged_draft(
                    persisted=bool(record_state["persisted"]),
                    latency_ms=ms(record_state["mono"]),
                    origin=_ORIGIN,
                ),
            )

    record_job = writer.submit(persist)
    in_time = record_job.wait(KILL_RECORD_WAIT_S)

    # 3. Kill the labelled containers (permit-exempt, L18), retried once if any remain.
    containers = _sweep(deps, scope, errors)
    containers_mono = time.monotonic_ns()

    # The record must be durable before this process exits.
    if not in_time:
        record_job.wait(STOP_FINISH_WAIT_S)
    persisted = bool(record_state["persisted"])
    if not persisted:
        errors.append(record_state["error"] or "kill record not confirmed")
    record_detail = "persisted" if persisted else (record_state["error"] or "not confirmed")
    if persisted and not in_time:
        record_detail = f"persisted after the {int(KILL_RECORD_WAIT_S * 1000)} ms bound"
    steps.append(
        KillStepTiming(
            step="record_persisted",
            at_ms=ms(record_state["mono"]) if persisted and record_state["mono"] else None,
            ok=persisted and in_time,
            detail=record_detail,
        )
    )
    swept = containers is not None and not containers.remaining
    steps.append(
        KillStepTiming(
            step="containers_killed",
            at_ms=ms(containers_mono) if swept else None,
            ok=swept,
            detail=(
                f"{container_counts(containers)}; remaining {len(containers.remaining)} "
                f"({scope.value})"
                if containers is not None
                else "label kill not performed"
            ),
        )
    )

    # 4. kill.completed for the steps this process ran; the others run in the run's kill thread.
    if sink is not None:
        completed = kill_completed_draft(
            steps=tuple(steps),
            containers=containers,
            measured_how=(
                "stop command: wall clock from the stop call, then the monotonic clock; steps "
                "3, 5, 6 and 7 run in each run's kill thread"
            ),
            origin=_ORIGIN,
            request=request,
        )
        job = writer.submit(lambda: write_event(sink, completed))
        landed = job.wait(STOP_FINISH_WAIT_S)
        if not landed or write_status(job.result) == "failed":
            # A DEFERRED write is pending, in order (contract A7): the writer retries it and
            # reports it at exit if it never lands; it is not reported as unconfirmed here.
            errors.append("kill.completed not confirmed")
    writer.close()

    return StopReport(
        requested_at=ns_to_datetime(requested_at_ns),
        flag_persisted=persisted,
        stop_file_written=file_written,
        containers=containers
        if containers is not None
        else LabelKillReport(scope=scope, duration_seconds=0.0),
        errors=tuple(clean_text(e, 300) for e in errors),
    )


def stop_run_request(run_id: str, reason: str, actor: Actor, *, settings: Any) -> StopReport:
    """`sentinel stop <run>` (P4-02; L-I12): what the `cli.py` wrapper calls. In the report,
    `flag_persisted` and `stop_file_written` both mean "the per-run kill request is on disk"
    (the request is that file). The global record and the STOP file are not touched."""
    if not is_ulid(run_id):
        raise ValueError("stop <run> takes the run's ULID")
    requested_at_ns = time.time_ns()
    reason = record_reason(reason, settings)
    deps = load_dependencies(settings, kill_flag=KillFlag())
    return execute_run_stop(
        run_id,
        reason,
        actor,
        stop_file=settings.stop_file,
        deps=deps,
        requested_at_ns=requested_at_ns,
    )


def execute_run_stop(
    run_id: str,
    reason: str,
    actor: Actor,
    *,
    stop_file: Path,
    deps: Dependencies,
    requested_at_ns: int | None = None,
    channel: KillChannel = KillChannel.CLI,
    request_id: str | None = None,
) -> StopReport:
    """The body of `stop <run>` with its dependencies passed in (the test seam).

    1. persist the per-run request (the gate's step 2 and 7 and the run's kill thread read it);
    2. `kill.requested` and `kill.acknowledged` in the system trace, bounded by 200 ms;
    3. kill the run's labelled containers (permit-exempt kill by label, `sentinel.run=<id>`,
       L18, L-I28), so a dead or stuck runner cannot keep them alive (KS-I2);
    4. `kill.completed` for these steps. The run's own trace is never written from here (03 §4).
    """
    if not is_ulid(run_id):
        raise ValueError("a per-run stop names the run's ULID")
    if requested_at_ns is None:
        requested_at_ns = time.time_ns()
    start_mono = time.monotonic_ns()
    start_wall = time.time_ns()
    errors: list[str] = list(deps.missing)
    request = KillRequest(
        channel=channel,
        actor=actor,
        reason=reason,
        requested_at_ns=requested_at_ns,
        time_source="the stop call",
        scope=KillScope.RUN,
        run_id=run_id,
        containers=ContainerScope.RUN,
        request_id=request_id,
    )

    def ms(mono_ns: int) -> int:
        return max(0, round(((start_wall - requested_at_ns) + (mono_ns - start_mono)) / 1e6))

    steps: list[KillStepTiming] = []
    try:
        write_run_stop(
            stop_file,
            RunStopContent(
                run_id=run_id, requested_at_ns=requested_at_ns, channel=channel, actor=actor
            ),
        )
        persisted, persisted_mono = True, time.monotonic_ns()
        steps.append(
            KillStepTiming(
                step="gate_closed",
                at_ms=ms(persisted_mono),
                ok=True,
                detail="per-run kill request written; the gate's steps 2 and 7 read it",
            )
        )
    except OSError as exc:
        persisted, persisted_mono = False, None
        errors.append(f"per-run kill request not written: {type(exc).__name__}")
        steps.append(
            KillStepTiming(
                step="gate_closed", at_ms=None, ok=False, detail="per-run request not written"
            )
        )

    writer = OrderedWriter(name="sentinel-stop-run-writer")
    sink = deps.event_sink

    def events() -> bool:
        if sink is None:
            return False
        first = write_event(sink, kill_requested_draft(request, origin=_ORIGIN))
        second = write_event(
            sink,
            kill_acknowledged_draft(
                persisted=persisted,
                latency_ms=ms(persisted_mono or time.monotonic_ns()),
                origin=_ORIGIN,
            ),
        )
        return bool(first and first.persisted and second and second.persisted)

    events_job = writer.submit(events)
    in_time = events_job.wait(KILL_RECORD_WAIT_S)
    containers = _sweep(deps, ContainerScope.RUN, errors, run_id=run_id)
    containers_mono = time.monotonic_ns()
    if not in_time:
        events_job.wait(STOP_FINISH_WAIT_S)
    if sink is None:
        errors.append("no EventSink: kill.requested not written")
    elif not events_job.result:
        errors.append("kill.requested or kill.acknowledged not confirmed")
    steps.append(
        KillStepTiming(
            step="record_persisted",
            at_ms=ms(persisted_mono) if persisted and persisted_mono else None,
            ok=persisted and bool(events_job.result) and in_time,
            detail="per-run request and system-trace events"
            + ("" if in_time else f" (after the {int(KILL_RECORD_WAIT_S * 1000)} ms bound)"),
        )
    )
    swept = containers is not None and not containers.remaining
    steps.append(
        KillStepTiming(
            step="containers_killed",
            at_ms=ms(containers_mono) if swept else None,
            ok=swept,
            detail=(
                f"{container_counts(containers)}; remaining {len(containers.remaining)} (run)"
                if containers is not None
                else "label kill not performed"
            ),
        )
    )
    if sink is not None:
        completed = kill_completed_draft(
            steps=tuple(steps),
            containers=containers,
            measured_how=(
                "stop <run>: wall clock from the stop call, then the monotonic clock; steps 3, "
                "5, 6 and 7 run in the run's kill thread, or at the next startup if it is dead"
            ),
            origin=_ORIGIN,
            request=request,
        )
        job = writer.submit(lambda: write_event(sink, completed))
        landed = job.wait(STOP_FINISH_WAIT_S)
        if not landed or write_status(job.result) == "failed":
            # A DEFERRED write is pending, in order (contract A7): the writer retries it and
            # reports it at exit if it never lands; it is not reported as unconfirmed here.
            errors.append("kill.completed not confirmed")
    writer.close()
    return StopReport(
        requested_at=ns_to_datetime(requested_at_ns),
        flag_persisted=persisted,
        stop_file_written=persisted,
        containers=containers
        if containers is not None
        else LabelKillReport(scope=ContainerScope.RUN, duration_seconds=0.0),
        errors=tuple(clean_text(e, 300) for e in errors),
    )


# --- rearm (14 L87; L29, L-I15, L-I55): the refusals, never the rearm itself ----------------------


def rearm_blockers(*, stop_file: Path, host_stop_file: Path | None) -> tuple[str, ...]:
    """Why `sentinel rearm` must refuse now; empty when it may go on to its typed confirmation.
    The CLI calls it before and again after the confirmation (a stop may arrive meanwhile).

    - either STOP file exists (L29 read for both, L-I55);
    - a kill is still in progress in a live runner: the kill path's in-progress marker exists
      and a runner holds this data directory's lock (L-I15). A marker left by a dead runner
      does not block: the next startup's reconciler finishes that kill before any work.
    Never clears anything and never touches the budget stop (`rearm --budget` is separate).
    """
    from sentinel.killswitch.runner_lock import runner_alive

    blockers = []
    if stop_file_present(stop_file):
        blockers.append("the STOP file exists in this data directory; remove it first")
    if host_stop_file is not None and stop_file_present(host_stop_file):
        blockers.append("the host-level STOP file exists (stop --all-instances); remove it first")
    data_dir = Path(stop_file).parent
    from sentinel.killswitch.reconciler import kill_in_progress

    if kill_in_progress(data_dir):
        try:
            alive = runner_alive(data_dir)
        except OSError:
            alive = True  # cannot tell: fail closed
        if alive:
            blockers.append("a kill is still in progress in the running runner; wait for it")
    return tuple(blockers)


def _sweep(
    deps: Dependencies,
    scope: ContainerScope,
    errors: list[str],
    *,
    run_id: str | None = None,
) -> LabelKillReport | None:
    if deps.label_killer is None:
        errors.append("label kill not performed: no Sandbox for the permit-exempt label kill")
        return None
    # The same bounded retry as the kill path's step 4 (L210): at least LABEL_KILL_ATTEMPTS
    # sweeps, then more with a backoff until nothing remains or the deadline passes. A container
    # that another sweep is already removing can still be listed for a moment under load.
    report: LabelKillReport | None = None
    last_error = ""
    deadline = time.monotonic() + kill_path.LABEL_KILL_DEADLINE_S
    sweeps = 0
    delay = 0.05
    while True:
        sweeps += 1
        try:
            if run_id is None:
                swept = deps.label_killer.kill_by_label(scope)
            else:
                swept = deps.label_killer.kill_by_label(scope, run_id)
        except Exception as exc:
            last_error = f"label kill failed: {type(exc).__name__}"
        else:
            last_error = ""
            # Every sweep's kills are kept (RT-AUD-03); `remaining` is the last sweep's.
            report = merge_sweeps(report, swept)
            if not report.remaining:
                return report
        if sweeps >= LABEL_KILL_ATTEMPTS and time.monotonic() >= deadline:
            break
        time.sleep(delay)
        delay = min(delay * 2, 0.5)
    if last_error:
        errors.append(last_error)
    if report is not None and report.remaining:
        errors.append(f"{len(report.remaining)} container(s) remain after the label kill")
    return report
