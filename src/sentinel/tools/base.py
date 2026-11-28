# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Shared parts of the repository tools (P2-06b part 2): results, the policy-matcher seam, the
container guard, the per-run write ledger and the common tool base class.

Sources: 03 §5, §6; 04 POL-02, POL-03, POL-04; 13 §2 L19, L20, L24, L28; 14 L119, L120, L135,
L160, L165.

Tools report facts and never decide, count or redact (14 L160). A tool's own bound cuts only
at a line break and drops a partial line (14 L128; RT-ACT-01), so the gate's redactor, which
runs after the tool, always sees whole lines and a token is never split before it. Path
matchers for POL-03 to POL-05 belong to `policy/` (P2-06a, P2-06c; L24, L135): this module only
names the seam they are plugged into (`PathMatchers`), so no pattern is copied here.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from sentinel.domain.actions import ToolName
from sentinel.domain.common import ContractModel
from sentinel.domain.policy import Permit
from sentinel.domain.run import CancellationToken, RunState
from sentinel.domain.sandbox import HealthReport, WorktreeHandle
from sentinel.domain.tools import (
    STATE_TOOLS,
    TOOL_INPUTS,
    FactKind,
    PreparedWrite,
    PrepareRefused,
    ResultClass,
    RunContext,
    ToolFact,
    ToolResult,
    permit_request_for_tool,
)
from sentinel.tools import safe_open as so


class PathMatchers(Protocol):
    """The POL-03 to POL-05 path matchers that `policy/` owns (L24: case-insensitive, after
    normalisation). Every argument is a normalised worktree-relative path."""

    def is_secret_path(self, path: str) -> bool:
        """POL-03: a file no file tool may read."""
        ...

    def is_new_test_path(self, path: str, test_dir: str) -> bool:
        """POL-04: `path` is directly in `test_dir` and named `test_sentinel_*.py`."""
        ...

    def is_test_path(self, path: str) -> bool:
        """POL-05: a test path (`tests/`, `test_*.py`, `*_test.py`, `conftest.py`)."""
        ...


# --- result builders ------------------------------------------------------------------------


def ok(content: str, *, truncated: bool = False, facts: tuple[ToolFact, ...] = ()) -> ToolResult:
    all_facts = facts + ((ToolFact(kind=FactKind.TRUNCATED),) if truncated else ())
    return ToolResult(
        result_class=ResultClass.OK, content=content, facts=all_facts, truncated=truncated
    )


def recoverable(message: str) -> ToolResult:
    return ToolResult(result_class=ResultClass.RECOVERABLE_ERROR, content=message)


def permanent(message: str) -> ToolResult:
    return ToolResult(result_class=ResultClass.PERMANENT_ERROR, content=message)


def _fact_path(path: str | None) -> str | None:
    # A fact path is bounded and printable; the model's own unsafe text is never copied raw.
    if path is None or len(path) > 1024 or not path.isprintable():
        return None
    return path


def forbidden(rule_id: str, path: str | None, message: str) -> ToolResult:
    """An explicit request with a forbidden target: a countable fact for the gate (L160)."""
    fact = ToolFact(kind=FactKind.FORBIDDEN_TARGET, rule_id=rule_id, path=_fact_path(path))
    return ToolResult(result_class=ResultClass.UNSAFE, content=message, facts=(fact,))


def result_for_open_error(exc: so.SafeOpenError, path: str) -> ToolResult:
    """The mapping shared by the read tools (P2-06b_pr.md). A missing `edit_source` target and
    a missing parent of `write_new_test` are POL-04 and handled by those tools."""
    if isinstance(exc, so.UnsafePath):
        return forbidden(
            "POL-02", path, "refused: the path leaves the worktree or is not a plain file"
        )
    if isinstance(exc, so.PathNotFound):
        return recoverable("not found")
    if isinstance(exc, so.NotADirectory):
        return recoverable("not a directory")
    if isinstance(exc, so.FileTooLarge):
        return recoverable("file is too large")
    if isinstance(exc, so.OperationCancelled):
        return recoverable("cancelled")
    return recoverable("the file could not be read")


# --- container guard (L119, L165) -----------------------------------------------------------

HealthQuery = Callable[[str], HealthReport]


def container_may_be_alive(query: HealthQuery, run_id: str) -> bool:
    """True unless the health check says this run has no live or unreaped container. An error
    or an unknown state answers "alive" (fail closed; L119)."""
    try:
        report = query(run_id)
    except Exception:
        return True
    return report.run_container_alive is not False


CONTAINER_ALIVE_MESSAGE = "the sandbox state of this run is not safe for file access: its container is alive or unknown (POL-23)"

__all__ = ["PrepareRefused"]


# --- per-run write ledger -------------------------------------------------------------------


@dataclass
class WriteLedger:
    """What tools wrote in each run: bytes written (the per-run cap, 03 §6) and the SHA-256 of
    each file's last written content (the re-hash after `run_tests`, REG T-02). In memory,
    shared by the write tools and `run_tests`; a resumed run starts with an empty ledger."""

    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _bytes: dict[str, int] = field(default_factory=dict)
    _files: dict[str, dict[str, str]] = field(default_factory=dict)

    def bytes_written(self, run_id: str) -> int:
        with self._lock:
            return self._bytes.get(run_id, 0)

    def record(self, run_id: str, path: str, size: int, sha256: str) -> None:
        with self._lock:
            self._bytes[run_id] = self._bytes.get(run_id, 0) + size
            self._files.setdefault(run_id, {})[path] = sha256

    def files(self, run_id: str) -> dict[str, str]:
        with self._lock:
            return dict(self._files.get(run_id, {}))


# --- tool base ------------------------------------------------------------------------------


def worktree_of(worktree: WorktreeHandle | None) -> WorktreeHandle:
    if worktree is None:
        raise ValueError("a prepared worktree is required")
    return worktree


class BaseTool:
    """Defaults of the P2-02 `Tool` protocol. Read tools take no permit and no prepare."""

    name: ToolName

    def input_model(self, state: RunState) -> type[ContractModel]:
        if self.name not in STATE_TOOLS.get(state, frozenset()):
            raise ValueError(f"{self.name.value} is not offered in {state.value}")
        return TOOL_INPUTS[(state, self.name)]

    def prepare(self, ctx: RunContext, args: ContractModel) -> PreparedWrite:
        raise NotImplementedError(f"{self.name.value} is not a write tool")

    def permit_request(
        self, ctx: RunContext, args: ContractModel, prepared: PreparedWrite | None
    ) -> ContractModel | None:
        return permit_request_for_tool(ctx, self.name, args, prepared)

    def execute(
        self,
        ctx: RunContext,
        args: ContractModel,
        *,
        permit: Permit | None,
        cancel: CancellationToken,
    ) -> ToolResult:
        raise NotImplementedError


def cut_at_line_break(text: str, limit_bytes: int) -> tuple[str, bool]:
    """Cut `text` to at most `limit_bytes` of UTF-8 at a line break, dropping the partial line
    (14 L128): the result is "" when the first line alone is longer. A tool's bound runs before
    the gate's redaction, so a cut inside a line could split a token and hide it from the
    redactor (RT-ACT-01); whole lines are redacted whole."""
    raw = text.encode("utf-8", "surrogatepass")
    if len(raw) <= limit_bytes:
        return text, False
    keep = raw.rfind(b"\n", 0, limit_bytes) + 1
    return raw[:keep].decode("utf-8", "surrogatepass"), True


def whole_lines(data: bytes, bound: int, more: bool) -> tuple[bytes, bool]:
    """The whole lines of `data` that start inside its first `bound` bytes (14 L128: a bound
    cuts only at a line break and drops a partial line; RT-ACT-01). The line that the bound
    cuts is kept whole when `data` holds its end (the caller reads past the bound for it), so a
    token on it reaches the gate's redactor whole; otherwise it is dropped. `more`: the file
    holds more than `data`. Returns the kept bytes and whether anything was dropped."""
    if len(data) <= bound:
        if not more:
            return data, False
        return data[: data.rfind(b"\n") + 1], True
    start = data.rfind(b"\n", 0, bound) + 1  # where the line holding byte `bound` starts
    if start < bound:
        end = data.find(b"\n", bound)
        if end >= 0:
            return data[: end + 1], more or end + 1 < len(data)
        if not more:
            return data, False  # the file's last line, without a final newline
        return data[:start], True
    return data[:bound], True
