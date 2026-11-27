# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The Docker CLI runner: every Docker call of the sandbox goes through it (P2-05b).

Sources: brief A, P2-05 shared section (a) and P2-05b item 6; 03 §1 item 6; 04 §6 "Never handed
on"; 14 §2 L129, L187, L193.

Rules this module keeps:

* The binary is found once, by absolute path: first in a fixed list of system directories, then
  in the absolute entries of the allowlisted PATH. A relative or non-executable path is refused.
* Arguments are a list of strings, never a shell (`shell=False`). The first argument is a Docker
  subcommand, so no caller can pass a global option such as `--host` or `--config`: the CLI's
  configuration comes only from the allowlisted environment.
* The process environment is exactly the L129 allowlist (`DOCKER_ENV_ALLOWLIST`), each name
  copied when present. Nothing else of SENTINEL's environment reaches the CLI: no `.env` name,
  no proxy variable, no token. Container variables are the launcher's (P2-05a), each set with an
  explicit value.
* Every call has a timeout. The CLI runs in its own process group, and on timeout the whole
  group is killed, so a hung daemon cannot hang the caller (the kill thread included).
* Two forms: `call`, a bounded call that returns the exit code and bounded output; and `start`,
  a started process for an attached run, whose output the caller reads incrementally. A started
  process carries a backstop deadline that kills the CLI's process group; supervision of the
  container itself (kill by label) stays with the caller.
* Errors name what failed, never the argv or the environment.

Only modules inside `sentinel/sandbox/` import this module (14 L187; the import walk checks it).
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import IO

__all__ = [
    "DEFAULT_MAX_OUTPUT_BYTES",
    "DOCKER_ENV_ALLOWLIST",
    "DOCKER_SEARCH_DIRS",
    "DockerCli",
    "DockerCliError",
    "DockerNotFound",
    "DockerProcess",
    "DockerRefused",
    "DockerResult",
    "DockerTimeout",
]

#: The whole environment of the Docker CLI process, each name copied when present (14 L129).
DOCKER_ENV_ALLOWLIST: tuple[str, ...] = (
    "PATH",
    "HOME",
    "DOCKER_HOST",
    "DOCKER_CONTEXT",
    "DOCKER_CONFIG",
    "DOCKER_CERT_PATH",
    "DOCKER_TLS_VERIFY",
)
#: Searched first, in this order, before the allowlisted PATH.
DOCKER_SEARCH_DIRS: tuple[str, ...] = ("/usr/bin", "/usr/local/bin", "/bin")
#: Bound per stream of a bounded call. Larger output keeps its head and tail.
DEFAULT_MAX_OUTPUT_BYTES = 1024 * 1024
MAX_TIMEOUT_S = 3600.0
#: How long to wait for a killed CLI and for its pipes to close.
_KILL_GRACE_S = 5.0
_SUBCOMMAND_RE = re.compile(r"[a-z][a-z0-9-]{0,31}")
_OMITTED = b"\n[sentinel: %d bytes omitted]\n"

# The one place a process starts. Tests wrap it to record a call at the process boundary;
# production code never replaces it.
_popen = subprocess.Popen


class DockerCliError(Exception):
    """Base error of the runner. The message never holds the argv or the environment."""


class DockerNotFound(DockerCliError):
    """No usable Docker CLI binary."""


class DockerRefused(DockerCliError):
    """An argument was refused before any process started."""


class DockerTimeout(DockerCliError):
    """The call ran past its timeout; the CLI's process group was killed."""


@dataclass(frozen=True)
class DockerResult:
    """What a bounded call returns: facts, for the caller to decide on.

    `stdout` and `stderr` hold the whole stream when it fits the bound. Otherwise they hold its
    head and tail around a marker line, the `*_truncated` flag is set and `*_total` gives the
    real size; a caller that parses output checks the flag first.
    """

    argv: tuple[str, ...]
    returncode: int
    stdout: bytes
    stderr: bytes
    stdout_total: int
    stderr_total: int
    stdout_truncated: bool
    stderr_truncated: bool
    duration_s: float


class _Capture(threading.Thread):
    """Drains one pipe completely, keeping at most `limit` bytes of head and `limit` of tail."""

    def __init__(self, stream: IO[bytes], limit: int) -> None:
        super().__init__(daemon=True)
        self._stream = stream
        self._limit = limit
        self.head = bytearray()
        self.tail = bytearray()
        self.total = 0

    def run(self) -> None:
        try:
            while True:
                chunk = self._stream.read1(65536)  # type: ignore[attr-defined]
                if not chunk:
                    return
                self.total += len(chunk)
                room = self._limit - len(self.head)
                if room > 0:
                    self.head += chunk[:room]
                    chunk = chunk[room:]
                if chunk:
                    self.tail += chunk
                    if len(self.tail) > self._limit:
                        del self.tail[: len(self.tail) - self._limit]
        except (OSError, ValueError):
            return

    def value(self) -> tuple[bytes, int, bool]:
        kept = len(self.head) + len(self.tail)
        if kept == self.total:
            return bytes(self.head) + bytes(self.tail), self.total, False
        omitted = self.total - kept
        return bytes(self.head) + _OMITTED % omitted + bytes(self.tail), self.total, True


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    """SIGKILL the CLI's process group, only while its leader is not yet reaped (so the group
    ID cannot belong to another process)."""
    if proc.poll() is None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)


def _check_timeout(timeout_s: float) -> float:
    if isinstance(timeout_s, bool) or not 0 < float(timeout_s) <= MAX_TIMEOUT_S:
        raise DockerRefused("timeout out of range")
    return float(timeout_s)


class DockerProcess:
    """A started Docker CLI process for an attached run (shared section (a), second form).

    `stdout` and `stderr` are the CLI's pipes; the caller reads them incrementally into its own
    bounded buffers. At the backstop deadline the CLI's process group is killed, so a hung CLI
    or daemon cannot outlive the call; the container is supervised separately, by label. Use it
    as a context manager, or call `close()`, so the process never outlives its owner.
    """

    def __init__(self, proc: subprocess.Popen[bytes], argv: tuple[str, ...], timeout_s: float):
        self._proc = proc
        self.argv = argv
        self._deadline_hit = threading.Event()
        self._timer = threading.Timer(timeout_s, self._on_deadline)
        self._timer.daemon = True
        self._timer.start()

    @property
    def stdout(self) -> IO[bytes]:
        assert self._proc.stdout is not None
        return self._proc.stdout

    @property
    def stderr(self) -> IO[bytes]:
        assert self._proc.stderr is not None
        return self._proc.stderr

    @property
    def pid(self) -> int:
        return self._proc.pid

    @property
    def deadline_hit(self) -> bool:
        """True when the backstop deadline killed the CLI."""
        return self._deadline_hit.is_set()

    def poll(self) -> int | None:
        return self._proc.poll()

    def wait(self, timeout: float | None = None) -> int | None:
        """The exit code, or None if the CLI is still running after `timeout` seconds."""
        try:
            code = self._proc.wait(timeout)
        except subprocess.TimeoutExpired:
            return None
        self._timer.cancel()
        return code

    def kill(self) -> None:
        """Kill the CLI's process group. Idempotent; never touches a container."""
        _kill_group(self._proc)

    def _on_deadline(self) -> None:
        if self._proc.poll() is None:
            self._deadline_hit.set()
            self.kill()

    def close(self) -> None:
        """Kill the CLI if it still runs, reap it within a bound and close its pipes."""
        self._timer.cancel()
        self.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            self._proc.wait(_KILL_GRACE_S)
        for stream in (self._proc.stdout, self._proc.stderr):
            if stream is not None:
                with contextlib.suppress(OSError):
                    stream.close()

    def __enter__(self) -> DockerProcess:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


class DockerCli:
    """The Docker CLI runner. One instance is enough per process; it holds no daemon state.

    `docker_path` and `environ` exist for tests and for `doctor`'s explicit choice; by default
    the binary is searched as described in the module docstring and the allowlisted names are
    copied from the process environment.
    """

    def __init__(
        self,
        *,
        docker_path: str | None = None,
        environ: Mapping[str, str] | None = None,
        max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
    ) -> None:
        source = os.environ if environ is None else environ
        self._env: dict[str, str] = {
            name: source[name] for name in DOCKER_ENV_ALLOWLIST if name in source
        }
        if isinstance(max_output_bytes, bool) or max_output_bytes <= 0:
            raise ValueError("max_output_bytes must be positive")
        self._max_output = int(max_output_bytes)
        self._path = self._resolve(docker_path, self._env.get("PATH", ""))

    @staticmethod
    def _resolve(docker_path: str | None, path_value: str) -> str:
        if docker_path is not None:
            if not (
                os.path.isabs(docker_path)
                and os.path.isfile(docker_path)
                and os.access(docker_path, os.X_OK)
            ):
                raise DockerNotFound("the Docker CLI path is not an absolute, executable file")
            return docker_path
        dirs = list(DOCKER_SEARCH_DIRS)
        dirs += [d for d in path_value.split(os.pathsep) if d and os.path.isabs(d)]
        found = shutil.which("docker", path=os.pathsep.join(dirs))
        if found is None or not os.path.isabs(found):
            raise DockerNotFound("the Docker CLI was not found")
        return found

    @property
    def path(self) -> str:
        """The absolute path of the Docker CLI binary, resolved once."""
        return self._path

    @property
    def environment(self) -> dict[str, str]:
        """A copy of the exact environment every Docker CLI process receives."""
        return dict(self._env)

    def _argv(self, args: Sequence[str]) -> list[str]:
        if isinstance(args, (str, bytes)) or not args:
            raise DockerRefused("arguments are a non-empty list of strings")
        checked: list[str] = []
        for arg in args:
            if not isinstance(arg, str) or "\x00" in arg:
                raise DockerRefused("arguments are strings without NUL")
            checked.append(arg)
        if _SUBCOMMAND_RE.fullmatch(checked[0]) is None:
            raise DockerRefused("the first argument must be a Docker subcommand")
        return [self._path, *checked]

    def _spawn(self, argv: list[str]) -> subprocess.Popen[bytes]:
        try:
            return _popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=dict(self._env),
                cwd="/",
                close_fds=True,
                start_new_session=True,
                shell=False,
            )
        except OSError:
            raise DockerNotFound("the Docker CLI could not be started") from None

    def call(
        self,
        args: Sequence[str],
        *,
        timeout_s: float,
        max_output_bytes: int | None = None,
    ) -> DockerResult:
        """Run one bounded Docker CLI call and return its exit code and bounded output.

        Raises `DockerTimeout` after killing the CLI's process group when the call runs past
        `timeout_s`, or leaves its output open past the grace period.
        """
        timeout = _check_timeout(timeout_s)
        limit = self._max_output if max_output_bytes is None else int(max_output_bytes)
        if limit <= 0:
            raise DockerRefused("max_output_bytes must be positive")
        argv = self._argv(args)
        started = time.monotonic()
        proc = self._spawn(argv)
        assert proc.stdout is not None and proc.stderr is not None
        out = _Capture(proc.stdout, limit)
        err = _Capture(proc.stderr, limit)
        out.start()
        err.start()
        try:
            returncode = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(_KILL_GRACE_S)
            raise DockerTimeout(f"docker {argv[1]} timed out") from None
        finally:
            out.join(_KILL_GRACE_S)
            err.join(_KILL_GRACE_S)
            for stream in (proc.stdout, proc.stderr):
                with contextlib.suppress(OSError):
                    stream.close()
        if out.is_alive() or err.is_alive():
            raise DockerTimeout(f"docker {argv[1]} left its output open")
        stdout, stdout_total, stdout_cut = out.value()
        stderr, stderr_total, stderr_cut = err.value()
        return DockerResult(
            argv=tuple(argv),
            returncode=returncode,
            stdout=stdout,
            stderr=stderr,
            stdout_total=stdout_total,
            stderr_total=stderr_total,
            stdout_truncated=stdout_cut,
            stderr_truncated=stderr_cut,
            duration_s=time.monotonic() - started,
        )

    def start(self, args: Sequence[str], *, timeout_s: float) -> DockerProcess:
        """Start a Docker CLI process for an attached run; the caller reads its output.

        `timeout_s` is the backstop deadline of the CLI process, not the command's timeout:
        the caller supervises the container and kills it by label well before that.
        """
        timeout = _check_timeout(timeout_s)
        argv = self._argv(args)
        return DockerProcess(self._spawn(argv), tuple(argv), timeout)
