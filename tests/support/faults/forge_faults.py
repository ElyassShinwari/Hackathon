# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Test-only fault wrappers (16 L-I41; P4-05 item 6). SCRIPTED FAULT INJECTION: a result that
uses these is a unit or integration test result, never a measurement (L-J9).

Seam rule: a wrapper implements a P2-02 interface around the real implementation and is built
only in tests. It can delay or raise; it never skips a check or returns a decision. Nothing under
`src/sentinel` imports this package (`tests/unit/test_fault_seams.py`).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from sentinel.domain.actions import CodeAction


@dataclass(frozen=True)
class Before:
    """Raise before the inner forge runs: no effect happened."""

    error: BaseException


@dataclass(frozen=True)
class After:
    """Run the inner forge (the effect happens), then raise: the answer was lost, so the outcome
    is unknown to the caller ("a timeout after the request was sent")."""

    error: BaseException


@dataclass(frozen=True)
class Slow:
    """Call `hook()` before the inner forge runs (for example, to fire a kill)."""

    hook: Callable[[], None]


Step = Before | After | Slow | None  # None: pass through


class ForgeFaults:
    """A `Forge` that plays `plan[action]` (one step per call, in order) and then passes every
    later call through. `calls` and `permits` record every call."""

    def __init__(self, inner: Any, plan: dict[CodeAction, Sequence[Step]]) -> None:
        self._inner = inner
        self._plan = {action: list(steps) for action, steps in plan.items()}
        self.calls: list[str] = []
        self.permits: list[Any] = []

    def _play(self, action: CodeAction, method: str, request: Any, permit: Any, cancel: Any):
        self.calls.append(action.value)
        self.permits.append(permit)
        steps = self._plan.get(action, [])
        step = steps.pop(0) if steps else None
        if isinstance(step, Before):
            raise step.error
        if isinstance(step, Slow):
            step.hook()
        result = getattr(self._inner, method)(request, permit=permit, cancel=cancel)
        if isinstance(step, After):
            raise step.error
        return result

    def commit(self, request, *, permit, cancel):
        return self._play(CodeAction.COMMIT, "commit", request, permit, cancel)

    def push_branch(self, request, *, permit, cancel):
        return self._play(CodeAction.PUSH_BRANCH, "push_branch", request, permit, cancel)

    def open_pr(self, request, *, permit, cancel):
        return self._play(CodeAction.OPEN_PR, "open_pr", request, permit, cancel)

    def find_pr(self, request, *, permit, cancel):
        return self._play(CodeAction.FIND_PR, "find_pr", request, permit, cancel)

    def delete_branch(self, request, *, permit, cancel):
        return self._inner.delete_branch(request, permit=permit, cancel=cancel)

    def close_pr(self, request, *, permit, cancel):
        return self._inner.close_pr(request, permit=permit, cancel=cancel)
