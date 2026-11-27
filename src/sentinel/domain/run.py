# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Run, its states, outcomes and reasons; kill and budget-stop records; StateStore;
the in-memory kill flag and the per-run cancellation token.

Sources: 03 §4, §5, §10; 02 §5, §7; 04 §4.5, §7; 09 §4, §7; 13 §2 L29, L35, L46, L48, L61,
L68; 14 L78, L87, L194.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol, Self

from pydantic import Field, model_validator

from sentinel.domain.common import Actor, ContractModel, Usd, UtcDatetime
from sentinel.domain.grammars import ProfileName, RepoId, Ulid
from sentinel.domain.workitem import Flag


class RunState(StrEnum):
    """State-machine state (03 §4). `ENDED` is the terminal state; the result is in `outcome`
    (13 §2 L68). AWAITING_APPROVAL is P1 and not built."""

    QUEUED = "QUEUED"
    TRIAGING = "TRIAGING"
    REPRODUCING = "REPRODUCING"
    FIXING = "FIXING"
    VERIFYING = "VERIFYING"
    PROPOSING = "PROPOSING"
    REPORTING = "REPORTING"
    ENDED = "ENDED"


class Outcome(StrEnum):
    """Terminal outcomes (02 §5)."""

    FIXED = "FIXED"
    NO_ACTION = "NO_ACTION"
    NEEDS_INFO = "NEEDS_INFO"
    ESCALATED = "ESCALATED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    ERROR = "ERROR"
    INTERRUPTED = "INTERRUPTED"


class ReasonCode(StrEnum):
    """Stop reasons ST-01...ST-15 (02 §7) plus the named reasons of 09 §4, §7 and 02 §3."""

    ST_01 = "ST-01"
    ST_02 = "ST-02"
    ST_03 = "ST-03"
    ST_04 = "ST-04"
    ST_05 = "ST-05"
    ST_06 = "ST-06"
    ST_07 = "ST-07"
    ST_08 = "ST-08"
    ST_09 = "ST-09"
    ST_10 = "ST-10"
    ST_11 = "ST-11"
    ST_12 = "ST-12"
    ST_13 = "ST-13"
    ST_14 = "ST-14"
    ST_15 = "ST-15"
    TRIAGE_INVALID = "triage_invalid"
    REVIEW_UNAVAILABLE = "review_unavailable"
    #: NO_ACTION for formats SENTINEL cannot read, such as audio (02 §3).
    UNSUPPORTED_FORMAT = "unsupported_format"


class Risk(StrEnum):
    """Run risk = max(deterministic level, triage `model_risk`); never lowered (04 §4.5; Q9)."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


RISK_ORDER = (Risk.LOW, Risk.MEDIUM, Risk.HIGH)


class SandboxLevel(StrEnum):
    """`docker` in v1 (13 §2 L68); `none` means live runs refuse (POL-23, ST-14)."""

    DOCKER = "docker"
    NONE = "none"


class Attempts(ContractModel):
    """Attempt counters: reproduce n of N, fix k of K (03 §5; REG Q4). N and K come from
    `sentinel.toml`; 2 and 3 are the planned values."""

    reproduce_used: int = Field(ge=0)
    reproduce_max: int = Field(ge=1)
    fix_used: int = Field(ge=0)
    fix_max: int = Field(ge=1)

    @model_validator(mode="after")
    def _within_limits(self) -> Self:
        if self.reproduce_used > self.reproduce_max or self.fix_used > self.fix_max:
            raise ValueError("attempts used exceed the limit")
        return self


class BudgetLimits(ContractModel):
    """Per-run limits (04 POL-16; 03 §5, §7). Day and lifetime caps live with the reservation
    in `llm/` (13 §2 L35; 14 L181, L194)."""

    max_steps: int = Field(ge=1)
    max_tool_calls: int = Field(ge=1)
    max_tokens: int = Field(ge=1)
    max_usd: Usd
    max_wall_seconds: int = Field(ge=1)


class Usage(ContractModel):
    """What a run used so far, plus open reservations (03 §10; 13 §2 L33, L36)."""

    steps: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    usd_settled: Usd = Decimal("0")
    usd_reserved: Usd = Decimal("0")
    wall_seconds: float = Field(default=0.0, ge=0)


class CancelRequest(ContractModel):
    """The run's cancel request (03 §10; 13 §4 P2-16 trace fields)."""

    at: UtcDatetime
    by: Actor
    reason: str = Field(max_length=500)


class Run(ContractModel):
    """One run of one work item (03 §10; 13 §4 P2-02 Run row)."""

    id: Ulid
    work_item_id: Ulid
    #: The trusted repository binding (15 L-F5, L-G28).
    repo_id: RepoId
    profile: ProfileName
    state: RunState
    outcome: Outcome | None = None
    reason: ReasonCode | None = None
    attempts: Attempts
    limits: BudgetLimits
    usage: Usage
    #: Role name -> model ID actually configured for this run (03 §7).
    models: dict[str, str]
    sandbox_level: SandboxLevel
    flags: tuple[Flag, ...] = ()
    risk: Risk = Risk.LOW
    #: POL-15 taint: set only by an actual exposure, never cleared (04 §4.5 (c); REG TA).
    taint: bool = False
    #: Counted security DENYs (POL-24; REG §7a D14b; 13 §2 L28).
    security_deny_count: int = Field(default=0, ge=0)
    created_at: UtcDatetime
    updated_at: UtcDatetime
    ended_at: UtcDatetime | None = None
    heartbeat_at: UtcDatetime | None = None
    cancel_request: CancelRequest | None = None
    #: The scripted marker that replay and the POL-27 export gate read (13 §2 L48). The same
    #: value is carried by the `run.created` event (14 L88).
    scripted: bool

    @model_validator(mode="after")
    def _terminal_consistency(self) -> Self:
        # 13 §2 L68: `state` ENDED exactly when an outcome is recorded.
        if (self.state is RunState.ENDED) != (self.outcome is not None):
            raise ValueError("state ENDED and a recorded outcome go together")
        if self.outcome is None and self.reason is not None:
            raise ValueError("a reason belongs to a recorded outcome")
        if (self.ended_at is not None) != (self.outcome is not None):
            raise ValueError("ended_at is set exactly when the run has ended")
        return self


# --- Kill switch and budget stop records (13 §2 L29, L46, L61; 14 L87) -------------------------


class KillScope(StrEnum):
    """Scope of a kill record (03 §10). v0 `stop` is global; per-run stop is P4-02 (L29)."""

    GLOBAL = "global"
    RUN = "run"


class KillChannel(StrEnum):
    """How a kill was requested (04 §7; 13 §4 P2-16 trace fields)."""

    CLI = "cli"
    STOP_FILE = "stop_file"
    SIGINT = "sigint"
    SIGTERM = "sigterm"
    DASHBOARD = "dashboard"
    HTTP = "http"
    WATCHDOG = "watchdog"


class KillSwitchRecord(ContractModel):
    """The persisted kill record (13 §2 L61; 03 §10). A global kill stays engaged across
    restarts until a CLI `rearm` (KS-I5); `rearmed_by` is the channel label `cli`, never a
    person's name (14 L87)."""

    scope: KillScope
    run_id: Ulid | None = None
    engaged: bool
    reason: str = Field(max_length=500)
    actor: Actor
    channel: KillChannel
    engaged_at: UtcDatetime
    rearmed_at: UtcDatetime | None = None
    rearmed_by: KillChannel | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (self.scope is KillScope.RUN) != (self.run_id is not None):
            raise ValueError("a run-scoped kill names its run, a global kill names none")
        if self.engaged and (self.rearmed_at is not None or self.rearmed_by is not None):
            raise ValueError("an engaged kill has not been rearmed")
        if not self.engaged and (self.rearmed_at is None or self.rearmed_by is None):
            raise ValueError("a cleared kill records when and through which channel")
        if self.rearmed_by not in (None, KillChannel.CLI):
            raise ValueError("rearm is CLI-only (04 §7; 03 §12)")
        return self


class BudgetStopCause(StrEnum):
    """Why the persisted global budget stop was set (13 §2 L46; 14 L194 items 1-2)."""

    #: HTTP 429 `rate_limit_error` with `error.details.error_code` `enforced_spend_limit_reached`.
    SPEND_LIMIT_429 = "spend_limit_429"
    #: HTTP 400 whose message starts "You have reached your specified ... API usage limits".
    CONSOLE_LIMIT_400 = "console_limit_400"
    #: A reservation would cross the lifetime cap (D19; `LIFETIME_CAP_USD`).
    LIFETIME_CAP = "lifetime_cap"


class BudgetStop(ContractModel):
    """The persisted global budget stop. Only a CLI `rearm --budget` clears it, and that never
    raises a cap or lifts the in-code daily cap (13 §2 L46; 14 L87, L194)."""

    engaged: bool
    cause: BudgetStopCause
    detail: str = Field(default="", max_length=500)
    engaged_at: UtcDatetime
    cleared_at: UtcDatetime | None = None
    cleared_by: KillChannel | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.engaged != (self.cleared_at is None):
            raise ValueError("cleared_at is set exactly when the stop is cleared")
        if (self.cleared_at is None) != (self.cleared_by is None):
            raise ValueError("cleared_at and cleared_by go together")
        if self.cleared_by not in (None, KillChannel.CLI):
            raise ValueError("rearm --budget is CLI-only")
        return self


class DaySpend(ContractModel):
    """Settled spend of one UTC day in this data directory (13 §2 L35)."""

    utc_day: date
    usd: Usd


class StateConflict(Exception):
    """A compare-and-set refused: the record changed since the caller read it (S5)."""


class StateStore(Protocol):
    """Small durable state (14 L78), implemented by P2-03 in SQLite. Every operation is atomic,
    and a write by another process (`stop`, `rearm`) is visible without a restart.

    Fail closed (13 §2 L29, "the stop cannot fail open"): a read that cannot complete raises;
    it never returns None. Callers treat a raised read of the kill record or the budget stop
    as engaged. Engaging always wins; clearing is a compare-and-set, so a `rearm` can never
    overwrite a newer `stop`. Setting the kill record never depends on an event write (04 §7
    step 2).
    """

    def read_kill_switch(self) -> KillSwitchRecord | None:
        """The current global kill record; None only if none was ever written."""
        ...

    def engage_kill(self, record: KillSwitchRecord) -> None:
        """Write an engaged record; always wins over any other record."""
        ...

    def rearm_kill(self, expected_engaged_at: datetime, rearmed_at: datetime) -> KillSwitchRecord:
        """Clear the engaged record whose `engaged_at` is `expected_engaged_at`, with
        `rearmed_by` = cli (14 L87). Raises StateConflict if the record changed."""
        ...

    def read_budget_stop(self) -> BudgetStop | None: ...

    def engage_budget_stop(self, stop: BudgetStop) -> None: ...

    def clear_budget_stop(self, expected_engaged_at: datetime, cleared_at: datetime) -> BudgetStop:
        """`rearm --budget`: compare-and-set like `rearm_kill`; never raises a cap (L46, L194)."""
        ...

    def read_day_spend(self, utc_day: date) -> DaySpend: ...

    def add_day_spend(self, utc_day: date, usd: Usd) -> DaySpend:
        """Atomically add settled spend to a UTC day and return the new total. The reservation
        lock itself stays in `llm/` (L35)."""
        ...


# --- In-memory kill flag and cancellation token (03 §3.1 steps 2 and 7, §3.2) -----------------


class KillFlag:
    """The global, in-memory kill flag: set with no I/O, so it cannot block (04 §7 step 1).

    The gate reads it at steps 2 and 7; container launch re-checks it before and after start.
    It is never cleared in-process: `rearm` clears the persisted record and a new process
    starts with a fresh flag (KS-I5).
    """

    __slots__ = ("_event",)

    def __init__(self) -> None:
        self._event = threading.Event()

    def engage(self) -> None:
        self._event.set()

    def is_engaged(self) -> bool:
        return self._event.is_set()

    def wait(self, timeout: float | None = None) -> bool:
        return self._event.wait(timeout)


class CancellationToken:
    """One per run, handed to the gate, the LLM client and container launch (13 §4 P2-08
    item 12). Thread-safe; cancelling does no I/O and cannot be undone.

    Callbacks run once, on the cancelling thread, right after the token is set. They must not
    block or do I/O: they only signal, for example `loop.call_soon_threadsafe(task.cancel)` to
    close an in-flight model stream (03 §3.2 step 3; REG C12). A failing callback never stops
    the cancel.
    """

    __slots__ = ("_callbacks", "_event", "_lock", "_reason")

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._reason: str | None = None
        self._callbacks: list[Callable[[], object]] = []

    def cancel(self, reason: str) -> None:
        with self._lock:
            if self._reason is None:
                self._reason = reason
            callbacks, self._callbacks = self._callbacks, []
        self._event.set()
        for callback in callbacks:
            try:
                callback()
            except Exception:
                pass  # a callback can never stop a cancel

    def add_callback(self, callback: Callable[[], object]) -> None:
        """Run `callback` on cancel; at once if the token is already cancelled."""
        with self._lock:
            if self._reason is None:
                self._callbacks.append(callback)
                return
        callback()

    def is_cancelled(self) -> bool:
        return self._event.is_set()

    @property
    def reason(self) -> str | None:
        return self._reason

    def wait(self, timeout: float | None = None) -> bool:
        return self._event.wait(timeout)
