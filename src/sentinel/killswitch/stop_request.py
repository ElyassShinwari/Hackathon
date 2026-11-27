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
"""

from __future__ import annotations

import errno
import os
import stat
import tempfile
import time
from pathlib import Path
from typing import Any, Final, Literal

from pydantic import Field, ValidationError

from sentinel.domain.common import Actor, ContractModel
from sentinel.domain.events import KillStepTiming
from sentinel.domain.run import KillChannel, KillFlag, StateStore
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
    kill_acknowledged_draft,
    kill_completed_draft,
    kill_record_for,
    kill_requested_draft,
    load_dependencies,
    ns_to_datetime,
    write_event,
)

#: The STOP file is read only up to this size; anything larger is still a STOP.
STOP_FILE_MAX_BYTES: Final = 4096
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


def read_stop_file(path: Path) -> StopFileContent | None:
    """The content of a regular STOP file, or None. Never follows a symlink and never blocks
    on a FIFO; reads at most STOP_FILE_MAX_BYTES."""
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
    if len(data) > STOP_FILE_MAX_BYTES:
        return None
    try:
        return StopFileContent.model_validate_json(data)
    except ValidationError:
        return None


def stop_file_mtime_ns(path: Path) -> int | None:
    try:
        return os.lstat(path).st_mtime_ns
    except OSError:
        return None


def write_stop_file(path: Path, content: StopFileContent) -> None:
    """Create or replace the STOP file atomically, owner-only, and sync it to disk."""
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


def refuse_if_stopped(*, stop_file: Path, state_store: StateStore) -> None:
    """Raise KillEngaged while the STOP file exists or the persisted kill record is engaged.
    A record that cannot be read counts as engaged (StateStore contract). P2-08's `start_run`
    calls it before its first gate call; P2-10's `ingest` before `create_run`."""
    if stop_file_present(stop_file):
        raise KillEngaged("the STOP file exists: run `sentinel rearm` after removing it")
    try:
        record = state_store.read_kill_switch()
    except Exception as exc:
        raise KillEngaged(f"the kill record cannot be read ({type(exc).__name__})") from exc
    if record is not None and record.engaged:
        raise KillEngaged(
            f"the global kill is engaged (via {record.channel.value}): run `sentinel rearm`"
        )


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
        raise ValueError("per-run stop arrives in P4-02; v0 `stop` is global (13 §2 L29)")
    requested_at_ns = time.time_ns()
    # R2-08: the STOP file is the fastest, dependency-free channel, so it is written before
    # anything is built; execute_stop writes it again (atomic, idempotent) and reports a failure.
    try:
        write_stop_file(
            settings.stop_file,
            StopFileContent(
                requested_at_ns=requested_at_ns, channel=KillChannel.CLI, actor=actor
            ),
        )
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
    )


def execute_stop(
    reason: str,
    actor: Actor,
    scope: ContainerScope,
    *,
    stop_file: Path,
    deps: Dependencies,
    requested_at_ns: int | None = None,
) -> StopReport:
    """The body of `stop` with its dependencies passed in (the test seam)."""
    if scope is ContainerScope.RUN:
        raise ValueError("per-run stop arrives in P4-02; v0 `stop` is global (13 §2 L29)")
    if requested_at_ns is None:
        requested_at_ns = time.time_ns()
    start_mono = time.monotonic_ns()
    start_wall = time.time_ns()
    errors: list[str] = list(deps.missing)
    request = KillRequest(
        channel=KillChannel.CLI,
        actor=actor,
        reason=reason,
        requested_at_ns=requested_at_ns,
        time_source="the stop call",
        containers=scope,
    )

    def ms(mono_ns: int) -> int:
        return max(0, round(((start_wall - requested_at_ns) + (mono_ns - start_mono)) / 1e6))

    steps: list[KillStepTiming] = []

    # 1. The STOP file: the gate signal every run process of this data directory watches.
    try:
        write_stop_file(
            stop_file,
            StopFileContent(
                requested_at_ns=requested_at_ns,
                channel=request.channel,
                actor=request.actor,
            ),
        )
        file_written = True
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
                f"killed {len(containers.killed)}, remaining {len(containers.remaining)} "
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
        )
        job = writer.submit(lambda: write_event(sink, completed))
        if not (job.wait(STOP_FINISH_WAIT_S) and job.result is not None and job.result.persisted):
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


def _sweep(deps: Dependencies, scope: ContainerScope, errors: list[str]) -> LabelKillReport | None:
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
            report = deps.label_killer.kill_by_label(scope)
        except Exception as exc:
            last_error = f"label kill failed: {type(exc).__name__}"
        else:
            last_error = ""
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
