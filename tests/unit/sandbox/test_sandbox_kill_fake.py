# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Kill by label and startup reaping against a fake daemon (P2-05a items 6, 7 (j) and (m) in
their unit form; 13 §2 L18, L29; 14 L139, L193). Only labelled containers are ever touched."""

from __future__ import annotations

import threading

import pytest
from sandbox_fakes import OTHER_RUN_ID, RUN_ID, FakeDocker

from sentinel.domain.policy import RefuseAllPermitRegistry
from sentinel.domain.run import KillFlag
from sentinel.domain.sandbox import ContainerScope
from sentinel.sandbox.docker_sandbox import DockerSandbox
from sentinel.sandbox.labels import label_filters
from sentinel.sandbox.sandbox_errors import InstanceIdUnavailable, ReapUnconfirmed

OTHER_INSTANCE = "a" * 32


@pytest.fixture
def setup(tmp_path):
    from conftest import make_sandbox_settings, write_instance_id

    settings = make_sandbox_settings(tmp_path / "s", docker_call_timeout_s=1.0)
    instance = write_instance_id(settings)
    docker = FakeDocker()
    sandbox = DockerSandbox(
        settings,
        permits=RefuseAllPermitRegistry(),  # exempt methods only (L189 N7, L191)
        kill_flag=KillFlag(),
        runner=docker,
        worktrees=object(),  # type: ignore[arg-type]  # never reached by exempt methods
    )
    ours = {"sentinel.run": RUN_ID, "sentinel.instance": instance}
    docker.add_container("ours-running", ours, "running")
    docker.add_container("ours-created", ours, "created")
    docker.add_container("ours-exited", ours, "exited")
    docker.add_container(
        "ours-other-run", {"sentinel.run": OTHER_RUN_ID, "sentinel.instance": instance}
    )
    docker.add_container(
        "theirs-sentinel", {"sentinel.run": OTHER_RUN_ID, "sentinel.instance": OTHER_INSTANCE}
    )
    docker.add_container("postgres", {"com.example": "x"})  # someone else's workload
    docker.add_container("n8n", {})
    return settings, instance, docker, sandbox


def test_run_scope_kills_only_that_run_of_this_instance(setup) -> None:
    _, _, docker, sandbox = setup
    report = sandbox.kill_by_label(ContainerScope.RUN, RUN_ID)
    assert set(report.killed) == {"ours-running", "ours-created", "ours-exited"}
    assert report.remaining == ()
    assert report.duration_seconds >= 0
    assert docker.names() == {"ours-other-run", "theirs-sentinel", "postgres", "n8n"}


def test_instance_scope_leaves_other_instances_alone(setup) -> None:
    _, _, docker, sandbox = setup
    report = sandbox.kill_by_label(ContainerScope.INSTANCE)
    assert set(report.killed) == {"ours-running", "ours-created", "ours-exited", "ours-other-run"}
    assert docker.names() == {"theirs-sentinel", "postgres", "n8n"}


def test_all_instances_scope_kills_every_sentinel_container_and_nothing_else(setup) -> None:
    _, _, docker, sandbox = setup
    report = sandbox.kill_by_label(ContainerScope.ALL_INSTANCES)
    assert "theirs-sentinel" in report.killed
    assert docker.names() == {"postgres", "n8n"}  # L193: never an unlabelled workload
    for rm in docker.commands("rm"):
        assert all(len(arg) == 64 for arg in rm[2:])  # by ID from a labelled listing only


def test_reap_startup_is_the_instance_sweep(setup) -> None:
    _, _, docker, sandbox = setup
    report = sandbox.reap_startup()
    assert report.scope is ContainerScope.INSTANCE
    assert set(report.killed) == {"ours-running", "ours-created", "ours-exited", "ours-other-run"}
    assert "theirs-sentinel" in docker.names()


def test_kill_is_idempotent_and_thread_safe(setup) -> None:
    _, _, docker, sandbox = setup
    reports = []
    threads = [
        threading.Thread(
            target=lambda: reports.append(sandbox.kill_by_label(ContainerScope.RUN, RUN_ID))
        )
        for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    killed = [name for report in reports for name in report.killed]
    assert set(killed) <= {"ours-running", "ours-created", "ours-exited"}
    assert all(report.remaining == () for report in reports)
    again = sandbox.kill_by_label(ContainerScope.RUN, RUN_ID)
    assert again.killed == () and again.remaining == ()


def test_unreachable_daemon_raises_instead_of_reporting_success(setup) -> None:
    _, _, docker, sandbox = setup
    docker.daemon_up = False
    with pytest.raises(ReapUnconfirmed):
        sandbox.kill_by_label(ContainerScope.RUN, RUN_ID)


def test_run_scope_without_instance_id_still_kills_the_run(setup) -> None:
    settings, _, docker, _ = setup
    settings.instance_id_file.unlink()
    fresh = DockerSandbox(
        settings,
        permits=RefuseAllPermitRegistry(),
        kill_flag=KillFlag(),
        runner=docker,
        worktrees=object(),  # type: ignore[arg-type]
    )
    report = fresh.kill_by_label(ContainerScope.RUN, RUN_ID)
    assert set(report.killed) == {"ours-running", "ours-created", "ours-exited"}
    with pytest.raises(InstanceIdUnavailable):
        fresh.kill_by_label(ContainerScope.INSTANCE)
    with pytest.raises(InstanceIdUnavailable):
        fresh.reap_startup()


def test_scope_arguments_are_checked(setup) -> None:
    _, _, _, sandbox = setup
    with pytest.raises(ValueError):
        sandbox.kill_by_label(ContainerScope.RUN)  # no run ID
    with pytest.raises(ValueError):
        sandbox.kill_by_label(ContainerScope.RUN, "not-a-ulid --all")
    with pytest.raises(ValueError):
        sandbox.kill_by_label(ContainerScope.INSTANCE, RUN_ID)


def test_every_filter_requires_the_sentinel_run_label() -> None:
    instance = "b" * 32
    for scope, run_id in (
        (ContainerScope.RUN, RUN_ID),
        (ContainerScope.INSTANCE, None),
        (ContainerScope.ALL_INSTANCES, None),
    ):
        filters = label_filters(scope, run_id=run_id, instance_id=instance)
        assert any(f.startswith("label=sentinel.run") for f in filters)
