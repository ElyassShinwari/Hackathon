# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Test-only support for the forge tests (P2-09): doubles and a harness.

* `PermitDouble` issues and consumes real bindings: it keeps its own stored binding per permit
  ID and compares the binding the consumer computes, as the real registry (P2-06a) does. It
  lives in `tests/`, never in `src/` (14 L157, L191).
* `EventSinkDouble` is a test EventSink double (P2-03 builds the real one). It can fail a given
  event type and run a hook on each write, so a test can observe the world at INTENT time.
* `Harness` builds a source repository, a run git directory with an evidence tree, and a forge.
  Every repository is made in a pytest temporary directory.
"""

from __future__ import annotations

import os
import secrets
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sentinel import hostgit
from sentinel.domain.actions import CodeAction
from sentinel.domain.common import new_ulid, request_hash
from sentinel.domain.events import (
    BlobWriteResult,
    EventDraft,
    EventScope,
    EventType,
    TraceHead,
    WriteResult,
    WriteStatus,
)
from sentinel.domain.evidence import Evidence
from sentinel.domain.forge import (
    CommitRequest,
    CompensationRequest,
    FindPrRequest,
    OpenPrRequest,
    PushRequest,
)
from sentinel.domain.policy import (
    Permit,
    PermitBinding,
    PermitRefused,
    binding_for,
)
from sentinel.domain.run import CancellationToken, KillFlag
from sentinel.forge import LocalForge
from sentinel.hostgit import HostGit, IndexEntry

GIT = shutil.which("git", path=hostgit.FIXED_PATH)
SHA = "a" * 64
TS = datetime(2026, 11, 27, 19, 0, tzinfo=UTC)
IDENT = {"name": "SENTINEL test", "email": "sentinel@localhost"}
EXPECTED_ENV_KEYS = {
    "GIT_CONFIG_NOSYSTEM",
    "GIT_CONFIG_GLOBAL",
    "HOME",
    "PATH",
    "LC_ALL",
    "GIT_TERMINAL_PROMPT",
    "GIT_INDEX_FILE",
}


class PermitDouble:
    """A test registry that issues and consumes real bindings."""

    def __init__(self) -> None:
        self._stored: dict[str, PermitBinding] = {}
        self._used: set[str] = set()
        self.consumed: list[str] = []
        self.on_consume: Callable[[PermitBinding], None] | None = None

    def issue(self, binding: PermitBinding) -> Permit:
        permit = Permit(permit_id=secrets.token_hex(16), binding=binding, issued_at=TS)
        self._stored[permit.permit_id] = binding
        return permit

    def _check(self, permit: Permit | None, binding: PermitBinding) -> None:
        if permit is None:
            raise PermitRefused("no permit")
        stored = self._stored.get(permit.permit_id)
        if stored is None:
            raise PermitRefused("unknown permit")
        if permit.permit_id in self._used:
            raise PermitRefused("permit already used")
        if stored != binding:
            raise PermitRefused("permit bound to something else")

    def verify(self, permit: Permit | None, binding: PermitBinding) -> None:
        self._check(permit, binding)

    def consume(self, permit: Permit | None, binding: PermitBinding) -> None:
        self._check(permit, binding)
        assert permit is not None
        if self.on_consume is not None:
            self.on_consume(binding)
        self._used.add(permit.permit_id)
        self.consumed.append(permit.permit_id)


class EventSinkDouble:
    """A test EventSink: records drafts, can fail a type, can run a hook after each write."""

    def __init__(self) -> None:
        self.drafts: list[EventDraft] = []
        self.fail_types: set[EventType] = set()
        self.after_write: Callable[[EventDraft], None] | None = None
        self._seq: dict[str | None, int] = {}

    def write(self, draft: EventDraft) -> WriteResult:
        if draft.type in self.fail_types:
            return WriteResult(status=WriteStatus.FAILED, error_class="disk_full")
        self.drafts.append(draft)
        seq = self._seq.get(draft.run_id, 0) + 1
        self._seq[draft.run_id] = seq
        if self.after_write is not None:
            self.after_write(draft)
        return WriteResult(status=WriteStatus.PERSISTED, seq=seq, hash=f"{seq:064x}")

    def put_blob(  # pragma: no cover - unused here
        self, data: bytes, *, run_id: str | None = None
    ) -> BlobWriteResult:
        raise NotImplementedError

    def head(self, scope: EventScope, run_id: str | None = None) -> TraceHead:
        seq = self._seq.get(run_id, 0)
        return TraceHead(
            scope=scope, run_id=run_id, seq=seq, hash=None if seq == 0 else f"{seq:064x}"
        )

    def close_run(self, run_id: str, outcome: Any) -> WriteResult:  # pragma: no cover
        raise NotImplementedError

    def types(self) -> list[str]:
        return [d.type.value for d in self.drafts]


def plumb(git_dir: Path, *args: str) -> str:
    """Test-only setup git (refs): clean environment, explicit --git-dir, temp repos only."""
    env = {
        "PATH": hostgit.FIXED_PATH,
        "LC_ALL": "C",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "HOME": str(git_dir.parent),
    }
    out = subprocess.run(
        [GIT, f"--git-dir={git_dir}", *args],
        capture_output=True,
        env=env,
        cwd=git_dir.parent,
        check=True,
    )
    return out.stdout.decode().strip()


def commit_files(
    runner: HostGit, git_dir: Path, files: dict[str, bytes], parents: list[str]
) -> tuple[str, str]:
    with runner.temporary_index() as index:
        entries = [
            IndexEntry(0o100644, runner.hash_object(git_dir, data, write=True), path)
            for path, data in files.items()
        ]
        runner.update_index_cacheinfo(git_dir, index, entries)
        tree = runner.write_tree(git_dir, index)
    return runner.commit_tree(git_dir, tree, parents, b"seed\n", **IDENT), tree


def evidence_set(run_id: str, tree: str, *, v6: str = "passed") -> list[Evidence]:
    def ev(kind: str, **extra: Any) -> Evidence:
        data = {"run_id": run_id, "kind": kind, "status": "passed", "ts": TS, **extra}
        return Evidence.model_validate(data)

    sig = {"test_id": "tests/test_sentinel_x.py::test_overlap", "exception_type": "AssertionError"}
    return [
        ev("repro_failed", test_file_hash=SHA, failure_signature=sig, exit_code=1),
        ev("repro_passed", diff_hash=tree, test_file_hash=SHA, exit_code=0),
        ev("suite_passed", diff_hash=tree, exit_code=0),
        ev("lint_passed", diff_hash=tree, exit_code=0),
        ev("policy_passed", diff_hash=tree, rules_checked=["POL-06"]),
        _v6_evidence(run_id, tree, v6),
    ]


def _v6_evidence(run_id: str, tree: str, v6: str) -> Evidence:
    data: dict[str, Any] = {"run_id": run_id, "kind": "review_passed", "status": v6, "ts": TS}
    if v6 == "passed":  # a real V6 pass: both views, for this diff (15 L-E18)
        data["diff_hash"] = tree
        data["v6_status"] = "passed"
        data["v6_results"] = [
            {"view": view, "diff_hash": tree, "verdict": "pass", "findings": []}
            for view in ("v6a", "v6b")
        ]
    return Evidence.model_validate(data)


@dataclass
class Harness:
    tmp: Path
    runner: HostGit
    permits: PermitDouble
    events: EventSinkDouble
    kill: KillFlag
    cancel: CancellationToken
    forge: LocalForge
    source: Path
    run_git: Path
    forge_dir: Path
    records_dir: Path
    repo_id: str
    run_id: str
    item_id: str
    base_commit: str
    base_tree: str
    edited_tree: str
    paths: tuple[str, ...]
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def branch(self) -> str:
        return f"sentinel/{self.item_id}"

    @property
    def remote(self) -> Path:
        return self.forge_dir / f"{self.repo_id}.git"

    def permit(self, action: CodeAction, request: Any) -> Permit:
        return self.permits.issue(binding_for(action, request))

    # request builders ---------------------------------------------------------------------

    def commit_request(self, **over: Any) -> CommitRequest:
        data: dict[str, Any] = {
            "run_id": self.run_id,
            "work_item_id": self.item_id,
            "repo_id": self.repo_id,
            "git_dir": str(self.run_git),
            "base_commit": self.base_commit,
            "paths": self.paths,
            "expected_tree": self.edited_tree,
        }
        data.update(over)
        return CommitRequest(**data)

    def push_request(self, commit_id: str) -> PushRequest:
        return PushRequest(
            run_id=self.run_id,
            work_item_id=self.item_id,
            repo_id=self.repo_id,
            commit_id=commit_id,
            branch=self.branch,
        )

    def open_request(self, commit_id: str, tree_id: str, **over: Any) -> OpenPrRequest:
        data: dict[str, Any] = {
            "run_id": self.run_id,
            "work_item_id": self.item_id,
            "repo_id": self.repo_id,
            "branch": self.branch,
            "base_branch": "main",
            "commit_id": commit_id,
            "tree_id": tree_id,
            "evidence": evidence_set(self.run_id, tree_id, v6=self.extra.get("v6", "passed")),
        }
        if self.extra.get("needs_text"):  # the GitHub forge sends exactly this text (P3-04r M5)
            data["title"] = f"SENTINEL proposed fix for work item {self.item_id}"
            data["body"] = f"Code-written facts only. Tree {tree_id}. Run {self.run_id}."
        data.update(over)
        return OpenPrRequest(**data)

    def find_request(self) -> FindPrRequest:
        return FindPrRequest(run_id=self.run_id, work_item_id=self.item_id, repo_id=self.repo_id)

    def comp_request(self) -> CompensationRequest:
        return CompensationRequest(
            run_id=self.run_id,
            work_item_id=self.item_id,
            repo_id=self.repo_id,
            branch=self.branch,
        )

    # flows --------------------------------------------------------------------------------

    def do_commit(self, **over: Any) -> Any:
        req = self.commit_request(**over)
        return self.forge.commit(
            req, permit=self.permit(CodeAction.COMMIT, req), cancel=self.cancel
        )

    def do_push(self, commit_id: str) -> Any:
        req = self.push_request(commit_id)
        return self.forge.push_branch(
            req, permit=self.permit(CodeAction.PUSH_BRANCH, req), cancel=self.cancel
        )

    def settle(self, res: Any) -> None:
        """Make the push effect happen. Local: `push_branch` already did. GitHub: `push_branch`
        only stages and the push runs inside `open_pr` after its preconditions (P3-04r M4)."""
        if self.extra.get("push_deferred"):
            self.do_pr(res.commit_id, res.tree_id)

    def push_types(self) -> list[str]:
        """Ledger event types of the push action only."""
        return [
            d.type.value
            for d in self.events.drafts
            if d.data.get("entry", {}).get("action") == "push_branch"  # type: ignore[union-attr]
        ]

    def do_pr(self, commit_id: str, tree_id: str, **over: Any) -> Any:
        req = self.open_request(commit_id, tree_id, **over)
        return self.forge.open_pr(
            req, permit=self.permit(CodeAction.OPEN_PR, req), cancel=self.cancel
        )

    def full_flow(self) -> tuple[str, str]:
        res = self.do_commit()
        self.do_push(res.commit_id)
        self.do_pr(res.commit_id, res.tree_id)
        return res.commit_id, res.tree_id

    def divergent_commit(self) -> Any:
        """Another commit for the same item that is not a descendant of the first one."""
        with self.runner.temporary_index() as index:
            self.runner.read_tree(self.run_git, index, self.base_tree)
            blob = self.runner.hash_object(self.run_git, b"x = 3\n", write=True)
            self.runner.update_index_cacheinfo(
                self.run_git, index, [IndexEntry(0o100644, blob, "app.py")]
            )
            tree = self.runner.write_tree(self.run_git, index)
        return self.do_commit(paths=("app.py",), expected_tree=tree)

    def remote_branches(self) -> list[str]:
        if not self.remote.is_dir():
            return []
        out = plumb(self.remote, "for-each-ref", "--format=%(refname)")
        return out.splitlines()


def build_harness(tmp: Path, *, repo_id: str = "roombook") -> Harness:
    runner = HostGit(tmp / "state", timeout_s=30.0)
    data = tmp / "data"
    source = data / "sources" / repo_id
    source.parent.mkdir(parents=True)
    runner.init_bare(source)
    base_files = {"app.py": b"x = 1\n", "other.py": b"y = 1\n", "tests/test_a.py": b"ok\n"}
    base_commit, base_tree = commit_files(runner, source, base_files, [])
    plumb(source, "update-ref", "refs/heads/main", base_commit)
    plumb(source, "symbolic-ref", "HEAD", "refs/heads/main")

    # The run's git directory: a bare clone of the source plus the evidence tree objects.
    run_git = data / "runs" / "run.git"
    run_git.parent.mkdir(parents=True)
    runner.clone_bare(source, run_git)
    edited = {"app.py": b"x = 2\n", "tests/test_sentinel_new.py": b"def test_new(): pass\n"}
    with runner.temporary_index() as index:
        runner.read_tree(run_git, index, base_tree)
        runner.update_index_cacheinfo(
            run_git,
            index,
            [
                IndexEntry(0o100644, runner.hash_object(run_git, body, write=True), path)
                for path, body in edited.items()
            ],
        )
        edited_tree = runner.write_tree(run_git, index)

    permits = PermitDouble()
    events = EventSinkDouble()
    kill = KillFlag()
    forge_dir = data / "forge"
    records_dir = data / "prs"
    forge = LocalForge(
        git=runner,
        push_git=None,
        permits=permits,
        events=events,
        kill_flag=kill,
        forge_dir=forge_dir,
        records_dir=records_dir,
        source_for=lambda _repo: source,
        default_branch_for=lambda _repo: "main",
        mirrors_dir=data / "mirrors",
    )
    return Harness(
        tmp=tmp,
        runner=runner,
        permits=permits,
        events=events,
        kill=kill,
        cancel=CancellationToken(),
        forge=forge,
        source=source,
        run_git=run_git,
        forge_dir=forge_dir,
        records_dir=records_dir,
        repo_id=repo_id,
        run_id=new_ulid(),
        item_id=new_ulid(),
        base_commit=base_commit,
        base_tree=base_tree,
        edited_tree=edited_tree,
        paths=tuple(sorted(edited)),
    )


class ProcessRecorder:
    """Wraps the runner's one process seam: records every call, then runs it unchanged."""

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], dict[str, str], str]] = []
        self._real = hostgit._popen

    def __call__(self, argv: Any, **kwargs: Any) -> Any:
        self.calls.append((list(argv), dict(kwargs["env"]), str(kwargs["cwd"])))
        return self._real(argv, **kwargs)


def tree_files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.is_file()]


def request_hash_of(request: Any) -> str:
    return request_hash(request)


def environ_with_fake_token(monkeypatch: Any) -> str:
    """Put a runtime-generated fake token in the parent environment under common names."""
    value = "tok" + secrets.token_hex(12)
    for name in ("GITHUB_TOKEN", "GH_TOKEN", "GIT_ASKPASS_TOKEN", "SENTINEL_TEST_TOKEN"):
        monkeypatch.setenv(name, value)
    assert os.environ["GITHUB_TOKEN"] == value
    return value
