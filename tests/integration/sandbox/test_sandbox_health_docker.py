# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The health check with the real Docker CLI (P2-05a acceptance (g) and (i); ESC-09; 04
POL-23; 02 ST-14; 13 §2 L68; 14 L119, L155)."""

from __future__ import annotations

import shutil

import pytest

from conftest import FakePermitRegistry, make_real_runner, make_sandbox_settings, write_instance_id
from sentinel.domain.actions import CodeAction
from sentinel.domain.common import new_ulid
from sentinel.domain.policy import binding_for
from sentinel.domain.run import CancellationToken, KillFlag, SandboxLevel
from sentinel.domain.sandbox import PrepareFromRevisionRequest
from sentinel.sandbox.docker_sandbox import DockerSandbox
from sentinel.sandbox.health import REASON_DAEMON_UNREACHABLE
from sentinel.sandbox.sandbox_errors import SandboxUnavailable

# Removed when this branch merges P2-05b: until then the real runner, manager and builder are
# not on the branch, and these tests say so instead of failing (brief A shared section).
pytest.importorskip(
    "sentinel.sandbox.builder", reason="P2-05b (runner, manager, builder) not merged yet"
)


@pytest.mark.skipif(shutil.which("docker") is None, reason="the Docker CLI is not installed")
def test_esc09_unreachable_daemon_refuses_everything(tmp_path, monkeypatch) -> None:
    """The Docker CLI pointed at a daemon that does not exist: not ready, a reason, a level
    other than docker, and every action method refuses with POL-23 and starts nothing."""
    monkeypatch.setenv("DOCKER_HOST", f"unix://{tmp_path}/no-daemon.sock")
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    settings = make_sandbox_settings(tmp_path / "s", docker_call_timeout_s=5.0)
    write_instance_id(settings)
    registry = FakePermitRegistry()
    sandbox = DockerSandbox(
        settings, permits=registry, kill_flag=KillFlag(), runner=make_real_runner(settings)
    )
    report = sandbox.health_check(new_ulid())
    assert not report.ready and report.level is not SandboxLevel.DOCKER
    assert report.reason == REASON_DAEMON_UNREACHABLE
    assert report.run_container_alive is True  # unknown answers alive (L119)
    request = PrepareFromRevisionRequest(run_id=new_ulid(), repo_id="demo", revision="main")
    permit = registry.issue(binding_for(CodeAction.PREPARE_FROM_REVISION, request))
    with pytest.raises(SandboxUnavailable):
        sandbox.prepare_from_revision(request, permit=permit, cancel=CancellationToken())


@pytest.mark.docker
def test_level_docker_with_the_built_image(docker_rig, sandbox_image) -> None:
    report = docker_rig.sandbox.health_check()
    assert report.ready and report.level is SandboxLevel.DOCKER
    assert report.image_id == sandbox_image
    query = docker_rig.sandbox.health_check(new_ulid())
    assert query.run_container_alive is False  # a listing confirmed no container
