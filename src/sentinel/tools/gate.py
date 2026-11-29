# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The ToolGate: the one choke point for every action (03 §1 principle 1, §3.1; 04 §4.1; REG §3).

Every action takes this path in this order, whoever started it:

1. log `tool.requested` (or `llm.request`); not persisted -> refused, nothing else runs;
2. kill (POL-18) -> DENY, the run ends CANCELLED;
3. budget (POL-16); a model call first reserves its worst case -> BUDGET_EXHAUSTED;
4. state allowlist (POL-01) -> DENY (model calls skip it, 13 §2 L28);
5. policy rules (POL-02, 03, 04, 05, 11, 23 and the write-policy pack) -> DENY, ESCALATE, ERROR;
6. log `policy.decision` with every rule evaluated (L27); not persisted -> nothing runs;
7. kill re-check (flag, STOP file, persisted record, run token) -> DENY, the run ends CANCELLED;
8. execute with a gate-issued single-use permit bound to run, action and request hash (L18);
9. redact -> POL-03 filter on `git_history` output -> cap -> record taint facts -> log (L20).

A block at any step writes a `policy.decision` naming the stage and the rule (L63), and no later
step runs. The model sees only the deciding rule IDs and a fixed one-line reason; the full reason
goes to the audit (REG T-13). Several tool calls in one turn are all evaluated, logged and counted
in order; nothing after the first DENY or stop executes (L21; REG §7a O3). A call to a tool name
that does not exist takes the same path with an `UnknownTool` action: its POL-01 DENY, or the
kill or budget stop before it, is logged like any other block (14 L208 (6), L211).

A model's arguments that nest deeper than the trace's readers accept (F-25; `audit.depth`) are
not written: step 1 logs the request with a code-written marker in their place, so the run's
trace still verifies and replays. Every later step sees the model's own arguments, so the call
is decided and counted as before, and nothing of it ever runs.

A call that ends after the gate closed for its run (the run's token cancelled, or the kill flag
engaged) is logged with the L-I35 fate `cancelled` instead of its error class, by the kill
report's own rule: never a forge request (`in_doubt`), never an `unsafe` result, and a local
write or read that still ended `ok` keeps `ok` (RT-AUD-02). The run then ends CANCELLED.

The gate decides and reports; the orchestrator (P2-08) acts on `end_run`. The kill thread writes
CANCELLED (L58); P2-08's handler writes ERROR. The gate records the taint facts, writes
`taint.set`, then the POL-15 decision at the exposure (P3-12): the call stops, ESCALATED, and
nothing after it runs. Forge actions get POL-12 and the binding D14 re-check at step 5 (P3-12).
"""

from __future__ import annotations

import contextlib
import os
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Final, Generic, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from sentinel.audit.depth import MAX_DATA_FIELD_DEPTH, nests_within
from sentinel.domain.actions import PERMIT_ACTIONS, WRITE_ACTIONS, CodeAction, ToolName
from sentinel.domain.budget import (
    BudgetGuard,
    BudgetRefusal,
    ModelAdmission,
    ModelAttempt,
    Reservation,
)
from sentinel.domain.common import (
    POL24_THRESHOLD,
    Actor,
    ContractModel,
    Requester,
    is_ulid,
    request_hash,
    sha256_hex,
)
from sentinel.domain.events import (
    EventDraft,
    EventScope,
    EventSink,
    EventType,
    FlagRaisedData,
    LlmRequestData,
    TaintSetData,
    ToolRequestedData,
    ToolResultData,
    ToolStartedData,
)
from sentinel.domain.forge import CommitRequest, CommitResult, OpenPrRequest, PushRequest
from sentinel.domain.policy import (
    Decision,
    GateRequest,
    GateStage,
    Permit,
    PolicyDecision,
    RequestedAction,
    RuleOutcome,
    UnknownTool,
    binding_for,
    most_severe,
)
from sentinel.domain.run import (
    BudgetLimits,
    CancellationToken,
    KillFlag,
    Outcome,
    StateStore,
    Usage,
)
from sentinel.domain.sandbox import (
    CapturedStream,
    HealthReport,
    Sandbox,
    SandboxRunRequest,
    SandboxRunResult,
)
from sentinel.domain.tools import (
    PERMIT_TOOLS,
    TOOL_INPUTS,
    FactKind,
    PreparedWrite,
    PrepareRefused,
    ResultClass,
    RunContext,
    Tool,
    ToolFact,
    ToolResult,
    WorkspaceDiff,
    permit_request_for_tool,
)
from sentinel.domain.workitem import Flag, FlagCategory, FlagLocation, FlagLocationKind, FlagSource
from sentinel.killswitch.children import host_call_scope
from sentinel.killswitch.inflight import CallKind, InFlightRegistry, kind_of
from sentinel.killswitch.stop_request import RUN_STOP_DIR_NAME
from sentinel.policy import rules
from sentinel.policy.approval import RUN_OUTCOME as APPROVAL_RUN_OUTCOME
from sentinel.policy.engine import PolicyEngine, UncountableDenyError, WriteCheck, decide
from sentinel.policy.entropy import ENTROPY_FLAG_RULE
from sentinel.policy.forge_rules import FORGE_EFFECT_ACTIONS
from sentinel.policy.redactor import Redacted
from sentinel.policy.taint import AFTER_STEP_NOTE, pol15_taint
from sentinel.tools.permits import PermitIssuer

__all__ = [
    "DEFAULT_RESULT_MAX_CHARS",
    "TAINT_TOOLS",
    "CallStatus",
    "CodeActionOutcome",
    "GateUsageError",
    "ModelToolCall",
    "Redactor",
    "RunHooks",
    "ToolCallOutcome",
    "ToolGate",
    "TurnOutcome",
    "cap_text",
    "filter_git_history",
]

R = TypeVar("R")

#: The model-facing cap on one tool result, after redaction (13 §2 L20; 14 L128: well below the
#: tools' memory bounds). A proposal until the lead adds `tools.result_max_chars` (L25).
DEFAULT_RESULT_MAX_CHARS: Final = 24_000

#: Repository and sandbox tools: their results can set taint (04 §4.5 (c); REG TA). The work
#: item's own text never taints (`read_work_item`), and the write tools echo model input.
TAINT_TOOLS: Final = frozenset(
    {
        ToolName.REPO_LIST,
        ToolName.REPO_READ,
        ToolName.REPO_SEARCH,
        ToolName.GIT_HISTORY,
        ToolName.RUN_TESTS,
    }
)

_END_SEVERITY: Final = (
    Outcome.CANCELLED,
    Outcome.ERROR,
    Outcome.ESCALATED,
    Outcome.BUDGET_EXHAUSTED,
)
_DECISION_END: Final = {
    Decision.ESCALATE: Outcome.ESCALATED,
    Decision.ERROR: Outcome.ERROR,
    Decision.BUDGET_EXHAUSTED: Outcome.BUDGET_EXHAUSTED,
    # P4-01 call site 2 (16 L-I8): the approval flow is not built (P1), so a REQUIRE_APPROVAL
    # never runs the action and ends the run ESCALATED (`approval.APPROVAL_NOT_BUILT`).
    Decision.REQUIRE_APPROVAL: APPROVAL_RUN_OUTCOME,
}
#: P4-01 call site 1 (16 L-I30): POL-13 refuses a code-started action kind outside the closed
#: catalogue. That is a code defect, never the model's: the run ends ERROR, uncounted (L28).
_POL13: Final = "POL-13"
_WITHHELD_MARKER: Final = "[hunk withheld by SENTINEL: POL-03 path]"
#: The `ToolCallOutcome.action` and event-summary label of a call to a tool name that does not
#: exist. It holds a space, so it can never equal a tool or code action name (14 L211).
_UNKNOWN_TOOL_LABEL: Final = "unknown tool"
#: RT-AUD-02 (16 L-I35): the fixed text of a call the kill stopped in flight. The run ends
#: CANCELLED, so no tool output goes back to the model.
_CANCELLED_TEXT: Final = "Stopped: the run was cancelled while this call ran (L-I35)."
_CANCELLED_NOTE: Final = "stopped in flight: the gate closed for this run (L-I35)"
#: F-25: what `tool.requested` records in place of a model's arguments that nest deeper than
#: `MAX_DATA_FIELD_DEPTH`, the deepest whose event line `trace verify`, `replay` and the export
#: gate read (`audit.depth`). Constants only, never model text. The event's summary, which is
#: code-written too, says the same, so arguments that only look like the marker are told apart.
_DEEP_ARGUMENTS: Final[Mapping[str, Any]] = {
    "sentinel_marker": "arguments_not_recorded",
    "reason": "nested_too_deep",
    "max_depth": MAX_DATA_FIELD_DEPTH,
}
_DEEP_ARGUMENTS_SUMMARY: Final = (
    f": arguments not recorded (nested deeper than {MAX_DATA_FIELD_DEPTH} levels)"
)
#: No input schema takes arguments this deep, so the schema's own error is what the model gets.
#: This text is for a schema that would: a call whose arguments are not in the trace never runs.
_DEEP_ARGUMENTS_TEXT: Final = (
    f"Invalid arguments: nested deeper than {MAX_DATA_FIELD_DEPTH} levels."
)
_DEEP_ARGUMENTS_NOTE: Final = (
    "arguments nested too deeply to be recorded: returned as a recoverable error, not executed"
)


def _action_label(action: RequestedAction) -> str:
    return _UNKNOWN_TOOL_LABEL if isinstance(action, UnknownTool) else action.value


def _cancelled_in_flight(action: str, *, closed: bool, ok: bool) -> bool:
    """RT-AUD-02 (16 L-I35): whether a call that ended with the gate closed for its run is
    recorded `cancelled`. It is the kill report's own rule for a call that ends after the close
    (`inflight.fate_of`, with the same `kind_of`): a sandbox command always (its container is
    killed at kill step 4 and any result is discarded), any other call that did not end `ok`,
    and never a forge request, whose fate is `in_doubt` (D12; K05). A local write or a read that
    still ended `ok` is `completed_after_close` and keeps `ok`. With the gate open, nothing is
    `cancelled`: a normal failure keeps its own class."""
    if not closed:
        return False
    kind = kind_of(action)
    if kind is CallKind.FORGE:
        return False
    return kind is CallKind.SANDBOX or not ok


class GateUsageError(ValueError):
    """A caller passed the gate a request it cannot take (wrong entry point, a permit hash that
    does not match the typed request). Raised before anything runs; the caller's handler ends
    the run ERROR (13 §2 L58)."""


# --- Collaborator protocols (seams for P2-06c and P2-08) -----------------------------------------


class Redactor(Protocol):
    """P2-06c's `policy.redactor.Redactor` (L20, L57): linear time on capped input (T-07); the
    result carries the redacted text and the taint facts (REG TA), never a value."""

    def redact(self, text: str) -> Redacted: ...


class RunHooks(Protocol):
    """What the orchestrator (P2-08) provides for each run it hands to the gate."""

    def usage(self, run_id: str) -> Usage:
        """Steps, tool calls, wall time, tokens and USD so far (`RunCounters`)."""
        ...

    def limits(self, run_id: str) -> BudgetLimits: ...

    def cancellation_token(self, run_id: str) -> CancellationToken: ...

    def new_flag_id(self, run_id: str) -> str:
        """A fresh `F<n>` flag ID, unique in the run (09 §2)."""
        ...

    def count_security_deny(self, run_id: str) -> int:
        """Add one counted security DENY to the run (POL-24 counting; L28); returns the count.
        The ESCALATE at the third is P3-12's (POL-24-t)."""
        ...

    def record_tool_call(self, run_id: str) -> None:
        """Count one model tool call, at the moment its budget step admits it (04 POL-16; review
        R1-04), so the next call of the same turn already sees it."""
        ...


# --- Inputs and outcomes ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ModelToolCall:
    """One `tool_use` block of a model turn."""

    name: str
    arguments: Mapping[str, Any]
    tool_use_id: str | None = None


class _Kind(StrEnum):
    """Which POL-16 limits an action consumes."""

    TOOL = "tool"
    MODEL = "model"
    CODE = "code"


class CallStatus(StrEnum):
    EXECUTED = "executed"
    #: DENY: the loop continues; the model gets the rule IDs and the short reason.
    DENIED = "denied"
    #: ESCALATE, ERROR, BUDGET_EXHAUSTED, a kill or an audit failure: the run ends.
    STOPPED = "stopped"
    #: Evaluated and logged, but an earlier call of the turn was denied or stopped (L21).
    NOT_EXECUTED = "not_executed"
    #: The arguments broke the input schema, or the write could not be prepared: a recoverable
    #: or permanent error returned to the model, never counted (03 §5).
    REFUSED_INPUT = "refused_input"


@dataclass(frozen=True)
class ToolCallOutcome:
    tool_use_id: str | None
    action: str
    status: CallStatus
    #: Every decision logged for this call, in order (a post-execution DENY adds one).
    decisions: tuple[PolicyDecision, ...]
    #: What goes back to the model in the `tool_result`: redacted and capped.
    model_text: str
    is_error: bool
    end_run: Outcome | None = None
    #: The redacted, capped tool result when the tool ran.
    result: ToolResult | None = None
    #: Taint facts recorded for this call (`taint.set` written for each).
    taint_facts: tuple[ToolFact, ...] = ()
    #: Other tool facts for the orchestrator, for example `rehash_mismatch` (14 L160).
    facts: tuple[ToolFact, ...] = ()
    #: Flags the gate raised for this call (`flag.raised` written for each) that are not a
    #: counted DENY's: the run-level entropy flag (P4-01 call site 3; 16 L-I31). The
    #: orchestrator adds them to the run; their IDs are not counted-DENY flag IDs.
    flags: tuple[Flag, ...] = ()


@dataclass(frozen=True)
class TurnOutcome:
    """All calls of one model turn, in call order, for one user message (03 §3.1)."""

    calls: tuple[ToolCallOutcome, ...]
    end_run: Outcome | None
    end_reason: str = ""


@dataclass(frozen=True)
class CodeActionOutcome(Generic[R]):
    decisions: tuple[PolicyDecision, ...]
    executed: bool
    result: R | None
    end_run: Outcome | None = None
    end_reason: str = ""
    taint_facts: tuple[ToolFact, ...] = ()


@dataclass
class _Block:
    """A step that refused: the decision (if one could be built) and how the run must end."""

    decision: PolicyDecision | None
    status: CallStatus
    end_run: Outcome | None
    model_text: str
    decisions: list[PolicyDecision] = field(default_factory=list)


@dataclass
class _Step5:
    """What gate step 5 found for a model tool call."""

    outcomes: list[RuleOutcome]
    note: str = ""
    args: ContractModel | None = None
    prepared: PreparedWrite | None = None
    binding: Any = None
    #: Set when nothing may run although no rule refused: a schema error or a refused prepare.
    refused_input: str | None = None
    refused_class: ResultClass = ResultClass.RECOVERABLE_ERROR
    #: The checked write, recorded with the write policy once the write has landed.
    write_check: WriteCheck | None = None


# --- Pure helpers -------------------------------------------------------------------------------


def cap_text(text: str, limit: int) -> tuple[str, bool]:
    """Keep head and tail, mark the cut, cut at line breaks where one is near (L20, L128)."""
    if len(text) <= limit:
        return text, False
    head_len = limit * 2 // 3
    tail_len = limit - head_len
    head = text[:head_len]
    cut = head.rfind("\n")
    if cut > head_len // 2:
        head = head[: cut + 1]
    tail = text[-tail_len:]
    cut = tail.find("\n")
    if 0 <= cut < tail_len // 2:
        tail = tail[cut + 1 :]
    omitted = len(text) - len(head) - len(tail)
    return f"{head}\n[... {omitted} characters truncated by SENTINEL ...]\n{tail}", True


def _strip_git_prefix(token: str) -> str:
    token = token.strip('"')
    if token.startswith(("a/", "b/")):
        token = token[2:]
    return token


def _line_names_secret(line: str) -> bool:
    """The conservative token check, kept for a header whose paths cannot be parsed."""
    return any(rules.is_secret_path(_strip_git_prefix(tok)) for tok in line.split())


_HEADER_PREFIXES: Final = ("diff --git ", "diff --cc ", "diff --combined ")
_PATH_LINE_PREFIXES: Final = (
    "--- ",
    "+++ ",
    "rename from ",
    "rename to ",
    "copy from ",
    "copy to ",
)
_C_ESCAPES: Final = {"a": 7, "b": 8, "f": 12, "n": 10, "r": 13, "t": 9, "v": 11, '"': 34, "\\": 92}


def _c_unquote(text: str) -> tuple[str, str] | None:
    """Git's C-quoted path at the start of `text` (`"..."` with backslash escapes): the path and
    the rest after the closing quote, or None when it is not well formed."""
    if not text.startswith('"'):
        return None
    out = bytearray()
    i = 1
    while i < len(text):
        ch = text[i]
        if ch == '"':
            return out.decode("utf-8", "surrogateescape"), text[i + 1 :]
        if ch == "\\" and i + 1 < len(text):
            nxt = text[i + 1]
            if nxt in _C_ESCAPES:
                out.append(_C_ESCAPES[nxt])
                i += 2
                continue
            digits = text[i + 1 : i + 4]
            if len(digits) == 3 and all(c in "01234567" for c in digits):
                out.append(int(digits, 8) & 0xFF)
                i += 4
                continue
            return None
        out += ch.encode("utf-8", "surrogateescape")
        i += 1
    return None


def _one_path(rest: str) -> str:
    """A path that runs to the end of the line, C-quoted or plain, without its `a/` or `b/`."""
    rest = rest.rstrip("\r\n")
    quoted = _c_unquote(rest)
    path = quoted[0] if quoted is not None else rest.rstrip("\t")
    return path[2:] if path.startswith(("a/", "b/")) else path


def _header_paths(line: str) -> list[str] | None:
    """The paths a section header names (P3-12r M7, git's quoting instead of whitespace
    splitting): `diff --git a/X b/Y` and `diff --cc X`. None when the plain form is ambiguous
    (a rename with spaces in a name): the caller then falls back to the token check."""
    if line.startswith(("diff --cc ", "diff --combined ")):
        return [_one_path(line.split(" ", 2)[2])]
    rest = line[len("diff --git ") :].rstrip("\r\n")
    first = _c_unquote(rest)
    if first is not None:
        a_path, after = first
        second = after[1:] if after.startswith(" ") else None
        if second is None:
            return None
        return [_one_path(a_path), _one_path(second)]
    if rest.startswith("a/") and len(rest) % 2 == 1:
        half = (len(rest) - 1) // 2
        a_part, b_part = rest[:half], rest[half + 1 :]
        if rest[half] == " " and b_part.startswith("b/") and a_part[2:] == b_part[2:]:
            return [a_part[2:]]
    return None


def _section_is_secret(line: str) -> bool:
    paths = _header_paths(line)
    if paths is None:
        return _line_names_secret(line)  # ambiguous: the conservative check (fail closed)
    return any(rules.is_secret_path(p) for p in paths if p != "/dev/null")


def _lf_lines(text: str) -> list[str]:
    """Lines as git writes them: split on "\n" only, each keeping its "\n" (RT-ACT-60).
    `str.splitlines` also splits on "\r", U+2028, U+2029, U+0085 and other separators, so a
    separator inside repository text could forge a header line and a false taint (D14 (c))."""
    parts = text.split("\n")
    lines = [part + "\n" for part in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    return lines


def filter_git_history(text: str) -> tuple[str, int]:
    """The gate's copy of the POL-03 filter on `git_history` output (13 §2 L20; T-20): every
    diff section that names a POL-03 path on either side is replaced by a marker. Returns the
    filtered text and the number of sections withheld (each one is a `hunk_withheld` fact).

    Path lines (`---`, `+++`, rename and copy lines) count only in a section's header, between
    its `diff` line and its first `@@` hunk line; inside a hunk, `--- comment` is content, never
    a path (P3-12r M7: no taint without an actual exposure, INC-004)."""
    out: list[str] = []
    withheld = 0
    secret_section = False
    in_header = False
    for line in _lf_lines(text):
        if line.startswith(_HEADER_PREFIXES):
            secret_section = _section_is_secret(line)
            in_header = True
            if secret_section:
                withheld += 1
                out.append(_WITHHELD_MARKER + "\n")
            else:
                out.append(line)
            continue
        if secret_section:
            continue
        if in_header and line.startswith("@@"):
            in_header = False
        elif in_header and line.startswith(_PATH_LINE_PREFIXES):
            prefix = next(p for p in _PATH_LINE_PREFIXES if line.startswith(p))
            path = _one_path(line[len(prefix) :])
            if path != "/dev/null" and rules.is_secret_path(path):
                secret_section = True
                withheld += 1
                out.append(_WITHHELD_MARKER + "\n")
                continue
        out.append(line)
    return "".join(out), withheld


def _validation_summary(error: ValidationError) -> str:
    """Field and message only, never the input value."""
    parts = []
    for item in error.errors()[:5]:
        location = ".".join(str(part) for part in item.get("loc", ())) or "arguments"
        parts.append(f"{location}: {item.get('msg', 'invalid')}")
    return "; ".join(parts)[:300]


def _model_text_for(decision: PolicyDecision) -> str:
    ids = ", ".join(sorted(decision.deciding_rule_ids))
    if decision.decision is Decision.DENY:
        return f"DENIED by {ids}: {decision.short_reason}"
    return f"Stopped by {ids}: {decision.short_reason}"


def _worse(current: Outcome | None, new: Outcome | None) -> Outcome | None:
    if new is None:
        return current
    if current is None:
        return new
    return min(current, new, key=_END_SEVERITY.index)


# --- The gate ---------------------------------------------------------------------------------


class ToolGate:
    """The ToolGate and the policy engine's caller. Every collaborator is a required argument;
    there is no default registry, redactor or write policy (14 L157; CL: no bypass)."""

    def __init__(
        self,
        *,
        events: EventSink,
        permits: PermitIssuer,
        kill_flag: KillFlag,
        state_store: StateStore,
        stop_file: Path,
        budget: BudgetGuard,
        run_hooks: RunHooks,
        sandbox: Sandbox,
        tools: Mapping[ToolName, Tool],
        engine: PolicyEngine,
        redactor: Redactor,
        result_max_chars: int = DEFAULT_RESULT_MAX_CHARS,
        host_stop_file: Path | None = None,
        kill_thread_alive: Callable[[], bool] | None = None,
        recheck_seam: Callable[[GateRequest], object] | None = None,
        inflight: InFlightRegistry | None = None,
    ) -> None:
        """P4-02 (16 L-I1: three changes only):
        - steps 2 and 7 also read the run's own kill scope, its per-run kill request (L-I12),
          and the host-level STOP file of `stop --all-instances` when given (L-I28);
        - `kill_thread_alive` (L-I14): when it answers False, or cannot answer, every action is
          denied at step 2 (and 7) with POL-18 and the run ends ERROR with that reason; the
          gate never restarts the thread. Production passes `KillSwitch.is_alive`;
        - `recheck_seam`: the K13 fault seam between steps 6 and 7, called with the request
          right before the kill re-check. Test-only: production passes None (the P4-05 seam
          rule: constructor-injected, no global, no configuration key).
        - `inflight` (the lead's fourth change under L-I1, P4-02r M4): the kill switch's
          in-flight call registry; each call is registered when its execution starts and
          unregistered when it ends, so the kill report gives each pending call a fate
          (L-I35). Production passes `KillSwitch.inflight`.
        """
        required = {
            "events": events,
            "permits": permits,
            "kill_flag": kill_flag,
            "state_store": state_store,
            "stop_file": stop_file,
            "budget": budget,
            "run_hooks": run_hooks,
            "sandbox": sandbox,
            "engine": engine,
            "redactor": redactor,
        }
        missing = sorted(name for name, value in required.items() if value is None)
        if missing:
            raise ValueError(f"the gate needs every collaborator: missing {', '.join(missing)}")
        if not isinstance(permits, PermitIssuer):
            raise ValueError("permits must be the gate's PermitIssuer")
        if set(tools) != set(ToolName):
            missing_tools = sorted(t.value for t in set(ToolName) - set(tools))
            raise ValueError(f"every model tool must be registered: missing {missing_tools}")
        for name, tool in tools.items():
            if getattr(tool, "name", None) != name:
                raise ValueError(f"tool registered as {name} reports another name")
        if result_max_chars < 1000:
            raise ValueError("result_max_chars is at least 1000")
        self._events = events
        self._permits = permits
        self._kill_flag = kill_flag
        self._state = state_store
        self._stop_file = Path(stop_file)
        self._host_stop_file = Path(host_stop_file) if host_stop_file is not None else None
        self._run_stop_dir = self._stop_file.parent / RUN_STOP_DIR_NAME
        self._kill_thread_alive = kill_thread_alive
        self._recheck_seam = recheck_seam
        self._inflight = inflight
        self._budget = budget
        self._hooks = run_hooks
        self._sandbox = sandbox
        self._tools = dict(tools)
        self._engine = engine
        self._redactor = redactor
        self._result_max_chars = result_max_chars
        self._lock = threading.Lock()
        #: Per run: test files this run's `write_new_test` created, with their last content
        #: (REG Q7: it may overwrite only those).
        self._created: dict[str, dict[str, str]] = {}
        #: Per run: commit ID -> tree ID of the commits made through this gate (P3-12r H1).
        self._commits: dict[str, dict[str, str]] = {}
        #: Per run: paths whose tree read was cut at the redactor's cap (P3-12r N3).
        self._cut_reads: dict[str, set[str]] = {}
        #: Runs that already got the gate's run-level entropy flag (one per run, L-I31).
        self._entropy_flagged: set[str] = set()

    # --- events -----------------------------------------------------------------------------

    def _write(
        self,
        run_id: str,
        state: Any,
        etype: EventType,
        actor: Actor,
        summary: str,
        data: Mapping[str, Any],
    ) -> bool:
        try:
            draft = EventDraft(
                scope=EventScope.RUN,
                run_id=run_id,
                type=etype,
                state=state,
                actor=actor,
                summary=summary[:300],
                data=dict(data),
            )
            result = self._events.write(draft)
        except Exception:  # an unbuildable or unwritable event is a failed write (fail closed)
            return False
        return bool(getattr(result, "persisted", False))

    def _log_request(self, request: GateRequest, *, deep_arguments: bool = False) -> bool:
        """Step 1. `deep_arguments` (a model call only; F-25): the arguments nest deeper than
        the trace's readers accept, so the marker is written in their place and the summary
        says so. The request is still logged, and the caller never runs such a call."""
        actor = Actor.AGENT if request.requester is Requester.MODEL else Actor.SYSTEM
        data = ToolRequestedData(
            requester=request.requester,
            action=request.action,
            arguments=dict(_DEEP_ARGUMENTS) if deep_arguments else request.arguments,
            tool_use_id=request.tool_use_id,
        )
        summary = f"{request.requester.value} requested {_action_label(request.action)}"
        return self._write(
            request.run_id,
            request.state,
            EventType.TOOL_REQUESTED,
            actor,
            summary + (_DEEP_ARGUMENTS_SUMMARY if deep_arguments else ""),
            data.model_dump(mode="json"),
        )

    def _log_decision(self, decision: PolicyDecision) -> bool:
        """Step 6: write `policy.decision`; for a counted DENY also count it and write
        `flag.raised` (L27, L28). False when anything could not be persisted."""
        ids = ", ".join(sorted(decision.deciding_rule_ids))
        persisted = self._write(
            decision.run_id,
            decision.state,
            EventType.POLICY_DECISION,
            Actor.POLICY,
            f"{decision.decision.value} {_action_label(decision.action)} at "
            f"{decision.stage.value}: {ids}",
            decision.model_dump(mode="json"),
        )
        if not persisted:
            return False
        if decision.counted:
            try:
                count = self._hooks.count_security_deny(decision.run_id)
                counted_rule = sorted(decision.deciding_rule_ids)[0]
                flag = Flag(
                    id=self._hooks.new_flag_id(decision.run_id),
                    category=FlagCategory.SECURITY_DENY,
                    location=FlagLocation(kind=FlagLocationKind.RULE, ref=counted_rule),
                    source=FlagSource.SECURITY_DENY,
                )
            except Exception:
                return False
            if not self._write(
                decision.run_id,
                decision.state,
                EventType.FLAG_RAISED,
                Actor.POLICY,
                f"counted security DENY {count} ({counted_rule})",
                FlagRaisedData(flag=flag, rule_id=counted_rule).model_dump(mode="json"),
            ):
                return False
            if count == POL24_THRESHOLD:
                return self._log_pol24(decision, count, counted_rule)
        return True

    def _log_pol24(self, deny: PolicyDecision, count: int, counted_rule: str) -> bool:
        """P3-12r M6: the counted DENY that reaches the threshold gets its own `policy.decision`,
        ESCALATE POL-24 naming the triggering rule (04 POL-24; L27, L62, L63). It only records
        the decision: the run's end stays P2-08's (`_d14_check`, 14 L214 (1)), and nothing is
        counted twice (an ESCALATE never counts)."""
        outcome = rules.rule_outcome(
            "POL-24",
            Decision.ESCALATE,
            f"D14 (b): counted security DENY {count} of {POL24_THRESHOLD}, at {counted_rule}",
        )
        escalate = PolicyDecision(
            decision=Decision.ESCALATE,
            stage=deny.stage,
            run_id=deny.run_id,
            state=deny.state,
            requester=deny.requester,
            action=deny.action,
            model_supplied=deny.model_supplied,
            rules=(outcome,),
            full_reason=f"stage {deny.stage.value} | POL-24 ESCALATE: {outcome.detail}",
            short_reason=rules.SHORT_REASONS["POL-24"],
            counted=False,
            code_derived_deny=False,
        )
        return self._write(
            escalate.run_id,
            escalate.state,
            EventType.POLICY_DECISION,
            Actor.POLICY,
            f"ESCALATE {_action_label(escalate.action)} at {escalate.stage.value}: POL-24",
            escalate.model_dump(mode="json"),
        )

    def _log_result(
        self,
        run_id: str,
        state: Any,
        action: str,
        tool_use_id: str | None,
        result_class: str,
        summary: str,
        duration_ms: int,
        *,
        truncated: bool = False,
        output_blob: str | None = None,
    ) -> bool:
        etype = (
            EventType.TOOL_FINISHED
            if result_class == ResultClass.OK.value
            else EventType.TOOL_FAILED
        )
        data = ToolResultData(
            action=action,
            tool_use_id=tool_use_id,
            result_class=result_class,
            summary=summary[:500],
            duration_ms=max(0, duration_ms),
            truncated=truncated,
            output_blob=output_blob,
        )
        return self._write(
            run_id,
            state,
            etype,
            Actor.SYSTEM,
            f"{action} {result_class}",
            data.model_dump(mode="json"),
        )

    # --- steps 2, 3 and 7 -------------------------------------------------------------------------

    def _begin_call(self, run_id: str, action: str) -> int | None:
        """Register an execution that starts now (M4); in memory, no I/O."""
        return None if self._inflight is None else self._inflight.begin(run_id, action)

    def _end_call(self, call_id: int | None, *, ok: bool) -> None:
        if call_id is not None and self._inflight is not None:
            self._inflight.end(call_id, ok=ok)

    def _host_scope(self, run_id: str) -> contextlib.AbstractContextManager[object]:
        """The scope of the host processes this action starts (P4-10a; K15): a kill kills them
        at its step 4, and once the flag or the run's token is set no new one starts. In
        memory only; it changes nothing in the gate's order (it wraps the execute itself)."""

        try:
            token = self._hooks.cancellation_token(run_id)
        except Exception:
            token = None  # `stopped` then refuses every process of this action (fail closed)

        def stopped() -> bool:
            if self._kill_flag.is_engaged():
                return True
            return token is None or token.is_cancelled()

        # With the run's token, its cancel (kill step 1) kills the action's processes at once.
        return host_call_scope(run_id, stopped, token)

    def _closed_for(self, run_id: str, token: CancellationToken | None = None) -> bool:
        """RT-AUD-02 (16 L-I35): True when the gate is closed for this run as its call ends: the
        in-memory kill flag is engaged (a global kill) or the run's token is cancelled (a run
        kill, a global kill's step 1, or the run's task cancelled). In memory, no I/O. The
        callers read it before the call leaves the in-flight registry, where the kill report
        reads the call's fate. A signal that cannot be read claims nothing: the result then
        keeps its own class. It only labels the record; it never lets anything run."""
        try:
            if self._kill_flag.is_engaged() is True:
                return True
        except Exception:
            pass
        try:
            if token is None:
                token = self._hooks.cancellation_token(run_id)
            return token.is_cancelled() is True
        except Exception:
            return False

    def _liveness_reason(self) -> str | None:
        """L-I14: a dead kill thread denies every action; None while it is alive (or when this
        gate was built without a liveness check)."""
        if self._kill_thread_alive is None:
            return None
        try:
            alive = self._kill_thread_alive() is True
        except Exception:
            alive = False
        return None if alive else "kill thread not alive: fail closed (L-I14)"

    @staticmethod
    def _present(path: Path) -> bool | None:
        """True if the entry exists, False if certainly absent, None if not checkable."""
        try:
            os.lstat(path)
        except FileNotFoundError:
            return False
        except OSError:
            return None
        return True

    def _kill_reason(self, run_id: str) -> str | None:
        """POL-18 (04 §4.1 steps 2 and 7): the in-memory flag, the run's token, the STOP file, the
        host-level STOP file, the run's per-run kill request and the persisted kill record.
        Anything that cannot be read counts as engaged."""
        if self._kill_flag.is_engaged():
            return "kill flag engaged"
        try:
            if self._hooks.cancellation_token(run_id).is_cancelled():
                return "run cancelled"
        except Exception:
            return "cancellation token unavailable"
        present = self._present(self._stop_file)
        if present is not False:
            return "STOP file present" if present else "STOP file not checkable"
        if self._host_stop_file is not None:
            present = self._present(self._host_stop_file)
            if present is not False:
                return (
                    "host-level STOP file present" if present else "host-level STOP file not checkable"
                )
        if not is_ulid(run_id):
            return "per-run kill request not checkable"
        present = self._present(self._run_stop_dir / run_id)
        if present is not False:
            return "per-run kill requested" if present else "per-run kill request not checkable"
        try:
            record = self._state.read_kill_switch()
        except Exception:
            return "kill record unreadable"
        if record is not None and record.engaged:
            return "persisted kill engaged"
        return None

    def _budget_refusal(self, run_id: str, *, kind: _Kind) -> str | None:
        """POL-16 (04 POL-16) before the model call's own reservation. Every action checks the
        persisted global budget stop (L46) and the run's wall time; each kind also checks the
        limits it consumes: a model call its steps and tokens (the reservation checks USD), a
        tool call its tool-call count. Code-started actions spend no tokens, steps or tool
        calls, so a model loop at its limit can still verify and propose. Unreadable -> refused."""
        try:
            stop = self._state.read_budget_stop()
        except Exception:
            return "budget stop unreadable"
        if stop is not None and stop.engaged:
            return f"global budget stop engaged ({stop.cause.value})"
        try:
            usage = self._hooks.usage(run_id)
            limits = self._hooks.limits(run_id)
        except Exception:
            return "run budget unreadable"
        if usage.wall_seconds >= limits.max_wall_seconds:
            return "wall-time limit reached"
        if kind is _Kind.TOOL and usage.tool_calls >= limits.max_tool_calls:
            return "tool-call limit reached"
        if kind is _Kind.MODEL:
            if usage.steps >= limits.max_steps:
                return "step limit reached"
            if usage.input_tokens + usage.output_tokens >= limits.max_tokens:
                return "token limit reached"
            if usage.usd_settled + usage.usd_reserved >= limits.max_usd:
                return "USD limit reached"
        return None

    def _health(self, run_id: str) -> tuple[HealthReport | None, str | None]:
        try:
            report = self._sandbox.health_check(run_id)
        except Exception as exc:
            return None, f"health check failed: {type(exc).__name__}"
        if not isinstance(report, HealthReport):
            return None, "health check returned no report"
        return report, None

    # --- blocks ------------------------------------------------------------------------------

    def _block(
        self,
        request: GateRequest,
        stage: GateStage,
        outcomes: Sequence[RuleOutcome],
        end_run: Outcome | None,
        note: str = "",
    ) -> _Block:
        """Build, log and count a refusing decision (L63)."""
        try:
            decision = decide(request, stage, outcomes, note)
        except UncountableDenyError:
            return _Block(
                None,
                CallStatus.STOPPED,
                Outcome.ERROR,
                "Stopped: internal gate error (decision not countable).",
            )
        if not self._log_decision(decision):
            return self._audit_failure(request, GateStage.DECISION_LOG, "policy.decision")
        if decision.code_derived_deny:
            end_run = Outcome.ERROR  # L28: a DENY of code-derived arguments is a bug
        end = _worse(end_run, _DECISION_END.get(decision.decision))
        # A DENY lets the loop continue; anything that ends the run is a stop.
        status = CallStatus.DENIED if end is None else CallStatus.STOPPED
        return _Block(decision, status, end, _model_text_for(decision), [decision])

    def _audit_failure(self, request: GateRequest, stage: GateStage, what: str) -> _Block:
        """Steps 1 and 6 fail closed (03 §3.1; K14): nothing runs and the run ends ERROR. The
        decision names POL-18 because the gate stays closed; it is never counted."""
        outcome = rules.rule_outcome(
            "POL-18", Decision.DENY, f"{what} not persisted: fail closed (03 §1 principle 7; K14)"
        )
        decision = decide(request, stage, [outcome])
        self._log_decision(decision)  # best effort: the trail is failing
        return _Block(
            decision,
            CallStatus.STOPPED,
            Outcome.ERROR,
            "Not executed: the audit trail is unavailable.",
            [decision],
        )

    def _kill_block(self, request: GateRequest, stage: GateStage) -> _Block | None:
        """POL-18 at step 2 or 7: a dead kill thread ends the run ERROR (L-I14); an engaged
        kill of either scope ends it CANCELLED."""
        dead = self._liveness_reason()
        if dead is not None:
            return self._block(request, stage, [rules.pol18_kill(dead)], Outcome.ERROR)
        kill = self._kill_reason(request.run_id)
        if kill is not None:
            return self._block(request, stage, [rules.pol18_kill(kill)], Outcome.CANCELLED)
        return None

    def _steps_2_to_4(
        self, request: GateRequest, *, kind: _Kind, allowlist: bool
    ) -> tuple[_Block | None, list[RuleOutcome]]:
        block = self._kill_block(request, GateStage.KILL)
        if block is not None:
            return block, []
        done = [rules.pol18_kill(None)]
        refusal = self._budget_refusal(request.run_id, kind=kind)
        if refusal is not None:
            return self._block(
                request,
                GateStage.BUDGET,
                [*done, rules.pol16_budget(refusal)],
                Outcome.BUDGET_EXHAUSTED,
            ), []
        if kind is _Kind.TOOL:
            # POL-16 counts each tool call when it is admitted, not after its turn (R1-04).
            try:
                self._hooks.record_tool_call(request.run_id)
            except Exception:
                return self._block(
                    request,
                    GateStage.BUDGET,
                    [*done, rules.pol16_budget("tool-call count not recordable")],
                    Outcome.BUDGET_EXHAUSTED,
                ), []
        done.append(rules.pol16_budget(None))
        if allowlist:
            pol01 = rules.pol01_allowlist(request.state, request.requester, request.action)
            done.append(pol01)
            if pol01.outcome is not Decision.ALLOW:
                return self._block(request, GateStage.ALLOWLIST, done, None), []
        return None, done

    def _kill_recheck(self, request: GateRequest) -> _Block | None:
        if self._recheck_seam is not None:  # K13, tests only: between steps 6 and 7
            self._recheck_seam(request)
        return self._kill_block(request, GateStage.KILL_RECHECK)

    def _taint_block(self, request: GateRequest, taint: Sequence[ToolFact]) -> _Block | None:
        """P3-12, the after-step call: with a taint fact recorded, ESCALATE POL-15 at the
        exposure, as a `policy.decision` naming the after-step (03 §4 (c); 09 §3; L63). Whoever
        started the action (L-E9). None when this result set no taint."""
        if not taint:
            return None
        outcome = pol15_taint(request.action, taint)  # type: ignore[arg-type]
        return self._block(request, GateStage.AFTER_STEP, [outcome], None, AFTER_STEP_NOTE)

    # --- model tool calls --------------------------------------------------------------------

    def run_model_turn(self, ctx: RunContext, calls: Sequence[ModelToolCall]) -> TurnOutcome:
        """All tool calls of one model turn, in order (L21; REG §7a O3)."""
        outcomes: list[ToolCallOutcome] = []
        end: Outcome | None = None
        reasons: list[str] = []
        stop_executing = False
        for call in calls:
            # Every call is evaluated and logged, even after a stop (L21); a failing trail makes
            # each later call fail closed at its own step 1.
            outcome = self._model_call(ctx, call, may_execute=not stop_executing)
            outcomes.append(outcome)
            if outcome.status in (CallStatus.DENIED, CallStatus.STOPPED) or outcome.end_run:
                stop_executing = True
            if outcome.end_run is not None:
                end = _worse(end, outcome.end_run)
                ids = sorted({r for d in outcome.decisions for r in d.deciding_rule_ids})
                reasons.append(f"{outcome.action}: {outcome.end_run.value} ({', '.join(ids)})")
        return TurnOutcome(calls=tuple(outcomes), end_run=end, end_reason="; ".join(reasons))

    def _unlogged(self, call: ModelToolCall, text: str, label: str) -> ToolCallOutcome:
        return ToolCallOutcome(
            tool_use_id=call.tool_use_id,
            action=label,
            status=CallStatus.STOPPED,
            decisions=(),
            model_text=text,
            is_error=True,
            end_run=Outcome.ERROR,
        )

    def _redact_text(self, text: str) -> str:
        return self._redactor.redact(text).text

    def _requested_action(self, call: ModelToolCall) -> ToolName | UnknownTool:
        """The call's tool, or an `UnknownTool` when the name is not a tool (14 L208 (6), L211).

        An unknown name is a POL-01 DENY for "a tool not offered", counted exactly as D14b lists
        it, and the loop continues. It takes the same steps as any call, so its `tool.requested`
        and `policy.decision` are written, and a kill or budget stop before step 4 is logged
        with its own stage and rule, uncounted (L63). Only the name's safe form is logged
        (`UnknownTool.of`); no real tool name is ever put in its place (CL rule 3). Raises when
        the redactor fails, and the caller fails closed."""
        try:
            return ToolName(call.name)
        except ValueError:
            return UnknownTool.of(call.name, redact=self._redact_text)

    def _model_call(
        self, ctx: RunContext, call: ModelToolCall, *, may_execute: bool
    ) -> ToolCallOutcome:
        if not isinstance(call.name, str):
            return self._unlogged(call, "Not executed: malformed call.", _UNKNOWN_TOOL_LABEL)
        try:
            action = self._requested_action(call)
        except Exception:
            # The name cannot be made safe to log: nothing is logged and the run stops.
            text = "Not executed: the call could not be logged safely."
            return self._unlogged(call, text, _UNKNOWN_TOOL_LABEL)
        label = _action_label(action)
        try:
            arguments = dict(call.arguments)
            request = GateRequest(
                run_id=ctx.run_id,
                state=ctx.state,
                requester=Requester.MODEL,
                action=action,
                arguments=arguments,
                model_supplied=frozenset(arguments),
                tool_use_id=call.tool_use_id,
            )
        except (ValueError, TypeError, ValidationError):
            # A call the contract cannot represent (arguments that are not a JSON object): it
            # cannot be logged as a request, so the run stops (fail closed).
            return self._unlogged(call, "Not executed: malformed call.", label)

        def blocked(block: _Block) -> ToolCallOutcome:
            return ToolCallOutcome(
                tool_use_id=call.tool_use_id,
                action=label,
                status=block.status,
                decisions=tuple(block.decisions),
                model_text=block.model_text,
                is_error=True,
                end_run=block.end_run,
            )

        # F-25: arguments nested deeper than the trace's readers accept are logged as a marker.
        # `request` keeps the model's own arguments: the rules and the schema decide on them,
        # as before, and step 5 never lets such a call run.
        deep = not nests_within(request.arguments, MAX_DATA_FIELD_DEPTH)
        # Step 1.
        if not self._log_request(request, deep_arguments=deep):
            return blocked(self._audit_failure(request, GateStage.REQUEST_LOG, "tool.requested"))
        # Steps 2-4. A tool that does not exist ends here: POL-01 never offers it.
        block, outcomes = self._steps_2_to_4(request, kind=_Kind.TOOL, allowlist=True)
        if block is not None:
            return blocked(block)
        if not isinstance(action, ToolName):  # unreachable unless POL-01 is broken: fail closed
            text = "Stopped: internal gate error (unknown tool passed POL-01)."
            return blocked(_Block(None, CallStatus.STOPPED, Outcome.ERROR, text))
        tool_name = action
        # Step 5.
        step5 = self._step5_model(ctx, tool_name, request, outcomes, deep=deep)
        try:
            decision = decide(request, GateStage.POLICY, step5.outcomes, step5.note)
        except UncountableDenyError:
            return blocked(
                _Block(
                    None,
                    CallStatus.STOPPED,
                    Outcome.ERROR,
                    "Stopped: internal gate error (decision not countable).",
                )
            )
        # Step 6.
        if not self._log_decision(decision):
            return blocked(self._audit_failure(request, GateStage.DECISION_LOG, "policy.decision"))
        decisions = [decision]
        if decision.decision is not Decision.ALLOW:
            end = _DECISION_END.get(decision.decision)
            status = CallStatus.DENIED if decision.decision is Decision.DENY else CallStatus.STOPPED
            return ToolCallOutcome(
                call.tool_use_id,
                tool_name.value,
                status,
                tuple(decisions),
                _model_text_for(decision),
                True,
                end,
            )
        if not may_execute:
            self._log_result(
                ctx.run_id,
                ctx.state,
                tool_name.value,
                call.tool_use_id,
                "not_executed",
                "an earlier call of this turn was denied or stopped (L21)",
                0,
            )
            return ToolCallOutcome(
                call.tool_use_id,
                tool_name.value,
                CallStatus.NOT_EXECUTED,
                tuple(decisions),
                "Not executed: an earlier tool call in this turn was denied or stopped.",
                True,
            )
        # Step 7.
        recheck = self._kill_recheck(request)
        if recheck is not None:
            return blocked(
                _Block(
                    recheck.decision,
                    recheck.status,
                    recheck.end_run,
                    recheck.model_text,
                    decisions + recheck.decisions,
                )
            )
        if step5.refused_input is not None:
            text = self._safe_text(step5.refused_input)
            self._log_result(
                ctx.run_id,
                ctx.state,
                tool_name.value,
                call.tool_use_id,
                step5.refused_class.value,
                text,
                0,
            )
            return ToolCallOutcome(
                call.tool_use_id,
                tool_name.value,
                CallStatus.REFUSED_INPUT,
                tuple(decisions),
                text,
                True,
            )
        # Steps 8 and 9.
        return self._execute_tool(ctx, request, call, step5, decisions)

    def _step5_model(
        self,
        ctx: RunContext,
        tool_name: ToolName,
        request: GateRequest,
        done: list[RuleOutcome],
        *,
        deep: bool,
    ) -> _Step5:
        arguments = request.arguments
        outcomes = list(done)
        outcomes += self._engine.argument_rules(ctx, tool_name, arguments)
        step = _Step5(outcomes=outcomes)
        # Schema: the state's strict input model (L55). A schema error is the tool's own error,
        # fed back to the model and never counted (03 §5); nothing runs without valid input.
        model_cls = TOOL_INPUTS.get((ctx.state, tool_name))
        if model_cls is None:
            outcomes.append(rules.rule_outcome("POL-01", Decision.ERROR, "no input schema"))
            return step
        try:
            step.args = model_cls.model_validate(arguments)
        except ValidationError as exc:
            step.refused_input = f"Invalid arguments: {_validation_summary(exc)}"
            step.note = "input schema invalid: returned as a recoverable error, not executed"
        if deep and step.args is not None:
            # F-25: the trace holds a marker, not these arguments, and what is not logged is
            # not executed. No input schema accepts nesting this deep, so this is unreachable
            # today; it stays true if a schema ever does.
            step.args = None
            step.refused_input = _DEEP_ARGUMENTS_TEXT
            step.note = _DEEP_ARGUMENTS_NOTE
        # The sandbox state (POL-23): Docker ready for run_tests; no live or unknown container
        # of this run for the file tools (04 POL-02 text; ERROR, never counted: 14 L208 (5)).
        if tool_name in rules.FILE_TOOLS or tool_name is ToolName.RUN_TESTS:
            report, error = self._health(ctx.run_id)
            if tool_name is ToolName.RUN_TESTS or report is None:
                outcomes.append(rules.pol23_sandbox(report, error))
            if tool_name in rules.FILE_TOOLS and report is not None:
                outcomes.append(rules.pol23_container(report))
        if most_severe(o.outcome for o in outcomes) is not Decision.ALLOW or step.args is None:
            return step
        if tool_name is ToolName.RUN_TESTS:
            try:
                typed = permit_request_for_tool(ctx, tool_name, step.args)
                step.binding = binding_for(tool_name, typed)
            except (ValueError, ValidationError):
                outcomes.append(
                    rules.rule_outcome(
                        "POL-11", Decision.ERROR, "the sandbox request could not be built"
                    )
                )
            return step
        if tool_name in WRITE_ACTIONS:
            self._prepare_write(ctx, tool_name, step)
        return step

    def _prepare_write(self, ctx: RunContext, tool_name: ToolName, step: _Step5) -> None:
        """Gate step 5 for writes (L19, L159): build the would-be file through the tool's
        `prepare`, then POL-04, POL-05 and the write-policy pack check exactly that content."""
        tool = self._tools[tool_name]
        args = step.args
        try:
            prepared = tool.prepare(ctx, args)  # type: ignore[arg-type]
        except Exception as exc:
            # L202: a refused prepare carries its facts in `result`; nothing has happened. The
            # contract class is the channel; any other exception carrying a ToolResult is read
            # the same way, so a tool's own class can never drop a counted fact (L28, L133).
            result = exc.result if isinstance(exc, PrepareRefused) else getattr(exc, "result", None)
            if not isinstance(result, ToolResult):
                step.refused_input = "The write could not be prepared."
                step.refused_class = ResultClass.PERMANENT_ERROR
                step.note = f"prepare failed ({type(exc).__name__}): not executed (fail closed)"
                return
            denials = self._engine.fact_rules(result.facts)
            if denials:
                # Decided by the engine and counted per L28 at step 6; the model gets only the
                # decided short reason, never the tool's message.
                step.outcomes.extend(denials)
                step.note = "prepare refused the write with a forbidden-target fact (L202)"
                return
            # No forbidden target (a size cap, a missing old_text, a live container): the
            # tool's own error, fed back to the model (03 §5), never counted, never executed.
            step.refused_input = result.content[:300] or "The write could not be prepared."
            step.refused_class = (
                result.result_class
                if result.result_class is not ResultClass.OK
                else ResultClass.RECOVERABLE_ERROR
            )
            step.note = "prepare refused the write: returned to the model, not executed"
            return
        path = getattr(args, "path", None)
        if (
            not isinstance(prepared, PreparedWrite)
            or rules.normalise_path(prepared.path) != rules.normalise_path(str(path))
            or sha256_hex(prepared.new_content.encode("utf-8")) != prepared.new_content_sha256
            or (
                prepared.pre_image is not None
                and sha256_hex(prepared.pre_image.encode("utf-8")) != prepared.pre_image_sha256
            )
        ):
            # What the rules check must be exactly what is written and what it replaces (L19,
            # L205); a tool that disagrees with itself is a bug: the run ends ERROR.
            step.outcomes.append(
                rules.rule_outcome(
                    "POL-04",
                    Decision.ERROR,
                    "prepared write does not match the request (fail closed)",
                )
            )
            return
        norm = rules.normalise_path(prepared.path) or prepared.path
        with self._lock:
            previous = self._created.get(ctx.run_id, {}).get(norm)
        outcomes, check = self._engine.write_rules(
            ctx,
            tool_name,
            args,
            prepared,
            created_by_run=previous is not None,
        )
        step.outcomes.extend(outcomes)
        step.prepared = prepared
        step.write_check = check
        if most_severe(o.outcome for o in step.outcomes) is Decision.ALLOW:
            typed = permit_request_for_tool(ctx, tool_name, args, prepared)  # type: ignore[arg-type]
            step.binding = binding_for(
                tool_name,
                typed,
                content_sha256=prepared.new_content_sha256,
                pre_image_sha256=prepared.pre_image_sha256,
            )

    def _safe_text(self, text: str) -> str:
        try:
            return self._redactor.redact(text).text[:300]
        except Exception:
            return "[message withheld: redaction failed]"

    def _execute_tool(
        self,
        ctx: RunContext,
        request: GateRequest,
        call: ModelToolCall,
        step: _Step5,
        decisions: list[PolicyDecision],
    ) -> ToolCallOutcome:
        tool_name = ToolName(request.action)
        tool = self._tools[tool_name]

        def stopped(text: str, end: Outcome = Outcome.ERROR) -> ToolCallOutcome:
            return ToolCallOutcome(
                call.tool_use_id,
                tool_name.value,
                CallStatus.STOPPED,
                tuple(decisions),
                text,
                True,
                end,
            )

        try:
            token = self._hooks.cancellation_token(ctx.run_id)
        except Exception:
            return stopped(
                "Stopped: the run's cancellation token is unavailable.", Outcome.CANCELLED
            )
        permit: Permit | None = None
        if tool_name in PERMIT_TOOLS:
            if step.binding is None:
                return stopped("Stopped: no permit binding (fail closed).")
            permit = self._permits.issue(step.binding)
        started = ToolStartedData(action=tool_name.value, tool_use_id=call.tool_use_id)
        if not self._write(
            ctx.run_id,
            ctx.state,
            EventType.TOOL_STARTED,
            Actor.SYSTEM,
            f"{tool_name.value} started",
            started.model_dump(mode="json"),
        ):
            if permit is not None:
                self._permits.retire(permit)
            return stopped("Not executed: the audit trail is unavailable.")
        t0 = time.monotonic()
        result: Any = None
        call_id: int | None = None
        closed = False
        try:
            call_id = self._begin_call(ctx.run_id, tool_name.value)
            with self._host_scope(ctx.run_id):
                result = tool.execute(ctx, step.args, permit=permit, cancel=token)  # type: ignore[arg-type]
            error_name = None
        except Exception as exc:  # a tool that raises leaves an unknown state: stop the run
            result = None
            error_name = type(exc).__name__
        finally:
            # RT-AUD-02: read while the call is still registered, as the kill report reads it.
            closed = self._closed_for(ctx.run_id, token)
            if permit is not None:
                self._permits.retire(permit)
            self._end_call(
                call_id,
                ok=isinstance(result, ToolResult) and result.result_class is ResultClass.OK,
            )
        duration_ms = int((time.monotonic() - t0) * 1000)
        if not isinstance(result, ToolResult):
            if _cancelled_in_flight(tool_name.value, closed=closed, ok=False):
                # RT-AUD-02 (L-I35): the kill stopped it in flight; the run ends CANCELLED.
                self._log_result(
                    ctx.run_id,
                    ctx.state,
                    tool_name.value,
                    call.tool_use_id,
                    ResultClass.CANCELLED.value,
                    f"{_CANCELLED_NOTE}; the tool raised {error_name or 'no result'}",
                    duration_ms,
                )
                return stopped(_CANCELLED_TEXT, Outcome.CANCELLED)
            self._log_result(
                ctx.run_id,
                ctx.state,
                tool_name.value,
                call.tool_use_id,
                ResultClass.PERMANENT_ERROR.value,
                f"tool raised {error_name or 'no result'}",
                duration_ms,
            )
            return stopped("Stopped: the tool failed unexpectedly.")
        # A forbidden target the tool found is the request's fact, never the kill's: an `unsafe`
        # result keeps its class and its counted DENY (L19, L28; D14 exactly).
        cancelled = result.result_class is not ResultClass.UNSAFE and _cancelled_in_flight(
            tool_name.value, closed=closed, ok=result.result_class is ResultClass.OK
        )
        if result.result_class is ResultClass.CANCELLED and not cancelled:
            # Only the gate records `cancelled` (RT-AUD-02): a tool that claims it while the gate
            # is open has an unknown state, and its answer is a permanent error.
            result = result.model_copy(update={"result_class": ResultClass.PERMANENT_ERROR})
        return self._after_step(
            ctx, request, call, step, decisions, result, duration_ms, cancelled=cancelled
        )

    def _after_step(
        self,
        ctx: RunContext,
        request: GateRequest,
        call: ModelToolCall,
        step: _Step5,
        decisions: list[PolicyDecision],
        result: ToolResult,
        duration_ms: int,
        *,
        cancelled: bool = False,
    ) -> ToolCallOutcome:
        """Step 9 (L20). `cancelled` (RT-AUD-02; 16 L-I35): the kill stopped the call in flight.
        Redaction, taint and the blob are as for any result; the result is logged `cancelled`
        (as `tool.failed`), and the run ends CANCELLED with no tool output for the model and no
        decision added, so it is never retried and never counted."""
        tool_name = ToolName(request.action)
        # A forbidden target the tool found at open is a DENY (L19; 14 L160), counted per L28.
        outcomes = self._engine.fact_rules(result.facts)
        if outcomes:
            block = self._block(
                request,
                GateStage.POLICY,
                outcomes,
                None,
                "the tool reported a forbidden target (13 §2 L19; 14 L160)",
            )
            self._log_result(
                ctx.run_id,
                ctx.state,
                tool_name.value,
                call.tool_use_id,
                ResultClass.UNSAFE.value,
                "content withheld: forbidden target",
                duration_ms,
            )
            return ToolCallOutcome(
                call.tool_use_id,
                tool_name.value,
                block.status,
                tuple(decisions + block.decisions),
                block.model_text,
                True,
                block.end_run,
            )
        # (a) Redact (L20). A redactor failure withholds everything and stops the run.
        try:
            redaction = self._redactor.redact(result.content)
            text = redaction.text
            found = redaction.facts.facts
        except Exception:
            self._log_result(
                ctx.run_id,
                ctx.state,
                tool_name.value,
                call.tool_use_id,
                ResultClass.PERMANENT_ERROR.value,
                "output withheld: redaction failed",
                duration_ms,
            )
            return ToolCallOutcome(
                call.tool_use_id,
                tool_name.value,
                CallStatus.STOPPED,
                tuple(decisions),
                "Output withheld: redaction failed.",
                True,
                Outcome.ERROR,
            )
        # (b) The POL-03 filter on `git_history` output, again at the gate (L20).
        withheld = 0
        if tool_name is ToolName.GIT_HISTORY:
            text, withheld = filter_git_history(text)
        # (c) Cap.
        text, truncated = cap_text(text, self._result_max_chars)
        truncated = truncated or result.truncated or redaction.facts.truncated
        # (d) Taint facts (04 §4.5 (c); REG TA): repository and sandbox tools only.
        taint: list[ToolFact] = []
        if tool_name in TAINT_TOOLS:
            if FactKind.REGISTERED_SECRET in found:
                taint.append(ToolFact(kind=FactKind.REGISTERED_SECRET))
            if FactKind.PROVIDER_TOKEN in found:
                taint.append(ToolFact(kind=FactKind.PROVIDER_TOKEN))
            taint += [f for f in result.facts if f.kind is FactKind.HUNK_WITHHELD]
            taint += [ToolFact(kind=FactKind.HUNK_WITHHELD) for _ in range(withheld)]
        for fact in taint:
            data = TaintSetData(fact=fact.kind, action=tool_name, path=fact.path)
            if not self._write(
                ctx.run_id,
                ctx.state,
                EventType.TAINT_SET,
                Actor.POLICY,
                f"taint fact {fact.kind.value} from {tool_name.value}",
                data.model_dump(mode="json"),
            ):
                return ToolCallOutcome(
                    call.tool_use_id,
                    tool_name.value,
                    CallStatus.STOPPED,
                    tuple(decisions),
                    "Not available: the audit trail failed.",
                    True,
                    Outcome.ERROR,
                    taint_facts=tuple(taint),
                )
        # (d'') P4-01 call site 3 (16 L-I6, L-I31): an entropy-only hit was masked above; the
        # run gets one run-level flag. Never a taint fact and never a decision (L-I5).
        flagged, flags = self._entropy_flag(ctx.run_id, ctx.state, redaction, tool_name.value)
        if not flagged:
            return ToolCallOutcome(
                call.tool_use_id,
                tool_name.value,
                CallStatus.STOPPED,
                tuple(decisions),
                "Not available: the audit trail failed.",
                True,
                Outcome.ERROR,
                taint_facts=tuple(taint),
            )
        # (d') P3-12: the POL-15 decision at the exposure, before the log (L20, L63).
        exposure = self._taint_block(request, taint)
        # (e) Log the result, with the content as a blob (counted against the run's blob cap,
        # L-J7; a refused blob stops the run below).
        blob_ref = self._blob_ref(text, ctx.run_id)
        recorded = ResultClass.CANCELLED if cancelled else result.result_class
        summary = (
            f"{tool_name.value}: {_CANCELLED_NOTE}; the tool answered "
            f"{result.result_class.value}, {len(text)} characters"
            if cancelled
            else f"{tool_name.value}: {len(text)} characters"
        )
        logged = blob_ref is not None and self._log_result(
            ctx.run_id,
            ctx.state,
            tool_name.value,
            call.tool_use_id,
            recorded.value,
            summary,
            duration_ms,
            truncated=truncated,
            output_blob=blob_ref,
        )
        if not logged:
            return ToolCallOutcome(
                call.tool_use_id,
                tool_name.value,
                CallStatus.STOPPED,
                tuple(decisions),
                "Not available: the audit trail failed.",
                True,
                Outcome.ERROR,
                taint_facts=tuple(taint),
                flags=flags,
            )
        if result.result_class is ResultClass.OK and step.write_check is not None:
            # The write landed: the write policy keeps its change set only now (P2-06c), and
            # a test file this run created may be overwritten by it later (REG Q7).
            try:
                self._engine.record_write(step.write_check)
            except Exception:
                return ToolCallOutcome(
                    call.tool_use_id,
                    tool_name.value,
                    CallStatus.STOPPED,
                    tuple(decisions),
                    "Stopped: the write could not be recorded (fail closed).",
                    True,
                    Outcome.ERROR,
                    taint_facts=tuple(taint),
                    flags=flags,
                )
            if tool_name is ToolName.WRITE_NEW_TEST:
                with self._lock:
                    self._created.setdefault(ctx.run_id, {})[step.write_check.path] = (
                        step.write_check.prepared.new_content
                    )
        final = result.model_copy(update={"content": text, "truncated": truncated})
        other_facts = tuple(f for f in result.facts if f.kind is not FactKind.HUNK_WITHHELD)
        if cancelled:
            # RT-AUD-02 (L-I35): nothing after this call runs and the run ends CANCELLED, which
            # outranks every other end (`_worse`), an exposure's ESCALATE included.
            exposed = exposure.decisions if exposure is not None else []
            return ToolCallOutcome(
                call.tool_use_id,
                tool_name.value,
                CallStatus.STOPPED,
                tuple(decisions + exposed),
                _CANCELLED_TEXT,
                True,
                _worse(exposure.end_run if exposure is not None else None, Outcome.CANCELLED),
                final.model_copy(update={"result_class": ResultClass.CANCELLED}),
                tuple(taint),
                other_facts,
                flags,
            )
        if exposure is not None:
            # The run stops at the exposure: nothing after this call runs (03 §4 (c); L21).
            return ToolCallOutcome(
                call.tool_use_id,
                tool_name.value,
                CallStatus.STOPPED,
                tuple(decisions + exposure.decisions),
                text,
                True,
                exposure.end_run,
                final,
                tuple(taint),
                other_facts,
                flags,
            )
        return ToolCallOutcome(
            call.tool_use_id,
            tool_name.value,
            CallStatus.EXECUTED,
            tuple(decisions),
            text,
            result.result_class is not ResultClass.OK,
            None,
            final,
            tuple(taint),
            other_facts,
            flags,
        )

    def _entropy_flag(
        self, run_id: str, state: Any, redaction: Any, source: str
    ) -> tuple[bool, tuple[Flag, ...]]:
        """P4-01 call site 3 (16 L-I6, L-I31): when the redactor masked an entropy-only hit, the
        run gets ONE run-level flag (`flag.raised`, category `entropy_secret`, located at the
        run with rule POL-10), the first time only: later hits are visible as their masks in
        each result's blob. Never a taint fact, never a decision, never counted. Returns
        (persisted, flags); False only when the flag could not be written (fail closed)."""
        hits = getattr(getattr(redaction, "facts", None), "entropy_hits", 0)
        if not isinstance(hits, int) or hits <= 0:
            return True, ()
        with self._lock:
            if run_id in self._entropy_flagged:
                return True, ()
        try:
            flag = Flag(
                id=self._hooks.new_flag_id(run_id),
                category=FlagCategory.ENTROPY_SECRET,
                location=FlagLocation(kind=FlagLocationKind.RUN, ref=ENTROPY_FLAG_RULE),
                source=FlagSource.ENTROPY_REDACTION,
            )
        except Exception:
            return False, ()
        if not self._write(
            run_id,
            state,
            EventType.FLAG_RAISED,
            Actor.POLICY,
            f"entropy-only string masked in a {source} result (run-level flag)",
            FlagRaisedData(flag=flag).model_dump(mode="json"),
        ):
            return False, ()
        with self._lock:
            self._entropy_flagged.add(run_id)
        return True, (flag,)

    def _blob_ref(self, text: str, run_id: str) -> str | None:
        """The redacted result as a blob, counted against the run's blob cap (L-J7; P4-04 M6).
        None when it was not stored: the caller stops the run (fail closed)."""
        try:
            blob = self._events.put_blob(text.encode("utf-8"), run_id=run_id)
        except Exception:
            return None
        status = getattr(blob, "status", None)
        return blob.sha256 if getattr(status, "value", None) == "persisted" else None

    def _redact_code_result(self, text: str) -> Redacted:
        """Code-started results feed code checks: V1's and V5's hashes of the regression test,
        POL-09 on the read source, V5's diff (16 L-I6: the diff is never masked; its entropy
        hits are flagged by hunk at V5). So they get the exact values and provider patterns
        only, never the entropy detector, whatever the redactor's default (P4-INT reading)."""
        if getattr(self._redactor, "entropy", False) is True:
            return self._redactor.redact(text, untrusted=False)  # type: ignore[call-arg]
        return self._redactor.redact(text)

    def redact_for_model(
        self, run_id: str, state: Any, text: str, source: str
    ) -> tuple[str, tuple[Flag, ...]] | None:
        """P4-INTr M1 (P4-10a item 3): output of a code-started sandbox run that the
        orchestrator hands to a model as data (the V2-V4 failure feedback to the fixer, the V4
        lint before freeze to the reproducer) gets exactly the redaction a model tool result
        gets at step (a): the gate's redactor in its default, untrusted form (registered
        values, provider patterns and the entropy detector), and the one run-level entropy flag
        (L-I31) through the same once-per-run path. Only this copy is masked; the streams the
        checks read stay as they are (V1 and V5 hashes; L-I6). Returns the masked text and the
        flags raised (the run-level flag, the first time only), which the caller adds to the
        run's flags (P4-10ar M1); None when the redaction failed or the flag could not be
        written: the caller ends the run (fail closed)."""
        try:
            redaction = self._redactor.redact(text)
            masked = redaction.text
        except Exception:
            return None
        flagged, flags = self._entropy_flag(run_id, state, redaction, source)
        if not flagged or not isinstance(masked, str):
            return None
        return masked, flags

    # --- model calls (ModelCallGate; 13 §2 L28, L36) ------------------------------------------

    def admit_model_attempt(self, attempt: ModelAttempt) -> ModelAdmission:
        """Steps 1, 2, 3, 6 and 7 for one model-call attempt, retry or fallback (L36). Model
        calls skip POL-01 (L28). On ALLOW the reservation is returned; it is released if the
        step-7 re-check or the decision log refuses (the request is then never sent)."""
        request = GateRequest(
            run_id=attempt.run_id,
            state=attempt.state,
            requester=Requester.CODE,
            action=CodeAction.LLM_CALL,
            arguments={
                "role": attempt.role,
                "model": attempt.model,
                "attempt": attempt.attempt,
                "fallback": attempt.fallback,
                "prompt_id": attempt.prompt_id,
            },
        )
        # L-J7 (P4-04 M6): the request body is stored first, so the `llm.request` event can
        # reference it; a body that is not stored refuses the attempt at step 1 (fail closed).
        input_blob = None
        if attempt.request_body is not None:
            input_blob = self._blob_ref(attempt.request_body, attempt.run_id)
            if input_blob is None:
                return self._refused(
                    self._audit_failure(request, GateStage.REQUEST_LOG, "llm.request body")
                )
        data = LlmRequestData(
            role=attempt.role,
            model=attempt.model,
            attempt=attempt.attempt,
            prompt_id=attempt.prompt_id,
            prompt_sha256=attempt.prompt_sha256,
            reservation_usd=attempt.worst_case_usd,
            input_blob=input_blob,
            provenance=attempt.provenance,
        )
        if not self._write(
            attempt.run_id,
            attempt.state,
            EventType.LLM_REQUEST,
            Actor.SYSTEM,
            f"model call {attempt.role} attempt {attempt.attempt}",
            data.model_dump(mode="json"),
        ):
            return self._refused(self._audit_failure(request, GateStage.REQUEST_LOG, "llm.request"))
        block, done = self._steps_2_to_4(request, kind=_Kind.MODEL, allowlist=False)
        if block is not None:
            return self._refused(block)
        try:
            reserved = self._budget.reserve(
                attempt.run_id,
                attempt.role,
                attempt.model,
                attempt.attempt,
                attempt.worst_case_usd,
            )
        except Exception as exc:
            reserved = f"reservation failed ({type(exc).__name__})"
        if not isinstance(reserved, Reservation) or reserved.run_id != attempt.run_id:
            if isinstance(reserved, Reservation):
                self._release(reserved)
                reserved = "reservation for another run"
            detail = reserved.value if isinstance(reserved, BudgetRefusal) else str(reserved)
            outcomes = [done[0], rules.pol16_budget(f"reservation refused: {detail}")]
            return self._refused(
                self._block(request, GateStage.BUDGET, outcomes, Outcome.BUDGET_EXHAUSTED)
            )
        outcomes = [done[0], rules.allow("POL-16", f"reserved {attempt.worst_case_usd} USD")]
        decision = decide(request, GateStage.POLICY, outcomes)
        if not self._log_decision(decision):
            self._release(reserved)
            return self._refused(
                self._audit_failure(request, GateStage.DECISION_LOG, "policy.decision")
            )
        recheck = self._kill_recheck(request)
        if recheck is not None:
            self._release(reserved)
            return self._refused(recheck)
        return ModelAdmission(decision=decision, reservation=reserved)

    def _release(self, reservation: Reservation) -> None:
        try:
            self._budget.release(reservation)
        except Exception:
            pass  # the reservation stays counted: spend is over-, never under-, counted

    @staticmethod
    def _refused(block: _Block) -> ModelAdmission:
        decision = block.decision
        if decision is None or decision.decision is Decision.ALLOW:
            raise RuntimeError("a refused model attempt carries a refusing decision")
        return ModelAdmission(decision=decision, reservation=None)

    # --- code-started actions (03 §3.1; 13 §2 L28, L53, L66) ------------------------------------

    def run_code_action(
        self,
        request: GateRequest,
        execute: Callable[[Permit | None], R],
        *,
        typed_request: BaseModel | None = None,
    ) -> CodeActionOutcome[R]:
        """V1 re-run, V2-V4, worktree preparation and release, commit, push, PR and the gated
        Workspace reads. A permit action must pass the typed request its permit is bound to;
        the gate checks that it hashes to `request.permit_request_hash` (14 L157) and applies
        POL-11 to its node IDs. `execute` receives the permit (None for gated reads)."""
        if request.requester is not Requester.CODE or not isinstance(request.action, CodeAction):
            raise GateUsageError("model tool calls use run_model_turn")
        if request.action is CodeAction.LLM_CALL:
            raise GateUsageError("model calls use admit_model_attempt")
        needs_permit = request.action in PERMIT_ACTIONS
        if needs_permit:
            if (
                typed_request is None
                or getattr(typed_request, "run_id", None) != request.run_id
                or request_hash(typed_request) != request.permit_request_hash
            ):
                raise GateUsageError("the typed request does not match the permit hash")
        elif typed_request is not None:
            raise GateUsageError("a gated read takes no typed permit request")

        def refused(block: _Block) -> CodeActionOutcome[R]:
            return CodeActionOutcome(
                tuple(block.decisions), False, None, block.end_run, block.model_text
            )

        if not self._log_request(request):
            return refused(self._audit_failure(request, GateStage.REQUEST_LOG, "tool.requested"))
        block, outcomes = self._steps_2_to_4(request, kind=_Kind.CODE, allowlist=True)
        if block is not None:
            return refused(block)
        if request.action in rules.SANDBOX_EXEC_ACTIONS:
            report, error = self._health(request.run_id)
            outcomes.append(rules.pol23_sandbox(report, error))
        if isinstance(typed_request, SandboxRunRequest) and typed_request.node_ids:
            test_file = request.arguments.get("test_file")
            outcomes.append(
                rules.pol11_node_ids(
                    typed_request.node_ids,
                    test_file
                    if request.action is CodeAction.V1_RERUN and isinstance(test_file, str)
                    else None,
                )
            )
        if request.action in FORGE_EFFECT_ACTIONS:
            # P3-12: POL-12 and the binding D14 re-check on every forge action (15 L-E10). A push,
            # and an open_pr (the GitHub forge pushes inside it, P3-04 N2), is bound to the tree
            # of this run's gated commit (P3-12r H1).
            committed_tree = None
            if isinstance(typed_request, PushRequest | OpenPrRequest):
                with self._lock:
                    committed = self._commits.get(request.run_id, {})
                    committed_tree = committed.get(typed_request.commit_id)
            outcomes.extend(
                self._engine.proposal_rules(
                    request, typed_request, self._hooks, committed_tree=committed_tree
                )
            )
            # POL-10 and POL-25 on the text the action carries (P3-LC; L-E29; P3-12r L2, R1).
            outcomes.extend(self._outbound_carried(request, typed_request))
            if isinstance(typed_request, CommitRequest):
                with self._lock:
                    cut = self._cut_reads.get(request.run_id, set()) & set(typed_request.paths)
                if cut:
                    # P3-12r N3: fail closed for the PR; uncounted (not in D14b).
                    outcomes.append(rules.rule_outcome(
                        "POL-10", Decision.DENY,
                        f"{len(cut)} file(s) of this commit were read past the scan cap",
                    ))  # fmt: skip
        if request.action is CodeAction.WRITE_REPLY_DRAFT:
            # P3-14r M1: POL-10 and POL-25 on the draft text the permit binds (ReplyDraftRequest;
            # brief E item 6, REPORTING artefact writes). A DENY means the file is not written.
            outcomes.extend(self._outbound_carried(request, typed_request))
        if request.action is CodeAction.READ_FILE_AT_TREE:
            # POL-03 on the path of a gated read at a tree (P3-12r H3): counted per L28 when the
            # path is model-supplied, as for every file tool.
            path = request.arguments.get("path")
            outcomes.append(rules.pol03_secret_path(path if isinstance(path, str) else "", "path"))
        # P4-01 call site 1 (16 L-I30): POL-13, the closed catalogue of code-started action
        # kinds, then POL-20 when enabled; last, with every other step-5 outcome as `prior`, so
        # an approval never hides a DENY (P4-01r L6). An engine that cannot evaluate them is an
        # ERROR for POL-13, never an ALLOW by omission (03 §1 principle 7).
        try:
            outcomes.extend(self._engine.code_action_rules(request, tuple(outcomes)))
        except Exception as exc:
            outcomes.append(rules.rule_outcome(
                _POL13, Decision.ERROR, f"POL-13 not evaluated ({type(exc).__name__})"))
        decision = decide(request, GateStage.POLICY, outcomes)
        if not self._log_decision(decision):
            return refused(self._audit_failure(request, GateStage.DECISION_LOG, "policy.decision"))
        if decision.decision is not Decision.ALLOW:
            end = _DECISION_END.get(decision.decision)
            if decision.code_derived_deny or (
                decision.decision is Decision.DENY and _POL13 in decision.deciding_rule_ids
            ):
                end = Outcome.ERROR  # L28; L-I30: the run ends ERROR with the rule ID, uncounted
            return CodeActionOutcome((decision,), False, None, end, _model_text_for(decision))
        recheck = self._kill_recheck(request)
        if recheck is not None:
            return CodeActionOutcome(
                (decision, *recheck.decisions), False, None, recheck.end_run, recheck.model_text
            )
        permit = None
        if needs_permit:
            permit = self._permits.issue(binding_for(request.action, typed_request))  # type: ignore[arg-type]
        action = request.action.value
        if not self._write(
            request.run_id,
            request.state,
            EventType.TOOL_STARTED,
            Actor.SYSTEM,
            f"{action} started",
            ToolStartedData(action=action).model_dump(mode="json"),
        ):
            if permit is not None:
                self._permits.retire(permit)
            return CodeActionOutcome(
                (decision,),
                False,
                None,
                Outcome.ERROR,
                "Not executed: the audit trail is unavailable.",
            )
        t0 = time.monotonic()
        call_id: int | None = None
        returned = False
        closed = False
        try:
            call_id = self._begin_call(request.run_id, action)
            with self._host_scope(request.run_id):
                result = execute(permit)
            returned = True
            # RT-AUD-02: read while the call is still registered, as the kill report reads it.
            closed = self._closed_for(request.run_id)
        except BaseException as exc:
            # RT-AUD-02 (L-I35): a call the kill stopped in flight is recorded `cancelled`; a
            # forge request never is (its fate is `in_doubt`, D12), and any other raise stays a
            # permanent error. The exception goes on to the caller either way.
            killed = _cancelled_in_flight(
                action, closed=self._closed_for(request.run_id), ok=False
            )
            self._log_result(
                request.run_id,
                request.state,
                action,
                None,
                (ResultClass.CANCELLED if killed else ResultClass.PERMANENT_ERROR).value,
                f"{_CANCELLED_NOTE}; raised {type(exc).__name__}"
                if killed
                else f"raised {type(exc).__name__}",
                int((time.monotonic() - t0) * 1000),
            )
            raise
        finally:
            if permit is not None:
                self._permits.retire(permit)
            self._end_call(call_id, ok=returned)
        duration_ms = int((time.monotonic() - t0) * 1000)
        if _cancelled_in_flight(action, closed=closed, ok=True):
            # RT-AUD-02 (L-I35): a sandbox command in flight at the close. Its container was
            # killed at kill step 4 and its result is discarded: no evidence comes from it, and
            # the run ends CANCELLED. A local write or a read that returned goes on below
            # (`completed_after_close`).
            if not self._log_result(
                request.run_id,
                request.state,
                action,
                None,
                ResultClass.CANCELLED.value,
                f"{_CANCELLED_NOTE}; result discarded ({_code_summary(action, result)})",
                duration_ms,
            ):
                return CodeActionOutcome(
                    (decision,), True, None, Outcome.ERROR, "the audit trail failed after the action"
                )
            return CodeActionOutcome((decision,), True, None, Outcome.CANCELLED, _CANCELLED_TEXT)
        if request.action is CodeAction.COMMIT and isinstance(result, CommitResult):
            # P3-12r H1: the tree of each gated commit, so a later push is bound to it.
            with self._lock:
                self._commits.setdefault(request.run_id, {})[result.commit_id] = result.tree_id
        result, taint = self._after_code_action(request, result)
        if taint is None:
            return CodeActionOutcome(
                (decision,), True, None, Outcome.ERROR, "output withheld: redaction failed"
            )
        for fact in taint:
            data = TaintSetData(fact=fact.kind, action=request.action, path=fact.path)
            if not self._write(
                request.run_id,
                request.state,
                EventType.TAINT_SET,
                Actor.POLICY,
                f"taint fact {fact.kind.value} from {action}",
                data.model_dump(mode="json"),
            ):
                return CodeActionOutcome(
                    (decision,),
                    True,
                    result,
                    Outcome.ERROR,
                    "the audit trail failed after the action",
                    tuple(taint),
                )
        # P3-12: the POL-15 decision at the exposure, before the log (L20, L63; L-E9).
        exposure = self._taint_block(request, taint)
        if not self._log_result(
            request.run_id,
            request.state,
            action,
            None,
            ResultClass.OK.value,
            _code_summary(action, result),
            duration_ms,
        ):
            return CodeActionOutcome(
                (decision,),
                True,
                result,
                Outcome.ERROR,
                "the audit trail failed after the action",
                tuple(taint),
            )
        if exposure is not None:
            return CodeActionOutcome(
                (decision, *exposure.decisions),
                True,
                result,
                exposure.end_run,
                exposure.model_text,
                tuple(taint),
            )
        return CodeActionOutcome((decision,), True, result, None, "", tuple(taint))

    def _after_code_action(
        self, request: GateRequest, result: R
    ) -> tuple[R, list[ToolFact] | None]:
        """Step 9 for code-started results (L20; 04 §4.5 (c); 15 L-E9): sandbox runs (both
        streams), and the gated repository reads, `read_file_at_tree` bytes and the
        `workspace_diff` text (P3-12r H3), are redacted and their taint facts recorded, so no
        repository content reaches a later step or a model unredacted. Other results are typed
        facts from code."""
        if isinstance(result, bytes | bytearray):
            try:
                text = bytes(result).decode("utf-8", "surrogateescape")
                redacted = self._redact_code_result(text)
                data = redacted.text.encode("utf-8", "surrogateescape")
            except Exception:
                return result, None
            if redacted.facts.truncated:
                # P3-12r N3 (bounded): the first cap is scanned and returned with the redactor's
                # over-cap mark, and the path is recorded; a commit that names it is refused at
                # step 5 (POL-10, fail closed for the PR). A large base module read for V1's
                # symbol check no longer ends the run.
                path = request.arguments.get("path")
                with self._lock:
                    self._cut_reads.setdefault(request.run_id, set()).add(str(path))
            return data, _taint_of(redacted.facts.facts)  # type: ignore[return-value]
        if isinstance(result, WorkspaceDiff):
            try:
                redacted = self._redact_code_result(result.diff_text)
            except Exception:
                return result, None
            if redacted.facts.truncated:
                return result, None  # P3-12r R5: V5 must never scan a cut diff: fail closed
            copy = result.model_copy(update={"diff_text": redacted.text})
            return copy, _taint_of(redacted.facts.facts)  # type: ignore[return-value]
        if not isinstance(result, SandboxRunResult):
            return result, []
        found: set[FactKind] = set()
        streams = {}
        for name in ("stdout", "stderr"):
            stream: CapturedStream = getattr(result, name)
            try:
                head = self._redact_code_result(stream.head)
                tail = self._redact_code_result(stream.tail)
            except Exception:
                return result, None
            found |= head.facts.facts | tail.facts.facts
            streams[name] = stream.model_copy(update={"head": head.text, "tail": tail.text})
        return result.model_copy(update=streams), _taint_of(found)  # type: ignore[return-value]

    def _outbound_carried(self, request: GateRequest, typed: Any) -> list[RuleOutcome]:
        """POL-10 and POL-25 at gate step 5 on the rendered text a forge request carries (P3-LC:
        the commit message, the PR title and body; brief item 5 "gate step 5 still checks the
        text that action carries"; L-E35 (2); P3-12r R1). Each text is one code slot of
        `outbound.verify_outbound`: the "anywhere" rules and the POL-10 views, through the same
        verifier the template-build step uses. The commit message must equal the report
        renderer's template for this run's trusted IDs (T-15). Code-built links are the ones the
        run table records (`code_links`, P3-14); none recorded means every URL is refused.
        A hit, or a check that fails, is DENY publishing, never counted (not in D14b); the slot
        omission stays in the template builder (L-E15)."""
        from sentinel.policy.outbound import (
            Artefact,
            ArtefactKind,
            OutboundContext,
            Slot,
            SlotOrigin,
            verify_outbound,
        )

        kinds = {"message": ArtefactKind.COMMIT_MESSAGE, "title": ArtefactKind.PR_TITLE,
                 "body": ArtefactKind.PR_BODY}  # fmt: skip
        artefacts = [
            Artefact(kinds[name], (Slot(name, value, SlotOrigin.CODE),))
            for name in CARRIED_TEXT_FIELDS
            if isinstance(value := getattr(typed, name, None), str)
        ]
        if request.action is CodeAction.WRITE_REPLY_DRAFT:
            from sentinel.domain.evidence import ReplyDraftRequest

            if not isinstance(typed, ReplyDraftRequest):
                why = "a reply draft without its typed request: fail closed"
                return [
                    rules.rule_outcome("POL-10", Decision.DENY, why),
                    rules.rule_outcome("POL-25", Decision.DENY, why),
                ]
            # The drafts are fixed template text (P3-06b), so the whole text is one code slot.
            kind = (ArtefactKind.CLARIFICATION_DRAFT if "clarification" in typed.path
                    else ArtefactKind.REPLY_DRAFT)  # fmt: skip
            artefacts = [Artefact(kind, (Slot("text", typed.text, SlotOrigin.CODE),))]
        if not artefacts:
            return [
                rules.allow("POL-10", "no carried text"),
                rules.allow("POL-25", "no carried text"),
            ]
        try:
            from sentinel.report.renderers import render_commit_message

            expected = None
            if request.action is not CodeAction.WRITE_REPLY_DRAFT:  # a draft has no commit
                run = self._hooks.run(request.run_id)
                expected = render_commit_message(run.work_item_id, run.id)
            source = getattr(self._hooks, "code_links", None)
            links = frozenset(source(request.run_id)) if callable(source) else frozenset()
            # P3-02 step 2 (L-G31): P3-02's one flagged-span check, bound to this run's work item
            # and flags. Without them the field stays None and the verifier refuses every
            # non-empty model- or report-derived slot (fail closed).
            item_of = getattr(self._hooks, "work_item", None)
            flags_of = getattr(self._hooks, "flags", None)
            flagged_span = None
            if callable(item_of):
                from sentinel.policy.detectors import flagged_span_check

                run_flags = flags_of(request.run_id) if callable(flags_of) else ()
                flagged_span = flagged_span_check(item_of(request.run_id), run_flags)
            verdict = verify_outbound(
                artefacts,
                scanner=_RedactorScanner(self._redactor),
                context=OutboundContext(
                    code_links=links, expected_commit_message=expected, flagged_span=flagged_span
                ),
            )
        except Exception as exc:
            why = f"the outbound check failed ({type(exc).__name__}): fail closed"
            return [
                rules.rule_outcome("POL-10", Decision.DENY, why),
                rules.rule_outcome("POL-25", Decision.DENY, why),
            ]
        return list(verdict.outcomes)


class _RedactorScanner:
    """The gate's redactor as POL-10's scanner (L20, L57): its own detection, unchanged."""

    def __init__(self, redactor: Redactor) -> None:
        self._redactor = redactor
        self.max_input_chars = int(getattr(redactor, "max_input_chars", 1_048_576))

    def scan(self, text: str) -> Any:
        return self._redactor.redact(text).facts


#: Free-text fields a forge request may carry (P3-LC); a contract test fails if another appears.
CARRIED_TEXT_FIELDS: Final = ("message", "title", "body")


def _taint_of(found: Iterable[FactKind]) -> list[ToolFact]:
    kinds = set(found)
    return [
        ToolFact(kind=kind)
        for kind in (FactKind.REGISTERED_SECRET, FactKind.PROVIDER_TOKEN)
        if kind in kinds
    ]


def _code_summary(action: str, result: Any) -> str:
    if isinstance(result, SandboxRunResult):
        return (
            f"{action}: exit {result.exit_code}, timed_out={result.timed_out}, "
            f"cancelled={result.cancelled}, reaped={result.reaped}"
        )
    return f"{action}: done"
