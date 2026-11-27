# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The two seams of brief A's shared section that P2-05a codes against (P2-05a).

(a) The Docker CLI runner and (b) the worktree manager are P2-05b's (`dockercli.DockerCli`,
`worktree.WorktreeManager`). This module states, as structural types, exactly what the Sandbox
class needs from them, so the unit tests can inject fakes by constructor argument only (05 §2
"test-only fault hooks"; never configuration or the environment). `CliRunner` adapts P2-05b's
runner to the bounded-call form used here: every failure of a bounded call becomes a result
that is not `ok`, which every caller treats as fail-closed (not ready, unknown, refused).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import IO, Any, Protocol

from sentinel.domain.run import CancellationToken
from sentinel.domain.sandbox import (
    PrepareFromRevisionRequest,
    PrepareFromTreeRequest,
    WorktreeHandle,
)
from sentinel.sandbox.sandbox_errors import LaunchRefused

__all__ = [
    "AttachedProcess",
    "CliRunner",
    "DockerCallResult",
    "DockerRunner",
    "WorktreeManager",
]


@dataclass(frozen=True)
class DockerCallResult:
    """A bounded Docker CLI call: exit code and bounded output. `returncode` is None when the
    call did not complete (timeout, no CLI); the runner has killed the CLI process then."""

    returncode: int | None
    stdout: bytes
    stderr: bytes
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return not self.timed_out and self.returncode == 0


class AttachedProcess(Protocol):
    """A started Docker CLI process (`docker start --attach`), read incrementally."""

    @property
    def stdout(self) -> IO[bytes]: ...

    @property
    def stderr(self) -> IO[bytes]: ...

    def poll(self) -> int | None: ...

    def wait(self, timeout: float | None = None) -> int | None:
        """The exit code, or None while the process still runs after `timeout`."""
        ...

    def kill(self) -> None: ...


class DockerRunner(Protocol):
    """Shared section (a): the binary's absolute path resolved once, an argument list and never
    a shell, a timeout on every call, and the L129 environment allowlist only. `args` never
    includes the binary itself."""

    def call(self, args: Sequence[str], *, timeout: float) -> DockerCallResult: ...

    def start(self, args: Sequence[str], *, timeout_s: float) -> AttachedProcess:
        """`timeout_s` is the CLI process's backstop deadline, not the command's timeout."""
        ...


class WorktreeManager(Protocol):
    """Shared section (b): takes no permit; reached only through the Sandbox class, after the
    preamble (14 L187, L189 N8)."""

    def prepare_from_revision(
        self, request: PrepareFromRevisionRequest, *, cancel: CancellationToken
    ) -> WorktreeHandle: ...

    def prepare_from_tree(
        self, request: PrepareFromTreeRequest, *, cancel: CancellationToken
    ) -> WorktreeHandle: ...

    def release(self, handle: WorktreeHandle, *, failed: bool = False) -> object: ...


class CliRunner:
    """Adapts P2-05b's `DockerCli` (or None when no Docker CLI exists on the host) to
    `DockerRunner`. A bounded call that raises (timeout, refused arguments, no CLI) becomes a
    result that is not `ok`; the error's class name is kept as its stderr, never its argv."""

    def __init__(self, cli: Any | None) -> None:
        self._cli = cli

    @property
    def docker_socket(self) -> str | None:
        """The Unix socket that the CLI's `DOCKER_HOST` names, if any: never a mount source
        (P2-12b R1a-06)."""
        environment = getattr(self._cli, "environment", None) or {}
        host = environment.get("DOCKER_HOST", "")
        return host.removeprefix("unix://") if host.startswith("unix://") else None

    def call(self, args: Sequence[str], *, timeout: float) -> DockerCallResult:
        if self._cli is None:
            return DockerCallResult(None, b"", b"DockerNotFound")
        try:
            result = self._cli.call(list(args), timeout_s=timeout)
        except Exception as exc:  # every failure is fail-closed for the callers
            name = type(exc).__name__
            return DockerCallResult(None, b"", name.encode(), timed_out="Timeout" in name)
        return DockerCallResult(result.returncode, result.stdout, result.stderr)

    def start(self, args: Sequence[str], *, timeout_s: float) -> AttachedProcess:
        if self._cli is None:
            raise LaunchRefused("the Docker CLI was not found")
        try:
            return self._cli.start(list(args), timeout_s=timeout_s)
        except Exception as exc:
            raise LaunchRefused(
                "the Docker CLI could not be started", detail=type(exc).__name__
            ) from None
