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
from sentinel.killswitch.kill_path import call_bounded, datetime_to_ns, load_dependencies
from sentinel.killswitch.stop_request import execute_run_stop, execute_stop, record_reason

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
    the reason's redaction and the cross-process stop when no live kill switch takes it."""
    received_ns = _check(scope, run_id, channel, actor, received_at)
    live = switch if switch is not None else _armed_alive()
    if live is not None and not live.is_alive():
        live = None
    if settings is not None:
        safe_reason = record_reason(reason, settings)
    else:
        safe_reason = f"kill requested via {channel.value}"

    if live is not None:
        live.request_kill(scope, run_id, channel, actor, received_ns, safe_reason)  # step 1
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
        return KillReceipt(new_ulid(), received_at, scope, run_id, channel, True)

    if settings is None:
        raise KillRequestFailed(
            "no live kill switch in this process and no settings for a stop: nothing took it"
        )
    deps = load_dependencies(settings, kill_flag=KillFlag())
    if scope is KillScope.RUN:
        assert run_id is not None
        report = execute_run_stop(
            run_id, safe_reason, actor, stop_file=settings.stop_file, deps=deps,
            requested_at_ns=received_ns, channel=channel,
        )  # fmt: skip
    else:
        report = execute_stop(
            safe_reason, actor, ContainerScope.INSTANCE, stop_file=settings.stop_file, deps=deps,
            requested_at_ns=received_ns, channel=channel,
        )  # fmt: skip
    if not report.flag_persisted or report.errors:
        raise KillRequestFailed(
            "the kill request failed: " + ("; ".join(report.errors) or "not persisted")
        )
    return KillReceipt(new_ulid(), received_at, scope, run_id, channel, False)
