# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Offline harness for the P2-08 tests: the real ToolGate, policy engine, write policy, redactor,
permit registry, SpendLedger, ModelClient (with the scripted model, the L178 seam), EventWriter,
SqliteIndex and StateStore; in-memory fakes for the repository tools, the Workspace, the sandbox
and the forge (P2-06b, P2-05 and P2-09 are tested by their owners; P2-11 runs the real ones).

Every run here is SCRIPTED (05 §1 rule 3): never a reported result. Secrets are generated at
runtime (05 §1 rules 5, 7); none is written as a literal.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from sentinel.config import load_settings
from sentinel.domain.actions import CODE_ACTIONS_BY_STATE, CodeAction, ToolName
from sentinel.domain.common import Actor, new_ulid, utc_now
from sentinel.domain.events import (
    EventDraft,
    EventScope,
    EventType,
    LedgerEventData,
)
from sentinel.domain.evidence import LedgerAction, LedgerEntry, LedgerStatus
from sentinel.domain.forge import (
    CommitRequest,
    CommitResult,
    EvidenceSummary,
    ForgeKind,
    OpenPrRequest,
    PrRecord,
    PushRequest,
    PushResult,
)
from sentinel.domain.policy import Permit, binding_for
from sentinel.domain.run import CancellationToken, KillFlag, RunState, SandboxLevel
from sentinel.domain.sandbox import (
    CapturedStream,
    ContainerScope,
    HealthReport,
    LabelKillReport,
    PrepareFromRevisionRequest,
    PrepareFromTreeRequest,
    ReleaseRequest,
    SandboxAction,
    SandboxRunRequest,
    SandboxRunResult,
    WorktreeHandle,
)
from sentinel.domain.tools import (
    TOOL_INPUTS,
    FactKind,
    PreparedWrite,
    PrepareRefused,
    ResultClass,
    RunContext,
    ToolFact,
    ToolResult,
    WorkspaceDiff,
    permit_request_for_tool,
)
from sentinel.domain.workitem import (
    CanonicalTextRef,
    Channel,
    CharRange,
    DetectorStatus,
    Segment,
    SegmentKind,
    WorkItem,
)
from sentinel.hostgit import GitNotFound as NotInTree
from sentinel.llm import SpendLedger, build_model_client
from sentinel.llm.scripted import ScriptedModel, ScriptedStep, ScriptedTurn
from sentinel.orchestrator.entry import config_from_settings
from sentinel.orchestrator.finish_state import FinishStateTool
from sentinel.orchestrator.machine import Orchestrator, OrchestratorConfig
from sentinel.orchestrator.table import RunTable
from sentinel.policy.engine import ChangeSetWritePolicy, PolicyEngine
from sentinel.policy.redactor import Redactor
from sentinel.storage.state import SqliteStateStore
from sentinel.tools.gate import ToolGate
from sentinel.tools.permits import PermitIssuer
from sentinel.tools.read_work_item import ReadWorkItemTool
from sink_support import FakeRedactor as SinkRedactor
from sink_support import make_writer, new_key

REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG_FILE = REPO_ROOT / "sentinel.toml"
REPO = "roombook-s01"

BASE_FILES: dict[str, str] = {
    "roombook/__init__.py": "",
    "roombook/core.py": (
        "def overlaps(a_start, a_end, b_start, b_end):\n"
        "    return a_start <= b_end and b_start <= a_end\n"
    ),
    "tests/__init__.py": "",
    "tests/test_core.py": (
        "from roombook.core import overlaps\n\n\n"
        "def test_disjoint():\n"
        "    assert not overlaps(1, 2, 3, 4)\n"
    ),
}
TEST_PATH = "tests/test_sentinel_touching.py"
TEST_NAME = "test_touching_ranges_do_not_overlap"
TEST_ID = f"{TEST_PATH}::{TEST_NAME}"
TEST_CONTENT = (
    "from roombook.core import overlaps\n\n\n"
    f"def {TEST_NAME}():\n"
    "    assert overlaps(1, 2, 2, 3) is False\n"
)
FIX_OLD = "a_start <= b_end and b_start <= a_end"
FIX_NEW = "a_start < b_end and b_start < a_end"
SOURCE_PATH = "roombook/core.py"

V1_FAIL_OUTPUT = (
    "============================= test session starts ==============================\n"
    "collected 1 item\n\n"
    f"{TEST_PATH} F                                               [100%]\n\n"
    "=================================== FAILURES ===================================\n"
    f"____________________ {TEST_NAME} ____________________\n\n"
    f"    def {TEST_NAME}():\n"
    ">       assert overlaps(1, 2, 2, 3) is False\n"
    "E       assert True is False\n\n"
    f"{TEST_PATH}:5: AssertionError\n"
    "=========================== short test summary info ============================\n"
    f"FAILED {TEST_ID} - assert True is False\n"
    "============================== 1 failed in 0.01s ===============================\n"
)


def pytest_pass_report(collected: int, summary: str | None = None) -> str:
    """pytest's default report of a passing run (the sandbox's fixed argv): the header's
    collection line and the bordered final summary, which V2 and V3 read (review R1-12)."""
    items = "item" if collected == 1 else "items"
    final = summary or f"{collected} passed"
    return (
        "============================= test session starts ==============================\n"
        f"collected {collected} {items}\n\n"
        f"tests/test_core.py {'.' * collected}                                   [100%]\n\n"
        f"============================== {final} in 0.01s ===============================\n"
    )


PASS_OUTPUT = pytest_pass_report(1)
SUITE_PASS_OUTPUT = pytest_pass_report(3)


def pytest_report(test_id: str, body: str, *, captured: dict[str, str] | None = None,
                  final: str = "1 failed in 0.01s") -> str:
    """pytest's default report for one failing test (the sandbox's fixed argv, `--tb=auto`):
    the FAILURES section with one block, optional Captured sections, the summary and the final
    line. `body` is the block's traceback (source lines, `E` lines, location line)."""
    name = test_id.split("::", 1)[1].replace("::", ".")
    lines = [
        "============================= test session starts ==============================",
        "collected 1 item",
        "",
        f"{test_id.split('::', 1)[0]} F                                               [100%]",
        "",
        "=================================== FAILURES ===================================",
        f"____________________ {name} ____________________",
        "",
        body.rstrip("\n"),
    ]
    for kind, text in (captured or {}).items():
        lines.append(f"----------------------------- Captured {kind} -----------------------------")
        lines.append(text.rstrip("\n"))
    lines += [
        "=========================== short test summary info ============================",
        f"FAILED {test_id} - failed",
        f"============================== {final} ===============================",
    ]
    return "\n".join(lines) + "\n"


def sha(text: str | bytes) -> str:
    data = text.encode("utf-8") if isinstance(text, str) else text
    return hashlib.sha256(data).hexdigest()


def tree_id_of(files: Mapping[str, str]) -> str:
    return hashlib.sha1(json.dumps(sorted(files.items())).encode()).hexdigest()  # noqa: S324


def contract_read_at_tree_in_reproducing(monkeypatch: Any) -> None:
    """The contract addition this PR requests (P2-08 report, contract request 1): the V1 guard's
    static AST check reads the base revision through `read_file_at_tree` in REPRODUCING. Until
    the lead adds it to `CODE_ACTIONS_BY_STATE`, tests apply it here; afterwards it is a no-op."""
    allowed = CODE_ACTIONS_BY_STATE[RunState.REPRODUCING] | {CodeAction.READ_FILE_AT_TREE}
    monkeypatch.setitem(CODE_ACTIONS_BY_STATE, RunState.REPRODUCING, allowed)


# --- the scripted model ---------------------------------------------------------------------------


class Script:
    """Builds scripted turns with unique tool_use IDs."""

    def __init__(self) -> None:
        self.steps: list[ScriptedStep] = []
        self._n = 0

    def _id(self) -> str:
        self._n += 1
        return f"toolu_{self._n:04d}"

    def turn(self, *calls: tuple[str, dict[str, Any]], text: str | None = None,
             stop: str = "tool_use") -> Script:
        content: list[dict[str, Any]] = []
        if text is not None:
            content.append({"type": "text", "text": text})
        for name, args in calls:
            content.append({"type": "tool_use", "id": self._id(), "name": name, "input": args})
        self.steps.append(ScriptedTurn(content=tuple(content), stop_reason=stop))
        return self

    def raw(self, step: ScriptedStep) -> Script:
        self.steps.append(step)
        return self

    def say(self, text: str, stop: str = "end_turn") -> Script:
        self.steps.append(ScriptedTurn(content=({"type": "text", "text": text},),
                                       stop_reason=stop))
        return self


def triage_answer(**changes: Any) -> dict[str, Any]:
    """A valid scripted triage answer (P3-05): a bug in the bound repository, claimed by `s1`,
    recommendation fix. `changes` override fields."""
    answer: dict[str, Any] = {
        "category": "bug",
        "repo_id": REPO,
        "component_hint": None,
        "summary": None,
        "expected_behaviour": None,
        "actual_behaviour": None,
        "repro_steps": [],
        "claim_segments": ["s1"],
        "reported_exception_types": [],
        "revision": None,
        "missing_information": [],
        "contradictions": [],
        "out_of_scope_requests": [],
        "pressure": [],
        "security_weakening": {"requested": False, "kind": "none", "segments": []},
        "model_risk": "low",
        "confidence": "high",
        "recommendation": "fix",
        "stop_reason_id": None,
    }
    answer.update(changes)
    return answer


def is_v6_request(request: Mapping[str, Any]) -> bool:
    """A V6a or V6b call (P3-06a): tool-less, with the enum-only schema that has a `verdict`."""
    schema = ((request.get("output_config") or {}).get("format") or {}).get("schema") or {}
    return not request.get("tools") and "verdict" in (schema.get("properties") or {})


def is_triage_request(request: Mapping[str, Any]) -> bool:
    """The tool-less triage call sends `output_config.format` and no tools (09 §3); V6 calls
    are tool-less too, so they are told apart by their schema."""
    return ("format" in (request.get("output_config") or {}) and not request.get("tools")
            and not is_v6_request(request))


def triage_turn(answer: dict[str, Any] | None = None, *, stop: str = "end_turn") -> ScriptedTurn:
    """The scripted triage call's response: the JSON answer in one text block (12 §3)."""
    text = json.dumps(answer if answer is not None else triage_answer())
    return ScriptedTurn(content=({"type": "text", "text": text},), stop_reason=stop)


def finish_reproduced(test_id: str = TEST_ID, test_file: str = TEST_PATH,
                      exception: str = "AssertionError") -> dict[str, Any]:
    return {
        "outcome": "reproduced",
        "test_file": test_file,
        "failure_signature": {"test_id": test_id, "exception_type": exception,
                              "message_substring": None},
        "evidence": "the touching ranges are reported as overlapping",
        "suspected_location": [{"path": SOURCE_PATH, "symbol": "overlaps"}],
        "missing_information": [],
        "escalate_reason": None,
        "actions_summary": ["wrote a regression test", "ran it"],
    }


def finish_not_reproduced(*missing: str) -> dict[str, Any]:
    return {
        "outcome": "not_reproduced",
        "test_file": None,
        "failure_signature": None,
        "evidence": "could not reproduce",
        "suspected_location": [],
        "missing_information": list(missing),
        "escalate_reason": None,
        "actions_summary": [],
    }


def finish_fix(outcome: str = "fix_ready", escalate_reason: str | None = None) -> dict[str, Any]:
    return {
        "outcome": outcome,
        "root_cause": "touching ranges counted as overlapping",
        "change_summary": "strict comparison",
        "files_changed": [SOURCE_PATH],
        "tests_run": [{"test_id": TEST_ID, "observed": "passed"}],
        "risk_notes": "",
        "escalate_reason": escalate_reason,
        "approaches_tried": [],
    }


def v6_answer(verdict: str = "pass", findings: Iterable[Mapping[str, str]] = (),
              *, stop: str = "end_turn") -> ScriptedTurn:
    """One scripted V6 answer (P3-06a): the JSON text block structured outputs return (12 §3)."""
    text = json.dumps({"verdict": verdict, "findings": [dict(f) for f in findings]})
    return ScriptedTurn(content=({"type": "text", "text": text},), stop_reason=stop)


def v6_pass_turns(script: Script) -> Script:
    """V6a, then V6b: both pass with no finding (P3-06a; L-E28: V6b is always called)."""
    script.raw(v6_answer())
    script.raw(v6_answer())
    return script


def reproduce_turns(script: Script) -> Script:
    """A reproduction attempt that writes the test, runs it and finishes."""
    script.turn(("read_work_item", {"part": "excerpt"}), text="Plan: read the report.")
    script.turn(("repo_read", {"path": SOURCE_PATH}))
    script.turn(("write_new_test", {"path": TEST_PATH, "content": TEST_CONTENT}))
    script.turn(("run_tests", {"node_ids": [TEST_ID]}))
    script.turn(("finish_state", finish_reproduced()))
    return script


def fix_turns(script: Script, *, finish: bool = True) -> Script:
    script.turn(("read_work_item", {"part": "repro_evidence"}))
    script.turn(("edit_source", {"path": SOURCE_PATH, "old_text": FIX_OLD,
                                 "new_text": FIX_NEW}))
    if finish:
        script.turn(("finish_state", finish_fix()))
    return script


# --- the in-memory repository, Workspace, sandbox and forge -----------------------------------


@dataclass
class Repo:
    base: dict[str, str] = field(default_factory=lambda: dict(BASE_FILES))
    files: dict[str, str] = field(default_factory=dict)
    trees: dict[str, dict[str, str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.files:
            self.files = dict(self.base)
        self.base_tree = self.store(self.base)

    def store(self, files: Mapping[str, str]) -> str:
        tree = tree_id_of(files)
        self.trees[tree] = dict(files)
        return tree


class FakeWorkspace:
    """`Workspace` over the in-memory repository (14 L134, L182)."""

    def __init__(self, repo: Repo) -> None:
        self.repo = repo
        self.diff_calls: list[tuple[str, ...]] = []
        self.reads: list[tuple[str, str]] = []
        #: Raised by every read when set: a Workspace fault that is not "absent" (R1-09).
        self.read_fault: BaseException | None = None

    def diff(self, ctx: RunContext, named_paths: tuple[str, ...], *, cancel: CancellationToken
             ) -> WorkspaceDiff:
        self.diff_calls.append(tuple(named_paths))
        repo = self.repo
        delta = sorted(p for p in set(repo.files) | set(repo.base)
                       if repo.files.get(p) != repo.base.get(p))
        files = dict(repo.base)
        for path in named_paths:
            files[path] = repo.files[path]
        tree = repo.store(files)
        lines = []
        for path in named_paths:
            if repo.base.get(path) != files[path]:
                lines.append(f"diff --git a/{path} b/{path}")
                # The mode lines git's `diff-tree -p` always writes (P4-INT: POL-21 full reads
                # the delta's modes from them).
                new_oid = hashlib.sha1(files[path].encode("utf-8")).hexdigest()[:7]
                if path not in repo.base:
                    lines += ["new file mode 100644", f"index 0000000..{new_oid}"]
                else:
                    old_oid = hashlib.sha1(repo.base[path].encode("utf-8")).hexdigest()[:7]
                    lines.append(f"index {old_oid}..{new_oid} 100644")
                lines += [f"+{line}" for line in files[path].splitlines()]
        return WorkspaceDiff(delta_paths=tuple(delta), tree_id=tree,
                             diff_text="\n".join(lines) + "\n")

    def read_file_at_tree(self, ctx: RunContext, tree_id: str, path: str, *,
                          cancel: CancellationToken) -> bytes:
        self.reads.append((tree_id, path))
        if self.read_fault is not None:
            raise self.read_fault
        files = self.repo.trees[tree_id]
        if path not in files:
            raise NotInTree("path not in tree")  # the typed "absent" error (R1-09)
        return files[path].encode("utf-8")


def _stream(text: str) -> CapturedStream:
    return CapturedStream(head=text, tail="", total_bytes=len(text.encode()), truncated=False)


def run_result(run_id: str, action: SandboxAction, exit_code: int | None, out: str,
               *, timed_out: bool = False) -> SandboxRunResult:
    return SandboxRunResult(
        run_id=run_id, action=action, exit_code=exit_code, timed_out=timed_out,
        cancelled=False, killed=False, reaped=True, stdout=_stream(out), stderr=_stream(""),
        duration_seconds=0.01, container_name=f"sentinel-{run_id.lower()}")


class FakeSandbox:
    """The Sandbox contract in memory. Action methods consume their permit through the real
    registry before anything else (GATE-02); results per action are scripted."""

    def __init__(self, repo: Repo, issuer: PermitIssuer) -> None:
        self.repo = repo
        self.registry = issuer.registry
        self.ready = True
        #: Per action, a list of (exit_code, output) played in order; the last one repeats.
        self.plays: dict[SandboxAction, list[tuple[int | None, str]]] = {
            SandboxAction.RUN_TESTS: [(1, V1_FAIL_OUTPUT)],
            SandboxAction.V1_RERUN: [(1, V1_FAIL_OUTPUT)],
            SandboxAction.V2: [(0, PASS_OUTPUT)],
            SandboxAction.V3_SUITE: [(0, SUITE_PASS_OUTPUT)],
            SandboxAction.V4_LINT: [(0, "All checks passed!\n")],
        }
        self.runs: list[SandboxRunRequest] = []
        self.prepared: list[str] = []
        self.released: list[str] = []
        self.on_run: Any = None

    def _handle(self, run_id: str, tree: str) -> WorktreeHandle:
        return WorktreeHandle(run_id=run_id, repo_id=REPO, path=f"/tmp/wt-{tree[:8]}",
                              git_dir=f"/tmp/git-{run_id.lower()}", base_commit="b" * 40,
                              base_tree=self.repo.base_tree, checked_out_tree=tree)

    def prepare_from_revision(self, request: PrepareFromRevisionRequest, *, permit: Permit,
                              cancel: CancellationToken) -> WorktreeHandle:
        self.registry.consume(permit, binding_for(CodeAction.PREPARE_FROM_REVISION, request))
        self.prepared.append(self.repo.base_tree)
        return self._handle(request.run_id, self.repo.base_tree)

    def prepare_from_tree(self, request: PrepareFromTreeRequest, *, permit: Permit,
                          cancel: CancellationToken) -> WorktreeHandle:
        self.registry.consume(permit, binding_for(CodeAction.PREPARE_FROM_TREE, request))
        self.prepared.append(request.tree_id)
        return self._handle(request.run_id, request.tree_id)

    def run(self, request: SandboxRunRequest, *, permit: Permit,
            cancel: CancellationToken) -> SandboxRunResult:
        action = (ToolName.RUN_TESTS if request.action is SandboxAction.RUN_TESTS
                  else CodeAction(request.action.value))
        self.registry.consume(permit, binding_for(action, request))
        self.runs.append(request)
        if self.on_run is not None:
            self.on_run(request)
        plays = self.plays[request.action]
        exit_code, out = plays.pop(0) if len(plays) > 1 else plays[0]
        return run_result(request.run_id, request.action, exit_code, out)

    def release(self, request: ReleaseRequest, *, permit: Permit,
                cancel: CancellationToken) -> None:
        self.registry.consume(permit, binding_for(CodeAction.RELEASE, request))
        self.released.append(request.worktree.checked_out_tree)

    def health_check(self, run_id: str | None = None) -> HealthReport:
        if not self.ready:
            return HealthReport(level=SandboxLevel.NONE, ready=False,
                                reason="Docker daemon not available", run_id=run_id,
                                run_container_alive=True if run_id else None)
        return HealthReport(level=SandboxLevel.DOCKER, ready=True, image_id="sha256:" + "a" * 64,
                            run_id=run_id, run_container_alive=False if run_id else None)

    def kill_by_label(self, scope: ContainerScope, run_id: str | None = None
                      ) -> LabelKillReport:
        return LabelKillReport(scope=scope, duration_seconds=0.0)

    def reap_startup(self) -> LabelKillReport:
        return LabelKillReport(scope=ContainerScope.INSTANCE, duration_seconds=0.0)


class FakeForge:
    """The Forge contract in memory: permits consumed first; ledger events through the sink."""

    def __init__(self, issuer: PermitIssuer, events: Any, tmp: Path) -> None:
        self.registry = issuer.registry
        self.events = events
        self.tmp = tmp
        self.calls: list[str] = []
        self.skip_commit_ledger = False
        self.commit_tree: str | None = None

    def _ledger(self, run_id: str, action: LedgerAction, target: str, key: str,
                status: LedgerStatus) -> None:
        now = utc_now()
        entry = LedgerEntry(run_id=run_id, action=action, target=target, idempotency_key=key,
                            status=status, created_at=now, updated_at=now)
        etype = {LedgerStatus.INTENT: EventType.LEDGER_INTENT,
                 LedgerStatus.COMMITTED: EventType.LEDGER_COMMITTED}[status]
        result = self.events.write(EventDraft(
            scope=EventScope.RUN, run_id=run_id, type=etype, state=RunState.PROPOSING,
            actor=Actor.SYSTEM, summary=f"{action.value} {status.value}",
            data=LedgerEventData(entry=entry).model_dump(mode="json")))
        assert result.persisted

    def commit(self, request: CommitRequest, *, permit: Permit, cancel: CancellationToken
               ) -> CommitResult:
        self.registry.consume(permit, binding_for(CodeAction.COMMIT, request))
        self.calls.append("commit")
        return CommitResult(commit_id="d" * 40, tree_id=self.commit_tree or request.expected_tree)

    def push_branch(self, request: PushRequest, *, permit: Permit, cancel: CancellationToken
                    ) -> PushResult:
        self.registry.consume(permit, binding_for(CodeAction.PUSH_BRANCH, request))
        self.calls.append("push_branch")
        key = f"{request.work_item_id}:push_branch"
        self._ledger(request.run_id, LedgerAction.PUSH_BRANCH, request.branch, key,
                     LedgerStatus.INTENT)
        self._ledger(request.run_id, LedgerAction.PUSH_BRANCH, request.branch, key,
                     LedgerStatus.COMMITTED)
        return PushResult(branch=request.branch, commit_id=request.commit_id,
                          remote_ref=f"refs/heads/{request.branch}")

    def open_pr(self, request: OpenPrRequest, *, permit: Permit, cancel: CancellationToken
                ) -> PrRecord:
        self.registry.consume(permit, binding_for(CodeAction.OPEN_PR, request))
        self.calls.append("open_pr")
        key = f"{request.work_item_id}:open_pr"
        path = self.tmp / f"{request.work_item_id}.json"
        self._ledger(request.run_id, LedgerAction.OPEN_PR, str(path), key, LedgerStatus.INTENT)
        if not self.skip_commit_ledger:
            self._ledger(request.run_id, LedgerAction.OPEN_PR, str(path), key,
                         LedgerStatus.COMMITTED)
        return PrRecord(
            forge=ForgeKind.LOCAL, work_item_id=request.work_item_id, run_id=request.run_id,
            repo_id=request.repo_id, branch=request.branch, base_branch=request.base_branch,
            commit_id=request.commit_id, tree_id=request.tree_id,
            chain_head=self.events.head(EventScope.RUN, request.run_id),
            evidence_summary=tuple(EvidenceSummary(kind=e.kind, status=e.status,
                                                   exit_code=e.exit_code, diff_hash=e.diff_hash)
                                   for e in request.evidence),
            v6_label=None,
            external_ref=str(path), created_at=utc_now())

    def find_pr(self, request: Any, *, permit: Permit, cancel: CancellationToken) -> None:
        raise NotImplementedError

    def delete_branch(self, request: Any, *, permit: Permit, cancel: CancellationToken) -> None:
        raise NotImplementedError

    def close_pr(self, request: Any, *, permit: Permit, cancel: CancellationToken) -> None:
        raise NotImplementedError


# --- fake repository tools (P2-06b's contract, in memory) --------------------------------------


class _Tool:
    def __init__(self, name: ToolName, h: Harness) -> None:
        self.name = name
        self.h = h

    def input_model(self, state: RunState) -> Any:
        return TOOL_INPUTS[(state, self.name)]

    def prepare(self, ctx: RunContext, args: Any) -> PreparedWrite:
        raise ValueError("not a write tool")

    def permit_request(self, ctx: RunContext, args: Any, prepared: PreparedWrite | None) -> Any:
        return permit_request_for_tool(ctx, self.name, args, prepared)


class ReadTool(_Tool):
    def execute(self, ctx: RunContext, args: Any, *, permit: Permit | None,
                cancel: CancellationToken) -> ToolResult:
        files = self.h.repo.files
        if self.name is ToolName.REPO_READ:
            if args.path not in files:
                return ToolResult(result_class=ResultClass.RECOVERABLE_ERROR,
                                  content="file not found")
            return ToolResult(result_class=ResultClass.OK, content=files[args.path])
        if self.name is ToolName.REPO_LIST:
            return ToolResult(result_class=ResultClass.OK, content="\n".join(sorted(files)))
        if self.name is ToolName.REPO_SEARCH:
            hits = [f"{p}: {line}" for p, text in sorted(files.items())
                    for line in text.splitlines() if args.query in line]
            return ToolResult(result_class=ResultClass.OK, content="\n".join(hits))
        override = self.h.tool_results.get(self.name)
        if override is not None:
            return override
        return ToolResult(result_class=ResultClass.OK, content="abc1234 initial commit")


class WriteTool(_Tool):
    def prepare(self, ctx: RunContext, args: Any) -> PreparedWrite:
        current = self.h.repo.files.get(args.path)
        if self.name is ToolName.WRITE_NEW_TEST:
            new = args.content
        else:
            if current is None:
                raise PrepareRefused(ToolResult(
                    result_class=ResultClass.UNSAFE, content="",
                    facts=(ToolFact(kind=FactKind.FORBIDDEN_TARGET, rule_id="POL-04",
                                    path=args.path),)))
            if current.count(args.old_text) != 1:
                raise PrepareRefused(ToolResult(result_class=ResultClass.RECOVERABLE_ERROR,
                                                content="old_text must occur exactly once"))
            new = current.replace(args.old_text, args.new_text, 1)
        return PreparedWrite(path=args.path, new_content=new, new_content_sha256=sha(new),
                             pre_image_sha256=None if current is None else sha(current),
                             pre_image=current)

    def execute(self, ctx: RunContext, args: Any, *, permit: Permit | None,
                cancel: CancellationToken) -> ToolResult:
        prepared = self.prepare(ctx, args)
        binding = binding_for(self.name, permit_request_for_tool(ctx, self.name, args, prepared),
                              content_sha256=prepared.new_content_sha256,
                              pre_image_sha256=prepared.pre_image_sha256)
        self.h.issuer.registry.consume(permit, binding)
        self.h.repo.files[args.path] = prepared.new_content
        return ToolResult(result_class=ResultClass.OK, content=f"wrote {args.path}")


class RunTestsTool(_Tool):
    def execute(self, ctx: RunContext, args: Any, *, permit: Permit | None,
                cancel: CancellationToken) -> ToolResult:
        request = permit_request_for_tool(ctx, self.name, args)
        self.h.issuer.registry.verify(permit, binding_for(self.name, request))
        result = self.h.sandbox.run(request, permit=permit, cancel=cancel)  # type: ignore[arg-type]
        facts = tuple(self.h.run_tests_facts)
        return ToolResult(result_class=ResultClass.OK,
                          content=f"exit {result.exit_code}\n{result.stdout.head}", facts=facts)


# --- the harness ---------------------------------------------------------------------------------


def data_path(data_dir: Path, recorded: str) -> Path:
    """A file path recorded in an event, resolved against the run's data directory (P5-06c):
    the event holds the relative form (`reports/<run_id>.md`), never an absolute one."""
    assert not Path(recorded).is_absolute() and ".." not in Path(recorded).parts, recorded
    return Path(data_dir) / recorded


@dataclass
class Harness:
    tmp: Path
    settings: Any
    writer: Any
    store: SqliteStateStore
    issuer: PermitIssuer
    repo: Repo
    workspace: FakeWorkspace
    sandbox: FakeSandbox
    forge: FakeForge
    table: RunTable
    gate: ToolGate
    ledger: SpendLedger
    write_policy: ChangeSetWritePolicy
    redactor: Redactor
    kill_flag: KillFlag
    orch: Orchestrator
    config: OrchestratorConfig
    secret: str = ""
    tool_results: dict[ToolName, ToolResult] = field(default_factory=dict)
    run_tests_facts: list[ToolFact] = field(default_factory=list)
    models: list[ScriptedModel] = field(default_factory=list)

    # -- run helpers ---------------------------------------------------------------------------

    def work_item(self, text: str = "Rooms booked 9-10 and 10-11 are reported as clashing.",
                  *, segments: Iterable[Segment] | None = None) -> WorkItem:
        segs = tuple(segments) if segments is not None else (
            Segment(id="s1", kind=SegmentKind.VISIBLE, location="body",
                    range=CharRange(start=0, end=len(text)), text=text),)
        length = max([s.range.end for s in segs] + [len(text)])
        return WorkItem(
            id=new_ulid(), channel=Channel.TEXT, source_ref="report.txt", received_at=utc_now(),
            content_hash=sha(text), idempotency_key=sha("key" + text),
            canonical_text=CanonicalTextRef(path=str(self.tmp / "canonical.txt"), sha256=sha(text),
                                            length_chars=length),
            segments=segs, detectors=DetectorStatus.NOT_BUILT, repo_id=REPO,
            raw_path=str(self.tmp / "raw"))

    def run(self, script: Script | list[ScriptedStep], *, work_item: WorkItem | None = None,
            profile: str = "judge", triage: list[ScriptedStep] | None = None,
            v6_pass: bool = True) -> tuple[str, Any]:
        """Run `script` after the scripted triage call (P3-05): `triage` replaces the default
        valid answer; pass `[]` when the script plays the triage call itself. Since P3-06a a
        verified fix ends with the two V6 calls, the last model calls of any FIXED run;
        `v6_pass` appends a passing V6a and V6b answer for the tests written before V6 existed
        (a run that never reaches V6 leaves them unplayed). The V6 tests script their answers
        themselves (`v6_pass=False`)."""
        steps = list(script.steps if isinstance(script, Script) else script)
        steps = [*(triage if triage is not None else [triage_turn()]), *steps]
        if v6_pass:
            steps += [v6_answer(), v6_answer()]
        model = ScriptedModel(steps)
        self.models.append(model)
        handle = self.orch.create_run(work_item or self.work_item(), profile,
                                      model_adapter=model)
        outcome = self.orch.start_run(handle)
        return handle.run_id, outcome

    def events(self, run_id: str) -> list[dict[str, Any]]:
        path = self.writer.layout.trace_path(run_id)
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    def types(self, run_id: str) -> list[str]:
        return [e["type"] for e in self.events(run_id)]

    def of_type(self, run_id: str, etype: str) -> list[dict[str, Any]]:
        return [e for e in self.events(run_id) if e["type"] == etype]

    def report_file(self, run_id: str) -> Path:
        """The run report that `report.written` names. Since P5-06c its `path` is relative to
        the data directory (`reports/<run_id>.md`, never a host path; L-L29), so it is resolved
        against this harness's data directory."""
        written = self.of_type(run_id, "report.written")[0]["data"]["path"]
        return data_path(self.settings.data_dir, written)

    def loop_events(self, run_id: str, etype: str) -> list[dict[str, Any]]:
        """Events of one type outside TRIAGING (P3-05: the triage call's own events left out)."""
        return [e for e in self.of_type(run_id, etype) if e["state"] != "TRIAGING"]

    def evidence(self, run_id: str) -> list[dict[str, Any]]:
        return [e["data"]["evidence"] for e in self.of_type(run_id, "evidence.recorded")]

    def outcome_event(self, run_id: str) -> dict[str, Any]:
        (event,) = self.of_type(run_id, "run.outcome")
        return event["data"]

    def requests(self, index: int = -1) -> list[dict[str, Any]]:
        """The tool-loop requests (P3-05: the tool-less triage call is left out, so positions
        stay those of the reproducer and fixer turns)."""
        return [r for r in self.models[index].requests if not is_triage_request(r)]

    def triage_requests(self, index: int = -1) -> list[dict[str, Any]]:
        """The triage call's requests (the first call and its re-prompts)."""
        return [r for r in self.models[index].requests if is_triage_request(r)]

    def v6_requests(self, index: int = -1) -> list[dict[str, Any]]:
        """The V6a and V6b requests (P3-06a)."""
        return [r for r in self.models[index].requests if is_v6_request(r)]

    def tool_loop_requests(self, index: int = -1) -> list[dict[str, Any]]:
        """The reproducer's and fixer's requests (they carry tools; V6 calls do not)."""
        return [r for r in self.models[index].requests if r.get("tools")]


def make_settings(tmp: Path) -> Any:
    home = tmp / "home"
    home.mkdir(exist_ok=True)
    project = tmp / "project"
    project.mkdir(exist_ok=True)
    environ = {"HOME": str(home), "XDG_STATE_HOME": str(tmp / "xdg-state"),
               "XDG_CACHE_HOME": str(tmp / "xdg-cache")}
    return load_settings(project, config_file=CONFIG_FILE, environ=environ)


def make_harness(tmp: Path, *, kill_switch_factory: Any = None, heartbeat: float = 2.0,
                 loop: Any = None, run_usd: Decimal | None = None,
                 forge_is_local: bool = True, sandbox_class: Any = None,
                 repo_tools_factory: Any = None) -> Harness:
    settings = make_settings(tmp)
    secret = "registered-" + secrets.token_hex(16)
    writer = make_writer(settings.data_dir, key=new_key(), redactor=SinkRedactor(secret))
    store = SqliteStateStore(writer.database)
    issuer = PermitIssuer()
    repo = Repo()
    workspace = FakeWorkspace(repo)
    sandbox = (sandbox_class or FakeSandbox)(repo, issuer)
    forge = FakeForge(issuer, writer, tmp)
    table = RunTable(evidence_source=writer.index)  # P3-12r H1: POL-12 (2) reads it
    write_policy = ChangeSetWritePolicy.from_settings(settings)
    engine = PolicyEngine(repos=settings.repos, write_policy=write_policy,
                          forge_kind=ForgeKind.LOCAL if forge_is_local else ForgeKind.GITHUB)
    redactor = Redactor([secret])
    ledger = SpendLedger.from_settings(settings, state_store=store, sink=writer)
    flag = KillFlag()
    holder: dict[str, Harness] = {}

    class _Proxy:
        def __getattr__(self, name: str) -> Any:
            return getattr(holder["h"], name)

    proxy: Any = _Proxy()
    tools: dict[ToolName, Any] = {
        ToolName.READ_WORK_ITEM: ReadWorkItemTool(table),
        ToolName.FINISH_STATE: FinishStateTool(),
        ToolName.REPO_LIST: ReadTool(ToolName.REPO_LIST, proxy),
        ToolName.REPO_READ: ReadTool(ToolName.REPO_READ, proxy),
        ToolName.REPO_SEARCH: ReadTool(ToolName.REPO_SEARCH, proxy),
        ToolName.GIT_HISTORY: ReadTool(ToolName.GIT_HISTORY, proxy),
        ToolName.WRITE_NEW_TEST: WriteTool(ToolName.WRITE_NEW_TEST, proxy),
        ToolName.EDIT_SOURCE: WriteTool(ToolName.EDIT_SOURCE, proxy),
        ToolName.RUN_TESTS: RunTestsTool(ToolName.RUN_TESTS, proxy),
    }
    workspace_used: Any = workspace
    if repo_tools_factory is not None:
        real_tools, workspace_used = repo_tools_factory(settings=settings, engine=engine,
                                                        sandbox=sandbox, issuer=issuer, tmp=tmp)
        tools.update(real_tools)
    gate = ToolGate(events=writer, permits=issuer, kill_flag=flag, state_store=store,
                    stop_file=settings.stop_file, budget=ledger, run_hooks=table,
                    sandbox=sandbox, tools=tools, engine=engine, redactor=redactor)
    config = config_from_settings(settings)
    changes: dict[str, Any] = {"heartbeat_seconds": heartbeat, "kill_wait_seconds": 2.0}
    if loop is not None:
        changes["loop"] = loop
    if not forge_is_local:
        changes["forge_is_local"] = False
    if run_usd is not None:
        profiles = dict(settings.profiles)
        profiles["judge"] = profiles["judge"].model_copy(update={"run_usd": run_usd})
        changes["profiles"] = profiles
    config = OrchestratorConfig(**{**config.__dict__, **changes})

    def llm_factory(profile: str, adapter: Any) -> Any:
        return build_model_client(settings, profile, gate=gate, budget=ledger, sink=writer,
                                  model_adapter=adapter)

    def register_budget(run_id: str, run_usd: Decimal, day_usd: Decimal) -> None:
        ledger.register_run(run_id, run_usd=run_usd, day_usd=day_usd)

    kill_switch = None
    if kill_switch_factory is not None:
        kill_switch = kill_switch_factory(settings=settings, writer=writer, store=store,
                                          sandbox=sandbox, flag=flag, tmp=tmp)
    orch = Orchestrator(
        config=config, table=table, events=writer, index=writer.index, state_store=store,
        kill_flag=flag, gate=gate, sandbox=sandbox, forge=forge, workspace=workspace_used,
        write_policy=write_policy, redactor=redactor, ledger_reader=writer.index,
        llm_factory=llm_factory, register_budget=register_budget, kill_switch=kill_switch)
    h = Harness(tmp=tmp, settings=settings, writer=writer, store=store, issuer=issuer, repo=repo,
                workspace=workspace, sandbox=sandbox, forge=forge, table=table, gate=gate,
                ledger=ledger, write_policy=write_policy, redactor=redactor, kill_flag=flag,
                orch=orch, config=config, secret=secret)
    holder["h"] = h
    return h
