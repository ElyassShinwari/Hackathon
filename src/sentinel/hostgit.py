# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The one hardened host-git runner (04 POL-22; 03 §9; REG T-02, T-10; 14 §2 L84, L124, L131).

Every SENTINEL call of host git goes through `HostGit` (P2-05b, P2-06b, P2-09, P3-04). Callers
name an operation and pass typed revision, path and directory arguments; the runner builds the
argv itself, so no caller can pass a raw git option.

Hardening, applied to every call (each item only restricts, L131):

* The git binary's absolute path is resolved once, from a fixed PATH; git older than 2.32 is
  refused (2.32 added GIT_CONFIG_GLOBAL; 2.24 added --end-of-options; 2.30 taught rev-parse
  --end-of-options). An older git would silently read the user's global configuration.
* `HARDENING_ARGS` (below) comes first in every argv.
* `--git-dir` is always explicit, so git never discovers a repository (or a `.git` file) from
  the working directory or the worktree. `--work-tree` is the run's worktree only for `status`,
  the one operation that reads it; every other call gets a fixed empty directory that SENTINEL
  owns (the brief's reading of POL-22, P2-06b-1 item 6). Operations that create a bare
  repository (`init`, `clone`) take `--git-dir` only: git refuses a work tree with `--bare`.
* The working directory is that empty directory, never inside a worktree.
* The environment is replaced, never inherited: exactly `_base_env()` plus `GIT_INDEX_FILE` for
  the temporary-index operations. Nothing of the parent's environment reaches git (GIT_DIR,
  GIT_WORK_TREE, GIT_CONFIG_PARAMETERS, GIT_CONFIG_COUNT, proxies, tokens).
* `--end-of-options` precedes every revision and path argument; a revision or path that begins
  with "-" is refused before any process starts. Option values that carry an object ID
  (`commit-tree -p<oid>`) are full 40-hex IDs in stuck form, so they can never read as options.
* Revisions: a full 40-hex object ID or a ref chosen by code. Only `resolve_commit` and
  `resolve_tree` also accept a value that the caller has checked against its POL-11 grammar
  (04 §4.4; the grammars live in `domain/`, L135); this module re-checks only the shape.
* No program but git, started with an argument list (`shell=False`). For a push to a local
  repository git itself starts `receive-pack` through `sh -c` (its file transport); the
  `--receive-pack` value is a constant built here, so the remote side runs with the same
  hardening (git does not pass `-c` settings to the other repository's process).
* Every call has a timeout and a bounded output; the whole process group is killed on either.
* Every process is registered with the kill path while it runs (`killswitch.children`
  `host_processes()`; P4-10a, K15, 16 L-K14 KILL-5): a global kill, or a kill of the run whose
  gated action started it, kills its process group at kill step 4. A call whose scope is stopped
  (the kill flag, the run's token, or an earlier process of the same call killed) starts no new
  process: `GitNotStarted` before the start, `GitKilled` once it has started.
* Errors name the operation only. No argv, environment, path or token appears in the message
  (04 §6); git's stderr is kept, bounded, on `GitCommandFailed.stderr` for the caller to redact.
* Moving objects: `protocol.allow=never` stays, and an object-moving call allows exactly one
  protocol: `file` between SENTINEL's own repositories, or `https` for the GitHub push only.

The GitHub token path (P3-04a; 14 L196): `push_with_askpass` is the one operation that gives a
git process a secret. The token sits in an anonymous in-memory file (`memfd`, close-on-exec),
passed to that one process with `pass_fds`; the environment gains only `GIT_ASKPASS=<helper>` and
`SENTINEL_ASKPASS_FD=<number>`, neither a secret. The helper reads `/proc/self/fd/<n>`. The token
is never in argv, a URL, a git config file or the environment. Https calls also carry
`credential.helper=` (empty) and `http.followRedirects=false`.
"""

from __future__ import annotations

import contextlib
import io
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

__all__ = [
    "DIFF_SAFETY_ARGS",
    "HARDENING_ARGS",
    "MIN_GIT_VERSION",
    "DiffEntry",
    "GitCommandFailed",
    "GitKilled",
    "GitNotFound",
    "GitNotStarted",
    "GitObject",
    "GitOutputLimit",
    "GitRefused",
    "GitTimeout",
    "GitVersionError",
    "HostGit",
    "HostGitError",
    "IndexEntry",
    "StatusEntry",
    "TreeEntry",
    "parse_git_version",
]

MIN_GIT_VERSION: tuple[int, int] = (2, 32)
FIXED_PATH = "/usr/bin:/bin"
DEFAULT_TIMEOUT_S = 60.0
MAX_TIMEOUT_S = 600.0
DEFAULT_MAX_OUTPUT_BYTES = 64 * 1024 * 1024
MAX_STDERR_BYTES = 64 * 1024
MAX_LOG_COUNT = 1000

# Fixed configuration on every call (04 POL-22; 14 §2 L131). Order matters only for readability.
HARDENING_ARGS: tuple[str, ...] = (
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "core.fsmonitor=",
    "-c",
    "protocol.allow=never",
    "--no-optional-locks",
    "--no-replace-objects",
    "--literal-pathspecs",
    "-c",
    "gc.auto=0",
    "-c",
    "maintenance.auto=false",
    "-c",
    "transfer.fsckObjects=true",
)
# On every diff and show (L131).
DIFF_SAFETY_ARGS: tuple[str, ...] = ("--no-ext-diff", "--no-textconv")

Protocol = Literal["file", "https"]
_PROTOCOLS: frozenset[str] = frozenset({"file", "https"})

_OID_RE = re.compile(r"[0-9a-f]{40}")
_REF_COMPONENT_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,99}")
# The POL-11 shapes a checked model or triage value can take (04 §4.4): the triage revision
# grammar (which covers the git_history hex grammar) and "~N" with N <= 50 after the base.
_CHECKED_NAME_RE = re.compile(r"[0-9A-Za-z][0-9A-Za-z._-]{0,39}")
_ANCESTRY_RE = re.compile(r"(?P<base>.+?)~(?P<n>[0-9]{1,2})")
_MAX_ANCESTRY = 50
_GITHUB_HTTPS_RE = re.compile(
    r"https://github\.com/[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9][A-Za-z0-9._-]{0,99}(?:\.git)?"
)
_IDENTITY_RE = re.compile(r"[A-Za-z0-9 ._+@-]{1,100}")
_VERSION_RE = re.compile(r"git version (\d+)\.(\d+)(?:\.(\d+))?")
_ALLOWED_INDEX_MODES: frozenset[int] = frozenset({0o100644, 0o100755})


# --------------------------------------------------------------------------- errors


class HostGitError(Exception):
    """Base error. The message names the operation only (04 §6)."""


class GitRefused(HostGitError):
    """An argument was refused before any git process started."""


class GitNotStarted(GitRefused):
    """The process never started, so no effect happened (a ledger FAILED, never IN_DOUBT)."""


class GitVersionError(HostGitError):
    """Host git is missing or older than 2.32."""


class GitTimeout(HostGitError):
    """The call ran past its timeout; its process group was killed."""


class GitKilled(HostGitError):
    """The kill switch stopped the process after it started (P4-10a; K15). Its effect is
    unknown, so a forge treats it like a timeout: never "provably not pushed" (D12)."""


class GitOutputLimit(HostGitError):
    """The call wrote more than its output bound; its process group was killed."""


class GitNotFound(HostGitError):
    """A revision, object or path does not exist."""


class GitCommandFailed(HostGitError):
    """Git exited with an unexpected status.

    `stderr` holds at most `MAX_STDERR_BYTES` of git's error output. It can name paths, so it is
    never part of the message; a caller that logs it passes it through the redactor first.
    """

    def __init__(self, op: str, returncode: int, stderr: bytes) -> None:
        super().__init__(f"git {op} failed (exit status {returncode})")
        self.op = op
        self.returncode = returncode
        self.stderr = stderr


# --------------------------------------------------------------------------- value types


@dataclass(frozen=True)
class TreeEntry:
    mode: str
    type: str
    oid: str
    path: str


@dataclass(frozen=True)
class GitObject:
    oid: str
    type: str
    data: bytes


@dataclass(frozen=True)
class DiffEntry:
    status: str
    path: str
    old_path: str | None = None


@dataclass(frozen=True)
class IndexEntry:
    mode: int
    oid: str
    path: str


@dataclass(frozen=True)
class StatusEntry:
    xy: str
    path: str


@dataclass(frozen=True)
class _Result:
    returncode: int
    stdout: bytes
    stderr: bytes


# --------------------------------------------------------------------------- checks


def parse_git_version(text: str) -> tuple[int, int, int]:
    """Parse `git --version` output; raise GitVersionError when it cannot be read."""
    match = _VERSION_RE.search(text)
    if match is None:
        raise GitVersionError("git version could not be read")
    return int(match.group(1)), int(match.group(2)), int(match.group(3) or 0)


def _refuse(what: str) -> GitRefused:
    return GitRefused(f"refused: {what}")


def _check_oid(value: object) -> str:
    if not isinstance(value, str) or _OID_RE.fullmatch(value) is None:
        raise _refuse("not a full 40-hex object id")
    return value


def _check_code_ref(value: object) -> str:
    """A ref chosen by code: HEAD or a full `refs/...` name in a conservative charset."""
    if not isinstance(value, str) or len(value) > 255:
        raise _refuse("not a ref chosen by code")
    if value == "HEAD":
        return value
    parts = value.split("/")
    if len(parts) < 2 or parts[0] != "refs":
        raise _refuse("not a ref chosen by code")
    for part in parts[1:]:
        if (
            _REF_COMPONENT_RE.fullmatch(part) is None
            or ".." in part
            or part.endswith(".")
            or part.endswith(".lock")
        ):
            raise _refuse("not a ref chosen by code")
    return value


def _check_rev(value: object) -> str:
    """A revision argument: a full object ID or a ref chosen by code (04 POL-22)."""
    if isinstance(value, str) and value.startswith("-"):
        raise _refuse("revision begins with '-'")
    if isinstance(value, str) and _OID_RE.fullmatch(value):
        return value
    return _check_code_ref(value)


def _check_resolvable(value: object) -> str:
    """The resolve operation's input: a revision, or a POL-11-checked value, optionally `~N`."""
    if not isinstance(value, str) or not value:
        raise _refuse("empty revision")
    if value.startswith("-"):
        raise _refuse("revision begins with '-'")
    base, ancestry = value, None
    match = _ANCESTRY_RE.fullmatch(value)
    if match is not None:
        base, ancestry = match.group("base"), int(match.group("n"))
        if ancestry > _MAX_ANCESTRY:
            raise _refuse("ancestry depth above 50")
    if ".." in base:
        raise _refuse("revision ranges are not revisions")
    if _OID_RE.fullmatch(base) or _CHECKED_NAME_RE.fullmatch(base):
        return value
    _check_code_ref(base)
    return value


def _check_path(value: object) -> str:
    """A repository-relative path: no leading '-', no control characters, no '.' or '..'."""
    if not isinstance(value, str) or not value:
        raise _refuse("empty path")
    if value.startswith("-"):
        raise _refuse("path begins with '-'")
    if value.startswith("/"):
        raise _refuse("absolute repository path")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
        raise _refuse("control character in path")
    if any(part in ("", ".", "..") for part in value.split("/")):
        raise _refuse("empty, '.' or '..' path component")
    return value


def _check_dir_arg(value: object) -> Path:
    """A host directory chosen by code: absolute, no control characters."""
    if not isinstance(value, Path):
        raise _refuse("directory argument is not a Path")
    text = str(value)
    if not value.is_absolute() or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text):
        raise _refuse("directory argument is not a clean absolute path")
    return value


def _check_identity(value: object) -> str:
    if not isinstance(value, str) or _IDENTITY_RE.fullmatch(value) is None:
        raise _refuse("commit identity outside the allowed characters")
    return value


def _is_within(child: Path, parent: Path) -> bool:
    return child == parent or parent in child.parents


def _decode(raw: bytes) -> str:
    return os.fsdecode(raw)


# --------------------------------------------------------------------------- process runner


class _Capture(threading.Thread):
    """Reads one pipe up to a bound. On overflow it kills the process group (stdout) or keeps
    draining and discards the rest (stderr), so the child never blocks on a full pipe."""

    def __init__(
        self, stream: io.BufferedReader, limit: int, on_overflow: Callable[[], None] | None
    ) -> None:
        super().__init__(daemon=True)
        self._stream = stream
        self._limit = limit
        self._on_overflow = on_overflow
        self.data = bytearray()
        self.overflow = False

    def run(self) -> None:
        try:
            while True:
                chunk = self._stream.read1(65536)
                if not chunk:
                    return
                room = self._limit - len(self.data)
                if len(chunk) > room:
                    self.data += chunk[: max(room, 0)]
                    if not self.overflow:
                        self.overflow = True
                        if self._on_overflow is not None:
                            self._on_overflow()
                            return
                else:
                    self.data += chunk
        except (OSError, ValueError):
            return


class _Feeder(threading.Thread):
    def __init__(self, stream: io.BufferedWriter, data: bytes) -> None:
        super().__init__(daemon=True)
        self._stream = stream
        self._data = data

    def run(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            self._stream.write(self._data)
        with contextlib.suppress(OSError, ValueError):
            self._stream.close()


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    """Kill the call's process group (git and any helper it started). Only while the leader is
    not yet reaped, so the group ID cannot belong to another process."""
    if proc.returncode is None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)


_NO_WORK_TREE = object()

# The one place a process starts. Tests wrap it to record or mutate a call at the process
# boundary (14 §2 L163 mutation check); production code never replaces it.
_popen = subprocess.Popen


class HostGit:
    """The hardened host-git runner. One instance per data directory is enough.

    `state_dir` is a directory SENTINEL owns (for example `.sentinel/hostgit/`). The runner keeps
    three empty, owner-only directories in it: `home/` (the HOME of every git process),
    `cwd/` (the working directory of every git process) and `empty/` (the work tree of every
    call that does not read a worktree), plus `tmp/` for temporary index files.
    """

    def __init__(
        self,
        state_dir: Path,
        *,
        git_path: str | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
    ) -> None:
        state_dir = _check_dir_arg(state_dir)
        if not 0 < timeout_s <= MAX_TIMEOUT_S:
            raise ValueError("timeout_s out of range")
        if max_output_bytes <= 0:
            raise ValueError("max_output_bytes must be positive")
        self._timeout_s = float(timeout_s)
        self._max_output = int(max_output_bytes)
        self._state_dir = state_dir
        self._home = self._private_empty_dir(state_dir / "home")
        self._cwd = self._private_empty_dir(state_dir / "cwd")
        self._empty_work_tree = self._private_empty_dir(state_dir / "empty")
        self._tmp_root = self._private_dir(state_dir / "tmp")
        self._git = self._resolve_git(git_path)
        self.version = self._check_version()

    # ------------------------------------------------------------------ setup

    @staticmethod
    def _private_dir(path: Path) -> Path:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = os.lstat(path)
        if not stat.S_ISDIR(info.st_mode):
            raise HostGitError("runner directory is not a plain directory")
        if info.st_uid != os.getuid():
            raise HostGitError("runner directory is not owned by this user")
        os.chmod(path, 0o700)
        return path

    def _private_empty_dir(self, path: Path) -> Path:
        self._private_dir(path)
        if any(os.scandir(path)):
            raise HostGitError("runner directory is not empty")
        return path

    @staticmethod
    def _resolve_git(git_path: str | None) -> str:
        if git_path is None:
            found = shutil.which("git", path=FIXED_PATH)
            if found is None:
                raise GitVersionError("git not found on the fixed PATH")
            git_path = found
        if not os.path.isabs(git_path) or not os.access(git_path, os.X_OK):
            raise GitVersionError("git is not an absolute, executable path")
        return git_path

    def _check_version(self) -> tuple[int, int, int]:
        argv = [self._git, *HARDENING_ARGS, "--version"]
        result = self._execute("version", argv, self._base_env(), None, None)
        if result.returncode != 0:
            raise GitVersionError("git --version failed")
        version = parse_git_version(result.stdout.decode("ascii", "replace"))
        if version[:2] < MIN_GIT_VERSION:
            raise GitVersionError("git older than 2.32 is refused (POL-22)")
        return version

    @property
    def git_path(self) -> str:
        return self._git

    # ------------------------------------------------------------------ core

    def _base_env(self) -> dict[str, str]:
        """The whole environment of a git process (P2-06b-1 item 6)."""
        return {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "HOME": str(self._home),
            "PATH": FIXED_PATH,
            "LC_ALL": "C",
            "GIT_TERMINAL_PROMPT": "0",
        }

    def _remote_side(self, program: Literal["receive-pack", "upload-pack"]) -> str:
        """The command git runs for the other repository of a `file` transfer.

        Git strips `-c` settings from the environment of the other repository's process, so
        that process would read hooks, fsmonitor and fsck settings from its own repository.
        The command is a constant: this runner's git path, the hardening, the program name.
        """
        return shlex.join([self._git, *HARDENING_ARGS, program])

    def _run(
        self,
        op: str,
        args: Sequence[str],
        *,
        git_dir: Path,
        work_tree: Path | object | None = None,
        index_file: Path | None = None,
        stdin: bytes | None = None,
        protocol: Protocol | None = None,
        config: Sequence[str] = (),
        ok_codes: tuple[int, ...] = (0,),
        max_output: int | None = None,
        git_dir_in_work_tree: bool = False,
        literal_pathspecs: bool = True,
        extra_env: Mapping[str, str] | None = None,
        pass_fds: tuple[int, ...] = (),
    ) -> _Result:
        git_dir = _check_dir_arg(git_dir)
        argv: list[str] = [self._git, *HARDENING_ARGS]
        if not literal_pathspecs:
            argv.append("--no-literal-pathspecs")  # only check-ignore, which rejects the magic
        if protocol is not None:
            if protocol not in _PROTOCOLS:
                raise _refuse("protocol not allowed")
            argv += ["-c", f"protocol.{protocol}.allow=always"]
            if protocol == "https":
                argv += [
                    "-c",
                    "credential.helper=",
                    "-c",
                    "http.followRedirects=false",
                    "-c",
                    "http.sslVerify=true",
                    "-c",
                    "http.proxy=",
                ]
        for item in config:
            argv += ["-c", item]
        argv.append(f"--git-dir={git_dir}")
        if work_tree is not _NO_WORK_TREE:
            if work_tree is None:
                tree = self._empty_work_tree
                if any(os.scandir(tree)):
                    raise HostGitError("the runner's empty work tree is not empty")
            else:
                tree = _check_dir_arg(work_tree)
                real_tree = Path(os.path.realpath(tree))
                inside = [self._cwd, self._empty_work_tree]
                if not git_dir_in_work_tree:
                    inside.append(git_dir)
                if any(_is_within(Path(os.path.realpath(d)), real_tree) for d in inside):
                    raise _refuse("the git dir or a runner directory lies inside the work tree")
            argv.append(f"--work-tree={tree}")
        argv += list(args)
        env = self._base_env()
        if index_file is not None:
            env["GIT_INDEX_FILE"] = str(_check_dir_arg(index_file))
        if extra_env:
            env.update(extra_env)
        if pass_fds:
            result = self._execute(op, argv, env, stdin, max_output, pass_fds=pass_fds)
        else:
            result = self._execute(op, argv, env, stdin, max_output)
        if result.returncode not in ok_codes:
            raise GitCommandFailed(op, result.returncode, result.stderr)
        return result

    def _execute(
        self,
        op: str,
        argv: list[str],
        env: dict[str, str],
        stdin: bytes | None,
        max_output: int | None,
        *,
        pass_fds: tuple[int, ...] = (),
    ) -> _Result:
        limit = self._max_output if max_output is None else min(max_output, self._max_output)
        if any(os.scandir(self._cwd)):
            raise GitNotStarted("the runner's working directory is not empty")
        # The kill path's handle on this process (P4-10a; K15). Imported here: this module stays
        # importable without the kill switch package, which imports far more.
        from sentinel.killswitch.children import current_host_scope, host_processes

        scope = current_host_scope()
        refusal = scope.refusal()
        if refusal is not None:
            raise GitNotStarted(f"git {op} not started: {refusal}")
        registry = host_processes()
        try:
            proc = _popen(
                argv,
                stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                cwd=self._cwd,
                close_fds=True,
                pass_fds=pass_fds,
                start_new_session=True,
                shell=False,
            )
        except OSError:
            raise GitNotStarted(f"git {op} could not be started") from None
        try:
            key = registry.register(proc, f"host git {op}", scope)
        except Exception:
            # Stopped between the check and the start (or not killable as a group): killed at
            # once by the registry. It did start, so its effect is unknown (D12).
            _kill_group(proc)
            proc.wait()
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    with contextlib.suppress(OSError):
                        stream.close()
            raise GitKilled(f"git {op} was stopped by the kill switch") from None
        try:
            out = _Capture(proc.stdout, limit, lambda: _kill_group(proc))
            err = _Capture(proc.stderr, MAX_STDERR_BYTES, None)
            threads: list[threading.Thread] = [out, err]
            if stdin is not None:
                threads.append(_Feeder(proc.stdin, stdin))
            for thread in threads:
                thread.start()
            try:
                returncode = proc.wait(timeout=self._timeout_s)
            except subprocess.TimeoutExpired:
                _kill_group(proc)
                proc.wait()
                raise GitTimeout(f"git {op} timed out") from None
            finally:
                for thread in threads:
                    thread.join(timeout=5)
        finally:
            registry.unregister(key)
        if scope.killed and returncode != 0:
            raise GitKilled(f"git {op} was stopped by the kill switch")
        if out.overflow:
            raise GitOutputLimit(f"git {op} output above its bound")
        if out.is_alive() or err.is_alive():
            raise GitTimeout(f"git {op} left its output open")
        return _Result(returncode, bytes(out.data), bytes(err.data))

    # ------------------------------------------------------------------ helpers

    @contextlib.contextmanager
    def temporary_index(self) -> Iterator[Path]:
        """An index file path in a fresh owner-only directory, removed afterwards."""
        with tempfile.TemporaryDirectory(dir=self._tmp_root, prefix="index-") as tmp:
            yield Path(tmp) / "index"

    def _local_repo(self, value: Path) -> Path:
        path = _check_dir_arg(value)
        if not path.is_dir():
            raise GitNotFound("local repository not found")
        return path

    def _new_repo_dir(self, value: Path) -> Path:
        path = _check_dir_arg(value)
        if path.exists() and (not path.is_dir() or path.is_symlink() or any(os.scandir(path))):
            raise _refuse("target exists and is not an empty directory")
        return path

    # ------------------------------------------------------------------ moving objects

    def clone_bare(self, source: Path, dest: Path) -> None:
        """`clone --bare --no-local --no-hardlinks` from a SENTINEL repository (`file` only).

        `--no-local` makes git transfer objects through the pack protocol, so
        `transfer.fsckObjects` checks every object (L171).
        """
        src = self._local_repo(source)
        dst = self._new_repo_dir(dest)
        self._run(
            "clone",
            [
                "clone",
                "--bare",
                "--no-local",
                "--no-hardlinks",
                "--template=",
                "--quiet",
                f"--upload-pack={self._remote_side('upload-pack')}",
                "--end-of-options",
                str(src),
                str(dst),
            ],
            git_dir=dst,
            work_tree=_NO_WORK_TREE,
            protocol="file",
        )

    def clone_bare_github(self, url: str, dest: Path) -> None:
        """`clone --bare --single-branch` of a public github.com repository over `https`, for
        the operator's own `sentinel setup` (decision L287). The URL is the credential-free
        github.com form the push accepts and nothing else; no credential helper, no prompt, no
        redirect, no proxy and no submodule (the `https` hardening of `_run`), and every object
        is checked on the way in (`transfer.fsckObjects`). The runtime agent never calls this:
        its sources stay local and `file` only (L125)."""
        if not isinstance(url, str) or _GITHUB_HTTPS_RE.fullmatch(url) is None:
            raise _refuse("an https clone needs a credential-free github.com URL")
        dst = self._new_repo_dir(dest)
        self._run(
            "clone",
            [
                "clone",
                "--bare",
                "--single-branch",
                "--no-tags",
                "--no-hardlinks",
                "--template=",
                "--quiet",
                "--end-of-options",
                url,
                str(dst),
            ],
            git_dir=dst,
            work_tree=_NO_WORK_TREE,
            protocol="https",
        )

    def fetch_mirror(self, git_dir: Path, source: Path) -> None:
        """Bring a mirror up to date with its SENTINEL source: branches and tags, pruned."""
        src = self._local_repo(source)
        self._run(
            "fetch",
            [
                "fetch",
                "--quiet",
                "--prune",
                "--no-tags",
                "--no-recurse-submodules",
                "--no-write-fetch-head",
                f"--upload-pack={self._remote_side('upload-pack')}",
                "--end-of-options",
                str(src),
                "+refs/heads/*:refs/heads/*",
                "+refs/tags/*:refs/tags/*",
            ],
            git_dir=git_dir,
            protocol="file",
        )

    def fetch_commit(self, git_dir: Path, source: Path, oid: str, dst_ref: str) -> None:
        """Fetch one commit by ID from a SENTINEL repository into `dst_ref` (never forced)."""
        src = self._local_repo(source)
        refspec = f"{_check_oid(oid)}:{_check_code_ref(dst_ref)}"
        self._run(
            "fetch",
            [
                "fetch",
                "--quiet",
                "--no-tags",
                "--no-recurse-submodules",
                "--no-write-fetch-head",
                f"--upload-pack={self._remote_side('upload-pack')}",
                "--end-of-options",
                str(src),
                refspec,
            ],
            git_dir=git_dir,
            protocol="file",
        )

    def push(
        self,
        git_dir: Path,
        remote: Path | str,
        oid: str,
        dst_ref: str,
        *,
        protocol: Protocol,
    ) -> None:
        """Push one commit to `dst_ref` (never forced). `file`: a SENTINEL repository path;
        `https`: a github.com repository URL without credentials (REG T-10)."""
        self._push(git_dir, remote, oid, dst_ref, protocol=protocol)

    def _push(
        self,
        git_dir: Path,
        remote: Path | str,
        oid: str,
        dst_ref: str,
        *,
        protocol: Protocol,
        extra_env: Mapping[str, str] | None = None,
        pass_fds: tuple[int, ...] = (),
    ) -> None:
        if protocol == "file":
            if not isinstance(remote, Path):
                raise _refuse("a file push needs a local repository path")
            target = str(self._local_repo(remote))
            remote_side = [f"--receive-pack={self._remote_side('receive-pack')}"]
        elif protocol == "https":
            if not isinstance(remote, str) or _GITHUB_HTTPS_RE.fullmatch(remote) is None:
                raise _refuse("an https push needs a credential-free github.com URL")
            target = remote
            remote_side = []
        else:
            raise _refuse("protocol not allowed")
        if not _check_code_ref(dst_ref).startswith("refs/heads/"):
            raise _refuse("push target must be a branch ref")
        refspec = f"{_check_oid(oid)}:{dst_ref}"
        self._run(
            "push",
            [
                "push",
                "--quiet",
                "--no-verify",
                "--no-signed",
                "--no-recurse-submodules",
                *remote_side,
                "--end-of-options",
                target,
                refspec,
            ],
            git_dir=git_dir,
            protocol=protocol,
            extra_env=extra_env,
            pass_fds=pass_fds,
        )

    def push_with_askpass(
        self,
        git_dir: Path,
        remote: str,
        oid: str,
        dst_ref: str,
        *,
        secret: str,
        helper: Path,
    ) -> None:
        """`push(..., protocol="https")` with a token for the GitHub push only (REG T-10).

        `helper` is the absolute, executable GIT_ASKPASS program (it holds no secret). The secret
        is handed over through an inherited in-memory descriptor, closed again afterwards."""
        if not isinstance(secret, str) or not secret:
            raise _refuse("no token for the push")
        helper = _check_dir_arg(helper)
        if not helper.is_absolute() or not helper.is_file() or not os.access(helper, os.X_OK):
            raise _refuse("the askpass helper is missing or not executable")
        info = helper.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o002:
            raise _refuse("the askpass helper is not owned by us or is world-writable")
        self._refuse_redirecting_config(git_dir)
        try:
            fd = os.memfd_create("sentinel-askpass")
        except (AttributeError, OSError):
            raise GitNotStarted("an in-memory descriptor is not available") from None
        try:
            os.write(fd, secret.encode("utf-8"))
            # The secret is per call: these two arguments exist only for this one process, and
            # no other operation can supply them.
            self._push(
                git_dir,
                remote,
                oid,
                dst_ref,
                protocol="https",
                extra_env={"GIT_ASKPASS": str(helper), "SENTINEL_ASKPASS_FD": str(fd)},
                pass_fds=(fd,),
            )
        finally:
            os.close(fd)

    @staticmethod
    def _refuse_redirecting_config(git_dir: Path) -> None:
        """The push clone's own config must not redirect or re-route the push (T-10): any
        `url.*`, `http.*` or `credential.*` section is refused before the token is handed over."""
        try:
            text = (_check_dir_arg(git_dir) / "config").read_text(
                encoding="utf-8", errors="replace"
            )
        except OSError:
            return
        for line in text.splitlines():
            head = line.strip().lower()
            if head.startswith(("[url", "[http", "[credential", "[include")):
                raise _refuse("the clone's configuration redirects or re-routes the push")

    # ------------------------------------------------------------------ creating repositories

    def init_bare(self, git_dir: Path) -> None:
        """`init --bare` with no templates (no sample hooks, no description)."""
        target = self._new_repo_dir(git_dir)
        self._run(
            "init",
            ["init", "--bare", "--template=", "--quiet"],
            git_dir=target,
            work_tree=_NO_WORK_TREE,
        )

    def init_run_git_dir(self, git_dir: Path, alternate_objects: Path) -> None:
        """The run's git directory: a bare repository that borrows the mirror's objects
        read-only through `objects/info/alternates` (L125). Git never writes to an alternate."""
        objects = _check_dir_arg(alternate_objects)
        if not objects.is_dir():
            raise GitNotFound("alternate object directory not found")
        self.init_bare(git_dir)
        info = git_dir / "objects" / "info"
        info.mkdir(mode=0o755, parents=True, exist_ok=True)
        fd = os.open(
            info / "alternates",
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o644,
        )
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(f"{objects}\n")

    # ------------------------------------------------------------------ reading

    def _peel(self, git_dir: Path, rev: str, kind: Literal["commit", "tree"]) -> str:
        value = _check_resolvable(rev)
        result = self._run(
            f"rev-parse {kind}",
            ["rev-parse", "--verify", "--quiet", "--end-of-options", f"{value}^{{{kind}}}"],
            git_dir=git_dir,
            ok_codes=(0, 1),
        )
        oid = result.stdout.decode("ascii", "replace").strip()
        if result.returncode != 0 or _OID_RE.fullmatch(oid) is None:
            raise GitNotFound(f"revision does not resolve to a {kind}")
        return oid

    def resolve_commit(self, git_dir: Path, rev: str) -> str:
        """Peel a revision to a full commit ID. The one operation that accepts a POL-11-checked
        model or triage value (04 §4.4); the caller checks the grammar first."""
        return self._peel(git_dir, rev, "commit")

    def resolve_tree(self, git_dir: Path, rev: str) -> str:
        """Peel a revision to a full tree ID (same inputs as `resolve_commit`)."""
        return self._peel(git_dir, rev, "tree")

    def ls_tree(
        self, git_dir: Path, tree: str, paths: Sequence[str] = (), *, recursive: bool = True
    ) -> list[TreeEntry]:
        """`ls-tree -z --full-tree [-r]` of a tree-ish, optionally limited to literal paths."""
        args = ["ls-tree", "-z", "--full-tree"]
        if recursive:
            args.append("-r")
        args += ["--end-of-options", _check_rev(tree), *(_check_path(p) for p in paths)]
        result = self._run("ls-tree", args, git_dir=git_dir)
        entries: list[TreeEntry] = []
        for record in result.stdout.split(b"\0"):
            if not record:
                continue
            meta, _, raw_path = record.partition(b"\t")
            mode, kind, oid = meta.decode("ascii").split(" ")
            entries.append(TreeEntry(mode, kind, oid, _decode(raw_path)))
        return entries

    def cat_file_batch(
        self, git_dir: Path, oids: Sequence[str], *, max_output: int | None = None
    ) -> list[GitObject]:
        """`cat-file --batch` for full object IDs only (no revision syntax on stdin)."""
        checked = [_check_oid(oid) for oid in oids]
        if not checked:
            return []
        result = self._run(
            "cat-file",
            ["cat-file", "--batch"],
            git_dir=git_dir,
            stdin="".join(f"{oid}\n" for oid in checked).encode("ascii"),
            max_output=max_output,
        )
        data = result.stdout
        objects: list[GitObject] = []
        pos = 0
        for oid in checked:
            end = data.find(b"\n", pos)
            if end < 0:
                raise HostGitError("git cat-file output ended early")
            header = data[pos:end].decode("ascii", "replace").split(" ")
            if len(header) != 3 or header[0] != oid:
                raise GitNotFound("object not found")
            size = int(header[2])
            start = end + 1
            objects.append(GitObject(oid, header[1], data[start : start + size]))
            pos = start + size + 1
        return objects

    def read_file_at_tree(self, git_dir: Path, tree: str, path: str) -> bytes:
        """Content of a regular file at a tree ID (L182). Symlinks, submodules and directories
        are refused (L123)."""
        wanted = _check_path(path)
        listed = self.ls_tree(git_dir, tree, [wanted], recursive=False)
        entries = [e for e in listed if e.path == wanted]
        if not entries:
            raise GitNotFound("path not in tree")
        entry = entries[0]
        if entry.type != "blob" or int(entry.mode, 8) not in _ALLOWED_INDEX_MODES:
            raise _refuse("not a regular file")
        return self.cat_file_batch(git_dir, [entry.oid])[0].data

    def is_ancestor(self, git_dir: Path, ancestor: str, descendant: str) -> bool:
        """`merge-base --is-ancestor`."""
        result = self._run(
            "merge-base",
            [
                "merge-base",
                "--is-ancestor",
                "--end-of-options",
                _check_rev(ancestor),
                _check_rev(descendant),
            ],
            git_dir=git_dir,
            ok_codes=(0, 1),
        )
        return result.returncode == 0

    def log(
        self,
        git_dir: Path,
        rev: str,
        *,
        max_count: int,
        paths: Sequence[str] = (),
        patch: bool = False,
    ) -> bytes:
        """`log` in the fixed `medium` format with full commit IDs, newest first."""
        if not 1 <= max_count <= MAX_LOG_COUNT:
            raise _refuse("max_count out of range")
        args = [
            "log",
            "--no-color",
            "--no-decorate",
            "--no-mailmap",
            "--no-notes",
            "--no-show-signature",
            "--no-abbrev-commit",
            "--format=medium",
            "--date=iso-strict",
            *DIFF_SAFETY_ARGS,
            f"--max-count={max_count}",
        ]
        if patch:
            args.append("--patch")
        args += ["--end-of-options", _check_rev(rev), "--", *(_check_path(p) for p in paths)]
        return self._run("log", args, git_dir=git_dir).stdout

    def diff_tree_names(self, git_dir: Path, old: str, new: str | None = None) -> list[DiffEntry]:
        """`diff-tree -r -M -C --name-status` between two tree-ishes, or of one commit
        against its parent (`--root` for a root commit)."""
        args = [
            "diff-tree",
            "-r",
            "-z",
            "--no-commit-id",
            "--name-status",
            "-M",
            "-C",
            *DIFF_SAFETY_ARGS,
        ]
        if new is None:
            args += ["--root", "--end-of-options", _check_rev(old)]
        else:
            args += ["--end-of-options", _check_rev(old), _check_rev(new)]
        fields = self._run("diff-tree", args, git_dir=git_dir).stdout.split(b"\0")
        entries: list[DiffEntry] = []
        i = 0
        while i < len(fields) and fields[i]:
            status = fields[i].decode("ascii")
            if status[:1] in ("R", "C"):
                entries.append(DiffEntry(status, _decode(fields[i + 2]), _decode(fields[i + 1])))
                i += 3
            else:
                entries.append(DiffEntry(status, _decode(fields[i + 1])))
                i += 2
        return entries

    def diff_tree_patch(
        self, git_dir: Path, old: str, new: str, paths: Sequence[str] = ()
    ) -> bytes:
        """`diff-tree -r -p` text between two tree-ishes, optionally limited to literal paths."""
        args = [
            "diff-tree",
            "-r",
            "-p",
            "--no-color",
            *DIFF_SAFETY_ARGS,
            "--end-of-options",
            _check_rev(old),
            _check_rev(new),
            "--",
            *(_check_path(p) for p in paths),
        ]
        return self._run("diff-tree", args, git_dir=git_dir).stdout

    def show_path(self, git_dir: Path, commit: str, path: str) -> bytes:
        """The patch one commit made to one path (`show --format= --patch -- <path>`)."""
        args = [
            "show",
            "--no-color",
            "--no-mailmap",
            "--no-notes",
            "--no-show-signature",
            "--format=",
            "--patch",
            *DIFF_SAFETY_ARGS,
            "--end-of-options",
            _check_rev(commit),
            "--",
            _check_path(path),
        ]
        return self._run("show", args, git_dir=git_dir).stdout

    def hash_object(self, git_dir: Path, data: bytes, *, write: bool) -> str:
        """`hash-object --no-filters --stdin` for a blob (git's default type); `write` stores it
        in `git_dir`."""
        args = ["hash-object"]
        if write:
            args.append("-w")
        args += ["--no-filters", "--stdin"]
        oid = self._run("hash-object", args, git_dir=git_dir, stdin=bytes(data)).stdout
        return _check_oid(oid.decode("ascii", "replace").strip())

    # ------------------------------------------------------------------ index and commits

    def read_tree(self, git_dir: Path, index_file: Path, tree: str) -> None:
        """Load a tree into a temporary index (no work-tree update)."""
        self._run(
            "read-tree",
            ["read-tree", "--end-of-options", _check_rev(tree)],
            git_dir=git_dir,
            index_file=index_file,
        )

    def update_index_cacheinfo(
        self, git_dir: Path, index_file: Path, entries: Sequence[IndexEntry]
    ) -> None:
        """Set index entries by mode, blob ID and path, as `update-index --cacheinfo` does,
        through `--index-info -z` on stdin so that no path appears in the argv at all."""
        lines = []
        for entry in entries:
            if entry.mode not in _ALLOWED_INDEX_MODES:
                raise _refuse("index mode other than a regular file")
            lines.append(f"{entry.mode:o} {_check_oid(entry.oid)}\t{_check_path(entry.path)}\0")
        if not lines:
            return
        self._run(
            "update-index",
            ["update-index", "-z", "--index-info"],
            git_dir=git_dir,
            index_file=index_file,
            stdin=os.fsencode("".join(lines)),
        )

    def write_tree(self, git_dir: Path, index_file: Path) -> str:
        """`write-tree` of a temporary index; returns the tree ID."""
        out = self._run("write-tree", ["write-tree"], git_dir=git_dir, index_file=index_file)
        return _check_oid(out.stdout.decode("ascii", "replace").strip())

    def commit_tree(
        self,
        git_dir: Path,
        tree: str,
        parents: Sequence[str],
        message: bytes,
        *,
        name: str,
        email: str,
    ) -> str:
        """`commit-tree` with a code-made message on stdin and a code-chosen identity."""
        args = ["commit-tree", "--no-gpg-sign"]
        args += [f"-p{_check_oid(parent)}" for parent in parents]
        args += ["--end-of-options", _check_oid(tree)]
        out = self._run(
            "commit-tree",
            args,
            git_dir=git_dir,
            stdin=bytes(message),
            config=(f"user.name={_check_identity(name)}", f"user.email={_check_identity(email)}"),
        )
        return _check_oid(out.stdout.decode("ascii", "replace").strip())

    def status(
        self, git_dir: Path, work_tree: Path, *, index_file: Path | None = None
    ) -> list[StatusEntry]:
        """`status --porcelain=v1 -z` of the run's worktree, untracked and ignored files
        included. The one operation whose work tree is the run's worktree."""
        result = self._run(
            "status",
            [
                "status",
                "--porcelain=v1",
                "-z",
                "--untracked-files=all",
                "--ignored=traditional",
                "--no-renames",
            ],
            git_dir=git_dir,
            work_tree=_check_dir_arg(work_tree),
            index_file=index_file,
        )
        entries: list[StatusEntry] = []
        for record in result.stdout.split(b"\0"):
            if record:
                entries.append(StatusEntry(record[:2].decode("ascii"), _decode(record[3:])))
        return entries

    # ------------------------------------------------------------------ project checks

    def _project_query(
        self,
        op: str,
        root: Path,
        args: Sequence[str],
        ok_codes: tuple[int, ...],
        *,
        literal_pathspecs: bool = True,
    ) -> _Result | None:
        """One read-only query on the operator's own checkout (git dir `root/.git`, work tree
        `root`): the one place a git dir inside the work tree is allowed (lead request after
        R1b-06). Same hardening, environment, HOME and timeout as every other call. Returns
        None when `root/.git` is not a plain directory (a `.git` file is never followed)."""
        root = _check_dir_arg(root)
        dot_git = root / ".git"
        if dot_git.is_symlink() or not dot_git.is_dir():
            return None
        return self._run(
            op,
            args,
            git_dir=dot_git,
            work_tree=root,
            ok_codes=ok_codes,
            git_dir_in_work_tree=True,
            literal_pathspecs=literal_pathspecs,
        )

    def is_work_tree(self, root: Path) -> bool:
        """True when `root` is the work tree of the repository in `root/.git`."""
        result = self._project_query("rev-parse", root, ["rev-parse", "--show-toplevel"], (0, 128))
        if result is None or result.returncode != 0:
            return False
        # The runner's cwd lies outside the work tree, so `--is-inside-work-tree` would say
        # "false"; `--show-toplevel` names the configured work tree when the git dir is usable.
        top = result.stdout.decode("utf-8", "replace").strip()
        return bool(top) and os.path.realpath(top) == os.path.realpath(root)

    def is_tracked(self, root: Path, relpath: str) -> bool:
        """True when the index of `root/.git` lists `relpath` (`ls-files --error-unmatch`;
        exit 1 means not tracked, which includes a missing path)."""
        path = _check_path(relpath)
        result = self._project_query(
            "ls-files",
            root,
            ["ls-files", "--error-unmatch", "--cached", "--", path],
            (0, 1),
        )
        return result is not None and result.returncode == 0

    def is_ignored(self, root: Path, relpath: str) -> bool:
        """True when the ignore rules of `root` ignore `relpath` (`check-ignore -q`; exit 0
        ignored, exit 1 not ignored)."""
        path = _check_path(relpath)
        result = self._project_query(
            "check-ignore",
            root,
            ["check-ignore", "-q", "--", str(Path(root) / path)],
            (0, 1),
            # `check-ignore` refuses the `literal` pathspec magic; it takes paths, not globs,
            # and `path` has been checked and is made absolute under `root`.
            literal_pathspecs=False,
        )
        return result is not None and result.returncode == 0
