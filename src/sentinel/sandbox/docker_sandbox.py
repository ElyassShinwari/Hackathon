# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`DockerSandbox`, the class that implements the P2-02 Sandbox interface (P2-05a).

Sources: D13; 03 §3.1 step 8, §3.2 "Races", §8; 04 §4.1 step 8, §4.6, POL-18, POL-23, §7;
05 §5a GATE-02, §5b; REG T-07, T-12, T-23; 13 §2 L18, L29, L68; 14 L119-L121, L139, L155,
L157, L158, L187, L189 N7-N8; brief A, P2-05 shared section and P2-05a.

The action-method preamble (shared section; L18, L120, L157), first in each of `run`,
`prepare_from_revision`, `prepare_from_tree` and `release`, before any I/O:

1. consume the permit through the registry, in its one atomic check-and-mark operation, bound
   to this run, this action and the hash of this call's canonical typed request;
2. the health check (POL-23): a failure refuses with the POL-23 error and starts nothing;
3. the kill flag and the run's cancellation token.

Exactly three methods take no permit, and they only stop or inspect: `kill_by_label`,
`reap_startup` and `health_check` (L18). Collaborators are private attributes, so the public
surface is exactly the seven contract methods (GATE-02 walks it with `public_surface`). This
module is the only importer of the worktree manager (L187, L189 N8).

Results are facts, not decisions: this class writes no events and decides no outcome; the
gate, P2-08 and the kill thread log and decide (L27, L58).
"""

from __future__ import annotations

import contextlib
import json
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any, TypeVar

from pydantic import BaseModel

from sentinel.config import ConfigError, Settings
from sentinel.domain.actions import CodeAction, GatedAction, ToolName
from sentinel.domain.policy import (
    Permit,
    PermitRegistry,
    RefuseAllPermitRegistry,
    binding_for,
)
from sentinel.domain.run import CancellationToken, KillFlag
from sentinel.domain.sandbox import (
    CapturedStream,
    ContainerScope,
    HealthReport,
    LabelKillReport,
    PrepareFromRevisionRequest,
    PrepareFromTreeRequest,
    ReleaseRequest,
    RunKind,
    SandboxAction,
    SandboxRunRequest,
    SandboxRunResult,
    WorktreeHandle,
)
from sentinel.sandbox.collaborators import CliRunner, DockerRunner, WorktreeManager
from sentinel.sandbox.health import HealthChecker
from sentinel.sandbox.labels import LabelSweeper, label_filters
from sentinel.sandbox.launch import (
    LaunchLimits,
    check_mount_source,
    command_argv,
    create_argv,
    forbidden_mount_roots,
    new_container_name,
    read_instance_id,
    verify_created,
)
from sentinel.sandbox.sandbox_errors import (
    InstanceIdUnavailable,
    LaunchRefused,
    ReapUnconfirmed,
    SandboxCancelled,
    SandboxUnavailable,
)
from sentinel.sandbox.supervise import supervise

__all__ = ["DockerSandbox", "make_exempt_sandbox"]

_M = TypeVar("_M", bound=BaseModel)

_EMPTY = CapturedStream(head="", tail="", total_bytes=0, truncated=False)

#: Runs with a `run` call in flight in this process, shared by every DockerSandbox object, so
#: a run query on any object answers "alive" for them (L119; P2-12b R1b-09), and commands of
#: one run are serialised: a second concurrent command would be killed by the first one's
#: run-scoped reaping (P2-12b R1b-05).
_RUNS_IN_FLIGHT: set[str] = set()
_RUNS_IN_FLIGHT_LOCK = threading.Lock()


def _validated(model: type[_M], request: object) -> _M:
    """Re-validate a typed request without I/O, so an object built with `model_construct`
    cannot skip the contract's checks (grammars, same-run rules)."""
    if not isinstance(request, model):
        raise TypeError(f"expected a {model.__name__}")
    return model.model_validate(request.model_dump(mode="python"))


def _gated_action(action: SandboxAction) -> GatedAction:
    """The action a sandbox permit is bound to (L157): `run_tests` is a model tool, every
    other sandbox action is code-started."""
    if action is SandboxAction.RUN_TESTS:
        return ToolName.RUN_TESTS
    return CodeAction(action.value)


def _default_runner(settings: Settings) -> DockerRunner:
    """P2-05b's Docker CLI runner (shared section (a)). Without a Docker CLI on the host every
    call fails closed: the health check reports the daemon unreachable (POL-23)."""
    from sentinel.sandbox.dockercli import DockerCli  # P2-05b

    try:
        cli = DockerCli()
    except Exception:  # DockerNotFound: no CLI, so no reachable daemon
        cli = None
    return CliRunner(cli)


def _default_worktrees(settings: Settings) -> WorktreeManager:
    """P2-05b's worktree manager (shared section (b)); only this module imports it (L187,
    L189 N8)."""
    from sentinel.sandbox.worktree import WorktreeManager as Manager  # P2-05b

    return Manager(settings)


class DockerSandbox:
    """The Docker sandbox (D13). Synchronous: callers on the event loop run it in a worker
    thread, so the 2 s heartbeat never stalls (04 §8).

    Constructor arguments:
    - `settings`: the lead's settings object (L34); limits and timeouts come from it.
    - `permits`: the permit registry, required; `src/` has no null or default registry
      (L157). Callers that use only the three exempt methods pass the refuse-all registry
      (L189 N7, L191).
    - `kill_flag`: the process's in-memory kill flag (04 §7 step 1).
    - `runner`, `worktrees`, `test_delay_hook`: test seams, reachable only by constructor
      injection in tests, never through configuration or the environment (05 §2). In
      production the real runner and manager are built here from P2-05b's modules
      (`dockercli.DockerCli` through `CliRunner`, and `worktree.WorktreeManager`).
    """

    def __init__(
        self,
        settings: Settings,
        *,
        permits: PermitRegistry,
        kill_flag: KillFlag,
        runner: DockerRunner | None = None,
        worktrees: WorktreeManager | None = None,
        test_delay_hook: Callable[[], object] | None = None,
    ) -> None:
        if permits is None:
            raise TypeError("a permit registry is required (14 L157)")
        if not isinstance(kill_flag, KillFlag):
            raise TypeError("the process's KillFlag is required")
        self._settings = settings
        self._permits = permits
        self._kill_flag = kill_flag
        self._runner = runner if runner is not None else _default_runner(settings)
        # Built on first use, after a preamble: an exempt-only sandbox (doctor, stop, the
        # reconciler, the skip hook) never builds the manager.
        self._worktrees_given = worktrees
        self._worktrees_built: WorktreeManager | None = None
        self._test_delay_hook = test_delay_hook
        self._call_timeout = settings.sandbox.docker_call_timeout_s
        self._sweeper = LabelSweeper(self._runner, call_timeout_s=self._call_timeout)
        self._health = HealthChecker(
            self._runner,
            self._sweeper,
            image_id_file=settings.sandbox_image_id_file,
            call_timeout_s=self._call_timeout,
        )
        self._limits = LaunchLimits.from_settings(settings.sandbox)
        self._lock = threading.Lock()
        self._instance_id: str | None = None

    # --- Action methods: a gate-issued single-use permit each (GATE-02) --------------------

    def prepare_from_revision(
        self, request: PrepareFromRevisionRequest, *, permit: Permit, cancel: CancellationToken
    ) -> WorktreeHandle:
        request = _validated(PrepareFromRevisionRequest, request)
        self._admit(SandboxAction.PREPARE_FROM_REVISION, request, permit, cancel)
        self._refuse_if_stopping(cancel)
        return self._manager().prepare_from_revision(request, cancel=cancel)

    def prepare_from_tree(
        self, request: PrepareFromTreeRequest, *, permit: Permit, cancel: CancellationToken
    ) -> WorktreeHandle:
        request = _validated(PrepareFromTreeRequest, request)
        self._admit(SandboxAction.PREPARE_FROM_TREE, request, permit, cancel)
        self._refuse_if_stopping(cancel)
        return self._manager().prepare_from_tree(request, cancel=cancel)

    def release(
        self, request: ReleaseRequest, *, permit: Permit, cancel: CancellationToken
    ) -> None:
        request = _validated(ReleaseRequest, request)
        self._admit(SandboxAction.RELEASE, request, permit, cancel)
        self._refuse_if_stopping(cancel)
        # L205: a failed run keeps its worktree when `keep_worktree_on_failure` is set.
        self._manager().release(request.worktree, failed=request.failed)

    def run(
        self, request: SandboxRunRequest, *, permit: Permit, cancel: CancellationToken
    ) -> SandboxRunResult:
        """Run one command in one container; returns only after the container is reaped, or
        records `reaped=False` (L119). Order: 03 §3.2 "Races"; brief A item 6."""
        request = _validated(SandboxRunRequest, request)
        report = self._admit(request.action, request, permit, cancel)  # steps 1 and 2
        started = time.monotonic()
        name = new_container_name(request.run_id)
        with self._tracking(request.run_id):
            # Step 3: the flag and the token, before anything is created.
            if self._stopping(cancel):
                return self._result(request, name, started, cancelled=True, reaped=True)
            image_id = report.image_id
            if image_id is None:  # pragma: no cover - a ready report always carries it
                raise SandboxUnavailable("the health check recorded no image")
            instance_id = self._require_instance_id()
            mount_source = check_mount_source(
                request.worktree.path,
                run_id=request.run_id,
                worktree_root=self._settings.worktree_root,
                forbidden=forbidden_mount_roots(
                    self._settings, docker_socket=getattr(self._runner, "docker_socket", None)
                ),
            )
            try:
                repo = self._settings.repo(request.worktree.repo_id)
            except ConfigError:
                raise LaunchRefused("the repository is not registered") from None
            command = command_argv(request.kind, request.node_ids, repo, request.exclude_paths)
            run_filters = label_filters(
                ContainerScope.RUN, run_id=request.run_id, instance_id=instance_id
            )
            try:
                return self._create_start_supervise(
                    request,
                    cancel,
                    name=name,
                    started=started,
                    image_id=image_id,
                    instance_id=instance_id,
                    mount_source=mount_source,
                    command=command,
                    run_filters=run_filters,
                )
            except BaseException:
                # Whatever failed after creation began, no container of this run is left
                # behind; the error itself is the caller's to record.
                self._reap(run_filters)
                raise

    def _create_start_supervise(
        self,
        request: SandboxRunRequest,
        cancel: CancellationToken,
        *,
        name: str,
        started: float,
        image_id: str,
        instance_id: str,
        mount_source: str,
        command: list[str],
        run_filters: list[str],
    ) -> SandboxRunResult:
        """Steps 4 to 10 of `run`."""
        # Step 4: create, and confirm that every isolation setting holds.
        self._create(
            create_argv(
                name=name,
                run_id=request.run_id,
                instance_id=instance_id,
                image_id=image_id,
                mount_source=mount_source,
                limits=self._limits,
                command=command,
            ),
            name=name,
            run_filters=run_filters,
            expected={
                "run_id": request.run_id,
                "instance_id": instance_id,
                "image_id": image_id,
                "mount_source": mount_source,
            },
        )
        if self._test_delay_hook is not None:
            self._test_delay_hook()  # test-only: the window between creation and start
        # Step 5: the flag and the token again; a set one removes the container unrun.
        if self._stopping(cancel):
            reaped = self._reap(run_filters)
            return self._result(request, name, started, cancelled=True, reaped=reaped)
        # Step 6: start, attached. Step 7 is the supervisor's first check, right after
        # the start: a set flag or token kills the container by this run's label.
        timeout_s = self._timeout_for(request.kind)
        process = self._runner.start(
            ["start", "--attach", name], timeout_s=timeout_s + 3 * self._call_timeout
        )
        outcome = supervise(
            process,
            timeout_s=timeout_s,
            head_bytes=self._settings.sandbox.capture_head_bytes,
            tail_bytes=self._settings.sandbox.capture_tail_bytes,
            should_stop=lambda: self._stopping(cancel),
            wait_for_stop=cancel.wait,
            kill=lambda: self._sweeper.sweep(ContainerScope.RUN, run_filters),
            exit_grace_s=self._call_timeout,
        )
        # Step 10: confirm that no container with this run's label remains.
        reaped = self._reap(run_filters)
        return SandboxRunResult(
            run_id=request.run_id,
            action=request.action,
            exit_code=outcome.exit_code,
            timed_out=outcome.timed_out,
            cancelled=outcome.cancelled,
            killed=outcome.killed,
            reaped=reaped,
            stdout=outcome.stdout,
            stderr=outcome.stderr,
            duration_seconds=time.monotonic() - started,
            container_name=name,
        )

    # --- Permit-exempt methods (13 §2 L18): stop or inspect only ----------------------------

    def kill_by_label(self, scope: ContainerScope, run_id: str | None = None) -> LabelKillReport:
        """Kill and remove every container of one run, of this instance, or (for `sentinel
        stop --all-instances`) every SENTINEL container on the host (L139). Idempotent,
        synchronous, thread-safe and bounded; needs neither the event loop nor the EventSink.
        Raises ReapUnconfirmed when the daemon does not answer, and InstanceIdUnavailable for
        the instance scope without a readable instance ID."""
        scope = ContainerScope(scope)
        instance_id = None if scope is ContainerScope.ALL_INSTANCES else self._known_instance_id()
        if scope is ContainerScope.INSTANCE and instance_id is None:
            raise InstanceIdUnavailable("this instance's ID is not readable")
        filters = label_filters(scope, run_id=run_id, instance_id=instance_id)
        return self._sweeper.sweep(scope, filters)

    def reap_startup(self) -> LabelKillReport:
        """The same sweep for this instance, before work is accepted (03 §3.2 Reconciler; 04 §7
        Startup); other instances' containers are left alone (L139)."""
        return self.kill_by_label(ContainerScope.INSTANCE)

    def health_check(self, run_id: str | None = None) -> HealthReport:
        """Read-only (L18): daemon, recorded image, and for a run ID whether it has a live or
        unreaped container; an unknown state answers alive (L119)."""
        in_flight = False
        if run_id is not None:
            with _RUNS_IN_FLIGHT_LOCK:
                in_flight = run_id in _RUNS_IN_FLIGHT
        return self._health.check(
            run_id, instance_id=self._known_instance_id(), run_in_flight=in_flight
        )

    # --- Internals ----------------------------------------------------------------------

    def _manager(self) -> WorktreeManager:
        """The worktree manager, reached only here, after the preamble (L187, L189 N8)."""
        with self._lock:
            if self._worktrees_built is None:
                self._worktrees_built = (
                    self._worktrees_given
                    if self._worktrees_given is not None
                    else _default_worktrees(self._settings)
                )
            return self._worktrees_built

    def _admit(
        self, action: SandboxAction, request: BaseModel, permit: Permit, cancel: object
    ) -> HealthReport:
        """Preamble steps 1 and 2. Step 1 happens before any I/O."""
        if not isinstance(cancel, CancellationToken):
            raise TypeError("the run's CancellationToken is required")
        self._permits.consume(permit, binding_for(_gated_action(action), request))
        report = self._health.check(instance_id=None)
        if not report.ready:
            raise SandboxUnavailable(report.reason or "the Docker sandbox is not ready")
        return report

    def _stopping(self, cancel: CancellationToken) -> bool:
        return self._kill_flag.is_engaged() or cancel.is_cancelled()

    def _refuse_if_stopping(self, cancel: CancellationToken) -> None:
        """Preamble step 3 for the worktree methods."""
        if self._stopping(cancel):
            raise SandboxCancelled("the kill flag or the run's cancellation token is set")

    @contextlib.contextmanager
    def _tracking(self, run_id: str) -> Iterator[None]:
        """One command per run at a time, process-wide (P2-12b R1b-05, R1b-09)."""
        with _RUNS_IN_FLIGHT_LOCK:
            if run_id in _RUNS_IN_FLIGHT:
                raise LaunchRefused("another command of this run is in flight")
            _RUNS_IN_FLIGHT.add(run_id)
        try:
            yield
        finally:
            with _RUNS_IN_FLIGHT_LOCK:
                _RUNS_IN_FLIGHT.discard(run_id)

    def _known_instance_id(self) -> str | None:
        try:
            return self._require_instance_id()
        except InstanceIdUnavailable:
            return None

    def _require_instance_id(self) -> str:
        """The instance ID from `.sentinel/instance_id` (L139, L183), kept once read so this
        object's launches and kills always agree; without it a launch refuses (L187)."""
        with self._lock:
            if self._instance_id is not None:
                return self._instance_id
        value = read_instance_id(self._settings.instance_id_file)
        with self._lock:
            if self._instance_id is None:
                self._instance_id = value
            return self._instance_id

    def _timeout_for(self, kind: RunKind) -> float:
        sandbox = self._settings.sandbox
        if kind is RunKind.FULL_SUITE:
            return sandbox.suite_timeout_s
        if kind is RunKind.LINT:
            return sandbox.lint_timeout_s
        return sandbox.targeted_timeout_s

    def _reap(self, run_filters: list[str]) -> bool:
        """Remove whatever carries this run's labels and confirm none remains (step 10)."""
        try:
            report = self._sweeper.sweep(ContainerScope.RUN, run_filters)
        except ReapUnconfirmed:
            return False
        return not report.remaining

    def _create(
        self,
        args: list[str],
        *,
        name: str,
        run_filters: list[str],
        expected: dict[str, str],
    ) -> None:
        """Create the container; refuse, after removing it, when creation fails, when Docker
        warns that it dropped a setting, or when the created container lacks one."""
        timeout = self._settings.sandbox.container_start_timeout_s
        result = self._runner.call(args, timeout=timeout)
        stderr = result.stderr.decode("utf-8", errors="replace")
        problem: str | None = None
        if not result.ok:
            problem = "docker create failed or timed out"
        elif "WARNING" in stderr.upper():
            problem = "the host dropped or changed an isolation setting"
        else:
            inspected = self._inspect(name)
            if inspected is None:
                problem = "the created container could not be inspected"
            else:
                missing = verify_created(inspected, limits=self._limits, **expected)
                if missing:
                    problem = "the created container lacks: " + ", ".join(missing)
        if problem is not None:
            self._reap(run_filters)
            raise LaunchRefused(problem, detail=stderr)

    def _inspect(self, name: str) -> dict[str, Any] | None:
        result = self._runner.call(["container", "inspect", name], timeout=self._call_timeout)
        if not result.ok:
            return None
        try:
            parsed = json.loads(result.stdout)
        except ValueError:
            return None
        if not isinstance(parsed, list) or len(parsed) != 1 or not isinstance(parsed[0], dict):
            return None
        return parsed[0]

    def _result(
        self,
        request: SandboxRunRequest,
        name: str,
        started: float,
        *,
        cancelled: bool,
        reaped: bool,
    ) -> SandboxRunResult:
        """The result of a command that never ran: cancelled before its start."""
        return SandboxRunResult(
            run_id=request.run_id,
            action=request.action,
            exit_code=None,
            timed_out=False,
            cancelled=cancelled,
            killed=False,
            reaped=reaped,
            stdout=_EMPTY,
            stderr=_EMPTY,
            duration_seconds=time.monotonic() - started,
            container_name=name,
        )


def make_exempt_sandbox(settings: Settings) -> DockerSandbox:
    """A sandbox for callers that use only the three permit-exempt methods: `doctor`'s health
    check, `stop_request`'s kill by label, the reconciler's startup reaping and the `docker`
    skip hook (14 L189 N7, L191). It holds the real, empty refuse-all registry, so every
    action method refuses; it is never a default for anything that runs code (L157)."""
    return DockerSandbox(settings, permits=RefuseAllPermitRegistry(), kill_flag=KillFlag())
