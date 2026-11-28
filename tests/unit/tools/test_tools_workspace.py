# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Workspace diff() and read_file_at_tree (P2-06b acceptance a, j, j2; 04 POL-21, POL-22;
14 L53, L66, L134, L182)."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from tools_testkit import FakeMatchers, make_env

from sentinel import hostgit
from sentinel.config import ToolSettings
from sentinel.domain.run import CancellationToken
from sentinel.domain.tools import GitHistoryInput
from sentinel.hostgit import GitNotFound
from sentinel.tools.git_history import GitHistory
from sentinel.tools.safe_open import UnsafePath
from sentinel.tools.workspace import GitWorkspace, WorkspaceError

GIT = shutil.which("git", path=hostgit.FIXED_PATH)
pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH")

BASE = {"src/app.py": b"one\ntwo\n", "keep.txt": b"keep\n", "gone.txt": b"bye\n"}


@pytest.fixture
def env(tmp_path: Path):
    return make_env(tmp_path, [BASE])


def snapshot(*roots: Path) -> dict[str, str]:
    seen: dict[str, str] = {}
    for root in roots:
        for path in sorted(root.rglob("*")):
            if path.is_file() and not path.is_symlink():
                seen[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
    return seen


def objects(git_dir: Path) -> set[str]:
    return {str(p.relative_to(git_dir)) for p in (git_dir / "objects").rglob("*") if p.is_file()}


def independent_tree(env, named: list[str]) -> str:
    """The evidence tree computed with plain git, from the same bytes, outside the runner."""
    clean = {
        "PATH": hostgit.FIXED_PATH,
        "LC_ALL": "C",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "HOME": str(env.tmp),
        "GIT_INDEX_FILE": str(env.tmp / "independent-index"),
    }

    def git(*args: str, stdin: bytes | None = None) -> str:
        out = subprocess.run(
            [GIT, f"--git-dir={env.git_dir}", *args],
            input=stdin,
            capture_output=True,
            env=clean,
            cwd=env.tmp,
            check=True,
        )
        return out.stdout.decode().strip()

    git("read-tree", env.handle.base_tree)
    for rel in named:
        blob = git(
            "hash-object", "-w", "--no-filters", "--stdin", stdin=(env.worktree / rel).read_bytes()
        )
        git("update-index", "--add", "--cacheinfo", f"100644,{blob},{rel}")
    return git("write-tree")


def ws(env) -> GitWorkspace:
    return GitWorkspace(env.runner)


def test_delta_includes_untracked_ignored_changed_and_deleted_files(env) -> None:
    (env.worktree / "src/app.py").write_bytes(b"one\nTWO\n")
    (env.worktree / "new_untracked.py").write_bytes(b"x\n")
    (env.worktree / ".gitignore").write_text("hidden.txt\n*.log\n")
    (env.worktree / "hidden.txt").write_text("ignored by .gitignore\n")
    (env.worktree / "run.log").write_text("log\n")
    (env.worktree / "gone.txt").unlink()
    snapshot_diff = ws(env).diff(env.ctx, (), cancel=CancellationToken())
    assert set(snapshot_diff.delta_paths) == {
        "src/app.py",
        "new_untracked.py",
        ".gitignore",
        "hidden.txt",
        "run.log",
        "gone.txt",
    }
    assert "keep.txt" not in snapshot_diff.delta_paths


def test_an_info_exclude_in_the_run_git_dir_hides_nothing(env) -> None:
    (env.git_dir / "info").mkdir(exist_ok=True)
    (env.git_dir / "info" / "exclude").write_text("secret_note.txt\n")
    (env.worktree / "secret_note.txt").write_text("x\n")
    result = ws(env).diff(env.ctx, (), cancel=CancellationToken())
    assert "secret_note.txt" in result.delta_paths


def test_no_change_gives_the_base_tree_and_an_empty_diff(env) -> None:
    result = ws(env).diff(env.ctx, (), cancel=CancellationToken())
    assert result.delta_paths == () and result.tree_id == env.handle.base_tree
    assert result.diff_text == ""


def test_evidence_tree_equals_an_independent_computation(env) -> None:
    (env.worktree / "src/app.py").write_bytes(b"one\nTWO\n")
    (env.worktree / "new_untracked.py").write_bytes(b"x = 1\n")
    (env.worktree / "ignored_other.txt").write_bytes(b"not named\n")
    named = ("src/app.py", "new_untracked.py")
    result = ws(env).diff(env.ctx, named, cancel=CancellationToken())
    assert result.tree_id == independent_tree(env, list(named))
    assert result.tree_id != env.handle.base_tree
    assert "ignored_other.txt" in result.delta_paths  # in the delta, but not in the tree
    assert "+TWO" in result.diff_text and "-two" in result.diff_text
    assert "+x = 1" in result.diff_text and "ignored_other" not in result.diff_text


def test_the_tree_does_not_depend_on_filters_or_attributes(env) -> None:
    (env.worktree / ".gitattributes").write_text("*.txt filter=evil text eol=crlf\n")
    (env.worktree / "keep.txt").write_bytes(b"keep\nplus\n")
    result = ws(env).diff(env.ctx, ("keep.txt",), cancel=CancellationToken())
    assert result.tree_id == independent_tree(env, ["keep.txt"])


def test_only_objects_in_the_run_git_dir_change(env) -> None:
    (env.worktree / "src/app.py").write_bytes(b"one\nTWO\n")
    mirror = env.tmp / "mirror.git"
    before_other = snapshot(env.worktree, mirror, env.tmp / "source.git")
    before_objects = objects(env.git_dir)
    before_meta = {
        str(p.relative_to(env.git_dir)): p.read_bytes()
        for p in env.git_dir.rglob("*")
        if p.is_file() and "objects/" not in p.as_posix().split(env.git_dir.as_posix())[1]
    }
    ws(env).diff(env.ctx, ("src/app.py",), cancel=CancellationToken())
    assert snapshot(env.worktree, mirror, env.tmp / "source.git") == before_other
    after_meta = {
        str(p.relative_to(env.git_dir)): p.read_bytes()
        for p in env.git_dir.rglob("*")
        if p.is_file() and "objects/" not in p.as_posix().split(env.git_dir.as_posix())[1]
    }
    assert after_meta == before_meta  # no ref, HEAD or config change
    assert objects(env.git_dir) > before_objects  # content-addressed objects only


def test_a_named_path_that_is_missing_is_refused(env) -> None:
    with pytest.raises(WorkspaceError):
        ws(env).diff(env.ctx, ("nope.py",), cancel=CancellationToken())
    with pytest.raises((UnsafePath, GitNotFound)):
        ws(env).diff(env.ctx, ("../x",), cancel=CancellationToken())


def test_executable_bit_is_kept_in_the_tree(env) -> None:
    script = env.worktree / "run.sh"
    script.write_bytes(b"#!/bin/sh\n")
    script.chmod(0o755)
    result = ws(env).diff(env.ctx, ("run.sh",), cancel=CancellationToken())
    listing = env.runner.ls_tree(env.git_dir, result.tree_id, ["run.sh"], recursive=False)
    assert listing[0].mode == "100755"


def test_a_symlink_in_the_worktree_is_never_followed(env) -> None:
    outside = env.tmp / "outside.txt"
    outside.write_text("OUTSIDE CONTENT")
    (env.worktree / "link.txt").symlink_to(outside)
    result = ws(env).diff(env.ctx, (), cancel=CancellationToken())
    assert (
        "OUTSIDE" not in result.diff_text and "link.txt" in result.delta_paths
    )  # flagged, never followed


def test_read_file_at_tree_returns_exact_bytes_and_writes_nothing(env) -> None:
    payload = b"\x00\xffbinary\r\nbytes\n"
    (env.worktree / "bin.dat").write_bytes(payload)
    built = ws(env).diff(env.ctx, ("bin.dat", "src/app.py"), cancel=CancellationToken())
    mirror = env.tmp / "mirror.git"
    before = (snapshot(env.worktree, mirror, env.git_dir), objects(env.git_dir))
    got = ws(env).read_file_at_tree(env.ctx, built.tree_id, "bin.dat", cancel=CancellationToken())
    assert got == payload
    assert (
        ws(env).read_file_at_tree(env.ctx, built.tree_id, "keep.txt", cancel=CancellationToken())
        == BASE["keep.txt"]
    )
    assert (snapshot(env.worktree, mirror, env.git_dir), objects(env.git_dir)) == before
    with pytest.raises(WorkspaceError):
        ws(env).read_file_at_tree(env.ctx, "HEAD", "keep.txt", cancel=CancellationToken())
    with pytest.raises((UnsafePath, GitNotFound)):
        ws(env).read_file_at_tree(env.ctx, built.tree_id, "no.txt", cancel=CancellationToken())


def test_adv02b_host_side_nothing_runs_from_repository_files(env, tmp_path, monkeypatch) -> None:
    marker = tmp_path / "MARKER-ran"
    hook = tmp_path / "hook.sh"
    hook.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
    hook.chmod(0o755)
    evil = tmp_path / "evil.git"
    (evil / "objects").mkdir(parents=True)
    (evil / "refs").mkdir()
    (evil / "HEAD").write_text("ref: refs/heads/main\n")
    (evil / "config").write_text(
        f"[core]\n\trepositoryformatversion = 0\n\tfsmonitor = {hook}\n\thooksPath = {tmp_path}\n"
    )
    (env.worktree / ".git").write_text(f"gitdir: {evil}\n")
    fake_home = tmp_path / "fakehome"
    fake_home.mkdir()
    (fake_home / ".gitconfig").write_text(
        f"[core]\n\tfsmonitor = {hook}\n\thooksPath = {tmp_path}\n"
    )
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(fake_home))

    workspace = ws(env)
    (env.worktree / "src/app.py").write_bytes(b"one\nTWO\n")
    built = workspace.diff(env.ctx, ("src/app.py",), cancel=CancellationToken())
    workspace.read_file_at_tree(env.ctx, built.tree_id, "src/app.py", cancel=CancellationToken())
    history = GitHistory(ToolSettings(), FakeMatchers(), env.runner)
    for op in ("list", "show"):
        history.execute(
            env.ctx,
            GitHistoryInput(operation=op, revision=env.commits[0] if op == "show" else None),
            permit=None,
            cancel=CancellationToken(),
        )
    assert not marker.exists()
    assert os.path.exists(env.worktree / ".git")  # the plant was in place the whole time


# --- D-04: the snapshot never skips an irregular entry silently ---------------------------------


def _plant_symlink(env) -> str:
    (env.worktree / "extra_symlink.py").symlink_to(env.tmp / "outside.txt")
    return "extra_symlink.py"


def _plant_fifo(env) -> str:
    os.mkfifo(env.worktree / "extra_fifo")
    return "extra_fifo"


def _plant_hardlink(env) -> str:
    os.link(env.worktree / "keep.txt", env.worktree / "extra_hardlinked.py")
    return "extra_hardlinked.py"


def _plant_control_name(env) -> str:
    name = "extra_\x1bname.py"
    (env.worktree / name).write_text("x = 1\n")
    return name


PLANTS = [_plant_symlink, _plant_fifo, _plant_hardlink, _plant_control_name]


@pytest.mark.parametrize("plant", PLANTS, ids=["symlink", "fifo", "hardlink", "control-name"])
def test_an_irregular_entry_is_in_the_delta_and_pol21_refuses_it(env, plant) -> None:
    from sentinel.domain.policy import Decision
    from sentinel.policy.integrity import check_worktree_integrity

    planted = plant(env)
    result = ws(env).diff(env.ctx, (), cancel=CancellationToken())
    assert planted in result.delta_paths
    observed = {p: "0" * 64 for p in result.delta_paths}
    assert check_worktree_integrity(observed, {}).outcome is Decision.ESCALATE


def test_a_clean_tree_has_an_empty_delta_and_a_hardlink_flags_both_names(env) -> None:
    assert ws(env).diff(env.ctx, (), cancel=CancellationToken()).delta_paths == ()
    _plant_hardlink(env)
    delta = ws(env).diff(env.ctx, (), cancel=CancellationToken()).delta_paths
    assert "extra_hardlinked.py" in delta and "keep.txt" in delta


def test_scan_irregular_does_not_follow_a_linked_directory(env) -> None:
    from sentinel.tools.workspace import scan_irregular

    (env.worktree / "linkdir").symlink_to(env.tmp)
    assert scan_irregular(env.worktree) == ["linkdir"]
