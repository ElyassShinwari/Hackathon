# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The worktree manager without Docker (P2-05b acceptance (a), (b), (d), (f); 03 §8 Worktree;
04 §4.4; 13 §2 L66; 14 §2 L123, L126, L130).

Repositories are built in pytest's temporary directory; nothing touches the project checkout.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
from sandbox_worktree_support import (
    EXECUTABLE,
    GIT,
    OTHER_RUN_ID,
    REGULAR,
    RUN_ID,
    SAMPLE_FILES,
    add_commit,
    make_settings,
    make_source,
    plumb,
    revision_request,
    snapshot,
    token,
    tree_request,
    worktree_files,
)

from sentinel.domain.run import CancellationToken
from sentinel.domain.sandbox import PrepareFromRevisionRequest, WorktreeHandle
from sentinel.hostgit import HostGit, IndexEntry
from sentinel.sandbox.worktree import (
    ReleaseResult,
    RevisionError,
    WorktreeCancelled,
    WorktreeError,
    WorktreeManager,
)

pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH")


@pytest.fixture
def source(tmp_path: Path) -> tuple[Path, str, str]:
    return make_source(tmp_path / "src", SAMPLE_FILES)


@pytest.fixture
def manager(tmp_path: Path, source: tuple[Path, str, str]) -> WorktreeManager:
    return WorktreeManager(make_settings(tmp_path, source[0]))


def assert_equals_tree(git_dir: Path, tree: str, worktree: Path) -> None:
    """Files and modes equal the tree's blobs, checked against `git ls-tree` with every file
    hashed without filters (acceptance (a))."""
    listing = plumb(git_dir, "ls-tree", "-r", "-z", "--full-tree", tree)
    expected: dict[str, tuple[str, str]] = {}
    for record in listing.split("\0"):
        if record:
            meta, path = record.split("\t", 1)
            mode, kind, oid = meta.split(" ")
            assert kind == "blob"
            expected[path] = (mode, oid)
    actual = worktree_files(worktree)
    assert set(actual) == set(expected)
    for path, (data, mode_bits) in actual.items():
        mode, oid = expected[path]
        hashed = plumb(git_dir, "hash-object", "--no-filters", "--stdin", stdin=data)
        assert hashed == oid, path
        assert mode_bits == (0o755 if mode == "100755" else 0o644), path


def assert_no_dot_git(worktree: Path) -> None:
    for _base, dirs, files in os.walk(worktree):
        for name in dirs + files:
            assert name.casefold() != ".git"


def test_a_worktree_from_a_revision_is_exactly_the_tree(
    manager: WorktreeManager, source: tuple[Path, str, str]
) -> None:
    git_dir, head, tree = source
    handle = manager.prepare_from_revision(revision_request("main"), cancel=token())
    worktree = Path(handle.path)
    assert worktree.is_dir() and not worktree.is_symlink()
    assert_no_dot_git(worktree)
    assert_equals_tree(git_dir, tree, worktree)
    # Bytes that a filter or attribute would change are kept exactly (no conversion).
    assert (worktree / "README.txt").read_bytes() == b"line one\r\nline two\n"
    assert (worktree / "pkg" / "core.py").exists()  # export-ignore was not applied
    assert stat.S_IMODE(worktree.stat().st_mode) == 0o755
    assert handle.base_commit == head and handle.base_tree == tree == handle.checked_out_tree
    assert handle.git_dir == str(manager.run_git_dir(RUN_ID))
    assert handle.repo_id == "demo" and handle.run_id == RUN_ID


def test_a_revision_forms_full_id_tag_and_abbreviation(
    manager: WorktreeManager, source: tuple[Path, str, str]
) -> None:
    git_dir, head, tree = source
    plumb(git_dir, "update-ref", "refs/tags/v1.0", head)
    for value in (head, "v1.0", head[:12]):
        handle = manager.prepare_from_revision(revision_request(value), cancel=token())
        assert handle.base_commit == head and handle.base_tree == tree


def _nothing_created(manager: WorktreeManager) -> None:
    assert not manager.run_git_dir(RUN_ID).exists()
    assert not manager.run_directory(RUN_ID).exists()


def test_a_option_like_revision_is_a_typed_error_and_creates_nothing(
    manager: WorktreeManager,
) -> None:
    for value in ("--upload-pack=touch x", "-n", "a b", "", "x" * 41):
        bad = PrepareFromRevisionRequest.model_construct(
            run_id=RUN_ID, repo_id="demo", revision=value
        )
        with pytest.raises(RevisionError) as caught:
            manager.prepare_from_revision(bad, cancel=token())
        assert caught.value.reason == "invalid_revision"
    _nothing_created(manager)
    assert not manager.mirror_path("demo").exists()


def test_a_unresolvable_revision_is_a_typed_error_and_creates_nothing(
    manager: WorktreeManager,
) -> None:
    for value in ("no-such-branch", "deadbeefdeadbeef", "1" * 40, "main..other", "v1.lock"):
        with pytest.raises(RevisionError) as caught:
            manager.prepare_from_revision(revision_request(value), cancel=token())
        assert caught.value.reason == "unresolvable"
    _nothing_created(manager)


def test_a_ambiguous_revision_is_refused(
    manager: WorktreeManager, source: tuple[Path, str, str]
) -> None:
    git_dir, head, _tree = source
    other, _ = add_commit(git_dir, {"x.txt": (b"x\n", REGULAR)}, "refs/heads/release")
    plumb(git_dir, "update-ref", "refs/tags/release", head)  # tag and branch differ
    with pytest.raises(RevisionError) as caught:
        manager.prepare_from_revision(revision_request("release"), cancel=token())
    assert caught.value.reason == "ambiguous"
    assert other != head
    _nothing_created(manager)


def test_b_worktree_from_a_tree_id_is_base_plus_one_test_file(
    tmp_path: Path, manager: WorktreeManager
) -> None:
    base = manager.prepare_from_revision(revision_request("main"), cancel=token())
    git_dir = Path(base.git_dir)
    runner = HostGit(tmp_path / "test-git-state")
    new_test = b"def test_new():\n    assert True\n"
    oid = runner.hash_object(git_dir, new_test, write=True)
    with runner.temporary_index() as index:
        runner.read_tree(git_dir, index, base.base_tree)
        runner.update_index_cacheinfo(
            git_dir, index, [IndexEntry(0o100644, oid, "tests/test_sentinel_new.py")]
        )
        evidence = runner.write_tree(git_dir, index)
    handle = manager.prepare_from_tree(tree_request(base, evidence), cancel=token())
    assert handle.checked_out_tree == evidence
    assert handle.base_commit == base.base_commit and handle.base_tree == base.base_tree
    assert handle.path != base.path and handle.git_dir == base.git_dir
    worktree = Path(handle.path)
    assert_no_dot_git(worktree)
    assert_equals_tree(git_dir, evidence, worktree)
    assert (worktree / "tests" / "test_sentinel_new.py").read_bytes() == new_test


def test_b_a_handle_of_another_run_or_git_dir_is_refused(manager: WorktreeManager) -> None:
    base = manager.prepare_from_revision(revision_request("main"), cancel=token())
    moved = base.model_copy(update={"git_dir": str(Path(base.git_dir).parent / "x.git")})
    with pytest.raises(WorktreeError) as caught:
        manager.prepare_from_tree(tree_request(moved, base.base_tree), cancel=token())
    assert caught.value.reason == "handle_mismatch"
    with pytest.raises(WorktreeError):
        manager.prepare_from_tree(
            tree_request(base, base.base_commit), cancel=token()
        )  # a commit ID is not a tree


def test_d_release_removes_the_worktree_and_leaves_git_state_unchanged(
    manager: WorktreeManager,
) -> None:
    handle = manager.prepare_from_revision(revision_request("main"), cancel=token())
    mirror = snapshot(manager.mirror_path("demo"))
    run_git = snapshot(manager.run_git_dir(RUN_ID))
    assert manager.release(handle) is ReleaseResult.REMOVED
    assert not Path(handle.path).exists()
    assert not manager.run_directory(RUN_ID).exists()  # the run's last worktree
    assert snapshot(manager.mirror_path("demo")) == mirror
    assert snapshot(manager.run_git_dir(RUN_ID)) == run_git
    assert manager.release(handle) is ReleaseResult.ABSENT  # idempotent


def test_d_release_keeps_the_worktree_on_failure_when_configured(
    tmp_path: Path, source: tuple[Path, str, str]
) -> None:
    manager = WorktreeManager(make_settings(tmp_path, source[0], keep=True))
    handle = manager.prepare_from_revision(revision_request("main"), cancel=token())
    assert manager.release(handle, failed=True) is ReleaseResult.KEPT
    assert Path(handle.path).is_dir()
    assert manager.release(handle) is ReleaseResult.REMOVED  # a run that did not fail
    off = WorktreeManager(make_settings(tmp_path / "off", source[0], keep=False))
    other = off.prepare_from_revision(revision_request("main"), cancel=token())
    assert off.release(other, failed=True) is ReleaseResult.REMOVED


def test_d_release_never_follows_a_symlink(tmp_path: Path, manager: WorktreeManager) -> None:
    handle = manager.prepare_from_revision(revision_request("main"), cancel=token())
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "canary.txt").write_text("keep me")
    worktree = Path(handle.path)
    os.symlink(outside, worktree / "pkg" / "link-to-dir")
    os.symlink(outside / "canary.txt", worktree / "link-to-file")
    assert manager.release(handle) is ReleaseResult.REMOVED
    assert (outside / "canary.txt").read_text() == "keep me"
    # A worktree path that is itself a symlink is refused; its target is untouched.
    second = manager.prepare_from_revision(revision_request("main"), cancel=token())
    second_path = Path(second.path)
    for base, dirs, files in os.walk(second_path, topdown=False):
        for name in files:
            os.unlink(Path(base) / name)
        for name in dirs:
            os.rmdir(Path(base) / name)
    os.rmdir(second_path)
    os.symlink(outside, second_path)
    with pytest.raises(WorktreeError) as caught:
        manager.release(second)
    assert caught.value.reason == "not_a_directory"
    assert (outside / "canary.txt").read_text() == "keep me"


def test_d_release_refuses_a_handle_outside_the_run_directory(
    tmp_path: Path, manager: WorktreeManager
) -> None:
    handle = manager.prepare_from_revision(revision_request("main"), cancel=token())
    victim = tmp_path / "victim"
    victim.mkdir()
    for path in (str(victim), str(Path(handle.path).parent / ".." / "x"), "/"):
        forged = handle.model_copy(update={"path": path})
        with pytest.raises(WorktreeError) as caught:
            manager.release(forged)
        assert caught.value.reason == "handle_mismatch"
    other_run = WorktreeHandle.model_validate({**handle.model_dump(), "run_id": OTHER_RUN_ID})
    with pytest.raises(WorktreeError):
        manager.release(other_run)
    assert victim.is_dir() and Path(handle.path).is_dir()


def test_f_each_run_directory_is_owner_only_and_outside_the_data_directory(
    manager: WorktreeManager,
) -> None:
    first = manager.prepare_from_revision(revision_request("main"), cancel=token())
    second = manager.prepare_from_revision(revision_request("main", OTHER_RUN_ID), cancel=token())
    settings = manager._settings
    for handle in (first, second):
        run_dir = Path(handle.path).parent
        info = os.lstat(run_dir)
        assert stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o700
        assert info.st_uid == os.getuid()
        data = Path(os.path.realpath(settings.data_dir))
        assert data not in Path(os.path.realpath(handle.path)).parents
        assert run_dir.parent == settings.worktree_root
    assert Path(first.path).parent != Path(second.path).parent


def test_f_a_worktree_root_inside_the_data_directory_is_refused(
    tmp_path: Path, source: tuple[Path, str, str]
) -> None:
    settings = make_settings(tmp_path, source[0])
    for inside in (settings.data_dir / "wt", settings.project_root / "wt"):
        bad = settings.model_copy(update={"worktree_root": inside})  # bypasses config's own check
        with pytest.raises(WorktreeError) as caught:
            WorktreeManager(bad).prepare_from_revision(revision_request("main"), cancel=token())
        assert caught.value.reason == "worktree_root_inside_data"
        assert not inside.exists()


def test_a_pre_existing_run_directory_of_another_kind_is_refused(
    tmp_path: Path, manager: WorktreeManager
) -> None:
    target = tmp_path / "elsewhere"
    target.mkdir()
    root = manager._settings.worktree_root
    root.mkdir(parents=True)
    os.symlink(target, manager.run_directory(RUN_ID))
    with pytest.raises(WorktreeError) as caught:
        manager.prepare_from_revision(revision_request("main"), cancel=token())
    assert caught.value.reason == "run_directory_not_ours"
    assert list(target.iterdir()) == []


class _CountdownToken(CancellationToken):
    """Reports cancelled after `checks` calls, to cancel in the middle of a step."""

    def __init__(self, checks: int) -> None:
        super().__init__()
        self._left = checks

    def is_cancelled(self) -> bool:
        self._left -= 1
        return self._left < 0


def test_a_set_token_stops_the_step_and_nothing_more_is_created(
    manager: WorktreeManager,
) -> None:
    cancelled = CancellationToken()
    cancelled.cancel("test")
    with pytest.raises(WorktreeCancelled):
        manager.prepare_from_revision(revision_request("main"), cancel=cancelled)
    _nothing_created(manager)
    assert not manager.mirror_path("demo").exists()
    # A cancel during materialisation leaves the partial worktree owner-only and inert (L130).
    for checks in range(3, 12):
        try:
            handle = manager.prepare_from_revision(
                revision_request("main"), cancel=_CountdownToken(checks)
            )
        except WorktreeCancelled as exc:
            if exc.partial is not None:
                info = os.lstat(exc.partial)
                assert stat.S_IMODE(info.st_mode) == 0o700
                break
        else:
            manager.release(handle)
    else:
        pytest.fail("no cancel reached the materialisation step")


def test_executable_mode_is_kept(manager: WorktreeManager) -> None:
    handle = manager.prepare_from_revision(revision_request("main"), cancel=token())
    run = Path(handle.path) / "tools" / "run.sh"
    assert stat.S_IMODE(run.stat().st_mode) == 0o755
    assert EXECUTABLE == b"100755"


# --------------------------------------------------------------------------- revision None (L205)


def _no_revision(run_id: str = RUN_ID) -> PrepareFromRevisionRequest:
    return PrepareFromRevisionRequest(run_id=run_id, repo_id="demo", revision=None)


def test_a_no_revision_means_the_configured_default_branch(
    manager: WorktreeManager, source: tuple[Path, str, str]
) -> None:
    """R1b-02: the real manager (no fake) resolves None to `refs/heads/main`, the head of the
    registered default branch; a tag of the same name does not change the answer."""
    git_dir, head, tree = source
    other, _ = add_commit(git_dir, {"tag-only.txt": (b"t\n", REGULAR)}, "refs/tags/main")
    assert other != head
    handle = manager.prepare_from_revision(_no_revision(), cancel=token())
    assert handle.base_commit == head and handle.base_tree == tree == handle.checked_out_tree
    assert_equals_tree(git_dir, tree, Path(handle.path))


def test_a_no_revision_follows_a_default_branch_whose_name_has_a_slash(tmp_path: Path) -> None:
    """The case L205 was added for: `release/1.x` cannot be written as a triage revision."""
    git_dir, _head, _tree = make_source(tmp_path / "src", SAMPLE_FILES)
    new, tree = add_commit(git_dir, {"r.txt": (b"r\n", REGULAR)}, "refs/heads/release/1.x")
    manager = WorktreeManager(make_settings(tmp_path, git_dir, default_branch="release/1.x"))
    handle = manager.prepare_from_revision(_no_revision(), cancel=token())
    assert handle.base_commit == new and handle.base_tree == tree


def test_a_a_missing_default_branch_is_a_typed_error_and_creates_nothing(tmp_path: Path) -> None:
    git_dir, _head, _tree = make_source(tmp_path / "src", SAMPLE_FILES)
    manager = WorktreeManager(make_settings(tmp_path, git_dir, default_branch="trunk"))
    with pytest.raises(RevisionError) as caught:
        manager.prepare_from_revision(_no_revision(), cancel=token())
    assert caught.value.reason == "default_branch_unresolvable"
    _nothing_created(manager)


@pytest.mark.parametrize("branch", ["main~1", "main^", "-main", "a..b", "x.lock", "a b", "@{1}"])
def test_a_a_default_branch_that_is_not_a_branch_name_is_refused_before_git(
    tmp_path: Path, branch: str
) -> None:
    git_dir, _head, _tree = make_source(tmp_path / "src", SAMPLE_FILES)
    manager = WorktreeManager(make_settings(tmp_path, git_dir, default_branch=branch))
    with pytest.raises(RevisionError) as caught:
        manager.prepare_from_revision(_no_revision(), cancel=token())
    assert caught.value.reason == "invalid_default_branch"
    _nothing_created(manager)
    assert not manager.mirror_path("demo").exists()
