# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The GitHub forge: the P3-04a implementation of the P2-02 `Forge` interface.

Sources: 03 §4, §9, §10; 04 POL-10, POL-12, POL-22, POL-25; 00 §7 H3; REG D12, T-05, T-10, T-26;
15 L-E29, L-E11, L-H10, L-H19, L-H26; 14 L78, L86, L199; 16 L-I21.

* One repository, one token. The forge is bound to exactly one registered `repo_id` and one
  allowlisted `owner/repo`; any other name is refused before any effect (POL-12).
* Every public method needs a gate-issued single-use permit (`verify` first, `consume`
  immediately before the effect). The public surface is exactly the six contract methods.
* Host git only through `sentinel.hostgit` (the commit is built like the local forge builds it;
  the push goes through `AskpassHostGit`). This module starts no process.
* All HTTP goes through `GithubApi.request` (fixed endpoint allowlist). The forge has no method
  and no endpoint to merge, delete a branch, force-push, comment, label, review, close, edit an
  issue, dispatch a workflow or change a setting (03 §6; POL-13). `delete_branch` and `close_pr`
  spend their permit and refuse: compensation is a human command (L86).
* No retry loop (L-I21). Ledger: INTENT, kill re-check, consume, effect, COMMITTED or FAILED. An
  unknown outcome leaves the INTENT and raises `ForgeInDoubt` (D12; 14 L199).
* PR records are kept at `<records_dir>/<repo_id>/<ULID>.json` and `.md` like the local forge
  (14 L199), so `trace verify` reads them; `external_ref` is the PR URL.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Protocol

from sentinel.domain.actions import CodeAction
from sentinel.domain.events import EventScope, EventSink, TraceHead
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
from sentinel.forge.github_api import (
    GithubApi,
    GithubPermanentError,
    GithubTransientError,
    PullRequestWriter,
)
from sentinel.forge.ledger import LedgerWriter
from sentinel.forge.local import COMMIT_EMAIL, COMMIT_NAME, check_item_branch, commit_message
from sentinel.forge.records import atomic_write, file_lock, render_markdown
from sentinel.hostgit import GitCommandFailed, GitRefused, HostGit, HostGitError, IndexEntry

#: GitHub's limits: refuse, never truncate (15 L-H19).
MAX_TITLE_CHARS: Final = 256
MAX_BODY_CHARS: Final = 65536

_FILE_MODES = {"100644": 0o100644, "100755": 0o100755}
_OID_RE = re.compile(r"[0-9a-f]{40}")
#: Markers in git's own stderr that prove the remote did not take the push.
_NOT_PUSHED_MARKERS: Final[tuple[tuple[str, str], ...]] = (
    ("[rejected]", "rejected"),
    ("[remote rejected]", "rejected"),
    ("Authentication failed", "auth"),
    ("returned error: 401", "auth"),
    ("returned error: 403", "auth"),
    ("returned error: 404", "not_found"),
    ("Could not resolve host", "unreachable"),
    ("Failed to connect", "unreachable"),
)


class HttpsPusher(Protocol):
    """The seam for the one https push (`github_git.TokenPusher` in production)."""

    def push_https(self, git_dir: Path, remote_url: str, oid: str, dst_ref: str) -> None: ...


def _require_full_evidence(evidence: tuple[Evidence, ...]) -> None:
    """V1-V6 all passed for this diff; `not_built` V6 never passes on GitHub (L-E11; POL-12)."""
    by_kind = {e.kind: e for e in evidence}
    for kind in EvidenceKind:
        ev = by_kind.get(kind)
        if ev is None or ev.status is not EvidenceStatus.PASSED:
            raise ForgeRefused(f"{kind.value} evidence is missing or not passed (POL-12)")


def _push_failure_class(exc: HostGitError) -> str | None:
    """A named class when the push provably did not land, else None (unknown outcome)."""
    if isinstance(exc, GitRefused):
        return "refused"
    if isinstance(exc, GitCommandFailed):
        stderr = exc.stderr.decode("utf-8", "replace")
        for marker, name in _NOT_PUSHED_MARKERS:
            if marker in stderr:
                return name
    return None


class GithubForge:
    """Push clone + GitHub API. Constructor arguments are private: the public surface is the
    six `Forge` methods only."""

    def __init__(
        self,
        *,
        git: HostGit,
        pusher: HttpsPusher,
        api: GithubApi,
        permits: PermitRegistry,
        events: EventSink,
        kill_flag: KillFlag,
        repo_id: str,
        forge_dir: Path,
        records_dir: Path,
        source_for: Callable[[str], Path],
        default_branch_for: Callable[[str], str],
        max_prs_per_hour: int = 5,
    ) -> None:
        self._git = git
        self._pusher = pusher
        self._api = api
        self._permits = permits
        self._events = events
        self._kill = kill_flag
        self._repo_id = repo_id
        self._forge_dir = forge_dir
        self._records_dir = records_dir
        self._source_for = source_for
        self._default_branch_for = default_branch_for
        self._max_prs_per_hour = max_prs_per_hour
        self._writer = PullRequestWriter(api)  # the only write object; built here only
        self._ledger = LedgerWriter(events)

    # ------------------------------------------------------------------ small helpers

    def _alive(self, cancel: CancellationToken) -> None:
        if self._kill.is_engaged() or cancel.is_cancelled():
            raise ForgeKilled("kill or cancellation set; no effect")

    def _check_repo(self, repo_id: str) -> None:
        """POL-12: exactly one repository; text never selects another."""
        if repo_id != self._repo_id:
            raise ForgeRefused("repository is not the allowlisted one (POL-12)")

    def _clone_path(self) -> Path:
        return self._forge_dir / "clones" / f"{self._repo_id}.git"

    def _record_paths(self, work_item_id: str) -> tuple[Path, Path, Path]:
        base = self._records_dir / self._repo_id
        return (
            base / f"{work_item_id}.json",
            base / f"{work_item_id}.md",
            base / f".{work_item_id}.lock",
        )

    @staticmethod
    def _is_repo(path: Path) -> bool:
        return (path / "HEAD").is_file() and (path / "objects").is_dir()

    def _ensure_clone(self) -> Path:
        """The separate clean push clone, made from the registered source (never mounted)."""
        clone = self._clone_path()
        if not self._is_repo(clone):
            clone.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            try:
                self._git.clone_bare(self._source_for(self._repo_id), clone)
            except HostGitError:
                raise ForgeFailed("could not create the push clone") from None
        return clone

    @property
    def _remote_url(self) -> str:
        return f"https://github.com/{self._api.owner_repo}.git"

    # ------------------------------------------------------------------ commit

    def commit(
        self, request: CommitRequest, *, permit: Permit, cancel: CancellationToken
    ) -> CommitResult:
        binding = binding_for(CodeAction.COMMIT, request)
        self._permits.verify(permit, binding)
        self._alive(cancel)
        self._check_repo(request.repo_id)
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
        self._alive(cancel)
        self._permits.consume(permit, binding)
        try:
            with self._git.temporary_index() as index:
                self._git.read_tree(git_dir, index, base_tree)
                self._git.update_index_cacheinfo(git_dir, index, index_entries)
                tree = self._git.write_tree(git_dir, index)
            if tree != request.expected_tree:
                raise ForgeRefused("the named paths do not produce the evidence diff_hash")
            commit_id = self._git.commit_tree(
                git_dir,
                tree,
                [request.base_commit],
                commit_message(request.work_item_id, request.run_id),
                name=COMMIT_NAME,
                email=COMMIT_EMAIL,
            )
            clone = self._ensure_clone()
            self._git.fetch_commit(clone, git_dir, commit_id, f"refs/staged/{commit_id}")
        except HostGitError:
            raise ForgeFailed("the commit could not be built") from None
        return CommitResult(commit_id=commit_id, tree_id=tree)

    # ------------------------------------------------------------------ stage (push_branch)

    def push_branch(
        self, request: PushRequest, *, permit: Permit, cancel: CancellationToken
    ) -> PushResult:
        """STAGE the branch: the external push happens inside `open_pr`, after every one of its
        preconditions (P3-04r M4; L-E29), so a refused PR never leaves a pushed ref. This call
        checks the commit is in the push clone and the branch is free (M3), spends its permit
        and records the staging. It has no external effect and writes no ledger entry; the
        `push_branch` ledger entry (INTENT, COMMITTED or FAILED) is written by `open_pr`."""
        binding = binding_for(CodeAction.PUSH_BRANCH, request)
        self._permits.verify(permit, binding)
        self._alive(cancel)
        self._check_repo(request.repo_id)
        branch = check_item_branch(
            request.branch, request.work_item_id, self._default_branch_for(request.repo_id)
        )
        clone = self._clone_path()
        try:
            if not self._is_repo(clone):
                raise ForgeRefused("the commit is not staged in the push clone")
            self._git.resolve_commit(clone, request.commit_id)
        except HostGitError:
            raise ForgeRefused("the commit is not staged in the push clone") from None
        self._refuse_if_in_doubt(request.work_item_id)
        pushed = self._read_marker("pushed", request.work_item_id)
        if pushed is not None and pushed != request.commit_id:
            # M3: the item branch already exists at another commit; it is never moved.
            raise ForgeRefused("the item branch is already pushed at another commit (POL-12)")
        self._permits.consume(permit, binding)
        try:
            self._write_marker("staged", request.work_item_id, request.commit_id)
        except OSError:
            raise ForgeFailed("the staging could not be recorded") from None
        return PushResult(
            branch=branch, commit_id=request.commit_id, remote_ref=f"refs/heads/{branch}"
        )

    def _marker_path(self, kind: str, work_item_id: str) -> Path:
        return self._forge_dir / kind / self._repo_id / work_item_id

    def _read_marker(self, kind: str, work_item_id: str) -> str | None:
        try:
            return self._marker_path(kind, work_item_id).read_text(encoding="utf-8").strip()
        except OSError:
            return None

    def _clear_marker(self, kind: str, work_item_id: str) -> None:
        with contextlib.suppress(OSError):
            self._marker_path(kind, work_item_id).unlink()

    def _refuse_if_in_doubt(self, work_item_id: str) -> None:
        if self._read_marker("inflight", work_item_id) is not None:
            raise ForgeRefused("a previous push is in doubt; reconcile it first (D12)")

    def _write_marker(self, kind: str, work_item_id: str, commit_id: str) -> None:
        path = self._marker_path(kind, work_item_id)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        atomic_write(path, commit_id + "\n")

    def _check_staged(self, request: OpenPrRequest) -> None:
        """The request's commit was staged by this forge, and its tree is the evidenced one
        (M2; POL-12: an unmodified tree id)."""
        self._refuse_if_in_doubt(request.work_item_id)
        if self._read_marker("staged", request.work_item_id) != request.commit_id:
            raise ForgeRefused("the branch is not pushed")
        try:
            tree = self._git.resolve_tree(self._clone_path(), request.commit_id)
        except HostGitError:
            raise ForgeRefused("the commit is not in the push clone") from None
        if tree != request.tree_id:
            raise ForgeRefused("the commit's tree is not the evidenced tree (POL-12)")
        pushed = self._read_marker("pushed", request.work_item_id)
        if pushed is not None and pushed != request.commit_id:
            raise ForgeRefused("the item branch is already pushed at another commit (POL-12)")

    def _recent_pr_count(self, now: datetime) -> int:
        """PRs this forge created for the repository in the last hour (records, under the lock)."""
        directory = self._records_dir / self._repo_id
        count = 0
        for path in directory.glob("*.json") if directory.is_dir() else ():
            try:
                record = PrRecord.model_validate_json(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if (now - record.created_at).total_seconds() < 3600:
                count += 1
        return count

    def _push(
        self,
        request: OpenPrRequest,
        cancel: CancellationToken,
        consume: Callable[[], None],
    ) -> None:
        """The external push: ledger INTENT, kill re-check, permit, push, marker, COMMITTED."""
        clone = self._clone_path()
        ref = f"refs/heads/{request.branch}"
        args = {
            "run_id": request.run_id,
            "action": LedgerAction.PUSH_BRANCH,
            "work_item_id": request.work_item_id,
            "target": request.branch,
            "created_at": datetime.now(UTC),
        }
        if not self._ledger.write(
            self._ledger.entry(status=LedgerStatus.INTENT, external_ref=ref, **args)
        ).persisted:
            raise ForgeLedgerFailed("INTENT not persisted; the push does not run")
        try:
            self._alive(cancel)
            consume()
        except (ForgeKilled, PermitRefused):
            self._ledger.write(self._ledger.entry(status=LedgerStatus.FAILED, **args))
            raise
        try:
            # Left in place on an unknown outcome: no second push until a human reconciles.
            self._write_marker("inflight", request.work_item_id, request.commit_id)
        except OSError:
            self._ledger.write(self._ledger.entry(status=LedgerStatus.FAILED, **args))
            raise ForgeFailed("the push could not be recorded") from None
        try:
            # Never forced, never the default branch, never a refspec from text: the runner
            # builds `<oid>:refs/heads/sentinel/<ULID>` and the remote refuses a non-fast-forward.
            self._pusher.push_https(clone, self._remote_url, request.commit_id, ref)
        except HostGitError as exc:
            failure = _push_failure_class(exc)
            if failure is None:
                # The push process ran and the outcome is unknown: the INTENT stays (D12).
                raise ForgeInDoubt(
                    "the push outcome is unknown; the ledger entry is IN_DOUBT"
                ) from None
            self._clear_marker("inflight", request.work_item_id)
            self._ledger.write(self._ledger.entry(status=LedgerStatus.FAILED, **args))
            raise ForgeFailed(f"the push failed ({failure})") from None
        try:
            self._write_marker("pushed", request.work_item_id, request.commit_id)
        except OSError:
            raise ForgeInDoubt(
                "the push landed but its marker was not written; the ledger entry is IN_DOUBT"
            ) from None
        self._clear_marker("inflight", request.work_item_id)
        if not self._ledger.write(
            self._ledger.entry(status=LedgerStatus.COMMITTED, external_ref=ref, **args)
        ).persisted:
            raise ForgeLedgerFailed("COMMITTED not persisted; the INTENT stays for the reconciler")

    # ------------------------------------------------------------------ pull request

    def open_pr(
        self, request: OpenPrRequest, *, permit: Permit, cancel: CancellationToken
    ) -> PrRecord:
        """One action: every precondition, then the push (if not yet pushed), then the PR. A
        refusal before the push leaves no pushed ref (L-E29). One permit covers both effects;
        it is consumed immediately before the first one."""
        binding = binding_for(CodeAction.OPEN_PR, request)
        self._permits.verify(permit, binding)
        self._alive(cancel)
        self._check_repo(request.repo_id)
        check_item_branch(
            request.branch, request.work_item_id, self._default_branch_for(request.repo_id)
        )
        if request.base_branch != self._default_branch_for(request.repo_id):
            raise ForgeRefused("the base is not the configured default branch (POL-12)")
        _require_full_evidence(request.evidence)
        self._check_staged(request)
        # M5: send exactly the request's text, which the permit hash covers; refuse when absent
        # or over a limit before anything is written (15 L-H19). The forge adds nothing.
        title, body = self._text(request)
        json_path, md_path, lock_path = self._record_paths(request.work_item_id)
        consumed = False

        def consume() -> None:
            nonlocal consumed
            self._permits.consume(permit, binding)
            consumed = True

        with file_lock(lock_path):
            existing = self._lookup(request.branch)  # read-only; any state
            if existing is not None:
                return self._reuse(existing, request, permit, binding, json_path, md_path)
            if self._recent_pr_count(datetime.now(UTC)) >= self._max_prs_per_hour:
                raise ForgeRefused("the pull-request rate limit is reached (POL-12)")
            ref = f"prs/{request.repo_id}/{request.work_item_id}.json"
            args = {
                "run_id": request.run_id,
                "action": LedgerAction.OPEN_PR,
                "work_item_id": request.work_item_id,
                "target": request.branch,
                "created_at": datetime.now(UTC),
            }
            # N1: the open_pr INTENT comes BEFORE the push and names the ref it may push, so a
            # crash at any later point leaves an open INTENT that the reconciler reports
            # IN_DOUBT; the PR lookup by head then decides (D12).
            if not self._ledger.write(
                self._ledger.entry(
                    status=LedgerStatus.INTENT, external_ref=f"refs/heads/{request.branch}", **args
                )
            ).persisted:
                raise ForgeLedgerFailed("INTENT not persisted; nothing is pushed")
            try:
                if self._read_marker("pushed", request.work_item_id) != request.commit_id:
                    self._push(request, cancel, consume)
                self._alive(cancel)
                if not consumed:
                    consume()
            except (ForgeInDoubt, ForgeLedgerFailed):
                raise  # the INTENT stays open for the reconciler
            except (ForgeKilled, PermitRefused, ForgeFailed, ForgeRefused):
                self._ledger.write(self._ledger.entry(status=LedgerStatus.FAILED, **args))
                raise
            head = self._events.head(EventScope.RUN, request.run_id)
            pr = self._create(request, args, title, body)
            record = self._record(request, head, self._pr_url(pr), datetime.now(UTC))
            self._store(record, request, json_path, md_path)
            if not self._ledger.write(
                self._ledger.entry(status=LedgerStatus.COMMITTED, external_ref=ref, **args)
            ).persisted:
                raise ForgeLedgerFailed(
                    "COMMITTED not persisted; the INTENT stays for the reconciler"
                )
            return record

    def _create(
        self, request: OpenPrRequest, args: dict[str, Any], title: str, body: str
    ) -> dict[str, Any]:
        """POST the pull request once. A definite refusal is FAILED; an unknown result is looked
        up by head, and without an answer it is IN_DOUBT. Never a blind retry (03 §10; D12)."""
        pr: dict[str, Any] | None = None
        try:
            response = self._writer.create(
                title=title, body=body, head=request.branch, base=request.base_branch
            )
            if not isinstance(response.data, dict) or not self._valid_pr(
                response.data, request.branch
            ):
                raise GithubTransientError("unreadable pull request answer")
            pr = response.data
        except GithubTransientError as exc:
            if exc.not_sent:
                self._ledger.write(self._ledger.entry(status=LedgerStatus.FAILED, **args))
                raise
            pr = self._adopt_by_lookup(request)
            if pr is None:
                raise ForgeInDoubt(
                    "the pull-request outcome is unknown; the ledger entry is IN_DOUBT"
                ) from None
            return pr
        except GithubPermanentError as exc:
            pr = self._adopt_by_lookup(request)  # 422 "already exists": only an exact match
            if pr is None:
                if exc.status is None:
                    # An answer we could not read or bound: the PR may exist (L4).
                    raise ForgeInDoubt(
                        "the pull-request outcome is unknown; the ledger entry is IN_DOUBT"
                    ) from None
                self._ledger.write(self._ledger.entry(status=LedgerStatus.FAILED, **args))
                raise
            return pr
        except (ForgeFailed, ForgeRefused):
            self._ledger.write(self._ledger.entry(status=LedgerStatus.FAILED, **args))
            raise
        # This POST itself returned the PR (201): the effect is certain.
        if pr["head"]["sha"] != request.commit_id:
            # It exists at another commit: COMMITTED, and the action ends as an error.
            self._ledger.write(
                self._ledger.entry(
                    status=LedgerStatus.COMMITTED, external_ref=self._pr_url(pr), **args
                )
            )
            raise ForgeFailed("the pull request head is not the commit of the request")
        return pr

    def _reuse(
        self,
        pr: dict[str, Any],
        request: OpenPrRequest,
        permit: Permit,
        binding: Any,
        json_path: Path,
        md_path: Path,
    ) -> PrRecord:
        """One PR per work item: an existing PR for the head (any state) is reused. The permit is
        still spent (no exempt method). A PR at another commit is never overwritten."""
        if pr["head"]["sha"] != request.commit_id:
            raise ForgeRefused("a pull request for this branch exists at another commit")
        self._permits.consume(permit, binding)
        record = self._read_record(json_path)
        if record is not None and record.commit_id == request.commit_id:
            return record
        head = self._events.head(EventScope.RUN, request.run_id)
        record = self._record(request, head, self._pr_url(pr), datetime.now(UTC))
        self._store(record, request, json_path, md_path)
        # The PR exists but this forge has no record of making it: a crash after the POST. Close
        # the open_pr entry the crash left (N1); the PR lookup decided it.
        self._ledger.write(
            self._ledger.entry(
                run_id=request.run_id,
                action=LedgerAction.OPEN_PR,
                work_item_id=request.work_item_id,
                target=request.branch,
                status=LedgerStatus.COMMITTED,
                created_at=datetime.now(UTC),
                external_ref=f"prs/{request.repo_id}/{request.work_item_id}.json",
            )
        )
        return record

    # ------------------------------------------------------------------ API reads

    @staticmethod
    def _valid_pr(pr: dict[str, Any], branch: str) -> bool:
        head = pr.get("head")
        url = pr.get("html_url")
        return (
            isinstance(head, dict)
            and isinstance(head.get("sha"), str)
            and _OID_RE.fullmatch(head["sha"]) is not None
            and head.get("ref") == branch
            and isinstance(url, str)
            and url.startswith("https://github.com/")
        )

    def _pr_url(self, pr: dict[str, Any]) -> str:
        url = str(pr["html_url"])
        if not url.startswith(f"https://github.com/{self._api.owner_repo}/pull/"):
            raise ForgeFailed("the pull request is not in the allowlisted repository")
        return url

    def _lookup(self, branch: str) -> dict[str, Any] | None:
        """The PR whose head is this branch of the allowlisted repository, in any state."""
        found = self._lookup_all(branch)
        return found[0] if found else None

    def _lookup_all(self, branch: str) -> list[dict[str, Any]]:
        owner = self._api.owner_repo.split("/", 1)[0]
        response = self._api.request(
            "GET",
            f"/repos/{self._api.owner_repo}/pulls",
            query={"head": f"{owner}:{branch}", "state": "all", "per_page": 5},
        )
        if not isinstance(response.data, list):
            raise GithubTransientError("unreadable pull request list")
        matches: list[dict[str, Any]] = []
        for item in response.data:
            if isinstance(item, dict) and self._valid_pr(item, branch):
                head = item["head"]
                repo = head.get("repo")
                user = head.get("user")
                if (
                    not isinstance(repo, dict)
                    or str(repo.get("full_name", "")).lower() != self._api.owner_repo.lower()
                ):
                    continue  # a fork, or a deleted fork, is not ours (L6)
                if isinstance(user, dict) and str(user.get("login", "")).lower() != owner.lower():
                    continue
                matches.append(item)
        return matches

    def _safe_lookup(self, branch: str) -> dict[str, Any] | None:
        try:
            return self._lookup(branch)
        except ForgeError:
            return None

    def _adopt_by_lookup(self, request: OpenPrRequest) -> dict[str, Any] | None:
        """After an unknown or 422 answer: None when no PR exists for the head. A PR counts as
        OURS only if exactly one PR matches, it is open, and its head sha, head ref, base ref and
        both repositories equal the request's and the allowlisted ones (case-insensitive where
        GitHub is). Anything else is IN_DOUBT and the INTENT stays open for the reconciler."""
        try:
            found = self._lookup_all(request.branch)
        except ForgeError:
            raise ForgeInDoubt(
                "the pull-request outcome is unknown; the ledger entry is IN_DOUBT"
            ) from None
        if not found:
            return None
        if len(found) == 1 and self._is_exactly_ours(found[0], request):
            return found[0]
        raise ForgeInDoubt(
            "a pull request exists that is not provably ours; the ledger entry is IN_DOUBT"
        )

    def _is_exactly_ours(self, pr: dict[str, Any], request: OpenPrRequest) -> bool:
        repo = self._api.owner_repo.lower()
        head, base = pr.get("head"), pr.get("base")
        if not isinstance(head, dict) or not isinstance(base, dict):
            return False
        head_repo, base_repo = head.get("repo"), base.get("repo")
        return (
            pr.get("state") == "open"
            and head.get("sha") == request.commit_id
            and str(head.get("ref", "")).lower() == request.branch.lower()
            and str(base.get("ref", "")).lower() == request.base_branch.lower()
            and isinstance(head_repo, dict)
            and str(head_repo.get("full_name", "")).lower() == repo
            and isinstance(base_repo, dict)
            and str(base_repo.get("full_name", "")).lower() == repo
        )

    # ------------------------------------------------------------------ records

    @staticmethod
    def _text(request: OpenPrRequest) -> tuple[str, str]:
        """The request's own title and body: the permit binds them (P3-04r M5). Absent text is
        refused on the GitHub forge; GitHub's limits refuse, never truncate (15 L-H19)."""
        title, body = request.title, request.body
        if title is None or body is None:
            raise ForgeRefused("the pull-request title and body are required on GitHub (POL-10)")
        if (
            not title.strip()
            or len(title) > MAX_TITLE_CHARS
            or len(body) > MAX_BODY_CHARS
            or "\x00" in title + body
        ):
            raise ForgeRefused("the pull-request title or body is empty or over GitHub's limit")
        return title, body

    def _record(
        self, request: OpenPrRequest, head: TraceHead, external_ref: str, now: datetime
    ) -> PrRecord:
        return PrRecord(
            forge=ForgeKind.GITHUB,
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
                    kind=e.kind, status=e.status, exit_code=e.exit_code, diff_hash=e.diff_hash
                )
                for e in request.evidence
            ),
            v6_label=None,
            external_ref=external_ref,
            created_at=now,
        )

    def _store(
        self, record: PrRecord, request: OpenPrRequest, json_path: Path, md_path: Path
    ) -> None:
        try:
            json_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if request.title is not None and request.body is not None:
                atomic_write(md_path, f"# {request.title}\n\n{request.body}\n")
            else:
                atomic_write(md_path, render_markdown(record, request.flags))
            atomic_write(json_path, record.model_dump_json(indent=2) + "\n")
        except OSError:
            # The PR exists on GitHub; the local copy is missing. The INTENT stays (D12).
            raise ForgeInDoubt(
                "the pull request exists but its record was not written; IN_DOUBT"
            ) from None

    @staticmethod
    def _read_record(json_path: Path) -> PrRecord | None:
        try:
            text = json_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError:
            raise ForgeFailed("the PR record cannot be read") from None
        try:
            return PrRecord.model_validate_json(text)
        except ValueError:
            raise ForgeFailed("the PR record is corrupt") from None

    # ------------------------------------------------------------------ find

    def find_pr(
        self, request: FindPrRequest, *, permit: Permit, cancel: CancellationToken
    ) -> PrRecord | None:
        binding = binding_for(CodeAction.FIND_PR, request)
        self._permits.verify(permit, binding)
        self._alive(cancel)
        self._check_repo(request.repo_id)
        self._permits.consume(permit, binding)
        branch = f"sentinel/{request.work_item_id}"
        pr = self._lookup(branch)
        if pr is None:
            return None
        json_path, _, _ = self._record_paths(request.work_item_id)
        record = self._read_record(json_path)
        if record is not None and record.commit_id == pr["head"]["sha"]:
            return record
        # A PR exists but the local record is missing or at another commit: rebuild from the
        # push clone's facts only; evidence is not recoverable from GitHub.
        try:
            tree = self._git.resolve_tree(self._clone_path(), pr["head"]["sha"])
        except HostGitError:
            raise ForgeFailed("a pull request exists but cannot be described") from None
        return PrRecord(
            forge=ForgeKind.GITHUB,
            work_item_id=request.work_item_id,
            run_id=request.run_id,
            repo_id=request.repo_id,
            branch=branch,
            base_branch=str(
                pr.get("base", {}).get("ref") or self._default_branch_for(request.repo_id)
            ),
            commit_id=pr["head"]["sha"],
            tree_id=tree,
            chain_head=self._events.head(EventScope.RUN, request.run_id),
            evidence_summary=(),
            v6_label=None,
            external_ref=self._pr_url(pr),
            created_at=datetime.now(UTC),
        )

    # ------------------------------------------------------------------ compensation (L86)

    def delete_branch(
        self, request: CompensationRequest, *, permit: Permit, cancel: CancellationToken
    ) -> None:
        """No endpoint and no git operation deletes a remote branch: a human command (L86)."""
        binding = binding_for(CodeAction.DELETE_BRANCH, request)
        self._permits.verify(permit, binding)
        self._alive(cancel)
        self._check_repo(request.repo_id)
        self._permits.consume(permit, binding)
        raise ForgeUnsupported("branch deletion on GitHub is a human action")

    def close_pr(
        self, request: CompensationRequest, *, permit: Permit, cancel: CancellationToken
    ) -> None:
        """SENTINEL never closes a pull request (03 §6; 00 §7 H3): a human action."""
        binding = binding_for(CodeAction.CLOSE_PR, request)
        self._permits.verify(permit, binding)
        self._alive(cancel)
        self._check_repo(request.repo_id)
        self._permits.consume(permit, binding)
        raise ForgeUnsupported("closing a pull request on GitHub is a human action")


__all__ = ["GithubForge", "HttpsPusher"]
