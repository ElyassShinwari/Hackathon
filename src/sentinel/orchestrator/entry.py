# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The run entry points `create_run` and `start_run` (P2-02 `SEAM_PATHS`; 13 §2 L52; 14 L140,
L168, L178, L189 N6) and their production wiring.

`ingest` (P2-10) calls `ingest_text`, then `create_run`, prints the run ID, calls
`killswitch.arm()`, then `start_run` (L140). So:
- `create_run` needs no kill switch: it writes `run.created` as seq 1 through the production
  sink (`wiring.make_event_sink`, L142) and saves the Run (L200);
- `start_run` takes the armed kill switch (`killswitch.current()`; none armed -> the run ends
  ERROR, no run starts without one), runs P2-16's refuse-if-stopped hook, builds the gate, the
  sandbox and the forge around the kill switch's flag, registers the run, and runs it.

The scripted model reaches a run only through `create_run(..., model_adapter=...)` (L178); its
provenance is `run_provenance(model_adapter)`, never the adapter's own claim (L48).
"""

from __future__ import annotations

import inspect
import threading
import weakref
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sentinel.domain.actions import ToolName
from sentinel.domain.llm import ModelAdapter
from sentinel.domain.run import KillFlag, Outcome
from sentinel.domain.seams import DEFAULT_TRIGGER, RunHandle, Trigger
from sentinel.domain.workitem import WorkItem
from sentinel.orchestrator.finish_state import FinishStateTool
from sentinel.orchestrator.limits import LoopLimits
from sentinel.orchestrator.machine import Orchestrator, OrchestratorConfig
from sentinel.orchestrator.table import RunTable

__all__ = ["create_run", "start_run"]


@dataclass
class _Process:
    """What one process shares across its runs: settings, the sink, the index, the run table
    and the runs created but not started."""

    settings: Any
    events: Any
    index: Any
    state_store: Any
    table: RunTable
    pending: dict[str, tuple[WorkItem, ModelAdapter | None]]


_LOCK = threading.Lock()
_PROCESS: _Process | None = None
_ORCHESTRATOR: Orchestrator | None = None
#: P3-INTr L4: the one run-time orchestrator (one PermitIssuer) that ends unstarted runs with
#: their gated drafts, per process state and kill switch; built on the first such end.
_CLOSER: tuple[Any, Any, Orchestrator] | None = None


def _process() -> _Process:
    global _PROCESS
    with _LOCK:
        if _PROCESS is None:
            from sentinel.config import load_settings
            from sentinel.wiring import (
                install_report_hooks,
                make_event_sink,
                open_state_store,
                open_trace_reader,
            )

            settings = load_settings()
            # P3-14: the report sanitiser's secret scan from this process's redactor (L-G31).
            install_report_hooks(settings)
            index = open_trace_reader(settings)
            _PROCESS = _Process(
                settings=settings,
                events=make_event_sink(settings),
                index=index,
                state_store=open_state_store(settings),
                # P3-12r H1: POL-12 (2) reads the run's recorded evidence from the index.
                table=RunTable(evidence_source=index),
                pending={},
            )
        return _PROCESS


def config_from_settings(settings: Any) -> OrchestratorConfig:
    from sentinel.killswitch.stop_request import host_stop_file
    from sentinel.orchestrator.retry import ForgeRetryPolicy
    from sentinel.policy.write_rules import DiffLimits

    forge = settings.forge
    return OrchestratorConfig(
        repos=settings.repos,
        profiles=settings.profiles,
        loop=LoopLimits.from_settings(settings.limits),
        diff_limits=DiffLimits.from_settings(settings),
        stop_file=settings.stop_file,
        report_dir=settings.data_dir / "reports",
        forge_is_local=forge.kind == "local",
        triage_user_turn_max_chars=settings.triage.user_turn_max_chars,
        # P4-05's retry values, planning defaults from `[forge]` (L-I22; P4-INT F).
        forge_retry=ForgeRetryPolicy(
            max_retries=forge.retry_max_retries,
            backoff_initial_s=forge.retry_backoff_initial_s,
            backoff_max_s=forge.retry_backoff_max_s,
        ),
        # P4-02 call site 3 (L-I28): `start_run` also refuses under the host-level STOP file.
        host_stop_file=host_stop_file(settings.host_cache_dir),
        # P4-01 call site 5 and 6: V5 and POL-21 full read the configured add-only extras.
        protected_paths_extra=tuple(settings.policy.protected_paths_extra),
        sensitive_globs_extra=tuple(settings.policy.sensitive_globs_extra),
    )


def create_run(
    work_item: WorkItem,
    profile: str,
    trigger: Trigger = DEFAULT_TRIGGER,
    *,
    model_adapter: ModelAdapter | None = None,
) -> RunHandle:
    """The seam `sentinel.domain.seams.CreateRun` (P2-08)."""
    proc = _process()
    creator = _creator(proc)
    handle = creator.create_run(work_item, profile, trigger, model_adapter=model_adapter)
    return handle


def start_run(handle: RunHandle) -> Outcome:
    """The seam `sentinel.domain.seams.StartRun` (P2-08): foreground, returns the outcome."""
    from sentinel.killswitch import KillSwitchUnavailable, current

    proc = _process()
    creator = _creator(proc)
    try:
        kill_switch = current()
    except KillSwitchUnavailable as exc:
        return creator.end_unstarted(handle, Outcome.ERROR, f"no kill switch: {exc}")
    try:
        orchestrator = build_orchestrator(
            proc.settings,
            events=proc.events,
            index=proc.index,
            state_store=proc.state_store,
            table=proc.table,
            kill_flag=kill_switch.flag,
            kill_switch=kill_switch,
            on_ramp_limit=_ramp_limit_signal,
        )
    except Exception as exc:
        from sentinel.wiring import NotBuiltError

        # Only code-written text reaches the report, which no redactor sees: the class name,
        # plus the message of our own NotBuiltError.
        why = type(exc).__name__ + (f": {exc}" if isinstance(exc, NotBuiltError) else "")
        return creator.end_unstarted(handle, Outcome.ERROR, f"the run could not be wired: {why}")
    orchestrator.adopt(creator, handle.run_id)
    return orchestrator.start_run(handle)


def cancel_unstarted(run_id: str, detail: str) -> bool:
    """P3-INT (the run manager's `on_cancelled`, P3-03 M5): close a run that this process
    created and never started, CANCELLED (ST-12), through the orchestrator's own unstarted-run
    path under its terminal lock (L29, L58). False when this process did not create the run or
    it has started (`start_run` takes it out of the creator first), so the caller never writes
    over a run another writer owns."""
    with _LOCK:
        creator = _ORCHESTRATOR
    if creator is None or run_id not in creator._memory:
        return False
    try:
        run = creator._table.run(run_id)
        provenance = creator._table.slot(run_id).provenance
    except KeyError:
        return False
    handle = RunHandle(run_id=run_id, work_item_id=run.work_item_id, profile=run.profile,
                       provenance=provenance, created_at=run.created_at)
    creator.end_unstarted(handle, Outcome.CANCELLED, detail)
    return True


def end_unstarted_run(
    run_id: str,
    outcome: Outcome,
    reason: Any,
    detail: str,
    *,
    rule_ids: tuple[str, ...] = (),
    notes: tuple[str, ...] = (),
) -> bool:
    """P3-INT (P3-14r M5(b); 09 §8; L-G17; L228): the run manager's stop of a run this process
    created and never started (the ST-02 duplicate) goes through the orchestrator's own end
    path, so it gets the stop documents of every other end: the maintainer summary, and the
    reply draft through the ToolGate with a single-use permit and its ledger entries. That
    needs the production gate: with the kill switch armed, a run-time orchestrator is wired as
    `start_run` wires it and takes the run over (it never starts it); without one, the creator
    ends the run and the draft is not written, with the reason recorded (no permit registry;
    never a draft without a permit). False when this process did not create the run or it has
    started; the caller then writes its own records."""
    from sentinel.killswitch import KillSwitchUnavailable, current

    with _LOCK:
        creator, proc = _ORCHESTRATOR, _PROCESS
    if creator is None or proc is None or run_id not in creator._memory:
        return False
    try:
        run = creator._table.run(run_id)
        provenance = creator._table.slot(run_id).provenance
    except KeyError:
        return False
    handle = RunHandle(run_id=run_id, work_item_id=run.work_item_id, profile=run.profile,
                       provenance=provenance, created_at=run.created_at)
    closer = creator
    try:
        kill_switch = current()
    except KillSwitchUnavailable:
        kill_switch = None
    if kill_switch is not None:
        try:
            closer = _closer(proc, kill_switch)
            closer.adopt(creator, run_id)
        except Exception:
            closer = creator  # the documents still come; the draft records why it is absent
    closer.end_unstarted(handle, outcome, detail, reason=reason, rule_ids=rule_ids, notes=notes)
    return True


def _closer(proc: _Process, kill_switch: Any) -> Orchestrator:
    """The run-time orchestrator that ends unstarted runs (P3-INTr L4): built once per process
    state and kill switch, wired as `start_run` wires a run (L120: its own PermitIssuer, whose
    permits stay single-use and bound to each draft); it never starts a run."""
    global _CLOSER
    with _LOCK:
        cached = _CLOSER
    if cached is not None and cached[0] is proc and cached[1] is kill_switch:
        return cached[2]
    wired = build_orchestrator(
        proc.settings, events=proc.events, index=proc.index, state_store=proc.state_store,
        table=proc.table, kill_flag=kill_switch.flag, kill_switch=kill_switch)
    with _LOCK:
        _CLOSER = (proc, kill_switch, wired)
    return wired


def _creator(proc: _Process) -> Orchestrator:
    """An orchestrator that can only create runs and close unstarted ones: its gate, sandbox
    and forge slots hold refusing placeholders, so it can never run an action."""
    global _ORCHESTRATOR
    with _LOCK:
        if _ORCHESTRATOR is None:
            from sentinel.policy.redactor import Redactor

            _ORCHESTRATOR = Orchestrator.creator(
                config=config_from_settings(proc.settings),
                table=proc.table,
                events=proc.events,
                index=proc.index,
                state_store=proc.state_store,
                # Redaction is not an action: the stop documents of an unstarted run are
                # checked for secrets like every other (P3-14r M5).
                redactor=Redactor.from_settings(proc.settings),
            )
        return _ORCHESTRATOR


_LEDGERS: dict[str, Any] = {}
#: Every registered ramp-limit handler (P4-05r N5). A bound method is held weakly, so a run
#: manager that is gone drops out by itself; any other callable is held as given.
_RAMP_HANDLERS: list[Callable[[], Callable[[], object] | None]] = []
_RAMP_LOCK = threading.Lock()


def register_ramp_limit_handler(handler: Callable[[], object] | None) -> Callable[[], None]:
    """Add a run manager's `note_ramp_limit` to the handlers that every ramp-limit 429 of any run
    of this process calls (L37; L-I22). Every registered handler is called, never only the last
    one registered (P4-05r N5): the provider's limit is shared by all of the process's runs.
    The same handler registered twice is called once. `make_run_manager` registers it. Returns
    the function that removes it; `None` removes every handler."""
    with _RAMP_LOCK:
        if handler is None:
            _RAMP_HANDLERS.clear()
            return lambda: None
        for ref in _RAMP_HANDLERS:
            if ref() == handler:
                return lambda: _remove_ramp_limit_handler(handler)
        if inspect.ismethod(handler):
            _RAMP_HANDLERS.append(weakref.WeakMethod(handler))
        else:
            _RAMP_HANDLERS.append(lambda h=handler: h)
    return lambda: _remove_ramp_limit_handler(handler)


def _remove_ramp_limit_handler(handler: Callable[[], object]) -> None:
    with _RAMP_LOCK:
        _RAMP_HANDLERS[:] = [ref for ref in _RAMP_HANDLERS if ref() not in (None, handler)]


def ramp_limit_handlers() -> tuple[Callable[[], object], ...]:
    """The live registered handlers, in registration order."""
    with _RAMP_LOCK:
        live = [h for h in (ref() for ref in _RAMP_HANDLERS) if h is not None]
        _RAMP_HANDLERS[:] = [ref for ref in _RAMP_HANDLERS if ref() is not None]
    return tuple(live)


def _ramp_limit_signal() -> None:
    for handler in ramp_limit_handlers():
        try:
            handler()
        except Exception:
            pass  # one failing handler never keeps the signal from the others


def process_ledger(settings: Any, *, state_store: Any, events: Any) -> Any:
    """The one `SpendLedger` of this process for this data directory (P4-05 M5). The orchestrator
    of every run reserves through it, and the run manager's recovery settles through it, so both
    see the same instance. Settling is by recorded owner, so even a second instance would never
    touch a live process's reservation (H1)."""
    from sentinel.llm import SpendLedger

    key = str(settings.data_dir)
    with _LOCK:
        if key not in _LEDGERS:
            _LEDGERS[key] = SpendLedger.from_settings(settings, state_store=state_store, sink=events)
        return _LEDGERS[key]


def build_orchestrator(
    settings: Any,
    *,
    events: Any,
    index: Any,
    state_store: Any,
    table: RunTable,
    kill_flag: KillFlag,
    kill_switch: Any,
    ledger: Any = None,
    on_ramp_limit: Callable[[], None] | None = None,
) -> Orchestrator:
    """Production wiring (13 §4 P2-06a "Wiring"; P2-04, P2-05a, P2-06b, P2-06c, P2-09 notes).

    One PermitIssuer per run-time orchestrator (one per started run, one shared for unstarted-run ends; P3-INTr L4): its registry goes to the sandbox, the forge and the write
    tools (L120). The write policy is shared by the gate's engine and V5 (P2-06c). The ledger
    is the one the gate's budget step reserves on (P2-04 note)."""
    from sentinel.hostgit import HostGit
    from sentinel.killswitch.stop_request import host_stop_file
    from sentinel.llm import build_model_client
    from sentinel.policy.approval import ApprovalConfig
    from sentinel.policy.engine import ChangeSetWritePolicy, PolicyEngine
    from sentinel.policy.redactor import Redactor
    from sentinel.sandbox.docker_sandbox import DockerSandbox
    from sentinel.tools.gate import DEFAULT_RESULT_MAX_CHARS, ToolGate
    from sentinel.tools.permits import PermitIssuer
    from sentinel.tools.read_work_item import ReadWorkItemTool

    issuer = PermitIssuer()
    # P4-01 call site 8: POL-06 and POL-07 add the configured extras (add-only, L24).
    write_policy = ChangeSetWritePolicy.from_settings(settings)
    from sentinel.domain.forge import ForgeKind

    # P3-12r M2: the configured forge, required; POL-12 refuses a not_built V6 on GitHub.
    # P4-01 call site 8: POL-12 checks 8 and 9 and POL-20 from the configuration (add-only or
    # lower-only, L24; POL-20 off unless `policy.approval_kinds` names a kind, L-I8).
    kinds = frozenset(settings.policy.approval_kinds)
    engine = PolicyEngine(repos=settings.repos, write_policy=write_policy,
                          forge_kind=ForgeKind(settings.forge.kind),
                          protected_branches=tuple(settings.forge.protected_branches),
                          pr_rate_limit=settings.forge.pr_rate_limit_per_hour,
                          approval=ApprovalConfig(kinds) if kinds else None)
    # The orchestrator's own redactor (V5's POL-10 scan, the stop documents) keeps exact values
    # and provider patterns; the gate's redactor of untrusted tool results also runs the entropy
    # detector (P4-01 call site 4; 04 §6; L-I48: the EventSink keeps its own default).
    redactor = Redactor.from_settings(settings)
    gate_redactor = Redactor.from_settings(settings, entropy=True)
    # P4-02 call sites 1 and 7 (L-I14, L-I28, L-I35): the gate reads the host-level STOP file,
    # denies everything while the kill thread is not alive, and registers each execution with
    # the kill switch's in-flight registry, so a kill report gives every pending call a fate.
    kill_thread_alive = None
    inflight = None
    if kill_switch is not None:
        kill_thread_alive = getattr(kill_switch, "is_alive", None)
        inflight = getattr(kill_switch, "inflight", None)
        if not callable(kill_thread_alive):
            from sentinel.wiring import NotBuiltError

            raise NotBuiltError("the kill switch has no liveness check (L-I14): not wired")
    if ledger is None:
        ledger = process_ledger(settings, state_store=state_store, events=events)
    sandbox = DockerSandbox(settings, permits=issuer.registry, kill_flag=kill_flag)
    # P3-INT: the configured forge; the GitHub forge only with forge.kind = "github", its
    # repository and a token, else this raises and the run ends ERROR (never another forge).
    from sentinel.wiring import make_forge

    forge = make_forge(settings, permits=issuer.registry, events=events, kill_flag=kill_flag)
    git = HostGit(settings.hostgit_state_dir, timeout_s=settings.hostgit.timeout_s)
    repo_tools, workspace = _repo_tools(settings, engine, sandbox, issuer, git)
    tools = {
        ToolName.READ_WORK_ITEM: ReadWorkItemTool(table),
        ToolName.FINISH_STATE: FinishStateTool(),
        **repo_tools,
    }
    result_max_chars = getattr(getattr(settings, "tools", None), "result_max_chars",
                               DEFAULT_RESULT_MAX_CHARS)
    gate = ToolGate(
        events=events,
        permits=issuer,
        kill_flag=kill_flag,
        state_store=state_store,
        stop_file=settings.stop_file,
        budget=ledger,
        run_hooks=table,
        sandbox=sandbox,
        tools=tools,
        engine=engine,
        redactor=gate_redactor,
        result_max_chars=result_max_chars,
        host_stop_file=host_stop_file(settings.host_cache_dir),
        kill_thread_alive=kill_thread_alive,
        inflight=inflight,
    )

    def llm_factory(profile: str, adapter: ModelAdapter | None) -> Any:
        return build_model_client(settings, profile, gate=gate, budget=ledger, sink=events,
                                  wall_remaining=lambda rid: (
                                      table.limits(rid).max_wall_seconds
                                      - table.usage(rid).wall_seconds),
                                  on_ramp_limit=on_ramp_limit,
                                  model_adapter=adapter)

    def register_budget(run_id: str, run_usd: Decimal, day_usd: Decimal) -> None:
        ledger.register_run(run_id, run_usd=run_usd, day_usd=day_usd)

    return Orchestrator(
        config=config_from_settings(settings),
        table=table,
        events=events,
        index=index,
        state_store=state_store,
        kill_flag=kill_flag,
        gate=gate,
        sandbox=sandbox,
        forge=forge,
        workspace=workspace,
        write_policy=write_policy,
        redactor=redactor,
        ledger_reader=index,
        llm_factory=llm_factory,
        register_budget=register_budget,
        kill_switch=kill_switch,
        draft_permits=issuer.registry,
    )


def _repo_tools(
    settings: Any, engine: Any, sandbox: Any, issuer: Any, git: Any
) -> tuple[dict[ToolName, Any], Any]:
    """P2-06b's seven repo tools and the Workspace (P2-06b part 2 constructors). Until P2-06b
    is on `main` this raises NotBuiltError, and `start_run` ends the run ERROR (never a silent
    no-op, 14 L80)."""
    try:
        from sentinel.tools.base import WriteLedger
        from sentinel.tools.git_history import GitHistory
        from sentinel.tools.repo_tools import RepoList, RepoRead, RepoSearch
        from sentinel.tools.run_tests import RunTests
        from sentinel.tools.workspace import GitWorkspace
        from sentinel.tools.write_tools import EditSource, WriteNewTest
    except ImportError as exc:
        from sentinel.wiring import NotBuiltError

        raise NotBuiltError(f"P2-06b repo tools are not on main yet ({exc.name})") from None

    matchers = engine.path_matchers()
    health = sandbox.health_check
    writes = WriteLedger()
    tools_cfg = settings.tools
    repo = next(iter(settings.repos.values()), None)
    test_dir = repo.test_dir if repo is not None else "tests"
    tools: dict[ToolName, Any] = {
        ToolName.REPO_LIST: RepoList(tools_cfg, matchers, health),
        ToolName.REPO_READ: RepoRead(tools_cfg, matchers, health),
        ToolName.REPO_SEARCH: RepoSearch(tools_cfg, matchers, health),
        ToolName.GIT_HISTORY: GitHistory(tools_cfg, matchers, git),
        ToolName.WRITE_NEW_TEST: WriteNewTest(tools_cfg, matchers, health, issuer.registry, git,
                                              test_dir, writes),
        ToolName.EDIT_SOURCE: EditSource(tools_cfg, matchers, health, issuer.registry, writes),
        ToolName.RUN_TESTS: RunTests(sandbox, issuer.registry, matchers, health, git, writes),
    }
    return tools, GitWorkspace(git)
