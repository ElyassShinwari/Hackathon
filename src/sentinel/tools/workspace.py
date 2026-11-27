# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The Workspace reads (P2-06b; 13 §2 L53, L66; 14 L134, L182; 04 POL-21, POL-22; 03 §4, §10).

- `diff`: (i) the full delta of the worktree against the base tree, found by walking the
  worktree without following links, so no ignore rule or attribute hides a file; (ii) the
  evidence tree ID, the base tree plus the named paths, built in a temporary index from the
  exact bytes, hashed without filters; (iii) the diff text between the two trees alone.
  It writes only content-addressed objects into the run's git directory (L134).
- `read_file_at_tree`: the exact bytes of one path at a tree ID; it writes nothing (L182).

Host git is reached only through `sentinel.hostgit`, built with `settings.hostgit.timeout_s`.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from pathlib import Path

from sentinel.domain.grammars import GIT_OBJECT_ID_RE, matches
from sentinel.domain.run import CancellationToken
from sentinel.domain.tools import RunContext, WorkspaceDiff
from sentinel.hostgit import HostGit, IndexEntry, TreeEntry
from sentinel.tools import safe_open as so

#: The most files one walk looks at, and the largest single file it hashes (no config key).
MAX_WORKSPACE_FILES = 200_000
MAX_WORKSPACE_FILE_BYTES = 64 * 1024 * 1024

_REGULAR_MODES = {"100644", "100755"}


class WorkspaceError(Exception):
    """The snapshot cannot be taken. The message names a reason, never file content."""


def blob_oid(data: bytes, object_id_length: int) -> str:
    """A git blob ID computed without filters; SHA-256 repositories have 64-hex IDs."""
    header = b"blob %d\0" % len(data)
    algorithm = hashlib.sha256 if object_id_length == 64 else hashlib.sha1
    return algorithm(header + data).hexdigest()


def walk_worktree(
    root: so.SafeRoot, cancel: CancellationToken | None = None
) -> Iterator[tuple[str, so.FileRead]]:
    """Every regular single-link file in the worktree, read whole, never through a link."""
    listed = root.list_files("", max_files=MAX_WORKSPACE_FILES, max_depth=64, cancel=cancel)
    if listed.truncated:
        raise WorkspaceError("the worktree has too many files")
    for path in listed.paths:
        if cancel is not None and cancel.is_cancelled():
            raise so.OperationCancelled("cancelled")
        try:
            yield path, root.read_file_whole(path, max_bytes=MAX_WORKSPACE_FILE_BYTES)
        except so.FileTooLarge:
            raise WorkspaceError("a worktree file is too large") from None
        except so.PathNotFound:
            continue


class GitWorkspace:
    """The `Workspace` of the P2-02 contract, over host git."""

    def __init__(self, git: HostGit) -> None:
        self._git = git

    def diff(
        self, ctx: RunContext, named_paths: tuple[str, ...], *, cancel: CancellationToken
    ) -> WorkspaceDiff:
        if ctx.worktree is None:
            raise WorkspaceError("no worktree is prepared for this run")
        wt = ctx.worktree
        git_dir = Path(wt.git_dir)
        base_tree = wt.base_tree
        id_len = len(base_tree)
        named = tuple(dict.fromkeys(so.normalize_path(p) for p in named_paths))
        if any(not p for p in named):
            raise WorkspaceError("a named path is empty")

        base: dict[str, TreeEntry] = {
            e.path: e for e in self._git.ls_tree(git_dir, base_tree, recursive=True)
        }
        delta: list[str] = []
        named_files: dict[str, so.FileRead] = {}
        seen: set[str] = set()
        with so.SafeRoot(wt.path) as root:
            for path, read in walk_worktree(root, cancel):
                seen.add(path)
                entry = base.get(path)
                exec_bit = bool(read.mode & 0o111)
                changed = (
                    entry is None
                    or entry.oid != blob_oid(read.data, id_len)
                    or (entry.mode == "100755") != exec_bit
                )
                if changed:
                    delta.append(path)
                if path in named:
                    named_files[path] = read
        for path, entry in base.items():
            # Only regular files are materialised (L123): others cannot be "deleted".
            if path not in seen and entry.type == "blob" and entry.mode in _REGULAR_MODES:
                delta.append(path)
        missing = [p for p in named if p not in named_files]
        if missing:
            raise WorkspaceError("a named path is not a regular file in the worktree")

        index_entries: list[IndexEntry] = []
        for path in named:
            read = named_files[path]
            oid = self._git.hash_object(git_dir, read.data, write=True)
            mode = 0o100755 if read.mode & 0o111 else 0o100644
            index_entries.append(IndexEntry(mode, oid, path))
        with self._git.temporary_index() as index:
            self._git.read_tree(git_dir, index, base_tree)
            self._git.update_index_cacheinfo(git_dir, index, index_entries)
            tree_id = self._git.write_tree(git_dir, index)
        if cancel.is_cancelled():
            raise so.OperationCancelled("cancelled")
        text = self._git.diff_tree_patch(git_dir, base_tree, tree_id).decode("utf-8", "replace")
        return WorkspaceDiff(delta_paths=tuple(sorted(delta)), tree_id=tree_id, diff_text=text)

    def read_file_at_tree(
        self, ctx: RunContext, tree_id: str, path: str, *, cancel: CancellationToken
    ) -> bytes:
        if ctx.worktree is None:
            raise WorkspaceError("no worktree is prepared for this run")
        if not matches(GIT_OBJECT_ID_RE, tree_id):
            raise WorkspaceError("not a full tree ID")
        if cancel.is_cancelled():
            raise so.OperationCancelled("cancelled")
        return self._git.read_file_at_tree(Path(ctx.worktree.git_dir), tree_id, path)
