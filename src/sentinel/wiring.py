# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The lead's production factories (14 L142). Only the lead edits this file.

`make_event_sink(settings)` is the only production EventSink factory: P2-03's writer with
P2-06c's redactor (every `.env` value registered, `Settings.redaction_values`) and the audit key
(`Settings.audit_key`), all from the settings object (13 §2 L34, L64). Until P2-03 and P2-06c
landed it raised `NotBuiltError` (kept for other unbuilt pieces): never a silent no-op and never
a test double.

P3-INT adds the Phase 3 run path: the P3-01 intake (`ingest_file`, `ingest_bytes`), the P3-03
run manager with the kill-switch callbacks (`make_run_manager`, `kill_flag_engaged`,
`CancelledRunCloser`, `start_kill_handoff`) and the P3-04 GitHub pieces (`make_forge`,
`make_github_forge`, `make_github_reader`, `make_github_issue_intake`). Nothing here bypasses
the ToolGate: every forge and sandbox effect still needs its gate-issued permit (CL).
"""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable, Iterable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sentinel.audit.chain import SYSTEM_TRACE_ID
from sentinel.audit.writer import EventWriter
from sentinel.config import Settings
from sentinel.domain.policy import RefuseAllPermitRegistry
from sentinel.domain.run import KillFlag
from sentinel.policy.redactor import Redactor
from sentinel.report import hooks as report_hooks
from sentinel.storage.db import Database
from sentinel.storage.index import SqliteIndex
from sentinel.storage.layout import StorageLayout
from sentinel.storage.state import SqliteStateStore

if TYPE_CHECKING:  # the sandbox loads only when a label killer is built (P4-03r M3)
    from sentinel.sandbox.docker_sandbox import DockerSandbox

__all__ = [
    "NotBuiltError",
    "CancelledRunCloser",
    "WiringRefused",
    "github_unusable",
    "ingest_bytes",
    "ingest_file",
    "ingest_text",
    "kill_flag_engaged",
    "make_forge",
    "make_github_forge",
    "make_github_issue_intake",
    "make_github_reader",
    "make_run_manager",
    "start_kill_handoff",
    "make_event_sink",
    "make_label_killer",
    "open_state_store",
    "install_report_hooks",
    "open_trace_reader",
    "trace_path",
]


class NotBuiltError(RuntimeError):
    """A production component that this factory needs is not on `main` yet."""


class WiringRefused(NotBuiltError):
    """A configured component refuses to be built (fail closed), for example the GitHub forge
    without a token. The message is code-written and safe to print (it holds no value)."""


def make_event_sink(settings: Settings) -> EventWriter:
    """The seam `sentinel.domain.seams.MakeEventSink` (14 L142): P2-03's writer with P2-06c's
    redactor (every non-empty `.env` value, from the settings object only) and the audit key.
    The writer refuses a missing or short audit key itself; `sentinel doctor` creates one.

    P4-INT: the fields the event schema marks untrusted also get the entropy detector (16
    L-I48, P4-01 call site 10: `Redactor.redact_untrusted`, same values), every other field the
    exact values and provider patterns only, as before; and each run's blobs count against
    `audit.max_run_blob_bytes` (a planning default; P4-04 M6, L-J7)."""
    layout = StorageLayout(settings.data_dir)
    layout.ensure_dirs()
    redactor = Redactor.from_settings(settings)
    return EventWriter(
        layout=layout,
        audit_key=settings.audit_key,
        redactor=redactor,
        untrusted_redactor=lambda text: redactor.redact_untrusted(text).text,
        busy_timeout_s=settings.storage.busy_timeout_s,
        max_event_bytes=settings.storage.max_event_bytes,
        max_run_blob_bytes=settings.audit.max_run_blob_bytes,
    )


# --- Read-side factories for the CLI (P2-10 seams; 14 L78, L200 item 4) ------------------------


def _database(settings: Settings) -> tuple[StorageLayout, Database]:
    # The data directory may not exist yet on a fresh checkout: create it owner-only (04 §6) so
    # that `stop` can always persist the kill flag and `status` reads a real, empty state.
    layout = StorageLayout(settings.data_dir)
    layout.ensure_dirs()
    return layout, Database(layout.db_path, busy_timeout_s=settings.storage.busy_timeout_s)


def open_state_store(settings: Settings) -> SqliteStateStore:
    """P2-03's StateStore over this data directory (kill record, budget stop, day spend)."""
    _, database = _database(settings)
    return SqliteStateStore(database)


def open_trace_reader(settings: Settings) -> SqliteIndex:
    """P2-03's TraceReader and LedgerReader over this data directory; safe from any process."""
    layout, database = _database(settings)
    return SqliteIndex(database, layout)


def trace_path(settings: Settings, run_id: str | None) -> Path:
    """The JSONL trace file of a run, or the system trace when `run_id` is None."""
    return StorageLayout(settings.data_dir).trace_path(run_id or SYSTEM_TRACE_ID)


# --- Intake into the run (P3-01, P3-03 H5; P3-INT item 1) --------------------------------------


def ingest_file(path: Path, *, repo_id: str, settings: Settings) -> Any:
    """`ingest`'s intake: P3-01's `ingest_path` (receive, then normalise in the parse child).
    The extension picks the adapter; an unsupported format is an item with the
    `unsupported_format` warning, which triage ends NO_ACTION before any model call (L-G13).
    `repo_id` is the operator's trusted binding (L-F5, L-G28)."""
    from sentinel.intake.api import ingest_path

    return ingest_path(path, repo_id=repo_id, settings=settings)


def ingest_text(path: Path, channel: Any, *, repo_id: str, settings: Settings) -> Any:
    """The seam `sentinel.domain.seams.IngestText` (`SEAM_PATHS["ingest_text"]`): the P3-01
    intake through `ingest_file`. The channel is decided by the extension (never sniffed); a
    `channel` that disagrees with it is refused before anything is read, so no caller can make
    one format parse as another. A name without a known extension is `unsupported`."""
    from sentinel.domain.workitem import Channel
    from sentinel.intake.receive import channel_for_name
    from sentinel.intake.text import IngestRefused

    found = channel_for_name(Path(path).name)
    expected = found[0] if found is not None else Channel.UNSUPPORTED
    if Channel(channel) is not expected:
        raise IngestRefused("the channel does not match the file's extension; refused")
    return ingest_file(path, repo_id=repo_id, settings=settings)


def ingest_bytes(data: bytes, name: str, *, repo_id: str, settings: Settings) -> Any:
    """The inbox watcher's intake (P3-03 H5): the bytes the watcher read from its own checked
    descriptor, never a path. `name` is metadata: it picks the adapter by extension only."""
    from sentinel.intake.api import normalise
    from sentinel.intake.receive import receive_bytes

    return normalise(receive_bytes(data, settings, name=name), repo_id=repo_id, settings=settings)


# --- The run manager and the kill switch (P3-03 M5, M7, N1, H2; P3-INT items 1, 2, 7) -----------


def kill_flag_engaged() -> bool:
    """`Deps.process_flag` (P3-03 H2): the armed kill switch's in-process flag, which never
    clears in a process. Not armed raises, which the manager counts as engaged (fail closed):
    nothing is admitted in a process without a kill switch."""
    from sentinel.killswitch import current

    return current().flag.is_engaged()


#: Why a run the manager cancelled never started (its report says it).
HELD_DETAIL = (
    "queued when the kill switch engaged; never started (KS-I5). Re-submit it explicitly "
    "after the rearm"
)


class CancelledRunCloser:
    """`Deps.on_cancelled` (P3-03 M5, N1; 15 L-G7; 16 L-I38): every QUEUED run the manager marked
    CANCELLED because of a kill gets its terminal records here and is never started.

    One writer per run: only the manager transaction that set the item CANCELLED hands its run
    ID out, so each ID arrives once. A run this process created goes through the orchestrator's
    own unstarted-run path (`entry.cancel_unstarted`, under its terminal lock). A run whose
    creating process is gone gets the same records in the same order as `TerminalWriter.end`
    (transition, outcome CANCELLED ST-12 POL-18, report, `report.written`, `trace.closed`, saved
    run). A run that is not QUEUED in the index (ended, or started, which the kill path owns) is
    left alone. Never raises into the manager."""

    def __init__(
        self,
        *,
        events: Any,
        index: Any,
        report_dir: Path,
        cancel_unstarted: Callable[[str, str], bool] | None = None,
        on_closed: Iterable[Callable[[str], None]] = (),
    ) -> None:
        self._events = events
        self._index = index
        self._report_dir = Path(report_dir)
        self._cancel_unstarted = cancel_unstarted
        self._on_closed = tuple(on_closed)
        self._lock = threading.Lock()
        #: Run IDs this closer ended CANCELLED (tests, status).
        self.closed: list[str] = []

    def __call__(self, run_ids: tuple[str, ...]) -> None:
        for run_id in run_ids:
            try:
                self._close(run_id)
            except Exception:
                continue  # the next ID still closes; the manager keeps its CANCELLED row

    def _close(self, run_id: str) -> None:
        from sentinel.domain.run import RunState

        with self._lock:
            run = self._index.read_run(run_id)
            if run is None or run.state is not RunState.QUEUED:
                return
            done = self._cancel_unstarted is not None and self._cancel_unstarted(
                run_id, HELD_DETAIL
            )
            if not done:
                self._write_records(run)
            self.closed.append(run_id)
        for hook in self._on_closed:
            with contextlib.suppress(Exception):
                hook(run.work_item_id)

    def _write_records(self, run: Any) -> None:
        from sentinel.domain.common import Actor, Provenance, utc_now
        from sentinel.domain.events import (
            EventDraft,
            EventScope,
            EventType,
            RunOutcomeData,
            StateTransitionData,
        )
        from sentinel.domain.run import Outcome, ReasonCode, Run, RunState
        from sentinel.orchestrator.report import (
            ReportFacts,
            render_report,
            report_ref,
            write_report,
        )

        def write(etype: EventType, state: RunState, summary: str, data: dict[str, Any]) -> None:
            self._events.write(EventDraft(
                scope=EventScope.RUN, run_id=run.id, type=etype, state=state,
                actor=Actor.SYSTEM, summary=summary, data=data))

        write(EventType.STATE_TRANSITION, run.state, f"{run.state.value} -> ENDED: kill switch",
              StateTransitionData(from_state=run.state, to_state=RunState.ENDED,
                                  guard="kill switch (ST-12)").model_dump(mode="json"))
        write(EventType.RUN_OUTCOME, RunState.ENDED, "run CANCELLED by the kill switch (ST-12)",
              RunOutcomeData(outcome=Outcome.CANCELLED, reason=ReasonCode.ST_12,
                             rule_ids=("POL-18",)).model_dump(mode="json"))
        now = utc_now()
        ended = Run.model_validate({
            **run.model_dump(), "state": RunState.ENDED, "outcome": Outcome.CANCELLED,
            "reason": ReasonCode.ST_12, "ended_at": now, "updated_at": now})
        text = render_report(ReportFacts(
            run=ended, provenance=Provenance.SCRIPTED if run.scripted else Provenance.LIVE,
            rule_ids=("POL-18",), detail=HELD_DETAIL, evidence=(), flags=tuple(run.flags),
            notes=("closed by the run manager's kill hand-off: its creating process is gone",)))
        with contextlib.suppress(FileExistsError):
            path, digest = write_report(self._report_dir, run.id, text)
            write(EventType.REPORT_WRITTEN, RunState.ENDED, "report written (CANCELLED)",
                  {"path": report_ref(path), "sha256": digest,
                   "outcome": Outcome.CANCELLED.value})
        self._events.close_run(run.id, Outcome.CANCELLED)
        self._index.save_run(ended)


def make_run_manager(
    settings: Settings,
    *,
    create_run: Callable[..., Any],
    start_run: Callable[[Any], Any],
    state_store: Any,
    events: Any = None,
    index: Any = None,
    cancel_unstarted: Callable[[str, str], bool] | None = None,
    end_unstarted: Callable[..., bool] | None = None,
    on_finished: Iterable[Callable[[str], None]] = (),
    process_flag: Callable[[], bool] = kill_flag_engaged,
) -> Any:
    """P3-03's RunManager over this data directory, with the lead's configuration (P3-03 M7:
    the daily cap is `settings.host_day_usd`, never absent) and the kill-switch callbacks:
    `process_flag` (admission blocked while the kill is engaged) and `on_cancelled` (every run
    cancelled by a kill is closed CANCELLED and never started). `on_finished` hooks get the
    work-item ID when an item leaves the queue, after its run ended or was cancelled (the
    GitHub intake's `mark_done`, P3-04b L8). `end_unstarted` (`entry.end_unstarted_run`) routes
    the manager's own stops of an unstarted run of this process, the ST-02 duplicate, through
    the orchestrator's stop documents and gated drafts (P3-14r M5(b))."""
    from sentinel.orchestrator.manager import Deps, ManagerConfig, RunManager, TerminalWriter

    events = events if events is not None else make_event_sink(settings)
    index = index if index is not None else open_trace_reader(settings)
    report_dir = settings.data_dir / "reports"
    finished = tuple(on_finished)

    def start(handle: Any) -> Any:
        try:
            return start_run(handle)
        finally:
            for hook in finished:
                with contextlib.suppress(Exception):
                    hook(handle.work_item_id)

    closer = CancelledRunCloser(events=events, index=index, report_dir=report_dir,
                                cancel_unstarted=cancel_unstarted, on_closed=finished)
    cfg = settings.manager
    config = ManagerConfig(
        max_concurrency=cfg.max_concurrency,
        max_queue=cfg.max_queue,
        max_queue_per_sender=cfg.max_queue_per_sender,
        max_queue_per_channel=cfg.max_queue_per_channel,
        max_duplicate_records=settings.intake.max_duplicate_records,
        day_cap_usd=settings.host_day_usd,
        recover_interval_s=cfg.recover_interval_s,
    )
    from sentinel.orchestrator.entry import process_ledger, register_ramp_limit_handler

    ledger = process_ledger(settings, state_store=state_store, events=events)
    deps = Deps(
        create_run=create_run,
        start_run=start if finished else start_run,
        state_store=state_store,
        stop_file=settings.stop_file,
        writer=TerminalWriter(events=events, index=index, report_dir=report_dir,
                              unstarted=end_unstarted),
        process_flag=process_flag,
        on_cancelled=closer,
        ledger=index,
        settle_reservations=ledger.settle_orphaned_reservations,
        unattributed_reservations=ledger.unattributed_reservations,
        keep_worktree_on_failure=settings.sandbox.keep_worktree_on_failure,
    )
    manager = RunManager(settings.data_dir, deps, config)
    register_ramp_limit_handler(manager.note_ramp_limit)  # a ramp-limit 429 halves concurrency
    return manager


def start_kill_handoff(manager: Any, kill_switch: Any) -> threading.Thread:
    """The kill thread's queued-item step (16 L-I38; P3-03 M5), driven by the kill switch's own
    state from outside `killswitch/`: once the kill path has run, every QUEUED item (and every
    first item still PENDING) is CANCELLED through `cancel_queued()`, its run closed through
    the manager's `on_cancelled`, and the IDs are listed in one `manager.skipped` system event.
    Admission is already blocked from the kill's step 1 by `process_flag`. A daemon thread that
    ends after the hand-off; a process that ends normally simply exits."""
    from sentinel.domain.events import EventType, ManagerSkippedData

    def run() -> None:
        kill_switch.wait_done()
        ids = manager.cancel_queued()
        if not ids:
            return
        manager.system_event(EventType.MANAGER_SKIPPED,
                             f"manager: {len(ids)} queued run(s) cancelled by the kill switch",
                             ManagerSkippedData, reason="kill_cancelled_queued",
                             cancelled_queued_runs=ids)
        on_cancelled = manager.deps.on_cancelled
        if on_cancelled is not None:
            on_cancelled(ids)

    thread = threading.Thread(target=run, name="sentinel-kill-queue", daemon=True)
    thread.start()
    return thread


# --- GitHub (P3-04; 00 §7 H3; P3-INT items 4, 7) ------------------------------------------------


def github_unusable(settings: Settings) -> str | None:
    """Why GitHub may not be used, or None. Never by default: `forge.kind = "github"`,
    `github.repo_id` and `github.owner_repo` set, and a non-empty `GITHUB_TOKEN` (H3)."""
    if settings.forge.kind != "github":
        return 'forge.kind is not "github"'
    if settings.github.repo_id is None or settings.github.owner_repo is None:
        return "github.repo_id or github.owner_repo is not set"
    token = settings.github_token
    if token is None or not token.get_secret_value():
        return "no GITHUB_TOKEN in .env"
    return None


def _github_api(settings: Settings) -> Any:
    from sentinel.forge.github_api import GithubApi

    reason = github_unusable(settings)
    if reason is not None:
        raise WiringRefused(f"GitHub is not used: {reason}")
    return GithubApi(owner_repo=settings.github.owner_repo or "", token=settings.github_token,
                     timeout_s=settings.github.api_timeout_s)


class GetOnlyReader:
    """The issue intake's request object (P3-04r M6; P3-INTr L3): only `request` with GET and
    `owner_repo`, over its own `GithubApi` instance (never the forge's). It has no `_request`
    and no PR writer, so the allowlisted POST is not reachable through it."""

    __slots__ = ("__api",)

    def __init__(self, api: Any) -> None:
        self.__api = api

    @property
    def owner_repo(self) -> str:
        return str(self.__api.owner_repo)

    def request(self, method: str, path: str, *, query: Any = None,
                json_body: Any = None) -> Any:
        from sentinel.forge.github_api import GithubRequestRefused

        if method != "GET":
            raise GithubRequestRefused("this request object is read-only")
        return self.__api.request(method, path, query=query, json_body=json_body)


def make_github_reader(settings: Settings) -> Any:
    """The GET-only request object for the issue intake (P3-04r M6): a `GetOnlyReader` over its
    own `GithubApi`, never the forge's; no `PullRequestWriter` is ever built over it."""
    return GetOnlyReader(_github_api(settings))


def make_github_forge(settings: Settings, *, permits: Any, events: Any, kill_flag: Any) -> Any:
    """P3-04a's GitHub forge for the one configured repository: permits from the run's issuer
    (every effect needs a gate-issued single-use permit), its own `GithubApi` (the only object
    that builds the PR writer), the token pusher and the PR rate limit `github.max_prs_per_hour`
    (P3-04r M7). Refuses unless `github_unusable(settings)` is None."""
    from sentinel.forge.github import GithubForge
    from sentinel.forge.github_git import TokenPusher
    from sentinel.hostgit import HostGit

    api = _github_api(settings)
    runner = HostGit(settings.hostgit_state_dir, timeout_s=settings.hostgit.timeout_s)
    push_runner = HostGit(settings.hostgit_state_dir / "push-https",
                          timeout_s=settings.forge.push_timeout_s)
    return GithubForge(
        git=runner,
        pusher=TokenPusher(push_runner, settings.github_token),
        api=api,
        permits=permits,
        events=events,
        kill_flag=kill_flag,
        repo_id=settings.github.repo_id or "",
        forge_dir=settings.forge_dir,
        records_dir=settings.data_dir / "prs",
        source_for=settings.repo_source,
        default_branch_for=lambda repo_id: settings.repo(repo_id).default_branch,
        max_prs_per_hour=settings.github.max_prs_per_hour,
    )


def make_forge(settings: Settings, *, permits: Any, events: Any, kill_flag: Any) -> Any:
    """The run's forge: the local forge unless the configuration says `forge.kind = "github"`;
    then the GitHub forge, which refuses to be built without its repository and token (fail
    closed: the run ends ERROR, it never falls back to another forge)."""
    if settings.forge.kind == "github":
        return make_github_forge(settings, permits=permits, events=events, kill_flag=kill_flag)
    from sentinel.forge import make_local_forge

    return make_local_forge(settings, permits=permits, events=events, kill_flag=kill_flag)


def make_github_issue_intake(settings: Settings, *, events: Any) -> Any:
    """P3-04b's issue intake for the configured repository: the GET-only reader, the POL-26
    policy from `[github.intake]` and `refusal_sink = system_event_sink(events)` (typed
    `intake.refused` SYSTEM events). Refuses unless GitHub is usable and a maintainer list is
    set (an empty list authorises nobody)."""
    from sentinel.intake.github_issues import GithubIssueIntake, IntakePolicy, system_event_sink

    cfg = settings.github.intake
    reason = github_unusable(settings)
    if reason is not None:
        raise WiringRefused(f"GitHub is not used: {reason}")
    if not cfg.maintainers:
        raise WiringRefused("the GitHub issue intake needs github.intake.maintainers")
    reader = make_github_reader(settings)
    policy = IntakePolicy(
        maintainers=frozenset(cfg.maintainers),
        authors=frozenset(cfg.authors),
        label=cfg.label,
        per_sender_per_hour=cfg.per_sender_per_hour,
        per_sender_per_day=cfg.per_sender_per_day,
        queue_depth=cfg.queue_depth,
        page_size=cfg.page_size,
        max_issue_pages=cfg.max_issue_pages,
        max_event_pages=cfg.max_event_pages,
    )
    return GithubIssueIntake(api=reader, repo_id=settings.github.repo_id or "", policy=policy,
                             settings=settings, refusal_sink=system_event_sink(events))


# --- The kill switch's container killer (P2-16 request; 14 L189 N7, L191, L207) ------------------


def make_label_killer(settings: Settings, *, kill_flag: KillFlag) -> DockerSandbox:
    """P2-05a's DockerSandbox with the real, empty refuse-all permit registry: the kill path may
    call only the permit-exempt `kill_by_label` (and the health check); every action method
    refuses (L18, L157). `kill_flag` is the kill switch's own process flag."""
    from sentinel.sandbox.docker_sandbox import DockerSandbox  # lazy: see the import block

    return DockerSandbox(settings, permits=RefuseAllPermitRegistry(), kill_flag=kill_flag)


# --- The report hooks (P3-14; 15 L-G14, L-G31) -------------------------------------------------


def install_report_hooks(settings: Settings) -> report_hooks.Checks:
    """Install the secret scan of the sanitiser's step 7 from the run's own redactor (every
    non-empty `.env` value registered, plus the provider token shapes). P3-02's flagged-span
    and free-text checks are left exactly as installed. Returns the previous checks."""
    scan = report_hooks.secret_scan_from_redactor(Redactor.from_settings(settings))
    return report_hooks.install(replace(report_hooks.current(), secret_scan=scan))


# --- The runner start: the one startup sequence (P4-INT D; 16 L-I10, L-I11, L-I39, L-I50) -------


def reaped_for_run(run_id: str, reaped: Iterable[str]) -> tuple[str, ...]:
    """The containers of one run among a startup sweep's names (`sentinel-<run ULID, lower
    case>-<8 hex>`, `sandbox.launch.CONTAINER_NAME_RE`): each run's recovery report lists only
    its own containers, never another run's (P4-05 L7)."""
    prefix = f"sentinel-{run_id.lower()}-"
    return tuple(name for name in reaped if isinstance(name, str) and name.startswith(prefix))


class ManagerStartupRuns:
    """The reconciler's `StartupRuns` (`killswitch.reconciler`, L-I50) over the run manager and
    this data directory's run index (P4-INT D). The reconciler is then the one caller of the
    recovery at startup (L-I10, L-I39):

    - `open_runs()`: every run without a terminal outcome. Admitted means the manager holds an
      ACTIVE item for it (its POL-19 claim) or the run record is past QUEUED (15 L-G29). A run
      whose manager item is ACTIVE but whose record already ended is left to the manager's
      sweep (only its item row is stale, L3);
    - `recover_interrupted(run_id, reaped)`: the manager's `recover_run` with only that run's
      containers (P4-05 `recovery.recover_interrupted`; the claim is freed); a live owner or an
      unwritten record raises, and the runner refuses work;
    - `cancel_queued_run(run_id)`: exactly that one queued run (P4-02r L11), never every item.
    """

    def __init__(self, manager: Any, index: Any) -> None:
        self._manager = manager
        self._index = index

    def open_runs(self) -> tuple[Any, ...]:
        from sentinel.domain.run import RunState
        from sentinel.killswitch.reconciler import OpenRun

        active = {item.run_id for item in self._manager.store.items("ACTIVE") if item.run_id}
        queued = {item.run_id for item in self._manager.store.items("QUEUED") if item.run_id}
        runs = tuple(self._index.list_runs())
        found: dict[str, Any] = {}
        for run in runs:
            if run.outcome is not None or run.state is RunState.ENDED:
                continue
            admitted = run.id in active or run.state is not RunState.QUEUED
            found[run.id] = OpenRun(run_id=run.id, state=run.state, admitted=admitted)
        listed = {run.id for run in runs}
        for run_id in (active | queued) - listed:
            # A manager item whose run record is not in the index: admitted when ACTIVE.
            found[run_id] = OpenRun(run_id=run_id, state=RunState.QUEUED,
                                    admitted=run_id in active)
        return tuple(found[run_id] for run_id in sorted(found))

    def recover_interrupted(self, run_id: str, reaped: tuple[str, ...]) -> object:
        return self._manager.recover_run(run_id, reaped_for_run(run_id, reaped))

    def cancel_queued_run(self, run_id: str) -> object:
        return self._manager.cancel_queued_run(run_id)


#: The runner start each data directory had in this process: an ok start keeps its runner lock
#: for the life of the process (L-I11). Key: the real path of the data directory.
_RUNNER_STARTS: dict[str, Any] = {}
_RUNNER_STARTS_LOCK = threading.Lock()


def start_runner(
    settings: Settings,
    *,
    manager: Any,
    kill_flag: KillFlag | None = None,
    events: Any = None,
) -> Any:
    """The runner start of `ingest`, `serve --inbox` and `demo` (P4-INT D; 16 L-I10, L-I11,
    L-I39): `killswitch.reconciler.run_startup` before any work is accepted. It takes the data
    directory's runner lock (a second runner raises `RunnerLocked`), reaps this instance's
    labelled containers (`reap_startup`, instance scope only, L-I28), reports IN_DOUBT, keeps a
    persisted kill, recovers the admitted runs a dead process left (INTERRUPTED, never resumed)
    and cancels the queued runs a stop names, then writes `startup.reconciled`.

    Returns the `StartupOutcome`; the caller refuses work unless `outcome.ok`. An ok start keeps
    its lock for the life of the process (held here); a later start on the same data directory
    in this process returns that outcome without reconciling again (one runner, one startup).
    A start that is not ok releases the lock: nothing runs on that directory.
    `kill_flag` is the armed kill switch's flag (default: `killswitch.current().flag`)."""
    import os

    from sentinel.killswitch.reconciler import run_startup
    from sentinel.killswitch.stop_request import host_stop_file

    key = os.path.realpath(settings.data_dir)
    with _RUNNER_STARTS_LOCK:
        held = _RUNNER_STARTS.get(key)
        if held is not None and held.lock.held:
            return held
        if kill_flag is None:
            from sentinel.killswitch import current

            kill_flag = current().flag
        index = open_trace_reader(settings)
        outcome = run_startup(
            data_dir=settings.data_dir,
            reaper=make_label_killer(settings, kill_flag=kill_flag),
            ledger_reader=index,
            state_store=open_state_store(settings),
            event_sink=events if events is not None else make_event_sink(settings),
            runs=ManagerStartupRuns(manager, index),
            stop_file=settings.stop_file,
            host_stop_file=host_stop_file(settings.host_cache_dir),
        )
        if outcome.ok:
            _RUNNER_STARTS[key] = outcome
        else:
            outcome.lock.release()
        return outcome
