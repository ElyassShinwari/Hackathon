# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Crafted trees and the materialiser's caps (P2-05b acceptance (c); 04 TH-08, POL-02;
13 §2 L24, L66; 14 §2 L123; REG T-02, T-12, T-19).

Crafted trees are written as raw objects into the run's git directory (`hash-object
--literally`), because the mirror's object check refuses most of them before they could get
there; the materialiser is the second layer. Each must be refused with a typed error and a
recorded reason, and nothing may be written, inside or outside the worktree root.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from sandbox_worktree_support import (
    GIT,
    GITLINK,
    REGULAR,
    SAMPLE_FILES,
    SYMLINK,
    TREE,
    blob,
    commit,
    make_settings,
    make_source,
    plumb,
    raw_tree,
    revision_request,
    snapshot,
    token,
    tree_request,
)

from sentinel import hostgit
from sentinel.sandbox.materialise import MAX_TREE_DEPTH, is_dot_git, looks_like_git_dir
from sentinel.sandbox.worktree import MirrorError, TreeRefused, WorktreeManager

pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH")


@pytest.fixture
def prepared(tmp_path: Path):  # type: ignore[no-untyped-def]
    source, _head, _tree = make_source(tmp_path / "src", SAMPLE_FILES)
    manager = WorktreeManager(make_settings(tmp_path, source))
    base = manager.prepare_from_revision(revision_request("main"), cancel=token())
    return manager, base, tmp_path


CRAFTED = [
    ("dot_name", [(REGULAR, b"..", "blob")]),
    ("dot_name", [(REGULAR, b".", "blob")]),
    ("dot_git", [(REGULAR, b".git", "blob")]),
    ("dot_git", [(REGULAR, b".GIT", "blob")]),
    ("dot_git", [(TREE, b".Git", "tree")]),
    ("dot_git", [(REGULAR, b".git.", "blob")]),
    ("dot_git", [(REGULAR, b".git ", "blob")]),
    ("dot_git", [(REGULAR, b"git~1", "blob")]),
    ("dot_git", [(REGULAR, ".g\u200cit".encode(), "blob")]),
    ("dot_git", [(REGULAR, b".git::$INDEX_ALLOCATION", "blob")]),
    ("slash_in_name", [(REGULAR, b"a/b", "blob")]),
    ("slash_in_name", [(REGULAR, b"../escape.txt", "blob")]),
    ("empty_name", [(REGULAR, b"", "blob")]),
    ("symlink", [(SYMLINK, b"link", "blob")]),
    ("submodule", [(GITLINK, b"sub", "commit")]),
    ("unsupported_mode", [(b"100664", b"odd", "blob")]),
    ("unsupported_mode", [(b"040000", b"padded", "tree")]),
    ("control_character", [(REGULAR, b"new\nline", "blob")]),
    ("not_utf8", [(REGULAR, b"bad\xff", "blob")]),
    ("duplicate_entry", [(REGULAR, b"same", "blob"), (REGULAR, b"same", "blob")]),
    # A directory git's discovery would take for a repository (P2-12b R1b-01).
    (
        "embedded_git_dir",
        [(REGULAR, b"HEAD", "blob"), (TREE, b"objects", "tree"), (TREE, b"refs", "tree")],
    ),  # fmt: skip
    ("embedded_git_dir", [(REGULAR, b"HEAD", "blob"), (TREE, b"refs", "tree")]),
    ("embedded_git_dir", [(REGULAR, b"HEAD", "blob"), (TREE, b"objects", "tree")]),
    ("embedded_git_dir", [(REGULAR, b"HEAD", "blob"), (REGULAR, b"config", "blob")]),
    ("embedded_git_dir", [(REGULAR, b"HEAD", "blob"), (REGULAR, b"commondir", "blob")]),
    (
        "embedded_git_dir",
        [(REGULAR, b"head", "blob"), (TREE, b"Objects", "tree"), (TREE, b"REFS", "tree")],
    ),  # fmt: skip
    ("embedded_git_dir", [(REGULAR, b"HEAD.", "blob"), (REGULAR, b"Config ", "blob")]),
]


def _oid(git_dir: Path, kind: str, base_commit: str, base_tree: str) -> str:
    if kind == "blob":
        return blob(git_dir, b"payload\n")
    if kind == "tree":
        return base_tree
    return base_commit


@pytest.mark.parametrize(("reason", "entries"), CRAFTED)
def test_c_crafted_entries_are_refused_and_nothing_is_written(
    prepared, reason: str, entries: list[tuple[bytes, bytes, str]]
) -> None:  # type: ignore[no-untyped-def]
    manager, base, tmp_path = prepared
    git_dir = Path(base.git_dir)
    raw = [(m, n, _oid(git_dir, k, base.base_commit, base.base_tree)) for m, n, k in entries]
    # Top level, and nested one level down inside an otherwise normal tree.
    crafted = raw_tree(git_dir, [*raw, (REGULAR, b"ok.txt", blob(git_dir, b"ok\n"))], sort=False)
    nested = raw_tree(
        git_dir, [(TREE, b"sub", crafted), (REGULAR, b"top.txt", blob(git_dir, b"t\n"))]
    )
    for tree_id in (crafted, nested):
        before = snapshot(tmp_path)
        with pytest.raises(TreeRefused) as caught:
            manager.prepare_from_tree(tree_request(base, tree_id), cancel=token())
        assert caught.value.reason == reason
        # Nothing written anywhere below the test's directory (the worktree root included).
        assert snapshot(tmp_path) == before
        assert str(tmp_path) not in str(caught.value)  # the message never names a path


def test_c_a_symlink_or_submodule_through_the_mirror_is_refused(tmp_path: Path) -> None:
    for name, files, reason in (
        ("link", {"a.txt": (b"a\n", REGULAR), "link": (b"a.txt", SYMLINK)}, "symlink"),
        ("sub", {"a.txt": (b"a\n", REGULAR), "sub": (b"1" * 40, GITLINK)}, "submodule"),
    ):
        source, _head, _tree = make_source(tmp_path / name, files)
        manager = WorktreeManager(make_settings(tmp_path / f"p-{name}", source))
        with pytest.raises(TreeRefused) as caught:
            manager.prepare_from_revision(revision_request("main"), cancel=token())
        assert caught.value.reason == reason
        assert caught.value.detail in ("link", "sub")
        assert not manager.run_directory("01JD0000000000000000000001").exists()
        assert not manager.run_git_dir("01JD0000000000000000000001").exists()


def test_c_the_mirror_object_check_refuses_dot_git_and_dotdot_first(tmp_path: Path) -> None:
    """Defence in depth: such trees do not even reach the mirror (fsck in strict mode)."""
    for label, name in (("dotgit", b".git"), ("dotdot", b".."), ("slash", b"a/b")):
        git_dir = tmp_path / label / "source.git"
        (tmp_path / label).mkdir()
        plumb(git_dir, "init", "--bare", "--quiet", "--template=")
        tree = raw_tree(git_dir, [(REGULAR, name, blob(git_dir, b"x\n"))])
        plumb(git_dir, "update-ref", "refs/heads/main", commit(git_dir, tree))
        manager = WorktreeManager(make_settings(tmp_path / f"p-{label}", git_dir))
        with pytest.raises(MirrorError) as caught:
            manager.prepare_from_revision(revision_request("main"), cancel=token())
        assert caught.value.reason == "clone_failed"


def test_c_a_tree_over_the_byte_cap_is_refused_and_removed(tmp_path: Path) -> None:
    mib = 1024 * 1024
    files = {"big.bin": (b"x" * (mib + 1), REGULAR), "small.txt": (b"s\n", REGULAR)}
    source, _head, _tree = make_source(tmp_path / "src", files)
    manager = WorktreeManager(make_settings(tmp_path, source, max_tree_bytes=mib))
    with pytest.raises(TreeRefused) as caught:
        manager.prepare_from_revision(revision_request("main"), cancel=token())
    assert caught.value.reason == "too_large"
    run_dir = manager.run_directory("01JD0000000000000000000001")
    assert not run_dir.exists() or list(run_dir.iterdir()) == []
    # Many small files that together pass the cap are refused as well.
    many = {f"f{i}.bin": (bytes([i]) * (mib // 4 + 1), REGULAR) for i in range(4)}
    source2, _h, _t = make_source(tmp_path / "src2", many)
    manager2 = WorktreeManager(make_settings(tmp_path / "two", source2, max_tree_bytes=mib))
    with pytest.raises(TreeRefused) as caught2:
        manager2.prepare_from_revision(revision_request("main"), cancel=token())
    assert caught2.value.reason == "too_large"


def test_c_a_tree_nested_too_deeply_is_refused(prepared) -> None:  # type: ignore[no-untyped-def]
    manager, base, _tmp_path = prepared
    git_dir = Path(base.git_dir)
    tree = raw_tree(git_dir, [(REGULAR, b"leaf.txt", blob(git_dir, b"leaf\n"))])
    for _ in range(MAX_TREE_DEPTH):
        tree = raw_tree(git_dir, [(TREE, b"d", tree)])
    with pytest.raises(TreeRefused) as caught:
        manager.prepare_from_tree(tree_request(base, tree), cancel=token())
    assert caught.value.reason == "too_deep"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (".git", True),
        (".GIT", True),
        (".gIt", True),
        (".git.", True),
        (".git . .", True),
        ("git~1", True),
        ("GIT~1", True),
        (".g\u200dit", True),
        ("\ufeff.git", True),
        (".git:stream", True),
        (".gitignore", False),
        (".gitattributes", False),
        ("..git", False),
        ("git", False),
        ("x.git", False),
    ],
)
def test_dot_git_matching_rule(name: str, expected: bool) -> None:
    assert is_dot_git(name) is expected


# --------------------------------------------------------------------------- R1b-01


def _plain_git_env(tmp_path: Path) -> dict[str, str]:
    """An operator's plain git: no global or system configuration, default discovery."""
    return {
        "PATH": hostgit.FIXED_PATH,
        "HOME": str(tmp_path / "operator-home"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CEILING_DIRECTORIES": str(tmp_path.parent),
        "LC_ALL": "C",
    }


def _fsmonitor_probe(tmp_path: Path, label: str) -> tuple[dict[str, tuple[bytes, bytes]], Path]:
    """The reviewer's probe shape: `evil/` looks like a bare repository whose `config` names a
    test-owned fsmonitor hook; the hook only creates a marker file in the test's directory."""
    marker = tmp_path / f"MARKER-{label}"
    hook = tmp_path / f"fsmonitor-{label}.sh"
    hook.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n")
    hook.chmod(0o755)
    config = (
        "[core]\n\trepositoryformatversion = 0\n\tbare = false\n\tworktree = ..\n"
        f"\tfsmonitor = {hook}\n"
    ).encode()
    files = {
        "evil/HEAD": (b"ref: refs/heads/main\n", REGULAR),
        "evil/config": (config, REGULAR),
        "evil/objects/keep": (b"", REGULAR),
        "evil/refs/keep": (b"", REGULAR),
        "ok.py": (b"x = 1\n", REGULAR),
    }
    return files, marker


def test_c_an_embedded_git_directory_is_refused_and_its_fsmonitor_never_runs(
    tmp_path: Path,
) -> None:
    files, marker = _fsmonitor_probe(tmp_path, "refused")
    source, _head, _tree = make_source(tmp_path / "src", files)
    manager = WorktreeManager(make_settings(tmp_path, source))
    root = manager._settings.worktree_root
    root.mkdir(parents=True)
    before = snapshot(root)
    with pytest.raises(TreeRefused) as caught:
        manager.prepare_from_revision(revision_request("main"), cancel=token())
    assert caught.value.reason == "embedded_git_dir"
    assert caught.value.detail == "evil"
    # Nothing was materialised: no run directory, no git directory, no file anywhere.
    assert snapshot(root) == before == {}
    assert not manager.run_git_dir("01JD0000000000000000000001").exists()
    # An operator's plain git where the worktree would have been finds no repository.
    status = subprocess.run(
        [GIT, "status", "--porcelain"],
        cwd=root,
        env=_plain_git_env(tmp_path),
        capture_output=True,
        timeout=60,
    )
    assert status.returncode != 0
    assert not marker.exists()


def test_c_control_the_probe_shape_runs_its_fsmonitor_when_written_by_hand(
    tmp_path: Path,
) -> None:
    """Shows the refused shape is live: written to disk by hand, not by SENTINEL, a plain
    `git status` inside it runs the repository-controlled hook."""
    files, marker = _fsmonitor_probe(tmp_path, "control")
    scratch = tmp_path / "by-hand"
    for path, (data, _mode) in files.items():
        target = scratch / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    subprocess.run(
        [GIT, "status", "--porcelain"],
        cwd=scratch / "evil",
        env=_plain_git_env(tmp_path),
        capture_output=True,
        timeout=60,
    )
    assert marker.exists()


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        (["HEAD"], False),
        (["HEAD", "README.md", "src"], False),
        (["objects", "refs", "config", "commondir"], False),
        (["HEAD", "objects"], True),
        (["HEAD", "refs"], True),
        (["HEAD", "config"], True),
        (["HEAD", "commondir"], True),
        (["head", "REFS"], True),
        (["HEAD.", "refs "], True),
        (["HE‌AD", "objects"], True),
    ],
)
def test_git_directory_shape_rule(names: list[str], expected: bool) -> None:
    assert looks_like_git_dir(names) is expected


def test_c_a_head_file_alone_is_ordinary_content(prepared) -> None:  # type: ignore[no-untyped-def]
    manager, base, _tmp_path = prepared
    git_dir = Path(base.git_dir)
    docs = raw_tree(
        git_dir,
        [
            (REGULAR, b"HEAD", blob(git_dir, b"notes\n")),
            (REGULAR, b"README", blob(git_dir, b"r\n")),
        ],
    )
    tree = raw_tree(git_dir, [(TREE, b"docs", docs)])
    handle = manager.prepare_from_tree(tree_request(base, tree), cancel=token())
    assert (Path(handle.path) / "docs" / "HEAD").read_bytes() == b"notes\n"
