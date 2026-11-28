# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Test kit of the P2-06b tool tests: a real git repository in a temporary directory, a run git
directory with alternates, a worktree, and test doubles for the policy matchers, the permit
registry, the health check and the Sandbox (P2-06a, P2-06c and P2-05 are built in parallel).

The doubles are test-only. They follow the contract (`PermitRegistry`, `Sandbox`, `PathMatchers`):
the registry is a strict single-use binding registry, so a wrong binding, a used or a missing
permit is refused exactly as the real one must.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from sentinel.config import ToolSettings
from sentinel.domain.common import new_ulid
from sentinel.domain.forge import ForgeKind
from sentinel.domain.policy import Permit, PermitBinding
from sentinel.domain.registry import RepoEntry
from sentinel.domain.run import CancellationToken, RunState, SandboxLevel
from sentinel.domain.sandbox import (
    CapturedStream,
    HealthReport,
    SandboxAction,
    SandboxRunRequest,
    SandboxRunResult,
    WorktreeHandle,
)
from sentinel.domain.tools import RunContext
from sentinel.hostgit import HostGit, IndexEntry
from sentinel.policy.engine import PolicyEngine
from sentinel.tools.permits import PermitIssuer

IDENT = {"name": "SENTINEL test", "email": "sentinel@localhost"}
REPO_ID = "roombook"


class _NoWritePack:
    """The engine needs a write-policy pack; the tools never call it."""

    def check_write(self, check):  # type: ignore[no-untyped-def]
        raise AssertionError("the tools never run the write pack")

    def record_write(self, check):  # type: ignore[no-untyped-def]
        raise AssertionError("the tools never run the write pack")


def real_matchers(test_dir: str = "tests"):  # type: ignore[no-untyped-def]
    """The gate's own matchers, through `PolicyEngine.path_matchers()` (P2-06a; L24, L135)."""
    entry = RepoEntry(
        source="source",
        default_branch="main",
        test_command=["pytest"],
        lint_command=["ruff", "check", "."],
        test_dir=test_dir,
    )
    return PolicyEngine(repos={REPO_ID: entry}, write_policy=_NoWritePack(),  # type: ignore[arg-type]
                        forge_kind=ForgeKind.LOCAL).path_matchers()


def FakeMatchers(test_dir: str = "tests"):  # type: ignore[no-untyped-def]  # noqa: N802
    return real_matchers(test_dir)


class FakeRegistry:
    """The real permit store and registry (`tools/permits.py`, P2-06a), plus a record of the
    consume calls that succeeded."""

    def __init__(self) -> None:
        self.issuer = PermitIssuer()
        self.consumed: list[str] = []

    def issue(self, binding: PermitBinding) -> Permit:
        return self.issuer.issue(binding)

    def verify(self, permit: Permit | None, binding: PermitBinding) -> None:
        self.issuer.registry.verify(permit, binding)

    def consume(self, permit: Permit | None, binding: PermitBinding) -> None:
        self.issuer.registry.consume(permit, binding)
        assert permit is not None
        self.consumed.append(permit.permit_id)


class FakeHealth:
    """The run query of the health check; `alive` None means an unknown state (answers alive)."""

    def __init__(self, alive: bool | None = False) -> None:
        self.alive = alive
        self.calls = 0

    def __call__(self, run_id: str) -> HealthReport:
        self.calls += 1
        if self.alive is None:
            raise RuntimeError("unknown")
        return HealthReport(
            level=SandboxLevel.DOCKER, ready=True, run_id=run_id, run_container_alive=self.alive
        )


def _stream(text: str) -> CapturedStream:
    return CapturedStream(head=text, tail="", total_bytes=len(text.encode()), truncated=False)


def run_result(
    request: SandboxRunRequest,
    *,
    exit_code: int | None = 1,
    stdout: str = "1 failed\n",
    timed_out: bool = False,
    reaped: bool = True,
) -> SandboxRunResult:
    return SandboxRunResult(
        run_id=request.run_id,
        action=request.action,
        exit_code=exit_code,
        timed_out=timed_out,
        cancelled=False,
        killed=False,
        reaped=reaped,
        stdout=_stream(stdout),
        stderr=_stream(""),
        duration_seconds=0.1,
        container_name="sentinel-test",
    )


class FakeSandbox:
    """Implements only `run`; records the request and the permit it received. Like the real
    one it consumes the permit through the registry before doing anything (L120)."""

    def __init__(self, registry: FakeRegistry, result=None, before_return=None) -> None:  # type: ignore[no-untyped-def]
        self._registry = registry
        self.result = result
        self.before_return = before_return
        self.requests: list[SandboxRunRequest] = []

    def run(
        self, request: SandboxRunRequest, *, permit: Permit, cancel: CancellationToken
    ) -> SandboxRunResult:
        from sentinel.domain.policy import binding_for

        self._registry.consume(permit, binding_for(SandboxAction.RUN_TESTS, request))
        self.requests.append(request)
        if self.before_return is not None:
            self.before_return()
        return self.result if self.result is not None else run_result(request)


@dataclass
class Env:
    tmp: Path
    runner: HostGit
    git_dir: Path
    worktree: Path
    handle: WorktreeHandle
    ctx: RunContext
    commits: list[str] = field(default_factory=list)
    settings: ToolSettings = field(default_factory=ToolSettings)

    def ctx_for(self, state: RunState) -> RunContext:
        return self.ctx.model_copy(update={"state": state})


def plumb(git_dir: Path, *args: str) -> str:
    """Test-only setup git (refs): clean environment, explicit --git-dir, temporary repo."""
    from sentinel import hostgit

    git = shutil.which("git", path=hostgit.FIXED_PATH)
    env = {
        "PATH": hostgit.FIXED_PATH,
        "LC_ALL": "C",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "HOME": str(git_dir.parent),
    }
    out = subprocess.run(
        [git, f"--git-dir={git_dir}", *args],
        capture_output=True,
        env=env,
        cwd=git_dir.parent,
        check=True,
    )
    return out.stdout.decode().strip()


def _commit(runner: HostGit, git_dir: Path, files: dict[str, bytes], parents: list[str]) -> str:
    with runner.temporary_index() as index:
        entries = [
            IndexEntry(0o100644, runner.hash_object(git_dir, data, write=True), path)
            for path, data in files.items()
        ]
        runner.update_index_cacheinfo(git_dir, index, entries)
        tree = runner.write_tree(git_dir, index)
    return runner.commit_tree(git_dir, tree, parents, b"test commit\n", **IDENT)


def make_env(
    tmp: Path,
    history: list[dict[str, bytes]],
    *,
    state: RunState = RunState.REPRODUCING,
    materialise: bool = True,
    worktree_dir: Path | None = None,
    run_id: str | None = None,
    repo_id: str = REPO_ID,
) -> Env:
    """Commit each file set in turn (the last is the base), keep the objects in a mirror, give
    the run a git directory that borrows them, and write the base files as the worktree."""
    runner = HostGit(tmp / "hostgit-state")
    source = tmp / "source.git"
    runner.init_bare(source)
    commits: list[str] = []
    for files in history:
        commits.append(_commit(runner, source, files, commits[-1:]))
    plumb(source, "update-ref", "refs/heads/main", commits[-1])
    plumb(source, "symbolic-ref", "HEAD", "refs/heads/main")
    mirror = tmp / "mirror.git"
    runner.clone_bare(source, mirror)
    run_git = tmp / "run.git"
    runner.init_run_git_dir(run_git, mirror / "objects")
    base = commits[-1]
    base_tree = runner.resolve_tree(run_git, base)
    worktree = worktree_dir if worktree_dir is not None else tmp / "worktree"
    worktree.mkdir(exist_ok=True)
    if materialise:
        for rel, data in history[-1].items():
            target = worktree / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    run_id = run_id or new_ulid()
    handle = WorktreeHandle(
        run_id=run_id,
        repo_id=repo_id,
        path=str(worktree),
        git_dir=str(run_git),
        base_commit=base,
        base_tree=base_tree,
        checked_out_tree=base_tree,
    )
    ctx = RunContext(run_id=run_id, repo_id=repo_id, state=state, worktree=handle)
    return Env(tmp, runner, run_git, worktree, handle, ctx, commits)
