# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The read-only health check and its run query against a fake daemon (P2-05a acceptance (i)
and the unit form of (g); 13 §2 L18, L68; 14 L119, L155, L165)."""

from __future__ import annotations

import threading

import pytest
from sandbox_fakes import IMAGE_ID, RUN_ID, Behaviour, FakeDocker, FakeWorktrees, run_request

from sentinel.domain.actions import ToolName
from sentinel.domain.policy import RefuseAllPermitRegistry
from sentinel.domain.run import CancellationToken, KillFlag, SandboxLevel
from sentinel.sandbox.docker_sandbox import DockerSandbox
from sentinel.sandbox.health import (
    REASON_DAEMON_UNREACHABLE,
    REASON_IMAGE_MISSING,
    REASON_SECCOMP,
    seccomp_in_force,
)
from sentinel.sandbox.image_id import read_image_id

READ_ONLY_VERBS = {"version", "info", "image", "ps"}


@pytest.fixture
def setup(tmp_path):
    from conftest import make_sandbox_settings, write_instance_id

    settings = make_sandbox_settings(tmp_path / "s", docker_call_timeout_s=1.0)
    instance = write_instance_id(settings)
    settings.sandbox_image_id_file.parent.mkdir(parents=True)
    settings.sandbox_image_id_file.write_text(IMAGE_ID + "\n")
    docker = FakeDocker()
    sandbox = DockerSandbox(
        settings,
        permits=RefuseAllPermitRegistry(),
        kill_flag=KillFlag(),
        runner=docker,
        worktrees=FakeWorktrees(settings),
    )
    return settings, instance, docker, sandbox


def test_level_docker_when_all_is_well(setup) -> None:
    _, _, docker, sandbox = setup
    report = sandbox.health_check()
    assert report.ready and report.level is SandboxLevel.DOCKER
    assert report.reason is None and report.image_id == IMAGE_ID
    assert report.run_container_alive is None
    assert {call[0] for call in docker.calls} <= READ_ONLY_VERBS  # never starts or writes


def test_unreachable_daemon(setup) -> None:
    _, _, docker, sandbox = setup
    docker.daemon_up = False
    report = sandbox.health_check()
    assert not report.ready and report.level is SandboxLevel.NONE
    assert report.reason == REASON_DAEMON_UNREACHABLE


@pytest.mark.parametrize(
    "content",
    [None, "", "sha256:short", IMAGE_ID.upper(), IMAGE_ID + "\n\n", "x" * 400, "python:3.12"],
)
def test_missing_or_malformed_image_id_file(setup, content) -> None:
    settings, _, _, sandbox = setup
    path = settings.sandbox_image_id_file
    path.unlink()
    if content is not None:
        path.write_text(content)
    report = sandbox.health_check()
    assert not report.ready
    assert report.reason.startswith(REASON_IMAGE_MISSING)


def test_absent_image(setup) -> None:
    _, _, docker, sandbox = setup
    docker.image_id = None
    report = sandbox.health_check()
    assert not report.ready and report.reason.startswith(REASON_IMAGE_MISSING)


def test_image_id_file_is_never_followed_through_a_link(setup, tmp_path) -> None:
    settings, _, _, _ = setup
    target = tmp_path / "elsewhere"
    target.write_text(IMAGE_ID)
    settings.sandbox_image_id_file.unlink()
    settings.sandbox_image_id_file.symlink_to(target)
    assert read_image_id(settings.sandbox_image_id_file) is None


# --- The run query (L119) ----------------------------------------------------------------------


def test_run_query_alive_while_a_container_lives_none_once_reaped(setup) -> None:
    _, instance, docker, sandbox = setup
    docker.add_container("c", {"sentinel.run": RUN_ID, "sentinel.instance": instance})
    assert sandbox.health_check(RUN_ID).run_container_alive is True
    docker.containers.clear()
    report = sandbox.health_check(RUN_ID)
    assert report.run_container_alive is False and report.run_id == RUN_ID


def test_run_query_answers_alive_when_unknown(setup) -> None:
    _, _, docker, sandbox = setup
    docker.daemon_up = False
    assert sandbox.health_check(RUN_ID).run_container_alive is True


def test_run_query_answers_alive_while_a_run_is_in_flight(setup, permit_registry) -> None:
    settings, _, docker, _ = setup
    worktrees = FakeWorktrees(settings)
    sandbox = DockerSandbox(
        settings, permits=permit_registry, kill_flag=KillFlag(), runner=docker, worktrees=worktrees
    )
    docker.behaviour = Behaviour(hang=True)
    cancel = CancellationToken()
    request = run_request(worktrees.handle())
    permit = permit_registry.issue_for(ToolName.RUN_TESTS, request)
    results = []
    worker = threading.Thread(
        target=lambda: results.append(sandbox.run(request, permit=permit, cancel=cancel))
    )
    worker.start()
    try:
        for _ in range(100):
            if docker.started:
                break
            threading.Event().wait(0.02)
        assert sandbox.health_check(RUN_ID).run_container_alive is True
    finally:
        cancel.cancel("test over")
        worker.join(timeout=10)
    assert results and results[0].reaped
    assert sandbox.health_check(RUN_ID).run_container_alive is False


def test_run_query_refuses_a_malformed_run_id(setup) -> None:
    _, _, _, sandbox = setup
    with pytest.raises(ValueError):
        sandbox.health_check("--all")


# --- P2-12b R1a-03: the default seccomp profile must be in force --------------------------------


@pytest.mark.parametrize(
    "options",
    [
        None,  # `docker info` failed: unknown, so not ready
        [],
        ["name=apparmor", "name=cgroupns"],
        ["name=seccomp,profile=unconfined", "name=apparmor"],
    ],
)
def test_no_seccomp_in_force_is_not_ready(setup, options) -> None:
    _, _, docker, sandbox = setup
    docker.security_options = options
    report = sandbox.health_check()
    assert not report.ready and report.reason == REASON_SECCOMP


def test_seccomp_option_parsing() -> None:
    assert seccomp_in_force(["name=seccomp,profile=builtin"])
    assert seccomp_in_force(["name=apparmor", "name=seccomp,profile=default", "name=cgroupns"])
    assert seccomp_in_force(["name=seccomp"])  # no profile named: the daemon's default
    assert not seccomp_in_force(["name=seccomp,profile=unconfined"])
    assert not seccomp_in_force(["name=apparmor"])
    assert not seccomp_in_force("name=seccomp")  # not a list
    assert not seccomp_in_force(None)


# --- P2-12b R1b-03: the daemon answers, but the label listing fails ------------------------------


@pytest.mark.parametrize("failure", ["ps_fails", "ps_times_out"])
def test_run_query_answers_alive_when_the_listing_fails(setup, failure) -> None:
    _, _, docker, sandbox = setup
    setattr(docker, failure, True)
    report = sandbox.health_check(RUN_ID)
    assert report.ready  # `docker version` and the image check succeeded
    assert report.run_container_alive is True
