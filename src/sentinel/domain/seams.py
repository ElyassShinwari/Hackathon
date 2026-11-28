# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Cross-task seams: the signatures one task calls and another builds, and where they live.

Sources: 13 §2 L29, L52; 14 L80, L140, L142, L155, L166, L168, L178, L183, L189 N6.

`SEAM_PATHS` fixes the import path of each seam. Callers import lazily and exit non-zero with
a clear message when one is missing; a missing seam is never a silent no-op (14 L80).
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Final, Protocol, TypeAlias

from sentinel.domain.common import Actor, ContractModel, Provenance, UtcDatetime
from sentinel.domain.events import EventSink
from sentinel.domain.grammars import ProfileName, RepoId, Token, Ulid
from sentinel.domain.llm import ModelAdapter
from sentinel.domain.run import KillChannel, KillScope, Outcome
from sentinel.domain.sandbox import ContainerScope, LabelKillReport
from sentinel.domain.workitem import Channel, WorkItem

#: The lead's settings object from `config.py` (13 §2 L34). Typed loosely here because
#: `domain/` must not import `config.py`; every seam receives the same object.
Settings: TypeAlias = Any


class Trigger(ContractModel):
    """Who started a run and through which channel (14 L189 N6; L168). `ingest` uses the
    default, operator/cli; daemon intake uses system with the intake channel."""

    actor: Actor = Actor.OPERATOR
    channel: Token = "cli"


DEFAULT_TRIGGER: Final = Trigger()


class RunHandle(ContractModel):
    """What `create_run` returns: the run ID is known before the run starts (14 L140)."""

    run_id: Ulid
    work_item_id: Ulid
    profile: ProfileName
    provenance: Provenance
    created_at: UtcDatetime


class CreateRun(Protocol):
    """P2-08. Creates the Run and writes `run.created` as seq 1 with the trigger's actor and
    channel and the scripted marker (14 L140, L168; L88). `model_adapter` is the test-only seam
    for the scripted model (14 L178): production callers never pass it. The run's provenance is
    `run_provenance(model_adapter)`: never the adapter's own claim (13 §2 L48)."""

    def __call__(
        self,
        work_item: WorkItem,
        profile: str,
        trigger: Trigger = DEFAULT_TRIGGER,
        *,
        model_adapter: ModelAdapter | None = None,
    ) -> RunHandle: ...


class StartRun(Protocol):
    """P2-08. Runs in the foreground after `killswitch.arm()` and returns the terminal outcome
    (13 §2 L29, L52; 14 L140). It loads the persisted kill flag, the STOP file and the
    persisted budget stop before the first gate call and refuses while any is set (L29, L46)."""

    def __call__(self, handle: RunHandle) -> Outcome: ...


class StopReport(ContractModel):
    """What `stop_request` returns (14 L80, L183)."""

    requested_at: UtcDatetime
    flag_persisted: bool
    stop_file_written: bool
    containers: LabelKillReport
    #: Short failure descriptions; empty when every step succeeded.
    errors: tuple[str, ...] = ()


class StopRequest(Protocol):
    """P2-16 (`killswitch/stop_request.py`), called by P2-10's `stop`. Sets the global flag in
    SQLite, writes the STOP file and kills the labelled containers itself (13 §2 L29). Scope
    `instance` (default) acts on this data directory's containers, `all_instances` on every
    SENTINEL container of the host (14 L139, L183); `run` is refused in v0 (L29)."""

    def __call__(
        self,
        reason: str,
        actor: Actor,
        scope: ContainerScope = ContainerScope.INSTANCE,
        *,
        settings: Settings,
    ) -> StopReport: ...


def run_provenance(model_adapter: ModelAdapter | None) -> Provenance:
    """The provenance `create_run` records (13 §2 L48; 05 §1 rule 3; S2 of the review).

    Production passes no adapter, and only the SDK adapter built inside `llm/` is live. Any
    injected adapter makes the run scripted; one that claims to be live is refused, so a
    scripted trace can never pass the POL-27 export gate as live.
    """
    if model_adapter is None:
        return Provenance.LIVE
    if model_adapter.provenance is not Provenance.SCRIPTED:
        raise ValueError("an injected model adapter must declare itself scripted")
    return Provenance.SCRIPTED


class RequestKill(Protocol):
    """L-I50 (P4-02, `killswitch/channels.py`): the one entry for every kill channel and scope.
    Step 1 runs before any I/O; the request is persisted before it returns (bound 2 s). It
    returns a truthy `KillReceipt` (request ID, receipt time, scope, run ID, channel), and any
    failure raises `KillRequestFailed`: it never returns a falsy value (14 L80). P4-03's
    dashboard and HTTP route calls it with the channel `dashboard` or `http` (L-J3)."""

    def __call__(
        self,
        scope: KillScope,
        run_id: str | None,
        channel: KillChannel,
        actor: Actor,
        received_at: datetime,
        *,
        reason: str = "kill requested",
        settings: Any = None,
        switch: Any = None,
    ) -> Any: ...


class KillSwitchArm(Protocol):
    """P2-16 `killswitch.arm()`: starts the kill thread and installs the SIGINT and SIGTERM
    handlers; `ingest` calls it before `start_run` (14 L140)."""

    def __call__(self) -> None: ...


class IngestText(Protocol):
    """The intake of one file (14 L80): since P3-INT the P3-01 intake (`intake.api.ingest_path`
    through `wiring.ingest_text`), every adapter, the extension deciding; `channel` must agree
    with the extension. `repo_id` (the trusted binding, 15 L-G28) and `settings` (raw store,
    caps) are keyword-only additions."""

    def __call__(
        self, path: Path, channel: Channel, *, repo_id: RepoId, settings: Settings
    ) -> WorkItem: ...


class MonitorServe(Protocol):
    """P2-15 `monitor.serve(settings)`: binds 127.0.0.1 only, port from settings (14 L104,
    L166). `sentinel serve` only calls it."""

    def __call__(self, settings: Settings) -> None: ...


class CreateApp(Protocol):
    """P2-15 `create_app(settings)`: the ASGI app behind `monitor.serve` (14 L80)."""

    def __call__(self, settings: Settings) -> Any: ...


class MakeEventSink(Protocol):
    """The lead's `wiring.make_event_sink(settings)`: P2-03's writer with P2-06c's redactor and
    the audit key (14 L142). The only production EventSink factory."""

    def __call__(self, settings: Settings) -> EventSink: ...


class BuildImage(Protocol):
    """P2-05b `build_image(settings)`: builds the sandbox image, writes its ID to
    `.sentinel/sandbox/image_id` and returns it. Only `doctor` calls it (14 L118, L155)."""

    def __call__(self, settings: Settings) -> str: ...


#: Import path of each seam, as `module:attribute`.
SEAM_PATHS: Final[dict[str, str]] = {
    "create_run": "sentinel.orchestrator.entry:create_run",
    "start_run": "sentinel.orchestrator.entry:start_run",
    "stop_request": "sentinel.killswitch.stop_request:stop_request",
    "arm": "sentinel.killswitch:arm",
    "ingest_text": "sentinel.wiring:ingest_text",
    "serve": "sentinel.monitor:serve",
    "create_app": "sentinel.monitor:create_app",
    "make_event_sink": "sentinel.wiring:make_event_sink",
    "build_image": "sentinel.sandbox.builder:build_image",
    "request_kill": "sentinel.killswitch.channels:request_kill",
}
