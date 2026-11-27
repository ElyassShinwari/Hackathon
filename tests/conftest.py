# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Shared pytest hooks.

The `docker` skip hook (05 §1a; 14 §2 L136): a `docker`-marked test is skipped, with the
printed reason "Docker daemon not available", only when `docker info` cannot reach a daemon.
It is never passed in silence. P2-05a later replaces the check with the sandbox's read-only
health check (14 §2 L154). The hook only reads: it starts, stops and removes nothing.
"""

from __future__ import annotations

import functools
import os
import shutil
import subprocess

import pytest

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
    # trylast: runs after `-m` deselection, so `docker info` runs only if a docker test is selected.
    docker_items = [item for item in items if item.get_closest_marker("docker") is not None]
    if not docker_items or docker_daemon_available():
        return
    skip = pytest.mark.skip(reason=DOCKER_SKIP_REASON)
    for item in docker_items:
        item.add_marker(skip)
