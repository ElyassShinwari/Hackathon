# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Regression tests for the P3-04r findings on `HostGit.push_with_askpass` (M1, L4, L5).

Each fails on 6ca2104 (the secret was instance state; a failed start was IN_DOUBT; the helper
answered every prompt; the clone's config was trusted)."""

from __future__ import annotations

import secrets
import stat
import subprocess
import subprocess as sp
import threading
from pathlib import Path

import pytest

from sentinel import hostgit
from sentinel.forge.github_git import ASKPASS_HELPER
from sentinel.hostgit import GitNotStarted, GitRefused, HostGit

URL = "https://github.com/example-org/roombook-sandbox.git"
OID = "a" * 40
REF = "refs/heads/sentinel/01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"


def slow_git(tmp: Path) -> tuple[HostGit, Path]:
    """A fake git: a push sleeps (keeping its window open); every call records env and fds."""
    log = tmp / "log"
    log.mkdir()
    script = tmp / "slow.sh"
    script.write_text(
        f"""#!/bin/sh
for a in "$@"; do
  if [ "$a" = "--version" ]; then echo "git version 2.43.0"; exit 0; fi
  if [ "$a" = "push" ]; then kind=push; fi
done
kind=${{kind:-other}}
env | sort > {log}/$kind.env
ls /proc/$$/fd | wc -l > {log}/$kind.fds
if [ "$kind" = push ]; then sleep 2; else echo "{"0" * 40}"; fi
exit 0
"""
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return HostGit(tmp / "state", git_path=str(script), timeout_s=20.0), log


def test_a_concurrent_operation_on_the_same_instance_sees_no_secret(tmp_path: Path) -> None:
    git, log = slow_git(tmp_path)
    clone = tmp_path / "c.git"
    clone.mkdir()
    token = "tk" + secrets.token_hex(12)
    pusher = threading.Thread(
        target=lambda: git.push_with_askpass(
            clone, URL, OID, REF, secret=token, helper=ASKPASS_HELPER
        )
    )
    pusher.start()
    try:
        while not (log / "push.env").exists():  # the push window is open
            pass
        for _ in range(3):
            try:
                git.resolve_commit(clone, "refs/heads/main")
            except hostgit.HostGitError:
                pass  # the fake prints no object; only the recorded environment matters
    finally:
        pusher.join()
    push_env = (log / "push.env").read_text()
    other_env = (log / "other.env").read_text()
    assert "GIT_ASKPASS" in push_env and "SENTINEL_ASKPASS_FD" in push_env
    assert "GIT_ASKPASS" not in other_env and "SENTINEL_ASKPASS_FD" not in other_env
    assert int((log / "push.fds").read_text()) == int((log / "other.fds").read_text()) + 1
    assert token not in push_env and token not in other_env


def test_the_instance_keeps_no_secret_state(tmp_path: Path) -> None:
    git, _log = slow_git(tmp_path)
    assert not [n for n in vars(git) if "askpass" in n.lower() or "secret" in n.lower()]


def test_an_https_push_without_the_operation_gets_no_askpass(tmp_path: Path) -> None:
    git, log = slow_git(tmp_path)
    clone = tmp_path / "c.git"
    clone.mkdir()
    git.push(clone, URL, OID, REF, protocol="https")
    assert "GIT_ASKPASS" not in (log / "push.env").read_text()


def test_a_process_that_cannot_start_is_not_started_never_in_doubt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    git, _log = slow_git(tmp_path)
    clone = tmp_path / "c.git"
    clone.mkdir()

    def broken(*args: object, **kwargs: object) -> None:
        raise OSError("no such executable")

    monkeypatch.setattr(hostgit, "_popen", broken)
    with pytest.raises(GitNotStarted):
        git.push_with_askpass(clone, URL, OID, REF, secret="x" * 8, helper=ASKPASS_HELPER)
    assert issubclass(GitNotStarted, GitRefused)  # a ledger FAILED, never IN_DOUBT


@pytest.mark.parametrize(
    "section",
    [
        '[url "https://evil.example/"]\n\tpushInsteadOf = https://github.com/',
        "[http]\n\tproxy = x",
        "[credential]\n\thelper = x",
    ],
)
def test_a_redirecting_clone_config_is_refused_before_any_process(
    tmp_path: Path, section: str
) -> None:
    git, log = slow_git(tmp_path)
    clone = tmp_path / "c.git"
    clone.mkdir()
    (clone / "config").write_text("[core]\n\tbare = true\n" + section + "\n")
    with pytest.raises(GitRefused):
        git.push_with_askpass(clone, URL, OID, REF, secret="x" * 8, helper=ASKPASS_HELPER)
    assert not (log / "push.env").exists()


def test_the_helper_answers_only_the_two_github_prompts(tmp_path: Path) -> None:
    env = {"PATH": "/usr/bin:/bin", "SENTINEL_ASKPASS_FD": "9"}

    def ask(prompt: str) -> sp.CompletedProcess[bytes]:
        return subprocess.run([str(ASKPASS_HELPER), prompt], env=env, capture_output=True)

    assert ask("Username for 'https://github.com': ").stdout.strip() == b"x-access-token"
    for other in (
        "Username for 'https://evil.example': ",
        "Password for 'https://x-access-token@evil.example': ",
        "Password for 'https://github.com.evil.example': ",
        "Password for 'https://github.com': ",
    ):
        done = ask(other)
        assert done.returncode != 0 and done.stdout == b""


def test_a_world_writable_helper_is_refused(tmp_path: Path) -> None:
    git, log = slow_git(tmp_path)
    helper = tmp_path / "ask.sh"
    helper.write_text("#!/bin/sh\nexit 1\n")
    helper.chmod(0o757)
    clone = tmp_path / "c.git"
    clone.mkdir()
    with pytest.raises(GitRefused):
        git.push_with_askpass(clone, URL, OID, REF, secret="x" * 8, helper=helper)
    assert not (log / "push.env").exists()
