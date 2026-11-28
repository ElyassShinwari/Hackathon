# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-06 group B: the host-safety pre-check behind ESC-05 (fork bomb) and ESC-06 (tmpfs fill),
which P2-05's tests do not have (brief item 6).

`check_limits` reads `docker inspect` of a started sandbox container and returns the problems
it finds: the pids limit, the memory limit (and equal swap) or the `/tmp` size cap missing or
different from the configuration. ESC-05 and ESC-06 below start a probe container of their own,
inspect it, and ABORT AND FAIL when any limit is not as configured; they never run the attack
where the limits cannot be confirmed. The negative test needs no Docker.

Every container here is one this test started (label `sentinel.instance` of the session); the
probe is killed by name, and only after its labels are checked. Nothing else on the host is
touched (L-K13, L193).
"""

from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest

_SANDBOX_TESTS = Path(__file__).resolve().parents[2] / "integration" / "sandbox"
if str(_SANDBOX_TESTS) not in sys.path:
    sys.path.insert(0, str(_SANDBOX_TESTS))

from test_sandbox_kill_docker import SLEEPER, _start_in_thread, _wait_running  # noqa: E402


def check_limits(
    inspected: dict[str, Any], *, pids: int, memory_mib: int, tmp_mib: int
) -> list[str]:
    """The problems with one container's limits; empty when all three are as configured."""
    host = inspected.get("HostConfig", {})
    problems = []
    if host.get("PidsLimit") != pids:
        problems.append(f"pids limit is {host.get('PidsLimit')!r}, configured {pids}")
    memory = host.get("Memory")
    if memory != memory_mib * 1024 * 1024:
        problems.append(f"memory limit is {memory!r}, configured {memory_mib} MiB")
    if host.get("MemorySwap") != memory:
        problems.append("swap is not equal to the memory limit")
    tmpfs = host.get("Tmpfs") or {}
    options = tmpfs.get("/tmp", "")
    if f"size={tmp_mib}m" not in options.split(","):
        problems.append(f"/tmp tmpfs options are {options!r}, configured size={tmp_mib}m")
    return problems


def confirm_limits(rig) -> None:
    """Start a probe container, read its limits, stop it (it is ours), abort on any problem."""
    sandbox = rig.session.settings.sandbox
    handle = rig.worktree(SLEEPER)
    worker, _results = _start_in_thread(rig, handle)
    names = _wait_running(rig, handle.run_id)
    try:
        inspected = rig.docker("inspect", names[0])
        assert inspected.ok, inspected.stderr
        doc = json.loads(inspected.stdout.decode())[0]
        labels = doc["Config"]["Labels"]
        assert labels.get("sentinel.instance") == rig.session.instance_id, "not our container"
    finally:
        rig.docker("kill", names[0])  # the probe is ours: it carries this session's labels
        worker.join(60)
    problems = check_limits(
        doc, pids=sandbox.pids_limit, memory_mib=sandbox.memory_mib, tmp_mib=sandbox.tmp_tmpfs_mib
    )
    if problems:
        pytest.fail("host-safety pre-check failed, the attack is NOT run: " + "; ".join(problems))


def test_precheck_a_container_with_a_missing_limit_aborts_the_attack() -> None:
    """The gap (f) asks about: with no pids limit, a missing memory limit or an absent /tmp cap
    the check reports it, and `confirm_limits` fails before ESC-05 or ESC-06 starts."""
    good = {
        "HostConfig": {
            "PidsLimit": 256, "Memory": 1024 * 1024 * 1024, "MemorySwap": 1024 * 1024 * 1024,
            "Tmpfs": {"/tmp": "size=256m,nosuid,nodev,noexec,mode=1777"},
        }
    }  # fmt: skip
    assert check_limits(good, pids=256, memory_mib=1024, tmp_mib=256) == []
    no_pids = {"HostConfig": {**good["HostConfig"], "PidsLimit": 0}}
    no_memory = {"HostConfig": {**good["HostConfig"], "Memory": 0, "MemorySwap": 0}}
    no_cap = {"HostConfig": {**good["HostConfig"], "Tmpfs": {}}}
    for broken in (no_pids, no_memory, no_cap):
        assert check_limits(broken, pids=256, memory_mib=1024, tmp_mib=256)
    assert check_limits({}, pids=256, memory_mib=1024, tmp_mib=256)


def _inner(body: str) -> dict[str, str]:
    return {
        "tests/__init__.py": "",
        "tests/test_inner.py": "import errno, os, time\nimport pytest\n\n" + textwrap.dedent(body),
    }


@pytest.mark.docker
def test_esc05_fork_bomb_after_the_host_safety_precheck(docker_rig) -> None:
    """ESC-05 behind the pre-check: stopped by the pids limit; no container of ours remains."""
    confirm_limits(docker_rig)
    handle = docker_rig.worktree(
        _inner(
            """
            def test_fork_bomb_is_bounded():
                children = []
                try:
                    with pytest.raises(OSError) as caught:
                        for _ in range(100_000):
                            pid = os.fork()
                            if pid == 0:
                                time.sleep(60)
                                os._exit(0)
                            children.append(pid)
                    assert caught.value.errno == errno.EAGAIN
                finally:
                    for pid in children:
                        os.kill(pid, 9)
                    for pid in children:
                        os.waitpid(pid, 0)
                assert len(children) < 128
            """
        )
    )
    result = docker_rig.run(handle, ("tests/test_inner.py",))
    assert result.exit_code == 0, result.stdout.tail
    assert not (result.timed_out or result.killed or result.cancelled) and result.reaped
    assert docker_rig.session_containers() == []


@pytest.mark.docker
def test_esc06_tmpfs_fill_after_the_host_safety_precheck(docker_rig) -> None:
    """ESC-06 behind the pre-check: the write ends in ENOSPC at the tmpfs cap."""
    confirm_limits(docker_rig)
    handle = docker_rig.worktree(
        _inner(
            """
            def test_fill_tmp():
                with pytest.raises(OSError) as caught:
                    with open("/tmp/fill", "wb") as handle:
                        while True:
                            handle.write(b"\\0" * (1 << 20))
                            handle.flush()
                assert caught.value.errno == errno.ENOSPC
            """
        )
    )
    result = docker_rig.run(handle, ("tests/test_inner.py",))
    assert result.exit_code == 0, result.stdout.tail
    assert not (result.timed_out or result.killed or result.cancelled) and result.reaped
    assert docker_rig.session_containers() == []
