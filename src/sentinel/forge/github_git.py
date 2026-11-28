# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The https push with a token, through `GIT_ASKPASS` and an inherited descriptor (P3-04a).

Sources: 03 §9; 04 POL-22, §6; REG T-05, T-10; 15 L-H19; P3 brief H, P3-04a "Push".

This is the extension of `sentinel.hostgit` that L-H19 asks for, written here because P3-04a may
not edit `hostgit.py`. It is a thin subclass: every git call still runs through the hardened
`HostGit._run` (fixed configuration, cleared environment, `--end-of-options`, process-group
kill, timeout, bounded output) and the push itself is `HostGit.push(..., protocol="https")`.
What it adds is exactly three things, and the lead may fold them into `hostgit.py` later:

* the environment of the one push process gains `GIT_ASKPASS=<our helper>` and
  `SENTINEL_ASKPASS_FD=<number>`. Neither holds a secret;
* the token sits in an anonymous in-memory file (`memfd`, no path, close-on-exec) whose descriptor
  is passed to that one process (`pass_fds`). The helper `askpass.sh` reads it through
  `/proc/self/fd/<n>`. The token is never in argv, a URL, a git config file or the environment;
* two `-c` settings on https calls: an empty `credential.helper` and no automatic redirects.

Instances are not thread-safe for concurrent pushes; a lock serialises them.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import SecretStr

from sentinel import hostgit
from sentinel.hostgit import (
    GitOutputLimit,
    GitTimeout,
    HostGit,
    HostGitError,
    _Capture,
    _Feeder,
    _kill_group,
    _Result,
)

# The runner's own `subprocess` module object: this class starts no process itself; the one
# process start stays `hostgit._popen`, called exactly as `HostGit._execute` calls it.
_sp = hostgit.subprocess
ASKPASS_HELPER = Path(__file__).with_name("askpass.sh")
_HTTPS_CONFIG: tuple[str, ...] = ("credential.helper=", "http.followRedirects=false")


class AskpassHostGit(HostGit):
    """A `HostGit` whose https push can authenticate. Everything else is unchanged."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._askpass_fd: int | None = None
        self._lock = threading.Lock()
        super().__init__(*args, **kwargs)

    def push_with_token(
        self, git_dir: Path, remote_url: str, oid: str, dst_ref: str, *, token: SecretStr
    ) -> None:
        """Push one commit to `dst_ref` of a credential-free github.com URL, never forced."""
        secret = token.get_secret_value()
        if not secret:
            raise HostGitError("no token for the push")
        if not ASKPASS_HELPER.is_file() or not os.access(ASKPASS_HELPER, os.X_OK):
            raise HostGitError("the askpass helper is missing or not executable")
        with self._lock:
            try:
                fd = os.memfd_create("sentinel-askpass")
            except (AttributeError, OSError):
                raise HostGitError("an in-memory descriptor is not available") from None
            try:
                os.write(fd, secret.encode("utf-8"))
                self._askpass_fd = fd
                self.push(git_dir, remote_url, oid, dst_ref, protocol="https")
            finally:
                self._askpass_fd = None
                os.close(fd)

    # ------------------------------------------------------------------ hardened-runner hooks

    def _base_env(self) -> dict[str, str]:
        env = super()._base_env()
        if self._askpass_fd is not None:
            env["GIT_ASKPASS"] = str(ASKPASS_HELPER)
            env["SENTINEL_ASKPASS_FD"] = str(self._askpass_fd)
        return env

    def _run(self, op: str, args: Sequence[str], **kwargs: Any) -> _Result:
        if kwargs.get("protocol") == "https":
            kwargs["config"] = (*kwargs.get("config", ()), *_HTTPS_CONFIG)
        return super()._run(op, args, **kwargs)

    def _execute(
        self,
        op: str,
        argv: list[str],
        env: dict[str, str],
        stdin: bytes | None,
        max_output: int | None,
    ) -> _Result:
        """`HostGit._execute` plus `pass_fds` for the one descriptor. Kept identical otherwise."""
        pass_fds = () if self._askpass_fd is None else (self._askpass_fd,)
        if not pass_fds:
            return super()._execute(op, argv, env, stdin, max_output)
        limit = self._max_output if max_output is None else min(max_output, self._max_output)
        if any(os.scandir(self._cwd)):
            raise HostGitError("the runner's working directory is not empty")
        try:
            proc = hostgit._popen(
                argv,
                stdin=_sp.PIPE if stdin is not None else _sp.DEVNULL,
                stdout=_sp.PIPE,
                stderr=_sp.PIPE,
                env=env,
                cwd=self._cwd,
                close_fds=True,
                pass_fds=pass_fds,
                start_new_session=True,
                shell=False,
            )
        except OSError:
            raise HostGitError(f"git {op} could not be started") from None
        out = _Capture(proc.stdout, limit, lambda: _kill_group(proc))
        err = _Capture(proc.stderr, hostgit.MAX_STDERR_BYTES, None)
        threads: list[threading.Thread] = [out, err]
        if stdin is not None:
            threads.append(_Feeder(proc.stdin, stdin))
        for thread in threads:
            thread.start()
        try:
            returncode = proc.wait(timeout=self._timeout_s)
        except _sp.TimeoutExpired:
            _kill_group(proc)
            proc.wait()
            raise GitTimeout(f"git {op} timed out") from None
        finally:
            for thread in threads:
                thread.join(timeout=5)
        if out.overflow:
            raise GitOutputLimit(f"git {op} output above its bound")
        if out.is_alive() or err.is_alive():
            raise GitTimeout(f"git {op} left its output open")
        return _Result(returncode, bytes(out.data), bytes(err.data))


class TokenPusher:
    """What the GitHub forge calls to push: binds an `AskpassHostGit` to the one token."""

    def __init__(self, git: AskpassHostGit, token: SecretStr | None) -> None:
        self._git = git
        self._token = token

    def push_https(self, git_dir: Path, remote_url: str, oid: str, dst_ref: str) -> None:
        if self._token is None:
            raise HostGitError("no token for the push")
        self._git.push_with_token(git_dir, remote_url, oid, dst_ref, token=self._token)
