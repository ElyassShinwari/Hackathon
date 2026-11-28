# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Instance scoping (P4-02 acceptance (m); 16 L-I28, L-K6, L-K13, L-K17): two throwaway
instances, each with its own data directory and instance ID. A run kill, a global kill and
startup reaping in instance A leave B's labelled container running; the host-level STOP file
(in a cache directory this test owns, never the real one) stops both; `stop --all-instances`
stops both, and runs only when no other SENTINEL container is on the host (the sandbox
owner's guard), so nothing this test did not create is ever touched (14 L193).
"""

from __future__ import annotations

import os
import secrets
import time
from pathlib import Path
from typing import Any

import pytest

from sentinel.audit.writer import EventWriter
from sentinel.domain.common import Actor, Provenance, new_ulid
from sentinel.domain.policy import RefuseAllPermitRegistry
from sentinel.domain.run import KillChannel, KillFlag, KillScope, RunState
from sentinel.domain.sandbox import ContainerScope
from sentinel.killswitch import KillSwitch, RunRegistration
from sentinel.killswitch.kill_path import Dependencies
from sentinel.killswitch.reconciler import reconcile_startup
from sentinel.killswitch.stop_request import execute_run_stop, execute_stop
from sentinel.sandbox.docker_sandbox import DockerSandbox
from sentinel.storage.layout import StorageLayout
from support.faults.kill_fakes import write_run_created

pytestmark = pytest.mark.docker


class Instance:
    """One throwaway instance: settings with its own instance ID, an exempt sandbox (the three
    permit-exempt methods only), P2-03's writer and a kill switch."""

    def __init__(self, name: str, settings: Any, instance_id: str, tmp_path: Path) -> None:
        from conftest import make_real_runner

        self.name = name
        self.settings = settings
        self.instance_id = instance_id
        self.data = tmp_path / f"data-{name}"
        self.host_dir = tmp_path / "host-cache"  # shared by both: one host, test-owned
        self.host_dir.mkdir(mode=0o700, exist_ok=True)
        self.sandbox = DockerSandbox(
            settings, permits=RefuseAllPermitRegistry(), kill_flag=KillFlag(),
            runner=make_real_runner(settings),
        )  # fmt: skip
        self.writer = EventWriter(
            layout=StorageLayout(self.data), audit_key=secrets.token_hex(32), redactor=str
        )
        self.switch: KillSwitch | None = None

    def new_switch(self) -> KillSwitch:
        if self.switch is not None:
            self.switch.shutdown()
        self.switch = KillSwitch(
            stop_file=self.data / "STOP", state_store=self.writer.state_store,
            event_sink=self.writer, label_killer=self.sandbox, ledger_reader=self.writer.index,
            report_dir=self.data / "reports", exit_fn=lambda code: None,
            host_stop_file=self.host_dir / "STOP", instance_id=self.instance_id,
        )  # fmt: skip
        return self.switch

    def deps(self) -> Dependencies:
        return Dependencies(
            state_store=self.writer.state_store, event_sink=self.writer,
            label_killer=self.sandbox, ledger_reader=self.writer.index,
        )  # fmt: skip

    def close(self) -> None:
        if self.switch is not None:
            self.switch.shutdown()
        self.writer.close()


def _container(rig: Any, instance_id: str, run_id: str) -> str:
    """A labelled sleeper of `instance_id`, made by this test with the isolation flags."""
    image = rig.sandbox.health_check().image_id
    result = rig.docker(
        "run", "--detach", "--label", f"sentinel.run={run_id}",
        "--label", f"sentinel.instance={instance_id}", "--network", "none", "--read-only",
        "--cap-drop", "ALL", "--user", "10001:10001", "--pull=never", image,
        "python", "-c", "import time; time.sleep(300)",
    )  # fmt: skip
    assert result.ok, result.stderr
    return result.stdout.decode().split()[-1]


def _running(rig: Any, container: str) -> bool:
    result = rig.docker("ps", "--no-trunc", "--filter", f"id={container}", "--format", "{{.ID}}")
    return bool(result.stdout.decode().strip())


def _wait_gone(rig: Any, container: str, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while _running(rig, container) and time.monotonic() < deadline:
        time.sleep(0.1)
    return not _running(rig, container)


@pytest.fixture
def pair(docker_rig: Any, docker_session: Any, tmp_path: Path):
    from conftest import make_sandbox_settings, write_instance_id

    settings_b = make_sandbox_settings(tmp_path / "b")
    instance_b = write_instance_id(settings_b)
    a = Instance("a", docker_session.settings, docker_session.instance_id, tmp_path)
    b = Instance("b", settings_b, instance_b, tmp_path)
    made: list[str] = []
    yield docker_rig, a, b, made
    a.close()
    b.close()
    for container in made:  # only the containers this test created, by ID
        docker_rig.docker("rm", "--force", container)


def _register(switch: KillSwitch, run_id: str) -> None:
    from sentinel.domain.run import CancellationToken

    write_run_created(switch._path._event_sink, run_id)
    switch.register_run(
        RunRegistration(
            run_id=run_id, token=CancellationToken(), current_state=lambda: RunState.FIXING,
            cancel_tasks=None, provenance=Provenance.SCRIPTED,
        )
    )  # fmt: skip


def test_m_run_global_and_startup_kills_in_a_leave_b_running_the_host_stop_stops_both(
    pair: Any,
) -> None:
    rig, a, b, made = pair
    b_run = new_ulid()
    b_box = _container(rig, b.instance_id, b_run)
    made.append(b_box)

    # 1. A run kill in A: only `sentinel.run=<id>` (L-I28).
    run_a = new_ulid()
    a_box = _container(rig, a.instance_id, run_a)
    made.append(a_box)
    switch = a.new_switch()
    _register(switch, run_a)
    switch.start()
    switch.request_kill(KillScope.RUN, run_a, KillChannel.CLI, Actor.OPERATOR, time.time_ns(), "1")
    outcome = switch.wait_run_done(run_a, 30)
    assert outcome is not None and outcome.ok, outcome and outcome.failures
    assert _wait_gone(rig, a_box) and _running(rig, b_box), "B's container was touched"

    # 1b. A's run-scoped sweep aimed at B's run ID leaves B running: the run sweep also
    #     filters on this instance (P4-02r L10; L-I28).
    report = execute_run_stop(
        b_run, "wrong instance", Actor.OPERATOR, stop_file=a.data / "STOP", deps=a.deps()
    )
    assert report.containers.killed == () and _running(rig, b_box), "B's run was touched"

    # 2. A global kill in A: only `sentinel.instance=<A>`.
    run_a2 = new_ulid()
    a_box2 = _container(rig, a.instance_id, run_a2)
    made.append(a_box2)
    (a.data / "STOP").touch()
    outcome = switch.wait_done(30)
    assert outcome is not None and outcome.ok, outcome and outcome.failures
    assert _wait_gone(rig, a_box2) and _running(rig, b_box), "B's container was touched"
    (a.data / "STOP").unlink()

    # 3. Startup reaping in A: this instance only.
    a_box3 = _container(rig, a.instance_id, new_ulid())
    made.append(a_box3)
    result = reconcile_startup(
        reaper=a.sandbox, ledger_reader=a.writer.index, state_store=a.writer.state_store,
        event_sink=a.writer,
    )  # fmt: skip
    assert not result.containers_remaining
    assert _wait_gone(rig, a_box3) and _running(rig, b_box), "B's container was touched"

    # 4. The host-level STOP file (test-owned): every kill thread sees it; both stop.
    a_box4 = _container(rig, a.instance_id, new_ulid())
    made.append(a_box4)
    switch_a, switch_b = a.new_switch(), b.new_switch()
    switch_a.start()
    switch_b.start()
    (a.host_dir / "STOP").touch()
    done_a, done_b = switch_a.wait_done(30), switch_b.wait_done(30)
    assert done_a is not None and done_a.ok and done_b is not None and done_b.ok
    assert _wait_gone(rig, a_box4) and _wait_gone(rig, b_box), "one action stops every instance"
    assert done_b.request.channel is KillChannel.STOP_FILE
    print(
        "SCRIPTED instance scoping: run, global and startup kills in A left B running; "
        f"the host-level STOP file stopped both (A {done_a.timings()[3].at_ms} ms, "
        f"B {done_b.timings()[3].at_ms} ms to containers killed)"
    )


@pytest.mark.skipif(
    os.environ.get("SENTINEL_TEST_HOST_WIDE") != "1",
    reason="kills every labelled SENTINEL container on the host (--all-instances); another instance's containers would die. Set SENTINEL_TEST_HOST_WIDE=1 to run it on a host you own alone (RT-OPS-08)",
)
def test_m_stop_all_instances_stops_both_when_no_other_sentinel_container_exists(
    pair: Any,
) -> None:
    rig, a, b, made = pair
    a_box = _container(rig, a.instance_id, new_ulid())
    b_box = _container(rig, b.instance_id, new_ulid())
    made += [a_box, b_box]
    listing = rig.docker("ps", "--all", "--no-trunc", "--filter", "label=sentinel.run",
                         "--format", "{{.ID}}")  # fmt: skip
    strangers = [c for c in listing.stdout.decode().split() if c not in (a_box, b_box)]
    if strangers:
        pytest.skip("another SENTINEL container is on this host; --all-instances would stop it")
    report = execute_stop(
        "all instances", Actor.OPERATOR, ContainerScope.ALL_INSTANCES,
        stop_file=a.data / "STOP", deps=a.deps(), host_stop_file=a.host_dir / "STOP",
    )  # fmt: skip
    assert report.stop_file_written and not report.containers.remaining, report.errors
    assert (a.host_dir / "STOP").is_file()
    assert _wait_gone(rig, a_box) and _wait_gone(rig, b_box)
