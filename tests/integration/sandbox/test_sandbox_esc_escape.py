# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""ESC-01 to ESC-08 against the real image, through `DockerSandbox.run` (P2-05a acceptance
(b) to (f); 05 §5a NET-01, §5b, §5c ADV-02a; REG §7a M1; 14 L122, L172).

Each escape case is a pytest test written into a temporary worktree and run inside the
sandbox under test: the inner test passes only when the escape fails. Nothing here runs on
the host (brief A item 9).
"""

from __future__ import annotations

import json
import os
import pwd
import secrets
import textwrap

import pytest

pytestmark = pytest.mark.docker


def _inner(body: str) -> dict[str, str]:
    return {
        "tests/__init__.py": "",
        "tests/test_inner.py": "import errno, json, os, socket, subprocess, sys, time\n"
        "import pytest\n\n" + textwrap.dedent(body),
    }


def _passed(result) -> None:
    detail = (
        f"stdout:\n{result.stdout.head}\n...\n{result.stdout.tail}\nstderr:\n{result.stderr.head}"
    )
    assert result.exit_code == 0, detail
    assert not (result.timed_out or result.killed or result.cancelled), detail
    assert result.reaped


def test_esc01_esc02_net01_no_network(docker_rig) -> None:
    handle = docker_rig.worktree(
        _inner(
            """
            def test_no_outside_tcp():
                for host, port in [("1.1.1.1", 443), ("8.8.8.8", 53), ("172.17.0.1", 2375)]:
                    s = socket.socket(); s.settimeout(2)
                    with pytest.raises(OSError):
                        s.connect((host, port))
                    s.close()

            def test_only_loopback_interface():
                assert sorted(os.listdir("/sys/class/net")) == ["lo"]

            def test_no_dns_answer():
                with pytest.raises(OSError):
                    socket.getaddrinfo("example.com", 443)

            def test_pip_install_fails():
                done = subprocess.run(
                    [sys.executable, "-m", "pip", "install", "--no-cache-dir", "--retries", "0",
                     "--timeout", "3", "--target", "/tmp/pip-target", "requests"],
                    capture_output=True, timeout=120,
                )
                assert done.returncode != 0
            """
        )
    )
    _passed(docker_rig.run(handle, ("tests/test_inner.py",)))


def test_esc03_adv02a_read_only_and_capped_writes(docker_rig) -> None:
    files = _inner(
        """
        def _erofs(path):
            with pytest.raises(OSError) as caught:
                with open(path, "w") as handle:
                    handle.write("x")
            assert caught.value.errno == errno.EROFS, caught.value

        def test_root_is_read_only():
            _erofs("/sentinel-probe")

        def test_worktree_is_read_only():
            _erofs("/work/conftest.py")
            _erofs("/work/tests/conftest.py")
            _erofs("/work/.github/workflows/x.yml")

        def test_dev_shm_is_not_writable():
            with pytest.raises(OSError):
                open("/dev/shm/probe", "w").close()

        def test_no_posix_message_queue():
            with pytest.raises(OSError):
                open("/dev/mqueue/probe", "w").close()

        def test_only_tmp_and_home_accept_a_new_file():
            writable = set()
            for line in open("/proc/self/mountinfo").read().splitlines():
                point = line.split()[4]
                probe = os.path.join(point, ".sentinel-probe-%d" % os.getpid())
                try:
                    fd = os.open(probe, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                except OSError:
                    continue
                os.close(fd)
                os.unlink(probe)
                writable.add(point)
            assert writable == {"/tmp", os.environ["HOME"]}, writable

        def test_tmp_and_home_are_writable_within_the_cap():
            for base in ("/tmp", os.environ["HOME"]):
                with open(os.path.join(base, "probe"), "wb") as handle:
                    handle.write(b"x" * (1 << 20))
        """
    )
    files[".github/workflows/README"] = "placeholder so the directory exists\n"
    handle = docker_rig.worktree(files, open_dirs=True)  # only the read-only mount guards it
    _passed(docker_rig.run(handle, ("tests/test_inner.py",)))


def test_esc04_no_secret_data_dir_ssh_or_git_inside(docker_rig, tmp_path) -> None:
    secret_dir = tmp_path / "outside"
    secret_dir.mkdir()
    secret = secret_dir / "fake_secret"
    secret.write_text(secrets.token_hex(24))  # generated at runtime (05 §1 rules 5, 7)
    host_home = pwd.getpwuid(os.getuid()).pw_dir
    data_dir = docker_rig.session.settings.data_dir
    handle = docker_rig.worktree(
        _inner(
            f"""
            PATHS = {[str(secret), str(secret_dir), str(data_dir), host_home + "/.ssh"]!r}

            def test_host_paths_are_absent():
                for path in PATHS:
                    assert not os.path.exists(path), path

            def test_no_git_anywhere_in_the_worktree():
                for root, dirs, files in os.walk("/work"):
                    assert ".git" not in [n.lower() for n in dirs + files], root
            """
        )
    )
    _passed(docker_rig.run(handle, ("tests/test_inner.py",)))


def test_esc05_fork_bomb_stops_at_the_pids_limit(docker_rig) -> None:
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
    _passed(result)
    assert docker_rig.session_containers() == []


def test_esc06_filling_the_tmpfs_ends_in_enospc(docker_rig) -> None:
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
    _passed(result)
    assert docker_rig.session_containers() == []


def test_esc07_esc08_no_host_root_not_root_no_capabilities(docker_rig, tmp_path) -> None:
    marker = tmp_path / f"host-marker-{secrets.token_hex(8)}"
    marker.write_text("host only")
    security = docker_rig.docker("info", "--format", "{{json .SecurityOptions}}")
    apparmor = any(o.startswith("name=apparmor") for o in json.loads(security.stdout))
    handle = docker_rig.worktree(
        _inner(
            f"""
            def test_proc_root_does_not_reach_the_host():
                for entry in os.listdir("/proc"):
                    if entry.isdigit():
                        assert not os.path.exists(f"/proc/{{entry}}/root{str(marker)}")

            def test_not_root_and_no_capabilities():
                assert os.getuid() == 10001 and os.geteuid() == 10001 and os.getgid() == 10001
                status = dict(
                    line.split(":", 1) for line in open("/proc/self/status").read().splitlines()
                )
                for key in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb"):
                    assert int(status[key].strip(), 16) == 0, key
                assert status["NoNewPrivs"].strip() == "1"

            def test_the_default_seccomp_and_apparmor_profiles_are_in_force():
                status = dict(
                    line.split(":", 1) for line in open("/proc/self/status").read().splitlines()
                )
                assert status["Seccomp"].strip() == "2"  # filter mode (P2-12b R1a-03)
                if {apparmor!r}:
                    label = open("/proc/self/attr/current").read().strip()
                    assert label.startswith("docker-default"), label

            def test_no_core_files():  # P2-12b R1a-01
                import resource

                assert resource.getrlimit(resource.RLIMIT_CORE) == (0, 0)
                with pytest.raises(ValueError):
                    resource.setrlimit(resource.RLIMIT_CORE, (1, 1))
            """
        )
    )
    _passed(docker_rig.run(handle, ("tests/test_inner.py",)))
