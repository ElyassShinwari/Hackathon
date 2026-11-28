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

COMMITTED is written on these five paths only (P3-04b-fix3; D12). Each needs its own proof:
1. `push_branch`, in `_push`: the one push process returned success and the `pushed` marker is
   written. No lookup ever writes a `push_branch` entry.
2. `open_pr`, in `open_pr` after `_create`: THIS POST returned 201 with a PR that passes
   `_is_exact_open_match`.
3. `open_pr`, in `_create`: THIS POST returned 201 with a PR that does not pass it. The effect is
   certain: COMMITTED with the PR URL, then `ForgeFailed`.
4. `open_pr`, in `open_pr` after `_create` -> `_adopt_by_lookup`: the POST's outcome is unknown
   (timeout, 5xx, unreadable answer) or refused (4xx), and the lookup lists exactly one PR, which
   passes `_is_exact_open_match`.
5. `open_pr`, in `_reuse`: the lookup BEFORE the POST (a rerun) lists exactly one PR, which passes
   `_is_exact_open_match`, and this forge holds no record of it.

On paths 2-5, everything else raises `ForgeInDoubt` and leaves the INTENT open for the
reconciler. That covers no listed PR after an unknown outcome or a 422, more than one listed PR,
a closed or merged PR, another head SHA (a prefix too), head ref or base, a fork, and an
unreadable or incomplete list. `open_pr` FAILED is written only after the pre-POST lookup listed
no PR of ours, and only when this attempt sent no POST (kill, permit, push failure, connection
never made) or GitHub definitely refused it: 401 or 403, or another 4xx except 422 when the
lookup after it lists no PR. Never while an earlier attempt's POST is still in doubt (the
`posted` marker, written before every POST and removed once its outcome is known; R4-1): the
ledger key is per item, so that FAILED would close the earlier IN_DOUBT too. A PR this forge
already recorded at the request's commit is returned with no ledger write. Every `open_pr` and
`push_branch` entry's `target` names the branch, commit and tree of its attempt (R4-2).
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
#: A pull-request page of one repository; group 1 is `owner/repo` (ASCII only, so lowering it is
#: a plain ASCII case fold).
_PR_URL_RE = re.compile(
    r"https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100})/pull/[1-9][0-9]{0,9}"
)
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

    def _effect_scope(self, run_id: str, cancel: CancellationToken) -> Any:
        """The push process and the API requests of a side effect carry the kill flag and the
        run's token (RT-OPS-01..03; KS-I1, 16 L-K14 KILL-5): each is re-checked immediately
        before it starts, and a kill stops one in flight (an unknown outcome: IN_DOUBT)."""
        from sentinel.killswitch.children import host_call_scope

        return host_call_scope(
            run_id, lambda: self._kill.is_engaged() or cancel.is_cancelled(), cancel
        )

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

    @staticmethod
    def _ledger_target(request: OpenPrRequest) -> str:
        """R4-2: every `open_pr` and `push_branch` entry names the branch, the commit and the tree
        of its attempt, so reconciliation sees what each attempt pushed. `LedgerEntry` has no
        typed field for them yet (a lead contract request)."""
        return f"{request.branch} commit={request.commit_id} tree={request.tree_id}"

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
            "target": self._ledger_target(request),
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
            with self._effect_scope(request.run_id, cancel):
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
            listed = self._list_for_head(request.branch)  # read-only; any state
            ours = self._ours(listed, request.branch)
            if ours:
                return self._reuse(listed, ours, request, permit, binding, json_path, md_path)
            if self._recent_pr_count(datetime.now(UTC)) >= self._max_prs_per_hour:
                raise ForgeRefused("the pull-request rate limit is reached (POL-12)")
            ref = f"prs/{request.repo_id}/{request.work_item_id}.json"
            args = {
                "run_id": request.run_id,
                "action": LedgerAction.OPEN_PR,
                "work_item_id": request.work_item_id,
                "target": self._ledger_target(request),
                "created_at": datetime.now(UTC),
            }
            # R4-1: an earlier attempt's POST whose outcome is still unknown. The ledger key is
            # per item, so while it is open this attempt writes no FAILED (see `_fail`).
            earlier = self._read_marker("posted", request.work_item_id) is not None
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
                self._fail(args, earlier)
                raise
            head = self._events.head(EventScope.RUN, request.run_id)
            # RT-OPS-03: the POST (and a lookup after a lost answer) is re-checked before it is
            # sent and aborted by a kill while in flight; its outcome is then IN_DOUBT.
            with self._effect_scope(request.run_id, cancel):
                pr = self._create(request, args, title, body, earlier)
            record = self._record(request, head, self._pr_url(pr), datetime.now(UTC))
            self._store(record, request, json_path, md_path)
            if not self._ledger.write(
                self._ledger.entry(status=LedgerStatus.COMMITTED, external_ref=ref, **args)
            ).persisted:
                raise ForgeLedgerFailed(
                    "COMMITTED not persisted; the INTENT stays for the reconciler"
                )
            self._clear_marker("posted", request.work_item_id)
            return record

    def _fail(self, args: dict[str, Any], earlier: bool) -> None:
        """This attempt's `open_pr` FAILED. The ledger key is per item, so a FAILED would also
        close an EARLIER attempt's IN_DOUBT (P3-04r R4-1). While an earlier POST's outcome is
        unknown (`earlier`), nothing is written and the open INTENT stays for the reconciler."""
        if not earlier:
            self._ledger.write(self._ledger.entry(status=LedgerStatus.FAILED, **args))

    def _not_created(self, args: dict[str, Any], earlier: bool) -> None:
        """This attempt's POST provably created nothing: FAILED, and its own `posted` marker goes.
        With an earlier POST still in doubt, both stay and the attempt ends IN_DOUBT (R4-1)."""
        if earlier:
            raise ForgeInDoubt(
                "an earlier pull-request attempt is still IN_DOUBT; this attempt created nothing "
                "and its INTENT stays open"
            ) from None
        self._fail(args, earlier)
        self._clear_marker("posted", str(args["work_item_id"]))

    def _create(
        self, request: OpenPrRequest, args: dict[str, Any], title: str, body: str, earlier: bool
    ) -> dict[str, Any]:
        """POST the pull request once. Returns the PR only when THIS POST returned it and it
        passes `_is_exact_open_match` (path 2), or when the lookup after an unknown or refused
        answer adopts exactly one exact match (path 4). Never a blind retry (03 §10; D12).

        The `posted` marker is written before the POST and removed only once the outcome is
        known: a COMMITTED, or a FAILED of a POST that provably created nothing."""
        pr: dict[str, Any] | None = None
        try:
            self._write_marker("posted", request.work_item_id, request.commit_id)
        except OSError:
            self._fail(args, earlier)
            raise ForgeFailed("the pull request could not be recorded before the POST") from None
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
                self._not_created(args, earlier)
                raise
            pr = self._adopt_by_lookup(request)
            if pr is None:
                raise ForgeInDoubt(
                    "the pull-request outcome is unknown; the ledger entry is IN_DOUBT"
                ) from None
            return pr
        except GithubPermanentError as exc:
            pr = self._adopt_by_lookup(request)
            if pr is None:
                if exc.status is None or exc.status == 422:
                    # An answer we could not read or bound (L4), or a 422: GitHub's "a pull
                    # request already exists" is a 422 too (its body is never read), so a PR may
                    # exist that the list does not show yet (P3-04r R3-2).
                    raise ForgeInDoubt(
                        "the pull-request outcome is unknown; the ledger entry is IN_DOUBT"
                    ) from None
                self._not_created(args, earlier)  # R4-1: IN_DOUBT while an earlier POST is
                raise
            return pr
        except (ForgeFailed, ForgeRefused):
            self._not_created(args, earlier)
            raise
        # THIS POST returned the PR (201): the effect is certain.
        if self._is_exact_open_match(pr, request):
            return pr  # path 2: `open_pr` stores the record and writes COMMITTED
        url = self._repo_pr_url(pr)
        if url is None:
            raise ForgeInDoubt(
                "a pull request was created but the answer names none of the allowlisted "
                "repository; the ledger entry is IN_DOUBT"
            )
        # Path 3: it exists, but not as requested (e.g. the head moved, L7): COMMITTED, and the
        # action ends as an error.
        if not self._ledger.write(
            self._ledger.entry(status=LedgerStatus.COMMITTED, external_ref=url, **args)
        ).persisted:
            raise ForgeLedgerFailed("COMMITTED not persisted; the INTENT stays for the reconciler")
        self._clear_marker("posted", request.work_item_id)
        raise ForgeFailed("the pull request is not the one the request asked for")

    def _reuse(
        self,
        listed: list[Any],
        ours: list[dict[str, Any]],
        request: OpenPrRequest,
        permit: Permit,
        binding: Any,
        json_path: Path,
        md_path: Path,
    ) -> PrRecord:
        """The lookup BEFORE the POST lists a PR of ours for the head (a rerun). One PR per work
        item (03 §9); the permit is still spent on success (no exempt method).

        * This forge recorded the item's PR at this commit: it is returned in any state, with no
          ledger write. A listed PR at another commit is refused, never overwritten.
        * No such record (a crash or IN_DOUBT after an earlier POST): COMMITTED only when exactly
          one PR is listed and it passes `_is_exact_open_match` (path 5). Anything else, such as
          closed, merged, another base, or two PRs, raises `ForgeInDoubt`. The open INTENT stays
          for the reconciler, and a human decides (D12)."""
        record = self._read_record(json_path)
        if record is not None and record.commit_id == request.commit_id:
            if any(pr["head"]["sha"] != request.commit_id for pr in ours):
                raise ForgeRefused("a pull request for this branch exists at another commit")
            self._permits.consume(permit, binding)
            return record
        pr = self._the_one_exact_match(listed, request)
        self._permits.consume(permit, binding)
        head = self._events.head(EventScope.RUN, request.run_id)
        record = self._record(request, head, self._pr_url(pr), datetime.now(UTC))
        self._store(record, request, json_path, md_path)
        # Path 5: the PR is exactly ours but this forge has no record of making it, so a crash
        # or an unknown answer came after the POST. Close the open_pr entry it left (N1).
        if not self._ledger.write(
            self._ledger.entry(
                run_id=request.run_id,
                action=LedgerAction.OPEN_PR,
                work_item_id=request.work_item_id,
                target=self._ledger_target(request),
                status=LedgerStatus.COMMITTED,
                created_at=datetime.now(UTC),
                external_ref=f"prs/{request.repo_id}/{request.work_item_id}.json",
            )
        ).persisted:
            raise ForgeLedgerFailed("COMMITTED not persisted; the INTENT stays for the reconciler")
        self._clear_marker("posted", request.work_item_id)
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

    def _is_allowlisted_repo(self, repo: Any) -> bool:
        """A repository object naming the allowlisted `owner/repo`. Only the owner and repository
        names compare without case, as GitHub's do. ASCII only, so no Unicode case fold (such as
        the Kelvin sign) can turn another name into ours."""
        if not isinstance(repo, dict):
            return False
        name = repo.get("full_name")
        return (
            isinstance(name, str)
            and name.isascii()
            and name.lower() == self._api.owner_repo.lower()
        )

    def _repo_pr_url(self, pr: dict[str, Any]) -> str | None:
        """The PR's page URL when it is a pull request of the allowlisted repository, else None."""
        url = pr.get("html_url")
        if not isinstance(url, str):
            return None
        match = _PR_URL_RE.fullmatch(url)
        if match is None or match.group(1).lower() != self._api.owner_repo.lower():
            return None
        return url

    def _pr_url(self, pr: dict[str, Any]) -> str:
        url = self._repo_pr_url(pr)
        if url is None:
            raise ForgeFailed("the pull request is not in the allowlisted repository")
        return url

    def _is_exact_open_match(self, pr: Any, request: OpenPrRequest) -> bool:
        """THE one rule for "this PR is exactly the one `request` asks for" (P3-04b-fix3). Paths
        2, 4 and 5 of the module docstring write COMMITTED only through it.

        The PR must be open and not merged. Its head SHA must be a full 40-character ID equal to
        `request.commit_id`; a prefix never matches. Its head ref must be exactly the request's
        `sentinel/<ULID>` branch, and its base ref exactly the request's base. Its head and base
        repositories must both be the allowlisted one; only owner and repository names compare
        without case. Its URL must be a pull request of that repository."""
        if not isinstance(pr, dict):
            return False
        head, base = pr.get("head"), pr.get("base")
        if not isinstance(head, dict) or not isinstance(base, dict):
            return False
        sha = head.get("sha")
        return (
            pr.get("state") == "open"
            and pr.get("merged", False) is False
            and pr.get("merged_at") is None
            and isinstance(sha, str)
            and _OID_RE.fullmatch(sha) is not None
            and sha == request.commit_id
            and request.branch == f"sentinel/{request.work_item_id}"
            and head.get("ref") == request.branch
            and base.get("ref") == request.base_branch
            and self._is_allowlisted_repo(head.get("repo"))
            and self._is_allowlisted_repo(base.get("repo"))
            and self._repo_pr_url(pr) is not None
        )

    def _the_one_exact_match(self, listed: list[Any], request: OpenPrRequest) -> dict[str, Any]:
        """Exactly one PR is listed for the head, and it passes `_is_exact_open_match`. Any other
        list, including a second PR in any state or a fork, raises `ForgeInDoubt`."""
        pr = listed[0] if len(listed) == 1 else None
        if isinstance(pr, dict) and self._is_exact_open_match(pr, request):
            return pr
        raise ForgeInDoubt(
            "a pull request exists that is not provably ours; the ledger entry is IN_DOUBT"
        )

    def _list_for_head(self, branch: str) -> list[Any]:
        """Every PR GitHub lists for `owner:branch`, in any state and unfiltered. A list that is
        not complete on one page is unreadable, never a shorter answer."""
        owner = self._api.owner_repo.split("/", 1)[0]
        response = self._api.request(
            "GET",
            f"/repos/{self._api.owner_repo}/pulls",
            query={"head": f"{owner}:{branch}", "state": "all", "per_page": 5},
        )
        if not isinstance(response.data, list):
            raise GithubTransientError("unreadable pull request list")
        if response.next_page is not None:
            raise GithubTransientError("the pull request list for one head spans pages")
        return list(response.data)

    def _ours(self, listed: list[Any], branch: str) -> list[dict[str, Any]]:
        """The listed PRs whose head is this branch of the allowlisted repository (L6). This
        filter only decides whether a PR exists for the head; it never adopts one."""
        owner = self._api.owner_repo.split("/", 1)[0]
        matches: list[dict[str, Any]] = []
        for item in listed:
            if isinstance(item, dict) and self._valid_pr(item, branch):
                head = item["head"]
                if not self._is_allowlisted_repo(head.get("repo")):
                    continue  # a fork, or a deleted fork, is not ours (L6)
                user = head.get("user")
                if isinstance(user, dict) and str(user.get("login", "")).lower() != owner.lower():
                    continue
                matches.append(item)
        return matches

    def _lookup(self, branch: str) -> dict[str, Any] | None:
        """The first PR whose head is this branch of the allowlisted repository, in any state
        (`find_pr` only: a read that writes no ledger entry)."""
        found = self._ours(self._list_for_head(branch), branch)
        return found[0] if found else None

    def _adopt_by_lookup(self, request: OpenPrRequest) -> dict[str, Any] | None:
        """After an unknown or refused POST (path 4): None when GitHub lists no PR at all for
        the head. Otherwise the PR, if `_the_one_exact_match` holds, else `ForgeInDoubt`. An
        unreadable lookup is `ForgeInDoubt` too; the INTENT stays open for the reconciler."""
        try:
            listed = self._list_for_head(request.branch)
        except ForgeError:
            raise ForgeInDoubt(
                "the pull-request outcome is unknown; the ledger entry is IN_DOUBT"
            ) from None
        if not listed:
            return None
        return self._the_one_exact_match(listed, request)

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
