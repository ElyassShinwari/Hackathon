# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`request_kill`: the one entry for every kill channel and both scopes (P4-02; 16 L-I50).

Sources: 04 §7 (channels; step 1 has no I/O); 16 L-I12, L-I14, L-I28, L-I50, L-J3; 13 §2 L29,
L64; the lead's pin of the L-I50 interface (2026-11-28): raise on any failure, never return a
falsy value; on success a receipt with a `request_id` and the `received_at`.

`request_kill(scope, run_id, channel, actor, received_at)`:
- In a process with a live armed kill switch (the runner, `serve --inbox`): step 1 at once and
  with no I/O (the global flag, or the run's token), then the kill thread is woken and runs the
  kill path; then the request is persisted here as well (the global record, or the per-run
  request file), bounded by `PERSIST_WAIT_S`, so it is on disk when the receipt is returned,
  even for a run this process does not host (a queued run): `start_run` then refuses it.
- Without one (a dashboard process with no runner, or a kill thread that died, L-I14), it acts
  as `stop` does from another process: the global record, the STOP file and the instance's
  label kill, or the per-run request and that run's label kill.
- Any failure raises `KillRequestFailed`: invalid arguments, nothing that can take the request,
  a request not persisted in time, or any step of the cross-process stop that failed. Step 1
  is applied before persistence is tried, so a failure never leaves the gate open.

The caller passes the time it received the request (`received_at`), so the latency is measured
from the channel itself (KS-I6). P4-03's dashboard and HTTP route only calls this function
with channel `dashboard` or `http` (L-J3); all kill logic stays in `killswitch/`. The caller's
free-text reason reaches SQLite only redacted (`record_reason`, L64); without settings a fixed
code-built reason is used.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from sentinel.domain.common import Actor, is_ulid, new_ulid
from sentinel.domain.run import KillChannel, KillFlag, KillScope
from sentinel.domain.sandbox import ContainerScope
from sentinel.killswitch.kill_path import (
    call_bounded,
    container_counts,
    datetime_to_ns,
    load_dependencies,
)
from sentinel.killswitch.stop_request import (
    StopFileContent,
    execute_run_stop,
    execute_stop,
    record_reason,
    write_stop_file,
)

#: The channels that reach `request_kill` (signals and STOP files are watched by the thread).
ENTRY_CHANNELS: Final = frozenset(
    {KillChannel.CLI, KillChannel.DASHBOARD, KillChannel.HTTP, KillChannel.WATCHDOG}
)
#: The longest `request_kill` waits for the request to be on disk in the in-process path.
#: Step 1 has already closed the gate; this bound only decides between receipt and raise.
PERSIST_WAIT_S: Final = 2.0


class KillRequestFailed(RuntimeError):
    """`request_kill` did not take the request (invalid arguments, nothing to act on, or not
    persisted). When it could, step 1 already closed the gate: a failure is fail closed."""


@dataclass(frozen=True)
class KillReceipt:
    """A taken kill request: persisted, and handed to a kill path. Never falsy."""

    #: A new ULID for this request (for the caller's response and log).
    request_id: str
    #: The time the caller received the request, as passed (aware UTC).
    received_at: datetime
    scope: KillScope
    run_id: str | None
    channel: KillChannel
    #: True when this process's live kill thread took it; False for the cross-process stop.
    in_process: bool

    def __bool__(self) -> bool:
        return True


def _check(
    scope: KillScope, run_id: str | None, channel: KillChannel, actor: Actor, received_at: datetime
) -> int:
    if not isinstance(scope, KillScope) or not isinstance(actor, Actor):
        raise KillRequestFailed("invalid kill request: scope is a KillScope, actor an Actor")
    if channel not in ENTRY_CHANNELS:
        raise KillRequestFailed(
            f"invalid kill request: {getattr(channel, 'value', channel)} is not an entry channel"
        )
    if scope is KillScope.RUN:
        if not isinstance(run_id, str) or not is_ulid(run_id):
            raise KillRequestFailed("invalid kill request: a run kill names the run's ULID")
    elif run_id is not None:
        raise KillRequestFailed("invalid kill request: a global kill names no run")
    if not isinstance(received_at, datetime) or received_at.tzinfo is None:
        raise KillRequestFailed("invalid kill request: received_at is an aware UTC datetime")
    return datetime_to_ns(received_at)


def _armed_alive() -> Any:
    from sentinel.killswitch.thread import KillSwitchUnavailable, current

    try:
        switch = current()
    except KillSwitchUnavailable:
        return None
    return switch if switch.is_alive() else None


def _safe_reason(reason: str, settings: Any, channel: KillChannel) -> str:
    if settings is not None:
        return record_reason(reason, settings)
    return f"kill requested via {channel.value}"


def _index_knows(ledger_reader: Any, run_id: str) -> bool | None:
    """The run index's answer (P4-02r M2): True or False, None when it cannot be asked."""
    read_run = getattr(ledger_reader, "read_run", None)
    if read_run is None:
        return None
    try:
        return read_run(run_id) is not None
    except Exception:
        return None


def _unknown(run_id: str, why: str) -> KillRequestFailed:
    return KillRequestFailed(f"unknown run {run_id}: {why}")


def _took_effect(report: Any) -> str:
    parts = []
    if report.stop_file_written:
        parts.append("the STOP file or per-run request was written")
    if report.flag_persisted:
        parts.append("the request was persisted")
    # RT-AUD-03: this stop's own kills, and apart from them what another kill path removed.
    if report.containers.killed or report.containers.already_gone:
        parts.append(container_counts(report.containers))
    return "; ".join(parts) or "nothing"


def request_kill(
    scope: KillScope,
    run_id: str | None,
    channel: KillChannel,
    actor: Actor,
    received_at: datetime,
    *,
    reason: str = "kill requested",
    settings: Any = None,
    switch: Any = None,
) -> KillReceipt:
    """The L-I50 entry. Returns a KillReceipt or raises KillRequestFailed; never returns a
    falsy value. `switch` overrides the process's armed kill switch (tests); `settings` gives
    the reason's redaction and the cross-process stop when no live kill switch takes it.

    A run kill names a run that is registered with the live kill switch or is in this data
    directory's run index; an unknown run raises before anything is written (P4-02r M2). When
    the index cannot be asked, the request is still persisted (a run that exists is stopped),
    and the call raises, saying so. In-process, the receipt comes within `PERSIST_WAIT_S`; the
    cross-process path returns after the whole stop (the 200 ms record bound, the label sweep
    up to its 3 s deadline and the bounded finish waits; P4-02r L12)."""
    received_ns = _check(scope, run_id, channel, actor, received_at)
    # The receipt's ID is fixed first, so kill.requested names it (L-I50; contract A7).
    request_id = new_ulid()
    live = switch if switch is not None else _armed_alive()
    if live is not None and not live.is_alive():
        live = None

    if live is not None:
        known: bool | None = True
        if scope is KillScope.RUN:
            assert run_id is not None
            known = live.knows_run(run_id)
            if known is False:
                raise _unknown(run_id, "not registered here and not in this data directory's index")
        safe_reason = _safe_reason(reason, settings, channel)
        live.request_kill(  # step 1
            scope, run_id, channel, actor, received_ns, safe_reason, request_id=request_id
        )
        job = call_bounded(
            lambda: live.persist_request(scope, run_id, channel, actor, received_ns, safe_reason),
            "sentinel-kill-request-persist",
        )
        if not job.wait(PERSIST_WAIT_S):
            raise KillRequestFailed(
                f"the kill request was not persisted within {PERSIST_WAIT_S:g} s; the gate is "
                "closed and the kill path runs"
            )
        if job.error is not None:
            raise KillRequestFailed(
                f"the kill request was not persisted ({type(job.error).__name__}); the gate is "
                "closed and the kill path runs"
            )
        if known is None:
            assert run_id is not None
            raise _unknown(run_id, "the run index could not be read; the request was persisted")
        return KillReceipt(request_id, received_at, scope, run_id, channel, True)

    if settings is None:
        raise KillRequestFailed(
            "no live kill switch in this process and no settings for a stop: nothing took it"
        )
    if scope is KillScope.GLOBAL:
        # P4-02r L1: the gate-closing STOP file first, before any setup I/O (as `stop`, R2-08).
        try:
            write_stop_file(
                settings.stop_file,
                StopFileContent(requested_at_ns=received_ns, channel=channel, actor=actor),
            )
        except OSError:
            pass  # execute_stop writes it again and reports a failure
    safe_reason = _safe_reason(reason, settings, channel)
    deps = load_dependencies(settings, kill_flag=KillFlag())
    problems: list[str] = []
    if scope is KillScope.RUN:
        assert run_id is not None
        known = _index_knows(deps.ledger_reader, run_id)
        if known is False:
            raise _unknown(run_id, "not in this data directory's run index; nothing was written")
        if known is None:
            problems.append(f"unknown run {run_id}: the run index could not be read")
        report = execute_run_stop(
            run_id, safe_reason, actor, stop_file=settings.stop_file, deps=deps,
            requested_at_ns=received_ns, channel=channel, request_id=request_id,
        )  # fmt: skip
    else:
        report = execute_stop(
            safe_reason, actor, ContainerScope.INSTANCE, stop_file=settings.stop_file, deps=deps,
            requested_at_ns=received_ns, channel=channel, request_id=request_id,
        )  # fmt: skip
    if not report.flag_persisted:
        problems.append("not persisted")
    problems.extend(report.errors)
    if problems:
        # P4-02r L2: say what already took effect, so the caller can show "may have stopped".
        raise KillRequestFailed(
            "the kill request failed: " + "; ".join(problems) + f". Took effect: {_took_effect(report)}"
        )
    return KillReceipt(request_id, received_at, scope, run_id, channel, False)
