# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Test doubles for the ToolGate tests (P2-06a). Nothing here is credential-shaped: secrets are
generated at runtime by the tests that need them (05 §1 rules 5 and 7)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sentinel.domain.actions import ToolName
from sentinel.domain.budget import BudgetRefusal, Reservation
from sentinel.domain.common import utc_now
from sentinel.domain.events import (
    BlobWriteResult,
    EventDraft,
    EventType,
    TraceHead,
    WriteResult,
    WriteStatus,
)
from sentinel.domain.forge import ForgeKind
from sentinel.domain.policy import Decision, Permit, PermitBinding, RuleOutcome, binding_for
from sentinel.domain.registry import RepoEntry
from sentinel.domain.run import (
    BudgetLimits,
    BudgetStop,
    BudgetStopCause,
    CancellationToken,
    DaySpend,
    KillFlag,
    KillSwitchRecord,
    RunState,
    SandboxLevel,
    Usage,
)
from sentinel.domain.sandbox import HealthReport, WorktreeHandle
from sentinel.domain.tools import (
    TOOL_INPUTS,
    PreparedWrite,
    PrepareRefused,
    ResultClass,
    RunContext,
    ToolResult,
    permit_request_for_tool,
)
from sentinel.policy.engine import WRITE_RULES_REQUIRED, PolicyEngine, WriteCheck
from sentinel.policy.redactor import Redacted, RedactionFacts
from sentinel.tools.gate import ToolGate
from sentinel.tools.permits import PermitIssuer

RUN_ID = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"
OTHER_RUN = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGK"
REPO = "roombook"
WORKTREE = WorktreeHandle(
    run_id=RUN_ID,
    repo_id=REPO,
    path="/tmp/sentinel-test-worktree",
    git_dir="/tmp/sentinel-test-gitdir",
    base_commit="b" * 40,
    base_tree="c" * 40,
    checked_out_tree="c" * 40,
)
REPO_ENTRY = RepoEntry(
    source=".sentinel/sources/roombook/",
    default_branch="main",
    test_command="pytest",
    lint_command="ruff check .",
    test_dir="tests",
)


def ctx(state: RunState = RunState.REPRODUCING, run_id: str = RUN_ID) -> RunContext:
    worktree = WORKTREE if run_id == RUN_ID else WORKTREE.model_copy(update={"run_id": run_id})
    return RunContext(run_id=run_id, repo_id=REPO, state=state, worktree=worktree)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class FakeSink:
    """An EventSink that records drafts; it can fail chosen event types."""

    def __init__(self) -> None:
        self.drafts: list[EventDraft] = []
        self.blobs: dict[str, bytes] = {}
        self.fail_types: set[EventType] = set()
        self.fail_blobs = False
        self.blob_run_ids: list[str | None] = []
        self.on_write: Any = None

    def write(self, draft: EventDraft) -> WriteResult:
        if draft.type in self.fail_types:
            return WriteResult(status=WriteStatus.FAILED, error_class="disk_full")
        self.drafts.append(draft)
        if self.on_write is not None:
            self.on_write(draft)
        n = len(self.drafts)
        return WriteResult(status=WriteStatus.PERSISTED, seq=n, hash=sha(str(n)))

    def put_blob(self, data: bytes, *, run_id: str | None = None) -> BlobWriteResult:
        self.blob_run_ids.append(run_id)  # P4-INT: the per-run blob cap needs the run (L-J7)
        if self.fail_blobs:
            return BlobWriteResult(status=WriteStatus.FAILED, error_class="disk_full")
        digest = hashlib.sha256(data).hexdigest()
        self.blobs[digest] = data
        return BlobWriteResult(status=WriteStatus.PERSISTED, sha256=digest)

    def head(self, scope: Any, run_id: str | None = None) -> TraceHead:
        return TraceHead(scope=scope, run_id=run_id, seq=len(self.drafts))

    def close_run(self, run_id: str, outcome: Any) -> WriteResult:
        return WriteResult(status=WriteStatus.PERSISTED, seq=1, hash=sha("closed"))

    # helpers
    def types(self) -> list[str]:
        return [d.type.value for d in self.drafts]

    def decisions(self) -> list[dict[str, Any]]:
        return [d.data for d in self.drafts if d.type is EventType.POLICY_DECISION]

    def of_type(self, etype: EventType) -> list[EventDraft]:
        return [d for d in self.drafts if d.type is etype]


class FakeStateStore:
    def __init__(self) -> None:
        self.kill: KillSwitchRecord | None = None
        self.budget_stop: BudgetStop | None = None
        self.raise_on_kill_read = False
        self.days: dict[Any, Decimal] = {}

    def read_kill_switch(self) -> KillSwitchRecord | None:
        if self.raise_on_kill_read:
            raise OSError("database is locked")
        return self.kill

    def engage_kill(self, record: KillSwitchRecord) -> None:
        self.kill = record

    def rearm_kill(self, expected_engaged_at: datetime, rearmed_at: datetime) -> KillSwitchRecord:
        raise NotImplementedError

    def read_budget_stop(self) -> BudgetStop | None:
        return self.budget_stop

    def engage_budget_stop(self, stop: BudgetStop) -> None:
        self.budget_stop = stop

    def clear_budget_stop(self, expected_engaged_at: datetime, cleared_at: datetime) -> BudgetStop:
        raise NotImplementedError

    def read_day_spend(self, utc_day: Any) -> DaySpend:
        return DaySpend(utc_day=utc_day, usd=self.days.get(utc_day, Decimal("0")))

    def add_day_spend(self, utc_day: Any, usd: Any) -> DaySpend:
        self.days[utc_day] = self.days.get(utc_day, Decimal("0")) + usd
        return DaySpend(utc_day=utc_day, usd=self.days[utc_day])


def engaged_kill_record() -> KillSwitchRecord:
    from sentinel.domain.common import Actor
    from sentinel.domain.run import KillChannel, KillScope

    return KillSwitchRecord(
        scope=KillScope.GLOBAL,
        engaged=True,
        reason="test",
        actor=Actor.OPERATOR,
        channel=KillChannel.CLI,
        engaged_at=utc_now(),
    )


def engaged_budget_stop() -> BudgetStop:
    return BudgetStop(engaged=True, cause=BudgetStopCause.LIFETIME_CAP, engaged_at=utc_now())


class FakeBudget:
    def __init__(self) -> None:
        self.refusal: BudgetRefusal | None = None
        self.reserved: list[Reservation] = []
        self.released: list[Reservation] = []
        self.reserve_calls = 0

    def reserve(self, run_id: str, role: str, model: str, attempt: int, worst_case_usd: Any):
        self.reserve_calls += 1
        if self.refusal is not None:
            return self.refusal
        reservation = Reservation(
            reservation_id=f"{self.reserve_calls:032x}",
            run_id=run_id,
            role=role,
            model=model,
            attempt=attempt,
            worst_case_usd=worst_case_usd,
            created_at=utc_now(),
        )
        self.reserved.append(reservation)
        return reservation

    def settle(self, reservation: Reservation, actual_usd: Any) -> Any:
        return actual_usd

    def release(self, reservation: Reservation) -> None:
        self.released.append(reservation)


@dataclass
class FakeHooks:
    usage_value: Usage = field(default_factory=Usage)
    limits_value: BudgetLimits = field(
        default_factory=lambda: BudgetLimits(
            max_steps=40,
            max_tool_calls=100,
            max_tokens=1_000_000,
            max_usd=Decimal("2"),
            max_wall_seconds=3600,
        )
    )
    tokens: dict[str, CancellationToken] = field(default_factory=dict)
    deny_count: int = 0
    tool_calls_recorded: int = 0
    next_flag: int = 100

    def usage(self, run_id: str) -> Usage:
        return self.usage_value

    def limits(self, run_id: str) -> BudgetLimits:
        return self.limits_value

    def cancellation_token(self, run_id: str) -> CancellationToken:
        return self.tokens.setdefault(run_id, CancellationToken())

    def new_flag_id(self, run_id: str) -> str:
        self.next_flag += 1
        return f"F{self.next_flag}"

    def count_security_deny(self, run_id: str) -> int:
        self.deny_count += 1
        return self.deny_count

    def record_tool_call(self, run_id: str) -> None:
        self.tool_calls_recorded += 1


class FakeSandbox:
    def __init__(self) -> None:
        self.ready = True
        self.alive = False
        self.raise_health = False
        self.health_calls = 0

    def health_check(self, run_id: str | None = None) -> HealthReport:
        self.health_calls += 1
        if self.raise_health:
            raise RuntimeError("docker unreachable")
        if not self.ready:
            return HealthReport(
                level=SandboxLevel.NONE,
                ready=False,
                reason="Docker daemon not available",
                run_id=run_id,
                run_container_alive=True if run_id else None,
            )
        return HealthReport(
            level=SandboxLevel.DOCKER,
            ready=True,
            run_id=run_id,
            run_container_alive=self.alive if run_id else None,
        )

    def kill_by_label(self, scope: Any, run_id: str | None = None) -> Any:
        raise NotImplementedError

    def reap_startup(self) -> Any:
        raise NotImplementedError


class FakeTool:
    """A model tool over an in-memory worktree. Write tools consume their permit through the
    registry; `run_tests` verifies it and consumes it as the sandbox would (L120)."""

    def __init__(self, name: ToolName, world: World) -> None:
        self.name = name
        self.world = world
        self.calls: list[dict[str, Any]] = []
        self.prepare_calls = 0

    def input_model(self, state: RunState):
        return TOOL_INPUTS[(state, self.name)]

    def prepare(self, ctx: RunContext, args: Any) -> PreparedWrite:
        self.prepare_calls += 1
        if self.world.prepare_raises is not None:
            raise self.world.prepare_raises
        path = args.path
        current = self.world.files.get(path)
        if self.name is ToolName.WRITE_NEW_TEST:
            new = args.content
        else:
            if current is None:
                raise PrepareRefused(
                    ToolResult(
                        result_class=ResultClass.UNSAFE,
                        content="",
                        facts=({"kind": "forbidden_target", "rule_id": "POL-04", "path": path},),
                    )
                )
            if current.count(args.old_text) != 1:
                raise PrepareRefused(
                    ToolResult(
                        result_class=ResultClass.RECOVERABLE_ERROR,
                        content="old_text must occur exactly once",
                    )
                )
            new = current.replace(args.old_text, args.new_text, 1)
        return PreparedWrite(
            path=path,
            new_content=new,
            new_content_sha256=sha(new),
            pre_image_sha256=None if current is None else sha(current),
            pre_image=current,
        )

    def permit_request(self, ctx, args, prepared):
        return permit_request_for_tool(ctx, self.name, args, prepared)

    def execute(self, ctx: RunContext, args: Any, *, permit: Permit | None, cancel) -> ToolResult:
        self.calls.append(
            {"args": args, "permit": permit, "events_before": len(self.world.sink.drafts)}
        )
        if self.world.execute_raises is not None:
            raise self.world.execute_raises
        registry = self.world.issuer.registry
        if self.name in (ToolName.WRITE_NEW_TEST, ToolName.EDIT_SOURCE):
            prepared = self.prepare(ctx, args)
            binding = binding_for(
                self.name,
                permit_request_for_tool(ctx, self.name, args, prepared),
                content_sha256=prepared.new_content_sha256,
                pre_image_sha256=prepared.pre_image_sha256,
            )
            registry.consume(permit, binding)
            self.world.files[args.path] = prepared.new_content
            return ToolResult(result_class=ResultClass.OK, content=f"wrote {args.path}")
        if self.name is ToolName.RUN_TESTS:
            binding = binding_for(self.name, permit_request_for_tool(ctx, self.name, args))
            registry.verify(permit, binding)
            registry.consume(permit, binding)  # the sandbox's consume
        override = self.world.results.get(self.name)
        if override is not None:
            return override
        return ToolResult(result_class=ResultClass.OK, content=f"ok:{self.name.value}")


class FakeWritePolicy:
    def __init__(self) -> None:
        self.overrides: dict[str, Decision] = {}
        self.omit: set[str] = set()
        self.raises = False
        self.checks: list[WriteCheck] = []
        self.recorded: list[WriteCheck] = []

    def record_write(self, check: WriteCheck) -> None:
        self.recorded.append(check)

    def check_write(self, check: WriteCheck) -> list[RuleOutcome]:
        self.checks.append(check)
        if self.raises:
            raise RuntimeError("pack failure")
        return [
            RuleOutcome(rule_id=r, outcome=self.overrides.get(r, Decision.ALLOW), detail="fake")
            for r in WRITE_RULES_REQUIRED
            if r not in self.omit
        ]


class FakeRedactor:
    """Masks registered values (generated at runtime by the tests)."""

    def __init__(self) -> None:
        self.values: list[str] = []
        self.raises = False

    def redact(self, text: str) -> Redacted:
        if self.raises:
            raise RuntimeError("redactor failure")
        hits = 0
        for value in self.values:
            if value in text:
                hits += text.count(value)
                text = text.replace(value, "[REDACTED:registered]")
        return Redacted(text, RedactionFacts(registered_hits=hits))


@dataclass
class World:
    sink: FakeSink
    state: FakeStateStore
    budget: Any
    hooks: FakeHooks
    sandbox: FakeSandbox
    issuer: PermitIssuer
    write_policy: Any
    redactor: Any
    kill_flag: KillFlag
    stop_file: Path
    files: dict[str, str] = field(default_factory=dict)
    results: dict[ToolName, ToolResult] = field(default_factory=dict)
    prepare_raises: BaseException | None = None
    execute_raises: BaseException | None = None
    tools: dict[ToolName, FakeTool] = field(default_factory=dict)
    gate: ToolGate | None = None


def make_world(
    tmp_path: Path,
    *,
    write_policy: Any = None,
    redactor: Any = None,
    budget: Any = None,
    **gate_kwargs: Any,
) -> World:
    world = World(
        sink=FakeSink(),
        state=FakeStateStore(),
        budget=budget if budget is not None else FakeBudget(),
        hooks=FakeHooks(),
        sandbox=FakeSandbox(),
        issuer=PermitIssuer(),
        write_policy=write_policy if write_policy is not None else FakeWritePolicy(),
        redactor=redactor if redactor is not None else FakeRedactor(),
        kill_flag=KillFlag(),
        stop_file=tmp_path / "STOP",
    )
    world.files = {
        "roombook/reservations.py": "def overlaps(a, b):\n    return a.end > b.start\n",
        "tests/test_reservations.py": "def test_a():\n    assert True\n",
        "tests/conftest.py": "",
    }
    world.tools = {name: FakeTool(name, world) for name in ToolName}
    engine = PolicyEngine(repos={REPO: REPO_ENTRY}, write_policy=world.write_policy,
                          forge_kind=ForgeKind.LOCAL)
    world.gate = ToolGate(
        events=world.sink,
        permits=world.issuer,
        kill_flag=world.kill_flag,
        state_store=world.state,
        stop_file=world.stop_file,
        budget=world.budget,
        run_hooks=world.hooks,
        sandbox=world.sandbox,
        tools=world.tools,
        engine=engine,
        redactor=world.redactor,
        **gate_kwargs,
    )
    return world


def other_binding(binding: PermitBinding, **update: Any) -> PermitBinding:
    data = binding.model_dump()
    data.update(update)
    return PermitBinding.model_validate(data)


NOW = datetime(2026, 11, 27, 19, 0, tzinfo=UTC)
