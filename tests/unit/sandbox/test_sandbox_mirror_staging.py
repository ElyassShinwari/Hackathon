# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""RT-ACT-03 (P5-06a): the stale-staging sweep of a first-time mirror clone touches only its
own repository's staging directories (03 §8; 14 L170; ID-01 spirit: paths derive from IDs).

Before the fix, the sweep of `app` globbed `.clone-app-*`, which also matched the in-progress
staging directory of `app-v2` (held under `app-v2`'s lock only) and deleted it, so that clone's
rename failed. Repositories are built in pytest's temporary directory; the two clones are
interleaved through the host git `clone_bare` call, in one process."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest
from sandbox_worktree_support import GIT, SAMPLE_FILES, make_source, plumb, token

from sentinel.config import Settings, load_settings
from sentinel.hostgit import HostGit
from sentinel.sandbox.worktree import WorktreeManager

pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH")


def _settings(tmp_path: Path, repos: dict[str, Path]) -> Settings:
    project = tmp_path / "project"
    project.mkdir(parents=True, exist_ok=True)
    lines = ['data_dir = ".sentinel"', ""]
    for repo_id, source in repos.items():
        lines += [f"[repos.{repo_id}]", f'source = "{source}"', 'default_branch = "main"',
                  'test_command = "pytest"', 'lint_command = "ruff check --no-cache ."', ""]  # fmt: skip
    lines += ["[sandbox]", f'worktree_root = "{tmp_path / "worktrees"}"']
    (project / "sentinel.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return load_settings(project, environ={"HOME": str(tmp_path / "home")})


def _sources(tmp_path: Path, *repo_ids: str) -> dict[str, Path]:
    return {r: make_source(tmp_path / f"src-{r}", SAMPLE_FILES)[0] for r in repo_ids}


PAIRS = [("app", "app-v2"), ("app-v2", "app"), ("a", "a-b-c"), ("app", "app_v2"),
         ("app", "clone-app")]  # fmt: skip


@pytest.mark.parametrize(("first", "second"), PAIRS, ids=[f"{a}+{b}" for a, b in PAIRS])
def test_mirror_staging_sweep_is_per_repository(tmp_path, monkeypatch, first, second):
    """`second`'s first-time clone is staged (its objects written, the rename still to come)
    when `first`'s first-time clone runs its sweep: `second`'s staging survives, its rename
    succeeds, and both mirrors hold the source's `main`."""
    sources = _sources(tmp_path, first, second)
    manager = WorktreeManager(_settings(tmp_path, sources))
    real = HostGit.clone_bare
    staged: list[str] = []

    def interleaved(self, source, target):  # type: ignore[no-untyped-def]
        real(self, source, target)
        staged.append(Path(target).name)
        if Path(source) == sources[second]:
            manager._ensure_mirror(first, token())  # the other clone, mid-way through this one

    monkeypatch.setattr(HostGit, "clone_bare", interleaved)
    mirror = manager._ensure_mirror(second, token())
    assert mirror == manager.mirror_path(second)
    assert len(staged) == 2
    for repo_id, source in sources.items():
        expected = plumb(source, "rev-parse", "refs/heads/main")
        assert plumb(manager.mirror_path(repo_id), "rev-parse", "refs/heads/main") == expected
    left = sorted(p.name for p in manager.mirror_path(first).parent.iterdir())
    assert left == sorted([first, second, f".{first}.lock", f".{second}.lock"])  # no staging


def test_only_this_repositorys_own_stale_staging_is_swept(tmp_path):
    sources = _sources(tmp_path, "app")
    settings = _settings(tmp_path, sources)
    manager = WorktreeManager(settings)
    mirrors = settings.mirrors_dir
    mirrors.mkdir(mode=0o700, parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("x", encoding="utf-8")
    swept = [".clone.app.abcd1234", ".clone-app-abcd_234"]  # current and earlier shapes
    kept_dirs = [
        ".clone.app-v2.abcd1234",  # another repository's staging, current shape
        ".clone-app-v2-abcd1234",  # another repository's staging, earlier shape
        ".clone-app_v2-abcd1234",
        ".clone-app-abcd12345",  # not mkdtemp's eight characters
        ".clone-app-",
        ".clone.app.",
        ".clone.app.ab.cd",
        "clone.app.abcd1234",
    ]
    for name in swept + kept_dirs:
        (mirrors / name).mkdir()
        (mirrors / name / "objects").mkdir()
    (mirrors / ".clone-app.lock").write_text("", encoding="utf-8")  # repository `clone-app`
    (mirrors / ".clone.app.file1234").write_text("", encoding="utf-8")  # not a directory
    os.symlink(outside, mirrors / ".clone.app.link1234")  # a link is never followed
    manager._ensure_mirror("app", token())
    left = {p.name for p in mirrors.iterdir()}
    assert not left & set(swept)
    assert set(kept_dirs) | {".clone-app.lock", ".clone.app.file1234", ".clone.app.link1234"} <= left
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "x"
    assert "app" in left


@pytest.mark.parametrize("repo_id", ["app", "app-v2", "a", "clone", "clone-app", "x_y-z"])
def test_staging_names_name_exactly_one_repository(tmp_path, repo_id):
    from sentinel.sandbox.worktree import _is_own_staging, _staging_prefix

    others = ["app", "app-v2", "app-v2-x", "a", "a-b", "clone", "clone-app", "x_y-z", "x_y"]
    for _ in range(20):
        name = Path(tempfile.mkdtemp(prefix=_staging_prefix(repo_id), dir=tmp_path)).name
        assert _is_own_staging(name, repo_id), name  # mkdtemp's shape is what the sweep matches
        assert not any(_is_own_staging(name, o) for o in others if o != repo_id), name
        old = Path(tempfile.mkdtemp(prefix=f".clone-{repo_id}-", dir=tmp_path)).name
        assert _is_own_staging(old, repo_id), old  # an earlier version's staging: still swept
        assert not any(_is_own_staging(old, o) for o in others if o != repo_id), old
    for other in others:
        assert not _is_own_staging(f".{other}.lock", repo_id)  # a lock file is never staging
        assert not _is_own_staging(other, repo_id)  # nor a mirror
