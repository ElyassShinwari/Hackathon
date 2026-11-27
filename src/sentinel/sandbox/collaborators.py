# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The two seams of brief A's shared section that P2-05a codes against (P2-05a).

(a) The Docker CLI runner and (b) the worktree manager are P2-05b's. This module states, as
structural types, exactly what the Sandbox class needs from them, so the unit tests can inject
fakes by constructor argument only (05 §2 "test-only fault hooks"; never configuration or the
environment). In production the Sandbox class builds P2-05b's real runner and manager itself.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import IO, Protocol

from sentinel.domain.run import CancellationToken
from sentinel.domain.sandbox import (
    PrepareFromRevisionRequest,
    PrepareFromTreeRequest,
    WorktreeHandle,
)

__all__ = ["AttachedProcess", "DockerCallResult", "DockerRunner", "WorktreeManager"]


@dataclass(frozen=True)
class DockerCallResult:
    """A bounded Docker CLI call: exit code and bounded output. `returncode` is None when the
    call hit its timeout (the runner has killed the CLI process then)."""

    returncode: int | None
    stdout: bytes
    stderr: bytes
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return not self.timed_out and self.returncode == 0


class AttachedProcess(Protocol):
    """A started Docker CLI process (`docker start --attach`), read incrementally."""

    stdout: IO[bytes]
    stderr: IO[bytes]

    def poll(self) -> int | None: ...

    def wait(self, timeout: float | None = None) -> int: ...

    def kill(self) -> None: ...


class DockerRunner(Protocol):
    """Shared section (a): the binary's absolute path resolved once, an argument list and never
    a shell, a timeout on every bounded call, and the L129 environment allowlist only. `args`
    never includes the binary itself."""

    def call(self, args: Sequence[str], *, timeout: float) -> DockerCallResult: ...

    def start(self, args: Sequence[str]) -> AttachedProcess: ...


class WorktreeManager(Protocol):
    """Shared section (b): takes no permit; reached only through the Sandbox class, after the
    preamble (14 L187, L189 N8)."""

    def prepare_from_revision(
        self, request: PrepareFromRevisionRequest, cancel: CancellationToken
    ) -> WorktreeHandle: ...

    def prepare_from_tree(
        self, request: PrepareFromTreeRequest, cancel: CancellationToken
    ) -> WorktreeHandle: ...

    def release(self, handle: WorktreeHandle) -> None: ...
