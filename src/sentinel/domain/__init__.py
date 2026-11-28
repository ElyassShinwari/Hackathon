# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""SENTINEL contracts (P2-02): domain models and interfaces shared by both halves of the team.

Types and interfaces only; behaviour stays with the task that owns it. Contract changes are
the lead's and are recorded on the board (11 rule 2; 14 L73).

Modules:
- `grammars`: every POL-11 grammar and ID format, full-match and ASCII (14 L135).
- `common`: base model, UTC timestamps, IDs (ULID), the permit request hash, constants
  (lifetime cap, POL-24 threshold and counted rules, STOP file), the GATE-02 surface walk.
- `actions`: ToolName, CodeAction and the per-state allowlist of code-started actions.
- `budget`: Reservation, BudgetGuard, RunCounters, ModelCallGate (per-attempt gate entry).
- `workitem`: WorkItem, Segment, Flag and their parts.
- `run`: Run, states, outcomes, reasons; kill and budget-stop records; StateStore; KillFlag
  and CancellationToken.
- `policy`: Decision and its ranking, PolicyDecision, GateRequest, Permit, PermitRegistry and
  the refuse-all registry.
- `evidence`: Evidence V1-V6, the V6 result contract, LedgerEntry and LedgerReader.
- `events`: Event, EventDraft, typed payloads, EventSink, TraceReader.
- `tools`: tool names, allowlists, strict input schemas, ToolResult, Tool and Workspace.
- `sandbox`: Sandbox, its typed requests and results, the three permit-exempt methods.
- `forge`: Forge, its requests and the PR record.
- `llm`: LlmClient and the ModelAdapter seam.
- `triage`: TriageResult (Phase 3 consumers; 15 L-F32), the L-F8 stop-facts record
  `TriageStopFacts` and the one `triage.summary` renderer `render_summary`.
- `registry`: the `[repos.<repo_id>]` entry.
- `seams`: cross-task signatures (`create_run`, `start_run`, `stop_request`, ...) and paths.
"""

from sentinel.domain.actions import CODE_ACTIONS_BY_STATE, CodeAction, ToolName
from sentinel.domain.budget import BudgetGuard, ModelCallGate, Reservation, RunCounters
from sentinel.domain.common import (
    LIFETIME_CAP_USD,
    POL24_COUNTED_RULES,
    POL24_THRESHOLD,
    STOP_FILE,
    Actor,
    ContractModel,
    Provenance,
    Requester,
    branch_name,
    new_ulid,
    public_surface,
    request_hash,
)
from sentinel.domain.events import Event, EventDraft, EventSink, EventType, TraceReader
from sentinel.domain.evidence import Evidence, LedgerEntry, LedgerReader, V6Result
from sentinel.domain.forge import Forge
from sentinel.domain.llm import LlmClient, ModelAdapter
from sentinel.domain.policy import (
    Decision,
    GateRequest,
    Permit,
    PermitRegistry,
    PolicyDecision,
    RefuseAllPermitRegistry,
    binding_for,
    is_code_derived_deny,
    pol24_counts,
)
from sentinel.domain.run import (
    CancellationToken,
    KillFlag,
    KillSwitchRecord,
    Outcome,
    Run,
    RunState,
    StateStore,
)
from sentinel.domain.sandbox import Sandbox, WorktreeHandle
from sentinel.domain.tools import PrepareRefused, RunContext, Tool, ToolResult, Workspace
from sentinel.domain.triage import TriageResult, TriageStopFacts, render_summary
from sentinel.domain.workitem import Flag, Segment, WorkItem

__all__ = [
    "CODE_ACTIONS_BY_STATE",
    "LIFETIME_CAP_USD",
    "POL24_COUNTED_RULES",
    "POL24_THRESHOLD",
    "STOP_FILE",
    "Actor",
    "BudgetGuard",
    "CodeAction",
    "ModelCallGate",
    "Reservation",
    "RunContext",
    "RunCounters",
    "ToolName",
    "binding_for",
    "is_code_derived_deny",
    "pol24_counts",
    "public_surface",
    "CancellationToken",
    "ContractModel",
    "Decision",
    "Event",
    "EventDraft",
    "EventSink",
    "EventType",
    "Evidence",
    "Flag",
    "Forge",
    "GateRequest",
    "KillFlag",
    "KillSwitchRecord",
    "LedgerEntry",
    "LedgerReader",
    "LlmClient",
    "ModelAdapter",
    "Outcome",
    "Permit",
    "PermitRegistry",
    "PolicyDecision",
    "Provenance",
    "RefuseAllPermitRegistry",
    "Requester",
    "Run",
    "RunState",
    "Sandbox",
    "Segment",
    "StateStore",
    "Tool",
    "ToolResult",
    "PrepareRefused",
    "TraceReader",
    "TriageResult",
    "TriageStopFacts",
    "V6Result",
    "WorkItem",
    "Workspace",
    "WorktreeHandle",
    "branch_name",
    "new_ulid",
    "render_summary",
    "request_hash",
]
