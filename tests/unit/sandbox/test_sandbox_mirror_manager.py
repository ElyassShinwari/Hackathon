# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The local mirror and the run's git directory (P2-05b acceptance (e); 03 §8, §9; 04 POL-22;
14 §2 L125, L141, L170, L171).

Repositories are built in pytest's temporary directory. Host git is recorded at the process
boundary through `sentinel.hostgit._popen`, the hook its own tests use.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from sandbox_worktree_support import (
    GIT,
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
)

from sentinel import hostgit
from sentinel.domain.registry import RepoEntry
from sentinel.hostgit import HostGit
from sentinel.sandbox.worktree import MirrorError, WorktreeManager

pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH")


class Recorder:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def __call__(self, argv, **kwargs):  # type: ignore[no-untyped-def]
        self.calls.append(list(argv))
        return subprocess.Popen(argv, **kwargs)


def _corrupt_source(tmp_path: Path) -> Path:
    """A source whose `main` points at a malformed commit (no author email)."""
    git_dir, _head, tree = make_source(tmp_path / "bad", SAMPLE_FILES)
    body = (
        f"tree {tree}\nauthor No Email 1700000000 +0000\ncommitter No Email 1700000000 +0000\n\nx\n"
    )
    bad = plumb(
        git_dir, "hash-object", "--literally", "-t", "commit", "-w", "--stdin", stdin=body.encode()
    )
    plumb(git_dir, "update-ref", "refs/heads/main", bad)
    return git_dir


def test_e_first_clone_is_no_local_no_hardlinks_file_only_with_object_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, _head, _tree = make_source(tmp_path / "src", SAMPLE_FILES)
    manager = WorktreeManager(make_settings(tmp_path, source))
    recorder = Recorder()
    monkeypatch.setattr(hostgit, "_popen", recorder)
    manager.prepare_from_revision(revision_request("main"), cancel=token())
    clones = [argv for argv in recorder.calls if "clone" in argv]
    assert len(clones) == 1
    clone = clones[0]
    for flag in ("--bare", "--no-local", "--no-hardlinks", "--end-of-options"):
        assert flag in clone
    assert "transfer.fsckObjects=true" in clone and "protocol.allow=never" in clone
    assert "protocol.file.allow=always" in clone
    assert not any(a.startswith("protocol.") and a.endswith("allow=always") and "file" not in a
                   for a in clone)  # fmt: skip
    assert clone[-2] == str(source)
    # The second preparation fetches into the existing mirror, again over `file` only.
    recorder.calls.clear()
    manager.prepare_from_revision(revision_request("main", "01JD0000000000000000000003"),
                                  cancel=token())  # fmt: skip
    fetches = [argv for argv in recorder.calls if "fetch" in argv]
    assert len(fetches) == 1 and "protocol.file.allow=always" in fetches[0]
    assert not [argv for argv in recorder.calls if "clone" in argv]


def test_e_a_corrupt_source_object_fails_the_clone_and_creates_no_worktree(
    tmp_path: Path,
) -> None:
    manager = WorktreeManager(make_settings(tmp_path, _corrupt_source(tmp_path)))
    with pytest.raises(MirrorError) as caught:
        manager.prepare_from_revision(revision_request("main"), cancel=token())
    assert caught.value.reason == "clone_failed"
    assert not manager.mirror_path("demo").exists()
    assert [p.name for p in manager.mirror_path("demo").parent.iterdir()] == [".demo.lock"]
    assert not manager.run_git_dir(RUN_ID).exists()
    assert not manager.run_directory(RUN_ID).exists()


def test_e_a_corrupt_object_in_a_later_fetch_fails_too(tmp_path: Path) -> None:
    source, head, _tree = make_source(tmp_path / "src", SAMPLE_FILES)
    manager = WorktreeManager(make_settings(tmp_path, source))
    manager.prepare_from_revision(revision_request("main"), cancel=token())
    body = f"tree {_tree}\nauthor No Email 1700000000 +0000\ncommitter No Email 1700000000 +0000\n\nx\n"
    bad = plumb(
        source, "hash-object", "--literally", "-t", "commit", "-w", "--stdin", stdin=body.encode()
    )
    plumb(source, "update-ref", "refs/heads/main", bad)
    with pytest.raises(MirrorError) as caught:
        manager.prepare_from_revision(revision_request("main", "01JD0000000000000000000004"),
                                      cancel=token())  # fmt: skip
    assert caught.value.reason == "fetch_failed"
    assert not manager.run_directory("01JD0000000000000000000004").exists()
    assert head != bad


@pytest.mark.parametrize(
    "value",
    [
        "https://example.invalid/repo.git",
        "ssh://example.invalid/repo.git",
        "git://example.invalid/repo.git",
        "ext::sh -c touch% /tmp/x",
        "example.invalid:repo.git",
        "file://relative/path",
    ],
)
def test_e_any_protocol_other_than_file_is_refused(tmp_path: Path, value: str) -> None:
    manager = WorktreeManager(make_settings(tmp_path, value))
    with pytest.raises(MirrorError) as caught:
        manager.prepare_from_revision(revision_request("main"), cancel=token())
    assert caught.value.reason == "protocol_not_file"
    assert not manager.mirror_path("demo").exists()


def test_e_a_file_url_source_is_accepted(tmp_path: Path) -> None:
    source, head, _tree = make_source(tmp_path / "src", SAMPLE_FILES)
    manager = WorktreeManager(make_settings(tmp_path, f"file://{source}"))
    handle = manager.prepare_from_revision(revision_request("main"), cancel=token())
    assert handle.base_commit == head


def test_e_the_mirror_path_is_fixed_whatever_the_configuration_says(tmp_path: Path) -> None:
    source, _head, _tree = make_source(tmp_path / "src", SAMPLE_FILES)
    settings = make_settings(tmp_path, source)
    manager = WorktreeManager(settings)
    manager.prepare_from_revision(revision_request("main"), cancel=token())
    mirror = settings.data_dir / "mirrors" / "demo"
    assert manager.mirror_path("demo") == mirror
    assert (mirror / "HEAD").is_file() and (mirror / "objects").is_dir()
    assert "mirror" not in RepoEntry.model_fields  # no configuration key can move it (L170)
    # A source inside the mirrors directory is refused (the mirror is never its own source).
    inside = make_settings(tmp_path / "second", source)
    inside_mirror = inside.mirrors_dir / "demo"
    looped = inside.model_copy(
        update={
            "repos": {
                "demo": inside.repos["demo"].model_copy(update={"source": str(inside_mirror)})
            }
        }
    )
    inside_mirror.mkdir(parents=True)
    with pytest.raises(MirrorError) as caught:
        WorktreeManager(looped).prepare_from_revision(revision_request("main"), cancel=token())
    assert caught.value.reason == "source_is_mirror"


def test_e_objects_written_into_the_run_git_dir_leave_the_mirror_unchanged(
    tmp_path: Path,
) -> None:
    source, _head, _tree = make_source(tmp_path / "src", SAMPLE_FILES)
    manager = WorktreeManager(make_settings(tmp_path, source))
    handle = manager.prepare_from_revision(revision_request("main"), cancel=token())
    mirror_objects = manager.mirror_path("demo") / "objects"
    before = snapshot(mirror_objects)
    alternates = (Path(handle.git_dir) / "objects" / "info" / "alternates").read_text()
    assert alternates == f"{mirror_objects}\n"
    runner = HostGit(tmp_path / "test-git-state")
    oid = runner.hash_object(Path(handle.git_dir), b"written by a later step\n", write=True)
    assert snapshot(mirror_objects) == before
    loose = Path(handle.git_dir) / "objects" / oid[:2] / oid[2:]
    assert loose.is_file()
    # The run's git directory still reads the mirror's objects through the alternate.
    assert runner.resolve_tree(Path(handle.git_dir), handle.base_commit) == handle.base_tree


def test_e_a_new_branch_in_the_source_is_fetched(tmp_path: Path) -> None:
    source, _head, _tree = make_source(tmp_path / "src", SAMPLE_FILES)
    manager = WorktreeManager(make_settings(tmp_path, source))
    manager.prepare_from_revision(revision_request("main"), cancel=token())
    new, tree = add_commit(source, {"only.txt": (b"only\n", REGULAR)}, "refs/heads/feature")
    handle = manager.prepare_from_revision(
        revision_request("feature", "01JD0000000000000000000005"), cancel=token()
    )
    assert handle.base_commit == new and handle.base_tree == tree


def test_e_a_run_git_dir_of_another_mirror_is_refused(tmp_path: Path) -> None:
    source, _head, _tree = make_source(tmp_path / "src", SAMPLE_FILES)
    manager = WorktreeManager(make_settings(tmp_path, source))
    handle = manager.prepare_from_revision(revision_request("main"), cancel=token())
    alternates = Path(handle.git_dir) / "objects" / "info" / "alternates"
    alternates.write_text(f"{tmp_path / 'elsewhere' / 'objects'}\n")
    with pytest.raises(MirrorError) as caught:
        manager.prepare_from_revision(revision_request("main"), cancel=token())
    assert caught.value.reason == "run_git_dir_mismatch"
