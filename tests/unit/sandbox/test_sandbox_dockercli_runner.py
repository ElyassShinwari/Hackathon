# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The Docker CLI runner without Docker (P2-05b acceptance (g); 14 §2 L129; 04 §6; 05 §1 rules
5 and 7; 03 §1 item 6).

A test-owned fake `docker` executable (a small Python script written into the test's temporary
directory) reports its argv and environment, sleeps, or prints. Fake secrets are generated at
runtime and never written to the repository.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import time
from pathlib import Path

import pytest

from sentinel.config import IGNORED_ENV_KEYS
from sentinel.sandbox.dockercli import (
    DOCKER_ENV_ALLOWLIST,
    DockerCli,
    DockerNotFound,
    DockerRefused,
    DockerTimeout,
)

FAKE_DOCKER = """\
import json, os, subprocess, sys, time
cmd = sys.argv[1]
if cmd == "env":
    if os.path.exists("/proc/self/environ"):
        raw = open("/proc/self/environ", "rb").read().split(b"\\0")
        env = dict(item.decode().split("=", 1) for item in raw if item)
    else:  # no /proc: drop the variable Python's own locale coercion may add (PEP 538)
        env = {k: v for k, v in os.environ.items() if k != "LC_CTYPE"}
    print(json.dumps({"argv": sys.argv, "env": env, "cwd": os.getcwd()}))
elif cmd == "sleep":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    open(sys.argv[2], "w").write(str(child.pid))
    time.sleep(120)
elif cmd == "spew":
    sys.stdout.buffer.write(b"HEAD" + b"x" * (int(sys.argv[2]) - 8) + b"TAIL")
elif cmd == "lines":
    for i in range(5):
        print(f"line {i}", flush=True)
        time.sleep(0.05)
elif cmd == "exit":
    sys.stderr.write("failing\\n")
    sys.exit(int(sys.argv[2]))
"""

#: The `.env` names of 03 §11; none may ever reach the Docker CLI.
ENV_FILE_NAMES = (
    "ANTHROPIC_API_KEY",
    "GITHUB_TOKEN",
    "SENTINEL_DASHBOARD_TOKEN",
    "SENTINEL_AUDIT_KEY",
)


@pytest.fixture
def fake_docker(tmp_path: Path) -> str:
    path = tmp_path / "bin" / "docker"
    path.parent.mkdir()
    path.write_text(f"#!{sys.executable}\n{FAKE_DOCKER}")
    path.chmod(0o755)
    return str(path)


def _gone(pid: int, within: float = 10.0) -> bool:
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        try:  # a zombie awaiting its reaper is dead too (Linux; elsewhere wait for the reap)
            with open(f"/proc/{pid}/stat") as handle:
                if handle.read().split(") ", 1)[1].startswith("Z"):
                    return True
        except OSError:
            pass
        time.sleep(0.05)
    return False


def test_g_argv_starts_with_the_absolute_binary_path(fake_docker: str) -> None:
    runner = DockerCli(docker_path=fake_docker, environ={})
    result = runner.call(["env"], timeout_s=30)
    assert result.returncode == 0
    assert result.argv[0] == fake_docker and os.path.isabs(result.argv[0])
    seen = json.loads(result.stdout)
    assert seen["argv"][0] == fake_docker and seen["argv"][1:] == ["env"]
    assert seen["cwd"] == "/"


def test_g_a_runtime_fake_secret_never_reaches_the_cli_environment(
    fake_docker: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes = {name: secrets.token_hex(24) for name in (*ENV_FILE_NAMES, "SENTINEL_FAKE_SECRET")}
    for name, value in fakes.items():
        monkeypatch.setenv(name, value)
    proxy = secrets.token_hex(12)
    for name in ("HTTP_PROXY", "https_proxy", "ALL_PROXY", "NO_PROXY"):
        monkeypatch.setenv(name, f"http://user:{proxy}@proxy.invalid:3128")
    monkeypatch.setenv("DOCKER_HOST", "unix:///run/fake-docker.sock")
    monkeypatch.setenv("DOCKER_CONFIG", "/nonexistent/docker-config")
    runner = DockerCli(docker_path=fake_docker)  # the real process environment
    env = json.loads(runner.call(["env"], timeout_s=30).stdout)["env"]
    assert set(env) <= set(DOCKER_ENV_ALLOWLIST)
    assert env["DOCKER_HOST"] == "unix:///run/fake-docker.sock"
    assert env["DOCKER_CONFIG"] == "/nonexistent/docker-config"
    assert env.get("PATH") == os.environ["PATH"]
    joined = "\n".join(f"{k}={v}" for k, v in env.items())
    for value in [*fakes.values(), proxy]:
        assert value not in joined
    assert runner.environment == {k: v for k, v in env.items()}


def test_g_the_allowlist_holds_no_env_file_name() -> None:
    names = set(DOCKER_ENV_ALLOWLIST)
    assert names == {
        "PATH",
        "HOME",
        "DOCKER_HOST",
        "DOCKER_CONTEXT",
        "DOCKER_CONFIG",
        "DOCKER_CERT_PATH",
        "DOCKER_TLS_VERIFY",
    }
    assert not names & set(ENV_FILE_NAMES) and not names & set(IGNORED_ENV_KEYS)


def test_g_a_hung_call_ends_at_its_timeout_and_its_process_group_dies(
    fake_docker: str, tmp_path: Path
) -> None:
    runner = DockerCli(docker_path=fake_docker, environ={})
    pid_file = tmp_path / "grandchild.pid"
    started = time.monotonic()
    with pytest.raises(DockerTimeout) as caught:
        runner.call(["sleep", str(pid_file)], timeout_s=0.5)
    assert time.monotonic() - started < 8
    assert str(tmp_path) not in str(caught.value)
    assert _gone(int(pid_file.read_text()))


def test_g_large_output_is_bounded_with_head_tail_and_total(fake_docker: str) -> None:
    runner = DockerCli(docker_path=fake_docker, environ={})
    size = 3 * 1024 * 1024
    result = runner.call(["spew", str(size)], timeout_s=30, max_output_bytes=64 * 1024)
    assert result.stdout_truncated and result.stdout_total == size
    assert result.stdout.startswith(b"HEAD") and result.stdout.endswith(b"TAIL")
    assert len(result.stdout) < 3 * 64 * 1024
    assert b"bytes omitted" in result.stdout
    small = runner.call(["spew", "100"], timeout_s=30)
    assert not small.stdout_truncated and len(small.stdout) == 100


def test_g_exit_status_is_a_fact(fake_docker: str) -> None:
    runner = DockerCli(docker_path=fake_docker, environ={})
    result = runner.call(["exit", "3"], timeout_s=30)
    assert result.returncode == 3 and result.stderr == b"failing\n"


def test_g_attached_form_streams_and_has_a_backstop_deadline(
    fake_docker: str, tmp_path: Path
) -> None:
    runner = DockerCli(docker_path=fake_docker, environ={})
    with runner.start(["lines"], timeout_s=30) as proc:
        lines = [proc.stdout.readline() for _ in range(5)]
        assert lines == [f"line {i}\n".encode() for i in range(5)]
        assert proc.wait(10) == 0 and not proc.deadline_hit
    pid_file = tmp_path / "attached.pid"
    with runner.start(["sleep", str(pid_file)], timeout_s=0.5) as proc:
        assert proc.wait(10) is not None
        assert proc.deadline_hit
    assert _gone(int(pid_file.read_text()))


@pytest.mark.parametrize(
    "args",
    [[], ["--host=tcp://example.invalid:2375", "ps"], ["-H", "x", "ps"], ["ps", "a\x00b"], "ps"],
)
def test_g_arguments_are_a_list_starting_with_a_subcommand(fake_docker: str, args) -> None:  # type: ignore[no-untyped-def]
    runner = DockerCli(docker_path=fake_docker, environ={})
    with pytest.raises(DockerRefused):
        runner.call(args, timeout_s=5)


def test_g_timeouts_must_be_bounded(fake_docker: str) -> None:
    runner = DockerCli(docker_path=fake_docker, environ={})
    for bad in (0, -1, 10_000, True):
        with pytest.raises(DockerRefused):
            runner.call(["env"], timeout_s=bad)


def test_g_binary_path_must_be_absolute_and_executable(tmp_path: Path) -> None:
    plain = tmp_path / "docker"
    plain.write_text("#!/bin/sh\n")
    plain.chmod(0o644)
    for bad in ("docker", "bin/docker", str(plain), str(tmp_path / "missing")):
        with pytest.raises(DockerNotFound):
            DockerCli(docker_path=bad, environ={})


def test_g_default_resolution_gives_an_absolute_path() -> None:
    try:
        runner = DockerCli(environ={"PATH": "relative/bin:"})
    except DockerNotFound:
        pytest.skip("no Docker CLI installed on this machine")
    assert os.path.isabs(runner.path)
    assert "relative" not in runner.path
