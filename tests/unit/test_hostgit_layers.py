# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Mutation-checked tests of three hostgit isolation layers (review finding R1b-04).

Each test fails if its layer is removed from `hostgit.py`: the private empty HOME,
`--no-replace-objects` and `--literal-pathspecs`. Every repository is built in pytest's
temporary directory; the fake HOME is a temporary directory too.
"""

# ruff: noqa: F811
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from test_hostgit import GIT, Repo, _commit_files, _plumb, repo, runner  # noqa: F401

from sentinel.hostgit import GitRefused, HostGit

pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH")


def _plant_fake_home(tmp_path: Path, mp: pytest.MonkeyPatch) -> None:
    home = tmp_path / "fake-real-home"
    (home / ".config" / "git").mkdir(parents=True)
    # Marks every file binary, so any diff that reads it says "Binary files ... differ".
    (home / ".config" / "git" / "attributes").write_text("* -diff\n")
    (home / ".gitattributes").write_text("* -diff\n")
    (home / ".gitconfig").write_text(
        "[diff]\n\tnoprefix = true\n[core]\n\tabbrev = 4\n\tattributesFile = "
        f"{home / '.config' / 'git' / 'attributes'}\n"
    )
    mp.setenv("HOME", str(home))
    mp.delenv("XDG_CONFIG_HOME", raising=False)
    mp.delenv("GIT_CONFIG_GLOBAL", raising=False)


def test_planted_user_attributes_and_config_do_not_reach_a_diff_or_log(
    runner: HostGit, repo: Repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _plant_fake_home(tmp_path, monkeypatch)
    patch = runner.diff_tree_patch(repo.git_dir, repo.c1, repo.c2)
    assert b"Binary files" not in patch
    assert b"diff --git a/f.txt b/f.txt" in patch and b"+two" in patch
    log = runner.log(repo.git_dir, repo.c2, max_count=5, patch=True)
    assert b"Binary files" not in log and b"+two" in log
    assert b"diff --git a/f.txt b/f.txt" in log


def test_planted_replace_ref_does_not_change_what_the_runner_reads(
    runner: HostGit, repo: Repo
) -> None:
    blob = _plumb(repo.git_dir, "rev-parse", f"{repo.c2}:f.txt").strip()
    fake = _plumb(repo.git_dir, "hash-object", "-w", "--stdin", stdin=b"REPLACED\n").strip()
    _plumb(repo.git_dir, "update-ref", f"refs/replace/{blob}", fake)
    # Control: plain git with replace objects enabled does see the replacement.
    assert _plumb(repo.git_dir, "cat-file", "-p", blob).strip() == "REPLACED"
    assert runner.read_file_at_tree(repo.git_dir, repo.t2, "f.txt") == b"two\nline\n"
    patch = runner.diff_tree_patch(repo.git_dir, repo.c1, repo.c2)
    assert b"REPLACED" not in patch and b"+two" in patch
    assert b"REPLACED" not in runner.show_path(repo.git_dir, repo.c2, "f.txt")
    assert b"REPLACED" not in runner.log(repo.git_dir, repo.c2, max_count=5, patch=True)


def test_a_glob_looking_path_is_taken_literally(runner: HostGit, repo: Repo) -> None:
    # f.txt changed between c1 and c2; "*.txt" and "f.t?t" must match nothing, not f.txt.
    for glob in ("*.txt", "f.t?t", "f.[t]xt", ":(glob)**/f.txt"):
        assert runner.diff_tree_patch(repo.git_dir, repo.c1, repo.c2, [glob]) == b"", glob
        assert runner.show_path(repo.git_dir, repo.c2, glob) == b"", glob
        assert b"commit " not in runner.log(repo.git_dir, repo.c2, max_count=5, paths=[glob])
    # A file whose real name contains the glob characters is found by its literal name.
    commit, _ = _commit_files(runner, repo.git_dir, {"a*b.txt": b"star\n"}, [])
    patch = runner.diff_tree_patch(repo.git_dir, repo.c1, commit, ["a*b.txt"])
    assert b"a*b.txt" in patch


# ------------------------------------------------------------------ project-check family


def _checkout(tmp_path: Path, local_config: str = "") -> Path:
    root = tmp_path / "checkout"
    root.mkdir()
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(tmp_path),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
    }

    def git(*args: str) -> None:
        subprocess.run([GIT, "-C", str(root), *args], env=env, check=True, capture_output=True)

    git("init", "-q")
    (root / ".gitignore").write_text(".env\n")
    (root / "tracked.txt").write_text("t\n")
    (root / ".env").write_text("x\n")
    (root / "untracked.txt").write_text("u\n")
    git("add", ".gitignore", "tracked.txt")
    if local_config:
        with (root / ".git" / "config").open("a") as fh:
            fh.write(local_config)
    return root


def test_project_checks_answer_correctly(runner: HostGit, tmp_path: Path) -> None:
    root = _checkout(tmp_path)
    assert runner.is_work_tree(root)
    assert runner.is_tracked(root, "tracked.txt")
    assert not runner.is_tracked(root, "untracked.txt")
    assert not runner.is_tracked(root, ".env")
    assert not runner.is_tracked(root, "missing.txt")
    assert runner.is_ignored(root, ".env")
    assert not runner.is_ignored(root, "untracked.txt")
    assert not runner.is_ignored(root, "missing.txt")
    # Literal pathspecs: a glob is not expanded.
    assert not runner.is_tracked(root, "*.txt")
    assert not runner.is_work_tree(tmp_path / "state")
    assert not runner.is_work_tree(tmp_path)


@pytest.mark.parametrize("bad", ["-x", "../a", "/etc/passwd", "a/../b", ""])
def test_project_checks_refuse_unsafe_relpaths(runner: HostGit, tmp_path: Path, bad: str) -> None:
    root = _checkout(tmp_path)
    for call in (runner.is_tracked, runner.is_ignored):
        with pytest.raises(GitRefused):
            call(root, bad)


def test_hostile_local_config_never_runs_in_project_checks(runner: HostGit, tmp_path: Path) -> None:
    marker = tmp_path / "ran.marker"
    script = tmp_path / "hook.sh"
    script.write_text(f"#!/bin/sh\necho ran >> {marker}\n")
    script.chmod(0o755)
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    (hooks / "post-index-change").write_text(f"#!/bin/sh\necho ran >> {marker}\n")
    (hooks / "post-index-change").chmod(0o755)
    root = _checkout(
        tmp_path,
        f"[core]\n\tfsmonitor = {script}\n\thooksPath = {hooks}\n"
        f"\tsshCommand = {script}\n[diff]\n\texternal = {script}\n",
    )
    assert runner.is_work_tree(root)
    assert runner.is_tracked(root, "tracked.txt")
    assert runner.is_ignored(root, ".env")
    assert not marker.exists()
