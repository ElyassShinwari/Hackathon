# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The Sandbox class against a fake daemon: the preamble, permits, POL-23, the run order and
its races, timeouts and refusals (P2-05a acceptance (g), (h), (l), (n) in their unit form;
13 §2 L18; 14 L119, L120, L157, L187; 03 §3.2 "Races")."""

from __future__ import annotations

import threading
import time

import pytest
from sandbox_fakes import (
    OTHER_RUN_ID,
    RUN_ID,
    Behaviour,
    FakeDocker,
    FakeWorktrees,
    run_request,
)

from sentinel.config import Settings
from sentinel.domain.actions import CodeAction, ToolName
from sentinel.domain.common import public_methods, public_surface
from sentinel.domain.policy import PermitRefused, RefuseAllPermitRegistry, binding_for
from sentinel.domain.run import CancellationToken, KillFlag
from sentinel.domain.sandbox import (
    SANDBOX_ACTION_METHODS,
    SANDBOX_PERMIT_EXEMPT_METHODS,
    PrepareFromRevisionRequest,
    PrepareFromTreeRequest,
    ReleaseRequest,
    SandboxAction,
)
from sentinel.sandbox.docker_sandbox import DockerSandbox
from sentinel.sandbox.sandbox_errors import (
    InstanceIdUnavailable,
    LaunchRefused,
    SandboxCancelled,
    SandboxUnavailable,
)


@pytest.fixture
def settings(tmp_path) -> Settings:
    from conftest import make_sandbox_settings, write_instance_id

    settings = make_sandbox_settings(
        tmp_path / "s", targeted_timeout_s=1.0, docker_call_timeout_s=2.0
    )
    write_instance_id(settings)
    image_file = settings.sandbox_image_id_file
    image_file.parent.mkdir(parents=True)
    image_file.write_text("sha256:" + "d" * 64 + "\n")
    return settings


class Rig:
    def __init__(self, settings: Settings, registry, *, delay_hook=None) -> None:
        self.docker = FakeDocker()
        self.worktrees = FakeWorktrees(settings)
        self.flag = KillFlag()
        self.cancel = CancellationToken()
        self.registry = registry
        self.sandbox = DockerSandbox(
            settings,
            permits=registry,
            kill_flag=self.flag,
            runner=self.docker,
            worktrees=self.worktrees,
            test_delay_hook=delay_hook,
        )

    def run(self, request, permit=None):
        if permit is None:
            permit = self.registry.issue_for(_gated(request.action), request)
        return self.sandbox.run(request, permit=permit, cancel=self.cancel)


def _gated(action: SandboxAction):
    return ToolName.RUN_TESTS if action is SandboxAction.RUN_TESTS else CodeAction(action.value)


@pytest.fixture
def rig(settings: Settings, permit_registry) -> Rig:
    return Rig(settings, permit_registry)


# --- The interface and the exempt list (L18, L158; GATE-02 shape) -------------------------------


def test_public_surface_is_exactly_the_seven_contract_methods(rig: Rig) -> None:
    contract = SANDBOX_ACTION_METHODS | SANDBOX_PERMIT_EXEMPT_METHODS
    assert public_surface(rig.sandbox) == contract
    assert public_methods(DockerSandbox) == contract


def test_exactly_three_methods_take_no_permit() -> None:
    import inspect

    no_permit = {
        name
        for name in public_methods(DockerSandbox)
        if "permit" not in inspect.signature(getattr(DockerSandbox, name)).parameters
    }
    assert (
        no_permit
        == SANDBOX_PERMIT_EXEMPT_METHODS
        == {
            "kill_by_label",
            "reap_startup",
            "health_check",
        }
    )


def test_a_registry_is_required(settings: Settings) -> None:
    with pytest.raises(TypeError):
        DockerSandbox(settings, permits=None, kill_flag=KillFlag(), runner=FakeDocker())  # type: ignore[arg-type]


# --- Permits: refused before any I/O (L18, L120, L157) -----------------------------------------


def _requests(rig: Rig):
    handle = rig.worktrees.handle()
    return {
        "run": (run_request(handle), SandboxAction.RUN_TESTS),
        "prepare_from_revision": (
            PrepareFromRevisionRequest(run_id=RUN_ID, repo_id="demo", revision="main"),
            SandboxAction.PREPARE_FROM_REVISION,
        ),
        "prepare_from_tree": (
            PrepareFromTreeRequest(run_id=RUN_ID, repo_id="demo", base=handle, tree_id="e" * 40),
            SandboxAction.PREPARE_FROM_TREE,
        ),
        "release": (ReleaseRequest(run_id=RUN_ID, worktree=handle), SandboxAction.RELEASE),
    }


def _bad_permits(rig: Rig, request, action: SandboxAction):
    registry = rig.registry
    other_handle = rig.worktrees.handle(OTHER_RUN_ID)
    other_action = (
        SandboxAction.RELEASE if action is not SandboxAction.RELEASE else SandboxAction.V2
    )
    yield "no permit", None
    yield "other action", registry.issue(binding_for(_gated(other_action), request))
    yield (
        "other run",
        registry.issue(
            binding_for(_gated(action), ReleaseRequest(run_id=OTHER_RUN_ID, worktree=other_handle))
        ),
    )
    changed = request.model_copy(update={"run_id": request.run_id})
    binding = binding_for(_gated(action), changed)
    yield "other request hash", registry.issue(binding.model_copy(update={"args_hash": "0" * 64}))
    used = registry.issue_for(_gated(action), request)
    registry.consume(used, binding_for(_gated(action), request))
    yield "used permit", used


@pytest.mark.parametrize("method", ["run", "prepare_from_revision", "prepare_from_tree", "release"])
def test_every_action_method_refuses_a_bad_permit_before_any_io(rig: Rig, method: str) -> None:
    request, action = _requests(rig)[method]
    for label, permit in _bad_permits(rig, request, action):
        with pytest.raises(PermitRefused):
            getattr(rig.sandbox, method)(request, permit=permit, cancel=rig.cancel)
        assert rig.docker.calls == [], label
        assert rig.worktrees.calls == [], label


@pytest.mark.parametrize("method", ["run", "prepare_from_revision", "prepare_from_tree", "release"])
def test_a_valid_permit_works_once(rig: Rig, method: str) -> None:
    request, action = _requests(rig)[method]
    permit = rig.registry.issue_for(_gated(action), request)
    getattr(rig.sandbox, method)(request, permit=permit, cancel=rig.cancel)
    with pytest.raises(PermitRefused):
        getattr(rig.sandbox, method)(request, permit=permit, cancel=rig.cancel)


def test_the_refuse_all_registry_refuses_every_action(settings: Settings) -> None:
    docker = FakeDocker()
    worktrees = FakeWorktrees(settings)
    sandbox = DockerSandbox(
        settings,
        permits=RefuseAllPermitRegistry(),
        kill_flag=KillFlag(),
        runner=docker,
        worktrees=worktrees,
    )
    handle = worktrees.handle()
    issuer = Rig(settings, __import__("conftest").FakePermitRegistry())
    permit = issuer.registry.issue_for(ToolName.RUN_TESTS, run_request(handle))
    with pytest.raises(PermitRefused):
        sandbox.run(run_request(handle), permit=permit, cancel=CancellationToken())
    assert docker.calls == []
    assert sandbox.health_check().ready  # the exempt methods still work


def test_a_request_built_without_validation_is_refused(rig: Rig) -> None:
    handle = rig.worktrees.handle()
    bad = run_request(handle).model_construct(
        run_id=RUN_ID,
        action=SandboxAction.RUN_TESTS,
        kind=run_request(handle).kind,
        worktree=handle,
        node_ids=("--help",),
    )
    with pytest.raises(ValueError):
        rig.sandbox.run(bad, permit=None, cancel=rig.cancel)
    assert rig.docker.calls == []


# --- POL-23 (ESC-09 unit form; 04 POL-23; L68) -------------------------------------------------


def test_unreachable_daemon_refuses_every_action_with_pol23(rig: Rig) -> None:
    rig.docker.daemon_up = False
    report = rig.sandbox.health_check()
    assert not report.ready and report.level.value != "docker" and report.reason
    for method, (request, action) in _requests(rig).items():
        permit = rig.registry.issue_for(_gated(action), request)
        with pytest.raises(SandboxUnavailable) as caught:
            getattr(rig.sandbox, method)(request, permit=permit, cancel=rig.cancel)
        assert caught.value.rule_id == "POL-23"
    assert rig.docker.commands("create") == []
    assert rig.docker.started == []
    assert rig.worktrees.calls == []


def test_missing_image_refuses_with_pol23(rig: Rig, settings: Settings) -> None:
    settings.sandbox_image_id_file.unlink()
    request, action = _requests(rig)["run"]
    with pytest.raises(SandboxUnavailable):
        rig.run(request)
    assert rig.docker.commands("create") == []


# --- The run order and its races (03 §3.2; K13 unit form) --------------------------------------


def test_a_run_creates_verifies_starts_and_confirms_reaping(rig: Rig) -> None:
    rig.docker.behaviour = Behaviour(stdout=b"1 passed\n", exit_code=0)
    result = rig.run(run_request(rig.worktrees.handle()))
    assert result.exit_code == 0
    assert not (result.timed_out or result.cancelled or result.killed)
    assert result.reaped
    assert result.stdout.head == "1 passed\n"
    verbs = [c[0] if c[0] != "container" else "inspect" for c in rig.docker.calls]
    assert verbs.index("create") < verbs.index("inspect") < verbs.index("start")
    assert rig.docker.names() == set()
    assert result.container_name.startswith(f"sentinel-{RUN_ID.lower()}-")


def test_flag_set_before_creation_creates_nothing(rig: Rig) -> None:
    rig.flag.engage()
    result = rig.run(run_request(rig.worktrees.handle()))
    assert result.cancelled and result.reaped and result.exit_code is None
    assert rig.docker.commands("create") == []


def test_token_set_before_creation_creates_nothing(rig: Rig) -> None:
    rig.cancel.cancel("test")
    result = rig.run(run_request(rig.worktrees.handle()))
    assert result.cancelled
    assert rig.docker.commands("create") == []


def test_flag_set_between_creation_and_start_removes_the_container(
    settings: Settings, permit_registry
) -> None:
    holder: dict[str, Rig] = {}
    r = Rig(settings, permit_registry, delay_hook=lambda: holder["rig"].flag.engage())
    holder["rig"] = r
    result = r.run(run_request(r.worktrees.handle()))
    assert result.cancelled and result.reaped
    assert r.docker.commands("create") and r.docker.started == []
    assert r.docker.names() == set()


def test_flag_set_right_after_start_kills_the_container(rig: Rig) -> None:
    rig.docker.behaviour = Behaviour(hang=True)
    original = rig.docker.start

    def start_then_flag(args, *, timeout_s):
        process = original(args, timeout_s=timeout_s)
        rig.flag.engage()
        return process

    rig.docker.start = start_then_flag  # type: ignore[method-assign]
    result = rig.run(run_request(rig.worktrees.handle()))
    assert result.cancelled and result.killed and result.reaped
    assert result.exit_code is None
    assert rig.docker.names() == set()


def test_cancel_during_the_run_kills_by_label(rig: Rig) -> None:
    rig.docker.behaviour = Behaviour(hang=True)
    threading.Timer(0.2, rig.cancel.cancel, args=("stop",)).start()
    result = rig.run(run_request(rig.worktrees.handle()))
    assert result.cancelled and result.killed and result.reaped
    rm = rig.docker.commands("rm")
    assert rm, "the kill goes through docker rm --force by label"


# --- Timeout (unit form of (n)) ----------------------------------------------------------------


def test_timeout_kills_by_label_and_returns_after_reaping(rig: Rig) -> None:
    rig.docker.behaviour = Behaviour(stdout=b"started\n", hang=True)
    began = time.monotonic()
    result = rig.run(run_request(rig.worktrees.handle()))
    assert result.timed_out and result.killed and result.reaped
    assert not result.cancelled
    assert result.exit_code is None
    assert time.monotonic() - began < 5
    assert result.stdout.head == "started\n"
    # The kill filtered on both labels of this run (L139).
    ps = [c for c in rig.docker.commands("ps") if f"label=sentinel.run={RUN_ID}" in c]
    assert ps and all(any(a.startswith("label=sentinel.instance=") for a in c) for c in ps)


# --- Launch refusals ---------------------------------------------------------------------------


def test_no_instance_id_refuses_the_launch(rig: Rig, settings: Settings) -> None:
    settings.instance_id_file.unlink()
    with pytest.raises(InstanceIdUnavailable):
        rig.run(run_request(rig.worktrees.handle()))
    assert rig.docker.commands("create") == []


def test_a_dropped_flag_refuses_and_removes_the_container(rig: Rig) -> None:
    rig.docker.create_warning = b"WARNING: Your kernel does not support pids limit. Discarded.\n"
    with pytest.raises(LaunchRefused):
        rig.run(run_request(rig.worktrees.handle()))
    assert rig.docker.started == []
    assert rig.docker.names() == set()


def test_a_created_container_lacking_a_setting_is_refused(rig: Rig) -> None:
    def weaken(data: dict) -> None:
        data["HostConfig"]["PidsLimit"] = 0

    rig.docker.inspect_patch = weaken
    with pytest.raises(LaunchRefused) as caught:
        rig.run(run_request(rig.worktrees.handle()))
    assert "pids limit" in caught.value.reason
    assert rig.docker.started == []
    assert rig.docker.names() == set()


def test_a_failed_create_is_refused(rig: Rig) -> None:
    rig.docker.create_fails = True
    with pytest.raises(LaunchRefused):
        rig.run(run_request(rig.worktrees.handle()))
    assert rig.docker.started == []


def test_worktree_methods_refuse_when_stopping(rig: Rig) -> None:
    rig.flag.engage()
    for method in ("prepare_from_revision", "prepare_from_tree", "release"):
        request, action = _requests(rig)[method]
        permit = rig.registry.issue_for(_gated(action), request)
        with pytest.raises(SandboxCancelled):
            getattr(rig.sandbox, method)(request, permit=permit, cancel=rig.cancel)
    assert rig.worktrees.calls == []


def test_v3_and_v4_use_their_own_timeouts_and_commands(rig: Rig) -> None:
    handle = rig.worktrees.handle()
    rig.run(run_request(handle, SandboxAction.V3_SUITE))
    rig.run(run_request(handle, SandboxAction.V4_LINT))
    creates = rig.docker.commands("create")
    assert creates[0][-1].startswith("--basetemp=")  # suite: fixed pytest flags, no node IDs
    # The configured lint command already holds --no-cache; it is not added twice.
    assert creates[1][-4:] == ["ruff", "check", "--no-cache", "."]


# --- The exempt-only factory (L189 N7, L191) ---------------------------------------------------


def test_exempt_only_sandbox_never_builds_the_manager_and_refuses_actions(
    settings: Settings, monkeypatch
) -> None:
    from sentinel.domain.sandbox import ContainerScope
    from sentinel.sandbox import docker_sandbox

    docker = FakeDocker()

    def no_manager(*args, **kwargs):
        raise AssertionError("an exempt-only call built the worktree manager")

    monkeypatch.setattr(docker_sandbox, "_default_runner", lambda settings: docker)
    monkeypatch.setattr(docker_sandbox, "_default_worktrees", no_manager)
    sandbox = docker_sandbox.make_exempt_sandbox(settings)
    assert public_surface(sandbox) == SANDBOX_ACTION_METHODS | SANDBOX_PERMIT_EXEMPT_METHODS
    assert sandbox.health_check(RUN_ID).ready
    sandbox.kill_by_label(ContainerScope.RUN, RUN_ID)
    sandbox.reap_startup()
    handle = FakeWorktrees(settings).handle()
    request = ReleaseRequest(run_id=RUN_ID, worktree=handle)
    issuer = __import__("conftest").FakePermitRegistry()
    permit = issuer.issue_for(CodeAction.RELEASE, request)
    with pytest.raises(PermitRefused):
        sandbox.release(request, permit=permit, cancel=CancellationToken())
    assert {call[0] for call in docker.calls} <= {"version", "info", "image", "ps", "rm"}


# --- L205: release on failure, the default branch ----------------------------------------------


def test_release_passes_the_failure_flag_bound_by_the_permit(rig: Rig) -> None:
    handle = rig.worktrees.handle()
    for failed in (False, True):
        request = ReleaseRequest(run_id=RUN_ID, worktree=handle, failed=failed)
        permit = rig.registry.issue_for(CodeAction.RELEASE, request)
        rig.sandbox.release(request, permit=permit, cancel=rig.cancel)
    assert [flag for _, flag in rig.worktrees.released] == [False, True]
    # The flag is part of the permit hash: a permit for failed=False cannot release with True.
    kept = ReleaseRequest(run_id=RUN_ID, worktree=handle, failed=True)
    other = rig.registry.issue_for(CodeAction.RELEASE, kept.model_copy(update={"failed": False}))
    with pytest.raises(PermitRefused):
        rig.sandbox.release(kept, permit=other, cancel=rig.cancel)


def test_prepare_from_revision_without_a_revision_means_the_default_branch(rig: Rig) -> None:
    request = PrepareFromRevisionRequest(run_id=RUN_ID, repo_id="demo")
    permit = rig.registry.issue_for(CodeAction.PREPARE_FROM_REVISION, request)
    rig.sandbox.prepare_from_revision(request, permit=permit, cancel=rig.cancel)
    assert rig.worktrees.prepared[-1].revision is None  # resolved by the manager (L205)


# --- P2-12b R1b-05, R1b-09: one command per run at a time, known process-wide -------------------


def _start_hanging_run(rig: Rig):
    rig.docker.behaviour = Behaviour(hang=True)
    request = run_request(rig.worktrees.handle())
    results = []
    worker = threading.Thread(target=lambda: results.append(rig.run(request)), daemon=True)
    worker.start()
    for _ in range(200):
        if rig.docker.started:
            return worker, results
        time.sleep(0.02)
    raise AssertionError("the first command never started")


def test_a_second_command_of_the_same_run_is_refused_not_killed(rig: Rig) -> None:
    worker, results = _start_hanging_run(rig)
    try:
        second = run_request(rig.worktrees.handle(), SandboxAction.V2)
        with pytest.raises(LaunchRefused):
            rig.run(second)
        assert len(rig.docker.commands("create")) == 1  # nothing was created for it
        assert rig.docker.names()  # and the first command's container was not removed
    finally:
        rig.cancel.cancel("test over")
        worker.join(timeout=10)
    assert results and results[0].cancelled and results[0].reaped
    # Once the first command has returned, the run ID is admitted again (step 3 then sees the
    # cancelled token and creates nothing).
    again = rig.run(run_request(rig.worktrees.handle(), SandboxAction.V2))
    assert again.cancelled and again.exit_code is None


def test_another_sandbox_object_answers_alive_while_a_run_is_in_flight(
    settings: Settings, rig: Rig
) -> None:
    worker, _ = _start_hanging_run(rig)
    try:
        empty_daemon = FakeDocker()  # its listing shows no container at all
        other = DockerSandbox(
            settings,
            permits=RefuseAllPermitRegistry(),
            kill_flag=KillFlag(),
            runner=empty_daemon,
            worktrees=FakeWorktrees(settings),
        )
        assert other.health_check(RUN_ID).run_container_alive is True
    finally:
        rig.cancel.cancel("test over")
        worker.join(timeout=10)
    assert other.health_check(RUN_ID).run_container_alive is False


@pytest.mark.parametrize("code", [137, 143, -9])
def test_a_command_ended_by_a_signal_is_killed_never_a_result(rig: Rig, code: int) -> None:
    rig.docker.behaviour = Behaviour(stdout=b"partial\n", exit_code=code)
    result = rig.run(run_request(rig.worktrees.handle()))
    assert result.killed and result.exit_code is None
    assert not result.cancelled and result.reaped
