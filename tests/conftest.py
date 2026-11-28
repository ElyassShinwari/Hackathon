# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Shared pytest hooks and fixtures (P2-01; the Docker parts are P2-05a's, 14 L154, L164).

- The `docker` skip hook (05 §1a; 14 L136, L154): a `docker`-marked test is skipped, with the
  printed reason "Docker daemon not available", only when the sandbox's read-only health check
  reports the daemon unreachable. A missing or stale image never skips a test: the image
  fixture builds it, and a failure fails the test. The hook starts, stops and removes nothing.
- One host-wide file lock for `docker` tests, in the user's cache directory and shared across
  worktrees, so parallel agents and reviewers never run Docker tests at the same time (L164).
- Each test session uses its own temporary data directory with its own instance ID in its
  `instance_id` file; container checks filter by that instance and the session's run IDs, so
  no check ever sees another session's containers (L139, L164, L183).
- The fake permit registry lives only here, in the tests (L120, L157).
"""

from __future__ import annotations

import fcntl
import functools
import json
import os
import secrets
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from sentinel.config import Settings, load_settings
from sentinel.domain.actions import CodeAction, ToolName
from sentinel.domain.common import new_instance_id, new_ulid, utc_now
from sentinel.domain.policy import (
    Permit,
    PermitBinding,
    PermitRefused,
    RefuseAllPermitRegistry,
    binding_for,
)
from sentinel.domain.run import CancellationToken, KillFlag
from sentinel.domain.sandbox import (
    ContainerScope,
    LabelKillReport,
    RunKind,
    SandboxAction,
    SandboxRunRequest,
    SandboxRunResult,
    WorktreeHandle,
)
from sentinel.sandbox.collaborators import DockerCallResult, DockerRunner
from sentinel.sandbox.docker_sandbox import DockerSandbox, make_exempt_sandbox
from sentinel.sandbox.health import docker_skip_reason

DOCKER_SKIP_REASON = "Docker daemon not available"
#: The host-wide Docker test lock, below the user's cache directory (L164).
DOCKER_LOCK_NAME = "docker-tests.lock"


@functools.cache
def docker_skip_decision() -> str | None:
    """The skip reason for `docker` tests, or None to run them, decided by the sandbox's
    read-only health check (14 L154): skip only when the daemon is unreachable. A missing or
    stale image is not a reason; the image fixture builds it and a failure fails the test.

    The hook's Sandbox holds the refuse-all registry (L189 N7, L191) and a throwaway data
    directory; it starts, stops and removes nothing. Cached for the test session."""
    base = Path(tempfile.mkdtemp(prefix="sentinel-skip-hook-"))
    try:
        report = make_exempt_sandbox(make_sandbox_settings(base)).health_check()
    finally:
        shutil.rmtree(base, ignore_errors=True)
    return docker_skip_reason(report)


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    # trylast: runs after `-m` deselection, so Docker is asked only if a docker test is selected.
    docker_items = [item for item in items if item.get_closest_marker("docker") is not None]
    if not docker_items:
        return
    reason = docker_skip_decision()
    if reason is None:
        return
    skip = pytest.mark.skip(reason=reason)
    for item in docker_items:
        item.add_marker(skip)


# --- The host-wide lock for docker tests (14 L164) ---------------------------------------------


def user_cache_dir() -> Path:
    """`$XDG_CACHE_HOME/sentinel`, else `~/.cache/sentinel` (the XDG rule of `config.py`)."""
    value = os.environ.get("XDG_CACHE_HOME")
    base = Path(value) if value and os.path.isabs(value) else Path.home() / ".cache"
    return base / "sentinel"


class HostLock:
    """An exclusive `flock` on one file. Two holders on the same file exclude each other even
    inside one process (each `acquire` opens its own file description)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fd: int | None = None

    def acquire(self, timeout: float | None = None) -> bool:
        """Wait for the lock; False when `timeout` passes first."""
        if self._fd is not None:
            raise RuntimeError("already held")
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if deadline is not None and time.monotonic() >= deadline:
                    os.close(fd)
                    return False
                time.sleep(0.05)
                continue
            self._fd = fd
            return True

    def release(self) -> None:
        if self._fd is None:
            return
        fcntl.flock(self._fd, fcntl.LOCK_UN)
        os.close(self._fd)
        self._fd = None

    @property
    def held(self) -> bool:
        return self._fd is not None


@pytest.fixture
def host_lock_class() -> type[HostLock]:
    """The lock class itself, so a unit test can show that a second holder waits (L164)."""
    return HostLock


# --- Settings for sandbox tests ----------------------------------------------------------------

DEMO_REPO = "demo"


def make_sandbox_settings(base: Path, **sandbox: object) -> Settings:
    """A Settings object in a temporary directory: its own project root, data directory,
    worktree root and home; never the checkout's `.sentinel/` or `.env`."""
    project = base / "project"
    project.mkdir(parents=True)
    worktrees = base / "worktrees"
    worktrees.mkdir(mode=0o700)
    lines = [
        f"data_dir = {json.dumps(str(base / 'data'))}",
        "",
        f"[repos.{DEMO_REPO}]",
        f"source = {json.dumps(str(base / 'source'))}",
        'default_branch = "main"',
        'test_command = "pytest"',
        'lint_command = "ruff check --no-cache ."',
        "",
        "[sandbox]",
        f"worktree_root = {json.dumps(str(worktrees))}",
    ]
    lines += [f"{key} = {json.dumps(value)}" for key, value in sandbox.items()]
    (project / "sentinel.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    settings = load_settings(project, environ={"HOME": str(base / "home")})
    settings.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    return settings


def write_instance_id(settings: Settings, instance_id: str | None = None) -> str:
    value = instance_id or new_instance_id()
    settings.instance_id_file.write_text(value + "\n", encoding="ascii")
    settings.instance_id_file.chmod(0o600)
    return value


@pytest.fixture
def sandbox_settings(tmp_path: Path) -> Settings:
    return make_sandbox_settings(tmp_path / "sandbox")


# --- The fake permit registry (tests only; L120, L157) -----------------------------------------


class FakePermitRegistry:
    """A fake of the P2-02 verify and consume operations: permits are issued for one binding,
    looked up by ID, compared with the consumer's binding and used once."""

    def __init__(self) -> None:
        self._issued: dict[str, PermitBinding] = {}
        self._used: set[str] = set()
        self._lock = threading.Lock()
        self.calls: list[str] = []

    def issue(self, binding: PermitBinding) -> Permit:
        permit_id = secrets.token_hex(16)
        self._issued[permit_id] = binding
        return Permit(permit_id=permit_id, binding=binding, issued_at=utc_now())

    def issue_for(self, action: object, request: object) -> Permit:
        return self.issue(binding_for(action, request))  # type: ignore[arg-type]

    def _check(self, permit: Permit | None, binding: PermitBinding) -> str:
        if permit is None:
            raise PermitRefused("no permit")
        stored = self._issued.get(permit.permit_id)
        if stored is None:
            raise PermitRefused("unknown permit")
        if permit.permit_id in self._used:
            raise PermitRefused("permit already used")
        if stored != binding:
            raise PermitRefused("permit bound to another run, action or request")
        return permit.permit_id

    def verify(self, permit: Permit | None, binding: PermitBinding) -> None:
        self.calls.append("verify")
        with self._lock:
            self._check(permit, binding)

    def consume(self, permit: Permit | None, binding: PermitBinding) -> None:
        self.calls.append("consume")
        with self._lock:
            self._used.add(self._check(permit, binding))


@pytest.fixture
def permit_registry() -> FakePermitRegistry:
    return FakePermitRegistry()


# --- The docker test session (14 L164) ---------------------------------------------------------


@dataclass(frozen=True)
class DockerSession:
    """One test session's own data directory, instance ID and settings (L139, L164, L183)."""

    settings: Settings
    instance_id: str


def make_real_runner(settings: Settings) -> DockerRunner:
    """P2-05b's Docker CLI runner, built exactly as the Sandbox class builds it."""
    from sentinel.sandbox import docker_sandbox

    return docker_sandbox._default_runner(settings)


def _session_sweep(session: DockerSession) -> LabelKillReport:
    """Remove every container of this session's instance; never another instance's (L164)."""
    sandbox = DockerSandbox(
        session.settings,
        permits=RefuseAllPermitRegistry(),
        kill_flag=KillFlag(),
        runner=make_real_runner(session.settings),
    )
    return sandbox.kill_by_label(ContainerScope.INSTANCE)


@pytest.fixture(scope="session")
def docker_session(
    tmp_path_factory: pytest.TempPathFactory, pytestconfig: pytest.Config
) -> Iterator[DockerSession]:
    """Hold the host-wide lock for the whole session, then build this session's settings
    with a fresh instance ID; print the ID so the post-suite check can filter on it. At the
    end, sweep this instance's containers and report anything left."""
    lock = HostLock(user_cache_dir() / DOCKER_LOCK_NAME)
    reporter = pytestconfig.pluginmanager.get_plugin("terminalreporter")
    if not lock.acquire(timeout=0):
        if reporter is not None:
            reporter.write_line(f"waiting for the host-wide docker test lock {lock.path}")
        lock.acquire()
    try:
        base = tmp_path_factory.mktemp("sentinel-docker")
        settings = make_sandbox_settings(
            base,
            pids_limit=128,
            memory_mib=512,
            tmp_tmpfs_mib=64,
            home_tmpfs_mib=16,
            targeted_timeout_s=90.0,
            suite_timeout_s=90.0,
            lint_timeout_s=90.0,
            docker_call_timeout_s=15.0,
        )
        session = DockerSession(settings=settings, instance_id=write_instance_id(settings))
        if reporter is not None:
            reporter.write_line(f"docker test session instance ID: {session.instance_id}")
        yield session
        report = _session_sweep(session)
        if reporter is not None:
            reporter.write_line(
                f"docker test session sweep: removed {len(report.killed)}, "
                f"remaining {len(report.remaining)}"
            )
    finally:
        lock.release()


@pytest.fixture(scope="session")
def sandbox_image(docker_session: DockerSession, pytestconfig: pytest.Config) -> str:
    """Build the sandbox image through `build_image(settings)` (14 L154, L155); a failure
    fails the test, it never skips it."""
    from sentinel.sandbox.builder import build_image  # P2-05b

    image_id = build_image(docker_session.settings)
    reporter = pytestconfig.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None:
        reporter.write_line(f"sandbox image ID: {image_id}")
    return image_id


class RecordingRunner:
    """Wraps the real runner and records each call's verb, so a test can show that no
    container was created or started (K13). Behaviour is unchanged."""

    def __init__(self, inner: DockerRunner) -> None:
        self.inner = inner
        self.verbs: list[str] = []
        self.after_start: Callable[[], None] | None = None

    def call(self, args, *, timeout):  # noqa: ANN001 - the runner seam's signature
        self.verbs.append(args[0])
        return self.inner.call(args, timeout=timeout)

    def start(self, args, *, timeout_s):  # noqa: ANN001
        self.verbs.append(args[0])
        process = self.inner.start(args, timeout_s=timeout_s)
        if self.after_start is not None:
            self.after_start()
        return process


@dataclass
class DockerRig:
    session: DockerSession
    runner: RecordingRunner
    registry: FakePermitRegistry
    flag: KillFlag
    cancel: CancellationToken
    sandbox: DockerSandbox

    def worktree(
        self, files: dict[str, str], *, run_id: str | None = None, open_dirs: bool = False
    ) -> WorktreeHandle:
        """A worktree written by the test under the session's worktree root. With
        `open_dirs`, directories are world-writable, so only the read-only mount can stop a
        write inside the container (ESC-03 isolates that layer)."""
        run_id = run_id or new_ulid()
        # The worktree manager's layout (L126), the only one a launch accepts (P2-12b R1a-06).
        run_dir = self.session.settings.worktree_root / f"sentinel-run-{run_id}"
        run_dir.mkdir(mode=0o700, exist_ok=True)
        root = run_dir / f"wt-rev-{secrets.token_hex(8)}"
        root.mkdir(mode=0o755)
        for rel, text in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            path.chmod(0o644)
        for directory in [root, *(p for p in root.rglob("*") if p.is_dir())]:
            directory.chmod(0o777 if open_dirs else 0o755)
        return WorktreeHandle(
            run_id=run_id,
            repo_id=DEMO_REPO,
            path=str(root),
            git_dir=str(self.session.settings.data_dir / "runs" / run_id / "git"),
            base_commit="b" * 40,
            base_tree="c" * 40,
            checked_out_tree="c" * 40,
        )

    def run(
        self,
        handle: WorktreeHandle,
        node_ids: tuple[str, ...] = (),
        *,
        action: SandboxAction = SandboxAction.RUN_TESTS,
        sandbox: DockerSandbox | None = None,
    ) -> SandboxRunResult:
        kind = {
            SandboxAction.V3_SUITE: RunKind.FULL_SUITE,
            SandboxAction.V4_LINT: RunKind.LINT,
        }.get(action, RunKind.TARGETED_TESTS)
        request = SandboxRunRequest(
            run_id=handle.run_id, action=action, kind=kind, worktree=handle, node_ids=node_ids
        )
        gated = ToolName.RUN_TESTS if action is SandboxAction.RUN_TESTS else CodeAction(action)
        permit = self.registry.issue_for(gated, request)
        return (sandbox or self.sandbox).run(request, permit=permit, cancel=self.cancel)

    def docker(self, *args: str, timeout: float = 60.0) -> DockerCallResult:
        """A test's own Docker call, through the real runner."""
        return self.runner.inner.call(list(args), timeout=timeout)

    def session_containers(self) -> list[str]:
        result = self.docker(
            "ps",
            "--all",
            "--filter",
            f"label=sentinel.instance={self.session.instance_id}",
            "--format",
            "{{.Names}}",
        )
        assert result.ok, result.stderr
        return result.stdout.decode().split()


def make_rig(session: DockerSession, **sandbox_settings: object) -> DockerRig:
    settings = session.settings
    if sandbox_settings:
        settings = settings.model_copy(
            update={"sandbox": settings.sandbox.model_copy(update=sandbox_settings)}
        )
    runner = RecordingRunner(make_real_runner(settings))
    registry = FakePermitRegistry()
    flag = KillFlag()
    sandbox = DockerSandbox(settings, permits=registry, kill_flag=flag, runner=runner)
    return DockerRig(session, runner, registry, flag, CancellationToken(), sandbox)


@pytest.fixture
def docker_rig(docker_session: DockerSession, sandbox_image: str) -> DockerRig:
    return make_rig(docker_session)


@pytest.fixture(autouse=True)
def _fresh_kill_registries(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test gets fresh process-wide kill registries (P4-10a test isolation).

    A kill closes `killswitch.children`'s registries for the life of the process, which is right
    in production: nothing may start after a kill, and a new process starts clean. In one
    pytest process it leaked: after any kill test, every later parse child was refused with
    KillEngaged. Production code is unchanged; only the tests get fresh objects."""
    from sentinel.killswitch import children

    monkeypatch.setattr(children, "_PROCESS_REGISTRY", children.ProcessGroupRegistry())
    monkeypatch.setattr(children, "_HOST_REGISTRY", children.HostProcessRegistry())
