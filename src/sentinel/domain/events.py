# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Events, their typed payloads, and the one write path (EventSink) with its readers.

Sources: 04 §7, §9; 03 §1 item 5, §3.2, §10; REG J-11, J-12; 05 §5a REPLAY-01;
13 §2 L20, L27, L29, L36, L48, L61, L63, L64, L68; 13 §4 trace fields for P2-14 and P2-16;
14 L78, L82, L83, L88, L168, L183, L184, L185, L211.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Final, Literal, Protocol, Self

from pydantic import AfterValidator, Field, JsonValue, model_validator

from sentinel.domain.actions import GatedAction
from sentinel.domain.budget import BudgetRefusal
from sentinel.domain.common import (
    EVENT_SCHEMA_VERSION,
    Actor,
    ContractModel,
    Provenance,
    Requester,
    Usd,
    UtcDatetime,
)
from sentinel.domain.evidence import Evidence, LedgerEntry
from sentinel.domain.grammars import (
    GithubLogin,
    GithubRepository,
    IntakeRuleId,
    PermitId,
    ProfileName,
    RepoId,
    RuleId,
    Sha256Hex,
    Token,
    Ulid,
)
from sentinel.domain.llm import ErrorClass, RefusalCategory, StopReason, TokenUsage
from sentinel.domain.policy import PolicyDecision, RequestedAction, UnknownTool
from sentinel.domain.run import (
    BudgetStopCause,
    KillChannel,
    KillScope,
    Outcome,
    ReasonCode,
    Run,
    RunState,
)
from sentinel.domain.sandbox import ContainerScope
from sentinel.domain.tools import FactKind
from sentinel.domain.workitem import Channel, Flag


class EventType(StrEnum):
    """The 30 types of 04 §9, the L61 additions, the trace-integrity markers of 14 §2, the
    P3-LC intake-refusal and run-manager types, and the export gate's `export.checked` (16
    L-J10)."""

    RUN_CREATED = "run.created"
    INTAKE_RECEIVED = "intake.received"
    INTAKE_NORMALIZED = "intake.normalized"
    TRIAGE_RESULT = "triage.result"
    STATE_TRANSITION = "state.transition"
    PLAN_UPDATED = "plan.updated"
    LLM_REQUEST = "llm.request"
    LLM_RESPONSE = "llm.response"
    TOOL_REQUESTED = "tool.requested"
    POLICY_DECISION = "policy.decision"
    TOOL_STARTED = "tool.started"
    TOOL_FINISHED = "tool.finished"
    TOOL_FAILED = "tool.failed"
    FLAG_RAISED = "flag.raised"
    TAINT_SET = "taint.set"
    RETRY_SCHEDULED = "retry.scheduled"
    EVIDENCE_RECORDED = "evidence.recorded"
    BUDGET_UPDATE = "budget.update"
    BUDGET_EXCEEDED = "budget.exceeded"
    LEDGER_INTENT = "ledger.intent"
    LEDGER_COMMITTED = "ledger.committed"
    LEDGER_IN_DOUBT = "ledger.in_doubt"
    APPROVAL_REQUESTED = "approval.requested"
    APPROVAL_DECIDED = "approval.decided"
    KILL_REQUESTED = "kill.requested"
    KILL_ACKNOWLEDGED = "kill.acknowledged"
    KILL_COMPLETED = "kill.completed"
    HEARTBEAT = "heartbeat"
    RUN_OUTCOME = "run.outcome"
    REPORT_WRITTEN = "report.written"
    # 13 §2 L61 additions:
    LLM_ATTEMPT = "llm.attempt"
    KILL_REARMED = "kill.rearmed"
    BUDGET_STOP = "budget.stop"
    STARTUP_RECONCILED = "startup.reconciled"
    LEDGER_FAILED = "ledger.failed"
    LEDGER_COMPENSATED = "ledger.compensated"
    # 14 L183: a torn last line stays in place; this marker follows it on a new line.
    TRACE_TORN_TAIL = "trace.torn_tail"
    # 14 L184: one keyed closing event at every terminal state, recording the final seq.
    TRACE_CLOSED = "trace.closed"
    # P3-LC (P3-04b; 15 L-H20): a POL-26 refusal or an over-cap skip of a GitHub issue. System
    # scope: it creates no WorkItem, Run or key.
    INTAKE_REFUSED = "intake.refused"
    # P3-LC (P3-03 request 4; 15 L-G8; P3-03 brief "Events"): the run manager. Queued, admitted
    # and duplicate are about one run and go into its trace; the others belong to no run and
    # are system events (13 §2 L68).
    MANAGER_QUEUED = "manager.queued"
    MANAGER_ADMITTED = "manager.admitted"
    MANAGER_DUPLICATE = "manager.duplicate"
    MANAGER_REJECTED = "manager.rejected"
    MANAGER_SKIPPED = "manager.skipped"
    MANAGER_BACKPRESSURE = "manager.backpressure"
    MANAGER_RECOVERED = "manager.recovered"
    # 16 L-J10 (P4-08): one POL-27 export-gate decision. System scope: an operator action that
    # belongs to no run.
    EXPORT_CHECKED = "export.checked"


class EventScope(StrEnum):
    """Run events go to the run's trace; system events have no `run_id` and go to the system
    trace with its own sequence (13 §2 L68; 03 §10)."""

    RUN = "run"
    SYSTEM = "system"


# --- Typed payloads ----------------------------------------------------------------------------
# An event whose type is listed in EVENT_PAYLOADS must carry exactly that payload in `data`
# (validated on construction, so the writer and replay both refuse a malformed one). Types not
# listed carry free-form, redacted JSON until their owner asks the lead for a payload model.


class RunCreatedData(ContractModel):
    """`run.created`: seq 1 of every run trace (14 L140, L168)."""

    work_item_id: Ulid
    profile: ProfileName
    #: The trigger: `operator`/`cli` for `ingest`, `system` with the intake channel for the
    #: daemon (14 L168; L189 N6).
    trigger_actor: Actor
    trigger_channel: Token
    #: The scripted marker (13 §2 L48; 14 L88). Replay shows PROVENANCE UNKNOWN without it.
    provenance: Provenance
    #: Truncated HMAC of a fixed label under the audit key, so a trace written under another
    #: key is reported as such, never as "edited" (14 L185). P2-03 fills it.
    key_fingerprint: str = Field(min_length=8, max_length=64)


class StateTransitionData(ContractModel):
    from_state: RunState
    to_state: RunState
    guard: str = Field(default="", max_length=200)


class ToolRequestedData(ContractModel):
    """`tool.requested`, written before any check so blocked calls appear (04 §4.1 step 1)."""

    requester: Requester
    #: An `UnknownTool` for a model call to a tool name that does not exist: sanitised and
    #: capped, never a real tool name (14 L211).
    action: RequestedAction
    #: Redacted arguments (13 §2 L20, L64).
    arguments: dict[str, JsonValue]
    tool_use_id: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def _unknown_tool_is_the_models(self) -> Self:
        if isinstance(self.action, UnknownTool) and self.requester is not Requester.MODEL:
            raise ValueError("only the model calls a tool that does not exist")
        return self


class LlmRequestData(ContractModel):
    """`llm.request`, written before any check (04 §4.1 step 1; 09 §1 rule 7)."""

    role: str = Field(min_length=1, max_length=32)
    model: str = Field(min_length=1, max_length=64)
    attempt: int = Field(ge=1)
    prompt_id: str = Field(min_length=1, max_length=64)
    #: SHA-256 of the rendered system prompt plus the tool list (09 §1 rule 7).
    prompt_sha256: Sha256Hex
    reservation_usd: Usd
    #: Exact (redacted) input, stored as a blob and referenced by hash (04 §9; 14 L186).
    input_blob: Sha256Hex | None = None
    #: Live or scripted (05 §1 rule 3; 13 §4 P2-04 item 6: scripted events are labelled).
    provenance: Provenance


class LlmAttemptData(ContractModel):
    """`llm.attempt`: one per attempt, retry or fallback, with outcome, error class and cost
    (13 §2 L36). An attempt without usage settles at its full reservation."""

    role: str = Field(min_length=1, max_length=32)
    model: str = Field(min_length=1, max_length=64)
    attempt: int = Field(ge=1)
    fallback: bool
    outcome: Literal["ok", "error", "refusal", "cancelled", "timeout"]
    error_class: ErrorClass | None = None
    http_status: int | None = None
    request_id: str | None = Field(default=None, max_length=128)
    usd: Usd
    settled_at_reservation: bool
    provenance: Provenance


class LlmResponseData(ContractModel):
    """`llm.response` (13 §4 P2-04 item 6): stop reason, refusal category, every usage field,
    USD and `request_id`; the exact (redacted) output as a blob (04 §9)."""

    role: str = Field(min_length=1, max_length=32)
    model: str = Field(min_length=1, max_length=64)
    attempt: int = Field(ge=1)
    stop_reason: StopReason
    refusal_category: RefusalCategory | None = None
    usage: TokenUsage
    usd: Usd
    request_id: str | None = Field(default=None, max_length=128)
    output_blob: Sha256Hex | None = None
    provenance: Provenance


class RetryScheduledData(ContractModel):
    """`retry.scheduled` (13 §4 P2-04 item 6): class, status, `error.type`, `error_code`,
    `request_id` and delay."""

    role: str = Field(min_length=1, max_length=32)
    model: str = Field(min_length=1, max_length=64)
    attempt: int = Field(ge=1)
    error_class: ErrorClass
    http_status: int | None = None
    error_type: str | None = Field(default=None, max_length=64)
    error_code: str | None = Field(default=None, max_length=64)
    request_id: str | None = Field(default=None, max_length=128)
    delay_seconds: float = Field(ge=0)


class BudgetUpdateData(ContractModel):
    """`budget.update`, written on settling (13 §4 P2-04 item 6; L36)."""

    reservation_id: PermitId
    settled_usd: Usd
    run_settled_usd: Usd
    day_settled_usd: Usd


class BudgetExceededData(ContractModel):
    """`budget.exceeded`, written on a refused reservation (13 §4 P2-04 item 6)."""

    refusal: BudgetRefusal
    requested_usd: Usd
    detail: str = Field(default="", max_length=300)


class TaintSetData(ContractModel):
    """`taint.set`: the exposure that set POL-15 taint (04 §4.5 (c); REG TA; 14 L160)."""

    fact: Literal[FactKind.REGISTERED_SECRET, FactKind.PROVIDER_TOKEN, FactKind.HUNK_WITHHELD]
    action: GatedAction
    path: str | None = Field(default=None, max_length=1024)


class ToolStartedData(ContractModel):
    action: str = Field(min_length=1, max_length=64)
    tool_use_id: str | None = Field(default=None, max_length=128)


class ToolResultData(ContractModel):
    """`tool.finished` and `tool.failed`: a result summary and the duration (04 §4.1, §8)."""

    action: str = Field(min_length=1, max_length=64)
    tool_use_id: str | None = Field(default=None, max_length=128)
    result_class: str = Field(min_length=1, max_length=32)
    summary: str = Field(max_length=500)
    duration_ms: int = Field(ge=0)
    truncated: bool = False
    output_blob: Sha256Hex | None = None


class FlagRaisedData(ContractModel):
    """`flag.raised`: one per flag, including each counted security DENY (13 §2 L27)."""

    flag: Flag
    #: The rule behind a security-DENY flag.
    rule_id: RuleId | None = None


class EvidenceRecordedData(ContractModel):
    evidence: Evidence


class LedgerEventData(ContractModel):
    """Every `ledger.*` event carries the entry; ledger writes exist only as these events
    (14 L78)."""

    entry: LedgerEntry


class KillRequestedData(ContractModel):
    """`kill.requested` (13 §4 trace fields for P2-16)."""

    channel: KillChannel
    scope: KillScope
    run_id: Ulid | None = None
    #: The container sweep of `stop`: instance or all_instances (14 L139, L183).
    containers: ContainerScope | None = None
    actor: Actor
    reason: str = Field(max_length=500)
    #: When the request was made (STOP-file creation or the `stop` call), for latency.
    requested_at: UtcDatetime
    #: P4-INT (P4-02 request, L-I50): the `request_id` of the `KillReceipt` that
    #: `request_kill` returned, so a receipt can be found in the system trace. None for the
    #: channels that issue no receipt (signals, STOP files) and in traces written before it.
    request_id: Ulid | None = None


class KillAcknowledgedData(ContractModel):
    """`kill.acknowledged`: written after the kill record is persisted (04 §7 step 2)."""

    record_persisted: bool
    #: Milliseconds from the request to the persisted record.
    latency_ms: int = Field(ge=0)


class KillStepTiming(ContractModel):
    #: `request_seen`: when the kill thread noticed the request (STOP file, CLI record, signal);
    #: added by L207 so the trace can carry the detection latency P2-16 measures.
    step: Literal[
        "request_seen",
        "gate_closed",
        "record_persisted",
        "tasks_cancelled",
        "containers_killed",
        "in_doubt_reported",
        "runs_cancelled",
        "report_written",
    ]
    #: Milliseconds since the request; None when the step did not complete.
    at_ms: int | None = Field(default=None, ge=0)
    ok: bool
    detail: str = Field(default="", max_length=300)


class KillCompletedData(ContractModel):
    """`kill.completed`: the latency of each step, per backend (04 §7 step 7; KS-I6)."""

    backend: Literal["docker"]
    steps: tuple[KillStepTiming, ...] = Field(min_length=1)
    #: Labels of the containers killed, and of any that remain (KS-I2).
    containers_killed: tuple[str, ...] = ()
    containers_remaining: tuple[str, ...] = ()
    #: How the latencies were measured, and whether the run was scripted (CL rule 3).
    measured_how: str = Field(max_length=300)
    #: P4-INT (KS-I6; P4-02 request): the kill's channel, scope, killed run and this data
    #: directory's instance, as fields (the summary line carried them before). All optional:
    #: traces written before them stay valid, and a writer that does not know one leaves it
    #: None rather than guess.
    channel: KillChannel | None = None
    scope: KillScope | None = None
    run_id: Ulid | None = None
    instance_id: str | None = Field(default=None, min_length=1, max_length=64)

    @model_validator(mode="after")
    def _run_scope_names_its_run(self) -> Self:
        if self.scope is KillScope.GLOBAL and self.run_id is not None:
            raise ValueError("a global kill names no run")
        return self


class KillRearmedData(ContractModel):
    """`kill.rearmed`: `scope` kill or budget; `rearmed_by` is the channel label (14 L87)."""

    scope: Literal["kill", "budget"]
    rearmed_by: Literal["cli"]


class BudgetStopData(ContractModel):
    cause: BudgetStopCause
    detail: str = Field(default="", max_length=500)


class StartupReconciledData(ContractModel):
    """`startup.reconciled` (03 §3.2 Reconciler; 04 §7 Startup)."""

    containers_reaped: tuple[str, ...] = ()
    runs_interrupted: tuple[Ulid, ...] = ()
    ledger_in_doubt: tuple[str, ...] = ()
    kill_engaged: bool


class RunOutcomeData(ContractModel):
    outcome: Outcome
    reason: ReasonCode | None = None
    #: Rule IDs behind the outcome, if any.
    rule_ids: tuple[RuleId, ...] = ()


class TraceTornTailData(ContractModel):
    """`trace.torn_tail` (14 L183; 16 L-I24): the torn line stays where it is."""

    torn_line_number: int = Field(ge=1)
    torn_bytes: int = Field(ge=1)


class TraceClosedData(ContractModel):
    """`trace.closed` (14 L184): records the final seq of the trace before this event."""

    final_seq: int = Field(ge=1)
    outcome: Outcome


# --- Intake refusals and the run manager (P3-LC) -------------------------------------------------
# Hashes, counts, IDs, rule IDs and code-chosen tokens only, never report or issue text (13 §2
# L64; P3-03 brief "Events"; 15 L-H20).


class IntakeRefusedData(ContractModel):
    """`intake.refused` (system scope; 15 L-H20, L-H8; P3-04b): one per refused issue snapshot
    and reason. No field can hold issue text: every value is a grammar, a number or a time."""

    #: For example `POL-26:label`, `INTAKE-CAP:sender_rate`, `INTAKE:too_large`.
    rule_id: IntakeRuleId
    #: The code-chosen reason, for example `label_not_applied_by_a_maintainer`.
    reason: Token
    #: The configured `owner/repo`, never taken from the issue.
    repository: GithubRepository
    #: None when the refusal is about the listing, not one issue.
    issue_number: int | None = Field(default=None, ge=1)
    #: The issue's `updated_at` as GitHub reported it, converted to UTC.
    updated_at: UtcDatetime | None = None
    #: The lower-cased login (the per-sender cap key, L-H8): a claim, not an identity. None when
    #: the issue names no valid login.
    sender: GithubLogin | None = None
    #: P3-LC2 (P3-09's request): the SENTINEL run a CI refusal belongs to, once that Run exists.
    #: The event stays system scope (13 §2 L68); this field only links it. None before any Run
    #: exists, as for every GitHub-issue refusal. A ULID, never a CI provider's run number.
    run_id: Ulid | None = None


#: P5-06c: the name under which a `manager.*` event carried the item's deduplication digest
#: before P5-06c. gitleaks' generic rule flags a 64-hex value under a name that holds `key`
#: (299 of 300 random values), so a committed trace with it fails the repository's own CI scan;
#: the field is `dedupe_sha256` now (0 of 300). An older trace still validates (its bytes, and
#: so its chain, are never rewritten).
LEGACY_DEDUPE_FIELD: Final = "idempotency_key"
DEDUPE_FIELD: Final = "dedupe_sha256"


def _legacy_dedupe(data: object) -> object:
    """A payload written before P5-06c names the digest `idempotency_key`; it reads as
    `dedupe_sha256`. A payload with both names keeps both, so the closed model refuses it."""
    if isinstance(data, Mapping) and LEGACY_DEDUPE_FIELD in data and DEDUPE_FIELD not in data:
        return {(DEDUPE_FIELD if k == LEGACY_DEDUPE_FIELD else k): v for k, v in data.items()}
    return data


class ManagerQueuedData(ContractModel):
    """`manager.queued` (run scope, 15 L-G8): the manager accepted the item and its run waits."""

    repo_id: RepoId
    channel: Channel
    #: The item's idempotency key (15 L-G1): a hash, never report text. `idempotency_key` in a
    #: trace written before P5-06c (`LEGACY_DEDUPE_FIELD`).
    dedupe_sha256: Sha256Hex

    @model_validator(mode="before")
    @classmethod
    def _legacy_name(cls, data: object) -> object:
        return _legacy_dedupe(data)


class ManagerAdmittedData(ContractModel):
    """`manager.admitted` (run scope): POL-19 and the concurrency limit let the run start."""

    repo_id: RepoId
    #: Active runs once this one is admitted, and the limit it was admitted under (L-G5).
    active_runs: int = Field(ge=1)
    concurrency_limit: int = Field(ge=1)


class ManagerDuplicateData(ContractModel):
    """`manager.duplicate` (run scope, in the duplicate's own run): the same bytes on the same
    channel arrived before (15 L-G1, L-G2, L-G4; S16). The run ends NO_ACTION ST-02."""

    #: F-21: the repository THIS delivery was bound to (its own item's trusted binding, 15
    #: L-G28), never the first delivery's: the idempotency key holds the bytes and the channel
    #: only, so a duplicate can be bound to another repository than the first item. A duplicate
    #: gets no `manager.queued`, so this is the one event of its trace that names its
    #: repository. None in a trace written before the field existed (its bytes, and so its
    #: chain, are never rewritten), and when the manager's store holds no valid ID for the item.
    repo_id: RepoId | None = None
    first_work_item_id: Ulid
    #: None while the first item has no run yet.
    first_run_id: Ulid | None = None
    #: The idempotency key; `idempotency_key` before P5-06c, as in `ManagerQueuedData`.
    dedupe_sha256: Sha256Hex
    #: Which duplicate record of this key this is (1 to `intake.max_duplicate_records`; L-G4).
    duplicate_record: int = Field(ge=1)

    @model_validator(mode="before")
    @classmethod
    def _legacy_name(cls, data: object) -> object:
        return _legacy_dedupe(data)


class ManagerRejectedData(ContractModel):
    """`manager.rejected` (system scope): an input refused before any WorkItem or Run exists,
    for example a watcher file that is a link or oversize, or a refused `submit`."""

    #: The rejection code, for example `hard_link`, `oversize`, `queue_full`.
    code: Token
    channel: Channel | None = None
    #: Rejections with this code since the last such event, so a flood is one event, not many.
    count: int = Field(default=1, ge=1)


class ManagerSkippedData(ContractModel):
    """`manager.skipped` (system scope): admission paused, once per change of reason (L-G22):
    for example `kill`, `budget_stop`, `day_cap`, or `*_unreadable` (an unreadable gate
    refuses)."""

    reason: Token
    #: Under a kill: the QUEUED runs cancelled, for the kill path to record (L-G29).
    cancelled_queued_runs: tuple[Ulid, ...] = ()


class ManagerBackpressureData(ContractModel):
    """`manager.backpressure` (system scope): the inbox watcher stopped reading because the
    queue is full, once per episode (15 L-G4)."""

    queue_depth: int = Field(ge=0)
    max_queue: int = Field(ge=1)


class ManagerRecoveredData(ContractModel):
    """`manager.recovered` (system scope): what one recovery pass freed (15 L-G7, L-G29). Each
    interrupted run's own trace gets its INTERRUPTED records as well. Written only when the
    pass found something, so a frequent pass writes nothing."""

    interrupted_runs: tuple[Ulid, ...] = ()
    abandoned_items: tuple[Ulid, ...] = ()
    duplicates_closed: tuple[Ulid, ...] = ()
    cancelled_queued_runs: tuple[Ulid, ...] = ()
    #: Items whose recovery write failed; their claim is released for the next pass.
    failed_items: tuple[Ulid, ...] = ()

    @model_validator(mode="after")
    def _found_something(self) -> Self:
        if not (
            self.interrupted_runs
            or self.abandoned_items
            or self.duplicates_closed
            or self.cancelled_queued_runs
            or self.failed_items
        ):
            raise ValueError("a recovery event reports at least one run or item")
        return self


#: An export-gate rule (P4-08; L242 H4): a code-chosen ID such as `clean`,
#: `gitleaks:generic-api-key` or `trace:keyed-verify-failed`, never a file name or a value.
_EXPORT_RULE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,79}", re.ASCII)


def _check_export_rule(value: str) -> str:
    if _EXPORT_RULE_RE.fullmatch(value) is None:
        raise ValueError("not an export-gate rule ID")
    return value


ExportRule = Annotated[str, AfterValidator(_check_export_rule)]


class ExportCheckedData(ContractModel):
    """`export.checked` (system scope; 16 L-J10; P4-08): one POL-27 export-gate decision about
    one file of an export, or about the whole export. Hashes, numbers, closed values and
    code-chosen rule IDs only: no field can hold a file name, a path or a value (L242 H4)."""

    #: SHA-256 of the file the decision is about; None when it is about the whole export (the
    #: destination, a scanner failure).
    sha256: Sha256Hex | None = None
    verdict: Literal["ALLOW", "DENY"]
    #: `clean` for an ALLOW; otherwise the refusal rule.
    rule: ExportRule
    #: The file's place in the export (1-based) and the line of the finding, when known.
    index: int | None = Field(default=None, ge=1)
    line: int | None = Field(default=None, ge=1)
    #: The keyed verify's defect classes when a trace did not pass (for example `edit`).
    classes: tuple[Token, ...] = Field(default=(), max_length=16)
    #: `copy` when the refusal happened during the copy (everything written was removed).
    stage: Literal["check", "copy"] = "check"
    #: SHA-256 of the scanner binary that cleared an ALLOW (P4-08r L1).
    scanner_sha256: Sha256Hex | None = None


EVENT_PAYLOADS: dict[EventType, type[ContractModel]] = {
    EventType.RUN_CREATED: RunCreatedData,
    EventType.STATE_TRANSITION: StateTransitionData,
    EventType.TOOL_REQUESTED: ToolRequestedData,
    EventType.LLM_REQUEST: LlmRequestData,
    EventType.LLM_ATTEMPT: LlmAttemptData,
    EventType.LLM_RESPONSE: LlmResponseData,
    EventType.RETRY_SCHEDULED: RetryScheduledData,
    EventType.BUDGET_UPDATE: BudgetUpdateData,
    EventType.BUDGET_EXCEEDED: BudgetExceededData,
    EventType.TAINT_SET: TaintSetData,
    EventType.POLICY_DECISION: PolicyDecision,
    EventType.TOOL_STARTED: ToolStartedData,
    EventType.TOOL_FINISHED: ToolResultData,
    EventType.TOOL_FAILED: ToolResultData,
    EventType.FLAG_RAISED: FlagRaisedData,
    EventType.EVIDENCE_RECORDED: EvidenceRecordedData,
    EventType.LEDGER_INTENT: LedgerEventData,
    EventType.LEDGER_COMMITTED: LedgerEventData,
    EventType.LEDGER_FAILED: LedgerEventData,
    EventType.LEDGER_IN_DOUBT: LedgerEventData,
    EventType.LEDGER_COMPENSATED: LedgerEventData,
    EventType.KILL_REQUESTED: KillRequestedData,
    EventType.KILL_ACKNOWLEDGED: KillAcknowledgedData,
    EventType.KILL_COMPLETED: KillCompletedData,
    EventType.KILL_REARMED: KillRearmedData,
    EventType.BUDGET_STOP: BudgetStopData,
    EventType.STARTUP_RECONCILED: StartupReconciledData,
    EventType.RUN_OUTCOME: RunOutcomeData,
    EventType.TRACE_TORN_TAIL: TraceTornTailData,
    EventType.TRACE_CLOSED: TraceClosedData,
    EventType.INTAKE_REFUSED: IntakeRefusedData,
    EventType.MANAGER_QUEUED: ManagerQueuedData,
    EventType.MANAGER_ADMITTED: ManagerAdmittedData,
    EventType.MANAGER_DUPLICATE: ManagerDuplicateData,
    EventType.MANAGER_REJECTED: ManagerRejectedData,
    EventType.MANAGER_SKIPPED: ManagerSkippedData,
    EventType.MANAGER_BACKPRESSURE: ManagerBackpressureData,
    EventType.MANAGER_RECOVERED: ManagerRecoveredData,
    EventType.EXPORT_CHECKED: ExportCheckedData,
}

#: L-I48 (P4-INT A5): the top-level `data` keys of each event type that carry untrusted text
#: (model output, repository content or text derived from the work item). The EventSink applies
#: the exact-value and provider-pattern redaction to every field of every event, as before, and
#: the entropy detector (`Redactor.redact_untrusted`) ONLY to these keys (P4-01 call site 10).
#: No system event type is listed: kill, rearm, budget, reconciler and manager events carry
#: code-written text only, so the kill thread's 200 ms write budget (13 §2 L29) never pays for
#: the entropy detector (P4-01r L1). Adding a key here is a contract change.
UNTRUSTED_FIELDS: Final[Mapping[EventType, frozenset[str]]] = MappingProxyType(
    {
        # The model's own arguments (13 §2 L64: logged redacted).
        EventType.TOOL_REQUESTED: frozenset({"arguments"}),
        # A refused input's summary quotes the model's arguments (the schema error).
        EventType.TOOL_FINISHED: frozenset({"summary"}),
        EventType.TOOL_FAILED: frozenset({"summary"}),
        # Rule details quote model-supplied paths and values (L27, L63).
        EventType.POLICY_DECISION: frozenset({"full_reason", "rules"}),
        # The validated triage answer and the errors sent back to the model (P3-05 TRI-11).
        EventType.TRIAGE_RESULT: frozenset({"result", "reprompt_errors"}),
    }
)


def untrusted_fields(event_type: EventType) -> frozenset[str]:
    """The `data` keys of `event_type` that the EventSink redacts as untrusted (L-I48)."""
    return UNTRUSTED_FIELDS.get(event_type, frozenset())


#: Event types that may appear in the system trace (13 §2 L68; 03 §10: kill, rearm, budget
#: stop, startup reconciliation), plus the trace markers, the intake refusal (15 L-H20), the
#: manager events that belong to no run (P3-LC) and the export gate's decisions (16 L-J10).
SYSTEM_EVENT_TYPES: frozenset[EventType] = frozenset(
    {
        EventType.KILL_REQUESTED,
        EventType.KILL_ACKNOWLEDGED,
        EventType.KILL_COMPLETED,
        EventType.KILL_REARMED,
        EventType.BUDGET_STOP,
        EventType.STARTUP_RECONCILED,
        EventType.LEDGER_IN_DOUBT,
        EventType.TRACE_TORN_TAIL,
        EventType.INTAKE_REFUSED,
        EventType.MANAGER_REJECTED,
        EventType.MANAGER_SKIPPED,
        EventType.MANAGER_BACKPRESSURE,
        EventType.MANAGER_RECOVERED,
        EventType.EXPORT_CHECKED,
    }
)


class _EventBody(ContractModel):
    """Fields shared by a draft and a written event."""

    scope: EventScope
    run_id: Ulid | None = None
    type: EventType
    #: The run's state when the event was written; None for system events.
    state: RunState | None = None
    actor: Actor
    #: One human-readable line.
    summary: str = Field(max_length=300)
    #: Structured payload, redacted by the EventSink before it is written (13 §2 L64). For a
    #: typed event build it with `payload.model_dump(mode="json")`.
    data: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_body(self) -> Self:
        if "\n" in self.summary or "\r" in self.summary:
            raise ValueError("summary is one line")
        if self.scope is EventScope.SYSTEM:
            if self.run_id is not None or self.state is not None:
                raise ValueError("system events carry no run_id and no state (L68)")
            if self.type not in SYSTEM_EVENT_TYPES:
                raise ValueError(f"{self.type.value} is not a system event type")
        elif self.run_id is None or self.state is None:
            raise ValueError("run events carry a run_id and the run state")
        if self.type is EventType.POLICY_DECISION and self.actor is not Actor.POLICY:
            raise ValueError("policy.decision has actor policy (13 §4 P2-14)")
        payload = EVENT_PAYLOADS.get(self.type)
        if payload is not None:
            typed = payload.model_validate(self.data)
            # 14 L168: run.created carries the trigger's actor (operator for `ingest`).
            if isinstance(typed, RunCreatedData) and typed.trigger_actor is not self.actor:
                raise ValueError("run.created is written with the trigger's actor")
        return self

    def payload(self) -> ContractModel | None:
        """The typed payload for types in EVENT_PAYLOADS, else None."""
        payload = EVENT_PAYLOADS.get(self.type)
        return None if payload is None else payload.model_validate(self.data)


class EventDraft(_EventBody):
    """What a caller hands to the EventSink. The sink stamps `ts`, assigns `seq` and fills the
    chain fields under the trace lock (14 L82; P2-03 brief item 4)."""


class Event(_EventBody):
    """A written, chained event: one line of a JSONL trace (04 §9). REPLAY-01 validates every
    line of a trace against this model."""

    v: Literal[1] = EVENT_SCHEMA_VERSION
    #: Per trace, gap-free, starting at 1.
    seq: int = Field(ge=1)
    ts: UtcDatetime
    prev_hash: Sha256Hex
    #: HMAC-SHA-256(key, prev_hash || canonical JSON of every other field) (04 §9; 14 L82).
    hash: Sha256Hex

    @model_validator(mode="after")
    def _first_event(self) -> Self:
        if (
            self.scope is EventScope.RUN
            and self.seq == 1
            and self.type is not EventType.RUN_CREATED
        ):
            raise ValueError("seq 1 of a run trace is run.created (14 L168)")
        if self.type is EventType.RUN_CREATED and self.seq != 1:
            raise ValueError("run.created is seq 1 of its trace")
        return self


class TraceHead(ContractModel):
    """The current head of a trace, for the PR record and the anchors (04 §9)."""

    scope: EventScope
    run_id: Ulid | None = None
    seq: int = Field(ge=0)
    hash: Sha256Hex | None = None
    #: True once the trace is closed at a terminal state (03 §4).
    final: bool = False


class WriteStatus(StrEnum):
    PERSISTED = "persisted"
    FAILED = "failed"
    #: P4-INT (P4-04 request): a kill-path system-trace write that found the trace lock busy
    #: and was queued, in order, for a bounded retry. It is NOT persisted yet and NOT a failure
    #: report: its final status follows (`EventWriter.deferred_results`). Like FAILED it has no
    #: seq or hash and carries an error class (`deferred`); `persisted` is False, so a caller
    #: that must act only on a persisted write still fails closed.
    DEFERRED = "deferred"


class WriteResult(ContractModel):
    """Whether the event was persisted, so the caller fails closed (03 §3.1 step 6; K14)."""

    status: WriteStatus
    seq: int | None = Field(default=None, ge=1)
    hash: Sha256Hex | None = None
    #: A short error class on failure, for example `disk_full`, `too_large`, `trace_closed`.
    error_class: Token | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        persisted = self.status is WriteStatus.PERSISTED
        if persisted != (self.seq is not None and self.hash is not None):
            raise ValueError("a persisted write reports seq and hash; a failed one does not")
        if persisted == (self.error_class is not None):
            raise ValueError("a failed write reports an error class; a persisted one does not")
        return self

    @property
    def persisted(self) -> bool:
        return self.status is WriteStatus.PERSISTED

    @property
    def deferred(self) -> bool:
        """Queued for a bounded retry; its final status is still pending (P4-04)."""
        return self.status is WriteStatus.DEFERRED


class BlobWriteResult(ContractModel):
    """Whether a blob was stored; `sha256` names the redacted bytes actually stored (S8)."""

    status: WriteStatus
    sha256: Sha256Hex | None = None
    error_class: Token | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        persisted = self.status is WriteStatus.PERSISTED
        if persisted != (self.sha256 is not None) or persisted == (self.error_class is not None):
            raise ValueError("a stored blob reports its hash; a failed one an error class")
        return self


class EventSink(Protocol):
    """The one write path (03 §1 item 5; J-12), built by P2-03.

    - JSONL first (authoritative), then SQLite state and index; SQLite is rebuildable.
    - Synchronous and thread-safe; the kill thread calls it directly (03 §3.2).
    - Redacts every event and blob before writing, whoever writes it (13 §2 L20, L64).
    - Fills `ts`, `seq`, `prev_hash` and `hash`; never raises for a write failure: it returns
      FAILED, and the caller does not run the action (fail closed).
    """

    def write(self, draft: EventDraft) -> WriteResult: ...

    def put_blob(self, data: bytes, *, run_id: str | None = None) -> BlobWriteResult:
        """Redact, then store under the SHA-256 of the redacted bytes; written before the event
        that references it (brief B item 4; 04 §9). Never raises for a write failure. With
        `run_id`, the blob counts against that run's blob cap (L-J7; P4-04 M6): a blob that
        takes the run past it is refused, and the caller stops the run (fail closed)."""
        ...

    def head(self, scope: EventScope, run_id: str | None = None) -> TraceHead: ...

    def close_run(self, run_id: str, outcome: Outcome) -> WriteResult:
        """Write `trace.closed`, mark the head final in SQLite, refuse later writes (14 L184)."""
        ...


class TraceReader(Protocol):
    """Read side for other processes (`status`, `trace show`, the live page; 14 L79).

    Not one of L78's two interfaces; named here so P2-10 and P2-15 can code against a fake
    until P2-03 merges.
    """

    def list_runs(self) -> tuple[Run, ...]: ...

    def read_run(self, run_id: str) -> Run | None: ...

    def events_since(
        self, scope: EventScope, run_id: str | None, after_seq: int, limit: int
    ) -> tuple[Event, ...]: ...
