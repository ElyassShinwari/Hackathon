# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The health check with the real Docker CLI (P2-05a acceptance (g) and (i); ESC-09; 04
POL-23; 02 ST-14; 13 §2 L68; 14 L119, L155)."""

from __future__ import annotations

import shutil

import pytest

from conftest import (
    FakePermitRegistry,
    make_sandbox_settings,
    write_instance_id,
)
from sentinel.domain.actions import CodeAction, ToolName
from sentinel.domain.common import new_ulid
from sentinel.domain.policy import binding_for
from sentinel.domain.run import CancellationToken, KillFlag, SandboxLevel
from sentinel.domain.sandbox import (
    PrepareFromRevisionRequest,
    PrepareFromTreeRequest,
    ReleaseRequest,
    RunKind,
    SandboxAction,
    SandboxRunRequest,
    WorktreeHandle,
)
from sentinel.sandbox.docker_sandbox import DockerSandbox
from sentinel.sandbox.health import REASON_DAEMON_UNREACHABLE
from sentinel.sandbox.sandbox_errors import SandboxUnavailable


def _requests(run_id: str, settings) -> dict:
    run_dir = settings.worktree_root / f"sentinel-run-{run_id}"
    run_dir.mkdir(mode=0o700)
    path = run_dir / "wt-rev-0123456789abcdef"
    path.mkdir()
    handle = WorktreeHandle(
        run_id=run_id,
        repo_id="demo",
        path=str(path),
        git_dir=str(settings.data_dir / "rungit" / f"{run_id}.git"),
        base_commit="b" * 40,
        base_tree="c" * 40,
        checked_out_tree="c" * 40,
    )
    return {
        "run": (
            SandboxRunRequest(
                run_id=run_id,
                action=SandboxAction.RUN_TESTS,
                kind=RunKind.TARGETED_TESTS,
                worktree=handle,
                node_ids=("tests/test_a.py",),
            ),
            ToolName.RUN_TESTS,
        ),
        "prepare_from_revision": (
            PrepareFromRevisionRequest(run_id=run_id, repo_id="demo", revision="main"),
            CodeAction.PREPARE_FROM_REVISION,
        ),
        "prepare_from_tree": (
            PrepareFromTreeRequest(run_id=run_id, repo_id="demo", base=handle, tree_id="e" * 40),
            CodeAction.PREPARE_FROM_TREE,
        ),
        "release": (ReleaseRequest(run_id=run_id, worktree=handle), CodeAction.RELEASE),
    }


@pytest.mark.parametrize("method", ["run", "prepare_from_revision", "prepare_from_tree", "release"])
def test_esc09_unreachable_daemon_refuses_everything(tmp_path, monkeypatch, method) -> None:
    """No reachable daemon: not ready, a reason, a level other than docker, and every action
    method refuses with POL-23 and starts nothing (ESC-09; P2-12b R1a-05). Never skipped: with
    no Docker CLI at all, the production constructor path (no `runner` argument) builds a
    runner without a CLI, which is exactly ESC-09's case."""
    has_cli = shutil.which("docker") is not None
    monkeypatch.setenv("DOCKER_HOST", f"unix://{tmp_path}/no-daemon.sock")
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    settings = make_sandbox_settings(tmp_path / "s", docker_call_timeout_s=5.0)
    write_instance_id(settings)
    registry = FakePermitRegistry()
    sandbox = DockerSandbox(settings, permits=registry, kill_flag=KillFlag())  # production path
    monkeypatch.undo()  # the runner kept its environment; the test's own checks use the real one
    run_id = new_ulid()
    report = sandbox.health_check(run_id)
    assert not report.ready and report.level is not SandboxLevel.DOCKER
    assert report.reason == REASON_DAEMON_UNREACHABLE
    assert report.run_container_alive is True  # unknown answers alive (L119)
    request, action = _requests(run_id, settings)[method]
    before = sorted(p.name for p in settings.worktree_root.rglob("*"))
    with pytest.raises(SandboxUnavailable):
        getattr(sandbox, method)(
            request, permit=registry.issue(binding_for(action, request)), cancel=CancellationToken()
        )
    assert sorted(p.name for p in settings.worktree_root.rglob("*")) == before  # no worktree
    if has_cli:  # no container of this run on the real daemon either
        from sentinel.sandbox.dockercli import DockerCli

        try:
            listing = DockerCli().call(
                ["ps", "--all", "--quiet", "--filter", f"label=sentinel.run={run_id}"],
                timeout_s=15,
            )
        except Exception:  # no daemon on this machine: nothing can have been created
            return
        assert listing.stdout.strip() == b""


@pytest.mark.docker
def test_level_docker_with_the_built_image(docker_rig, sandbox_image) -> None:
    report = docker_rig.sandbox.health_check()
    assert report.ready and report.level is SandboxLevel.DOCKER
    assert report.image_id == sandbox_image
    query = docker_rig.sandbox.health_check(new_ulid())
    assert query.run_container_alive is False  # a listing confirmed no container
