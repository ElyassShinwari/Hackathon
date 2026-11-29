# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Shared helpers for the CLI tests (P2-10): temporary project roots and fakes of the seams.

Every project here is a temporary git repository that carries the checkout's own `.gitignore`
and `sentinel.toml`. No test touches the real `.env`, the real data directory or the real
state directories; the `XDG_*` directories point into the temporary tree.
"""

from __future__ import annotations

import secrets
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from sentinel import cli
from sentinel.config import Settings, load_settings
from sentinel.domain.events import EventDraft, WriteResult, WriteStatus
from sentinel.domain.run import (
    BudgetStop,
    BudgetStopCause,
    DaySpend,
    KillChannel,
    KillScope,
    KillSwitchRecord,
    StateConflict,
)
from sentinel.domain.sandbox import HealthReport, LabelKillReport
from sentinel.domain.seams import StopReport

REPO_ROOT = Path(__file__).resolve().parents[2]
ULID = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"
NOW = datetime(2026, 11, 27, 19, 30, tzinfo=UTC)


def git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


def make_project(tmp_path: Path, *, gitignore: bool = True, repo: bool = True) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    shutil.copy(REPO_ROOT / "sentinel.toml", root / "sentinel.toml")
    if gitignore:
        shutil.copy(REPO_ROOT / ".gitignore", root / ".gitignore")
    if repo:
        assert git(root, "init", "-q").returncode == 0
    return root


def environ_for(tmp_path: Path) -> dict[str, str]:
    return {
        "HOME": str(tmp_path / "home"),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
    }


def write_env(root: Path, text: str, mode: int = 0o600) -> Path:
    path = root / ".env"
    path.write_text(text)
    path.chmod(mode)
    return path


def placeholder() -> str:
    """A runtime-generated value for tests; never a credential-shaped literal."""
    return "placeholder-" + secrets.token_hex(12)


def load(root: Path, tmp_path: Path) -> Settings:
    return load_settings(root, environ=environ_for(tmp_path))


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A temporary project root; `cli` loads settings from it, and no seam is faked yet."""
    root = make_project(tmp_path)
    # `cli` installs process-wide exception hooks at entry; restore them after each test.
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    monkeypatch.setattr(cli, "load_settings", lambda: load(root, tmp_path))
    # P4-INT D: the runner start (lock + reconciler) is faked ok by default; its own tests
    # (`test_runner_start.py`) drive the real one with a fake reaper.
    monkeypatch.setattr(cli, "_OVERRIDES", {cli.RUNNER_START_SEAM: FakeRunnerStart()})
    return root


def fake(monkeypatch: pytest.MonkeyPatch, name: str, obj: Any) -> None:
    """Install a fake seam for this test only. `setitem` restores the entry at teardown, also in
    a test that does not use the `project` fixture (which swaps the whole dict). A plain
    assignment there left the fake in the real `cli._OVERRIDES` for every later test of the
    process (found by the re-check of P5-06f, 2026-11-29)."""
    monkeypatch.setitem(cli._OVERRIDES, name, obj)


def make_missing(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """Make a seam resolve as "not built", whatever is on disk."""
    monkeypatch.delitem(cli._OVERRIDES, name, raising=False)
    target = "sentinel.nonexistent_module_for_tests:attr"
    if name in cli._CLI_SEAMS:
        monkeypatch.setitem(cli._CLI_SEAMS, name, target)
    else:
        monkeypatch.setitem(cli.SEAM_PATHS, name, target)


# --- fakes --------------------------------------------------------------------------------------


@dataclass
class FakeState:
    kill: KillSwitchRecord | None = None
    budget: BudgetStop | None = None
    spend: Decimal = Decimal("0")
    raise_on_read: bool = False
    calls: list[str] = field(default_factory=list)

    def read_kill_switch(self) -> KillSwitchRecord | None:
        if self.raise_on_read:
            raise OSError("unreadable")
        return self.kill

    def read_budget_stop(self) -> BudgetStop | None:
        if self.raise_on_read:
            raise OSError("unreadable")
        return self.budget

    def rearm_kill(self, expected_engaged_at: datetime, rearmed_at: datetime) -> KillSwitchRecord:
        self.calls.append("rearm_kill")
        if self.kill is None or self.kill.engaged_at != expected_engaged_at:
            raise StateConflict()
        self.kill = self.kill.model_copy(
            update={"engaged": False, "rearmed_at": rearmed_at, "rearmed_by": KillChannel.CLI}
        )
        return self.kill

    def clear_budget_stop(self, expected_engaged_at: datetime, cleared_at: datetime) -> BudgetStop:
        self.calls.append("clear_budget_stop")
        if self.budget is None or self.budget.engaged_at != expected_engaged_at:
            raise StateConflict()
        self.budget = self.budget.model_copy(
            update={"engaged": False, "cleared_at": cleared_at, "cleared_by": KillChannel.CLI}
        )
        return self.budget

    def read_day_spend(self, utc_day: date) -> DaySpend:
        return DaySpend(utc_day=utc_day, usd=self.spend)


def engaged_kill(reason: str = "operator stop") -> KillSwitchRecord:
    return KillSwitchRecord(
        scope=KillScope.GLOBAL,
        engaged=True,
        reason=reason,
        actor="operator",
        channel=KillChannel.CLI,
        engaged_at=NOW,
    )


def engaged_budget() -> BudgetStop:
    return BudgetStop(engaged=True, cause=BudgetStopCause.LIFETIME_CAP, engaged_at=NOW)


class FakeSink:
    def __init__(self, persisted: bool = True) -> None:
        self.drafts: list[EventDraft] = []
        self.persisted = persisted

    def write(self, draft: EventDraft) -> WriteResult:
        self.drafts.append(draft)
        if self.persisted:
            return WriteResult(status=WriteStatus.PERSISTED, seq=len(self.drafts), hash="a" * 64)
        return WriteResult(status=WriteStatus.FAILED, error_class="disk_full")


class FakeSandbox:
    def __init__(self, report: HealthReport) -> None:
        self.report = report
        self.checks = 0

    def health_check(self, run_id: str | None = None) -> HealthReport:
        self.checks += 1
        return self.report


def ready_sandbox() -> FakeSandbox:
    return FakeSandbox(HealthReport(level="docker", ready=True, image_id="sha256:fake"))


def not_ready_sandbox(reason: str = "the Docker daemon is not reachable") -> FakeSandbox:
    return FakeSandbox(HealthReport(level="none", ready=False, reason=reason))


def ok_stop_report() -> StopReport:
    return StopReport(
        requested_at=NOW,
        flag_persisted=True,
        stop_file_written=True,
        containers=LabelKillReport(scope="instance", killed=("c1",), duration_seconds=0.1),
    )


# --- the runner start (P4-INT D) ----------------------------------------------------------------


@dataclass
class FakeStartupResult:
    errors: tuple[str, ...] = ()
    containers_remaining: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.errors and not self.containers_remaining


@dataclass
class FakeStartupOutcome:
    result: FakeStartupResult = field(default_factory=FakeStartupResult)
    lock: Any = None

    @property
    def ok(self) -> bool:
        return self.result.ok


class FakeRunnerStart:
    """`cli.RUNNER_START_SEAM`: records each start; `outcome` or `raises` decide the answer."""

    def __init__(self, outcome: FakeStartupOutcome | None = None,
                 raises: BaseException | None = None) -> None:
        self.outcome = outcome if outcome is not None else FakeStartupOutcome()
        self.raises = raises
        self.calls: list[tuple[Any, Any]] = []

    def __call__(self, settings: Any, *, manager: Any) -> FakeStartupOutcome:
        self.calls.append((settings, manager))
        if self.raises is not None:
            raise self.raises
        return self.outcome
