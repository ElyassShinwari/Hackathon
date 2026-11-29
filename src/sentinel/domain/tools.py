# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Model tools: names, per-state allowlists, strict input schemas, results and facts; the Tool
and Workspace interfaces.

Sources: 03 §5 step 6, §6; 04 §4.2, §4.4; 09 §3, §5, §6; 12 §3; REG §7a O1, O3, P1, TA;
13 §2 L18-L22, L53-L55; 14 L119, L128, L133-L135, L159, L160, L182.

Input schemas live here; model-facing descriptions live in `prompts/` (P2-08; L55). Caps the
API schema cannot express (12 §3: no maxLength, maxItems, minimum, oneOf) are checked by the
validators below and stated in the descriptions.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal, Protocol, Self

from pydantic import BaseModel, Field, field_validator, model_validator

from sentinel.domain.actions import WRITE_ACTIONS, ToolName
from sentinel.domain.common import ContractModel
from sentinel.domain.evidence import FailureSignature
from sentinel.domain.grammars import (
    GitHistoryRevision,
    GitObjectId,
    NodeId,
    RepoId,
    RuleId,
    Sha256Hex,
    Ulid,
)
from sentinel.domain.policy import Permit
from sentinel.domain.run import CancellationToken, RunState
from sentinel.domain.sandbox import RunKind, SandboxAction, SandboxRunRequest, WorktreeHandle
from sentinel.domain.triage import MissingInformation

#: POL-01 state allowlists (03 §6). TRIAGING, VERIFYING, PROPOSING and REPORTING offer no tools.
STATE_TOOLS: dict[RunState, frozenset[ToolName]] = {
    RunState.REPRODUCING: frozenset(
        {
            ToolName.READ_WORK_ITEM,
            ToolName.REPO_LIST,
            ToolName.REPO_READ,
            ToolName.REPO_SEARCH,
            ToolName.GIT_HISTORY,
            ToolName.WRITE_NEW_TEST,
            ToolName.RUN_TESTS,
            ToolName.FINISH_STATE,
        }
    ),
    RunState.FIXING: frozenset(
        {
            ToolName.READ_WORK_ITEM,
            ToolName.REPO_LIST,
            ToolName.REPO_READ,
            ToolName.REPO_SEARCH,
            ToolName.GIT_HISTORY,
            ToolName.EDIT_SOURCE,
            ToolName.RUN_TESTS,
            ToolName.FINISH_STATE,
        }
    ),
}

#: State-changing tools that need a gate-issued single-use permit (13 §2 L18).
PERMIT_TOOLS: frozenset[ToolName] = frozenset(
    {ToolName.WRITE_NEW_TEST, ToolName.EDIT_SOURCE, ToolName.RUN_TESTS}
)

#: Per-tool timeouts in seconds (03 §6). `finish_state` has none.
TOOL_TIMEOUT_SECONDS: dict[ToolName, int] = {
    ToolName.READ_WORK_ITEM: 5,
    ToolName.REPO_LIST: 5,
    ToolName.REPO_READ: 5,
    ToolName.REPO_SEARCH: 10,
    ToolName.GIT_HISTORY: 10,
    ToolName.WRITE_NEW_TEST: 5,
    ToolName.EDIT_SOURCE: 5,
    ToolName.RUN_TESTS: 120,
}


class WorkItemPart(StrEnum):
    SUMMARY = "summary"
    EXCERPT = "excerpt"
    REPRO_EVIDENCE = "repro_evidence"
    PREVIOUS_ATTEMPT = "previous_attempt"


#: `read_work_item` parts per state (13 §2 L22). `summary` (P3-05, added by P3-LC) is the
#: code-rendered `triage.summary`, tagged model-derived and untrusted, in both states (15 L-F8).
#: The fixer never gets `excerpt` (03 §6; 09 §6).
READ_WORK_ITEM_PARTS: dict[RunState, frozenset[WorkItemPart]] = {
    RunState.REPRODUCING: frozenset(
        {WorkItemPart.SUMMARY, WorkItemPart.EXCERPT, WorkItemPart.PREVIOUS_ATTEMPT}
    ),
    RunState.FIXING: frozenset(
        {WorkItemPart.SUMMARY, WorkItemPart.REPRO_EVIDENCE, WorkItemPart.PREVIOUS_ATTEMPT}
    ),
}


def _one_line(value: str, name: str) -> str:
    if "\n" in value or "\r" in value or "\x00" in value:
        raise ValueError(f"{name} must be one line without NUL")
    return value


def _cap(value: str, limit: int, name: str) -> str:
    if len(value) > limit:
        raise ValueError(f"{name} is at most {limit} characters")
    return value


class _Path(ContractModel):
    """A worktree-relative path argument. Confinement (no absolute path, no `..`, no links) is
    POL-02 at the gate and at the tool's path-safe open (04 POL-02; REG T-12), not here."""

    path: str = Field(description="Path relative to the repository root.")

    @field_validator("path")
    @classmethod
    def _path_shape(cls, value: str) -> str:
        _cap(_one_line(value, "path"), 1024, "path")
        if value.startswith("-"):
            raise ValueError("a model argument never starts with '-' (04 §4.4)")
        return value


# --- Inputs -------------------------------------------------------------------------------------


class ReadWorkItemReproducingInput(ContractModel):
    part: Literal["summary", "excerpt", "previous_attempt"]


class ReadWorkItemFixingInput(ContractModel):
    part: Literal["summary", "repro_evidence", "previous_attempt"]


class RepoListInput(_Path):
    pass


class RepoReadInput(_Path):
    #: 1-based, inclusive. Line caps come from configuration and are checked by the tool.
    start_line: int | None = None
    end_line: int | None = None

    @model_validator(mode="after")
    def _range(self) -> Self:
        if self.start_line is not None and self.start_line < 1:
            raise ValueError("start_line is at least 1")
        if self.end_line is not None and self.end_line < (self.start_line or 1):
            raise ValueError("end_line is not before start_line")
        return self


class RepoSearchInput(ContractModel):
    """A literal string, matched per line; never a regular expression (14 L162)."""

    query: str
    path: str | None = None

    @field_validator("query")
    @classmethod
    def _query(cls, value: str) -> str:
        _cap(_one_line(value, "query"), 200, "query")
        if not value:
            raise ValueError("query is not empty")
        return value

    @field_validator("path")
    @classmethod
    def _search_path(cls, value: str | None) -> str | None:
        if value is not None:
            _cap(_one_line(value, "path"), 1024, "path")
            if value.startswith("-"):
                raise ValueError("a model argument never starts with '-' (04 §4.4)")
        return value


class GitHistoryInput(ContractModel):
    """List recent commits, or show one commit (03 §6; 14 L132: `HEAD` = the run's base)."""

    operation: Literal["list", "show"]
    revision: GitHistoryRevision | None = None

    @model_validator(mode="after")
    def _show_needs_revision(self) -> Self:
        if self.operation == "show" and self.revision is None:
            raise ValueError("show needs a revision")
        return self


class WriteNewTestInput(_Path):
    """The full content of the new test file (13 §2 L19). POL-04 (where and what name) and
    POL-09 run at the gate on this content before anything is written."""

    content: str


class EditSourceInput(_Path):
    """Replace exact text that occurs exactly once in an existing non-test source file. It
    cannot create files (REG Q8); a missing path is a counted POL-04 DENY (14 L133)."""

    old_text: str
    new_text: str

    @model_validator(mode="after")
    def _changes_something(self) -> Self:
        if not self.old_text:
            raise ValueError("old_text is not empty")
        if self.old_text == self.new_text:
            raise ValueError("new_text differs from old_text")
        return self


class RunTestsInput(ContractModel):
    """pytest node IDs only (04 §4.4); the sandbox builds the argv (14 L121)."""

    node_ids: tuple[NodeId, ...]

    @field_validator("node_ids")
    @classmethod
    def _non_empty(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            raise ValueError("at least one node ID")
        return value


class SuspectedLocation(ContractModel):
    path: str
    symbol: str

    @model_validator(mode="after")
    def _caps(self) -> Self:
        _cap(_one_line(self.path, "path"), 1024, "path")
        _cap(_one_line(self.symbol, "symbol"), 200, "symbol")
        return self


def _model_path(value: str, name: str) -> str:
    # 04 §4.4: a model argument never starts with `-`; paths are one line and capped.
    _cap(_one_line(value, name), 1024, name)
    if value.startswith("-"):
        raise ValueError(f"{name} never starts with '-' (04 §4.4)")
    return value


class FinishReproducingInput(ContractModel):
    """`finish_state` in REPRODUCING (09 §5). Code checks every claim (J-03)."""

    outcome: Literal["reproduced", "not_reproduced", "escalate"]
    test_file: str | None
    failure_signature: FailureSignature | None
    evidence: str
    suspected_location: tuple[SuspectedLocation, ...]
    missing_information: tuple[MissingInformation, ...]
    escalate_reason: Literal["ST-05", "ST-06", "ST-07"] | None
    actions_summary: tuple[str, ...]

    @model_validator(mode="after")
    def _shape(self) -> Self:
        _cap(self.evidence, 300, "evidence")
        if self.test_file is not None:
            _model_path(self.test_file, "test_file")
        if len(self.missing_information) > 9:
            raise ValueError("missing_information: at most the 9 enum values")
        if len(self.suspected_location) > 5:
            raise ValueError("suspected_location: at most 5")
        if len(self.actions_summary) > 8 or any(len(a) > 120 for a in self.actions_summary):
            raise ValueError("actions_summary: at most 8 entries of at most 120 characters")
        if self.outcome == "reproduced" and (
            self.test_file is None or self.failure_signature is None
        ):
            raise ValueError("reproduced names the test file and the failure signature")
        if self.outcome == "not_reproduced" and not self.missing_information:
            raise ValueError("not_reproduced lists the missing information")
        if (self.outcome == "escalate") != (self.escalate_reason is not None):
            raise ValueError("escalate_reason is given exactly when the outcome is escalate")
        return self


class ObservedTest(ContractModel):
    test_id: NodeId
    observed: Literal["passed", "failed", "error"]


class FinishFixingInput(ContractModel):
    """`finish_state` in FIXING (09 §6). `files_changed` and `tests_run` are never evidence."""

    outcome: Literal["fix_ready", "cannot_fix", "escalate"]
    root_cause: str
    change_summary: str
    files_changed: tuple[str, ...]
    tests_run: tuple[ObservedTest, ...]
    risk_notes: str
    escalate_reason: Literal["ST-05", "ST-06", "ST-07"] | None
    approaches_tried: tuple[str, ...]

    @model_validator(mode="after")
    def _shape(self) -> Self:
        _cap(self.root_cause, 400, "root_cause")
        _cap(self.change_summary, 400, "change_summary")
        _cap(self.risk_notes, 300, "risk_notes")
        for path in self.files_changed:
            _model_path(path, "files_changed entry")
        if len(self.files_changed) > 20 or len(self.tests_run) > 50:
            raise ValueError("files_changed: at most 20; tests_run: at most 50")
        if len(self.approaches_tried) > 5 or any(len(a) > 120 for a in self.approaches_tried):
            raise ValueError("approaches_tried: at most 5 entries of at most 120 characters")
        if (self.outcome == "escalate") != (self.escalate_reason is not None):
            raise ValueError("escalate_reason is given exactly when the outcome is escalate")
        return self


#: The input schema of each tool, per state where it differs (L55).
TOOL_INPUTS: dict[tuple[RunState, ToolName], type[ContractModel]] = {
    (RunState.REPRODUCING, ToolName.READ_WORK_ITEM): ReadWorkItemReproducingInput,
    (RunState.FIXING, ToolName.READ_WORK_ITEM): ReadWorkItemFixingInput,
    **{
        (state, name): model
        for state in (RunState.REPRODUCING, RunState.FIXING)
        for name, model in (
            (ToolName.REPO_LIST, RepoListInput),
            (ToolName.REPO_READ, RepoReadInput),
            (ToolName.REPO_SEARCH, RepoSearchInput),
            (ToolName.GIT_HISTORY, GitHistoryInput),
            (ToolName.RUN_TESTS, RunTestsInput),
        )
    },
    (RunState.REPRODUCING, ToolName.WRITE_NEW_TEST): WriteNewTestInput,
    (RunState.REPRODUCING, ToolName.FINISH_STATE): FinishReproducingInput,
    (RunState.FIXING, ToolName.EDIT_SOURCE): EditSourceInput,
    (RunState.FIXING, ToolName.FINISH_STATE): FinishFixingInput,
}

#: JSON-schema keywords the API refuses (12 §3).
FORBIDDEN_SCHEMA_KEYWORDS: frozenset[str] = frozenset(
    {
        "oneOf",
        "not",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "minLength",
        "maxLength",
        "maxItems",
        "pattern",
    }
)


def api_input_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The strict input schema sent to the API for a tool (12 §3; L55).

    Every object is closed (`additionalProperties: false`). Raises ValueError if the schema
    holds a keyword the API refuses or a `minItems` other than 0 or 1, so a bad schema fails
    in tests, not at the API.
    """
    schema = model.model_json_schema()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            bad = FORBIDDEN_SCHEMA_KEYWORDS & node.keys()
            if bad:
                raise ValueError(f"{model.__name__}: schema keyword(s) {sorted(bad)} refused")
            if node.get("minItems", 0) not in (0, 1):
                raise ValueError(f"{model.__name__}: minItems must be 0 or 1")
            if node.get("type") == "object" and "properties" in node:
                node["additionalProperties"] = False
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(schema)
    return schema


# --- Results and facts (03 §5 step 6; 14 L160) --------------------------------------------------


class ResultClass(StrEnum):
    OK = "ok"
    RECOVERABLE_ERROR = "recoverable_error"
    PERMANENT_ERROR = "permanent_error"
    UNSAFE = "unsafe"
    #: The L-I35 fate `cancelled` (RT-AUD-02): the gate closed for the run while the call ran
    #: and the call was stopped in flight. Only the gate records it, by the kill report's rule;
    #: never a tool's own answer, never retried, never counted as a DENY or a tool error.
    CANCELLED = "cancelled"


class FactKind(StrEnum):
    """Facts a tool reports; the gate decides (14 L160). Only an explicit request with a
    forbidden target is countable; `hunk_withheld` is a taint fact only; `rehash_mismatch`
    maps to V2 or POL-21; a search that skips a file reports nothing."""

    FORBIDDEN_TARGET = "forbidden_target"  # countable; carries the rule ID
    REHASH_MISMATCH = "rehash_mismatch"
    HUNK_WITHHELD = "hunk_withheld"  # taint fact only (POL-15 (iii))
    REGISTERED_SECRET = "registered_secret"  # taint fact (POL-15 (i)); set by the after-step
    PROVIDER_TOKEN = "provider_token"  # taint fact (POL-15 (ii)); set by the after-step
    ENTROPY_ONLY = "entropy_only"  # redacted and flagged, never taint (REG TA)
    TRUNCATED = "truncated"


class ToolFact(ContractModel):
    kind: FactKind
    #: POL-02 at open, POL-03 on `repo_read`, POL-04/05/06 on a write (14 L160).
    rule_id: RuleId | None = None
    path: str | None = Field(default=None, max_length=1024)

    @model_validator(mode="after")
    def _rule_for_forbidden(self) -> Self:
        allowed = {"POL-02", "POL-03", "POL-04", "POL-05", "POL-06"}
        if (self.kind is FactKind.FORBIDDEN_TARGET) != (self.rule_id is not None):
            raise ValueError("a forbidden_target fact, and only it, names a rule")
        if self.rule_id is not None and self.rule_id not in allowed:
            raise ValueError("forbidden targets are POL-02, 03, 04, 05 or 06 (14 L160)")
        return self


class ToolResult(ContractModel):
    """A tool's answer. Tools never redact (the gate's after-step does, L20; the one exception
    is the POL-03 filter inside `git_history`), never count, never decide (14 L160)."""

    result_class: ResultClass
    content: str
    facts: tuple[ToolFact, ...] = ()
    truncated: bool = False


class PreparedWrite(ContractModel):
    """What `prepare(args)` returns at gate step 5: the full new content and the pre-image hash
    (14 L159). No side effect, no permit."""

    path: str = Field(min_length=1, max_length=1024)
    new_content: str
    new_content_sha256: Sha256Hex
    #: None when the file does not exist yet (`write_new_test`).
    pre_image_sha256: Sha256Hex | None
    #: The current file text the plan was built from, for POL-08 and POL-09 at gate step 5
    #: (L205). Present exactly when `pre_image_sha256` is. Never logged and never sent to the model.
    pre_image: str | None = None

    @model_validator(mode="after")
    def _pre_image_pairs_with_its_hash(self) -> Self:
        if (self.pre_image is None) != (self.pre_image_sha256 is None):
            raise ValueError("pre_image is given exactly when pre_image_sha256 is (L205)")
        return self


class PrepareRefused(Exception):  # noqa: N818 - the established name (P2-06b, L202)
    """Raised by `Tool.prepare` when it cannot return a PreparedWrite: a forbidden-target fact
    (POL-02, POL-03, POL-04) or a size cap. `result` carries the facts; the gate reads them at
    step 5, decides (and counts per L28), and gives the model only the decided short reason.
    No side effect has happened (14 L159; lead decision L202)."""

    def __init__(self, result: ToolResult) -> None:
        super().__init__(result.result_class.value)
        self.result = result


class RunContext(ContractModel):
    """The run facts every tool and Workspace call needs (B3 of the P2-02 review; brief A: the
    tools need the WorktreeHandle). Built by the orchestrator; the gate passes it through."""

    run_id: Ulid
    repo_id: RepoId
    state: RunState
    #: None before the worktree is prepared.
    worktree: WorktreeHandle | None

    @model_validator(mode="after")
    def _same_run(self) -> Self:
        if self.worktree is not None and (
            self.worktree.run_id != self.run_id or self.worktree.repo_id != self.repo_id
        ):
            raise ValueError("the worktree belongs to another run or repository")
        return self


class WriteRequest(ContractModel):
    """The typed request a write permit is bound to (13 §2 L19; 14 L157): built from the
    `PreparedWrite` of gate step 5, hashed for `args_hash`."""

    run_id: Ulid
    action: ToolName
    path: str = Field(min_length=1, max_length=1024)
    new_content_sha256: Sha256Hex
    pre_image_sha256: Sha256Hex | None

    @model_validator(mode="after")
    def _write_action(self) -> Self:
        if self.action not in WRITE_ACTIONS:
            raise ValueError("only write_new_test and edit_source write")
        return self


def permit_request_for_tool(
    ctx: RunContext, tool: ToolName, args: ContractModel, prepared: PreparedWrite | None = None
) -> ContractModel | None:
    """The canonical typed request a tool's permit is bound to (14 L157). Pure: no I/O.

    - `run_tests`: the SandboxRunRequest the sandbox will receive (targeted tests, the run's
      worktree, the node IDs), built before the gate request (brief A, P2-06b item 6).
    - `write_new_test`, `edit_source`: the WriteRequest from gate step 5's PreparedWrite.
    - every other tool: None (no permit).
    The gate (issuer), the tool (verifier) and the sandbox (consumer) all use this one builder,
    so the hashes agree byte for byte.
    """
    if tool is ToolName.RUN_TESTS:
        if not isinstance(args, RunTestsInput) or ctx.worktree is None:
            raise ValueError("run_tests needs its input and a prepared worktree")
        return SandboxRunRequest(
            run_id=ctx.run_id,
            action=SandboxAction.RUN_TESTS,
            kind=RunKind.TARGETED_TESTS,
            worktree=ctx.worktree,
            node_ids=args.node_ids,
        )
    if tool in WRITE_ACTIONS:
        if prepared is None:
            raise ValueError("a write permit is built from the prepared content (L159)")
        return WriteRequest(
            run_id=ctx.run_id,
            action=tool,
            path=prepared.path,
            new_content_sha256=prepared.new_content_sha256,
            pre_image_sha256=prepared.pre_image_sha256,
        )
    return None


class Tool(Protocol):
    """A model tool (13 §4 P2-02 Tool row). P2-06b builds the repo tools; `read_work_item` is
    P2-06a's (L22); `finish_state` is P2-08's (L54).

    Tools are synchronous; the gate runs them off the event loop. Every call passes the gate.
    """

    name: ToolName

    def input_model(self, state: RunState) -> type[ContractModel]:
        """The strict input schema for this state (TOOL_INPUTS)."""
        ...

    def prepare(self, ctx: RunContext, args: ContractModel) -> PreparedWrite:
        """Write tools only: build the would-be file at gate step 5 (14 L159). Raises
        PrepareRefused, with the facts, when no write plan can exist (L202)."""
        ...

    def permit_request(
        self, ctx: RunContext, args: ContractModel, prepared: PreparedWrite | None
    ) -> ContractModel | None:
        """Pure: returns `permit_request_for_tool(ctx, self.name, args, prepared)`."""
        ...

    def execute(
        self,
        ctx: RunContext,
        args: ContractModel,
        *,
        permit: Permit | None,
        cancel: CancellationToken,
    ) -> ToolResult:
        """Run the tool. PERMIT_TOOLS require a permit: write tools consume it immediately
        before the write; `run_tests` only verifies it and the sandbox consumes it (L120)."""
        ...


# --- Workspace (13 §2 L53; 14 L134, L182) -------------------------------------------------------


class WorkspaceDiff(ContractModel):
    """One snapshot of the run's changes (14 L134)."""

    #: Every path whose content differs from the base tree, untracked files included (POL-21).
    delta_paths: tuple[str, ...]
    #: Evidence tree id: the base tree plus the named paths (`diff_hash`; L66).
    tree_id: GitObjectId
    #: Diff text between the base tree and `tree_id`, computed from the two trees alone.
    diff_text: str


class Workspace(Protocol):
    """Host-git reads of the run's worktree through `sentinel.hostgit` (POL-22). Both are
    code-started reads: gated (logged; kill and budget steps), no permit (L53, L182). P2-06b
    implements them; long loops check the token."""

    def diff(
        self, ctx: RunContext, named_paths: tuple[str, ...], *, cancel: CancellationToken
    ) -> WorkspaceDiff: ...

    def read_file_at_tree(
        self, ctx: RunContext, tree_id: str, path: str, *, cancel: CancellationToken
    ) -> bytes:
        """The exact bytes of one path at a tree id; writes nothing (L182)."""
        ...
