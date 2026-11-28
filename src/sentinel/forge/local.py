# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The local forge: the P2-09 implementation of the P2-02 `Forge` interface.

Sources: 03 §4, §9; 04 POL-10, POL-12, POL-22; 06 P2-09, G2; REG J-12, T-02, T-10, T-15, T-26;
13 §2 L12, L18, L56, L66, L124; 14 L78, L85, L86, L120, L124, L141, L183; brief B (P2-09).

* Every git call goes through `sentinel.hostgit` (the hardened runner); this module starts no
  process and builds no git argv.
* Every public method needs a gate-issued single-use permit. `verify` runs first (no effect),
  `consume` runs immediately before the effect; the registry does the binding check, the
  used-set and the atomic marking. The forge keeps no used-set and compares no permit fields.
* `push_branch` and `open_pr` write `ledger.intent`, then (kill re-check, consume, effect), then
  `ledger.committed` or `ledger.failed`. An INTENT that is not persisted stops the action.
* The forge's own public surface is exactly the six contract methods (GATE-02 walk): helpers
  are private and the factory is a module function.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sentinel.domain.actions import CodeAction
from sentinel.domain.events import EventScope, EventSink
from sentinel.domain.evidence import (
    Evidence,
    EvidenceKind,
    EvidenceStatus,
    LedgerAction,
    LedgerStatus,
)
from sentinel.domain.forge import (
    CommitRequest,
    CommitResult,
    CompensationRequest,
    EvidenceSummary,
    FindPrRequest,
    ForgeKind,
    OpenPrRequest,
    PrRecord,
    PushRequest,
    PushResult,
)
from sentinel.domain.policy import Permit, PermitRefused, PermitRegistry, binding_for
from sentinel.domain.run import CancellationToken, KillFlag
from sentinel.forge.errors import (
    ForgeError,
    ForgeFailed,
    ForgeInDoubt,
    ForgeKilled,
    ForgeLedgerFailed,
    ForgeRefused,
    ForgeUnsupported,
)
from sentinel.forge.ledger import LedgerWriter
from sentinel.forge.records import atomic_write, file_lock, render_markdown
from sentinel.hostgit import GitNotFound, GitRefused, HostGit, HostGitError, IndexEntry
from sentinel.killswitch.children import host_call_scope

#: The fixed SENTINEL identity of every commit (T-15): never the operator's, never from the
#: environment (the runner clears it).
COMMIT_NAME = "SENTINEL"
COMMIT_EMAIL = "sentinel@localhost"

_FILE_MODES = {"100644": 0o100644, "100755": 0o100755}
_OID_RE = re.compile(r"[0-9a-f]{40}")


def commit_message(work_item_id: str, run_id: str) -> bytes:
    """The fixed template (T-15): IDs only, no model text, no trailer lines."""
    return f"SENTINEL proposed fix for work item {work_item_id} (run {run_id})\n".encode()


def check_item_branch(branch: str, work_item_id: str, default_branch: str) -> str:
    """The one push-target rule (ID-01; T-26; POL-12): `sentinel/<item ULID>` and nothing else,
    never the remote's default branch. The model validators already enforce the form; this is
    the forge's own check at the point of the effect."""
    if branch != f"sentinel/{work_item_id}" or branch == default_branch:
        raise ForgeRefused("push target is not sentinel/<work-item ULID>")
    return branch


def _require_full_evidence(evidence: tuple[Evidence, ...], tree_id: str) -> None:
    """V1-V6 all passed, and V6 for this PR's tree (04 POL-12; 06 G3; 15 L-E11). The same rule as
    the GitHub forge: a missing, failed or not-passed V6, or one for another tree, is refused."""
    by_kind = {e.kind: e for e in evidence}
    for kind in EvidenceKind:
        ev = by_kind.get(kind)
        if ev is None or ev.status is not EvidenceStatus.PASSED:
            raise ForgeRefused(f"{kind.value} evidence is missing or not passed (POL-12)")
    v6 = by_kind[EvidenceKind.REVIEW_PASSED]
    if v6.diff_hash != tree_id or any(r.diff_hash != tree_id for r in v6.v6_results):
        raise ForgeRefused("V6 evidence is not for this tree (POL-12)")


class LocalForge:
    """Bare remote + PR record. Constructor arguments are private: the public surface is the
    six `Forge` methods only."""

    def __init__(
        self,
        *,
        git: HostGit,
        push_git: HostGit | None,
        permits: PermitRegistry,
        events: EventSink,
        kill_flag: KillFlag,
        forge_dir: Path,
        records_dir: Path,
        source_for: Callable[[str], Path],
        default_branch_for: Callable[[str], str],
        mirrors_dir: Path | None = None,
    ) -> None:
        self._git = git
        self._push_git = push_git or git
        self._permits = permits
        self._events = events
        self._kill = kill_flag
        self._forge_dir = forge_dir
        self._records_dir = records_dir
        self._source_for = source_for
        self._default_branch_for = default_branch_for
        self._mirrors_dir = mirrors_dir
        self._ledger = LedgerWriter(events)

    # ------------------------------------------------------------------ small helpers

    def _alive(self, cancel: CancellationToken) -> None:
        if self._kill.is_engaged() or cancel.is_cancelled():
            raise ForgeKilled("kill or cancellation set; no effect")

    def _effect_scope(self, run_id: str, cancel: CancellationToken) -> Any:
        """The host processes of a side effect carry the kill flag and the run's token
        (RT-OPS-01, RT-OPS-02; KS-I1, 16 L-K14 KILL-5): HostGit re-checks both immediately
        before it starts each process, and a kill (the token's cancel, or kill step 4) kills a
        process in flight. A killed push is an unknown outcome: IN_DOUBT, never "not pushed"."""
        return host_call_scope(
            run_id, lambda: self._kill.is_engaged() or cancel.is_cancelled(), cancel
        )

    def _remote_path(self, repo_id: str) -> Path:
        return self._forge_dir / f"{repo_id}.git"

    def _clone_path(self, repo_id: str) -> Path:
        return self._forge_dir / "clones" / f"{repo_id}.git"

    def _record_paths(self, repo_id: str, work_item_id: str) -> tuple[Path, Path, Path]:
        base = self._records_dir / repo_id
        return (
            base / f"{work_item_id}.json",
            base / f"{work_item_id}.md",
            base / f".{work_item_id}.lock",
        )

    @staticmethod
    def _is_repo(path: Path) -> bool:
        return (path / "HEAD").is_file() and (path / "objects").is_dir()

    def _ensure_dir(self, path: Path) -> None:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)

    def _ensure_clone(self, repo_id: str) -> Path:
        """The separate clean push clone, created from the registered source (never mounted)."""
        clone = self._clone_path(repo_id)
        if not self._is_repo(clone):
            self._ensure_dir(clone.parent)
            try:
                self._git.clone_bare(self._source_for(repo_id), clone)
            except HostGitError:
                raise ForgeFailed("could not create the push clone") from None
        return clone

    def _ensure_remote(self, repo_id: str) -> Path:
        """First use: create the forge's own bare remote from the registered source over
        `file` (L141, L183). Never the source, never the mirror."""
        remote = self._remote_path(repo_id)
        source = self._source_for(repo_id)
        if os.path.realpath(remote) == os.path.realpath(source):
            raise ForgeRefused("the remote must not be the source repository")
        if self._mirrors_dir is not None:
            mirror = os.path.realpath(self._mirrors_dir)
            if os.path.realpath(remote).startswith(mirror + os.sep):
                raise ForgeRefused("the remote must not be a mirror")
        if not self._is_repo(remote):
            self._ensure_dir(remote.parent)
            try:
                self._push_git.clone_bare(source, remote)
            except HostGitError:
                raise ForgeFailed("could not create the remote") from None
        return remote

    # ------------------------------------------------------------------ commit

    def commit(
        self, request: CommitRequest, *, permit: Permit, cancel: CancellationToken
    ) -> CommitResult:
        binding = binding_for(CodeAction.COMMIT, request)
        self._permits.verify(permit, binding)
        self._alive(cancel)
        git_dir = Path(request.git_dir)
        if not git_dir.is_absolute():
            raise ForgeRefused("the run's git directory must be an absolute path")
        paths = tuple(sorted(set(request.paths)))
        if len(paths) != len(request.paths):
            raise ForgeRefused("duplicate paths")
        try:
            base_tree = self._git.resolve_tree(git_dir, request.base_commit)
            self._git.resolve_tree(git_dir, request.expected_tree)
            entries = self._git.ls_tree(git_dir, request.expected_tree, paths)
        except HostGitError:
            raise ForgeRefused("the base commit or the expected tree is not in the run") from None
        by_path = {e.path: e for e in entries}
        index_entries: list[IndexEntry] = []
        for path in paths:
            entry = by_path.get(path)
            if entry is None or entry.type != "blob" or entry.mode not in _FILE_MODES:
                raise ForgeRefused("a named path is not a regular file in the evidence tree")
            index_entries.append(IndexEntry(_FILE_MODES[entry.mode], entry.oid, path))
        # The effect starts here: the permit is consumed once, immediately before it.
        self._alive(cancel)
        self._permits.consume(permit, binding)
        try:
            with self._git.temporary_index() as index:
                self._git.read_tree(git_dir, index, base_tree)
                self._git.update_index_cacheinfo(git_dir, index, index_entries)
                tree = self._git.write_tree(git_dir, index)
            if tree != request.expected_tree:
                # 03 §1 item 4: the commit must carry exactly the evidence's tree.
                raise ForgeRefused("the named paths do not produce the evidence diff_hash")
            commit_id = self._git.commit_tree(
                git_dir,
                tree,
                [request.base_commit],
                commit_message(request.work_item_id, request.run_id),
                name=COMMIT_NAME,
                email=COMMIT_EMAIL,
            )
            # Stage the commit in the separate clean push clone (an internal object copy
            # between SENTINEL's own repositories; the remote is touched only by push_branch).
            clone = self._ensure_clone(request.repo_id)
            self._git.fetch_commit(clone, git_dir, commit_id, f"refs/staged/{commit_id}")
        except HostGitError:
            raise ForgeFailed("the commit could not be built") from None
        return CommitResult(commit_id=commit_id, tree_id=tree)

    # ------------------------------------------------------------------ push

    def push_branch(
        self, request: PushRequest, *, permit: Permit, cancel: CancellationToken
    ) -> PushResult:
        binding = binding_for(CodeAction.PUSH_BRANCH, request)
        self._permits.verify(permit, binding)
        self._alive(cancel)
        branch = check_item_branch(
            request.branch, request.work_item_id, self._default_branch_for(request.repo_id)
        )
        clone = self._clone_path(request.repo_id)
        try:
            if not self._is_repo(clone):
                raise ForgeRefused("the commit is not staged in the push clone")
            self._git.resolve_commit(clone, request.commit_id)
        except HostGitError:
            raise ForgeRefused("the commit is not staged in the push clone") from None
        ref = f"refs/heads/{branch}"
        # P3-04r M3 (parity with the GitHub forge): an item branch that already exists at another
        # commit is never moved, even by a fast-forward; refused before INTENT and the permit.
        remote_path = self._remote_path(request.repo_id)
        if self._is_repo(remote_path):
            try:
                tip = self._git.resolve_commit(remote_path, ref)
            except GitNotFound:
                tip = None
            except HostGitError:
                raise ForgeRefused("the remote branch cannot be read") from None
            if tip is not None and tip != request.commit_id:
                raise ForgeRefused("the item branch is already pushed at another commit (POL-12)")
        now = datetime.now(UTC)
        args = {
            "run_id": request.run_id,
            "action": LedgerAction.PUSH_BRANCH,
            "work_item_id": request.work_item_id,
            "target": branch,
            "created_at": now,
        }
        if not self._ledger.write(
            self._ledger.entry(status=LedgerStatus.INTENT, external_ref=ref, **args)
        ).persisted:
            raise ForgeLedgerFailed("INTENT not persisted; the push does not run")
        try:
            self._alive(cancel)
            self._permits.consume(permit, binding)
        except (ForgeKilled, PermitRefused):
            self._ledger.write(self._ledger.entry(status=LedgerStatus.FAILED, **args))
            raise
        try:
            with self._effect_scope(request.run_id, cancel):
                remote = self._ensure_remote(request.repo_id)
                self._push_git.push(clone, remote, request.commit_id, ref, protocol="file")
        except ForgeError:
            # Raised before any push process started (no remote, killed): provably not pushed.
            self._ledger.write(self._ledger.entry(status=LedgerStatus.FAILED, **args))
            raise
        except GitRefused:
            # Refused before any process started (a kill re-checked immediately before the
            # spawn included, RT-OPS-02): provably not pushed.
            self._ledger.write(self._ledger.entry(status=LedgerStatus.FAILED, **args))
            raise ForgeFailed("the push failed") from None
        except HostGitError:
            # The push process ran and the outcome is unknown (timeout, kill, lost
            # confirmation): read the remote ref before claiming anything (D12, KS-I4). After
            # a kill that read is refused too (the same scope), so the INTENT stays IN_DOUBT.
            with self._effect_scope(request.run_id, cancel):
                verdict = self._remote_ref_verdict(remote, ref, request.commit_id)
            if verdict == "landed":
                if not self._ledger.write(
                    self._ledger.entry(status=LedgerStatus.COMMITTED, external_ref=ref, **args)
                ).persisted:
                    raise ForgeLedgerFailed(
                        "COMMITTED not persisted; the INTENT stays for the reconciler"
                    ) from None
                return PushResult(branch=branch, commit_id=request.commit_id, remote_ref=ref)
            if verdict == "absent":
                self._ledger.write(self._ledger.entry(status=LedgerStatus.FAILED, **args))
                raise ForgeFailed("the push failed") from None
            # Unknown: no FAILED and no COMMITTED. The INTENT stays and the reconciler reports
            # it IN_DOUBT (D12; 13 §2 L29).
            raise ForgeInDoubt(
                "the push outcome is unknown; the ledger entry is IN_DOUBT"
            ) from None
        if not self._ledger.write(
            self._ledger.entry(status=LedgerStatus.COMMITTED, external_ref=ref, **args)
        ).persisted:
            raise ForgeLedgerFailed("COMMITTED not persisted; the INTENT stays for the reconciler")
        return PushResult(branch=branch, commit_id=request.commit_id, remote_ref=ref)

    def _remote_ref_verdict(self, remote: Path, ref: str, commit_id: str) -> str:
        """After an unknown push outcome: "landed" (the ref is the commit), "absent" (the ref is
        missing or another commit: the effect did not happen), or "unknown" (unreadable)."""
        try:
            tip = self._git.resolve_commit(remote, ref)
        except GitNotFound:
            return "absent"
        except HostGitError:
            return "unknown"
        return "landed" if tip == commit_id else "absent"

    # ------------------------------------------------------------------ pull request

    def open_pr(
        self, request: OpenPrRequest, *, permit: Permit, cancel: CancellationToken
    ) -> PrRecord:
        binding = binding_for(CodeAction.OPEN_PR, request)
        self._permits.verify(permit, binding)
        self._alive(cancel)
        check_item_branch(
            request.branch, request.work_item_id, self._default_branch_for(request.repo_id)
        )
        _require_full_evidence(request.evidence, request.tree_id)
        json_path, md_path, lock_path = self._record_paths(request.repo_id, request.work_item_id)
        with file_lock(lock_path):
            existing = self._read_record(json_path)
            if existing is not None:
                # Idempotent: one PR per work item. The permit is still spent (no exempt method).
                self._permits.consume(permit, binding)
                return existing
            self._check_pushed(request)
            ref = f"prs/{request.repo_id}/{request.work_item_id}.json"
            now = datetime.now(UTC)
            args = {
                "run_id": request.run_id,
                "action": LedgerAction.OPEN_PR,
                "work_item_id": request.work_item_id,
                "target": request.branch,
                "created_at": now,
            }
            if not self._ledger.write(
                self._ledger.entry(status=LedgerStatus.INTENT, external_ref=ref, **args)
            ).persisted:
                raise ForgeLedgerFailed("INTENT not persisted; the PR record is not written")
            try:
                self._alive(cancel)
                self._permits.consume(permit, binding)
            except (ForgeKilled, PermitRefused):
                self._ledger.write(self._ledger.entry(status=LedgerStatus.FAILED, **args))
                raise
            try:
                head = self._events.head(EventScope.RUN, request.run_id)
                record = PrRecord(
                    forge=ForgeKind.LOCAL,
                    work_item_id=request.work_item_id,
                    run_id=request.run_id,
                    repo_id=request.repo_id,
                    branch=request.branch,
                    base_branch=request.base_branch,
                    commit_id=request.commit_id,
                    tree_id=request.tree_id,
                    chain_head=head,
                    evidence_summary=tuple(
                        EvidenceSummary(
                            kind=e.kind,
                            status=e.status,
                            exit_code=e.exit_code,
                            diff_hash=e.diff_hash,
                        )
                        for e in request.evidence
                    ),
                    v6_label=None,
                    external_ref=str(json_path),
                    created_at=now,
                )
                json_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                if request.title is not None and request.body is not None:
                    # P3-04r M5 (parity): the request's own text, which the permit covers.
                    atomic_write(md_path, f"# {request.title}\n\n{request.body}\n")
                else:
                    atomic_write(md_path, render_markdown(record, request.flags))
                atomic_write(json_path, record.model_dump_json(indent=2) + "\n")
            except OSError:
                if json_path.exists() or md_path.exists():
                    # A partial effect may exist: not provably undone, so the INTENT stays and
                    # is reported IN_DOUBT (D12).
                    raise ForgeInDoubt(
                        "the PR record may be partly written; the ledger entry is IN_DOUBT"
                    ) from None
                self._ledger.write(self._ledger.entry(status=LedgerStatus.FAILED, **args))
                raise ForgeFailed("the PR record could not be written") from None
            if not self._ledger.write(
                self._ledger.entry(status=LedgerStatus.COMMITTED, external_ref=ref, **args)
            ).persisted:
                raise ForgeLedgerFailed(
                    "COMMITTED not persisted; the INTENT stays for the reconciler"
                )
            return record

    def _check_pushed(self, request: OpenPrRequest) -> None:
        """The branch must exist on the remote at exactly the commit and tree of the request."""
        remote = self._remote_path(request.repo_id)
        try:
            if not self._is_repo(remote):
                raise ForgeRefused("the branch is not pushed")
            tip = self._git.resolve_commit(remote, f"refs/heads/{request.branch}")
            tree = self._git.resolve_tree(remote, tip)
        except HostGitError:
            raise ForgeRefused("the branch is not pushed") from None
        if tip != request.commit_id or tree != request.tree_id:
            raise ForgeRefused("the pushed branch is not the commit and tree of the request")

    @staticmethod
    def _read_record(json_path: Path) -> PrRecord | None:
        try:
            text = json_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError:
            raise ForgeFailed("the PR record cannot be read") from None
        try:
            return PrRecord.model_validate(json.loads(text))
        except ValueError:
            raise ForgeFailed("the PR record is corrupt") from None

    def find_pr(
        self, request: FindPrRequest, *, permit: Permit, cancel: CancellationToken
    ) -> PrRecord | None:
        binding = binding_for(CodeAction.FIND_PR, request)
        self._permits.verify(permit, binding)
        self._alive(cancel)
        json_path, _, _ = self._record_paths(request.repo_id, request.work_item_id)
        self._permits.consume(permit, binding)
        return self._read_record(json_path)

    # ------------------------------------------------------------------ compensation (L86)

    def delete_branch(
        self, request: CompensationRequest, *, permit: Permit, cancel: CancellationToken
    ) -> None:
        """Human command only; no caller in Phase 2 (L86). `sentinel.hostgit` has no ref-delete
        operation and the forge builds no git argv, so after the permit is spent this refuses.
        See the P2-09 report for the hostgit addition that would implement it."""
        binding = binding_for(CodeAction.DELETE_BRANCH, request)
        self._permits.verify(permit, binding)
        self._alive(cancel)
        self._permits.consume(permit, binding)
        raise ForgeUnsupported("branch deletion needs a hostgit operation that does not exist yet")

    def close_pr(
        self, request: CompensationRequest, *, permit: Permit, cancel: CancellationToken
    ) -> None:
        """Human command only (L86). Moves the record to `closed/`; writes `ledger.compensated`."""
        binding = binding_for(CodeAction.CLOSE_PR, request)
        self._permits.verify(permit, binding)
        self._alive(cancel)
        json_path, md_path, lock_path = self._record_paths(request.repo_id, request.work_item_id)
        with file_lock(lock_path):
            self._permits.consume(permit, binding)
            record = self._read_record(json_path)
            if record is None:
                raise ForgeRefused("no PR record for this work item")
            closed = json_path.parent / "closed"
            closed.mkdir(mode=0o700, exist_ok=True)
            try:
                if md_path.exists():
                    os.replace(md_path, closed / md_path.name)
                os.replace(json_path, closed / json_path.name)
            except OSError:
                raise ForgeFailed("the PR record could not be closed") from None
            ok = self._ledger.write(
                self._ledger.entry(
                    run_id=request.run_id,
                    action=LedgerAction.OPEN_PR,
                    work_item_id=request.work_item_id,
                    target=request.branch,
                    status=LedgerStatus.COMPENSATED,
                    created_at=record.created_at,
                    external_ref=f"prs/{request.repo_id}/closed/{request.work_item_id}.json",
                )
            ).persisted
            if not ok:
                raise ForgeLedgerFailed("COMPENSATED not persisted")


def make_local_forge(
    settings: Any,
    *,
    permits: PermitRegistry,
    events: EventSink,
    kill_flag: KillFlag,
) -> LocalForge:
    """Build the local forge from the lead's settings object (`config.Settings`): paths from
    `forge_dir`, the registered sources and default branches, host-git timeouts from
    `hostgit.timeout_s` (L-I22: 30 s, never the runner's 60 s default) and
    `forge.push_timeout_s` (60 s, push and remote creation only)."""
    s = settings
    git = HostGit(s.hostgit_state_dir, timeout_s=s.hostgit.timeout_s)
    push_git = HostGit(s.hostgit_state_dir / "push", timeout_s=s.forge.push_timeout_s)
    return LocalForge(
        git=git,
        push_git=push_git,
        permits=permits,
        events=events,
        kill_flag=kill_flag,
        forge_dir=s.forge_dir,
        records_dir=s.data_dir / "prs",
        source_for=s.repo_source,
        default_branch_for=lambda repo_id: s.repo(repo_id).default_branch,
        mirrors_dir=s.mirrors_dir,
    )
