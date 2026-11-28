# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`HostGit.push_with_askpass` (14 L196; REG T-10): the one operation that gives git a secret.

A recording stand-in for the git executable is the process the runner starts."""

from __future__ import annotations

import os
import secrets
import stat
from pathlib import Path

import pytest

from sentinel.forge.github_git import ASKPASS_HELPER
from sentinel.hostgit import GitCommandFailed, GitRefused, HostGit

URL = "https://github.com/example-org/roombook-sandbox.git"
OID = "a" * 40
REF = "refs/heads/sentinel/01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"


def make_git(tmp: Path, exit_code: int = 0) -> tuple[HostGit, Path]:
    log = tmp / "log"
    log.mkdir()
    script = tmp / "fake.sh"
    script.write_text(
        f"""#!/bin/sh
for a in "$@"; do
  if [ "$a" = "--version" ]; then echo "git version 2.43.0"; exit 0; fi
done
printf '%s\\n' "$@" > {log}/argv_$$
env | sort > {log}/env_$$
if [ -n "$GIT_ASKPASS" ]; then "$GIT_ASKPASS" "Password for 'https://x-access-token@github.com': " > {log}/pw_$$; fi
exit {exit_code}
"""
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return HostGit(tmp / "state", git_path=str(script), timeout_s=20.0), log


def test_the_token_is_in_no_argv_env_url_or_config_and_the_descriptor_is_closed(
    tmp_path: Path,
) -> None:
    git, log = make_git(tmp_path)
    clone = tmp_path / "c.git"
    clone.mkdir()
    token = "tk" + secrets.token_hex(16)
    before = set(os.listdir("/proc/self/fd"))
    git.push_with_askpass(clone, URL, OID, REF, secret=token, helper=ASKPASS_HELPER)
    assert set(os.listdir("/proc/self/fd")) == before
    (argv_file,) = log.glob("argv_*")
    (env_file,) = log.glob("env_*")
    (pw_file,) = log.glob("pw_*")
    argv, env = argv_file.read_text(), env_file.read_text()
    assert token not in argv and token not in env
    assert "@github.com" not in argv
    lines = argv.splitlines()
    assert "credential.helper=" in lines and "http.followRedirects=false" in lines
    assert pw_file.read_text() == token  # readable only through the descriptor
    assert f"GIT_ASKPASS={ASKPASS_HELPER}" in env
    for path in tmp_path.rglob("*"):
        if path.is_file() and path != pw_file:
            assert token.encode() not in path.read_bytes(), path


def test_askpass_variables_exist_only_inside_that_operation(tmp_path: Path) -> None:
    git, log = make_git(tmp_path)
    clone = tmp_path / "c.git"
    clone.mkdir()
    git.push_with_askpass(
        clone, URL, OID, REF, secret="tk" + secrets.token_hex(8), helper=ASKPASS_HELPER
    )
    git.push(clone, URL, OID, REF, protocol="https")  # an ordinary https push after it
    envs = sorted(log.glob("env_*"), key=lambda p: p.stat().st_mtime_ns)
    assert "GIT_ASKPASS" in envs[0].read_text()
    assert "GIT_ASKPASS" not in envs[1].read_text()
    assert "SENTINEL_ASKPASS_FD" not in envs[1].read_text()


def test_the_descriptor_is_closed_after_a_failed_push(tmp_path: Path) -> None:
    git, _log = make_git(tmp_path, exit_code=128)
    clone = tmp_path / "c.git"
    clone.mkdir()
    before = set(os.listdir("/proc/self/fd"))
    with pytest.raises(GitCommandFailed):
        git.push_with_askpass(
            clone, URL, OID, REF, secret="tk" + secrets.token_hex(8), helper=ASKPASS_HELPER
        )
    assert set(os.listdir("/proc/self/fd")) == before


@pytest.mark.parametrize(
    "bad_url",
    ["http://github.com/o/r.git", "https://u:p@github.com/o/r.git", "https://evil.example/o/r.git"],
)
def test_only_a_credential_free_github_url_is_accepted(tmp_path: Path, bad_url: str) -> None:
    git, log = make_git(tmp_path)
    with pytest.raises(GitRefused):
        git.push_with_askpass(tmp_path, bad_url, OID, REF, secret="x" * 8, helper=ASKPASS_HELPER)
    assert not list(log.glob("argv_*"))


def test_an_empty_secret_or_a_bad_helper_is_refused(tmp_path: Path) -> None:
    git, log = make_git(tmp_path)
    with pytest.raises(GitRefused):
        git.push_with_askpass(tmp_path, URL, OID, REF, secret="", helper=ASKPASS_HELPER)
    for helper in (
        tmp_path / "missing.sh",
        Path("relative.sh"),
        tmp_path / "log",
    ):
        with pytest.raises(GitRefused):
            git.push_with_askpass(tmp_path, URL, OID, REF, secret="x" * 8, helper=helper)
    assert not list(log.glob("argv_*"))
