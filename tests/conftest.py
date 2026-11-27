# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Shared pytest hooks and fixtures (P2-01; the Docker parts are P2-05a's, 14 L154, L164).

- The `docker` skip hook (05 §1a; 14 L136, L154): a `docker`-marked test is skipped, with the
  printed reason "Docker daemon not available", only when no daemon is reachable. A missing or
  stale image never skips a test: the image fixture builds it, and a failure fails the test.
  The hook only reads: it starts, stops and removes nothing.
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
import subprocess
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from sentinel.config import Settings, load_settings
from sentinel.domain.common import new_instance_id, utc_now
from sentinel.domain.policy import Permit, PermitBinding, PermitRefused, binding_for

DOCKER_SKIP_REASON = "Docker daemon not available"

# The Docker CLI gets these variables only, copied when present (14 §2 L129); never a `.env` name.
_DOCKER_ENV_ALLOWLIST = (
    "PATH",
    "HOME",
    "DOCKER_HOST",
    "DOCKER_CONTEXT",
    "DOCKER_CONFIG",
    "DOCKER_CERT_PATH",
    "DOCKER_TLS_VERIFY",
)
_DOCKER_INFO_TIMEOUT_S = 15
#: The host-wide Docker test lock, below the user's cache directory (L164).
DOCKER_LOCK_NAME = "docker-tests.lock"


@functools.cache
def docker_daemon_available() -> bool:
    """Return True when `docker info` reaches a daemon. Cached for the test session."""
    env = {name: os.environ[name] for name in _DOCKER_ENV_ALLOWLIST if name in os.environ}
    docker = shutil.which("docker", path=env.get("PATH"))
    if docker is None:
        return False
    try:
        result = subprocess.run(
            [docker, "info", "--format", "{{.ServerVersion}}"],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=_DOCKER_INFO_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and bool(result.stdout.strip())


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    # trylast: runs after `-m` deselection, so Docker is asked only if a docker test is selected.
    docker_items = [item for item in items if item.get_closest_marker("docker") is not None]
    if not docker_items or docker_daemon_available():
        return
    skip = pytest.mark.skip(reason=DOCKER_SKIP_REASON)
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


@pytest.fixture(scope="session")
def docker_session(
    tmp_path_factory: pytest.TempPathFactory, pytestconfig: pytest.Config
) -> Iterator[DockerSession]:
    """Hold the host-wide lock for the whole session, then build this session's settings
    with a fresh instance ID; print the ID so the post-suite check can filter on it."""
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
            targeted_timeout_s=60.0,
            suite_timeout_s=60.0,
            lint_timeout_s=60.0,
            docker_call_timeout_s=15.0,
        )
        instance_id = write_instance_id(settings)
        if reporter is not None:
            reporter.write_line(f"docker test session instance ID: {instance_id}")
        yield DockerSession(settings=settings, instance_id=instance_id)
    finally:
        lock.release()
