# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The worktree manager: the local mirror, the run's git directory and the run's worktrees
(P2-05b).

Sources: 03 §8 (Worktree, Mounts), §9 (host git), §10; 04 §4.4 (triage `revision` row), POL-21,
POL-22, §4.6; 13 §2 L66; 14 §2 L123, L125, L126, L130, L135, L141, L170, L171, L187, L189 N3,
N8; brief A, P2-05 shared section (b) and P2-05b items 4-5.

Internal. Only the Sandbox class module imports it, and calls it only after the action-method
preamble (permit, then POL-23, then the kill flag and the token; 14 L18, L120, L187, L189 N8).
It takes no permit. Every host git call goes through `sentinel.hostgit` (14 L124), with the
settings' timeout (16 L-I22). Results are facts: handles and typed errors, never an outcome.

Layout:
* The mirror: `.sentinel/mirrors/<repo_id>/`, a bare repository, not configurable (L170). It is
  cloned with `--no-local --no-hardlinks` (so `transfer.fsckObjects` checks every object, L171),
  or fetched, from `[repos.<repo_id>].source` over the `file` protocol only (L125). It is never
  the local forge's remote (L141).
* The run's git directory: `.sentinel/rungit/<run_id>.git`, a bare repository that borrows the
  mirror's objects read-only through `objects/info/alternates`. Objects that later steps write
  (P2-06b's Workspace `diff()`, L134) go there, never into the mirror.
* The worktrees: below the configured worktree root (default: the system temporary directory),
  outside the data directory, in one owner-only directory per run, `sentinel-run-<run_id>/`,
  each worktree in its own directory `wt-rev-<random>` or `wt-tree-<random>` (L126). A
  worktree is a plain directory with no `.git` entry, holding exactly the tree (L66, L123).
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import os
import re
import secrets
import shutil
import stat
import tempfile
import time
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Final

from sentinel.domain.grammars import (
    GIT_OBJECT_ID_RE,
    REPO_ID_RE,
    TRIAGE_REVISION_RE,
    ULID_RE,
    matches,
)
from sentinel.domain.sandbox import (
    PrepareFromRevisionRequest,
    PrepareFromTreeRequest,
    WorktreeHandle,
)
from sentinel.hostgit import GitNotFound, GitRefused, HostGit, HostGitError
from sentinel.sandbox.materialise import (
    TreePlan,
    TreeRefused,
    WorktreeCancelled,
    WorktreeError,
    check_cancel,
    plan_tree,
    write_plan,
)

if TYPE_CHECKING:
    from sentinel.config import Settings
    from sentinel.domain.run import CancellationToken

__all__ = [
    "MirrorError",
    "ReleaseResult",
    "RevisionError",
    "TreeRefused",
    "WorktreeCancelled",
    "WorktreeError",
    "WorktreeManager",
]

#: Data-directory subdirectory of the run git directories.
RUN_GIT_SUBDIR: Final = "rungit"
#: Name prefix of a run's owner-only directory below the worktree root.
RUN_DIR_PREFIX: Final = "sentinel-run-"
_WORKTREE_NAME_RE: Final = re.compile(r"wt-(?:rev|tree)-[0-9a-f]{16}", re.ASCII)
_SHA1_RE: Final = re.compile(r"[0-9a-f]{40}", re.ASCII)
#: A triage value that may also be an abbreviated commit ID (04 §4.4 grammar, lower-case hex).
_ABBREV_RE: Final = re.compile(r"[0-9a-f]{7,40}", re.ASCII)
#: A configured default branch: plain ref components only, so no `~`, `^`, `:`, `@{`, glob or
#: option syntax can reach git (the runner's own code-ref check then applies too, L205).
_BRANCH_COMPONENT: Final = r"[A-Za-z0-9_][A-Za-z0-9._-]{0,99}"
_DEFAULT_BRANCH_RE: Final = re.compile(
    rf"{_BRANCH_COMPONENT}(?:/{_BRANCH_COMPONENT}){{0,9}}", re.ASCII
)
#: A URL scheme, or git's scp-like `host:path` form: anything but a local path.
_SCHEME_RE: Final = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://")
_FILE_URL: Final = "file://"
_DIR_FLAGS: Final = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
#: How long to wait for another process's mirror update.
_MIRROR_LOCK_WAIT_S: Final = 120.0
#: One character of `tempfile.mkdtemp`'s random name part (lower-case letters, digits, `_`).
_MKDTEMP_PART: Final = "[a-z0-9_]"


def _staging_prefix(repo_id: str) -> str:
    """The staging directory of a first-time mirror clone is `.clone.<repo_id>.<random>`. A
    repository ID never holds a `.` (REPO_ID_RE), so the name names exactly one repository.
    No lock file (`.<repo_id>.lock`: one `.` after the first character, a staging name has
    two) and no mirror (no leading `.`) has that shape (RT-ACT-03)."""
    return f".clone.{repo_id}."


def _is_own_staging(name: str, repo_id: str) -> bool:
    """True only for a staging directory name of this repository (RT-ACT-03): the current
    shape, or `.clone-<repo_id>-<8 random>` of earlier versions, matched with mkdtemp's exact
    8 characters so that `.clone-app-v2-<random>` is never `app`'s. Anything else is left."""
    rid = re.escape(repo_id)
    return (
        re.fullmatch(rf"\.clone\.{rid}\.{_MKDTEMP_PART}+", name, re.ASCII) is not None
        or re.fullmatch(rf"\.clone-{rid}-{_MKDTEMP_PART}{{8}}", name, re.ASCII) is not None
    )


class RevisionError(WorktreeError):
    """The revision fails the grammar, resolves to no commit, or to more than one."""


class MirrorError(WorktreeError):
    """The mirror or the run's git directory could not be prepared: the source is not a local
    repository, uses another protocol than `file`, or fails the object check."""


class ReleaseResult(StrEnum):
    REMOVED = "removed"
    KEPT = "kept"
    ABSENT = "absent"


def _is_within(child: Path, parent: Path) -> bool:
    return child == parent or parent in child.parents


def _real(path: Path) -> Path:
    return Path(os.path.realpath(path))


class WorktreeManager:
    """Prepares and releases the run's worktrees. Reached only through the Sandbox class."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._git: HostGit | None = None

    # ------------------------------------------------------------------ paths

    def mirror_path(self, repo_id: str) -> Path:
        """`.sentinel/mirrors/<repo_id>/`, whatever the configuration says (L170)."""
        return self._settings.mirrors_dir / self._repo_id(repo_id)

    def run_git_dir(self, run_id: str) -> Path:
        return self._settings.data_dir / RUN_GIT_SUBDIR / f"{self._run_id(run_id)}.git"

    def run_directory(self, run_id: str) -> Path:
        """The run's owner-only directory below the worktree root (L126). A killed run's
        worktrees stay here, inert, for the kill report (L130)."""
        return self._settings.worktree_root / f"{RUN_DIR_PREFIX}{self._run_id(run_id)}"

    # ------------------------------------------------------------------ checks

    @staticmethod
    def _run_id(value: object) -> str:
        if not isinstance(value, str) or not matches(ULID_RE, value):
            raise WorktreeError("bad_run_id", "the run ID is not a ULID")
        return value

    @staticmethod
    def _repo_id(value: object) -> str:
        if not isinstance(value, str) or not matches(REPO_ID_RE, value):
            raise WorktreeError("bad_repo_id", "the repository ID is not valid")
        return value

    def _hostgit(self) -> HostGit:
        if self._git is None:
            try:
                self._git = HostGit(
                    self._settings.hostgit_state_dir, timeout_s=self._settings.hostgit.timeout_s
                )
            except HostGitError as exc:
                raise WorktreeError("host_git_unavailable", "host git is not usable") from exc
        return self._git

    # ------------------------------------------------------------------ the mirror

    def _source(self, repo_id: str) -> Path:
        try:
            entry = self._settings.repo(repo_id)
        except Exception:
            raise MirrorError("repo_not_registered", "the repository is not registered") from None
        raw = entry.source
        if raw.startswith(_FILE_URL):
            local = raw[len(_FILE_URL) :]
            if not local.startswith("/"):
                raise MirrorError("protocol_not_file", "only a local file:// source is allowed")
            path = Path(os.path.normpath(local))
        elif _SCHEME_RE.match(raw) or ":" in raw.split("/", 1)[0]:
            raise MirrorError("protocol_not_file", "only the file protocol is allowed")
        else:
            path = self._settings.repo_source(repo_id)
        if not path.is_absolute() or not path.is_dir() or path.is_symlink():
            raise MirrorError("source_missing", "the source repository is not a local directory")
        if _is_within(_real(path), _real(self._settings.mirrors_dir)):
            raise MirrorError("source_is_mirror", "the source must not be a mirror (L170)")
        return path

    @contextlib.contextmanager
    def _mirror_lock(self, repo_id: str, cancel: CancellationToken):  # type: ignore[no-untyped-def]
        mirrors = self._settings.mirrors_dir
        mirrors.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = os.lstat(mirrors)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            raise MirrorError("mirror_not_ours", "the mirrors directory is not ours")
        flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC
        fd = os.open(mirrors / f".{repo_id}.lock", flags, 0o600)
        try:
            deadline = time.monotonic() + _MIRROR_LOCK_WAIT_S
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    check_cancel(cancel)
                    if time.monotonic() > deadline:
                        raise MirrorError(
                            "mirror_busy", "the mirror is locked by another process"
                        ) from None
                    time.sleep(0.05)
            yield
        finally:
            os.close(fd)

    def _ensure_mirror(self, repo_id: str, cancel: CancellationToken) -> Path:
        source = self._source(repo_id)
        mirror = self.mirror_path(repo_id)
        git = self._hostgit()
        with self._mirror_lock(repo_id, cancel):
            check_cancel(cancel)
            if os.path.lexists(mirror):
                info = os.lstat(mirror)
                if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
                    raise MirrorError("mirror_not_ours", "the mirror is not a directory of ours")
                try:
                    git.fetch_mirror(mirror, source)
                except HostGitError as exc:
                    raise MirrorError("fetch_failed", "the mirror fetch failed") from exc
                return mirror
            # A clone interrupted earlier left only its staging directory. We hold this
            # repository's lock only, so only its own staging names are swept: another
            # repository's clone may be staging right now (RT-ACT-03).
            with os.scandir(self._settings.mirrors_dir) as found:
                stale = [
                    Path(entry.path)
                    for entry in found
                    if _is_own_staging(entry.name, repo_id) and entry.is_dir(follow_symlinks=False)
                ]
            for path in stale:
                shutil.rmtree(path, ignore_errors=True)
            staging = Path(
                tempfile.mkdtemp(prefix=_staging_prefix(repo_id), dir=self._settings.mirrors_dir)
            )
            try:
                git.clone_bare(source, staging)
                os.rename(staging, mirror)
            except BaseException as exc:
                shutil.rmtree(staging, ignore_errors=True)
                if isinstance(exc, HostGitError):
                    raise MirrorError(
                        "clone_failed", "the mirror clone failed (object check or source)"
                    ) from exc
                raise
            return mirror

    def _ensure_run_git_dir(self, run_id: str, mirror: Path) -> Path:
        root = self._settings.data_dir / RUN_GIT_SUBDIR
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = os.lstat(root)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            raise MirrorError("run_git_dir_not_ours", "the run git root is not ours")
        git_dir = self.run_git_dir(run_id)
        if os.path.lexists(git_dir):
            self._check_run_git_dir(git_dir, mirror)
            return git_dir
        try:
            self._hostgit().init_run_git_dir(git_dir, mirror / "objects")
        except HostGitError as exc:
            raise MirrorError("run_git_dir_failed", "the run git directory failed") from exc
        return git_dir

    def _check_run_git_dir(self, git_dir: Path, mirror: Path) -> None:
        """The run's git directory exists, is ours and borrows exactly this mirror."""
        try:
            info = os.lstat(git_dir)
            fd = os.open(git_dir / "objects" / "info" / "alternates", os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            raise MirrorError("run_git_dir_missing", "the run git directory is missing") from None
        try:
            content = os.read(fd, 8192)
        finally:
            os.close(fd)
        expected = f"{mirror / 'objects'}\n".encode()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or content != expected:
            raise MirrorError("run_git_dir_mismatch", "the run git directory is not this run's")

    # ------------------------------------------------------------------ revisions

    def _default_branch_ref(self, repo_id: str) -> str:
        """`refs/heads/<default_branch>` of the registered repository, refused unless the
        configured name is a plain branch name (L205)."""
        try:
            branch = self._settings.repo(repo_id).default_branch
        except Exception:
            raise MirrorError("repo_not_registered", "the repository is not registered") from None
        parts = branch.split("/") if isinstance(branch, str) else []
        if (
            not isinstance(branch, str)
            or _DEFAULT_BRANCH_RE.fullmatch(branch) is None
            or ".." in branch
            or any(part.endswith((".", ".lock")) for part in parts)
        ):
            raise RevisionError(
                "invalid_default_branch", "the configured default branch is not a branch name"
            )
        return f"refs/heads/{branch}"

    def _resolve_default_branch(self, mirror: Path, ref: str) -> str:
        """The default branch's head, peeled to a commit through the runner, which applies its
        own code-ref check and `--end-of-options`. Only `refs/heads/` is consulted."""
        try:
            return self._hostgit().resolve_commit(mirror, ref)
        except (GitNotFound, GitRefused):
            raise RevisionError(
                "default_branch_unresolvable",
                "the configured default branch does not resolve to a commit",
            ) from None
        except HostGitError as exc:
            raise RevisionError("resolve_failed", "the revision could not be resolved") from exc

    def _resolve_revision(self, mirror: Path, revision: str) -> str:
        """Exactly one commit in the mirror (04 §4.4): a full object ID, or a branch or tag
        name, or an abbreviated commit ID, each peeled to a commit with `--end-of-options`."""
        git = self._hostgit()
        if matches(GIT_OBJECT_ID_RE, revision):
            if _SHA1_RE.fullmatch(revision) is None:
                raise RevisionError(
                    "unsupported_object_format", "only SHA-1 repositories are supported"
                )
            candidates = [revision]
        else:
            candidates = [f"refs/heads/{revision}", f"refs/tags/{revision}"]
            if _ABBREV_RE.fullmatch(revision):
                candidates.append(revision)
        commits: set[str] = set()
        for candidate in candidates:
            try:
                commits.add(git.resolve_commit(mirror, candidate))
            except (GitNotFound, GitRefused):
                continue
            except HostGitError as exc:
                raise RevisionError("resolve_failed", "the revision could not be resolved") from exc
        if not commits:
            raise RevisionError("unresolvable", "the revision does not resolve to a commit")
        if len(commits) > 1:
            raise RevisionError("ambiguous", "the revision resolves to more than one commit")
        return commits.pop()

    # ------------------------------------------------------------------ worktrees

    def _check_root(self) -> Path:
        root = self._settings.worktree_root
        data = _real(self._settings.data_dir)
        project = _real(self._settings.project_root)
        if not root.is_absolute():
            raise WorktreeError("worktree_root_relative", "the worktree root is not absolute")
        real_root = _real(root)
        if _is_within(real_root, data) or _is_within(real_root, project):
            raise WorktreeError(
                "worktree_root_inside_data",
                "the worktree root must lie outside the data directory and the checkout (L126)",
            )
        return root

    def _open_run_directory(self, run_id: str, *, create: bool) -> int | None:
        """An fd of the run's owner-only directory (mode 0700, owned by this user)."""
        root = self._check_root()
        if create:
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
        name = f"{RUN_DIR_PREFIX}{run_id}"
        try:
            root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        except FileNotFoundError:
            return None
        try:
            if create:
                with contextlib.suppress(FileExistsError):
                    os.mkdir(name, 0o700, dir_fd=root_fd)
            try:
                fd = os.open(name, _DIR_FLAGS, dir_fd=root_fd)
            except FileNotFoundError:
                return None
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise WorktreeError(
                        "run_directory_not_ours", "the run directory is not a directory"
                    ) from None
                raise
        finally:
            os.close(root_fd)
        if os.fstat(fd).st_uid != os.getuid():
            os.close(fd)
            raise WorktreeError("run_directory_not_ours", "the run directory is not ours")
        os.fchmod(fd, 0o700)
        return fd

    def _materialise(
        self, run_id: str, kind: str, git_dir: Path, plan: TreePlan, cancel: CancellationToken
    ) -> Path:
        run_fd = self._open_run_directory(run_id, create=True)
        assert run_fd is not None
        name = f"wt-{kind}-{secrets.token_hex(8)}"
        path = self.run_directory(run_id) / name
        try:
            os.mkdir(name, 0o700, dir_fd=run_fd)
            wt_fd = os.open(name, _DIR_FLAGS, dir_fd=run_fd)
            try:
                write_plan(
                    self._hostgit(),
                    git_dir,
                    plan,
                    wt_fd,
                    cancel=cancel,
                    max_bytes=self._settings.sandbox.max_tree_bytes,
                )
                os.fchmod(wt_fd, 0o755)
            finally:
                os.close(wt_fd)
        except WorktreeCancelled:
            # A cancel stops the step: the partial worktree stays, owner-only and inert (L130).
            raise WorktreeCancelled(partial=str(path)) from None
        except BaseException as exc:
            with contextlib.suppress(OSError):
                shutil.rmtree(name, dir_fd=run_fd)
            if isinstance(exc, OSError):
                raise WorktreeError("write_failed", "the worktree could not be written") from exc
            raise
        finally:
            os.close(run_fd)
        return path

    def prepare_from_revision(
        self, request: PrepareFromRevisionRequest, *, cancel: CancellationToken
    ) -> WorktreeHandle:
        """The run's worktree at a revision of the mirror (03 §8; 04 §4.4; L125).

        Order: the grammar (defence in depth, L135), the mirror, the revision, the tree check;
        only then the run's git directory and the worktree. An invalid or unresolvable
        revision, or a refused tree, creates no git directory and no worktree. A revision of
        None is the repository's configured default branch (L205).
        """
        run_id = self._run_id(request.run_id)
        repo_id = self._repo_id(request.repo_id)
        revision = request.revision
        default_ref: str | None = None
        if revision is None:
            # None means the repository's configured default branch, resolved by code (L205).
            default_ref = self._default_branch_ref(repo_id)
        elif not isinstance(revision, str) or not (
            matches(TRIAGE_REVISION_RE, revision) or matches(GIT_OBJECT_ID_RE, revision)
        ):
            raise RevisionError("invalid_revision", "the revision fails the 04 §4.4 grammar")
        if shutil.rmtree.avoids_symlink_attacks is not True:
            raise WorktreeError("unsafe_platform", "safe recursive removal is not available")
        check_cancel(cancel)
        mirror = self._ensure_mirror(repo_id, cancel)
        check_cancel(cancel)
        if default_ref is not None:
            commit = self._resolve_default_branch(mirror, default_ref)
        else:
            assert revision is not None
            commit = self._resolve_revision(mirror, revision)
        try:
            tree = self._hostgit().resolve_tree(mirror, commit)
        except HostGitError as exc:
            raise RevisionError("resolve_failed", "the commit has no readable tree") from exc
        check_cancel(cancel)
        plan = plan_tree(
            self._hostgit(),
            mirror,
            tree,
            cancel=cancel,
            max_bytes=self._settings.sandbox.max_tree_bytes,
        )
        check_cancel(cancel)
        git_dir = self._ensure_run_git_dir(run_id, mirror)
        check_cancel(cancel)
        path = self._materialise(run_id, "rev", git_dir, plan, cancel)
        return WorktreeHandle(
            run_id=run_id,
            repo_id=repo_id,
            path=str(path),
            git_dir=str(git_dir),
            base_commit=commit,
            base_tree=tree,
            checked_out_tree=tree,
        )

    def prepare_from_tree(
        self, request: PrepareFromTreeRequest, *, cancel: CancellationToken
    ) -> WorktreeHandle:
        """A fresh worktree holding exactly `tree_id` from the run's git directory, so that
        V1's re-run and V2-V4 test what will be committed (13 §2 L66)."""
        run_id = self._run_id(request.run_id)
        repo_id = self._repo_id(request.repo_id)
        base = request.base
        tree_id = request.tree_id
        if not isinstance(tree_id, str) or _SHA1_RE.fullmatch(tree_id) is None:
            raise WorktreeError("bad_tree_id", "the tree ID is not a full SHA-1 object ID")
        if base.run_id != run_id or base.repo_id != repo_id:
            raise WorktreeError("handle_mismatch", "the base handle belongs to another run")
        git_dir = self.run_git_dir(run_id)
        if base.git_dir != str(git_dir):
            raise WorktreeError("handle_mismatch", "the base handle names another git directory")
        if shutil.rmtree.avoids_symlink_attacks is not True:
            raise WorktreeError("unsafe_platform", "safe recursive removal is not available")
        self._check_run_git_dir(git_dir, self.mirror_path(repo_id))
        check_cancel(cancel)
        try:
            peeled = self._hostgit().resolve_tree(git_dir, tree_id)
        except HostGitError as exc:
            raise TreeRefused(
                "tree_not_found", "the tree is not in the run's git directory"
            ) from exc
        if peeled != tree_id:
            raise TreeRefused("not_a_tree", "the object is not a tree")
        plan = plan_tree(
            self._hostgit(),
            git_dir,
            tree_id,
            cancel=cancel,
            max_bytes=self._settings.sandbox.max_tree_bytes,
        )
        check_cancel(cancel)
        path = self._materialise(run_id, "tree", git_dir, plan, cancel)
        return WorktreeHandle(
            run_id=run_id,
            repo_id=repo_id,
            path=str(path),
            git_dir=str(git_dir),
            base_commit=base.base_commit,
            base_tree=base.base_tree,
            checked_out_tree=tree_id,
        )

    def release(self, handle: WorktreeHandle, *, failed: bool = False) -> ReleaseResult:
        """Remove the worktree, or keep it when the run failed and the configuration says so
        (03 §8). Never follows a symlink; never touches the mirror or the run's git directory.
        A killed run's worktree is not released here: the gate is closed (POL-18; L130)."""
        run_id = self._run_id(handle.run_id)
        path = Path(handle.path)
        if path.parent != self.run_directory(run_id) or not _WORKTREE_NAME_RE.fullmatch(path.name):
            raise WorktreeError("handle_mismatch", "the handle names no worktree of this run")
        if failed and self._settings.sandbox.keep_worktree_on_failure:
            return ReleaseResult.KEPT
        if shutil.rmtree.avoids_symlink_attacks is not True:
            raise WorktreeError("unsafe_platform", "safe recursive removal is not available")
        run_fd = self._open_run_directory(run_id, create=False)
        if run_fd is None:
            return ReleaseResult.ABSENT
        try:
            try:
                info = os.lstat(path.name, dir_fd=run_fd)
            except FileNotFoundError:
                return ReleaseResult.ABSENT
            if not stat.S_ISDIR(info.st_mode):
                raise WorktreeError("not_a_directory", "the worktree path is not a directory")
            try:
                shutil.rmtree(path.name, dir_fd=run_fd)
            except OSError as exc:
                raise WorktreeError("remove_failed", "the worktree could not be removed") from exc
        finally:
            os.close(run_fd)
        with contextlib.suppress(OSError):
            os.rmdir(self.run_directory(run_id))  # only when no other worktree of the run is left
        return ReleaseResult.REMOVED
