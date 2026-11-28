# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Test doubles and builders for the P2-04 tests.

- `RecordingSink`: an EventSink that keeps every draft and blob in memory (P2-03 builds the real
  one); it can be told to fail, to test the fail-closed paths.
- `MemoryStateStore`: the StateStore contract in memory (P2-03 builds the SQLite one).
- `FakeGate`: the ModelCallGate steps 1-3 as `domain/budget.py` describes them (log
  `llm.request`, kill, budget through the real `SpendLedger`); P2-06a builds the real gate.
- Settings are loaded with the lead's `load_settings` from the committed `sentinel.toml`, with a
  temporary project root and temporary state and cache directories, so no test touches the
  user's real host records or a real `.env`.
"""

from __future__ import annotations

import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sentinel.config import Settings, load_settings
from sentinel.domain.actions import CodeAction
from sentinel.domain.budget import BudgetRefusal, ModelAdmission, ModelAttempt
from sentinel.domain.common import Actor, Requester, new_ulid, sha256_hex
from sentinel.domain.events import (
    BlobWriteResult,
    EventDraft,
    EventScope,
    EventType,
    LlmRequestData,
    TraceHead,
    WriteResult,
    WriteStatus,
)
from sentinel.domain.llm import LlmCallRequest, Role
from sentinel.domain.policy import Decision, GateStage, PolicyDecision, RuleOutcome
from sentinel.domain.run import (
    BudgetStop,
    CancellationToken,
    DaySpend,
    KillChannel,
    KillFlag,
    RunState,
    StateConflict,
)
from sentinel.llm.budget import SpendLedger

REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG_FILE = REPO_ROOT / "sentinel.toml"


# --- Settings ----------------------------------------------------------------------------------


def make_settings(tmp_path: Path) -> Settings:
    """The committed configuration with a temporary project root, state and cache directories."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    environ = {
        "HOME": str(home),
        "XDG_STATE_HOME": str(tmp_path / "xdg-state"),
        "XDG_CACHE_HOME": str(tmp_path / "xdg-cache"),
    }
    project = tmp_path / "project"
    project.mkdir(exist_ok=True)
    return load_settings(project, config_file=CONFIG_FILE, environ=environ)


# --- Event sink --------------------------------------------------------------------------------


@dataclass
class RecordingSink:
    drafts: list[EventDraft] = field(default_factory=list)
    blobs: dict[str, bytes] = field(default_factory=dict)
    fail_types: set[EventType] = field(default_factory=set)
    fail_blobs: bool = False
    #: P4-INT: the `run_id` of every `put_blob` call (the per-run blob cap, L-J7).
    blob_run_ids: list[str | None] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def write(self, draft: EventDraft) -> WriteResult:
        with self._lock:
            if draft.type in self.fail_types:
                return WriteResult(status=WriteStatus.FAILED, error_class="disk_full")
            self.drafts.append(draft)
            seq = len(self.drafts)
        return WriteResult(status=WriteStatus.PERSISTED, seq=seq, hash="0" * 64)

    def put_blob(self, data: bytes, *, run_id: str | None = None) -> BlobWriteResult:
        self.blob_run_ids.append(run_id)
        if self.fail_blobs:
            return BlobWriteResult(status=WriteStatus.FAILED, error_class="disk_full")
        digest = sha256_hex(data)
        self.blobs[digest] = data
        return BlobWriteResult(status=WriteStatus.PERSISTED, sha256=digest)

    def head(self, scope: EventScope, run_id: str | None = None) -> TraceHead:
        return TraceHead(scope=scope, run_id=run_id, seq=len(self.drafts))

    def close_run(self, run_id: str, outcome: Any) -> WriteResult:  # pragma: no cover - unused
        return WriteResult(status=WriteStatus.PERSISTED, seq=1, hash="0" * 64)

    def of_type(self, event_type: EventType) -> list[EventDraft]:
        return [draft for draft in self.drafts if draft.type is event_type]

    def payloads(self, event_type: EventType) -> list[Any]:
        return [draft.payload() for draft in self.of_type(event_type)]

    def types(self) -> list[EventType]:
        return [draft.type for draft in self.drafts]


# --- State store -------------------------------------------------------------------------------


class MemoryStateStore:
    """StateStore in memory. `fail_reads` makes every read raise (the fail-closed path)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop: BudgetStop | None = None
        self._days: dict[date, Decimal] = {}
        self.fail_reads = False
        self.fail_day_writes = False

    def read_kill_switch(self) -> None:  # pragma: no cover - not used by P2-04
        return None

    def engage_kill(self, record: Any) -> None:  # pragma: no cover
        raise NotImplementedError

    def rearm_kill(
        self, expected_engaged_at: datetime, rearmed_at: datetime
    ) -> Any:  # pragma: no cover
        raise NotImplementedError

    def read_budget_stop(self) -> BudgetStop | None:
        with self._lock:
            if self.fail_reads:
                raise OSError("state store unreadable")
            return self._stop

    def engage_budget_stop(self, stop: BudgetStop) -> None:
        with self._lock:
            self._stop = stop

    def clear_budget_stop(self, expected_engaged_at: datetime, cleared_at: datetime) -> BudgetStop:
        with self._lock:
            stop = self._stop
            if stop is None or not stop.engaged or stop.engaged_at != expected_engaged_at:
                raise StateConflict("the budget stop changed")
            cleared = stop.model_copy(
                update={"engaged": False, "cleared_at": cleared_at, "cleared_by": KillChannel.CLI}
            )
            self._stop = BudgetStop.model_validate(cleared.model_dump())
            return self._stop

    def read_day_spend(self, utc_day: date) -> DaySpend:
        with self._lock:
            if self.fail_reads:
                raise OSError("state store unreadable")
            return DaySpend(utc_day=utc_day, usd=self._days.get(utc_day, Decimal("0")))

    def add_day_spend(self, utc_day: date, usd: Decimal) -> DaySpend:
        with self._lock:
            if self.fail_day_writes:
                raise OSError("state store not writable")
            self._days[utc_day] = self._days.get(utc_day, Decimal("0")) + usd
            return DaySpend(utc_day=utc_day, usd=self._days[utc_day])


# --- Ledger and gate ---------------------------------------------------------------------------


def make_ledger(
    settings: Settings,
    store: MemoryStateStore | None = None,
    sink: RecordingSink | None = None,
    **overrides: Any,
) -> SpendLedger:
    values: dict[str, Any] = {
        "state_store": store or MemoryStateStore(),
        "lifetime_cap_usd": settings.budget.lifetime_usd,
        "host_day_cap_usd": settings.host_day_usd,
        "host_state_dir": settings.host_state_dir,
        "host_cache_dir": settings.host_cache_dir,
        "data_dir": settings.data_dir,
        "sink": sink,
    }
    values.update(overrides)
    return SpendLedger(**values)


def _decision(
    attempt: ModelAttempt,
    verdict: Decision,
    stage: GateStage,
    rules: Iterable[tuple[str, Decision]],
) -> PolicyDecision:
    outcomes = tuple(RuleOutcome(rule_id=rule, outcome=outcome) for rule, outcome in rules)
    return PolicyDecision(
        decision=verdict,
        stage=stage,
        run_id=attempt.run_id,
        state=attempt.state,
        requester=Requester.CODE,
        action=CodeAction.LLM_CALL,
        model_supplied=frozenset(),
        rules=outcomes,
        full_reason=f"{stage.value}: {verdict.value}",
        short_reason=f"{stage.value}: {verdict.value}",
        counted=False,
        code_derived_deny=False,
    )


class FakeGate:
    """Steps 1-3 of the gate for model calls: log `llm.request`, kill (POL-18), budget (POL-16)."""

    def __init__(
        self,
        ledger: SpendLedger,
        sink: RecordingSink,
        *,
        kill: KillFlag | None = None,
        token: CancellationToken | None = None,
    ) -> None:
        self.ledger = ledger
        self.sink = sink
        self.kill = kill or KillFlag()
        self.token = token
        self.attempts: list[ModelAttempt] = []

    def admit_model_attempt(self, attempt: ModelAttempt) -> ModelAdmission:
        self.attempts.append(attempt)
        draft = EventDraft(
            scope=EventScope.RUN,
            run_id=attempt.run_id,
            type=EventType.LLM_REQUEST,
            state=attempt.state,
            actor=Actor.AGENT,
            summary=f"llm.request {attempt.role} attempt {attempt.attempt}",
            data=LlmRequestData(
                role=attempt.role,
                model=attempt.model,
                attempt=attempt.attempt,
                prompt_id=attempt.prompt_id,
                prompt_sha256=attempt.prompt_sha256,
                reservation_usd=attempt.worst_case_usd,
                provenance=attempt.provenance,
            ).model_dump(mode="json"),
        )
        if not self.sink.write(draft).persisted:
            return ModelAdmission(
                decision=_decision(
                    attempt, Decision.DENY, GateStage.REQUEST_LOG, [("POL-18", Decision.DENY)]
                ),
                reservation=None,
            )
        if self.kill.is_engaged() or (self.token is not None and self.token.is_cancelled()):
            return ModelAdmission(
                decision=_decision(
                    attempt, Decision.DENY, GateStage.KILL, [("POL-18", Decision.DENY)]
                ),
                reservation=None,
            )
        reserved = self.ledger.reserve(
            attempt.run_id, attempt.role, attempt.model, attempt.attempt, attempt.worst_case_usd
        )
        if isinstance(reserved, BudgetRefusal):
            return ModelAdmission(
                decision=_decision(
                    attempt,
                    Decision.BUDGET_EXHAUSTED,
                    GateStage.BUDGET,
                    [("POL-18", Decision.ALLOW), ("POL-16", Decision.BUDGET_EXHAUSTED)],
                ),
                reservation=None,
            )
        return ModelAdmission(
            decision=_decision(
                attempt,
                Decision.ALLOW,
                GateStage.KILL_RECHECK,
                [("POL-18", Decision.ALLOW), ("POL-16", Decision.ALLOW)],
            ),
            reservation=reserved,
        )


# --- Requests ----------------------------------------------------------------------------------


def strict_tool(name: str = "finish_state") -> dict[str, Any]:
    return {
        "name": name,
        "description": "Ends the state with a short summary of what was done.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"summary": {"type": "string"}},
            "required": ["summary"],
            "additionalProperties": False,
        },
    }


OUTPUT_FORMAT = {
    "type": "json_schema",
    "schema": {
        "type": "object",
        "properties": {"verdict": {"type": "string", "enum": ["pass", "fail"]}},
        "required": ["verdict"],
        "additionalProperties": False,
    },
}


def make_request(
    role: Role = Role.FIXER,
    *,
    run_id: str | None = None,
    messages: tuple[dict[str, Any], ...] | None = None,
    state: RunState | None = None,
) -> LlmCallRequest:
    loop = role in (Role.REPRODUCER, Role.FIXER)
    return LlmCallRequest(
        run_id=run_id or new_ulid(),
        state=state or (RunState.FIXING if loop else RunState.TRIAGING),
        role=role,
        prompt_id=f"{role.value}@1",
        system="You are a careful assistant. " * 40,
        messages=messages or ({"role": "user", "content": "Start."},),
        tools=(strict_tool(),) if loop else (),
        output_format=None if loop else OUTPUT_FORMAT,
    )


def register(ledger: SpendLedger, settings: Settings, run_id: str, profile: str = "judge") -> None:
    caps = settings.profile(profile)
    ledger.register_run(run_id, run_usd=caps.run_usd, day_usd=caps.day_usd)
