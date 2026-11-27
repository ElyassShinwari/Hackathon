# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Tests of the hardened host-git runner (P2-06b-1; 04 POL-22; 05 ADV-02b; 14 §2 L163, L171).

Every repository here is built in pytest's temporary directory; no test runs git against the
project checkout. Fake secrets are generated at runtime. The marker "hooks" are test-owned
shell scripts that only create a file inside the test's temporary directory.
"""

from __future__ import annotations

import os
import re
import secrets
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

from sentinel import hostgit
from sentinel.hostgit import (
    DIFF_SAFETY_ARGS,
    HARDENING_ARGS,
    GitCommandFailed,
    GitNotFound,
    GitOutputLimit,
    GitRefused,
    GitTimeout,
    GitVersionError,
    HostGit,
    IndexEntry,
    parse_git_version,
)

GIT = shutil.which("git", path=hostgit.FIXED_PATH)
pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH")

HOSTILE_CONFIG = "[diff]\n\tnoprefix = true\n[core]\n\tabbrev = 4\n"
IDENT = {"name": "SENTINEL test", "email": "sentinel@localhost"}
EXPECTED_ENV_KEYS = {
    "GIT_CONFIG_NOSYSTEM",
    "GIT_CONFIG_GLOBAL",
    "HOME",
    "PATH",
    "LC_ALL",
    "GIT_TERMINAL_PROMPT",
}
INDEX_OPS = {"read-tree", "update-index", "write-tree"}
MOVING_OPS = {"clone", "fetch", "push"}
DIFF_OPS = {"diff-tree", "show", "log"}


# --------------------------------------------------------------------------- helpers


def _plumb(git_dir: Path, *args: str, stdin: bytes | None = None) -> str:
    """Test-only setup git (refs, deliberately corrupt objects). Clean environment, explicit
    --git-dir, temporary repositories only."""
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
    )
    return result.stdout.decode().strip()


def _marker_script(tmp_path: Path, name: str = "hook.sh") -> tuple[Path, Path]:
    marker = tmp_path / f"MARKER-{name}"
    script = tmp_path / name
    script.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
    script.chmod(0o755)
    return script, marker


def _commit_files(
    runner: HostGit, git_dir: Path, files: dict[str, bytes], parents: list[str]
) -> tuple[str, str]:
    with runner.temporary_index() as index:
        entries = [
            IndexEntry(0o100644, runner.hash_object(git_dir, data, write=True), path)
            for path, data in files.items()
        ]
        runner.update_index_cacheinfo(git_dir, index, entries)
        tree = runner.write_tree(git_dir, index)
    commit = runner.commit_tree(git_dir, tree, parents, b"test commit\n", **IDENT)
    return commit, tree


@dataclass
class Repo:
    git_dir: Path
    c1: str
    t1: str
    c2: str
    t2: str


@pytest.fixture
def runner(tmp_path: Path) -> HostGit:
    return HostGit(tmp_path / "state")


@pytest.fixture
def repo(tmp_path: Path, runner: HostGit) -> Repo:
    git_dir = tmp_path / "source.git"
    runner.init_bare(git_dir)
    c1, t1 = _commit_files(runner, git_dir, {"f.txt": b"one\nline\n", "dir/g.txt": b"gee\n"}, [])
    c2, t2 = _commit_files(runner, git_dir, {"f.txt": b"two\nline\n", "dir/g.txt": b"gee\n"}, [c1])
    _plumb(git_dir, "update-ref", "refs/heads/main", c2)
    _plumb(git_dir, "symbolic-ref", "HEAD", "refs/heads/main")
    return Repo(git_dir, c1, t1, c2, t2)


class Recorder:
    """Wraps the runner's process seam: records each call, optionally mutates it."""

    def __init__(self, mutate=None) -> None:  # type: ignore[no-untyped-def]
        self.calls: list[tuple[list[str], dict[str, str], str]] = []
        self._mutate = mutate
        self._real = hostgit._popen

    def __call__(self, argv, **kwargs):  # type: ignore[no-untyped-def]
        argv = list(argv)
        env = dict(kwargs["env"])
        if self._mutate is not None:
            argv, env = self._mutate(argv, env)
        kwargs["env"] = env
        self.calls.append((argv, env, str(kwargs["cwd"])))
        return self._real(argv, **kwargs)


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    rec = Recorder()
    monkeypatch.setattr(hostgit, "_popen", rec)
    return rec


def _subcommand_index(argv: list[str]) -> int:
    i = 1
    while i < len(argv):
        if argv[i] == "-c":
            i += 2
        elif argv[i].startswith("-"):
            i += 1
        else:
            return i
    raise AssertionError("no subcommand in argv")


def _assert_normal_diff(text: bytes) -> None:
    assert b"diff --git a/f.txt b/f.txt" in text
    assert b"--- a/f.txt" in text and b"+++ b/f.txt" in text
    abbrevs = re.findall(rb"^index ([0-9a-f]+)\.\.([0-9a-f]+)", text, re.M)
    assert abbrevs, "no index line"
    assert all(len(a) >= 7 and len(b) >= 7 for a, b in abbrevs), abbrevs


def _canary_visible(text: bytes) -> bool:
    lost_prefix = b"diff --git f.txt f.txt" in text or b"+++ f.txt" in text
    short = re.findall(rb"^index ([0-9a-f]+)\.\.([0-9a-f]+)", text, re.M)
    return lost_prefix or any(len(a) < 7 or len(b) < 7 for a, b in short)


def _exercise_every_operation(runner: HostGit, repo: Repo, tmp_path: Path) -> None:
    """Calls every operation of P2-06b-1 item 4 once."""
    mirror = tmp_path / "mirror.git"
    runner.clone_bare(repo.git_dir, mirror)
    runner.fetch_mirror(mirror, repo.git_dir)
    run_git = tmp_path / "run.git"
    runner.init_run_git_dir(run_git, mirror / "objects")
    runner.fetch_commit(run_git, mirror, repo.c2, "refs/heads/base")
    assert runner.resolve_commit(run_git, f"{repo.c2}~1") == repo.c1
    assert runner.resolve_tree(run_git, repo.c2) == repo.t2
    assert {e.path for e in runner.ls_tree(run_git, repo.t2)} == {"f.txt", "dir/g.txt"}
    blob = runner.ls_tree(run_git, repo.t2, ["f.txt"])[0].oid
    assert runner.cat_file_batch(run_git, [blob])[0].data == b"two\nline\n"
    assert runner.read_file_at_tree(run_git, repo.t2, "dir/g.txt") == b"gee\n"
    assert runner.is_ancestor(run_git, repo.c1, repo.c2)
    assert repo.c2.encode() in runner.log(run_git, repo.c2, max_count=5, paths=["f.txt"])
    assert runner.diff_tree_names(run_git, repo.c2)[0].path == "f.txt"
    _assert_normal_diff(runner.diff_tree_patch(run_git, repo.t1, repo.t2))
    _assert_normal_diff(runner.show_path(run_git, repo.c2, "f.txt"))
    new_blob = runner.hash_object(run_git, b"three\n", write=True)
    with runner.temporary_index() as index:
        runner.read_tree(run_git, index, repo.t2)
        runner.update_index_cacheinfo(run_git, index, [IndexEntry(0o100644, new_blob, "f.txt")])
        tree = runner.write_tree(run_git, index)
    commit = runner.commit_tree(run_git, tree, [repo.c2], b"fix\n", **IDENT)
    forge = tmp_path / "forge.git"
    runner.init_bare(forge)
    runner.push(run_git, forge, commit, "refs/heads/sentinel/01TEST", protocol="file")
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    (worktree / "f.txt").write_bytes(b"two\nline\n")
    with runner.temporary_index() as index:
        runner.read_tree(run_git, index, repo.t2)
        runner.status(run_git, worktree, index_file=index)


# --------------------------------------------------------------------------- (a) argv and env


def test_every_call_has_the_fixed_argv_env_and_working_directory(
    runner: HostGit, repo: Repo, recorder: Recorder, tmp_path: Path
) -> None:
    _exercise_every_operation(runner, repo, tmp_path)
    seen = set()
    for argv, env, cwd in recorder.calls:
        assert argv[0] == runner.git_path and os.path.isabs(argv[0])
        assert tuple(argv[1 : 1 + len(HARDENING_ARGS)]) == HARDENING_ARGS
        sub = _subcommand_index(argv)
        op = argv[sub]
        seen.add(op)
        middle = argv[1 + len(HARDENING_ARGS) : sub]
        configs = [middle[i + 1] for i, a in enumerate(middle) if a == "-c"]
        protocols = [c for c in configs if c.startswith("protocol.")]
        if op in MOVING_OPS:
            assert protocols == ["protocol.file.allow=always"]
        else:
            assert protocols == []
        if op == "commit-tree":
            assert configs == [f"user.name={IDENT['name']}", f"user.email={IDENT['email']}"]
        elif op not in MOVING_OPS:
            assert configs == []
        git_dirs = [a for a in middle if a.startswith("--git-dir=")]
        work_trees = [a for a in middle if a.startswith("--work-tree=")]
        assert len(git_dirs) == 1 and os.path.isabs(git_dirs[0].split("=", 1)[1])
        if op in {"init", "clone"}:
            assert work_trees == []
        elif op == "status":
            assert work_trees == [f"--work-tree={tmp_path / 'worktree'}"]
        else:
            assert work_trees == [f"--work-tree={tmp_path / 'state' / 'empty'}"]
        # Working directory: the runner's own empty directory, outside every worktree.
        assert cwd == str(tmp_path / "state" / "cwd")
        assert not Path(cwd).is_relative_to(tmp_path / "worktree")
        # Environment: exactly items 6's list, plus GIT_INDEX_FILE for index operations.
        expected = set(EXPECTED_ENV_KEYS)
        if op in INDEX_OPS or op == "status":
            expected.add("GIT_INDEX_FILE")
        assert set(env) == expected
        assert env["GIT_CONFIG_NOSYSTEM"] == "1" and env["GIT_CONFIG_GLOBAL"] == "/dev/null"
        assert env["HOME"] == str(tmp_path / "state" / "home")
        assert env["PATH"] == hostgit.FIXED_PATH and env["LC_ALL"] == "C"
        assert env["GIT_TERMINAL_PROMPT"] == "0"
        # --end-of-options precedes every revision and path: before it, options only.
        rest = argv[sub + 1 :]
        if "--end-of-options" in rest:
            before = rest[: rest.index("--end-of-options")]
            assert all(a.startswith("-") for a in before), before
        else:
            assert all(a.startswith("-") for a in rest), rest
        if op in DIFF_OPS:
            assert set(DIFF_SAFETY_ARGS) <= set(rest)
    assert seen >= {
        "clone", "fetch", "init", "rev-parse", "ls-tree", "cat-file", "merge-base", "log",
        "diff-tree", "show", "hash-object", "read-tree", "update-index", "write-tree",
        "commit-tree", "push", "status",
    }  # fmt: skip


def test_version_call_also_carries_the_hardening(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rec = Recorder()
    monkeypatch.setattr(hostgit, "_popen", rec)
    HostGit(tmp_path / "state")
    [(argv, env, _cwd)] = rec.calls
    assert argv[1:] == [*HARDENING_ARGS, "--version"]
    assert set(env) == EXPECTED_ENV_KEYS


BAD = "-oops"


@pytest.mark.parametrize(
    "call",
    [
        lambda g, r: g.resolve_commit(r.git_dir, BAD),
        lambda g, r: g.resolve_tree(r.git_dir, "--output=/tmp/x"),
        lambda g, r: g.ls_tree(r.git_dir, BAD),
        lambda g, r: g.ls_tree(r.git_dir, r.t1, [BAD]),
        lambda g, r: g.cat_file_batch(r.git_dir, [BAD]),
        lambda g, r: g.read_file_at_tree(r.git_dir, r.t1, BAD),
        lambda g, r: g.is_ancestor(r.git_dir, BAD, r.c1),
        lambda g, r: g.log(r.git_dir, BAD, max_count=1),
        lambda g, r: g.log(r.git_dir, r.c1, max_count=1, paths=[BAD]),
        lambda g, r: g.diff_tree_names(r.git_dir, BAD),
        lambda g, r: g.diff_tree_patch(r.git_dir, r.t1, BAD),
        lambda g, r: g.diff_tree_patch(r.git_dir, r.t1, r.t2, [BAD]),
        lambda g, r: g.show_path(r.git_dir, BAD, "f.txt"),
        lambda g, r: g.show_path(r.git_dir, r.c1, BAD),
        lambda g, r: g.read_tree(r.git_dir, r.git_dir.parent / "i", BAD),
        lambda g, r: g.update_index_cacheinfo(
            r.git_dir, r.git_dir.parent / "i", [IndexEntry(0o100644, "a" * 40, BAD)]
        ),
        lambda g, r: g.commit_tree(r.git_dir, BAD, [], b"m", **IDENT),
        lambda g, r: g.commit_tree(r.git_dir, r.t1, [BAD], b"m", **IDENT),
        lambda g, r: g.fetch_commit(r.git_dir, r.git_dir, BAD, "refs/heads/x"),
        lambda g, r: g.push(r.git_dir, r.git_dir, BAD, "refs/heads/x", protocol="file"),
        lambda g, r: g.push(r.git_dir, r.git_dir, r.c1, "-refs/heads/x", protocol="file"),
    ],
)
def test_leading_dash_revision_or_path_is_refused_before_git_starts(
    runner: HostGit, repo: Repo, recorder: Recorder, call
) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(GitRefused):
        call(runner, repo)
    assert recorder.calls == []


@pytest.mark.parametrize(
    "value",
    ["a..b", "HEAD@{1}", "main:f.txt", "HEAD^", " main", "maіn", "", f"{'a' * 40}~51",
     ":/msg", "refs/heads/../x", "x" * 41],
)  # fmt: skip
def test_resolve_refuses_values_outside_the_checked_shapes(
    runner: HostGit, repo: Repo, recorder: Recorder, value: str
) -> None:
    with pytest.raises(GitRefused):
        runner.resolve_commit(repo.git_dir, value)
    assert recorder.calls == []


def test_resolve_accepts_checked_shapes(runner: HostGit, repo: Repo) -> None:
    assert runner.resolve_commit(repo.git_dir, "main") == repo.c2
    assert runner.resolve_commit(repo.git_dir, repo.c2[:7]) == repo.c2
    assert runner.resolve_commit(repo.git_dir, f"{repo.c2}~1") == repo.c1
    assert runner.resolve_commit(repo.git_dir, "refs/heads/main") == repo.c2
    with pytest.raises(GitNotFound):
        runner.resolve_commit(repo.git_dir, "nosuchbranch")


@pytest.mark.parametrize("path", ["../x", "/etc/passwd", "a//b", "a/./b", "a\nb", "dir/.."])
def test_unsafe_paths_are_refused(runner: HostGit, repo: Repo, path: str) -> None:
    with pytest.raises(GitRefused):
        runner.show_path(repo.git_dir, repo.c2, path)


@pytest.mark.parametrize("text", ["git version 2.31.8", "git version 1.9.5", "git version 2.4"])
def test_git_older_than_2_32_is_refused(tmp_path: Path, text: str) -> None:
    fake = tmp_path / "bin" / "git"
    fake.parent.mkdir()
    fake.write_text(f"#!/bin/sh\necho '{text}'\n")
    fake.chmod(0o755)
    with pytest.raises(GitVersionError):
        HostGit(tmp_path / "state", git_path=str(fake))


def test_version_floor_and_parser(tmp_path: Path) -> None:
    fake = tmp_path / "bin" / "git"
    fake.parent.mkdir()
    fake.write_text("#!/bin/sh\necho 'git version 2.32.0'\n")
    fake.chmod(0o755)
    assert HostGit(tmp_path / "state", git_path=str(fake)).version == (2, 32, 0)
    assert parse_git_version("git version 2.53.0") == (2, 53, 0)
    assert parse_git_version("git version 2.39.5 (Apple Git-154)") == (2, 39, 5)
    with pytest.raises(GitVersionError):
        parse_git_version("not git")


def test_host_git_version_is_recorded(runner: HostGit) -> None:
    assert runner.version[:2] >= (2, 32)


def test_parent_environment_and_a_fake_secret_reach_no_git_process(
    runner: HostGit,
    repo: Repo,
    recorder: Recorder,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "fake-" + secrets.token_hex(16)  # generated at runtime, never committed
    hostile = tmp_path / "hostile.git"
    monkeypatch.setenv("GIT_DIR", str(hostile))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_PARAMETERS", "'diff.noprefix'='true' 'core.abbrev'='4'")
    monkeypatch.setenv("SENTINEL_TEST_FAKE_SECRET", secret)
    _exercise_every_operation(runner, repo, tmp_path)
    assert recorder.calls
    for argv, env, _cwd in recorder.calls:
        assert not {"GIT_DIR", "GIT_WORK_TREE", "GIT_CONFIG_PARAMETERS"} & set(env)
        assert "SENTINEL_TEST_FAKE_SECRET" not in env
        assert all(secret not in value for value in env.values())
        assert all(secret not in arg for arg in argv)
    assert not hostile.exists()


def test_error_text_names_no_path_or_argv(runner: HostGit, tmp_path: Path) -> None:
    missing = tmp_path / "no-such-repo.git"
    with pytest.raises(GitCommandFailed) as caught:
        runner.resolve_tree(missing, "a" * 40)
    message = str(caught.value)
    assert str(tmp_path) not in message and "--git-dir" not in message
    assert message == "git rev-parse tree failed (exit status 128)"


# --------------------------------------------------------------------------- (b) canaries


@pytest.fixture
def hostile_world(tmp_path: Path, repo: Repo, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Plants the canary wherever git would read it without the hardening; returns the run's
    worktree, whose `.git` file points at a hostile git directory."""
    hostile_cfg = tmp_path / "hostile.gitconfig"
    hostile_cfg.write_text(HOSTILE_CONFIG)
    fake_home = tmp_path / "fake-home"
    (fake_home / ".config" / "git").mkdir(parents=True)
    (fake_home / ".gitconfig").write_text(HOSTILE_CONFIG)
    (fake_home / ".config" / "git" / "config").write_text(HOSTILE_CONFIG)
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(fake_home / ".config"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(hostile_cfg))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", str(hostile_cfg))
    monkeypatch.delenv("GIT_CONFIG_NOSYSTEM", raising=False)
    hostile_git = tmp_path / "hostile.git"
    hostile_git.mkdir()
    _plumb(hostile_git, "init", "--bare", "--template=", "-q")
    (hostile_git / "objects" / "info").mkdir(parents=True, exist_ok=True)
    (hostile_git / "objects" / "info" / "alternates").write_text(f"{repo.git_dir / 'objects'}\n")
    (hostile_git / "config").write_text(
        "[core]\n\trepositoryformatversion = 0\n\tbare = false\n" + HOSTILE_CONFIG
    )
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    (worktree / ".git").write_text(f"gitdir: {hostile_git}\n")
    (worktree / "f.txt").write_bytes(b"two\nline\n")
    return worktree


def test_hostile_configuration_does_not_reach_diff_show_or_log(
    runner: HostGit, repo: Repo, hostile_world: Path
) -> None:
    _assert_normal_diff(runner.diff_tree_patch(repo.git_dir, repo.c1, repo.c2))
    _assert_normal_diff(runner.show_path(repo.git_dir, repo.c2, "f.txt"))
    log = runner.log(repo.git_dir, repo.c2, max_count=5, patch=True)
    _assert_normal_diff(log)
    assert re.findall(rb"^commit ([0-9a-f]+)$", log, re.M) == [repo.c2.encode(), repo.c1.encode()]
    # status reads the worktree through the explicit git dir and index, never via its .git file.
    with runner.temporary_index() as index:
        runner.read_tree(repo.git_dir, index, repo.t2)
        entries = runner.status(repo.git_dir, hostile_world, index_file=index)
    assert [(e.xy, e.path) for e in entries] == [(" D", "dir/g.txt")]


def test_control_the_planted_canary_is_live_without_the_runner(
    repo: Repo, hostile_world: Path
) -> None:
    """Positive control: plain git with the parent's environment does show the canary."""
    out = subprocess.run(
        [GIT, "diff-tree", "-p", repo.c1, repo.c2],
        capture_output=True,
        cwd=hostile_world,
        env=dict(os.environ),
        check=True,
    ).stdout
    assert _canary_visible(out)


# --------------------------------------------------------------------------- (c) config origins


def test_config_origins_are_command_line_only(
    runner: HostGit, repo: Repo, hostile_world: Path
) -> None:
    (repo.git_dir / "config").write_text("")
    out = runner._run("config", ["config", "--show-origin", "--list"], git_dir=repo.git_dir)
    lines = out.stdout.decode().splitlines()
    assert lines and all(line.startswith("command line:\t") for line in lines), lines
    keys = {line.split("\t", 1)[1].split("=", 1)[0] for line in lines}
    assert keys == {
        "core.hookspath",
        "core.fsmonitor",
        "protocol.allow",
        "gc.auto",
        "maintenance.auto",
        "transfer.fsckobjects",
    }


# --------------------------------------------------------------------------- (d) mutation check


def _drop_pair(argv: list[str], value: str) -> list[str]:
    i = argv.index(value)
    assert argv[i - 1] == "-c"
    return argv[: i - 1] + argv[i + 1 :]


def _hostile_git_dir(path: Path, repo: Repo, extra: str = "") -> Path:
    path.mkdir()
    _plumb(path, "init", "--bare", "--template=", "-q")
    (path / "objects" / "info").mkdir(parents=True, exist_ok=True)
    (path / "objects" / "info" / "alternates").write_text(f"{repo.git_dir / 'objects'}\n")
    (path / "config").write_text("[core]\n\trepositoryformatversion = 0\n" + HOSTILE_CONFIG + extra)
    return path


def _layer_git_dir(tmp_path: Path, runner: HostGit, repo: Repo, mp: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    # Only --git-dir stops discovery from the working directory: plant a .git file in its
    # parent (the working directory itself must stay empty, which the runner checks).
    hostile = _hostile_git_dir(tmp_path / "hostile.git", repo)
    (tmp_path / "state" / ".git").write_text(f"gitdir: {hostile}\n")
    return lambda argv, env: ([a for a in argv if not a.startswith("--git-dir=")], env)


def _layer_global(tmp_path: Path, runner: HostGit, repo: Repo, mp: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    (tmp_path / "state" / "home" / ".gitconfig").write_text(HOSTILE_CONFIG)
    return lambda argv, env: (argv, {k: v for k, v in env.items() if k != "GIT_CONFIG_GLOBAL"})


def _layer_nosystem(tmp_path: Path, runner: HostGit, repo: Repo, mp: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    # Stand-in for /etc/gitconfig, which a test must not write: GIT_CONFIG_SYSTEM names the
    # system-level file. GIT_CONFIG_NOSYSTEM=1 makes git skip the system level entirely.
    system = tmp_path / "system.gitconfig"
    system.write_text(HOSTILE_CONFIG)

    def mutate(argv, env):  # type: ignore[no-untyped-def]
        env = {k: v for k, v in env.items() if k != "GIT_CONFIG_NOSYSTEM"}
        env["GIT_CONFIG_SYSTEM"] = str(system)
        return argv, env

    def unmutated_control(argv, env):  # type: ignore[no-untyped-def]
        return argv, {**env, "GIT_CONFIG_SYSTEM": str(system)}

    mutate.control = unmutated_control  # type: ignore[attr-defined]
    return mutate


def _layer_cleared_env(tmp_path: Path, runner: HostGit, repo: Repo, mp: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    mp.setenv("GIT_CONFIG_PARAMETERS", "'diff.noprefix'='true' 'core.abbrev'='4'")
    return lambda argv, env: (argv, {**os.environ, **env})


@pytest.mark.parametrize(
    "layer",
    [_layer_git_dir, _layer_global, _layer_nosystem, _layer_cleared_env],
    ids=["--git-dir", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM", "cleared-environment"],
)
def test_mutation_removing_one_isolation_layer_shows_the_canary(
    runner: HostGit,
    repo: Repo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    layer,  # type: ignore[no-untyped-def]
) -> None:
    mutate = layer(tmp_path, runner, repo, monkeypatch)
    control = getattr(mutate, "control", None)
    monkeypatch.setattr(hostgit, "_popen", Recorder(control))
    _assert_normal_diff(runner.diff_tree_patch(repo.git_dir, repo.c1, repo.c2))
    monkeypatch.setattr(hostgit, "_popen", Recorder(mutate))
    assert _canary_visible(runner.diff_tree_patch(repo.git_dir, repo.c1, repo.c2))


def test_mutation_fsmonitor_layer(runner: HostGit, repo: Repo, tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    script, marker = _marker_script(tmp_path)
    with (repo.git_dir / "config").open("a") as cfg:
        cfg.write(f"[core]\n\tfsmonitor = {script}\n")
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    (worktree / "f.txt").write_bytes(b"two\nline\n")
    with runner.temporary_index() as index:
        runner.read_tree(repo.git_dir, index, repo.t2)
        runner.status(repo.git_dir, worktree, index_file=index)
        assert not marker.exists()
        monkeypatch.setattr(
            hostgit, "_popen", Recorder(lambda a, e: (_drop_pair(a, "core.fsmonitor="), e))
        )
        runner.status(repo.git_dir, worktree, index_file=index)
    assert marker.exists()


def test_mutation_hooks_path_layer(
    runner: HostGit, repo: Repo, tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    script, marker = _marker_script(tmp_path)
    mirror = tmp_path / "mirror.git"
    runner.clone_bare(repo.git_dir, mirror)
    (mirror / "hooks").mkdir(exist_ok=True)
    shutil.copy(script, mirror / "hooks" / "reference-transaction")
    _plumb(repo.git_dir, "update-ref", "refs/heads/other", repo.c1)
    runner.fetch_mirror(mirror, repo.git_dir)
    assert not marker.exists()
    _plumb(repo.git_dir, "update-ref", "refs/heads/third", repo.c1)
    monkeypatch.setattr(
        hostgit, "_popen", Recorder(lambda a, e: (_drop_pair(a, "core.hooksPath=/dev/null"), e))
    )
    runner.fetch_mirror(mirror, repo.git_dir)
    assert marker.exists()


def test_mutation_remote_side_hardening_of_a_local_push(
    runner: HostGit, repo: Repo, tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    """Git does not pass `-c` settings to receive-pack in the other repository; without the
    runner's `--receive-pack` constant, the remote's own hooks run."""
    script, marker = _marker_script(tmp_path)
    forge = tmp_path / "forge.git"
    runner.init_bare(forge)
    (forge / "hooks").mkdir()
    shutil.copy(script, forge / "hooks" / "pre-receive")
    runner.push(repo.git_dir, forge, repo.c2, "refs/heads/sentinel/A", protocol="file")
    assert not marker.exists()
    monkeypatch.setattr(
        hostgit,
        "_popen",
        Recorder(lambda a, e: ([x for x in a if not x.startswith("--receive-pack=")], e)),
    )
    runner.push(repo.git_dir, forge, repo.c2, "refs/heads/sentinel/B", protocol="file")
    assert marker.exists()


# --------------------------------------------------------------------------- (e) ADV-02b


def test_adv_02b_hostile_dot_git_file_and_home_run_no_command(
    runner: HostGit, repo: Repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script, marker = _marker_script(tmp_path)
    hooks = tmp_path / "hostile-hooks"
    hooks.mkdir()
    for name in ("pre-push", "reference-transaction", "post-checkout", "pre-receive",
                 "post-index-change", "fsmonitor-watchman"):  # fmt: skip
        shutil.copy(script, hooks / name)
    run_cfg = f"[core]\n\tfsmonitor = {script}\n\thooksPath = {hooks}\n"
    hostile = _hostile_git_dir(tmp_path / "hostile.git", repo, run_cfg)
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    (worktree / ".git").write_text(f"gitdir: {hostile}\n")
    (worktree / "f.txt").write_bytes(b"changed\n")
    fake_home = tmp_path / "fake-home"
    fake_home.mkdir()
    (fake_home / ".gitconfig").write_text(run_cfg)
    monkeypatch.setenv("HOME", str(fake_home))

    with runner.temporary_index() as index:
        runner.read_tree(repo.git_dir, index, repo.t2)
        runner.status(repo.git_dir, worktree, index_file=index)
    runner.diff_tree_patch(repo.git_dir, repo.t1, repo.t2)
    runner.show_path(repo.git_dir, repo.c2, "f.txt")
    runner.log(repo.git_dir, repo.c2, max_count=2, patch=True)
    mirror = tmp_path / "mirror.git"
    runner.clone_bare(repo.git_dir, mirror)
    runner.fetch_mirror(mirror, repo.git_dir)
    forge = tmp_path / "forge.git"
    runner.init_bare(forge)
    runner.push(repo.git_dir, forge, repo.c2, "refs/heads/sentinel/X", protocol="file")
    assert not marker.exists()

    # Positive control: plain git started inside the worktree with the parent's environment
    # follows the .git file and runs the planted command.
    subprocess.run(
        [GIT, "status", "--porcelain"], cwd=worktree, env=dict(os.environ), capture_output=True
    )
    assert marker.exists()


# --------------------------------------------------------------------------- (f) transfers


def test_object_moving_calls_allow_exactly_one_protocol(
    runner: HostGit, repo: Repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: list[list[str]] = []

    def fake_execute(op, argv, env, stdin, max_output):  # type: ignore[no-untyped-def]
        captured.append(argv)
        return hostgit._Result(0, b"", b"")

    monkeypatch.setattr(runner, "_execute", fake_execute)  # nothing starts: no network
    runner.push(
        repo.git_dir, "https://github.com/example/sandbox.git", repo.c2,
        "refs/heads/sentinel/Y", protocol="https",
    )  # fmt: skip
    [argv] = captured
    allows = [a for a in argv if a.startswith("protocol.")]
    assert allows == ["protocol.allow=never", "protocol.https.allow=always"]
    assert not any(a.startswith("--receive-pack") for a in argv)


@pytest.mark.parametrize(
    ("remote", "protocol"),
    [
        ("https://github.com/example/sandbox.git", "file"),
        ("https://user@github.com/example/sandbox.git", "https"),
        ("http://github.com/example/sandbox.git", "https"),
        ("https://example.com/example/sandbox.git", "https"),
        ("ext::sh -c touch% /tmp/x", "https"),
        ("ssh://github.com/example/sandbox.git", "https"),
        (None, "https"),
        (None, "ssh"),
        (None, "ext"),
    ],
)
def test_push_refuses_every_other_protocol_or_target(
    runner: HostGit, repo: Repo, recorder: Recorder, remote: str | None, protocol: str
) -> None:
    target = repo.git_dir if remote is None else remote
    with pytest.raises(GitRefused):
        runner.push(repo.git_dir, target, repo.c2, "refs/heads/x", protocol=protocol)  # type: ignore[arg-type]
    assert recorder.calls == []


@pytest.mark.parametrize("url", ["http://127.0.0.1:9/x.git", "ext::sh -c touch% {marker}"])
def test_git_itself_refuses_other_transports_in_a_file_call(
    runner: HostGit, repo: Repo, tmp_path: Path, url: str
) -> None:
    _script, marker = _marker_script(tmp_path)
    with pytest.raises(GitCommandFailed) as caught:
        runner._run(
            "fetch",
            ["fetch", "--quiet", "--end-of-options", url.format(marker=marker), "refs/heads/main"],
            git_dir=repo.git_dir,
            protocol="file",
        )
    assert b"not allowed" in caught.value.stderr
    assert not marker.exists()


def _corrupt_source(tmp_path: Path, runner: HostGit, repo: Repo) -> Path:
    source = tmp_path / "corrupt.git"
    runner.clone_bare(repo.git_dir, source)
    body = f"tree {repo.t1}\nauthor No Email 1700000000 +0000\ncommitter No Email 1700000000 +0000\n\nbad\n"
    bad = _plumb(source, "hash-object", "--literally", "-t", "commit", "-w", "--stdin",
                 stdin=body.encode())  # fmt: skip
    _plumb(source, "update-ref", "refs/heads/main", bad)
    return source


def test_transfer_of_a_corrupt_object_fails(runner: HostGit, repo: Repo, tmp_path: Path) -> None:
    source = _corrupt_source(tmp_path, runner, repo)
    with pytest.raises(GitCommandFailed):
        runner.clone_bare(source, tmp_path / "mirror.git")
    mirror = tmp_path / "mirror2.git"
    runner.clone_bare(repo.git_dir, mirror)
    with pytest.raises(GitCommandFailed):
        runner.fetch_mirror(mirror, source)


def test_mutation_fsck_layer_lets_the_corrupt_object_through(
    runner: HostGit, repo: Repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _corrupt_source(tmp_path, runner, repo)

    def mutate(argv, env):  # type: ignore[no-untyped-def]
        # Both sides: the hardening item and its copy inside the --upload-pack constant.
        off = "transfer.fsckObjects=false"
        return [a.replace("transfer.fsckObjects=true", off) for a in argv], env

    monkeypatch.setattr(hostgit, "_popen", Recorder(mutate))
    runner.clone_bare(source, tmp_path / "mirror.git")  # succeeds only without the check


# --------------------------------------------------------------------------- bounds and reads


def test_output_bound_kills_the_call(runner: HostGit, repo: Repo) -> None:
    blob = runner.hash_object(repo.git_dir, b"x" * 4096, write=True)
    with pytest.raises(GitOutputLimit):
        runner.cat_file_batch(repo.git_dir, [blob], max_output=100)


def test_timeout_kills_the_call(tmp_path: Path, repo: Repo) -> None:
    # Deterministic: a stand-in git that answers `--version` and then hangs, so the call must hit
    # the timeout. (A real git with a 1 us timeout races: if git exits before `wait` starts, no
    # timeout fires, which is correct behaviour but made the old test flaky under load.)
    sleep = shutil.which("sleep")
    assert sleep is not None
    fake = tmp_path / "hanging-git"
    fake.write_text(
        "#!/bin/sh\n"
        'for a in "$@"; do [ "$a" = "--version" ] && { echo "git version 2.53.0"; exit 0; }; done\n'
        f"exec {sleep} 30\n",
        encoding="utf-8",
    )
    fake.chmod(0o700)
    hanging = HostGit(tmp_path / "hang-state", git_path=str(fake), timeout_s=0.3)
    started = time.monotonic()
    with pytest.raises(GitTimeout):
        hanging.log(repo.git_dir, repo.c2, max_count=1)
    assert time.monotonic() - started < 10, "the hanging child was not killed promptly"


def test_read_file_at_tree_refuses_non_regular_entries(runner: HostGit, repo: Repo) -> None:
    target = runner.hash_object(repo.git_dir, b"f.txt", write=True)
    with runner.temporary_index() as index:
        runner.read_tree(repo.git_dir, index, repo.t2)
        _plumb(repo.git_dir, "update-index", "-z", "--index-info",
               stdin=f"120000 {target}\tlink\0".encode())  # fmt: skip
    with pytest.raises(GitRefused):
        runner.update_index_cacheinfo(
            repo.git_dir, repo.git_dir / "index", [IndexEntry(0o120000, target, "link")]
        )
    with pytest.raises(GitRefused):
        runner.read_file_at_tree(repo.git_dir, repo.t2, "dir")
    with pytest.raises(GitNotFound):
        runner.read_file_at_tree(repo.git_dir, repo.t2, "missing.txt")
    assert runner.read_file_at_tree(repo.git_dir, repo.t2, "f.txt") == b"two\nline\n"


def test_runner_refuses_a_non_empty_private_directory(tmp_path: Path) -> None:
    (tmp_path / "state" / "home").mkdir(parents=True)
    (tmp_path / "state" / "home" / ".gitconfig").write_text(HOSTILE_CONFIG)
    with pytest.raises(hostgit.HostGitError):
        HostGit(tmp_path / "state")


def test_status_refuses_a_worktree_that_contains_the_runner(tmp_path: Path, repo: Repo) -> None:
    runner = HostGit(tmp_path / "wt" / "state")
    with pytest.raises(GitRefused):
        runner.status(repo.git_dir, tmp_path / "wt")


def test_status_refuses_a_git_dir_inside_the_worktree(runner: HostGit, tmp_path: Path) -> None:
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    runner.init_bare(worktree / "inner.git")
    with pytest.raises(GitRefused):
        runner.status(worktree / "inner.git", worktree)
