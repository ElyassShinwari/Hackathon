# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-08 with the real repository tools (P2-06b), the real `GitWorkspace` and real host git
(POL-22): only the sandbox's container runs and the forge stay in memory. The worktree, the
run's git directory and every tree are real, so V1's evidence tree, the FIXING guard's diff,
POL-21 and V5's tree reads run against git, and the committed tree is checked in git.
SCRIPTED: offline test output only (05 §1 rule 3). P2-11 runs the real sandbox and forge."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest
from orch_harness import (
    BASE_FILES,
    FIX_NEW,
    SOURCE_PATH,
    TEST_CONTENT,
    TEST_PATH,
    FakeSandbox,
    Script,
    contract_read_at_tree_in_reproducing,
    fix_turns,
    make_harness,
    reproduce_turns,
)

from sentinel.domain.actions import CodeAction, ToolName
from sentinel.domain.policy import binding_for
from sentinel.domain.run import Outcome
from sentinel.domain.sandbox import WorktreeHandle
from sentinel.hostgit import HostGit
from sentinel.tools.base import WriteLedger
from sentinel.tools.git_history import GitHistory
from sentinel.tools.repo_tools import RepoList, RepoRead, RepoSearch
from sentinel.tools.run_tests import RunTests
from sentinel.tools.workspace import GitWorkspace
from sentinel.tools.write_tools import EditSource, WriteNewTest


def _load_tools_testkit() -> Any:
    """P2-06b's real-git environment builder (`tests/unit/tools/tools_testkit.py`)."""
    path = Path(__file__).resolve().parents[1] / "tools" / "tools_testkit.py"
    spec = importlib.util.spec_from_file_location("p208_tools_testkit", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


KIT = _load_tools_testkit()


@pytest.fixture(autouse=True)
def _contract(monkeypatch: pytest.MonkeyPatch) -> None:
    contract_read_at_tree_in_reproducing(monkeypatch)


class GitSandbox(FakeSandbox):
    """Worktrees prepared in real git: the base commit in a mirror, the run's git directory
    borrowing its objects, and fresh directories materialised from tree IDs (L66)."""

    def __init__(self, repo: Any, issuer: Any) -> None:
        super().__init__(repo, issuer)
        self.env: Any = None
        self.trees_dir: Path | None = None

    def prepare_from_revision(self, request, *, permit, cancel) -> WorktreeHandle:
        self.registry.consume(permit, binding_for(CodeAction.PREPARE_FROM_REVISION, request))
        base = {path: text.encode() for path, text in BASE_FILES.items()}
        assert self.trees_dir is not None
        self.env = KIT.make_env(
            self.trees_dir / "git", [base], run_id=request.run_id, repo_id=request.repo_id
        )
        return self.env.handle

    def prepare_from_tree(self, request, *, permit, cancel) -> WorktreeHandle:
        self.registry.consume(permit, binding_for(CodeAction.PREPARE_FROM_TREE, request))
        runner: HostGit = self.env.runner
        git_dir = Path(request.base.git_dir)
        assert self.trees_dir is not None
        target = self.trees_dir / f"tree-{request.tree_id[:12]}-{len(self.prepared)}"
        target.mkdir(parents=True)
        for entry in runner.ls_tree(git_dir, request.tree_id, recursive=True):
            data = runner.read_file_at_tree(git_dir, request.tree_id, entry.path)
            out = target / entry.path
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
        self.prepared.append(request.tree_id)
        return request.base.model_copy(
            update={"path": str(target), "checked_out_tree": request.tree_id}
        )


def _real_tools(*, settings, engine, sandbox, issuer, tmp):
    git = HostGit(tmp / "hostgit-tools", timeout_s=settings.hostgit.timeout_s)
    matchers = engine.path_matchers()
    health = sandbox.health_check
    writes = WriteLedger()
    cfg = settings.tools
    tools = {
        ToolName.REPO_LIST: RepoList(cfg, matchers, health),
        ToolName.REPO_READ: RepoRead(cfg, matchers, health),
        ToolName.REPO_SEARCH: RepoSearch(cfg, matchers, health),
        ToolName.GIT_HISTORY: GitHistory(cfg, matchers, git),
        ToolName.WRITE_NEW_TEST: WriteNewTest(
            cfg, matchers, health, issuer.registry, git, "tests", writes
        ),
        ToolName.EDIT_SOURCE: EditSource(cfg, matchers, health, issuer.registry, writes),
        ToolName.RUN_TESTS: RunTests(sandbox, issuer.registry, matchers, health, git, writes),
    }
    return tools, GitWorkspace(git)


def _harness(tmp_path):
    h = make_harness(tmp_path, sandbox_class=GitSandbox, repo_tools_factory=_real_tools)
    h.sandbox.trees_dir = tmp_path / "trees"
    return h


def test_real_tools_and_git_run_ends_fixed_and_the_verified_tree_is_in_git(tmp_path):
    h = _harness(tmp_path)
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED, h.outcome_event(run_id)
    env = h.sandbox.env
    worktree = Path(env.handle.path)
    # The real write tools wrote the worktree.
    assert (worktree / TEST_PATH).read_text() == TEST_CONTENT
    assert FIX_NEW in (worktree / SOURCE_PATH).read_text()
    evidence = {e["kind"]: e for e in h.evidence(run_id)}
    assert [
        evidence[k]["status"]
        for k in (
            "repro_failed",
            "repro_passed",
            "suite_passed",
            "lint_passed",
            "policy_passed",
            "review_passed",
        )
    ] == ["passed"] * 5 + ["not_built"]
    # The evidence tree in git holds exactly base + the test file + the fix (L66).
    tree = evidence["policy_passed"]["diff_hash"]
    runner: HostGit = env.runner
    paths = {e.path for e in runner.ls_tree(env.git_dir, tree, recursive=True)}
    assert paths == {*BASE_FILES, TEST_PATH}
    assert runner.read_file_at_tree(env.git_dir, tree, TEST_PATH).decode() == TEST_CONTENT
    assert FIX_NEW in runner.read_file_at_tree(env.git_dir, tree, SOURCE_PATH).decode()
    # V1 ran on base + test only: the source in V1's tree is the base source.
    v1_tree = evidence["repro_failed"]["diff_hash"]
    assert (
        runner.read_file_at_tree(env.git_dir, v1_tree, SOURCE_PATH).decode()
        == BASE_FILES[SOURCE_PATH]
    )
    # V2-V4 ran on a fresh worktree materialised from the evidence tree.
    assert tree in h.sandbox.prepared


def test_real_tools_a_file_written_outside_the_tools_escalates_pol21(tmp_path):
    h = _harness(tmp_path)
    original = GitSandbox.run

    def tampering_run(self, request, **kwargs):
        stray = Path(self.env.handle.path) / "roombook" / "stray.py"
        if not stray.exists():
            stray.write_text("x = 1\n")
        return original(self, request, **kwargs)

    h.sandbox.run = tampering_run.__get__(h.sandbox)  # type: ignore[method-assign]
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.ESCALATED
    assert h.outcome_event(run_id)["rule_ids"] == ["POL-21"]
    assert h.forge.calls == []
