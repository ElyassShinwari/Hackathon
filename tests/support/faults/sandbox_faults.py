# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Test-only fault wrappers at the Sandbox and Workspace interfaces (16 L-I41; P4-05 item 6).
SCRIPTED FAULT INJECTION: results using these are test results, never measurements (L-J9).
A wrapper can raise or alter what the inner object returns; it never skips a check."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sentinel.domain.sandbox import HealthReport


class SandboxFaults:
    """Wraps a `Sandbox`. `health` replaces the health report (a lost daemon, a missing image);
    `run_error` raises from `run` (a start failure); `run_result` edits a real result (garbage,
    non-UTF-8 or huge output, a timeout flag); `prepare_error` raises from the prepare calls."""

    def __init__(
        self,
        inner: Any,
        *,
        health: Callable[[HealthReport], HealthReport] | HealthReport | None = None,
        health_error: BaseException | None = None,
        run_error: BaseException | None = None,
        run_result: Callable[[Any], Any] | None = None,
        prepare_error: BaseException | None = None,
    ) -> None:
        self._inner = inner
        self._health = health
        self._health_error = health_error
        self._run_error = run_error
        self._run_result = run_result
        self._prepare_error = prepare_error
        self.calls: list[str] = []

    def health_check(self, run_id: str | None = None):
        self.calls.append("health_check")
        if self._health_error is not None:
            raise self._health_error
        report = self._inner.health_check(run_id)
        if isinstance(self._health, HealthReport):
            return self._health
        return self._health(report) if self._health is not None else report

    def prepare_from_revision(self, request, *, permit, cancel):
        self.calls.append("prepare_from_revision")
        if self._prepare_error is not None:
            raise self._prepare_error
        return self._inner.prepare_from_revision(request, permit=permit, cancel=cancel)

    def prepare_from_tree(self, request, *, permit, cancel):
        self.calls.append("prepare_from_tree")
        if self._prepare_error is not None:
            raise self._prepare_error
        return self._inner.prepare_from_tree(request, permit=permit, cancel=cancel)

    def run(self, request, *, permit, cancel):
        self.calls.append("run")
        if self._run_error is not None:
            raise self._run_error
        result = self._inner.run(request, permit=permit, cancel=cancel)
        return self._run_result(result) if self._run_result is not None else result

    def release(self, request, *, permit, cancel):
        return self._inner.release(request, permit=permit, cancel=cancel)

    def kill_by_label(self, scope, run_id=None):
        return self._inner.kill_by_label(scope, run_id)

    def reap_startup(self):
        return self._inner.reap_startup()


class WorkspaceFaults:
    """Wraps a `Workspace`: `diff()` raises (matrix row 14 family)."""

    def __init__(self, inner: Any, *, diff_error: BaseException | None = None) -> None:
        self._inner = inner
        self._diff_error = diff_error
        self.calls: list[str] = []

    def diff(self, ctx, named_paths, *, cancel):
        self.calls.append("diff")
        if self._diff_error is not None:
            raise self._diff_error
        return self._inner.diff(ctx, named_paths, cancel=cancel)

    def read_file_at_tree(self, ctx, tree_id, path, *, cancel):
        return self._inner.read_file_at_tree(ctx, tree_id, path, cancel=cancel)
