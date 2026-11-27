# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Timeout, logs, environment and the end-to-end run against the real daemon (P2-05a
acceptance (n), (p), (q), (s); 03 §8; 04 §6; 05 §4 rows 6, 11; 14 L150, L161, L189 N11)."""

from __future__ import annotations

import json
import secrets
import shutil
import subprocess
import threading
import time

import pytest

from sentinel.domain.common import new_ulid
from sentinel.domain.policy import binding_for
from sentinel.domain.sandbox import (
    PrepareFromRevisionRequest,
    ReleaseRequest,
    RunKind,
    SandboxAction,
    SandboxRunRequest,
)
from sentinel.sandbox.launch import CONTAINER_ENV

pytestmark = pytest.mark.docker


def test_timeout_kills_by_label_and_returns_after_reaping(docker_session, sandbox_image) -> None:
    from conftest import make_rig

    rig = make_rig(docker_session, targeted_timeout_s=3.0)
    handle = rig.worktree(
        {
            "tests/__init__.py": "",
            "tests/test_slow.py": "import time\n\ndef test_slow():\n    time.sleep(300)\n",
        }
    )
    began = time.monotonic()
    result = rig.run(handle, ("tests/test_slow.py",))
    elapsed = time.monotonic() - began
    assert result.timed_out and result.killed and result.reaped
    assert result.exit_code is None
    assert elapsed < 3.0 + 3 * docker_session.settings.sandbox.docker_call_timeout_s
    assert rig.session_containers() == []


def test_logs_are_off_and_a_gibibyte_of_output_stays_bounded(docker_rig) -> None:
    handle = docker_rig.worktree(
        {
            "tests/__init__.py": "",
            # pytest captures fd 1 inside the container; writing to init's stdout (the
            # container's own stdout, owned by the same user) bypasses that capture.
            "tests/test_print.py": (
                "import time\n\n"
                "def test_print():\n"
                "    time.sleep(3)\n"
                "    block = (b'x' * 1023 + b'\\n') * 1024\n"
                "    with open('/proc/1/fd/1', 'wb') as out:\n"
                "        for _ in range(1024):\n"
                "            out.write(block)\n"
            ),
        }
    )
    disk_before = shutil.disk_usage("/var/lib").used
    results = []
    worker = threading.Thread(
        target=lambda: results.append(docker_rig.run(handle, ("tests/test_print.py",))),
        daemon=True,
    )
    worker.start()
    log_config = None
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and log_config is None:
        listing = docker_rig.docker(
            "ps", "--filter", f"label=sentinel.run={handle.run_id}", "--format", "{{.ID}}"
        )
        ids = listing.stdout.decode().split()
        if ids:
            inspected = docker_rig.docker(
                "inspect", "--format", "{{json .HostConfig.LogConfig}}|{{.LogPath}}", ids[0]
            )
            if inspected.ok:
                log_config = inspected.stdout.decode().strip()
        time.sleep(0.2)
    worker.join(timeout=300)
    assert log_config is not None, "the running container was never inspected"
    config_json, _, log_path = log_config.partition("|")
    assert json.loads(config_json)["Type"] == "none"
    assert log_path == ""
    result = results[0]
    print(f"host disk use before {disk_before} after {shutil.disk_usage('/var/lib').used} (info)")
    assert result.reaped
    assert result.stdout.total_bytes >= 1 << 30
    assert result.stdout.truncated
    cap = docker_rig.session.settings.sandbox
    assert len(result.stdout.head.encode()) <= cap.capture_head_bytes
    assert len(result.stdout.tail.encode()) <= cap.capture_tail_bytes


def test_container_environment_is_the_allowlist(docker_session, sandbox_image, monkeypatch) -> None:
    from conftest import make_rig

    name = f"SENTINEL_FAKE_SECRET_{secrets.token_hex(4).upper()}"
    value = secrets.token_hex(24)  # generated at runtime (05 §1 rules 5 and 7)
    # Set before the runner is built: the runner copies its environment at construction, so
    # this is the order in which a real secret meets it (P2-12b R1a-07).
    monkeypatch.setenv(name, value)
    docker_rig = make_rig(docker_session)
    handle = docker_rig.worktree(
        {
            "tests/__init__.py": "",
            "tests/test_env.py": (
                "import json\n\n"
                "def test_env():\n"
                "    raw = open('/proc/1/environ', 'rb').read().split(b'\\0')\n"
                "    pairs = dict(item.decode().split('=', 1) for item in raw if item)\n"
                "    with open('/proc/1/fd/1', 'w') as out:\n"
                "        out.write('ENV=' + json.dumps(pairs) + '\\n')\n"
            ),
        }
    )
    result = docker_rig.run(handle, ("tests/test_env.py",))
    assert result.exit_code == 0, result.stdout.head
    lines = [x for x in (result.stdout.head + result.stdout.tail).splitlines() if "ENV=" in x]
    assert lines, result.stdout.head + "\n---\n" + result.stdout.tail
    line = lines[0][lines[0].index("ENV=") :]
    env = json.loads(line[4:])
    assert value not in json.dumps(env) and name not in env
    image_env = docker_rig.docker(
        "image",
        "inspect",
        "--format",
        "{{json .Config.Env}}",
        docker_rig.sandbox.health_check().image_id,
    )
    image_vars = {item.split("=", 1)[0] for item in json.loads(image_env.stdout)}
    assert set(env) == {name for name, _ in CONTAINER_ENV} | {"HOSTNAME"} | image_vars
    for key, expected in CONTAINER_ENV:
        assert env[key] == expected, key


def test_end_to_end_through_the_real_manager(docker_session, sandbox_image, tmp_path) -> None:
    """Prepare from a revision of a small temporary repository, run one targeted test, release
    (03 §8; L66): as the layout.py user, with the fixed configuration, rootdir the mount."""
    from conftest import FakePermitRegistry, make_real_runner
    from sentinel.domain.actions import CodeAction, ToolName
    from sentinel.domain.run import CancellationToken, KillFlag
    from sentinel.sandbox.docker_sandbox import DockerSandbox

    settings = docker_session.settings
    source = settings.repo_source("demo")
    source.mkdir(parents=True, exist_ok=True)
    (source / "tests").mkdir(exist_ok=True)
    (source / "tests" / "__init__.py").write_text("")
    (source / "tests" / "test_where.py").write_text(
        "import os\nfrom pathlib import Path\n\n"
        "def test_where(request):\n"
        "    assert os.getuid() == 10001\n"
        "    assert request.config.rootpath == Path('/work')\n"
        "    assert request.config.inipath == Path('/etc/sentinel/pytest.ini')\n"
    )
    git = ["git", "-C", str(source), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(["git", "init", "-q", "-b", "main", str(source)], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "fixture"], check=True)

    registry = FakePermitRegistry()
    sandbox = DockerSandbox(
        settings, permits=registry, kill_flag=KillFlag(), runner=make_real_runner(settings)
    )
    cancel = CancellationToken()
    run_id = new_ulid()
    prepare = PrepareFromRevisionRequest(run_id=run_id, repo_id="demo", revision="main")
    handle = sandbox.prepare_from_revision(
        prepare,
        permit=registry.issue(binding_for(CodeAction.PREPARE_FROM_REVISION, prepare)),
        cancel=cancel,
    )
    request = SandboxRunRequest(
        run_id=run_id,
        action=SandboxAction.RUN_TESTS,
        kind=RunKind.TARGETED_TESTS,
        worktree=handle,
        node_ids=("tests/test_where.py::test_where",),
    )
    result = sandbox.run(
        request, permit=registry.issue(binding_for(ToolName.RUN_TESTS, request)), cancel=cancel
    )
    assert result.exit_code == 0, result.stdout.head + result.stderr.head
    assert result.reaped
    release = ReleaseRequest(run_id=run_id, worktree=handle)
    sandbox.release(
        release, permit=registry.issue(binding_for(CodeAction.RELEASE, release)), cancel=cancel
    )
