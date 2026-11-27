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

import fnmatch
import secrets
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sentinel.config import ToolSettings
from sentinel.domain.common import new_ulid
from sentinel.domain.policy import Permit, PermitBinding, PermitRefused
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

IDENT = {"name": "SENTINEL test", "email": "sentinel@localhost"}
REPO_ID = "roombook"


class FakeMatchers:
    """Case-insensitive stand-ins for the `policy/` matchers (L24)."""

    def is_secret_path(self, path: str) -> bool:
        name = path.rsplit("/", 1)[-1].lower()
        return name == ".env" or name.startswith(".env.") or name.endswith((".pem", ".key"))

    def is_new_test_path(self, path: str, test_dir: str) -> bool:
        parent, _, name = path.lower().rpartition("/")
        return parent == test_dir.lower() and fnmatch.fnmatchcase(name, "test_sentinel_*.py")

    def is_test_path(self, path: str) -> bool:
        low = path.lower()
        name = low.rsplit("/", 1)[-1]
        return (
            low.startswith("tests/")
            or name == "conftest.py"
            or fnmatch.fnmatchcase(name, "test_*.py")
            or fnmatch.fnmatchcase(name, "*_test.py")
        )


class FakeRegistry:
    """A strict single-use registry: the stored binding is compared, never the presented one."""

    def __init__(self) -> None:
        self._issued: dict[str, PermitBinding] = {}
        self._used: set[str] = set()
        self.consumed: list[str] = []

    def issue(self, binding: PermitBinding) -> Permit:
        permit_id = secrets.token_hex(16)
        self._issued[permit_id] = binding
        return Permit(permit_id=permit_id, binding=binding, issued_at=datetime.now(UTC))

    def _check(self, permit: Permit | None, binding: PermitBinding) -> str:
        if permit is None or permit.permit_id not in self._issued:
            raise PermitRefused("no such permit")
        if permit.permit_id in self._used:
            raise PermitRefused("used")
        if self._issued[permit.permit_id] != binding:
            raise PermitRefused("binding mismatch")
        return permit.permit_id

    def verify(self, permit: Permit | None, binding: PermitBinding) -> None:
        self._check(permit, binding)

    def consume(self, permit: Permit | None, binding: PermitBinding) -> None:
        permit_id = self._check(permit, binding)
        self._used.add(permit_id)
        self.consumed.append(permit_id)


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
    worktree = tmp / "worktree"
    worktree.mkdir()
    if materialise:
        for rel, data in history[-1].items():
            target = worktree / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    run_id = new_ulid()
    handle = WorktreeHandle(
        run_id=run_id,
        repo_id=REPO_ID,
        path=str(worktree),
        git_dir=str(run_git),
        base_commit=base,
        base_tree=base_tree,
        checked_out_tree=base_tree,
    )
    ctx = RunContext(run_id=run_id, repo_id=REPO_ID, state=state, worktree=handle)
    return Env(tmp, runner, run_git, worktree, handle, ctx, commits)
