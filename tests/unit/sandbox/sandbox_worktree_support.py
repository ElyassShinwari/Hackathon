# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Test support for the P2-05b worktree, mirror and materialiser tests.

Every repository is built in pytest's temporary directory with test-only git plumbing (a clean
environment and an explicit `--git-dir`), never against the project checkout. Crafted trees are
written as raw objects with `hash-object --literally`, the only way such objects can exist.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

from sentinel import hostgit
from sentinel.config import Settings, load_settings
from sentinel.domain.run import CancellationToken
from sentinel.domain.sandbox import PrepareFromRevisionRequest, PrepareFromTreeRequest

GIT = shutil.which("git", path=hostgit.FIXED_PATH)
REPO_ID = "demo"
RUN_ID = "01JD0000000000000000000001"
OTHER_RUN_ID = "01JD0000000000000000000002"
REGULAR = b"100644"
EXECUTABLE = b"100755"
TREE = b"40000"
SYMLINK = b"120000"
GITLINK = b"160000"


def plumb(git_dir: Path, *args: str, stdin: bytes | None = None) -> str:
    """Test-only git plumbing: clean environment, explicit --git-dir, temporary repositories."""
    assert GIT is not None
    env = {
        "PATH": hostgit.FIXED_PATH,
        "LC_ALL": "C",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "HOME": str(git_dir.parent),
    }
    result = subprocess.run(
        [GIT, f"--git-dir={git_dir}", *args],
        input=stdin,
        capture_output=True,
        env=env,
        cwd=git_dir.parent,
        check=True,
        timeout=60,
    )
    return result.stdout.decode().strip()


def blob(git_dir: Path, data: bytes) -> str:
    return plumb(git_dir, "hash-object", "-w", "--stdin", stdin=data)


def raw_tree(git_dir: Path, entries: list[tuple[bytes, bytes, str]], *, sort: bool = True) -> str:
    """Write a tree object from (mode, name, oid) entries, as raw bytes (`--literally`), so a
    test can also build trees that git itself would never write."""
    if sort:
        entries = sorted(entries, key=lambda e: e[1] + (b"/" if e[0] == TREE else b""))
    data = b"".join(mode + b" " + name + b"\0" + bytes.fromhex(oid) for mode, name, oid in entries)
    return plumb(git_dir, "hash-object", "--literally", "-t", "tree", "-w", "--stdin", stdin=data)


def commit(git_dir: Path, tree: str, parents: tuple[str, ...] = (), message: str = "m") -> str:
    args = ["-c", "user.name=SENTINEL test", "-c", "user.email=test@localhost", "commit-tree"]
    for parent in parents:
        args += ["-p", parent]
    return plumb(git_dir, *args, tree, "-m", message)


def tree_from_files(git_dir: Path, files: dict[str, tuple[bytes, bytes]]) -> str:
    """A valid nested tree from {path: (data, mode)}."""
    nested: dict = {}
    for path, (data, mode) in files.items():
        node = nested
        parts = path.split("/")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = (mode, blob(git_dir, data) if mode != GITLINK else data.decode())

    def build(node: dict) -> str:
        entries = []
        for name, value in node.items():
            if isinstance(value, dict):
                entries.append((TREE, name.encode(), build(value)))
            else:
                entries.append((value[0], name.encode(), value[1]))
        return raw_tree(git_dir, entries)

    return build(nested)


def make_source(
    root: Path, files: dict[str, tuple[bytes, bytes]], *, name: str = "source.git"
) -> tuple[Path, str, str]:
    """A bare source repository with one commit on `main`; returns (git dir, commit, tree)."""
    git_dir = root / name
    root.mkdir(parents=True, exist_ok=True)
    plumb(git_dir, "init", "--bare", "--quiet", "--template=")
    tree = tree_from_files(git_dir, files)
    head = commit(git_dir, tree)
    plumb(git_dir, "update-ref", "refs/heads/main", head)
    plumb(git_dir, "symbolic-ref", "HEAD", "refs/heads/main")
    return git_dir, head, tree


def add_commit(git_dir: Path, files: dict[str, tuple[bytes, bytes]], ref: str) -> tuple[str, str]:
    parent = plumb(git_dir, "rev-parse", "refs/heads/main")
    tree = tree_from_files(git_dir, files)
    new = commit(git_dir, tree, (parent,))
    plumb(git_dir, "update-ref", ref, new)
    return new, tree


SAMPLE_FILES: dict[str, tuple[bytes, bytes]] = {
    "README.txt": (b"line one\r\nline two\n", REGULAR),
    "pkg/__init__.py": (b"", REGULAR),
    "pkg/core.py": (b"def f():\n    return 1\n", REGULAR),
    "tests/__init__.py": (b"", REGULAR),
    "tests/test_core.py": (
        b"from pkg.core import f\n\ndef test_f():\n    assert f() == 1\n",
        REGULAR,
    ),
    "tools/run.sh": (b"#!/bin/sh\necho run\n", EXECUTABLE),
    # Content that filters would change: kept byte for byte (no .gitattributes conversion).
    ".gitattributes": (b"*.txt text eol=crlf\n*.py export-ignore\n* filter=smudgeme\n", REGULAR),
    "data/binary.bin": (bytes(range(256)) * 4, REGULAR),
}


def make_settings(
    tmp_path: Path,
    source: Path | str | None,
    *,
    keep: bool = False,
    max_tree_bytes: int | None = None,
    worktree_root: Path | None = None,
    repo_id: str = REPO_ID,
    default_branch: str = "main",
) -> Settings:
    project = tmp_path / "project"
    project.mkdir(parents=True, exist_ok=True)
    root = worktree_root if worktree_root is not None else tmp_path / "worktrees"
    lines = [
        'data_dir = ".sentinel"',
        "",
        f"[repos.{repo_id}]",
        f'source = "{source}"' if source is not None else "",
        f'default_branch = "{default_branch}"',
        'test_command = "pytest"',
        'lint_command = "ruff check --no-cache ."',
        "",
        "[sandbox]",
        f'worktree_root = "{root}"',
        f"keep_worktree_on_failure = {'true' if keep else 'false'}",
    ]
    if max_tree_bytes is not None:
        lines.append(f"max_tree_bytes = {max_tree_bytes}")
    (project / "sentinel.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return load_settings(project, environ={"HOME": str(tmp_path / "home")})


def revision_request(revision: str, run_id: str = RUN_ID) -> PrepareFromRevisionRequest:
    return PrepareFromRevisionRequest(run_id=run_id, repo_id=REPO_ID, revision=revision)


def tree_request(base, tree_id: str) -> PrepareFromTreeRequest:  # type: ignore[no-untyped-def]
    return PrepareFromTreeRequest(
        run_id=base.run_id, repo_id=base.repo_id, base=base, tree_id=tree_id
    )


def token() -> CancellationToken:
    return CancellationToken()


def snapshot(directory: Path) -> dict[str, str]:
    """Every entry below `directory` (links not followed) with a content digest, for
    before-and-after comparisons."""
    found: dict[str, str] = {}
    if not directory.exists():
        return found
    for base, dirs, files in os.walk(directory, followlinks=False):
        for name in dirs + files:
            path = Path(base) / name
            rel = str(path.relative_to(directory))
            if path.is_symlink():
                found[rel] = "link:" + os.readlink(path)
            elif path.is_file():
                found[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
            else:
                found[rel] = "dir"
    return found


def worktree_files(path: Path) -> dict[str, tuple[bytes, int]]:
    """{relative path: (bytes, mode bits)} for every file below a worktree."""
    found: dict[str, tuple[bytes, int]] = {}
    for base, _dirs, files in os.walk(path, followlinks=False):
        for name in files:
            full = Path(base) / name
            found[str(full.relative_to(path))] = (full.read_bytes(), full.stat().st_mode & 0o7777)
    return found
