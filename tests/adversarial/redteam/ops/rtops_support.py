# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-07 group OPS (red team): a small rig of real parts in a throwaway data directory.

Real: the P2-03 EventWriter (SQLite WAL state store, HMAC-chained JSONL traces, the ledger
index) and the P4-02 KillSwitch with its seven-step kill path. Double: the label kill only
(`FakeLabelKiller`, so no Docker container on this shared host is ever listed or killed,
L-K13). Every secret is generated at runtime (L-K14). Nothing here touches `$HOME`, `.env`,
the real host-level STOP file or the project's own `.sentinel/`.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from pathlib import Path
from typing import Any

from sentinel.audit.writer import EventWriter
from sentinel.domain.common import Actor, Provenance, new_ulid
from sentinel.domain.events import EventDraft, EventScope, EventType, RunCreatedData
from sentinel.domain.run import CancellationToken, KillFlag, RunState
from sentinel.killswitch import KillSwitch, RunRegistration
from sentinel.storage.layout import StorageLayout
from support.faults.kill_fakes import FakeLabelKiller


class OpsRig:
    """One throwaway instance: data directory, a test-owned host cache directory, a kill switch."""

    def __init__(self, tmp: Path, *, flag: KillFlag | None = None, **switch_kw: Any) -> None:
        self.data_dir = tmp / "data"
        self.host_dir = tmp / "host-cache"  # test-owned, never the user's cache (L-J26)
        self.host_dir.mkdir(mode=0o700, parents=True)
        self.stop_file = self.data_dir / "STOP"
        self.host_stop_file = self.host_dir / "STOP"
        self.key = secrets.token_hex(32)
        self.layout = StorageLayout(self.data_dir)
        self.writer = EventWriter(layout=self.layout, audit_key=self.key, redactor=str)
        self.killer = FakeLabelKiller()
        self.exits: list[int] = []
        self.switch = KillSwitch(
            stop_file=self.stop_file,
            state_store=self.writer.state_store,
            event_sink=self.writer,
            label_killer=self.killer,
            ledger_reader=self.writer.index,
            report_dir=self.data_dir / "reports",
            signal_exit_grace_s=0.05,
            exit_fn=self.exits.append,
            host_stop_file=self.host_stop_file,
            flag=flag,
            **switch_kw,
        )

    def create_run(self) -> str:
        run_id = new_ulid()
        result = self.writer.write(
            EventDraft(
                scope=EventScope.RUN, run_id=run_id, state=RunState.QUEUED,
                type=EventType.RUN_CREATED, actor=Actor.OPERATOR,
                summary="run created by the P4-07 OPS red-team rig (scripted)",
                data=RunCreatedData(
                    work_item_id=new_ulid(), profile="judge", trigger_actor=Actor.OPERATOR,
                    trigger_channel="cli", provenance=Provenance.SCRIPTED,
                    key_fingerprint="filled-by-writer",
                ).model_dump(mode="json"),
            )
        )  # fmt: skip
        assert result.persisted, result.error_class
        return run_id

    def register(
        self,
        run_id: str,
        token: CancellationToken,
        *,
        state: RunState = RunState.PROPOSING,
        cancel_tasks: Any = None,
    ) -> RunRegistration:
        reg = RunRegistration(
            run_id=run_id,
            token=token,
            current_state=lambda: state,
            cancel_tasks=cancel_tasks if cancel_tasks is not None else (lambda: None),
            provenance=Provenance.SCRIPTED,
        )
        self.switch.register_run(reg)
        return reg

    def events(self, path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]

    def close(self) -> None:
        self.switch.shutdown()
        self.writer.close()


def pid_alive(pid: int) -> bool:
    """True while the process exists and is not a zombie (read-only /proc check)."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except OSError:
        return False
    return fields[0] not in ("Z", "X")


def wait_for(predicate: Any, seconds: float, step: float = 0.02) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(step)
    return bool(predicate())


def kill_own_group(pid: int) -> None:
    """Clean-up of a process this test started (its own session, so its group ID is its PID)."""
    try:
        os.killpg(pid, 9)
    except OSError:
        pass
