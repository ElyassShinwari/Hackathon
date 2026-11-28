# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Test kit for the run manager: a real event writer and index on a temporary data directory,
recording fakes of `create_run` and `start_run`, a work-item builder. No live call, no model."""

from __future__ import annotations

import hashlib
import threading
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from sentinel.domain.common import Provenance, new_ulid, utc_now
from sentinel.domain.events import EventDraft, EventScope, EventType, RunCreatedData
from sentinel.domain.run import (
    Attempts,
    BudgetLimits,
    Outcome,
    Run,
    RunState,
    SandboxLevel,
    Usage,
)
from sentinel.domain.seams import DEFAULT_TRIGGER, RunHandle, Trigger
from sentinel.domain.workitem import (
    CanonicalTextRef,
    Channel,
    CharRange,
    DetectorStatus,
    Segment,
    SegmentKind,
    WorkItem,
)
from sentinel.orchestrator.manager import Deps, ManagerConfig, RunManager, TerminalWriter
from sentinel.storage.state import SqliteStateStore
from sink_support import make_writer, new_key


def sha(data: str | bytes) -> str:
    raw = data.encode() if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def make_item(
    text: str = "report text",
    *,
    repo: str = "roombook",
    sender: str | None = None,
    channel: Channel = Channel.EML,
    key: str | None = None,
) -> WorkItem:
    seg = Segment(
        id="s1",
        kind=SegmentKind.VISIBLE,
        location="body",
        range=CharRange(start=0, end=len(text)),
        text=text,
    )
    return WorkItem(
        id=new_ulid(),
        channel=channel,
        source_ref="report.eml",
        received_at=utc_now(),
        content_hash=sha(text),
        idempotency_key=key or sha(text + channel.value),
        claimed_sender=sender,
        canonical_text=CanonicalTextRef(
            path="/nonexistent", sha256=sha(text), length_chars=len(text)
        ),
        segments=(seg,),
        detectors=DetectorStatus.NOT_BUILT,
        repo_id=repo,
        raw_path="/nonexistent",
    )


class FakeEngine:
    """Recording fakes of `create_run` and `start_run` over a real writer and index."""

    def __init__(self, writer: Any) -> None:
        self.writer = writer
        self.created: list[str] = []
        self.started: list[str] = []
        self.active: dict[str, int] = {}  # repo -> overlapping runs
        self.max_overlap: dict[str, int] = {}
        self.max_total = 0
        self.total = 0
        self.lock = threading.Lock()
        self.gate: threading.Event | None = None  # block start_run until set
        self.entered = threading.Event()
        self.repo_of: dict[str, str] = {}
        self.outcome = Outcome.FIXED
        self.raises: Exception | None = None

    def create_run(
        self, work_item: WorkItem, profile: str, trigger: Trigger = DEFAULT_TRIGGER, **kwargs: Any
    ) -> RunHandle:
        now = utc_now()
        run = Run(
            id=new_ulid(),
            work_item_id=work_item.id,
            repo_id=work_item.repo_id,
            profile=profile,
            state=RunState.QUEUED,
            attempts=Attempts(reproduce_used=0, reproduce_max=2, fix_used=0, fix_max=3),
            limits=BudgetLimits(
                max_steps=40, max_tool_calls=60, max_tokens=1000, max_usd="1.5", max_wall_seconds=60
            ),
            usage=Usage(),
            models={"fixer": "m"},
            sandbox_level=SandboxLevel.DOCKER,
            created_at=now,
            updated_at=now,
            scripted=True,
        )
        result = self.writer.write(
            EventDraft(
                scope=EventScope.RUN,
                run_id=run.id,
                type=EventType.RUN_CREATED,
                state=RunState.QUEUED,
                actor=trigger.actor,
                summary="run created",
                data=RunCreatedData(
                    work_item_id=work_item.id,
                    profile=profile,
                    trigger_actor=trigger.actor,
                    trigger_channel=trigger.channel,
                    provenance=Provenance.SCRIPTED,
                    key_fingerprint="x" * 16,
                ).model_dump(mode="json"),
            )
        )
        assert result.persisted and result.seq == 1
        self.writer.index.save_run(run)
        with self.lock:
            self.created.append(run.id)
            self.repo_of[run.id] = work_item.repo_id
        return RunHandle(
            run_id=run.id,
            work_item_id=work_item.id,
            profile=profile,
            provenance=Provenance.SCRIPTED,
            created_at=now,
        )

    def start_run(self, handle: RunHandle) -> Outcome:
        repo = self.repo_of[handle.run_id]
        with self.lock:
            self.started.append(handle.run_id)
            self.active[repo] = self.active.get(repo, 0) + 1
            self.total += 1
            self.max_overlap[repo] = max(self.max_overlap.get(repo, 0), self.active[repo])
            self.max_total = max(self.max_total, self.total)
        self.entered.set()
        try:
            if self.gate is not None:
                assert self.gate.wait(30)
            if self.raises is not None:
                raise self.raises
            return self.outcome
        finally:
            with self.lock:
                self.active[repo] -= 1
                self.total -= 1


@dataclass
class Kit:
    root: Path
    writer: Any
    engine: FakeEngine
    state: SqliteStateStore
    manager: RunManager
    stop_file: Path
    reports: Path
    key: str = ""

    def events(self, run_id: str) -> list[dict[str, Any]]:
        import json

        path = self.writer.layout.trace_path(run_id)
        return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]

    def key_for_children(self) -> str:
        return self.key

    def new_manager(self, **config: Any) -> RunManager:
        """Another manager on the same data directory (a second process, in-process)."""
        return build_manager(
            self.root, self.writer, self.engine, self.state, self.stop_file, self.reports, **config
        )


def build_manager(
    root: Path,
    writer: Any,
    engine: FakeEngine,
    state: Any,
    stop_file: Path,
    reports: Path,
    *,
    adopt: Callable[..., Any] | None = None,
    **config: Any,
) -> RunManager:
    deps = Deps(
        create_run=engine.create_run,
        start_run=engine.start_run,
        state_store=state,
        stop_file=stop_file,
        writer=TerminalWriter(events=writer, index=writer.index, report_dir=reports),
        adopt=adopt,
    )
    return RunManager(
        root / "data", deps, ManagerConfig(**{"day_cap_usd": Decimal("1000000"), **config})
    )


def make_kit(tmp_path: Path, **config: Any) -> Kit:
    root = tmp_path
    key = new_key()
    writer = make_writer(root / "data", key)
    engine = FakeEngine(writer)
    state = SqliteStateStore(writer.database)
    stop_file = root / "STOP"
    reports = root / "reports"
    manager = build_manager(root, writer, engine, state, stop_file, reports, **config)
    return Kit(
        root=root,
        writer=writer,
        engine=engine,
        state=state,
        manager=manager,
        stop_file=stop_file,
        reports=reports,
        key=key,
    )


def run_threads(n: int, fn: Callable[[int], Any]) -> list[Any]:
    results: list[Any] = [None] * n
    errors: list[BaseException] = []
    barrier = threading.Barrier(n)

    def work(i: int) -> None:
        try:
            barrier.wait(10)
            results[i] = fn(i)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not errors, errors
    return results
