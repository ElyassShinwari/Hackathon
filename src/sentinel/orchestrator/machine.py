# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The run state machine: bounded tool loops, evidence-bound guards and V1-V6 (P2-08; V6 P3-06a).

Sources: 03 §3.1, §3.2, §4, §5, §6, §9; 04 §4, §7; 09 §1-§3, §5, §6, §9; 02 §6, §7; 05 §4;
REG J-03, J-10, Q2, Q4, Q6, Q7, Q11, §7a O1, O3, M1, P1; 13 §2 L12-L29, L33-L43, L46-L59,
L62-L68; 14 L133, L140, L157-L160, L168, L178, L180, L194, L200, L202-L209.

States and outcomes are those of 03 §4 (`ENDED` is the terminal state, the result is in
`outcome`, L68). Every action passes the ToolGate: model calls through the client's per-attempt
gate entry (kill and budget steps, L28, L36), tool calls through `run_model_turn` (L21), and every
code-started action (worktree preparation, the V1 re-run, V2-V4, the Workspace reads, commit,
push and PR) through `run_code_action` with a gate-issued permit where one is needed (L18, L53).

Writers of terminal records (L58): the kill thread writes CANCELLED; this module writes every
other outcome and its report. When the run's token is cancelled, nothing terminal is written
here: the kill thread does it (P2-16 integration note); a run the kill switch never knew is closed
here as CANCELLED so it cannot stay open.
"""

from __future__ import annotations

import asyncio
import hashlib
import random
import re
import sys
import threading
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any, Final, Protocol

from pydantic import ValidationError

from sentinel.domain.actions import CodeAction, ToolName
from sentinel.domain.common import (
    POL24_THRESHOLD,
    Actor,
    Provenance,
    Requester,
    branch_name,
    new_ulid,
    request_hash,
    sha256_hex,
    utc_now,
)
from sentinel.domain.events import (
    EventDraft,
    EventScope,
    EventSink,
    EventType,
    EvidenceRecordedData,
    FlagRaisedData,
    RetryScheduledData,
    RunCreatedData,
    RunOutcomeData,
    StateTransitionData,
)
from sentinel.domain.evidence import (
    Evidence,
    EvidenceKind,
    EvidenceStatus,
    FailureSignature,
    LedgerAction,
    LedgerEntry,
    LedgerReader,
    LedgerStatus,
    ReplyDraftRequest,
)
from sentinel.domain.forge import (
    CommitRequest,
    CommitResult,
    Forge,
    OpenPrRequest,
    PrRecord,
    PushRequest,
    PushResult,
)
from sentinel.domain.grammars import is_rule_id
from sentinel.domain.llm import (
    ErrorClass,
    LlmCallRequest,
    LlmCallResult,
    LlmClient,
    ModelAdapter,
    Role,
    StopReason,
)
from sentinel.domain.policy import (
    Decision,
    GateRequest,
    PermitRegistry,
    PolicyDecision,
    binding_for,
)
from sentinel.domain.registry import RepoEntry
from sentinel.domain.run import (
    Attempts,
    KillFlag,
    Outcome,
    ReasonCode,
    Risk,
    Run,
    RunState,
    SandboxLevel,
    StateStore,
    Usage,
)
from sentinel.domain.sandbox import (
    PrepareFromRevisionRequest,
    PrepareFromTreeRequest,
    ReleaseRequest,
    RunKind,
    Sandbox,
    SandboxAction,
    SandboxRunRequest,
    SandboxRunResult,
    WorktreeHandle,
)
from sentinel.domain.seams import DEFAULT_TRIGGER, RunHandle, Trigger, run_provenance
from sentinel.domain.tools import (
    FactKind,
    FinishFixingInput,
    FinishReproducingInput,
    RunContext,
    SuspectedLocation,
    Workspace,
    WorkspaceDiff,
)
from sentinel.domain.triage import (
    MissingInformation,
    TriageResult,
    TriageStopFacts,
    render_summary,
)
from sentinel.domain.workitem import (
    Flag,
    FlagCategory,
    FlagLocation,
    FlagLocationKind,
    FlagSource,
    WorkItem,
)
from sentinel.orchestrator import checks, retry, triage, triage_input
from sentinel.orchestrator.conversation import (
    REPROMPT_TEXT,
    first_user_turn_fixing,
    first_user_turn_reproducing,
    footer,
    system_prompt,
    tool_definitions,
    tool_result_blocks,
    untrusted_block,
)
from sentinel.orchestrator.limits import (
    CONTEXT_RESTART_BYTES,
    FEEDBACK_MAX_CHARS,
    HEARTBEAT_SECONDS,
    LoopLimits,
    budget_limits,
)
from sentinel.orchestrator.recovery import refuse_resume
from sentinel.orchestrator.report import (
    DRAFT_NAMES,
    ENTROPY_SLOT_SUFFIX,
    ProposalText,
    ReportFacts,
    TemplateRefused,
    build_proposal_text,
    contradiction_quote,
    flag_worthy,
    flagged_span_check,
    render_report,
    render_stop_documents,
    report_ref,
    report_secret_free,
    trace_link,
    write_report,
)
from sentinel.orchestrator.table import RunTable
from sentinel.orchestrator.triage_route import RouteKind
from sentinel.orchestrator.v6 import V6Facts, V6Review, V6Route, header_checks, mode_facts
from sentinel.policy import rules
from sentinel.policy.outbound import slot_flag
from sentinel.policy.risk import deterministic_level, run_risk
from sentinel.policy.write_rules import (
    ChangeSet,
    DiffLimits,
    canonical_path,
)
from sentinel.prompts import FIXER_PROMPT_ID, REPRODUCER_PROMPT_ID, TRIAGE_PROMPT_ID
from sentinel.report import hooks as report_hooks
from sentinel.report.model import ModelSlots, RegressionTest, StopFacts
from sentinel.tools.gate import (
    CallStatus,
    CodeActionOutcome,
    GateUsageError,
    ModelToolCall,
    ToolCallOutcome,
    ToolGate,
    TurnOutcome,
    cap_text,
)
from sentinel.tools.read_work_item import ReproEvidenceView

__all__ = [
    "KillSwitchPort",
    "Orchestrator",
    "OrchestratorConfig",
    "RunIndex",
]

#: Placeholder for `run.created`'s key fingerprint: P2-03's writer replaces it (14 L185).
_FINGERPRINT_PLACEHOLDER: Final = "0" * 16
#: Seconds `start_run` waits for the kill thread to record a CANCELLED run (P2-16 note).
KILL_WAIT_SECONDS: Final = 5.0
#: The backstop on that wait (review R1-02): far above the kill path's own bounds.
KILL_WAIT_TOTAL_SECONDS: Final = 30.0
#: Rules whose ESCALATE maps to a 02 §7 reason.
_ESCALATE_REASONS: Final = {
    "POL-07": ReasonCode.ST_06,
    "POL-06": ReasonCode.ST_07,
    "POL-05": ReasonCode.ST_07,
    "POL-14": ReasonCode.ST_09,
    "POL-15": ReasonCode.ST_09,
    "POL-24": ReasonCode.ST_09,
}
_MODULES_NOT_IN_REPO: Final = frozenset(sys.stdlib_module_names) | {"pytest", "_pytest"}
#: Gated base-tree reads the V1 static AST check may make (two candidate paths per module):
#: a test naming more modules is rejected, so the trail stays bounded (fail closed).
MAX_STATIC_CHECK_READS: Final = 64


# --- Collaborator protocols ----------------------------------------------------------------------


class RunIndex(Protocol):
    """P2-03's `SqliteIndex.save_run` (14 L200): called on every state change."""

    def save_run(self, run: Run) -> None: ...


class KillSwitchPort(Protocol):
    """What `start_run` needs from P2-16's armed `KillSwitch` (`killswitch.current()`)."""

    def register_run(self, registration: Any) -> None: ...

    def unregister_run(self, run_id: str) -> None: ...

    def wait_done(self, timeout: float | None = None) -> Any: ...

    def wait_kill(self, run_id: str, timeout: float | None = None) -> Any:
        """P4-02 (M1): the run kill or the global kill that ends this run, whichever finishes
        first; None when neither finished in time."""
        ...

    def heartbeat(self, run_id: str) -> None:
        """P4-02 (L-I37): the run's in-memory beat, which the watchdog reads; no I/O."""
        ...


class ChangeSetSource(Protocol):
    """The gate's write policy (`ChangeSetWritePolicy.change_set`): the run's tool-made edits."""

    def change_set(self, run_id: str) -> ChangeSet: ...


class V5Redactor(Protocol):
    """P2-06c's Redactor as POL-10 uses it."""

    max_input_chars: int

    def scan(self, text: str) -> Any: ...


LlmFactory = Callable[[str, ModelAdapter | None], LlmClient]
BudgetRegistrar = Callable[[str, Decimal, Decimal], None]


@dataclass(frozen=True)
class OrchestratorConfig:
    """Trusted configuration the state machine reads (the lead's settings, 03 §11)."""

    repos: Mapping[str, RepoEntry]
    #: Profile name -> object with `run_usd`, `day_usd` and `role(name).model`.
    profiles: Mapping[str, Any]
    loop: LoopLimits
    diff_limits: DiffLimits
    stop_file: Path
    report_dir: Path
    #: The forge is the local one (`forge.kind`). Since P3-06a no forge takes a V6 `not_built`
    #: record (15 L-E11); the local forge's own acceptance goes with P3-16 (L-E31).
    forge_is_local: bool
    heartbeat_seconds: float = HEARTBEAT_SECONDS
    kill_wait_seconds: float = KILL_WAIT_SECONDS
    #: The longest `start_run` waits for a kill path that has claimed or may still claim the
    #: run; each step of the kill path is bounded (L29, L210), so this is a backstop.
    kill_wait_total_seconds: float = KILL_WAIT_TOTAL_SECONDS
    #: `triage.user_turn_max_chars` (P3-05 proposal; P3-INT).
    triage_user_turn_max_chars: int = triage_input.TRIAGE_USER_TURN_MAX_CHARS
    #: The PROPOSING retry layer (L-I21, L-I22): planning defaults, never measured values.
    forge_retry: retry.ForgeRetryPolicy = retry.ForgeRetryPolicy()
    #: P4-02 call site 3 (L-I28): `start_run` also refuses while the host-level STOP file of
    #: `stop --all-instances` exists. None: not configured (tests).
    host_stop_file: Path | None = None
    #: P4-01 call sites 5 and 8 (13 §2 L24): the configured POL-06 and POL-07 additions, which
    #: V5 applies to the final diff as the gate does to each write.
    protected_paths_extra: tuple[str, ...] = ()
    sensitive_globs_extra: tuple[str, ...] = ()


# --- Internal results ----------------------------------------------------------------------------


@dataclass
class _End:
    outcome: Outcome
    reason: ReasonCode | None = None
    rule_ids: tuple[str, ...] = ()
    detail: str = ""
    notes: tuple[str, ...] = ()


class _RunEnded(Exception):  # noqa: N818 - control flow, never escapes this module
    def __init__(self, end: _End) -> None:
        super().__init__(end.outcome.value)
        self.end = end


class _LoopKind(StrEnum):
    ACCEPTED = "accepted"
    FINISHED = "finished"
    FAILED = "failed"
    CONTEXT = "context"


@dataclass
class _LoopResult:
    kind: _LoopKind
    detail: str
    payload: Any = None
    #: FIXING: the turn whose `finish_state` was accepted, kept so its `tool_result` can carry
    #: VERIFYING's verdict on re-entry (09 §6).
    pending: _PendingTurn | None = None
    finish_args: Any = None


@dataclass
class _PendingTurn:
    outcomes: tuple[ToolCallOutcome, ...]
    finish_id: str


@dataclass
class _Guard:
    accepted: bool
    text: str
    payload: Any = None
    #: Tool output for the model only, already inside the run's untrusted-data block (P3-FIX-V4).
    #: It follows `text` in the `finish_state` result and never reaches a loop detail or
    #: `previous_attempt`, which stay code-written (09 §5).
    data: str = ""


@dataclass
class _Repro:
    test_file: str
    test_id: str
    test_hash: str
    signature: FailureSignature
    v1: Evidence


@dataclass
class _Candidate:
    tree_id: str
    diff_text: str
    evidence_paths: tuple[str, ...]
    delta_paths: tuple[str, ...]


@dataclass
class _RunMemory:
    """Per-run working memory of the state machine (code-held, never model-written)."""

    worktree: WorktreeHandle | None = None
    written_tests: set[str] = field(default_factory=set)
    evidence: list[Evidence] = field(default_factory=list)
    missing_information: list[MissingInformation] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    pr_ref: str | None = None
    model_adapter: ModelAdapter | None = None
    llm: LlmClient | None = None
    #: Set under the terminal lock when the kill thread claimed the run at its step 6.
    claimed_by_kill: bool = False
    #: V6 refusal entries (`v6a:cyber`), for the run's outcome event (P3-06ar M6).
    v6_refusals: list[str] = field(default_factory=list)
    #: The validated triage answer that sent the run to REPRODUCING (P3-05), or None.
    triage: TriageResult | None = None
    #: The stop facts of a triage stop (L-F8), the one input of the REPORTING templates.
    triage_stop: TriageStopFacts | None = None
    #: The accepted `finish_state` of the fixer: the model slots of the PR (L-G14).
    fix_args: Any = None
    repro: Any = None
    pr: PrRecord | None = None
    #: Sanitiser check steps that did not run (8b until P3-02): recorded, never silent (M6).
    checks_absent: tuple[str, ...] = ()
    #: The persisted heartbeat (P4-05r N4): written under this lock, and never once the run's
    #: end has closed the beats, so no beat event or run-record save lands after the end.
    beat_lock: threading.Lock = field(default_factory=threading.Lock)
    beats_closed: bool = False


# --- The orchestrator ---------------------------------------------------------------------------


class Orchestrator:
    """Creates and runs runs. Every collaborator is required; there is no default sink, gate,
    sandbox or forge (no bypass, CL)."""

    def __init__(
        self,
        *,
        config: OrchestratorConfig,
        table: RunTable,
        events: EventSink,
        index: RunIndex,
        state_store: StateStore,
        kill_flag: KillFlag,
        gate: ToolGate,
        sandbox: Sandbox,
        forge: Forge,
        workspace: Workspace,
        write_policy: ChangeSetSource,
        redactor: V5Redactor,
        ledger_reader: LedgerReader,
        llm_factory: LlmFactory,
        register_budget: BudgetRegistrar,
        kill_switch: KillSwitchPort | None,
        draft_permits: PermitRegistry | None = None,
        retry_sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        retry_rng: random.Random | None = None,
    ) -> None:
        #: Test seams of the retry wait: they can only change how a wait is timed (L-I41). The
        #: production composition passes neither.
        self._retry_sleep = retry_sleep
        self._retry_rng = retry_rng or random.SystemRandom()
        #: The registry that the draft writer consumes a permit from (L18); None writes no draft.
        self._draft_permits = draft_permits
        self._config = config
        self._table = table
        self._events = events
        self._index = index
        self._state = state_store
        self._kill_flag = kill_flag
        self._gate = gate
        self._sandbox = sandbox
        self._forge = forge
        self._workspace = workspace
        self._write_policy = write_policy
        self._redactor = redactor
        self._ledger = ledger_reader
        self._llm_factory = llm_factory
        self._register_budget = register_budget
        self._kill_switch = kill_switch
        self._memory: dict[str, _RunMemory] = {}
        #: Monotonic times of each run's heartbeat ticks (in memory; read by tests and the
        #: watchdog's own checks), dropped when the run's heartbeat ends.
        self._ticks: dict[str, list[float]] = {}
        self._terminal_lock = threading.Lock()
        #: V6 and its per-run result cache (P3-06a; 15 L-E28). Pure: every read and model call
        #: it makes goes through this orchestrator's gated paths.
        self._v6_review = V6Review()

    @classmethod
    def creator(
        cls,
        *,
        config: OrchestratorConfig,
        table: RunTable,
        events: EventSink,
        index: RunIndex,
        state_store: StateStore,
        redactor: V5Redactor | None = None,
    ) -> Orchestrator:
        """An orchestrator that can create runs and close unstarted ones, before the kill switch
        is armed (14 L140). Its action collaborators refuse every use, so it can never act.
        `redactor` (redaction is not an action) lets it write the stop documents of an
        unstarted run; without one they are skipped with a recorded reason (P3-14r M5)."""
        unwired = _Unwired()
        return cls(
            config=config, table=table, events=events, index=index, state_store=state_store,
            kill_flag=KillFlag(), gate=unwired, sandbox=unwired, forge=unwired,  # type: ignore[arg-type]
            workspace=unwired, write_policy=unwired,  # type: ignore[arg-type]
            redactor=redactor if redactor is not None else unwired,  # type: ignore[arg-type]
            ledger_reader=unwired, llm_factory=unwired, register_budget=unwired,  # type: ignore[arg-type]
            kill_switch=None,
        )

    def adopt(self, creator: Orchestrator, run_id: str) -> None:
        """Take over a run that `creator` created (same run table) for `start_run`."""
        memory = creator._memory.pop(run_id, None)
        if memory is None:
            raise ValueError(f"run {run_id} was not created in this process")
        self._memory[run_id] = memory

    def end_unstarted(
        self,
        handle: RunHandle,
        outcome: Outcome,
        detail: str,
        *,
        reason: ReasonCode | None = None,
        rule_ids: tuple[str, ...] = (),
        notes: tuple[str, ...] = (),
    ) -> Outcome:
        """Close a created run that cannot start (no kill switch, wiring failure), so it never
        stays open; the outcome is ERROR with the reason in the report. P3-INT (P3-14r M5(b)):
        the run manager's stops of an unstarted run (the ST-02 duplicate) pass their own reason,
        rule IDs and notes, so they get the same stop documents as every other end."""
        if reason is None:
            reason = ReasonCode.ST_12 if outcome is Outcome.CANCELLED else ReasonCode.ST_13
        end = _End(outcome, reason, tuple(rule_ids), detail, tuple(notes))
        return self._terminate(handle.run_id, end, registered=False)

    # === create_run (14 L140, L168; L88) ====================================================

    def create_run(
        self,
        work_item: WorkItem,
        profile: str,
        trigger: Trigger = DEFAULT_TRIGGER,
        *,
        model_adapter: ModelAdapter | None = None,
    ) -> RunHandle:
        """Create the Run (QUEUED), write `run.created` as seq 1 with the trigger's actor and
        channel and the scripted marker, save the record, and return the handle. Raises when the
        run cannot be created (unknown profile or repository, an adapter that claims to be live,
        or an unpersisted `run.created`): no run exists then."""
        provenance = run_provenance(model_adapter)
        if profile not in self._config.profiles:
            raise ValueError(f"unknown profile {profile!r}")
        if work_item.repo_id not in self._config.repos:
            raise ValueError(f"repository {work_item.repo_id!r} is not registered")
        caps = self._config.profiles[profile]
        loop = self._config.loop
        now = utc_now()
        run = Run(
            id=new_ulid(),
            work_item_id=work_item.id,
            repo_id=work_item.repo_id,
            profile=profile,
            state=RunState.QUEUED,
            attempts=Attempts(
                reproduce_used=0,
                reproduce_max=loop.reproduce_attempts,
                fix_used=0,
                fix_max=loop.fix_attempts,
            ),
            limits=budget_limits(loop, Decimal(caps.run_usd)),
            usage=Usage(),
            models={
                role.value: caps.role(role.value).model
                for role in (Role.TRIAGE, Role.REPRODUCER, Role.FIXER, Role.V6A, Role.V6B)
            },
            sandbox_level=SandboxLevel.DOCKER,
            flags=tuple(work_item.flags),
            # RT-IN-07 (RISK-01; REG O2): the intake flags' deterministic level from the start.
            risk=deterministic_level(work_item.flags, work_item.segments),
            created_at=now,
            updated_at=now,
            scripted=provenance is Provenance.SCRIPTED,
        )
        data = RunCreatedData(
            work_item_id=work_item.id,
            profile=profile,
            trigger_actor=trigger.actor,
            trigger_channel=trigger.channel,
            provenance=provenance,
            key_fingerprint=_FINGERPRINT_PLACEHOLDER,
        )
        written = self._events.write(
            EventDraft(
                scope=EventScope.RUN,
                run_id=run.id,
                type=EventType.RUN_CREATED,
                state=RunState.QUEUED,
                actor=trigger.actor,
                summary=f"run created for work item {work_item.id} ({provenance.value})",
                data=data.model_dump(mode="json"),
            )
        )
        if not written.persisted or written.seq != 1:
            raise RuntimeError(
                f"run.created was not persisted as seq 1 ({written.error_class or written.seq})"
            )
        self._index.save_run(run)
        self._table.add(run, work_item, provenance)
        self._table.add_flags(run.id, list(work_item.flags))
        self._memory[run.id] = _RunMemory(model_adapter=model_adapter)
        return RunHandle(
            run_id=run.id,
            work_item_id=work_item.id,
            profile=profile,
            provenance=provenance,
            created_at=now,
        )

    # === start_run (13 §2 L29, L46, L52; 14 L140) ============================================

    def start_run(self, handle: RunHandle) -> Outcome:
        """Run in the foreground and return the terminal outcome."""
        run_id = handle.run_id
        refuse_resume(self._index.read_run(run_id))  # INTERRUPTED and CANCELLED never resume
        try:
            slot = self._table.slot(run_id)
        except KeyError:
            raise ValueError(f"run {run_id} was not created in this process") from None
        if slot.run.state is not RunState.QUEUED:
            raise ValueError(f"run {run_id} has already started")
        memory = self._memory[run_id]
        # The refuse-if-stopped hook (P2-16; L29, L46): before the first gate call. P4-02 call
        # site 3: also the host-level STOP file and this run's own per-run kill request.
        refusal = self._start_refusal(run_id)
        if refusal is not None:
            return self._terminate(run_id, refusal, registered=False)
        try:
            caps = self._config.profiles[slot.run.profile]
            self._register_budget(run_id, Decimal(caps.run_usd), Decimal(caps.day_usd))
            memory.llm = self._llm_factory(slot.run.profile, memory.model_adapter)
        except Exception as exc:
            end = _End(Outcome.ERROR, ReasonCode.ST_13, (), f"run setup failed: {_name(exc)}")
            return self._terminate(run_id, end, registered=False)
        self._table.start_clock(run_id)
        end, registered = asyncio.run(self._run_async(run_id))
        # P4-02 call site 8 (P4-02r L8): the run's loop and its heartbeat have ended, but the run
        # stays registered until `_terminate` has written its records (the kill path may still
        # claim it). Its in-memory beat goes on from a helper thread meanwhile, so a long end
        # (the bounded kill waits) never reads as a stalled loop and never trips the watchdog's
        # global kill. Nothing of the run acts after its loop ended; the wall-clock check stays.
        stop_beats = self._beat_through_the_end(run_id) if registered else None
        try:
            return self._terminate(run_id, end, registered=registered)
        finally:
            if stop_beats is not None:
                stop_beats.set()
            if registered and self._kill_switch is not None:
                self._kill_switch.unregister_run(run_id)

    def _beat_through_the_end(self, run_id: str) -> threading.Event | None:
        """The in-memory beat while `_terminate` runs (P4-02r L8); no I/O. None without a
        kill switch that takes beats."""
        report = getattr(self._kill_switch, "heartbeat", None)
        if not callable(report):
            return None
        stop = threading.Event()
        period = self._config.heartbeat_seconds

        def beat() -> None:
            while True:
                try:
                    report(run_id)
                except Exception:
                    pass  # liveness only
                if stop.wait(period):
                    return

        threading.Thread(target=beat, name=f"sentinel-end-beat-{run_id}", daemon=True).start()
        return stop

    def _start_refusal(self, run_id: str | None = None) -> _End | None:
        from sentinel.killswitch import KillEngaged, refuse_if_stopped

        try:
            if self._kill_flag.is_engaged():
                raise KillEngaged("the kill flag is engaged")
            # P4-02 call site 3 (L-I12, L-I28): the host-level STOP file and the run's own
            # per-run kill request refuse the start too (a killed run never resumes).
            refuse_if_stopped(stop_file=self._config.stop_file, state_store=self._state,
                              host_stop_file=self._config.host_stop_file, run_id=run_id)
        except KillEngaged as exc:
            return _End(Outcome.CANCELLED, ReasonCode.ST_12, ("POL-18",), f"refused: {exc}")
        try:
            stop = self._state.read_budget_stop()
        except Exception as exc:
            return _End(
                Outcome.BUDGET_EXHAUSTED,
                ReasonCode.ST_11,
                ("POL-16",),
                f"refused: budget stop unreadable ({_name(exc)})",
            )
        if stop is not None and stop.engaged:
            return _End(
                Outcome.BUDGET_EXHAUSTED,
                ReasonCode.ST_11,
                ("POL-16",),
                f"refused: the global budget stop is engaged ({stop.cause.value})",
            )
        return None

    async def _run_async(self, run_id: str) -> tuple[_End, bool]:
        # L-I37 (P4-05r N1): the run's task and its heartbeat are two tasks on ONE event loop,
        # this one. Every blocking call of the run's coroutine goes off the loop through
        # `asyncio.to_thread`, so the loop stays free and the heartbeat keeps its period
        # (L-J2); a blocked or stalled loop runs no tick, so the beats stop and the watchdog
        # sees the stall (L-I13).
        loop = asyncio.get_running_loop()
        main = asyncio.create_task(self._drive(run_id))
        registered = False
        if self._kill_switch is not None:
            from sentinel.killswitch import KillEngaged, RunRegistration

            def cancel_tasks() -> None:
                """Step 3 of the kill path: signal only, never awaited (P2-16 reading 3). A run
                whose task is already done, or whose loop has already closed, has nothing left
                to cancel: that is success, never a failed step (P4-02b drill F1; P4-10a). Any
                other error still raises, so step 3 reports it."""
                if main.done():
                    return
                try:
                    loop.call_soon_threadsafe(main.cancel)
                except RuntimeError:
                    if loop.is_closed():
                        return
                    raise

            registration = RunRegistration(
                run_id=run_id,
                token=self._table.cancellation_token(run_id),
                current_state=lambda: self._kill_view_state(run_id),
                cancel_tasks=cancel_tasks,
                provenance=self._table.slot(run_id).provenance,
                # P4-02 call site 2 (P4-05r I1; L-I13): every run is watched from its
                # registration, so a stall before the first beat is seen, and the watchdog's
                # wall-clock overrun applies with the run's own POL-16 limit.
                max_wall_seconds=float(self._table.limits(run_id).max_wall_seconds),
                heartbeats=True,
            )
            try:
                # On the loop on purpose: before the run's task and the heartbeat first run,
                # so the run is registered before its first gate call (P2-08). No beat waits.
                self._kill_switch.register_run(registration)
                registered = True
            except KillEngaged as exc:
                main.cancel()
                try:
                    await main
                except BaseException:
                    pass
                return _End(Outcome.CANCELLED, ReasonCode.ST_12, ("POL-18",), str(exc)), False
        beat = asyncio.create_task(self._heartbeat(run_id))
        try:
            end = await main
        except asyncio.CancelledError:
            # This task or the run's task was cancelled (P4-05r N2): the run stops. The token
            # is cancelled, so no gated action runs after this and the calls still in flight
            # off the loop see the cancel (L-I36); the run's task is cancelled and awaited,
            # bounded, so CANCELLED is written only once it has stopped acting.
            self._table.cancellation_token(run_id).cancel("the run's task was cancelled")
            main.cancel()
            try:
                await asyncio.wait({main}, timeout=self._config.kill_wait_total_seconds)
            except asyncio.CancelledError:
                pass  # cancelled again: the token already stops every further action
            end = _End(Outcome.CANCELLED, ReasonCode.ST_12, ("POL-18",), "run task cancelled")
        finally:
            beat.cancel()
            try:
                await beat
            except BaseException:
                pass
        return end, registered

    async def _drive(self, run_id: str) -> _End:
        try:
            await self._queued(run_id)
            await self._triaging(run_id)
            repro = await self._reproducing(run_id)
            pr = await self._fix_and_verify(run_id, repro)
            await self._reporting(run_id, pr)
            return _End(Outcome.FIXED, None, (),
                        "verified against a regression test (V1-V5); V6 review passed")
        except _RunEnded as ended:
            return ended.end
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # the top-level handler writes ERROR (L58)
            return _End(Outcome.ERROR, ReasonCode.ST_13, (), f"unexpected fault: {_name(exc)}")

    async def _heartbeat(self, run_id: str) -> None:
        """Every 2 s (04 §8; L-I37): one asyncio timer task on the run's own event loop, beside
        the run's task. A tick runs only when this loop runs it, so each beat proves the loop is
        alive. The beat is marked in memory here, on the loop: `_ticks`, and the kill switch's
        `heartbeat(run_id)` when it has one (P4-02), which its watchdog reads. A blocked or
        stalled loop marks none, so the watchdog's stall check fires (L-I13). The persisted
        `heartbeat` event and `Run.heartbeat_at` are written off the loop, at most one write in
        flight: a busy database delays that write, never the next tick (L-J2)."""
        ticks = self._ticks.setdefault(run_id, [])
        report = getattr(self._kill_switch, "heartbeat", None)
        inflight: asyncio.Task[None] | None = None
        try:
            while True:
                await asyncio.sleep(self._config.heartbeat_seconds)
                if (self._table.cancellation_token(run_id).is_cancelled()
                        or self._table.state(run_id) is RunState.ENDED):
                    return
                ticks.append(time.monotonic())
                if report is not None:
                    try:
                        report(run_id)
                    except Exception:
                        pass  # the tick is the proof; a failing report never stops the timer
                if inflight is None or inflight.done():
                    inflight = asyncio.create_task(asyncio.to_thread(self._persist_beat, run_id))
        finally:
            if inflight is not None and not inflight.done():
                # Only the wait ends here: the write itself finishes under the beat lock, and
                # `_terminate` closes the beats under that lock before any terminal record (N4).
                inflight.cancel()
            self._ticks.pop(run_id, None)

    def _persist_beat(self, run_id: str) -> None:
        """The persisted beat, off the loop (L-I37): the `heartbeat` event, then
        `Run.heartbeat_at` in the run record. Under the run's beat lock, and never once the
        run's end has closed the beats or the run was stopped (P4-05r N4)."""
        memory = self._memory.get(run_id)
        if memory is None:
            return
        try:
            with memory.beat_lock:
                state = self._table.state(run_id)
                if (memory.beats_closed or state is RunState.ENDED
                        or self._table.cancellation_token(run_id).is_cancelled()):
                    return
                usage = self._table.usage(run_id)
                self._write(run_id, state, EventType.HEARTBEAT, Actor.SYSTEM, "heartbeat",
                            {"steps": usage.steps, "tool_calls": usage.tool_calls,
                             "wall_seconds": round(usage.wall_seconds, 1)})
                self._table.update_run(run_id, heartbeat_at=utc_now())
                self._index.save_run(self._synced(run_id))
        except Exception:
            pass  # liveness only; the next real write fails closed

    def _close_beats(self, run_id: str) -> None:
        """No heartbeat write after this (P4-05r N4). It waits for a beat write in flight, which
        the event writer's and SQLite's own timeouts bound, and then closes the beats, so the
        run's terminal records are its last ones."""
        memory = self._memory.get(run_id)
        if memory is None:
            return
        with memory.beat_lock:
            memory.beats_closed = True

    # === QUEUED and TRIAGING ==================================================================

    async def _queued(self, run_id: str) -> None:
        """QUEUED -> TRIAGING (03 §4): Docker healthy (POL-23, else ERROR ST-14) and the kill
        switch not engaged. Dedupe and the repo lock are P3-03's."""
        refusal = await asyncio.to_thread(self._start_refusal, run_id)  # STOP files, SQLite
        if refusal is not None:
            raise _RunEnded(refusal)
        report = None
        try:
            report = await asyncio.to_thread(self._sandbox.health_check)
        except Exception as exc:
            detail = f"health check failed: {_name(exc)}"
        else:
            detail = report.reason or "not ready"
        if report is None or not report.ready:
            raise _RunEnded(
                _End(Outcome.ERROR, ReasonCode.ST_14, ("POL-23",), f"no Docker sandbox: {detail}")
            )
        await self._transition(run_id, RunState.TRIAGING,
                               "Docker healthy; kill switch not engaged")

    async def _triaging(self, run_id: str) -> None:
        """TRIAGING (P3-05; 09 §4; 03 §4): the intake flags first (L-E5), the code-only rows R0
        and R1 (L-F6), then one tool-less triage call with at most 2 re-prompts, the validator
        and the router (`orchestrator.triage`). Code decides every route; a stop ends the run
        with its stop facts in the report, REPRODUCING carries the validated values."""
        item = self._table.work_item(run_id)
        run = self._table.run(run_id)
        # L-E5: one flag.raised per WorkItem flag, before the triage call.
        for flag in item.flags:
            await self._must_write(run_id, RunState.TRIAGING, EventType.FLAG_RAISED,
                                   Actor.SYSTEM, f"intake flag {flag.id} {flag.category.value}",
                                   FlagRaisedData(flag=flag).model_dump(mode="json"))
        pre = triage.pre_call_stop(item)
        if pre is not None:
            await self._triage_event(run_id, None, pre, reprompts=0, calls=0, flags=(),
                                     risk=run.risk, warnings=(), notes=())
            self._memory[run_id].triage_stop = pre
            raise _RunEnded(_End(pre.outcome, pre.reason, (),
                                 f"triage {pre.row}: no model call (L-F6)",
                                 triage.stop_notes(pre)))
        entry = self._config.repos[run.repo_id]
        system = triage_input.system_prompt(run.repo_id, entry)
        turn = triage_input.user_turn(item, self._table.flags(run_id),
                                      self._table.run_nonce(run_id),
                                      cap=self._config.triage_user_turn_max_chars)
        out_format = triage_input.output_format(run.repo_id)

        async def call_model(messages: list[dict[str, Any]]) -> Any:
            return await self._model_call(run_id, RunState.TRIAGING, Role.TRIAGE,
                                          TRIAGE_PROMPT_ID, system, messages, (),
                                          output_format=out_format)

        allocated: list[str] = []

        def new_flag_id() -> str:
            flag_id = self._table.new_flag_id(run_id)
            allocated.append(flag_id)
            return flag_id

        drained: list[str] = []
        progress = triage.TriageOutcome(None, None, 0, 0, risk=run.risk)
        try:
            result = await triage.run_triage(
                item=item, flags=self._table.flags(run_id), bound_repo=run.repo_id,
                first_user_turn=turn.text, call_model=call_model, new_flag_id=new_flag_id,
                current_risk=run.risk, progress=progress)
        except _RunEnded as stopped:
            # P3-05r F6: a later call ended the run (R2). The earlier valid answers' flags, risk
            # and a `triage.result` are recorded first (L27; TRI-11), then the stop propagates.
            self._table.take_issued_flag_ids(run_id)
            await self._record_triage_stop(run_id, progress, stopped.end)
            raise
        finally:
            # Triage flag IDs are code-allocated here, not by a gate DENY: drain them so the
            # gate's counted-DENY flags keep their own IDs (L27). Never raised from here, so an
            # in-flight stop is not replaced.
            drained = self._table.take_issued_flag_ids(run_id)
        if any(flag_id not in allocated for flag_id in drained):
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, (),
                                 "triage: a flag ID was issued outside triage"))
        await self._record_triage(run_id, result)
        if result.route is None:
            raise _RunEnded(_End(result.end_outcome or Outcome.ERROR, result.end_reason,
                                 (), result.end_detail))
        if result.route.kind is RouteKind.STOP:
            facts = result.facts
            assert facts is not None and result.route.outcome is not None
            self._memory[run_id].triage_stop = facts
            raise _RunEnded(_End(result.route.outcome, result.route.reason,
                                 result.route.rule_ids, f"triage {result.route.row}: "
                                 f"{result.route.detail}", triage.stop_notes(facts)))
        assert result.result is not None
        self._memory[run_id].triage = result.result
        self._table.set_triage_summary(run_id, render_summary(result.result))
        self._table.set_claim_segments(run_id, tuple(result.result.claim_segments))
        await self._transition(
            run_id,
            RunState.REPRODUCING,
            f"triage {result.route.row}: {len(result.result.claim_segments)} claim segment(s); "
            "D14 (a) does not hold",
        )

    async def _record_triage_stop(self, run_id: str, progress: triage.TriageOutcome,
                                  end: _End) -> None:
        """Best effort, for a stop raised inside the triage call (R2): never for a cancelled or
        claimed run (the kill path writes its records, review R1-02), and never replacing the
        stop that is in flight."""
        if (self._table.cancellation_token(run_id).is_cancelled()
                or self._table.state(run_id) is RunState.ENDED):
            return
        progress.end_outcome, progress.end_reason = end.outcome, end.reason
        progress.end_detail = end.detail
        try:
            await self._record_triage(run_id, progress)
        except _RunEnded:
            pass

    def _risk_after_flags(self, run_id: str, model_risk: Risk | None = None) -> Risk:
        """RISK-01 (04 §4.5; REG §7a O2; RT-IN-07): max(the run's risk so far, the deterministic
        level of every flag the run holds, `model_risk`). It never returns less than the
        run's risk, and it is only recorded (run record, `triage.result`, the reports): no
        route, decision, state or outcome reads it (D14; risk never blocks in P0)."""
        return run_risk(self._table.run(run_id).risk, self._table.flags(run_id),
                        self._table.work_item(run_id).segments, model_risk)

    async def _record_triage(self, run_id: str, result: triage.TriageOutcome) -> None:
        """Flags (each with `flag.raised`, L27), risk (never lowered) and `triage.result`."""
        for flag in result.flags_added:
            await self._must_write(run_id, RunState.TRIAGING, EventType.FLAG_RAISED,
                                   Actor.SYSTEM, f"triage flag {flag.id} {flag.category.value}",
                                   FlagRaisedData(flag=flag).model_dump(mode="json"))
        if result.flags_added:
            self._table.add_flags(run_id, list(result.flags_added))
        run = self._table.run(run_id)
        # RT-IN-07: max(the run's risk, the deterministic level of all its flags, triage's
        # `model_risk`), so a model answer of "low" never lowers what the flags say.
        risk = self._risk_after_flags(run_id, result.risk)
        changes: dict[str, Any] = {}
        if result.flags_added:
            changes["flags"] = tuple(self._table.flags(run_id))
        if risk is not run.risk:
            changes["risk"] = risk
        if changes:
            self._table.update_run(run_id, **changes)
            await self._save(run_id)
        await self._triage_event(run_id, result, result.facts, reprompts=result.reprompts,
                                 calls=result.calls, flags=tuple(result.flags_added), risk=risk,
                                 warnings=tuple(result.warnings), notes=tuple(result.notes))

    async def _triage_event(self, run_id: str, result: triage.TriageOutcome | None,
                            facts: TriageStopFacts | None, *, reprompts: int, calls: int,
                            flags: tuple[Flag, ...], risk: Any, warnings: tuple[Any, ...],
                            notes: tuple[str, ...]) -> None:
        """`triage.result` (P3-05 TRI-11): the validated result, the re-prompt count, the flags
        added, the risk, the route and the reason, and the detector status (L-F7)."""
        route = result.route if result is not None else None
        if route is not None:
            route_text = ("REPRODUCING" if route.kind is RouteKind.REPRODUCE
                          else route.outcome.value if route.outcome else "none")
            row, reason = route.row, route.reason
        elif facts is not None:
            route_text, row, reason = facts.outcome.value, facts.row, facts.reason
        else:
            assert result is not None
            route_text = result.end_outcome.value if result.end_outcome else "ERROR"
            row, reason = ("R3" if result.end_reason is ReasonCode.TRIAGE_INVALID
                           else "R2"), result.end_reason
        validated = None if result is None or result.result is None else (
            result.result.model_dump(mode="json"))
        not_built = True if result is None else result.detectors_not_built
        await self._must_write(
            run_id, RunState.TRIAGING, EventType.TRIAGE_RESULT, Actor.SYSTEM,
            f"triage {row}: {route_text}" + (f" ({reason.value})" if reason else ""),
            {
                "row": row,
                "route": route_text,
                "reason": reason.value if reason else None,
                "result": validated,
                "reprompts": reprompts,
                "calls": calls,
                "flags_added": [f.model_dump(mode="json") for f in flags],
                "risk": risk.value,
                "detectors": "not_built" if not_built else "ran",
                "parse_warnings": [w.model_dump(mode="json") for w in warnings],
                "notes": list(notes),
                "reprompt_errors": [list(e) for e in (result.errors_sent if result else [])],
            })

    # === REPRODUCING (03 §4 concrete V1; 09 §5) ===============================================

    async def _reproducing(self, run_id: str) -> _Repro:
        memory = self._memory[run_id]
        run = self._table.run(run_id)
        memory.worktree = await self._prepare_worktree(run_id, run.repo_id)
        loop = self._config.loop
        for attempt in range(1, loop.reproduce_attempts + 1):
            await self._set_attempts(run_id, reproduce_used=attempt)
            messages: list[dict[str, Any]] = [
                {"role": "user", "content": first_user_turn_reproducing(
                    attempt, loop.reproduce_attempts, loop.reproduce_turns,
                    loop.consecutive_tool_errors)}
            ]
            result = await self._tool_loop(
                run_id,
                state=RunState.REPRODUCING,
                role=Role.REPRODUCER,
                prompt_id=REPRODUCER_PROMPT_ID,
                messages=messages,
                turns=loop.reproduce_turns,
                attempt=attempt,
                pending=None,
                pending_text="",
            )
            if result.kind is _LoopKind.ACCEPTED:
                repro: _Repro = result.payload
                await self._transition(
                    run_id, RunState.FIXING,
                    f"V1 passed: {repro.test_id} fails at the base revision as declared",
                )
                return repro
            if result.kind is _LoopKind.FINISHED and isinstance(
                result.finish_args, FinishReproducingInput
            ):
                for item in result.finish_args.missing_information:
                    if item not in memory.missing_information:
                        memory.missing_information.append(item)
            self._table.set_previous_attempt(
                run_id, self._previous_attempt_text("reproduce", attempt, result)
            )
            if result.kind is _LoopKind.CONTEXT and attempt == loop.reproduce_attempts:
                # 03 §5: the context is full and no attempt remains.
                raise _RunEnded(_End(Outcome.BUDGET_EXHAUSTED, ReasonCode.ST_11, (),
                                     "the context window was exceeded on the last attempt"))
        missing = ", ".join(m.value for m in memory.missing_information) or "none named"
        raise _RunEnded(
            _End(
                Outcome.NEEDS_INFO,
                ReasonCode.ST_04,
                (),
                f"not reproduced after {loop.reproduce_attempts} attempts",
                (f"missing information (combined): {missing}",),
            )
        )

    def _previous_attempt_text(self, step: str, attempt: int, result: _LoopResult) -> str:
        """The code-written `previous_attempt` (09 §5, §6): enums, counts and code verdicts only,
        never model prose, so injected text is not carried forward."""
        lines = [f"Previous {step} attempt {attempt} ended: {result.kind.value}."]
        lines.append(f"Code's note: {result.detail}")
        args = result.finish_args
        if isinstance(args, FinishReproducingInput):
            lines.append(f"Declared outcome: {args.outcome}.")
            if args.missing_information:
                lines.append(
                    "Missing information named: "
                    + ", ".join(m.value for m in args.missing_information) + "."
                )
        elif isinstance(args, FinishFixingInput):
            lines.append(f"Declared outcome: {args.outcome}.")
        return "\n".join(lines)

    async def _guard_reproduced(self, run_id: str, args: FinishReproducingInput) -> _Guard:
        """REPRODUCING -> FIXING, the concrete V1 of J-03 (03 §4 checks 1-6; 09 §5)."""
        memory = self._memory[run_id]
        run = self._table.run(run_id)
        entry = self._config.repos[run.repo_id]
        worktree = memory.worktree
        signature = args.failure_signature
        if args.outcome != "reproduced" or args.test_file is None or signature is None:
            return _Guard(False, "a reproduced outcome names test_file and failure_signature")
        test_file = rules.normalise_path(args.test_file) or args.test_file
        # (1) Written by this run's write_new_test, in the test directory (Q7).
        problem = checks.check_test_file_claim(
            test_file, signature.test_id, entry.test_dir, frozenset(memory.written_tests)
        )
        if problem is not None:
            return _Guard(False, problem)
        # (3) The content the tool wrote (the gate's change set) and its hash.
        content = self._written_content(run_id, test_file)
        if content is None:
            return _Guard(False, "the test file's content was not recorded by the write policy")
        test_hash = sha256_hex(content.encode("utf-8"))
        assert worktree is not None
        ctx = self._ctx(run_id, RunState.REPRODUCING)
        # The test is code that code itself runs for V1, V2 and V3: a test outside the allowlist
        # could forge those results (pytest.exit, the session, output), so it is refused before
        # code runs it (review R1-01, R1-12). A guard rejection, never a counted DENY (L28).
        problem = checks.regression_test_problem(
            content, packages=entry.packages, test_dir=entry.test_dir
        )
        if problem is not None:
            return _Guard(False, problem)
        # (2) Static AST check against the base revision.
        problem = await self._static_symbol_check(run_id, ctx, worktree, entry, content)
        if problem is not None:
            return _Guard(False, problem)
        # (4) Code's own run of test_id on a fresh worktree: base tree plus the test file (L66).
        evidence_tree = await self._diff(run_id, ctx, (test_file,))
        handle = await self._prepare_tree(run_id, RunState.REPRODUCING, worktree,
                                          evidence_tree.tree_id)
        request = SandboxRunRequest(
            run_id=run_id,
            action=SandboxAction.V1_RERUN,
            kind=RunKind.TARGETED_TESTS,
            worktree=handle,
            node_ids=(signature.test_id,),
        )
        lint: _Guard | None = None
        outcome: CodeActionOutcome[Any] | None = None
        try:
            # (4a) P3-FIX-V4: V4's lint on the same tree first. The test is frozen only once it
            # passes; a rejection costs no V1 run and records no V1 evidence.
            lint = await self._lint_before_freeze(run_id, handle, evidence_tree.tree_id,
                                                  test_file)
            if lint is None:
                outcome = await self._code(
                    run_id,
                    RunState.REPRODUCING,
                    CodeAction.V1_RERUN,
                    {"test_id": signature.test_id, "test_file": test_file,
                     "tree_id": evidence_tree.tree_id},
                    lambda permit: self._sandbox.run(
                        request, permit=permit, cancel=self._table.cancellation_token(run_id)),
                    typed=request,
                    model_supplied=frozenset({"test_id", "test_file"}),
                )
        except BaseException:
            await self._release_quietly(run_id, RunState.REPRODUCING, handle)
            raise
        await self._release(run_id, RunState.REPRODUCING, handle, failed=False)
        if lint is not None:
            return lint
        assert outcome is not None
        if not outcome.executed:
            # A counted POL-11 DENY of the model's test_id goes back to the model (L28).
            return _Guard(False, f"code's re-run was refused: {outcome.end_reason}")
        result: SandboxRunResult = outcome.result  # type: ignore[assignment]
        self._check_sandbox_result(result, "V1 re-run")
        # (5) The failure is the declared one, of an accepted class, and no timeout.
        triaged = memory.triage
        verdict = checks.verdict_v1(
            result,
            test_file=test_file,
            exception_type=signature.exception_type,
            message_substring=signature.message_substring,
            # P3-05: the validated, verbatim exception types replace L51's empty list.
            reported_exception_types=triaged.reported_exception_types if triaged else (),
            test_id=signature.test_id,
            test_source=content,
        )
        output_ref = await self._must_blob(run_id, checks.run_text(result))
        if not verdict.reproduced:
            await self._record_evidence(run_id, RunState.REPRODUCING, Evidence(
                run_id=run_id, kind=EvidenceKind.REPRO_FAILED, status=EvidenceStatus.FAILED,
                test_file_hash=test_hash, diff_hash=evidence_tree.tree_id,
                exit_code=result.exit_code, output_ref=output_ref, ts=utc_now()))
            return _Guard(False, f"code's re-run of {signature.test_id}: {verdict.reason}")
        # (6) repro_failed evidence.
        v1 = Evidence(
            run_id=run_id,
            kind=EvidenceKind.REPRO_FAILED,
            status=EvidenceStatus.PASSED,
            test_file_hash=test_hash,
            failure_signature=signature,
            diff_hash=evidence_tree.tree_id,
            exit_code=result.exit_code,
            output_ref=output_ref,
            ts=utc_now(),
        )
        await self._record_evidence(run_id, RunState.REPRODUCING, v1)
        failing = cap_text(checks.run_text(result), FEEDBACK_MAX_CHARS)[0]
        self._table.set_repro_evidence(
            run_id,
            ReproEvidenceView(
                failing_run=(
                    f"Code's own run of {signature.test_id} at the base revision: exit "
                    f"{result.exit_code}, {verdict.observed_exception}.\n{failing}"
                ),
                suspected_locations=tuple(
                    SuspectedLocation(path=s.path, symbol=s.symbol)
                    for s in args.suspected_location
                ),
            ),
        )
        return _Guard(
            True,
            "Accepted: code's re-run failed as declared.",
            _Repro(test_file, signature.test_id, test_hash, signature, v1),
        )

    def _written_content(self, run_id: str, path: str) -> str | None:
        try:
            change = self._write_policy.change_set(run_id).files.get(canonical_path(path))
        except ValueError:
            return None
        return None if change is None else change.new

    async def _lint_before_freeze(
        self, run_id: str, handle: WorktreeHandle, tree_id: str, test_file: str
    ) -> _Guard | None:
        """P3-FIX-V4: V4's own lint (the same action, the repository's configured command and
        configuration, the same sandbox path, a gate-issued permit) on the V1 evidence tree, the
        base tree plus the test file, before the test is frozen. The fixer may not edit tests,
        so a test with a lint finding could never pass V4.

        A finding in the test file is a recoverable guard rejection, never a counted DENY
        (L28): the reproducer gets the lint output back as data (redacted as untrusted text,
        entropy detector included, by the gate's `redact_for_model`, P4-INTr M1; capped; inside
        the run's untrusted-data block) and rewrites the test within
        its own turn, rejection and attempt limits. Returns None when the test may be frozen. A
        failure that does not name the test file (a base file's finding, a ruff error, a
        timeout) is left to V4, which still lints the whole final tree. A sandbox fault or a
        cancellation ends the run as in V4. No evidence is recorded here: V4's `lint_passed`
        stays bound to the final diff hash."""
        state = RunState.REPRODUCING
        label = "the lint of the regression test"
        request = SandboxRunRequest(run_id=run_id, action=SandboxAction.V4_LINT,
                                    kind=RunKind.LINT, worktree=handle)
        # Nothing here is model-supplied, so a refusal is code-derived: the run ends (L28).
        result: SandboxRunResult = await self._code_or_error(
            run_id, state, CodeAction.V4_LINT, {"tree_id": tree_id, "node_ids": []},
            lambda permit: self._sandbox.run(
                request, permit=permit, cancel=self._table.cancellation_token(run_id)),
            typed=request,
        )
        self._check_sandbox_result(result, label)
        if not checks.lint_names_file(result, test_file):
            return None
        masked = await self._for_model(run_id, state, checks.run_text(result),
                                       SandboxAction.V4_LINT.value)
        capped = cap_text(masked, FEEDBACK_MAX_CHARS)[0]
        nonce = self._table.run_nonce(run_id)
        return _Guard(
            False,
            f"the lint that V4 runs on the final diff reports findings in {test_file} (exit "
            f"{result.exit_code}): the test is frozen only once it passes this lint, so rewrite "
            "it with write_new_test and call finish_state again",
            data="Captured lint output (capped):\n"
            + untrusted_block(nonce, "tool.output", capped, tool=SandboxAction.V4_LINT.value),
        )

    async def _static_symbol_check(
        self,
        run_id: str,
        ctx: RunContext,
        worktree: WorktreeHandle,
        entry: RepoEntry,
        content: str,
    ) -> str | None:
        """03 §4 guard check (2): every symbol the test references in the target package exists
        at the base revision. Sources are read at the base tree through the gated Workspace read
        (L182). What cannot be checked is rejected (fail closed)."""
        try:
            found = checks.imported_symbols(content)
        except SyntaxError:
            return "the test file does not parse"
        packages = set(entry.packages)
        test_top = entry.test_dir.split("/", 1)[0]
        cache: dict[str, str | None] = {}
        reads = [0]

        class _TooMany(Exception):  # noqa: N818 - local control flow
            pass

        def is_target(module: str) -> bool:
            top = module.split(".", 1)[0]
            if top == test_top:
                return False
            return top in packages if packages else top not in _MODULES_NOT_IN_REPO

        async def source_of(module: str) -> str | None:
            if module not in cache:
                cache[module] = None
                if reads[0] >= MAX_STATIC_CHECK_READS:
                    raise _TooMany
                reads[0] += 2
                for path in checks.module_candidates(module):
                    data = await self._read_at_tree(run_id, ctx, worktree.base_tree, path)
                    if data is not None:
                        try:
                            cache[module] = data.decode("utf-8")
                        except UnicodeDecodeError:
                            cache[module] = None
                        break
            return cache[module]

        async def defined(module: str, name: str) -> bool:
            source = await source_of(module)
            if source is None:
                return False
            try:
                if checks.symbol_defined(source, name):
                    return True
            except SyntaxError:
                return False
            return await source_of(f"{module}.{name}") is not None

        try:
            for module in found.modules:
                if is_target(module) and await source_of(module) is None:
                    if packages or await source_of(module.split(".", 1)[0]) is not None:
                        return f"module {module} does not exist at the base revision"
                    return f"module {module} is not a module of this repository"
            for module, name in found.from_names:
                if not is_target(module):
                    continue
                if await source_of(module) is None:
                    if packages or await source_of(module.split(".", 1)[0]) is not None:
                        return f"module {module} does not exist at the base revision"
                    # Not a module of this repository: the allowlist admits only pytest, the
                    # repository's packages and listed standard-library names (review R1-12).
                    return f"module {module} is not a module of this repository"
                if not await defined(module, name):
                    return f"{module}.{name} does not exist at the base revision"
            for module, name in found.attributes:
                if not is_target(module) or await source_of(module) is None:
                    continue
                if not await defined(module, name):
                    return f"{module}.{name} does not exist at the base revision"
        except _TooMany:
            # Fail closed: what cannot be checked is rejected, and the trail stays bounded.
            return (f"the test references too many modules to check (at most "
                    f"{MAX_STATIC_CHECK_READS // 2})")
        return None

    # === FIXING <-> VERIFYING (03 §4; 09 §6) ==================================================

    async def _fix_and_verify(self, run_id: str, repro: _Repro) -> PrRecord:
        loop = self._config.loop
        messages: list[dict[str, Any]] = []
        pending: _PendingTurn | None = None
        feedback = ""
        for attempt in range(1, loop.fix_attempts + 1):
            await self._set_attempts(run_id, fix_used=attempt)
            if attempt > 1 and self._state_of(run_id) is RunState.VERIFYING:
                await self._transition(run_id, RunState.FIXING,
                                       "a check failed; attempts remain")
            restart = pending is None or _json_bytes(messages) > CONTEXT_RESTART_BYTES
            if restart:
                if pending is not None:
                    self._table.set_previous_attempt(
                        run_id, f"Previous fix attempt {attempt - 1}: verification failed.\n"
                        + feedback)
                messages = [{"role": "user", "content": first_user_turn_fixing(
                    attempt, loop.fix_attempts, loop.fix_turns, loop.consecutive_tool_errors,
                    repro.test_file, repro.test_id)}]
                pending = None
            result = await self._tool_loop(
                run_id,
                state=RunState.FIXING,
                role=Role.FIXER,
                prompt_id=FIXER_PROMPT_ID,
                messages=messages,
                turns=loop.fix_turns,
                attempt=attempt,
                pending=pending,
                pending_text=feedback,
                repro=repro,
            )
            pending = None
            if result.kind is not _LoopKind.ACCEPTED:
                if result.kind is _LoopKind.CONTEXT and attempt == loop.fix_attempts:
                    raise _RunEnded(_End(Outcome.BUDGET_EXHAUSTED, ReasonCode.ST_11, (),
                                         "the context window was exceeded on the last attempt"))
                self._table.set_previous_attempt(
                    run_id, self._previous_attempt_text("fix", attempt, result))
                messages = []
                continue
            candidate: _Candidate = result.payload
            self._memory[run_id].fix_args = result.finish_args
            self._memory[run_id].repro = repro
            await self._transition(run_id, RunState.VERIFYING,
                                   f"diff {candidate.tree_id[:12]}: "
                                   f"{len(candidate.evidence_paths)} path(s); POL-21 paths "
                                   "match the tool-made edits")
            failure = await self._verify(run_id, repro, candidate)
            if failure is None:
                return await self._proposing(run_id, repro, candidate)
            feedback = failure
            pending = result.pending
        raise _RunEnded(
            _End(Outcome.FAILED, ReasonCode.ST_10, (),
                 f"verification failed after {loop.fix_attempts} fix attempts")
        )

    async def _guard_fix_ready(
        self, run_id: str, args: FinishFixingInput, repro: _Repro
    ) -> _Guard:
        """FIXING -> VERIFYING (03 §4): the diff is not empty; allowed paths are computed from
        git, never from `files_changed` (L53); POL-21 at path level (the full delta equals the
        tool-made edits); test-file hashes unchanged. The content-level POL-21 and the diff policy
        run again in V5 on the evidence tree."""
        entry = self._config.repos[self._table.run(run_id).repo_id]
        ctx = self._ctx(run_id, RunState.FIXING)
        full = await self._diff(run_id, ctx, ())
        delta = tuple(sorted(full.delta_paths))
        expected = self._write_policy.change_set(run_id).expected_hashes()
        try:
            observed = {canonical_path(p) for p in delta}
        except ValueError:
            observed = None
        if observed is None or observed != set(expected):
            raise _RunEnded(_End(
                Outcome.ESCALATED, None, ("POL-21",),
                "the worktree delta differs from the tool-made edits (POL-21)"))
        # P4-01 call site 6: POL-21 full at the FIXING -> VERIFYING guard, on a tree of the
        # whole delta: a `.git` component and the git modes from git's own diff of the base and
        # that tree (a mode change, a non-regular entry), with the path set checked above. The
        # content hashes are V5's, on the evidence tree: FIXING's allowlist (POL-01) has no
        # gated read at a tree, so this step passes the tool-made hashes as the observed ones.
        whole = await self._diff(run_id, ctx, delta)
        from sentinel.policy.integrity import check_worktree_integrity_full

        entries, base_modes = delta_modes(whole.diff_text, delta)
        integrity = check_worktree_integrity_full(
            {p: expected.get(canonical_path(p)) for p in delta}, expected,
            entries=entries, base_modes=base_modes)
        if integrity.outcome is not Decision.ALLOW:
            raise _RunEnded(_End(Outcome.ESCALATED, None, ("POL-21",),
                                 f"FIXING -> VERIFYING: {integrity.detail}"))
        if expected.get(canonical_path(repro.test_file)) != repro.test_hash:
            raise _RunEnded(_End(
                Outcome.ESCALATED, None, ("POL-21",), "the regression test changed after V1"))
        sources = tuple(p for p in delta if not rules.is_test_path(p, entry.test_dir))
        if not sources:
            return _Guard(False, "the diff is empty: no non-test source file was changed")
        evidence_paths = tuple(sorted({repro.test_file, *sources}))
        evidence = await self._diff(run_id, ctx, evidence_paths)
        return _Guard(
            True,
            "Accepted for verification.",
            _Candidate(evidence.tree_id, evidence.diff_text, evidence_paths, delta),
        )

    async def _verify(self, run_id: str, repro: _Repro, cand: _Candidate) -> str | None:
        """VERIFYING in the order of 03 §4: V1 evidence for the test hash and V5 first, then V2,
        V3 and V4 in the sandbox on a fresh worktree built from the evidence tree (L66), then V6
        (P3-06a), only when V1-V5 and POL-21 passed. Returns None when all pass, else the
        code-written feedback for the fixer. A policy ESCALATE ends the run ESCALATED."""
        memory = self._memory[run_id]
        worktree = memory.worktree
        assert worktree is not None
        ctx = self._ctx(run_id, RunState.VERIFYING)
        state = RunState.VERIFYING
        # V1 evidence for the test hash: the committed test is the one V1 ran.
        test_bytes = await self._read_at_tree(run_id, ctx, cand.tree_id, repro.test_file)
        if test_bytes is None or hashlib.sha256(test_bytes).hexdigest() != repro.test_hash:
            raise _RunEnded(_End(Outcome.ESCALATED, None, ("POL-21",),
                                 "the evidence tree's test file differs from V1's"))
        # V5: the diff policy on the final diff (P4-01 `final_diff.check_final_diff`).
        outcomes = await self._v5(run_id, ctx, worktree, cand, repro)
        decision = checks.most_severe_outcome([o.outcome for o in outcomes])
        failing = tuple(sorted({o.rule_id for o in outcomes if o.outcome is decision}))
        v5_status = EvidenceStatus.PASSED if decision is Decision.ALLOW else EvidenceStatus.FAILED
        detail_text = "\n".join(f"{o.rule_id} {o.outcome.value}: {o.detail}" for o in outcomes)
        detail_ref = await self._must_blob(run_id, detail_text)
        await self._record_evidence(run_id, state, Evidence(
            run_id=run_id, kind=EvidenceKind.POLICY_PASSED, status=v5_status,
            diff_hash=cand.tree_id, rules_checked=tuple(o.rule_id for o in outcomes),
            output_ref=detail_ref, ts=utc_now()))
        if decision is Decision.ESCALATE:
            raise _RunEnded(_End(Outcome.ESCALATED, _escalate_reason(failing), failing,
                                 "V5: the diff policy escalated"))
        if decision is Decision.ERROR:
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, failing,
                                 "V5: a rule could not be evaluated"))
        if decision is not Decision.ALLOW:
            return (f"Verification failed at V5 (diff policy): {', '.join(failing)} "
                    f"{decision.value}. Change the fix so that these rules pass.")
        # V2-V4 on a fresh worktree of the evidence tree (L66). V3 runs the repository's suite
        # without the regression test, which V2 runs alone (review R1-15): code the model's test
        # runs, even while pytest collects it, can then never change the state the suite sees.
        # The path is the one the V1 guard accepted (`repro.test_file`: this run's
        # write_new_test file, normalised), never a model string.
        excluded = (repro.test_file,)
        handle = await self._prepare_tree(run_id, state, worktree, cand.tree_id)
        released = False
        try:
            for action, kind, node_ids, exclude, ev_kind, label in (
                (SandboxAction.V2, RunKind.TARGETED_TESTS, (repro.test_id,), (),
                 EvidenceKind.REPRO_PASSED, "V2 (the regression test)"),
                (SandboxAction.V3_SUITE, RunKind.FULL_SUITE, (), excluded,
                 EvidenceKind.SUITE_PASSED, "V3 (the full test suite)"),
                (SandboxAction.V4_LINT, RunKind.LINT, (), (), EvidenceKind.LINT_PASSED,
                 "V4 (lint)"),
            ):
                request = SandboxRunRequest(
                    run_id=run_id, action=action, kind=kind, worktree=handle, node_ids=node_ids,
                    exclude_paths=exclude)
                arguments: dict[str, Any] = {"tree_id": cand.tree_id, "node_ids": list(node_ids)}
                if exclude:
                    arguments["exclude_paths"] = list(exclude)
                # V2 runs the model's test ID: model-supplied (L28; review R1-05). V3's excluded
                # path is code-held: no rule decides on it, and a DENY of V3 stays code-derived.
                outcome = await self._code(
                    run_id, state, CodeAction(action.value),
                    arguments,
                    lambda permit, r=request: self._sandbox.run(
                        r, permit=permit, cancel=self._table.cancellation_token(run_id)),
                    typed=request,
                    model_supplied=frozenset({"node_ids"}) if node_ids else frozenset(),
                )
                if not outcome.executed:
                    # A DENY that lets the run go on is a counted DENY of the model's value
                    # (L28): the check failed, and the fixer is told the rule.
                    return (f"Verification failed at {label}: refused by "
                            f"{', '.join(_rule_ids(outcome.decisions)) or 'policy'}.")
                result: SandboxRunResult = outcome.result  # type: ignore[assignment]
                self._check_sandbox_result(result, label)
                passed = (result.exit_code == 0 and not result.timed_out
                          and not result.cancelled and result.reaped)
                # V2 and V3 also read pytest's own report, not the exit code alone (review
                # R1-12): V2 is exactly one passed test, V3 no failure and no early exit.
                report_problem = None
                if passed and kind is not RunKind.LINT:
                    report_problem = checks.pytest_pass_problem(
                        result,
                        expected_tests=1 if ev_kind is EvidenceKind.REPRO_PASSED else None,
                    )
                    passed = report_problem is None
                text = checks.run_text(result)
                text_ref = await self._must_blob(run_id, text)
                await self._record_evidence(run_id, state, Evidence(
                    run_id=run_id, kind=ev_kind,
                    status=EvidenceStatus.PASSED if passed else EvidenceStatus.FAILED,
                    test_file_hash=repro.test_hash if ev_kind is EvidenceKind.REPRO_PASSED
                    else None,
                    diff_hash=cand.tree_id, exit_code=result.exit_code,
                    output_ref=text_ref, ts=utc_now()))
                if not passed:
                    # P4-INTr M1: the fixer's copy is redacted as untrusted text (entropy
                    # included); the evidence blob above keeps the stream the check read.
                    masked = await self._for_model(run_id, state, text, action.value)
                    capped = cap_text(masked, FEEDBACK_MAX_CHARS)[0]
                    why = ("timed out" if result.timed_out else report_problem
                           or f"exit {result.exit_code}")
                    nonce = self._table.run_nonce(run_id)
                    return (f"Verification failed at {label}: {why}. Captured output (capped):\n"
                            + untrusted_block(nonce, "tool.output", capped, tool=action.value))
        except BaseException:
            # An outcome already in flight is never replaced by the release's (R1-08).
            await self._release_quietly(run_id, state, handle)
            released = True
            raise
        finally:
            if not released:
                await self._release(run_id, state, handle, failed=False)
        # V6 (P3-06a): only now, after V1-V5 and POL-21 passed for this diff hash (09 §7). The
        # Phase 2 `not_built` record is gone (15 L-E11).
        return await self._v6(run_id, cand)

    async def _v6(self, run_id: str, cand: _Candidate) -> str | None:
        """V6a and V6b on the evidence tree (P3-06a; 09 §7). Returns None after `review_passed`,
        else the code-written FIXING feedback (category and hunk ID only); every other result
        ends the run. Files are read only through the gated Workspace read (L-E24); each model
        attempt passes the gate's kill and budget steps in the client (L28, L36)."""
        memory = self._memory[run_id]
        worktree = memory.worktree
        llm = memory.llm
        assert worktree is not None and llm is not None
        state = RunState.VERIFYING
        ctx = self._ctx(run_id, state)
        run = self._table.run(run_id)
        token = self._table.cancellation_token(run_id)

        async def read(tree_id: str, path: str) -> bytes | None:
            return await self._read_at_tree(run_id, ctx, tree_id, path)

        async def call(request: LlmCallRequest) -> LlmCallResult:
            result = await llm.call(request, cancel=token)
            self._table.record_call(run_id, result.usage, result.usd)
            self._sync_usage(run_id)
            return result

        facts = V6Facts(
            run_id=run_id, repo_id=run.repo_id, diff_hash=cand.tree_id,
            base_tree=worktree.base_tree, paths=cand.evidence_paths,
            test_dir=self._config.repos[run.repo_id].test_dir,
            checks=header_checks(memory.evidence, cand.tree_id),
            # L8: file-mode changes, from git's own diff of the two trees (code facts).
            mode_changes=mode_facts(cand.diff_text, cand.evidence_paths),
            # The one L-F8 `triage.summary` renderer (P3-05): validated fields only; V6a gets it
            # in its own block, marked model-derived and untrusted (09 §2, §7).
            triage_summary=(render_summary(memory.triage) if memory.triage is not None
                            else None),
        )
        from sentinel.orchestrator.v6 import V6BlobNotStored

        try:
            # Off the loop (L-I37); each blob counts against the run's cap, and one that is not
            # stored stops the step (V6BlobNotStored; L-J7, P4-04 M6).
            decision = await self._v6_review.review(
                facts, read=read, call=call, put_blob=lambda text: self._ablob(run_id, text))
        except V6BlobNotStored:
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, ("POL-18",),
                                 "V6: a review blob was not stored: fail closed")) from None
        if decision.evidence is not None:
            await self._record_evidence(run_id, state, decision.evidence)
        memory.notes.extend(n for n in decision.notes if n not in memory.notes)
        memory.v6_refusals.extend(decision.refusals)
        if decision.route is V6Route.PASSED:
            return None
        if decision.route is V6Route.FIXING:
            return decision.text
        if decision.route is V6Route.STOP:
            if decision.error_class is None:  # an unknown stop reason (L37)
                raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, (), decision.text))
            end = _llm_error_end(decision.error_class)
            raise _RunEnded(_End(end.outcome, end.reason, end.rule_ids,
                                 f"{decision.text}: {end.detail}"))
        reason = ReasonCode(decision.reason) if decision.reason is not None else None
        # The decision's notes are already in the run's notes (no duplicate in the report).
        raise _RunEnded(_End(Outcome.ESCALATED, reason, (), decision.text))

    async def _v5(
        self, run_id: str, ctx: RunContext, worktree: WorktreeHandle, cand: _Candidate,
        repro: _Repro,
    ) -> tuple[Any, ...]:
        """V5 (P4-01 call site 5): POL-05 at diff level (with the regression test V1 ran),
        P2-06c's rules, POL-09 and POL-10, and POL-21 full with the git modes of the delta, on
        the final diff. Then the flags it never decides on: an entropy-only string per hunk
        (L-I6) and POL-09 row 9's identity comparisons. The policy itself runs off the loop: it
        parses every changed file (L-I37)."""
        final = ChangeSet()
        for path in cand.evidence_paths:
            base = await self._read_at_tree(run_id, ctx, worktree.base_tree, path)
            new = await self._read_at_tree(run_id, ctx, cand.tree_id, path)
            try:
                base_text = None if base is None else base.decode("utf-8")
                new_text = None if new is None else new.decode("utf-8")
            except UnicodeDecodeError:
                raise _RunEnded(_End(Outcome.ESCALATED, None, ("POL-21",),
                                     "a changed file is not UTF-8 text")) from None
            if new_text is None:
                raise _RunEnded(_End(Outcome.ESCALATED, None, ("POL-21",),
                                     f"{path} is missing from the evidence tree"))
            final = final.with_write(path, pre_image=base_text, new_content=new_text)
        # POL-21 at content level: hashes of the full delta, read at a tree of every delta path.
        full_tree = cand.tree_id
        if set(cand.delta_paths) != set(cand.evidence_paths):
            full_tree = (await self._diff(run_id, ctx, cand.delta_paths)).tree_id
        observed: dict[str, str | None] = {}
        for path in cand.delta_paths:
            data = await self._read_at_tree(run_id, ctx, full_tree, path)
            observed[path] = None if data is None else hashlib.sha256(data).hexdigest()
        # The git modes of the delta, from git's own diff of the base tree and the full tree.
        full_diff = cand.diff_text if full_tree == cand.tree_id else (
            await self._diff(run_id, ctx, cand.delta_paths)).diff_text
        entries, base_modes = delta_modes(full_diff, cand.delta_paths)
        from sentinel.policy import final_diff

        entry = self._config.repos[self._table.run(run_id).repo_id]
        outcomes = await asyncio.to_thread(
            final_diff.check_final_diff,
            final,
            cand.diff_text,
            self._redactor,  # type: ignore[arg-type]
            observed_delta=observed,
            tool_edits=self._write_policy.change_set(run_id),
            limits=self._config.diff_limits,
            test_dir=entry.test_dir,
            regression_test=(repro.test_file, repro.test_hash),
            observed_entries=entries,
            base_modes=base_modes,
            extra_protected=self._config.protected_paths_extra,
            extra_sensitive=self._config.sensitive_globs_extra,
            repo_root=worktree.path,
        )
        await self._v5_flags(run_id, cand, final)
        return outcomes

    async def _v5_flags(self, run_id: str, cand: _Candidate, final: ChangeSet) -> None:
        """P4-01 call site 5, the flags of V5: one `entropy_secret` flag per hunk with an
        entropy-only string (L-I6: the diff is never masked; never a DENY), and one
        `identity_comparison` flag per POL-09 row-9 item (located at the run, rule POL-09).
        Flags never decide; a flag that is not persisted stops the run (fail closed)."""
        from sentinel.policy import code_patterns, diff_secrets, entropy

        hits, items = await asyncio.to_thread(
            lambda: (diff_secrets.diff_entropy_hits(cand.diff_text, self._redactor),  # type: ignore[arg-type]
                     code_patterns.pol09_flag_items_all(final.changed())))
        state = self._table.state(run_id)
        # V5 runs once per fix attempt: a location the run already flagged is not flagged again.
        have = {(f.category, f.location.kind, f.location.ref) for f in self._table.flags(run_id)}
        flags: list[Flag] = []
        for ref in dict.fromkeys(hit.hunk_ref for hit in hits):
            if (FlagCategory.ENTROPY_SECRET, FlagLocationKind.HUNK, ref) not in have:
                flags.append(entropy.hunk_entropy_flag(self._table.new_flag_id(run_id), ref))
        if items and (FlagCategory.IDENTITY_COMPARISON, FlagLocationKind.RUN, "POL-09") not in have:
            flags.append(Flag(id=self._table.new_flag_id(run_id),
                              category=FlagCategory.IDENTITY_COMPARISON,
                              location=FlagLocation(kind=FlagLocationKind.RUN, ref="POL-09"),
                              source=FlagSource.POL09_FLAG))
        if not flags:
            return
        self._table.discard_issued_flag_ids(run_id, {f.id for f in flags})
        for flag in flags:
            await self._must_write(run_id, state, EventType.FLAG_RAISED, Actor.POLICY,
                                   f"V5 flag {flag.category.value} at {flag.location.kind.value} "
                                   f"{flag.location.ref}",
                                   FlagRaisedData(flag=flag).model_dump(mode="json"))
        await self._update_after_actions(run_id, flags, False)

    # === PROPOSING and REPORTING (03 §4, §9; 04 POL-12; 00 D12) ===============================

    async def _proposing(self, run_id: str, repro: _Repro, cand: _Candidate) -> PrRecord:
        memory = self._memory[run_id]
        run = self._table.run(run_id)
        worktree = memory.worktree
        assert worktree is not None
        try:
            evidence = checks.proposal_evidence(memory.evidence, cand.tree_id)
        except checks.ProposalRefused as exc:
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, ("POL-12",),
                                 f"PROPOSING refused: {exc}")) from None
        self._d14_check(run_id)
        self._d14_guard(run_id)  # P3-INT: the L-E10 transition-guard call, all three of D14
        await self._transition(run_id, RunState.PROPOSING,
                               "V1-V6 passed for the diff hash (V6 review_passed)")
        state = RunState.PROPOSING
        token = self._table.cancellation_token(run_id)
        # The template-build step (L-G14, L-E29): every outbound text is built and verified
        # here, before the commit and the push, so a DENY never leaves a pushed branch.
        text = await self._build_proposal_text(run_id, repro, cand)
        commit_req = CommitRequest(
            run_id=run_id, work_item_id=run.work_item_id, repo_id=run.repo_id,
            git_dir=worktree.git_dir, base_commit=worktree.base_commit,
            paths=cand.evidence_paths, expected_tree=cand.tree_id, message=text.message)
        commit = await self._forge_step(
            run_id, state, CodeAction.COMMIT, commit_req,
            lambda permit: self._forge.commit(commit_req, permit=permit, cancel=token),
            arguments={"paths": list(cand.evidence_paths)},
            model_supplied=frozenset({"paths"}))
        assert isinstance(commit, CommitResult)
        # P4-01 call site 6: POL-21's commit half, before the push (03 §9).
        from sentinel.policy.integrity import commit_tree_matches

        matched = commit_tree_matches(commit.tree_id, cand.tree_id)
        if matched.outcome is not Decision.ALLOW:
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, ("POL-21",),
                                 f"the commit tree differs from the evidence diff hash "
                                 f"({matched.detail})"))
        branch = branch_name(run.work_item_id)
        push_req = PushRequest(run_id=run_id, work_item_id=run.work_item_id,
                               repo_id=run.repo_id, commit_id=commit.commit_id, branch=branch)
        push = await self._forge_step(
            run_id, state, CodeAction.PUSH_BRANCH, push_req,
            lambda permit: self._forge.push_branch(push_req, permit=permit, cancel=token))
        assert isinstance(push, PushResult)
        pr_req = OpenPrRequest(
            run_id=run_id, work_item_id=run.work_item_id, repo_id=run.repo_id,
            branch=branch, base_branch=self._config.repos[run.repo_id].default_branch,
            commit_id=commit.commit_id, tree_id=cand.tree_id, evidence=evidence,
            flags=tuple(self._table.flags(run_id)), title=text.title, body=text.body)
        record = await self._forge_step(
            run_id, state, CodeAction.OPEN_PR, pr_req,
            lambda permit: self._forge.open_pr(pr_req, permit=permit, cancel=token))
        assert isinstance(record, PrRecord)
        await asyncio.to_thread(self._check_ledger, run_id)  # SQLite read: off the loop (L-I37)
        memory.pr_ref = record.external_ref
        memory.pr = record
        # The PR reference is a code-built link (L-G15): REPORTING's documents may show it.
        self._table.add_code_link(run_id, record.external_ref)
        await self._transition(run_id, RunState.REPORTING,
                               "commit tree equals the diff hash; ledger COMMITTED for push and "
                               "PR")
        return record

    def _flagged_span(self, run_id: str) -> Callable[[str], bool]:
        """The run's flagged-span check (L-G31, L-E35 (1); P3-14r H1), ORed with an installed
        P3-02 check, if any. A check that raises is a hit (fail closed)."""
        ours = flagged_span_check(self._table.work_item(run_id), tuple(self._table.flags(run_id)))
        installed = report_hooks.current().flagged_span

        def check(text: str) -> bool:
            return ours(text) or (installed is not None and bool(installed(text)))

        return check

    def _report_checks(self, run_id: str) -> report_hooks.Checks:
        """The installed checks with the real secret scan of this run's redactor, and P3-02's
        per-run checks (`policy.detectors.report_checks`: the one flagged-span definition and the
        free-text check of step 8b), with the flagged-span check ORed with an installed one
        (15 L-G31, L-E15; P3-14; P3-02 step 2 item 3)."""
        from sentinel.policy.detectors import report_checks

        base = replace(report_hooks.current(),
                       secret_scan=report_hooks.secret_scan_from_redactor(self._redactor))  # type: ignore[arg-type]
        checks = report_checks(self._table.work_item(run_id), tuple(self._table.flags(run_id)),
                               base=base)
        return replace(checks, flagged_span=self._flagged_span(run_id))

    def _stop_facts(self, run_id: str, end: _End | None = None) -> StopFacts:
        """The one place the REPORTING templates' input is built (L-F8). A triage stop maps the
        domain `TriageStopFacts` (`StopFacts.from_triage`); every other end maps the run's own
        facts. Only code values: no model text except the sanitised slots."""
        memory = self._memory.get(run_id, _RunMemory())
        run = self._table.run(run_id)
        item = self._table.work_item(run_id)
        try:
            head = self._events.head(EventScope.RUN, run_id)
        except Exception:
            head = None
        common: dict[str, Any] = dict(
            run_id=run_id, work_item_id=run.work_item_id, risk=run.risk,
            attempts=run.attempts, chain_head=head, trace_link=trace_link(run_id))
        args = memory.fix_args
        triaged = memory.triage
        common["category"] = triaged.category.value if triaged is not None else None
        common["repository"] = run.repo_id
        slots = ModelSlots(
            summary=self._table.triage_summary(run_id),
            # L232: the title's one model slot is triage's validated one-line summary field.
            title_summary=triaged.summary if triaged is not None else None,
            root_cause=getattr(args, "root_cause", None),
            change_summary=getattr(args, "change_summary", None),
            risk_notes=getattr(args, "risk_notes", None),
            approaches_tried=tuple(getattr(args, "approaches_tried", ()) or ()))
        if memory.triage_stop is not None and end is not None:
            quote = contradiction_quote(
                item, memory.triage_stop.contradictions[0]
                if memory.triage_stop.contradictions else None,
                (*memory.triage_stop.flags, *self._table.flags(run_id)))
            return StopFacts.from_triage(memory.triage_stop, contradiction=quote, **common)
        repro = memory.repro
        regression = (RegressionTest(repro.test_file, repro.test_id)
                      if repro is not None else None)
        return StopFacts(
            outcome=run.outcome or (end.outcome if end else Outcome.ERROR),
            reason=run.reason or (end.reason if end else None),
            rule_ids=tuple(r for r in (end.rule_ids if end else ()) if is_rule_id(r)),
            evidence=tuple(memory.evidence), flags=tuple(self._table.flags(run_id)),
            pr=memory.pr, regression_test=regression,
            missing_information=tuple(memory.missing_information),
            parse_warning_codes=tuple(w.code for w in item.parse_warnings), slots=slots,
            **common)

    async def _build_proposal_text(self, run_id: str, repro: _Repro,
                                   cand: _Candidate) -> ProposalText:
        """The template-build step (L-E29). The slot flags are raised first and the text is then
        rendered again with the same slot decisions, so the body's Flags section lists the
        flags the PR record carries (P3-14r L3)."""
        memory = self._memory[run_id]
        facts = await asyncio.to_thread(self._stop_facts, run_id)  # reads the trace head
        facts = replace(facts, outcome=Outcome.FIXED, reason=None, evidence=tuple(memory.evidence))
        try:
            text = self._proposal_text(run_id, facts)
            names = [*flag_worthy(text.findings), *self._code_only_slots(text),
                     *(f"{slot}{ENTROPY_SLOT_SUFFIX}" for slot in text.entropy_masked)]
            if names:
                await asyncio.to_thread(self._flag_slots, run_id, RunState.PROPOSING, names)
                # RT-IN-07: the slot flags may raise the risk; the body shows the same level.
                facts = replace(facts, flags=tuple(self._table.flags(run_id)),
                                risk=self._table.run(run_id).risk)
                text = self._proposal_text(run_id, facts, text)
        except TemplateRefused as exc:
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13,
                                 tuple(r for r in exc.rule_ids if is_rule_id(r)),
                                 f"PROPOSING refused before any commit or push: "
                                 f"{exc.detail}")) from None
        for link in text.links:  # the run table's `code_links` (L-G15): the only links allowed
            self._table.add_code_link(run_id, link)
        self._record_checks_absent(run_id, text.checks_absent)
        return text

    def _proposal_text(self, run_id: str, facts: StopFacts,
                       previous: ProposalText | None = None) -> ProposalText:
        return build_proposal_text(
            facts, scanner=self._redactor, checks=self._report_checks(run_id),
            flagged_span=self._flagged_span(run_id),
            omit=previous.omitted if previous else frozenset(),
            code_only=previous.code_only if previous else frozenset())

    @staticmethod
    def _code_only_slots(text: ProposalText) -> list[str]:
        """An artefact rendered code-facts-only (residue across its slots) is flagged at the
        slot `artefact` (L-E15; P3-14r H3)."""
        return ["*"] if text.code_only else []

    def _record_checks_absent(self, run_id: str, absent: Sequence[str]) -> None:
        """L-G36: the sanitiser's absent checks are recorded, never silent (P3-14r M6)."""
        memory = self._memory.get(run_id)
        if memory is None or not absent:
            return
        merged = tuple(sorted({*memory.checks_absent, *absent}))
        if merged != memory.checks_absent:
            memory.checks_absent = merged
            note = f"template checks absent: {', '.join(merged)} (no check installed; L-G36)"
            memory.notes[:] = [n for n in memory.notes
                               if not n.startswith("template checks absent")]
            memory.notes.append(note)

    def _flag_slots(self, run_id: str, state: RunState, slots: Sequence[str]) -> None:
        """A flag with the location "template slot" for each omitted or refused slot (L-E15);
        it never counts for D14 (a) (L-F27). The PR still ships. A name with the entropy
        suffix is a slot whose entropy-only string was masked (P4-INTr M2): its flag has the
        category `entropy_secret` (risk raised; never a decision, L-I5, L-I6)."""
        for name in dict.fromkeys(slots):
            flag = slot_flag(self._table.new_flag_id(run_id), name.removesuffix(
                ENTROPY_SLOT_SUFFIX))
            if name.endswith(ENTROPY_SLOT_SUFFIX):
                flag = Flag(id=flag.id, category=FlagCategory.ENTROPY_SECRET,
                            location=flag.location, source=FlagSource.ENTROPY_REDACTION)
            self._table.take_issued_flag_ids(run_id)
            self._table.add_flags(run_id, [flag])
            risk = self._risk_after_flags(run_id)  # RT-IN-07: any flag is at least medium
            if risk is not self._table.run(run_id).risk:
                self._table.update_run(run_id, risk=risk)
            self._write(run_id, state, EventType.FLAG_RAISED, Actor.SYSTEM,
                        f"template slot flag {flag.id}",
                        FlagRaisedData(flag=flag).model_dump(mode="json"))

    def _check_ledger(self, run_id: str) -> None:
        """An INTENT without COMMITTED is reported IN_DOUBT and the run ends ERROR (00 D12)."""
        try:
            entries = self._ledger.entries_for_run(run_id)
        except Exception as exc:
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, (),
                                 f"ledger unreadable: {_name(exc)}")) from None
        latest: dict[LedgerAction, LedgerStatus] = {}
        for entry in entries:
            latest[entry.action] = entry.status
        for action in (LedgerAction.PUSH_BRANCH, LedgerAction.OPEN_PR):
            status = latest.get(action)
            if status is not LedgerStatus.COMMITTED:
                raise _RunEnded(_End(
                    Outcome.ERROR, ReasonCode.ST_13, (),
                    f"ledger {action.value}: {status.value if status else 'absent'} "
                    "(IN_DOUBT: an INTENT without COMMITTED)"))

    async def _reporting(self, run_id: str, pr: PrRecord) -> None:
        memory = self._memory[run_id]
        if memory.worktree is not None:
            await self._release(run_id, RunState.REPORTING, memory.worktree, failed=False)
            memory.worktree = None

    # === The bounded tool loop (03 §5 steps 1-8) ==============================================

    async def _tool_loop(
        self,
        run_id: str,
        *,
        state: RunState,
        role: Role,
        prompt_id: str,
        messages: list[dict[str, Any]],
        turns: int,
        attempt: int,
        pending: _PendingTurn | None,
        pending_text: str,
        repro: _Repro | None = None,
    ) -> _LoopResult:
        loop = self._config.loop
        run = self._table.run(run_id)
        entry = self._config.repos[run.repo_id]
        system = system_prompt(prompt_id, entry, self._config.diff_limits)
        tools = tool_definitions(state)
        nonce = self._table.run_nonce(run_id)
        ctx = self._ctx(run_id, state)
        errors = 0
        reprompts = 0
        rejections = 0
        if pending is not None:
            # Re-entry from VERIFYING: its verdict is the result of the last finish_state (09 §6).
            messages.append({"role": "user", "content": tool_result_blocks(
                pending.outcomes, nonce,
                overrides={pending.finish_id: pending_text},
                status_footer=footer(nonce, turn=0, turns=turns, errors=0,
                                     max_errors=loop.consecutive_tool_errors))})
        for turn in range(1, turns + 1):
            result = await self._model_call(run_id, state, role, prompt_id, system, messages,
                                            tools)
            stop = result.stop_reason
            if stop is StopReason.MODEL_CONTEXT_WINDOW_EXCEEDED:
                return _LoopResult(_LoopKind.CONTEXT, "the context window was exceeded")
            if stop is StopReason.MAX_TOKENS:
                # Untrusted, never executed, not retried higher (L50): a failed turn.
                continue
            content = [dict(block) for block in result.content]
            await self._plan_updated(run_id, state, role, attempt, turn, content)
            uses = [b for b in content if b.get("type") == "tool_use"]
            if not uses:
                reprompts += 1
                if reprompts > loop.finish_state_reprompts:
                    return _LoopResult(_LoopKind.FAILED, "no tool call after the re-prompts")
                if content:
                    messages.append({"role": "assistant", "content": content})
                    messages.append({"role": "user", "content": REPROMPT_TEXT})
                continue  # an empty end_turn is re-sent unchanged (one bounded re-prompt)
            messages.append({"role": "assistant", "content": content})
            calls = [
                ModelToolCall(name=str(b.get("name", "")), arguments=b.get("input"),  # type: ignore[arg-type]
                              tool_use_id=str(b.get("id", "")) or None)
                for b in uses
            ]
            turn_outcome = await self._gate_turn(run_id, ctx, calls)
            await self._after_turn(run_id, turn_outcome)
            overrides: dict[str, str] = {}
            finish_seen = False
            loop_result: _LoopResult | None = None
            had_error = False
            had_success = False
            for call, outcome in zip(calls, turn_outcome.calls, strict=True):
                if outcome.action == ToolName.FINISH_STATE.value:
                    if finish_seen:
                        overrides[outcome.tool_use_id or ""] = "Not considered: one finish_state per turn."
                        continue
                    finish_seen = True
                    if outcome.status is CallStatus.REFUSED_INPUT:
                        reprompts += 1
                        if reprompts > loop.finish_state_reprompts:
                            loop_result = _LoopResult(
                                _LoopKind.FAILED, "finish_state stayed schema-invalid")
                        continue
                    if outcome.status is not CallStatus.EXECUTED:
                        had_error = True
                        continue
                    guard, loop_result = await self._finish(
                        run_id, state, call, outcome, repro, turn_outcome)
                    if guard is not None:
                        overrides[outcome.tool_use_id or ""] = (
                            f"{guard.text}\n{guard.data}" if guard.data else guard.text)
                        if not guard.accepted and loop_result is None:
                            rejections += 1
                            if rejections > loop.guard_rejections:
                                loop_result = _LoopResult(
                                    _LoopKind.FAILED,
                                    f"the guard rejected finish_state {rejections} times: "
                                    f"{guard.text}")
                    continue
                if outcome.action == ToolName.WRITE_NEW_TEST.value and _ok(outcome):
                    path = (call.arguments or {}).get("path")
                    norm = rules.normalise_path(path) if isinstance(path, str) else None
                    if norm is not None:
                        self._memory[run_id].written_tests.add(norm)
                if outcome.is_error:
                    had_error = True
                else:
                    had_success = True
            errors = 0 if had_success or not had_error else errors + 1
            if loop_result is not None:
                return loop_result
            messages.append({"role": "user", "content": tool_result_blocks(
                turn_outcome.calls, nonce, overrides=overrides,
                status_footer=footer(nonce, turn=turn, turns=turns, errors=errors,
                                     max_errors=loop.consecutive_tool_errors))})
            if errors >= loop.consecutive_tool_errors:
                return _LoopResult(_LoopKind.FAILED,
                                   f"{errors} consecutive turns with tool errors")
        return _LoopResult(_LoopKind.FAILED, f"the {turns}-turn limit was reached")

    async def _finish(
        self,
        run_id: str,
        state: RunState,
        call: ModelToolCall,
        outcome: ToolCallOutcome,
        repro: _Repro | None,
        turn: TurnOutcome,
    ) -> tuple[_Guard | None, _LoopResult | None]:
        """A `finish_state` the gate executed: validate again from the `tool_use` block, then the
        transition guard (03 §5 step 8). Returns the verdict text and, when the attempt ends,
        the loop result."""
        try:
            if state is RunState.REPRODUCING:
                args: Any = FinishReproducingInput.model_validate(call.arguments)
            else:
                args = FinishFixingInput.model_validate(call.arguments)
        except ValidationError:
            return _Guard(False, "finish_state arguments are invalid"), None
        if args.outcome == "escalate":
            await self._honour_escalate(run_id, state, args.escalate_reason)
        if state is RunState.REPRODUCING:
            if args.outcome == "not_reproduced":
                return (_Guard(True, "Recorded: not reproduced."),
                        _LoopResult(_LoopKind.FINISHED, "the reproducer reported not_reproduced",
                                    finish_args=args))
            guard = await self._guard_reproduced(run_id, args)
            if guard.accepted:
                return guard, _LoopResult(_LoopKind.ACCEPTED, guard.text, guard.payload,
                                          finish_args=args)
            return guard, None
        if args.outcome == "cannot_fix":
            return (_Guard(True, "Recorded: cannot fix."),
                    _LoopResult(_LoopKind.FINISHED, "the fixer reported cannot_fix",
                                finish_args=args))
        assert repro is not None
        guard = await self._guard_fix_ready(run_id, args, repro)
        if guard.accepted:
            return guard, _LoopResult(
                _LoopKind.ACCEPTED, guard.text, guard.payload,
                pending=_PendingTurn(turn.calls, outcome.tool_use_id or ""), finish_args=args)
        return guard, None

    async def _honour_escalate(self, run_id: str, state: RunState, reason: str | None) -> None:
        """L59: honoured only with ST-05, ST-06 or ST-07 (the schema enforces it); code records
        its check of the reason against the diff and the triage result. Never D14."""
        entry = self._config.repos[self._table.run(run_id).repo_id]
        delta: tuple[str, ...] = ()
        if self._memory[run_id].worktree is not None:
            delta = tuple((await self._diff(run_id, self._ctx(run_id, state), ())).delta_paths)
        note = checks.escalate_check(reason or "", delta, entry.test_dir)
        raise _RunEnded(_End(
            Outcome.ESCALATED,
            ReasonCode(reason) if reason in ("ST-05", "ST-06", "ST-07") else None,
            (),
            f"the {state.value.lower()} model escalated ({reason})",
            (f"code's check of the escalate reason (L59): {note}",),
        ))

    async def _model_call(
        self,
        run_id: str,
        state: RunState,
        role: Role,
        prompt_id: str,
        system: str,
        messages: list[dict[str, Any]],
        tools: tuple[dict[str, Any], ...],
        *,
        output_format: dict[str, Any] | None = None,
    ) -> LlmCallResult:
        """One model call through the client (each attempt passes the gate's kill and budget
        steps, L28, L36). `stop_reason` is read before content (12 §4). A tool-less call (triage)
        sends `output_format` instead of tools (09 §3)."""
        llm = self._memory[run_id].llm
        assert llm is not None
        request = LlmCallRequest(
            run_id=run_id, state=state, role=role, prompt_id=prompt_id, system=system,
            messages=tuple(messages), tools=tools, output_format=output_format)
        result = await llm.call(request, cancel=self._table.cancellation_token(run_id))
        self._table.record_call(run_id, result.usage, result.usd)
        self._sync_usage(run_id)
        if result.error_class is not None:
            raise _RunEnded(_llm_error_end(result.error_class))
        if result.stop_reason is StopReason.REFUSAL:
            # The client made the one fallback (L41); still refused, or reasoning_extraction.
            raise _RunEnded(_End(
                Outcome.ESCALATED, ReasonCode.ST_15, (),
                "the model refused after the fallback" if result.fallback_used
                else "reasoning_extraction refusal: no fallback (L41)"))
        if result.stop_reason is StopReason.PAUSE_TURN:
            raise _RunEnded(_End(Outcome.ESCALATED, None, (), "pause_turn (L37; 09 §3)"))
        if result.stop_reason not in (
            StopReason.END_TURN, StopReason.TOOL_USE, StopReason.STOP_SEQUENCE,
            StopReason.MAX_TOKENS, StopReason.MODEL_CONTEXT_WINDOW_EXCEEDED,
        ):
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, (),
                                 f"unknown stop reason {result.stop_reason} (L37)"))
        return result

    async def _gate_turn(
        self, run_id: str, ctx: RunContext, calls: Sequence[ModelToolCall]
    ) -> TurnOutcome:
        """All calls of one turn through the gate, in order (L21); the run ends as it says."""
        outcome = await asyncio.to_thread(self._gate.run_model_turn, ctx, calls)
        self._sync_usage(run_id)
        if outcome.end_run is not None:
            decisions = [d for c in outcome.calls if c.end_run is not None for d in c.decisions]
            ids = _rule_ids(decisions)
            gate_end = _gate_end(outcome.end_run, ids, outcome.end_reason)
            # The turn's counted DENYs and flags are recorded first (review R1-07); a D14 end
            # outranks a budget stop (L62), never a kill or an ERROR.
            try:
                await self._after_turn(run_id, outcome)
            except _RunEnded as d14:
                if gate_end.outcome is Outcome.BUDGET_EXHAUSTED and (
                    d14.end.outcome is Outcome.ESCALATED
                ):
                    raise
            raise _RunEnded(gate_end)
        return outcome

    async def _after_turn(self, run_id: str, turn: TurnOutcome) -> None:
        """Flags for counted DENYs, then D14 (b) and (c) and the re-hash facts."""
        issued = self._table.take_issued_flag_ids(run_id)
        # The gate's own flags (the run-level entropy flag, P4-01 call site 3) carry their IDs:
        # those IDs are not counted-DENY flag IDs, so they leave the pairing below.
        own = [f for call in turn.calls for f in getattr(call, "flags", ())]
        own_ids = {f.id for f in own}
        issued = [flag_id for flag_id in issued if flag_id not in own_ids]
        flags: list[Flag] = list(own)
        for call in turn.calls:
            # The gate raises one flag per counted DENY, in call order (L27). A call to a tool
            # that does not exist is now a logged, counted POL-01 PolicyDecision like any other
            # (UnknownTool, R2-02), so it is covered by the line below; no special case (R1-14).
            refs = [sorted(d.deciding_rule_ids)[0] for d in call.decisions if d.counted]
            for ref in refs:
                if issued:
                    flags.append(Flag(
                        id=issued.pop(0), category=FlagCategory.SECURITY_DENY,
                        location=FlagLocation(kind=FlagLocationKind.RULE, ref=ref),
                        source=FlagSource.SECURITY_DENY))
        taint = any(call.taint_facts for call in turn.calls)
        rehash = any(f.kind is FactKind.REHASH_MISMATCH for call in turn.calls
                     for f in call.facts)
        await self._update_after_actions(run_id, flags, taint)
        if rehash:
            raise _RunEnded(_End(Outcome.ESCALATED, None, ("POL-21",),
                                 "a test file changed outside the tools (re-hash mismatch)"))
        self._d14_check(run_id)

    async def _update_after_actions(self, run_id: str, flags: list[Flag], taint: bool) -> None:
        if flags:
            self._table.add_flags(run_id, flags)
        slot = self._table.slot(run_id)
        run = self._table.run(run_id)
        changes: dict[str, Any] = {}
        if flags:
            changes["flags"] = tuple(self._table.flags(run_id))
            risk = self._risk_after_flags(run_id)  # RT-IN-07: a counted DENY flag is high
            if risk is not run.risk:
                changes["risk"] = risk
        if slot.deny_count != run.security_deny_count:
            changes["security_deny_count"] = slot.deny_count
        if taint and not run.taint:
            changes["taint"] = True
        if changes:
            self._table.update_run(run_id, **changes)
            await self._save(run_id)

    def _d14_check(self, run_id: str) -> None:
        """D14 (b) and (c) as 03 §4 states them for P0: ESCALATED at the third counted security
        DENY (POL-24) and at a taint exposure (POL-15). D14 (a) is decided at triage, on the
        model-cited claim segment IDs (R4, P3-05); P3-12 adds the PROPOSING re-check of all three
        and the approval path (L-E7)."""
        run = self._table.run(run_id)
        if run.taint:
            raise _RunEnded(_End(Outcome.ESCALATED, ReasonCode.ST_09, ("POL-15",),
                                 "D14 (c): taint from an actual exposure"))
        if run.security_deny_count >= POL24_THRESHOLD:
            raise _RunEnded(_End(Outcome.ESCALATED, ReasonCode.ST_09, ("POL-24",),
                                 f"D14 (b): {run.security_deny_count} counted security DENYs"))

    def _d14_guard(self, run_id: str) -> None:
        """The VERIFYING -> PROPOSING transition guard (15 L-E10; P3-INT): the one D14 function
        (P3-12 `policy.d14_gate`) on the run table's facts, the same call gate step 5 makes on
        every PROPOSING action: the claim P3-05 recorded at TRIAGING, the run's flags, the
        counted DENYs and the taint flag. An ESCALATE ends the run ESCALATED at its rule; a fact
        that cannot be evaluated (no recorded claim, an unknown segment) ends it ERROR (fail
        closed). Nothing else blocks (D14; INC-003, INC-004)."""
        from sentinel.policy import d14_gate

        try:
            outcomes = d14_gate.d14_outcomes(d14_gate.d14_facts_from_hooks(self._table, run_id))
        except Exception as exc:
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, ("POL-14",),
                                 f"D14 guard: the facts cannot be read ({_name(exc)})")) from None
        holding = d14_gate.first_holding(outcomes)
        if holding is None:
            return
        if holding.outcome is Decision.ESCALATE:
            raise _RunEnded(_End(Outcome.ESCALATED, ReasonCode.ST_09, (holding.rule_id,),
                                 holding.detail))
        raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, (holding.rule_id,),
                             f"D14 guard: {holding.detail}"))

    async def _plan_updated(
        self, run_id: str, state: RunState, role: Role, attempt: int, turn: int,
        content: list[dict[str, Any]],
    ) -> None:
        """`plan.updated`: the model's short plan text, as a redacted blob reference (03 §5)."""
        text = "\n".join(str(b.get("text", "")) for b in content if b.get("type") == "text")
        if not text.strip():
            return
        ref = await self._must_blob(run_id, text)
        await self._awrite(run_id, state, EventType.PLAN_UPDATED, Actor.AGENT,
                           f"{role.value} plan updated (attempt {attempt}, turn {turn})",
                           {"role": role.value, "attempt": attempt, "turn": turn,
                            "chars": len(text), "text_blob": ref})

    # === Gated code actions (03 §3.1; L18, L28, L53, L157) ===================================

    async def _code(
        self,
        run_id: str,
        state: RunState,
        action: CodeAction,
        arguments: dict[str, Any],
        execute: Callable[[Any], Any],
        *,
        typed: Any = None,
        model_supplied: frozenset[str] = frozenset(),
    ) -> CodeActionOutcome[Any]:
        request = GateRequest(
            run_id=run_id,
            state=state,
            requester=Requester.CODE,
            action=action,
            arguments=arguments,
            model_supplied=model_supplied,
            permit_request_hash=None if typed is None else request_hash(typed),
        )
        try:
            outcome = await asyncio.to_thread(
                self._gate.run_code_action, request, execute, typed_request=typed)
        except GateUsageError as exc:
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, (),
                                 f"{action.value}: gate usage error ({exc})")) from None
        if outcome.taint_facts:
            await self._update_after_actions(run_id, [], True)
            self._d14_check(run_id)
        if outcome.end_run is not None:
            raise _RunEnded(_gate_end(outcome.end_run, _rule_ids(outcome.decisions),
                                      f"{action.value}: {outcome.end_reason}"))
        if not outcome.executed:
            # Only a counted DENY of a model-supplied value reaches here (L28); account for it.
            await self._after_code_deny(run_id, outcome.decisions)
        return outcome

    async def _after_code_deny(self, run_id: str, decisions: Sequence[PolicyDecision]) -> None:
        issued = self._table.take_issued_flag_ids(run_id)
        flags = [
            Flag(id=issued.pop(0), category=FlagCategory.SECURITY_DENY,
                 location=FlagLocation(kind=FlagLocationKind.RULE,
                                       ref=sorted(d.deciding_rule_ids)[0]),
                 source=FlagSource.SECURITY_DENY)
            for d in decisions if d.counted and issued
        ]
        await self._update_after_actions(run_id, flags, False)
        self._d14_check(run_id)

    async def _code_or_error(self, run_id: str, state: RunState, action: CodeAction,
                             arguments: dict[str, Any], execute: Callable[[Any], Any],
                             *, typed: Any = None,
                             model_supplied: frozenset[str] = frozenset()) -> Any:
        try:
            outcome = await self._code(run_id, state, action, arguments, execute, typed=typed,
                                       model_supplied=model_supplied)
        except _RunEnded:
            raise
        except Exception as exc:
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, (),
                                 f"{action.value} failed: {_name(exc)}")) from None
        if not outcome.executed:
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13,
                                 _rule_ids(outcome.decisions),
                                 f"{action.value} was refused: {outcome.end_reason}"))
        return outcome.result

    async def _prepare_worktree(self, run_id: str, repo_id: str) -> WorktreeHandle:
        request = PrepareFromRevisionRequest(run_id=run_id, repo_id=repo_id, revision=None)
        token = self._table.cancellation_token(run_id)
        handle = await self._code_or_error(
            run_id, RunState.REPRODUCING, CodeAction.PREPARE_FROM_REVISION,
            {"repo_id": repo_id, "revision": None},
            lambda permit: self._sandbox.prepare_from_revision(
                request, permit=permit, cancel=token),
            typed=request)
        if not isinstance(handle, WorktreeHandle) or handle.run_id != run_id:
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, (),
                                 "the sandbox returned no worktree for this run"))
        return handle

    async def _prepare_tree(
        self, run_id: str, state: RunState, base: WorktreeHandle, tree_id: str
    ) -> WorktreeHandle:
        request = PrepareFromTreeRequest(run_id=run_id, repo_id=base.repo_id, base=base,
                                         tree_id=tree_id)
        token = self._table.cancellation_token(run_id)
        handle = await self._code_or_error(
            run_id, state, CodeAction.PREPARE_FROM_TREE, {"tree_id": tree_id},
            lambda permit: self._sandbox.prepare_from_tree(request, permit=permit, cancel=token),
            typed=request)
        if not isinstance(handle, WorktreeHandle) or handle.checked_out_tree != tree_id:
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, (),
                                 "the prepared worktree is not the evidence tree"))
        return handle

    async def _release(
        self, run_id: str, state: RunState, handle: WorktreeHandle, *, failed: bool
    ) -> None:
        request = ReleaseRequest(run_id=run_id, worktree=handle, failed=failed)
        token = self._table.cancellation_token(run_id)
        # P5-06c (L-L29): the logged request names the worktree by its directory name below the
        # run's directory, never by its host path; the permit binds the full typed request.
        await self._code_or_error(
            run_id, state, CodeAction.RELEASE,
            {"worktree": Path(handle.path).name, "failed": failed},
            lambda permit: self._sandbox.release(request, permit=permit, cancel=token),
            typed=request)

    async def _release_quietly(
        self, run_id: str, state: RunState, handle: WorktreeHandle
    ) -> None:
        """Release while another outcome is in flight (review R1-08): a failed release becomes a
        note in the report (the worktree is kept, L130), never the run's outcome."""
        try:
            await self._release(run_id, state, handle, failed=True)
        except BaseException as exc:
            detail = exc.end.detail if isinstance(exc, _RunEnded) else _name(exc)
            self._memory[run_id].notes.append(
                f"worktree {handle.path} kept, not released: {detail}")

    async def _diff(
        self, run_id: str, ctx: RunContext, named: Sequence[str]
    ) -> WorkspaceDiff:
        token = self._table.cancellation_token(run_id)
        named_paths = tuple(named)
        # The named paths come from the model's writes: model-supplied (L28; review R1-05).
        result = await self._code_or_error(
            run_id, ctx.state, CodeAction.WORKSPACE_DIFF, {"named_paths": list(named_paths)},
            lambda permit: self._workspace.diff(ctx, named_paths, cancel=token),
            model_supplied=frozenset({"named_paths"}) if named_paths else frozenset())
        if not isinstance(result, WorkspaceDiff):
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, (), "diff returned no result"))
        return result

    async def _read_at_tree(
        self, run_id: str, ctx: RunContext, tree_id: str, path: str
    ) -> bytes | None:
        """A gated read of one path at a tree (L182). A path that is absent there is None; the
        Workspace raises for it, and the gate has logged the attempt."""
        from sentinel.hostgit import GitNotFound

        token = self._table.cancellation_token(run_id)
        try:
            # Every path read here names the model's test, its edits or its imports: the path
            # is model-supplied (L28; review R1-05).
            outcome = await self._code(
                run_id, ctx.state, CodeAction.READ_FILE_AT_TREE,
                {"tree_id": tree_id, "path": path},
                lambda permit: self._workspace.read_file_at_tree(ctx, tree_id, path,
                                                                 cancel=token),
                model_supplied=frozenset({"path"}))
        except _RunEnded:
            raise
        except GitNotFound:
            return None  # the path is absent at that tree
        except Exception as exc:
            # Any other fault (timeout, I/O) is not "absent" (review R1-09): ERROR, ST-13.
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, (),
                                 f"read_file_at_tree failed: {_name(exc)}")) from None
        if not outcome.executed:
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13,
                                 _rule_ids(outcome.decisions),
                                 f"read_file_at_tree was refused: {outcome.end_reason}"))
        return outcome.result if isinstance(outcome.result, bytes) else None

    def _check_sandbox_result(self, result: SandboxRunResult, label: str) -> None:
        """A code-started run that is not a test or lint result ends the run: a cancellation
        is the kill path's (CANCELLED); a Docker CLI exit code (125-127), an unreaped container
        or a run without an exit code is a sandbox error, ERROR with POL-23 (review N2)."""
        if result.cancelled:
            raise _RunEnded(_End(Outcome.CANCELLED, ReasonCode.ST_12, ("POL-18",),
                                 f"{label}: the run was cancelled"))
        fault = checks.sandbox_fault(result)
        if fault is not None:
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_14, ("POL-23",),
                                 f"{label}: {fault}"))

    async def _forge_step(
        self, run_id: str, state: RunState, action: CodeAction, request: Any,
        execute: Callable[[Any], Any], *, arguments: dict[str, Any] | None = None,
        model_supplied: frozenset[str] = frozenset(),
    ) -> Any:
        """One forge action through the gate with its permit (L18), inside the one retry layer
        of PROPOSING (16 L-I21, L-I53). Each attempt is its own gate call: a fresh single-use
        permit, the kill and budget re-checks, one decision pair in the trace. The forge never
        retries inside. A transient failure waits (cancel-aware, KS-I1) and tries again, at most
        `forge_retry.max_retries` times; then the run ends ERROR with its report. An unknown
        outcome that cannot be retried is IN_DOUBT: the INTENT stays open and the run ends ERROR
        (00 D12; D-03). A kill during an attempt or a wait ends the run CANCELLED."""
        from sentinel.forge import ForgeInDoubt

        policy = self._config.forge_retry
        token = self._table.cancellation_token(run_id)
        retries = 0
        while True:
            try:
                outcome = await self._code(
                    run_id, state, action,
                    {"request_sha256": request_hash(request), **(arguments or {})}, execute,
                    typed=request, model_supplied=model_supplied)
            except _RunEnded:
                raise
            except Exception as exc:
                klass = retry.classify_forge_error(
                    exc, action, max_retry_after_s=policy.backoff_max_s)
                if klass is retry.ForgeFailureClass.KILLED or token.is_cancelled():
                    raise _RunEnded(_End(Outcome.CANCELLED, ReasonCode.ST_12, ("POL-18",),
                                         f"{action.value} stopped by the kill switch")) from None
                if klass is retry.ForgeFailureClass.TRANSIENT and retries < policy.max_retries:
                    delay = policy.delay(retries + 1, retry_after_s=retry.retry_after_of(exc),
                                         rng=self._retry_rng)
                    # Never sleep past the run's wall-clock limit (L-I22): a wait that does not
                    # fit ends the run ERROR now, and that retry is not counted as used.
                    left = (self._table.limits(run_id).max_wall_seconds
                            - self._table.usage(run_id).wall_seconds)
                    if delay < left:
                        retries += 1
                        await self._must_write(
                            run_id, state, EventType.RETRY_SCHEDULED, Actor.SYSTEM,
                            f"{action.value} retry {retries} in {delay:.1f}s",
                            RetryScheduledData(
                                role="forge", model="forge", attempt=retries,
                                error_class=ErrorClass.TRANSIENT,
                                delay_seconds=delay).model_dump(mode="json"))
                        if await retry.cancellable_sleep(delay, token, self._retry_sleep):
                            continue
                        raise _RunEnded(_End(
                            Outcome.CANCELLED, ReasonCode.ST_12, ("POL-18",),
                            f"{action.value} retry wait stopped by the kill switch")) from None
                if isinstance(exc, ForgeInDoubt):
                    raise _RunEnded(_End(
                        Outcome.ERROR, ReasonCode.ST_13, (),
                        f"{action.value} IN_DOUBT: its outcome is unknown and the INTENT stays "
                        f"open (00 D12); {retries} retries used")) from None
                raise _RunEnded(_End(
                    Outcome.ERROR, ReasonCode.ST_13, (),
                    f"{action.value} failed: {_name(exc)}; {retries} retries used")) from None
            break
        if not outcome.executed:
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13,
                                 _rule_ids(outcome.decisions),
                                 f"{action.value} was refused: {outcome.end_reason}"))
        return outcome.result

    # === Events, records and the run record ====================================================

    def _ctx(self, run_id: str, state: RunState) -> RunContext:
        run = self._table.run(run_id)
        return RunContext(run_id=run_id, repo_id=run.repo_id, state=state,
                          worktree=self._memory[run_id].worktree)

    def _state_of(self, run_id: str) -> RunState:
        return self._table.state(run_id)

    def _write(
        self, run_id: str, state: RunState, etype: EventType, actor: Actor, summary: str,
        data: Mapping[str, Any],
    ) -> bool:
        try:
            result = self._events.write(EventDraft(
                scope=EventScope.RUN, run_id=run_id, type=etype, state=state, actor=actor,
                summary=summary[:300], data=dict(data)))
        except Exception:
            return False
        return bool(result.persisted)

    # Off the loop (L-I37; P4-05r N1): every blocking call made from the run's async code goes
    # through `asyncio.to_thread`, and the coroutine awaits the persisted result, so the
    # write-before-act order holds within each coroutine. In-memory steps stay on the loop.

    async def _awrite(
        self, run_id: str, state: RunState, etype: EventType, actor: Actor, summary: str,
        data: Mapping[str, Any],
    ) -> bool:
        return await asyncio.to_thread(self._write, run_id, state, etype, actor, summary, data)

    async def _must_write(
        self, run_id: str, state: RunState, etype: EventType, actor: Actor, summary: str,
        data: Mapping[str, Any],
    ) -> None:
        if not await self._awrite(run_id, state, etype, actor, summary, data):
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, ("POL-18",),
                                 f"{etype.value} was not persisted: fail closed"))

    def _blob(self, run_id: str, text: str) -> str | None:
        """One blob, counted against the run's blob cap (L-J7; P4-04 M6). None: not stored."""
        try:
            result = self._events.put_blob(text.encode("utf-8"), run_id=run_id)
        except Exception:
            return None
        return result.sha256 if result.status.value == "persisted" else None

    async def _ablob(self, run_id: str, text: str) -> str | None:
        return await asyncio.to_thread(self._blob, run_id, text)

    async def _for_model(self, run_id: str, state: RunState, text: str, source: str) -> str:
        """Sandbox output that goes to a model as data, redacted as untrusted text by the gate
        (P4-INTr M1; P4-10a item 3), off the loop. If it cannot be redacted, or its entropy
        flag cannot be recorded, the run ends ERROR (fail closed)."""
        result = await asyncio.to_thread(self._gate.redact_for_model, run_id, state, text, source)
        if result is None:
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, ("POL-18",),
                                 "sandbox output for the model was not redacted or its entropy "
                                 "flag was not recorded: fail closed"))
        masked, flags = result
        if flags:
            # P4-10ar M1: the run-level flag joins the run's flags and record, as a model tool
            # result's does; its ID is never a counted-DENY flag ID (as V5's flags, P4-INT).
            self._table.discard_issued_flag_ids(run_id, {f.id for f in flags})
            await self._update_after_actions(run_id, list(flags), False)
        return masked

    async def _must_blob(self, run_id: str, text: str) -> str:
        """A blob stored before the event that references it; one that is not stored (a full
        disk, the run's blob cap) stops the run ERROR (L-J7; P4-04 M6: fail closed)."""
        ref = await self._ablob(run_id, text)
        if ref is None:
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, ("POL-18",),
                                 "a blob was not stored (blob cap or audit failure): fail closed"))
        return ref

    async def _record_evidence(self, run_id: str, state: RunState, evidence: Evidence) -> None:
        self._not_claimed(run_id)
        await self._must_write(
            run_id, state, EventType.EVIDENCE_RECORDED, Actor.SYSTEM,
            f"{evidence.check} {evidence.kind.value}: {evidence.status.value}",
            EvidenceRecordedData(evidence=evidence).model_dump(mode="json"))
        self._memory[run_id].evidence.append(evidence)

    def _not_claimed(self, run_id: str) -> None:
        """Once the token is cancelled or the run is claimed (ENDED), P2-08 writes no more run
        events: the kill path or `_terminate` owns the rest (review R1-02)."""
        if (self._table.cancellation_token(run_id).is_cancelled()
                or self._table.state(run_id) is RunState.ENDED):
            raise _RunEnded(_End(Outcome.CANCELLED, ReasonCode.ST_12, ("POL-18",),
                                 "the run was stopped"))

    async def _transition(self, run_id: str, to_state: RunState, guard: str) -> None:
        self._not_claimed(run_id)
        from_state = self._table.state(run_id)
        await self._must_write(
            run_id, from_state, EventType.STATE_TRANSITION, Actor.SYSTEM,
            f"{from_state.value} -> {to_state.value}",
            StateTransitionData(from_state=from_state, to_state=to_state,
                                guard=guard[:200]).model_dump(mode="json"))
        self._table.update_run(run_id, state=to_state)
        await self._save(run_id)

    async def _set_attempts(self, run_id: str, **used: int) -> None:
        run = self._table.run(run_id)
        attempts = run.attempts.model_copy(update=used)
        self._table.update_run(run_id, attempts=attempts.model_dump())
        await self._save(run_id)

    def _synced(self, run_id: str) -> Run:
        usage = self._table.usage(run_id)
        return self._table.update_run(run_id, usage=usage.model_dump())

    def _sync_usage(self, run_id: str) -> None:
        self._synced(run_id)

    async def _save(self, run_id: str) -> None:
        run = self._synced(run_id)
        try:
            await asyncio.to_thread(self._index.save_run, run)
        except Exception as exc:
            raise _RunEnded(_End(Outcome.ERROR, ReasonCode.ST_13, (),
                                 f"the run record was not saved: {_name(exc)}")) from None

    # === Terminal outcomes (03 §4 "any -> terminal"; L58) =====================================

    def _kill_view_state(self, run_id: str) -> RunState:
        """The kill thread's claim (P2-16 `current_state`, read once at kill step 6, right before
        it writes CANCELLED). Under the terminal lock: a run that has not ended is marked ENDED
        and claimed for the kill thread, which then writes every terminal record (L29, L58); the
        previous state is returned for its transition. A run already ended (claimed by
        `_terminate`) answers ENDED and the kill thread writes nothing. Whoever claims first is
        the one writer of the terminal state (review R1-02)."""
        with self._terminal_lock:
            state = self._table.state(run_id)
            if state is not RunState.ENDED:
                self._mark_ended(run_id, _End(Outcome.CANCELLED, ReasonCode.ST_12, ("POL-18",),
                                              "kill switch"))
                memory = self._memory.get(run_id)
                if memory is not None:
                    memory.claimed_by_kill = True
            return state

    def _terminate(self, run_id: str, end: _End, *, registered: bool) -> Outcome:
        self._close_beats(run_id)  # no heartbeat record after the terminal ones (P4-05r N4)
        token = self._table.cancellation_token(run_id)
        memory = self._memory.get(run_id, _RunMemory())
        with self._terminal_lock:
            cancelled = end.outcome is Outcome.CANCELLED or token.is_cancelled()
            from_state = self._table.state(run_id)
            claimed_by_kill = memory.claimed_by_kill
            if not cancelled and from_state is not RunState.ENDED:
                # Claim before writing: a kill that reaches step 6 now finds ENDED.
                self._mark_ended(run_id, end)
        if claimed_by_kill or cancelled:
            return self._cancelled(run_id, end, registered=registered, from_state=from_state)
        if from_state is RunState.ENDED:
            return self._table.run(run_id).outcome or Outcome.ERROR
        ok = self._write_terminal(run_id, from_state, end)
        return end.outcome if ok else Outcome.ERROR

    def _mark_ended(self, run_id: str, end: _End) -> None:
        self._sync_usage(run_id)
        now = utc_now()
        self._table.update_run(run_id, state=RunState.ENDED, outcome=end.outcome,
                               reason=end.reason, ended_at=now)

    def _cancelled(
        self, run_id: str, end: _End, *, registered: bool, from_state: RunState
    ) -> Outcome:
        """CANCELLED has one writer (L29, L58; review R1-02). For a registered run P2-08 waits for
        the kill path: once its step 6 has claimed the run, the kill thread writes every terminal
        record and P2-08 writes none, however long step 7 takes (bounded by
        `kill_wait_total_seconds`, then the record is only synced). A run the kill path never
        claims (it was not registered, or the kill path finished or stalled without reaching it)
        is claimed and closed here, so no run stays open."""
        memory = self._memory.get(run_id, _RunMemory())
        if registered and self._kill_switch is not None:
            deadline = time.monotonic() + self._config.kill_wait_total_seconds
            # P4-02 M1: a per-run kill ends the wait as soon as it finishes; `wait_done` alone
            # waits for the global kill only, so a run kill held `start_run` for the backstop.
            wait_kill = getattr(self._kill_switch, "wait_kill", None)
            while True:
                remaining = deadline - time.monotonic()
                step = max(0.0, min(self._config.kill_wait_seconds, remaining))
                try:
                    if callable(wait_kill):
                        done = wait_kill(run_id, step)
                    else:
                        done = self._kill_switch.wait_done(step)
                except Exception:
                    done = None
                with self._terminal_lock:
                    claimed = memory.claimed_by_kill
                if done is not None or time.monotonic() >= deadline:
                    break
                if not claimed:
                    continue  # the kill path has not reached step 6 yet: keep waiting
        with self._terminal_lock:
            if memory.claimed_by_kill:
                state = RunState.ENDED
            else:
                state = self._table.state(run_id)
                if state is not RunState.ENDED:
                    self._mark_ended(run_id, _End(Outcome.CANCELLED, ReasonCode.ST_12,
                                                  end.rule_ids or ("POL-18",), end.detail))
        if memory.claimed_by_kill:
            # The kill thread's last writes can finish after its own wait budget (its writer
            # thread keeps them): wait, bounded, until its `trace.closed` is on disk.
            deadline = time.monotonic() + self._config.kill_wait_total_seconds
            while time.monotonic() < deadline:
                try:
                    if self._events.head(EventScope.RUN, run_id).final:
                        break
                except Exception:
                    break
                time.sleep(0.05)
            self._finish_record(run_id)
            return Outcome.CANCELLED
        if state is RunState.ENDED:
            return self._table.run(run_id).outcome or Outcome.CANCELLED
        cancelled = _End(Outcome.CANCELLED, ReasonCode.ST_12, end.rule_ids or ("POL-18",),
                         end.detail or "kill switch")
        self._write_terminal(run_id, from_state, cancelled)
        return Outcome.CANCELLED

    def _write_stop_documents(self, run_id: str, end: _End) -> dict[str, Any]:
        """REPORTING for every stop (L-F8): the P3-06b templates, built from the stop-facts
        record, verified by P3-12's `verify_outbound`, and written as local files, never sent
        (POL-13). A failing document is replaced by its code-facts-only variant with a flag
        and the outcome stays (L-E12). Never changes the run's outcome."""
        if end.outcome is Outcome.CANCELLED:
            return {}  # the kill thread's own report is the one text (L29, L-G17)
        written: dict[str, Any] = {}
        if isinstance(self._redactor, _Unwired):
            # No secret scanner (an unstarted run of the create-only orchestrator): nothing is
            # written, with the reason, and no flag is raised for it (P3-14r M5).
            return {"skipped": {"written": False, "reason": "no secret scanner wired"}}
        try:
            facts = self._stop_facts(run_id, end)
            documents, findings, failing, refused = render_stop_documents(
                facts, scanner=self._redactor, checks=self._report_checks(run_id),
                links=frozenset({trace_link(run_id), *self._table.code_links(run_id)}),
                flagged_span=self._flagged_span(run_id))
            self._flag_slots(run_id, RunState.ENDED, [*flag_worthy(findings), *failing])
            self._record_checks_absent(run_id, self._absent_checks(run_id))
            for name, reason in refused.items():
                written[name] = {"written": False, "reason": reason}
            for name, text in documents.items():
                if name in DRAFT_NAMES:
                    written[name] = self._write_reply_draft(run_id, name, text)
                    continue
                path, digest = write_report(self._config.report_dir, run_id, text, name)
                written[name] = {"path": report_ref(path), "sha256": digest}  # P5-06c
        except Exception as exc:  # a template failure never changes the outcome
            written["error"] = {"written": False, "reason": _name(exc)}
        return written

    def _absent_checks(self, run_id: str) -> tuple[str, ...]:
        """The sanitiser steps with no installed check for this run: 8b until P3-02 (step 8 is
        the run's own flagged-span check)."""
        checks = self._report_checks(run_id)
        return tuple(step for step, check in (("8", checks.flagged_span),
                                              ("8b", checks.free_text)) if check is None)

    def _write_reply_draft(self, run_id: str, name: str, text: str) -> dict[str, Any]:
        """A reply or clarification draft: a local file only (POL-13), through the ToolGate with
        a single-use permit bound to the path and the full text (`ReplyDraftRequest`), and a
        `write_reply_draft` ledger entry: INTENT first, the file only once that event persisted,
        then COMMITTED or FAILED (L18, L228; D12). The text was verified by `verify_outbound`
        (POL-10, POL-25) at build time, before this request. No permit registry: nothing is
        written (fail closed)."""
        registry = self._draft_permits
        if registry is None:
            return {"written": False, "reason": "no permit registry"}
        action = CodeAction.WRITE_REPLY_DRAFT
        run = self._table.run(run_id)
        data_dir = self._config.report_dir.parent
        rel = f"{self._config.report_dir.name}/{run_id}.{name}.md"
        try:
            typed = ReplyDraftRequest(run_id=run_id, work_item_id=run.work_item_id, path=rel,
                                      text=text)
        except ValidationError:
            return {"written": False, "reason": "the draft is not a valid request"}
        created = utc_now()
        target = data_dir / self._config.report_dir.name / f"{run_id}.{name}.md"
        existed = target.exists()
        if not self._ledger_event(run_id, name, run.work_item_id, rel,
                                  LedgerStatus.INTENT, created):
            return {"written": False, "reason": "the INTENT was not persisted"}
        request = GateRequest(
            run_id=run_id, state=RunState.ENDED, requester=Requester.CODE, action=action,
            arguments={"request_sha256": request_hash(typed), "path": rel},
            permit_request_hash=request_hash(typed))

        def execute(permit: Any) -> str:
            registry.consume(permit, binding_for(action, typed))
            path, _ = write_report(data_dir / self._config.report_dir.name, run_id, text, name)
            # P5-06c: the ledger's external_ref and the documents' path name the draft
            # relative to the data directory (`rel`), never the host path.
            return report_ref(path)

        try:
            outcome = self._gate.run_code_action(request, execute, typed_request=typed)
            ok = outcome.executed
        except Exception:
            outcome, ok = None, False
        if not ok and not existed and target.exists():
            # The file was created but the write did not finish (P3-14r M4; D12): FAILED only
            # once the partial file is gone; else the INTENT stays open and reads IN_DOUBT.
            try:
                target.unlink()
            except OSError:
                return {"written": False, "ledger": "INTENT open (IN_DOUBT)",
                        "reason": "a partial draft could not be removed"}
        status = LedgerStatus.COMMITTED if ok else LedgerStatus.FAILED
        persisted = self._ledger_event(run_id, name, run.work_item_id, rel, status, created,
                                       external_ref=outcome.result if ok and outcome else None)
        if not persisted:  # P3-14r L4: never claim a ledger state that is not on disk
            return {"written": bool(ok), "ledger": "INTENT open (IN_DOUBT)",
                    "reason": f"the {status.value} entry was not persisted"}
        if ok and outcome is not None:
            return {"path": outcome.result, "sha256": sha256_hex(text.encode("utf-8")),
                    "ledger": "COMMITTED"}
        return {"written": False, "ledger": "FAILED"}

    def _ledger_event(self, run_id: str, name: str, work_item_id: str, target: str,
                      status: LedgerStatus, created: Any, external_ref: str | None = None) -> bool:
        from sentinel.domain.events import LedgerEventData
        from sentinel.forge.ledger import idempotency_key

        entry = LedgerEntry(
            run_id=run_id, action=LedgerAction.WRITE_REPLY_DRAFT, target=target,
            # Per run (P3-14r L5): a later run of the same item never overwrites this entry.
            idempotency_key=(f"{idempotency_key(work_item_id, LedgerAction.WRITE_REPLY_DRAFT)}"
                             f":{run_id}:{name}"),
            status=status, external_ref=external_ref, created_at=created, updated_at=utc_now())
        etype = {LedgerStatus.INTENT: EventType.LEDGER_INTENT,
                 LedgerStatus.COMMITTED: EventType.LEDGER_COMMITTED,
                 LedgerStatus.FAILED: EventType.LEDGER_FAILED}[status]
        return self._write(run_id, RunState.ENDED, etype, Actor.SYSTEM, f"{etype.value} {name}",
                           LedgerEventData(entry=entry).model_dump(mode="json"))

    def _finish_record(self, run_id: str) -> None:
        """The kill thread wrote the terminal records: save the (claimed, ENDED) run record."""
        try:
            self._index.save_run(self._table.run(run_id))
        except Exception:
            pass

    def _write_terminal(self, run_id: str, from_state: RunState, end: _End) -> bool:
        """`state.transition` -> ENDED, `run.outcome`, the report and `report.written`, then
        `trace.closed` (the same order as the kill path). False when any part failed."""
        run = self._table.run(run_id)
        memory = self._memory.get(run_id, _RunMemory())
        ok = self._write(
            run_id, from_state, EventType.STATE_TRANSITION, Actor.SYSTEM,
            f"{from_state.value} -> ENDED: {end.outcome.value}",
            StateTransitionData(from_state=from_state, to_state=RunState.ENDED,
                                guard=end.detail[:200]).model_dump(mode="json"))
        rule_ids = tuple(r for r in end.rule_ids if is_rule_id(r))
        # P3-06ar M6: `RunOutcomeData` is a closed contract, so the run's V6 refusal categories go
        # into the outcome event's code-written summary (and into the V6 evidence record).
        refusals = (f"; V6 refusals: {', '.join(memory.v6_refusals)}"
                    if memory.v6_refusals else "")
        self._v6_review.forget(run_id)
        ok = self._write(
            run_id, RunState.ENDED, EventType.RUN_OUTCOME, Actor.SYSTEM,
            f"run {end.outcome.value}" + (f" ({end.reason.value})" if end.reason else "")
            + refusals,
            RunOutcomeData(outcome=end.outcome, reason=end.reason,
                           rule_ids=rule_ids).model_dump(mode="json")) and ok
        documents = self._write_stop_documents(run_id, end)
        notes = (*end.notes, *memory.notes)
        if memory.worktree is not None:
            notes = (*notes, f"worktree kept at {memory.worktree.path} (L130)")
        try:
            # P4-04 (AUD-07): the head after `run.outcome`, so `trace verify` can anchor it.
            head = self._events.head(EventScope.RUN, run_id)
        except Exception:
            head = None
        facts = ReportFacts(
            run=run, provenance=self._table.slot(run_id).provenance, rule_ids=rule_ids,
            detail=end.detail, evidence=tuple(memory.evidence),
            flags=tuple(self._table.flags(run_id)), notes=notes, pr_ref=memory.pr_ref,
            chain_head=head)
        text = render_report(facts)
        report_check = "POL-10 passed"
        if not isinstance(self._redactor, _Unwired):
            try:
                clean = report_secret_free(text, self._redactor)  # type: ignore[arg-type]
            except Exception:
                clean = False
            if not clean:  # P3-14r L1: the code-facts-only run report instead
                text = render_report(facts, code_facts_only=True)
                report_check = "POL-10 refused the full text: code facts only"
        else:
            report_check = "not checked: no secret scanner wired"
        try:
            path, digest = write_report(self._config.report_dir, run_id, text)
            ok = self._write(
                run_id, RunState.ENDED, EventType.REPORT_WRITTEN, Actor.SYSTEM,
                f"report written ({end.outcome.value})",
                {"path": report_ref(path), "sha256": digest, "outcome": end.outcome.value,
                 # RT-IN-07 review F-3: the run's final risk, after every flag (the stop
                 # documents' slot flags included); `run.outcome` is a closed contract.
                 "risk": self._table.run(run_id).risk.value,
                 "report_check": report_check,
                 "template_checks_absent": list(memory.checks_absent),
                 **({"documents": documents} if end.outcome is not Outcome.CANCELLED
                    else {})}) and ok
        except OSError:
            ok = False
        try:
            closed = self._events.close_run(run_id, end.outcome)
            ok = bool(closed.persisted) and ok
        except Exception:
            ok = False
        try:
            self._index.save_run(self._table.run(run_id))
        except Exception:
            ok = False
        return ok


# --- Helpers ---------------------------------------------------------------------------------------


class _Unwired:
    """Stands in for an action collaborator of the create-only orchestrator: any use raises."""

    def __getattr__(self, name: str) -> Any:
        raise RuntimeError(f"not wired: {name} is unavailable before start_run")

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("not wired before start_run")


def _name(exc: BaseException) -> str:
    return type(exc).__name__


def _ok(outcome: ToolCallOutcome) -> bool:
    return outcome.status is CallStatus.EXECUTED and not outcome.is_error


def _rule_ids(decisions: Sequence[PolicyDecision]) -> tuple[str, ...]:
    ids: list[str] = []
    for decision in decisions:
        if decision.decision is Decision.ALLOW:
            continue
        for rule_id in sorted(decision.deciding_rule_ids):
            if rule_id not in ids:
                ids.append(rule_id)
    return tuple(ids)


def _escalate_reason(rule_ids: Sequence[str]) -> ReasonCode | None:
    for rule_id in rule_ids:
        reason = _ESCALATE_REASONS.get(rule_id)
        if reason is not None:
            return reason
    return None


def _gate_end(outcome: Outcome, rule_ids: tuple[str, ...], detail: str) -> _End:
    reason = {
        Outcome.CANCELLED: ReasonCode.ST_12,
        Outcome.BUDGET_EXHAUSTED: ReasonCode.ST_11,
        Outcome.ESCALATED: _escalate_reason(rule_ids),
        Outcome.ERROR: ReasonCode.ST_14 if "POL-23" in rule_ids else ReasonCode.ST_13,
    }.get(outcome)
    return _End(outcome, reason, rule_ids, detail)


def _llm_error_end(error: ErrorClass) -> _End:
    if error is ErrorClass.CANCELLED:
        return _End(Outcome.CANCELLED, ReasonCode.ST_12, ("POL-18",), "model call cancelled")
    if error is ErrorClass.BUDGET_STOP:
        return _End(Outcome.BUDGET_EXHAUSTED, ReasonCode.ST_11, ("POL-16",),
                    "the model call's reservation was refused or the budget stop is engaged")
    return _End(Outcome.ERROR, ReasonCode.ST_13, (), f"model call failed ({error.value})")


def delta_modes(
    diff_text: str, paths: Sequence[str]
) -> tuple[dict[str, str], dict[str, str]]:
    """The git modes of `paths` from git's own `diff-tree -p` of the base tree and a tree of
    those paths (code-produced, never model text): (entries, base_modes) as POL-21 full takes
    them (P4-01 call site 5; `integrity.check_worktree_integrity_full`). A new file has an
    entry and no base mode; a deletion has the base mode and `DELETED_MODE`; an unchanged mode
    comes from the `index` line. A path with no header of its own in the diff gets neither, so
    POL-21 escalates it (an entry and the delta disagree: fail closed)."""
    from sentinel.orchestrator.v6 import _diff_header
    from sentinel.policy.integrity import DELETED_MODE

    headers = {header: path for path in paths for header in _diff_header(path)}
    entries: dict[str, str] = {}
    base: dict[str, str] = {}
    current: str | None = None
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            current = headers.get(line)
            continue
        if current is None:
            continue
        found = _MODE_LINE_RE.fullmatch(line)
        if found is not None:
            kind, mode = found.groups()
            if kind == "old mode":
                base[current] = mode
            elif kind == "new mode" or kind == "new file mode":
                entries[current] = mode
            elif kind == "deleted file mode":
                base[current], entries[current] = mode, DELETED_MODE
            continue
        index = _INDEX_LINE_RE.fullmatch(line)
        if index is not None and index.group(1) is not None:
            entries.setdefault(current, index.group(1))
            base.setdefault(current, index.group(1))
    return entries, base


#: git's mode header lines and the `index` line (whose mode is there when it did not change).
_MODE_LINE_RE: Final = re.compile(
    r"(old mode|new mode|new file mode|deleted file mode) ([0-7]{6})")
_INDEX_LINE_RE: Final = re.compile(r"index [0-9a-f]{7,64}\.\.[0-9a-f]{7,64}(?: ([0-7]{6}))?")


def _json_bytes(messages: Sequence[Mapping[str, Any]]) -> int:
    import json

    return len(json.dumps(list(messages), ensure_ascii=False, default=str).encode("utf-8"))
