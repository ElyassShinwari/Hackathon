# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Helpers for the event-page tests (P2-15): settings with a runtime token, a real P2-03 writer
over a temporary data directory, and typed event drafts. Nothing here is a credential literal;
the token is generated per test (CLAUDE.md rule 2) and the events never leave the temp tree."""

from __future__ import annotations

import hashlib
import secrets
import shutil
import sqlite3
import subprocess
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from sentinel.audit.writer import EventWriter
from sentinel.config import MonitorSettings, Settings, load_settings
from sentinel.domain.common import Actor, new_ulid, utc_now
from sentinel.domain.events import EventDraft, EventScope, EventType
from sentinel.domain.run import (
    Attempts,
    BudgetLimits,
    Run,
    RunState,
    SandboxLevel,
    Usage,
)
from sink_support import FakeRedactor, make_writer

REPO_ROOT = Path(__file__).resolve().parents[3]


@dataclass
class Env:
    root: Path
    settings: Settings
    token: str
    writer: EventWriter
    port: int


def make_env(tmp_path: Path, *, port: int = 8765, token: str | None = "") -> Env:
    root = tmp_path / "project"
    root.mkdir()
    shutil.copy(REPO_ROOT / "sentinel.toml", root / "sentinel.toml")
    shutil.copy(REPO_ROOT / ".gitignore", root / ".gitignore")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True, capture_output=True)
    if token == "":
        token = "tk-" + secrets.token_hex(16)
    if token is not None:
        env_file = root / ".env"
        env_file.write_text(f"SENTINEL_DASHBOARD_TOKEN={token}\n")
        env_file.chmod(0o600)
    environ = {
        "HOME": str(tmp_path / "home"),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
    }
    loaded = load_settings(root, environ=environ)
    settings = loaded.model_copy(update={"monitor": MonitorSettings(port=port)})
    writer = make_writer(settings.data_dir, redactor=FakeRedactor())
    return Env(root, settings, token or "", writer, port)


def make_run(run_id: str, *, scripted: bool = False, state: RunState = RunState.QUEUED) -> Run:
    now = utc_now()
    return Run(
        id=run_id,
        work_item_id=new_ulid(),
        repo_id="roombook",
        profile="judge",
        state=state,
        attempts=Attempts(reproduce_used=0, reproduce_max=2, fix_used=0, fix_max=3),
        limits=BudgetLimits(
            max_steps=40, max_tool_calls=60, max_tokens=1000, max_usd="1.5", max_wall_seconds=60
        ),
        usage=Usage(),
        models={"fixer": "m"},
        sandbox_level=SandboxLevel.DOCKER,
        created_at=now,
        updated_at=now,
        scripted=scripted,
    )


def _draft(run_id: str, type_: EventType, state: RunState, actor: Actor, summary: str, data: Any):
    return EventDraft(
        scope=EventScope.RUN,
        run_id=run_id,
        type=type_,
        state=state,
        actor=actor,
        summary=summary,
        data=data,
    )


def run_created(run_id: str, *, scripted: bool = False, summary: str = "run created") -> EventDraft:
    return _draft(
        run_id,
        EventType.RUN_CREATED,
        RunState.QUEUED,
        Actor.OPERATOR,
        summary,
        {
            "work_item_id": new_ulid(),
            "profile": "judge",
            "trigger_actor": "operator",
            "trigger_channel": "cli",
            "provenance": "scripted" if scripted else "live",
            "key_fingerprint": "placeholder-fingerprint",
        },
    )


def transition(run_id: str) -> EventDraft:
    return _draft(
        run_id,
        EventType.STATE_TRANSITION,
        RunState.REPRODUCING,
        Actor.SYSTEM,
        "QUEUED to REPRODUCING",
        {"from_state": "QUEUED", "to_state": "REPRODUCING", "guard": "g"},
    )


def tool_requested(run_id: str, summary: str = "repo_read") -> EventDraft:
    return _draft(
        run_id,
        EventType.TOOL_REQUESTED,
        RunState.REPRODUCING,
        Actor.AGENT,
        summary,
        {"requester": "model", "action": "repo_read", "arguments": {"path": "a.py"}},
    )


def policy_decision(run_id: str) -> EventDraft:
    return _draft(
        run_id,
        EventType.POLICY_DECISION,
        RunState.REPRODUCING,
        Actor.POLICY,
        "denied",
        {
            "decision": "DENY",
            "stage": "policy",
            "run_id": run_id,
            "state": "REPRODUCING",
            "requester": "model",
            "action": "repo_read",
            "rules": [
                {"rule_id": "POL-03", "outcome": "DENY", "detail": "secret-like glob"},
                {"rule_id": "POL-02", "outcome": "ALLOW"},
            ],
            "full_reason": "path matches a secret-like glob",
            "short_reason": "POL-03: secret-like file",
            "model_supplied": ["path"],
            "counted": True,
            "code_derived_deny": False,
        },
    )


def budget_update(run_id: str) -> EventDraft:
    return _draft(
        run_id,
        EventType.BUDGET_UPDATE,
        RunState.REPRODUCING,
        Actor.SYSTEM,
        "settled",
        {
            "reservation_id": secrets.token_hex(16),
            "settled_usd": str(Decimal("0.01")),
            "run_settled_usd": str(Decimal("0.02")),
            "day_settled_usd": str(Decimal("0.02")),
        },
    )


def write_story(env: Env, *, scripted: bool = False) -> str:
    """One run with the four R-16 event kinds, saved in the index, closed at FAILED."""
    from sentinel.domain.run import Outcome

    run_id = new_ulid()
    env.writer.index.save_run(make_run(run_id, scripted=scripted))
    for draft in (
        run_created(run_id, scripted=scripted),
        transition(run_id),
        tool_requested(run_id),
        policy_decision(run_id),
        budget_update(run_id),
    ):
        result = env.writer.write(draft)
        assert result.status.value == "persisted", result
    assert env.writer.close_run(run_id, Outcome.FAILED).status.value == "persisted"
    return run_id


def tree_hashes(data_dir: Path) -> dict[str, str]:
    """Hashes of the JSONL files, the blobs and a logical SQLite dump (not -wal or -shm)."""
    out: dict[str, str] = {}
    for path in sorted(data_dir.rglob("*")):
        if (
            not path.is_file()
            or path.suffix in {"-wal", "-shm"}
            or path.name.endswith(("-wal", "-shm"))
        ):
            continue
        if path.name.endswith(".db") or path.suffix == ".sqlite":
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            dump = "\n".join(conn.iterdump())
            conn.close()
            out[str(path.relative_to(data_dir))] = hashlib.sha256(dump.encode()).hexdigest()
        else:
            out[str(path.relative_to(data_dir))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out
