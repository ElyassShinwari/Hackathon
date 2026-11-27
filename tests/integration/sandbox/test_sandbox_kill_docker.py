# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Kill by label, K11, K12 and K13 against the real daemon (P2-05a acceptance (j), (k), (l),
(m); 03 §3.2; 04 §7; REG T-07, T-23; 14 L139, L164, L193).

Every container here carries this session's instance label, except the one "other instance"
container that a test creates itself and removes by its own ID. Nothing unlabelled is touched.
"""

from __future__ import annotations

import os
import threading
import time

import pytest

from sentinel.domain.common import new_instance_id, new_ulid
from sentinel.domain.sandbox import ContainerScope

pytestmark = pytest.mark.docker

# Removed when this branch merges P2-05b: until then the real runner, manager and builder are
# not on the branch, and these tests say so instead of failing (brief A shared section).
pytest.importorskip(
    "sentinel.sandbox.builder", reason="P2-05b (runner, manager, builder) not merged yet"
)

SLEEPER = {
    "tests/__init__.py": "",
    "tests/test_sleep.py": "import time\n\ndef test_sleep():\n    time.sleep(300)\n",
}


def _start_in_thread(rig, handle):
    results = []
    worker = threading.Thread(
        target=lambda: results.append(rig.run(handle, ("tests/test_sleep.py",))), daemon=True
    )
    worker.start()
    return worker, results


def _wait_running(rig, run_id: str, timeout: float = 60.0) -> list[str]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = rig.docker(
            "ps", "--filter", f"label=sentinel.run={run_id}", "--format", "{{.Names}}"
        )
        names = result.stdout.decode().split()
        if names:
            return names
        time.sleep(0.2)
    raise AssertionError("the container never started")


def _foreign(rig, *, state: str) -> str:
    """A container of another instance (or a left-over one of this instance), made by this
    test with the sandbox image and the isolation flags, never with a network."""
    image = rig.sandbox.health_check().image_id
    args = [
        "create" if state == "created" else "run",
        "--label",
        f"sentinel.run={new_ulid()}",
        "--label",
        f"sentinel.instance={rig.session.instance_id if state != 'foreign' else new_instance_id()}",
        "--network",
        "none",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--user",
        "10001:10001",
        "--pull=never",
    ]
    if state in ("running", "foreign"):
        args.insert(1, "--detach")
        command = ["python", "-c", "import time; time.sleep(300)"]
    else:  # created: never started; exited: ran to its end, kept (no --rm)
        command = ["python", "-c", "pass"]
    result = rig.docker(*args, image, *command)
    assert result.ok, result.stderr
    return "" if state == "exited" else result.stdout.decode().split()[-1]


def test_kill_by_run_label_stops_a_long_command(docker_rig) -> None:
    handle = docker_rig.worktree(SLEEPER)
    worker, results = _start_in_thread(docker_rig, handle)
    names = _wait_running(docker_rig, handle.run_id)
    report = docker_rig.sandbox.kill_by_label(ContainerScope.RUN, handle.run_id)
    worker.join(timeout=60)
    assert set(names) <= set(report.killed) and report.remaining == ()
    assert report.duration_seconds > 0
    assert results and results[0].killed and results[0].reaped
    assert docker_rig.session_containers() == []


def test_instance_scope_and_all_instances_scope(docker_rig) -> None:
    other = _foreign(docker_rig, state="foreign")
    try:
        first = docker_rig.worktree(SLEEPER)
        worker, _ = _start_in_thread(docker_rig, first)
        _wait_running(docker_rig, first.run_id)
        report = docker_rig.sandbox.kill_by_label(ContainerScope.INSTANCE)
        worker.join(timeout=60)
        assert report.killed and docker_rig.session_containers() == []
        alive = docker_rig.docker("ps", "--filter", f"id={other}", "--format", "{{.ID}}")
        assert alive.stdout.decode().strip(), "another instance's container was touched"

        second = docker_rig.worktree(SLEEPER)
        worker, _ = _start_in_thread(docker_rig, second)
        ours = _wait_running(docker_rig, second.run_id)
        listing = docker_rig.docker(
            "ps", "--all", "--filter", "label=sentinel.run", "--format", "{{.ID}} {{.Names}}"
        )
        strangers = [
            line
            for line in listing.stdout.decode().splitlines()
            if line and not other.startswith(line.split()[0]) and line.split()[1] not in ours
        ]
        if strangers:
            pytest.skip(
                "another SENTINEL container is on this host; the all-instances sweep would stop it"
            )
        sweep = docker_rig.sandbox.kill_by_label(ContainerScope.ALL_INSTANCES)
        worker.join(timeout=60)
        assert set(ours) <= set(sweep.killed) and sweep.remaining == ()
        gone = docker_rig.docker("ps", "--all", "--filter", f"id={other}", "--format", "{{.ID}}")
        assert gone.stdout.decode().strip() == ""  # both instances' containers are gone
    finally:
        docker_rig.docker("rm", "--force", other)


def test_k11_setsid_grandchild_is_gone_after_the_kill(docker_rig) -> None:
    handle = docker_rig.worktree(
        {
            "tests/__init__.py": "",
            "tests/test_grandchild.py": (
                "import subprocess, time\n\n"
                "def test_spawn():\n"
                "    subprocess.Popen(['setsid', 'sleep', '300'], start_new_session=True)\n"
                "    time.sleep(300)\n"
            ),
        }
    )
    results = []
    worker = threading.Thread(
        target=lambda: results.append(docker_rig.run(handle, ("tests/test_grandchild.py",))),
        daemon=True,
    )
    worker.start()
    names = _wait_running(docker_rig, handle.run_id)
    host_pids: list[int] = []
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        top = docker_rig.docker("top", names[0], "-eo", "pid,args")
        procs = [
            (int(line.split(None, 1)[0]), line.split(None, 1)[1])
            for line in top.stdout.decode().splitlines()[1:]
            if line.strip()
        ]
        if any(args.startswith("sleep 300") for _, args in procs):
            host_pids = [pid for pid, _ in procs]
            break
        time.sleep(0.3)
    assert host_pids, "the setsid grandchild never appeared"
    docker_rig.sandbox.kill_by_label(ContainerScope.RUN, handle.run_id)
    worker.join(timeout=60)
    time.sleep(0.5)
    assert all(not os.path.exists(f"/proc/{pid}") for pid in host_pids)
    assert results and results[0].reaped


def test_k13_flag_before_creation_creates_nothing(docker_rig) -> None:
    docker_rig.flag.engage()
    result = docker_rig.run(docker_rig.worktree(SLEEPER), ("tests/test_sleep.py",))
    assert result.cancelled and result.reaped
    assert "create" not in docker_rig.runner.verbs and "start" not in docker_rig.runner.verbs


def test_k13_flag_between_creation_and_start_removes_the_container(docker_session, sandbox_image):
    from conftest import make_rig

    rig = make_rig(docker_session)
    rig.sandbox._test_delay_hook = rig.flag.engage  # the test-only window (K13)
    result = rig.run(rig.worktree(SLEEPER), ("tests/test_sleep.py",))
    assert result.cancelled and result.reaped
    assert "create" in rig.runner.verbs and "start" not in rig.runner.verbs
    assert rig.session_containers() == []


def test_k13_flag_right_after_start_kills_its_own_container(docker_rig) -> None:
    docker_rig.runner.after_start = docker_rig.flag.engage
    began = time.monotonic()
    result = docker_rig.run(docker_rig.worktree(SLEEPER), ("tests/test_sleep.py",))
    assert result.cancelled and result.killed and result.reaped
    assert time.monotonic() - began < 60
    assert docker_rig.session_containers() == []


def test_k12_startup_reaping_after_kill_minus_9(docker_rig) -> None:
    """Containers left behind by a dead process: running, created and exited, plus another
    instance's container that must survive."""
    _foreign(docker_rig, state="running")
    _foreign(docker_rig, state="created")
    _foreign(docker_rig, state="exited")
    other = _foreign(docker_rig, state="foreign")
    try:
        assert len(docker_rig.session_containers()) == 3
        report = docker_rig.sandbox.reap_startup()
        assert len(report.killed) == 3 and report.remaining == ()
        assert docker_rig.session_containers() == []
        alive = docker_rig.docker("ps", "--filter", f"id={other}", "--format", "{{.ID}}")
        assert alive.stdout.decode().strip()
    finally:
        docker_rig.docker("rm", "--force", other)
