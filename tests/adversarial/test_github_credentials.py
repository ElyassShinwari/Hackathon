# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Credential hygiene of the GitHub push, offline (SEC-01 variant; REG T-10; P3-04a acceptance d).

A recording stand-in for the git executable is the process the runner starts. It records its
argv and environment, then calls the `GIT_ASKPASS` helper exactly as git would, and records only
a hash of what the helper printed. The fake token is generated at runtime; the test proves it is
in no argv, environment, URL, git config, event or file, and readable only through the inherited
descriptor. No network; no real git push.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import stat
from pathlib import Path

import pytest
from pydantic import SecretStr

from forge_support import GIT, Harness, tree_files
from github_forge_support import build_github_harness
from sentinel.forge import ForgeFailed, ForgeInDoubt
from sentinel.forge.github_git import ASKPASS_HELPER, TokenPusher
from sentinel.hostgit import HostGit, HostGitError

pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH")

URL = "https://github.com/example-org/roombook-sandbox.git"
OID = "a" * 40
REF = "refs/heads/sentinel/01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"


def fake_git(tmp: Path, *, exit_code: int = 0, stderr: str = "") -> tuple[Path, Path]:
    """A stand-in git: answers --version, and on any other call records and runs the askpass."""
    log = tmp / "gitlog"
    log.mkdir()
    script = tmp / "fakegit.sh"
    script.write_text(
        f"""#!/bin/sh
for a in "$@"; do
  if [ "$a" = "--version" ]; then echo "git version 2.43.0"; exit 0; fi
done
printf '%s\\n' "$@" > {log}/argv
env | sort > {log}/env
user=$("$GIT_ASKPASS" "Username for 'https://github.com': ")
printf '%s' "$user" > {log}/user
"$GIT_ASKPASS" "Password for 'https://x-access-token@github.com': " | sha256sum > {log}/pw.sha
"$GIT_ASKPASS" "Something else: " > {log}/other 2>/dev/null; echo $? > {log}/other.rc
ls /proc/self/fd | wc -l > {log}/fdcount
echo {stderr!r} >&2
exit {exit_code}
"""
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script, log


def push_once(tmp: Path, token: str, **fake: object) -> tuple[Path, HostGit]:
    script, log = fake_git(tmp, **fake)  # type: ignore[arg-type]
    git = HostGit(tmp / "state", git_path=str(script), timeout_s=20.0)
    git_dir = tmp / "clone.git"
    git_dir.mkdir()
    git.push_with_askpass(git_dir, URL, OID, REF, secret=token, helper=ASKPASS_HELPER)
    return log, git


def test_the_token_is_only_readable_through_the_inherited_descriptor(tmp_path: Path) -> None:
    token = "tk" + secrets.token_hex(16)
    fds_before = len(os.listdir("/proc/self/fd"))
    log, _git = push_once(tmp_path, token)
    argv = (log / "argv").read_text()
    env = (log / "env").read_text()
    # What git was started with: URL without credentials, never forced, fixed hardening.
    assert URL in argv.splitlines()
    assert "--end-of-options" in argv.splitlines()
    assert f"{OID}:{REF}" in argv.splitlines()
    assert not any(
        a.startswith(("--force", "+", "--mirror", "--delete")) for a in argv.splitlines()
    )
    assert "protocol.allow=never" in argv and "protocol.https.allow=always" in argv
    assert "credential.helper=" in argv.splitlines()
    assert "http.followRedirects=false" in argv.splitlines()
    assert "core.hooksPath=/dev/null" in argv
    # The token is in no argv, no environment, no URL.
    for blob in (argv, env):
        assert token not in blob
    assert "@github.com" not in argv and "x-access-token" not in argv
    env_map = dict(line.split("=", 1) for line in env.splitlines() if "=" in line)
    assert env_map["GIT_ASKPASS"] == str(ASKPASS_HELPER)
    assert env_map["SENTINEL_ASKPASS_FD"].isdigit()
    assert env_map["GIT_CONFIG_GLOBAL"] == "/dev/null" and env_map["GIT_CONFIG_NOSYSTEM"] == "1"
    assert env_map["GIT_TERMINAL_PROMPT"] == "0"
    allowed = {"GIT_ASKPASS", "SENTINEL_ASKPASS_FD", "GIT_TERMINAL_PROMPT"}
    assert not [k for k in env_map if k not in allowed and ("TOKEN" in k or "PASS" in k)]
    # The helper, run as git runs it, gives the user name and the exact token (by hash).
    assert (log / "user").read_text().strip() == "x-access-token"
    expected = hashlib.sha256(token.encode()).hexdigest()
    assert (log / "pw.sha").read_text().split()[0] == expected
    assert (log / "other.rc").read_text().strip() == "1"  # an unknown prompt gets nothing
    # Only the one extra descriptor was passed, and ours is closed again.
    assert len(os.listdir("/proc/self/fd")) == fds_before
    # No file anywhere under the test directory holds the token.
    for path in tree_files(tmp_path):
        assert token.encode() not in path.read_bytes(), path


def test_the_helper_holds_no_secret_and_fails_without_a_descriptor() -> None:
    text = ASKPASS_HELPER.read_text()
    assert "x-access-token" in text and "/proc/self/fd/" in text
    assert os.access(ASKPASS_HELPER, os.X_OK)
    import subprocess

    out = subprocess.run(
        [str(ASKPASS_HELPER), "Password for 'https://github.com': "],
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
    )
    assert out.returncode != 0 and out.stdout == b""


def test_an_empty_token_or_a_non_github_url_never_starts_a_process(tmp_path: Path) -> None:
    script, log = fake_git(tmp_path)
    git = HostGit(tmp_path / "state", git_path=str(script))
    clone = tmp_path / "c.git"
    clone.mkdir()
    with pytest.raises(HostGitError):
        git.push_with_askpass(clone, URL, OID, REF, secret="", helper=ASKPASS_HELPER)
    for bad in (
        "http://github.com/example-org/r.git",
        "https://user:pw@github.com/example-org/r.git",
        "https://evil.example/example-org/r.git",
        "https://github.com.evil.example/o/r.git",
        "file:///tmp/x",
    ):
        with pytest.raises(HostGitError):
            git.push_with_askpass(
                clone, bad, OID, REF, secret="tk" + secrets.token_hex(8), helper=ASKPASS_HELPER
            )
    for bad_ref in ("refs/heads/--force", "refs/tags/x", "HEAD", "+refs/heads/x"):
        with pytest.raises(HostGitError):
            git.push_with_askpass(
                clone, URL, OID, bad_ref, secret="tk" + secrets.token_hex(8), helper=ASKPASS_HELPER
            )
    assert not (log / "argv").exists()


def test_a_forced_push_failure_leaves_the_token_nowhere(tmp_path: Path) -> None:
    token = "tk" + secrets.token_hex(16)
    script, _log = fake_git(tmp_path, exit_code=128, stderr="fatal: the remote end hung up")
    git = HostGit(tmp_path / "state", git_path=str(script), timeout_s=20.0)
    h: Harness = build_github_harness(
        tmp_path / "h", token=SecretStr(token), pusher=TokenPusher(git, SecretStr(token))
    )
    res = h.do_commit()
    with pytest.raises(ForgeInDoubt) as info:
        h.do_push(res.commit_id)
        h.settle(res)
    assert token not in str(info.value) and token not in repr(info.value)
    import traceback

    assert token not in "".join(traceback.format_exception(info.value))
    dumped = json.dumps([d.model_dump(mode="json") for d in h.events.drafts])
    assert token not in dumped
    hits = [p for p in tree_files(tmp_path) if token.encode() in p.read_bytes()]
    assert hits == []  # a grep of the run's data directory gives 0 hits


def test_a_git_refusal_names_a_class_and_never_git_stderr(tmp_path: Path) -> None:
    token = "tk" + secrets.token_hex(16)
    script, _ = fake_git(tmp_path, exit_code=128, stderr="fatal: Authentication failed for 'x'")
    git = HostGit(tmp_path / "state", git_path=str(script), timeout_s=20.0)
    h = build_github_harness(
        tmp_path / "h", token=SecretStr(token), pusher=TokenPusher(git, SecretStr(token))
    )
    res = h.do_commit()
    with pytest.raises(ForgeFailed) as info:
        h.do_push(res.commit_id)
        h.settle(res)
    assert str(info.value) == "the push failed (auth)"


def test_runtime_commits_carry_the_fixed_sentinel_identity(tmp_path: Path) -> None:
    from forge_support import plumb

    h = build_github_harness(tmp_path)
    res = h.do_commit()
    raw = plumb(h.run_git, "cat-file", "-p", res.commit_id)
    header = raw.partition("\n\n")[0]
    assert "author SENTINEL <sentinel@localhost>" in header
    assert "committer SENTINEL <sentinel@localhost>" in header


def test_real_git_reads_the_token_through_the_helper_and_descriptor(tmp_path: Path) -> None:
    """Git itself, against a loopback HTTP stub (no external network): the prompt sequence works,
    the user name is `x-access-token`, and the password is the token from the descriptor."""
    import base64
    import http.server
    import subprocess
    import threading

    token = "tk" + secrets.token_hex(16)
    seen: list[tuple[str, str]] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            auth = self.headers.get("Authorization")
            if not auth:
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="stub"')
                self.end_headers()
                return
            user, _, password = base64.b64decode(auth.split()[1]).decode().partition(":")
            seen.append((user, password))
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    fd = os.memfd_create("sentinel-test")
    try:
        os.write(fd, token.encode())
        # The shipped helper answers only github.com prompts (P3-04r L5); the loopback stub
        # needs a permissive twin of it.
        twin = tmp_path / "askpass_any.sh"
        twin.write_text(
            '#!/bin/sh\ncase "$1" in\n  Username*) echo x-access-token ;;\n'
            '  Password*) exec cat "/proc/self/fd/$SENTINEL_ASKPASS_FD" ;;\nesac\n'
        )
        twin.chmod(0o755)
        env = {
            "PATH": "/usr/bin:/bin",
            "HOME": str(tmp_path),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ASKPASS": str(twin),
            "SENTINEL_ASKPASS_FD": str(fd),
        }
        url = f"http://127.0.0.1:{server.server_port}/x.git"
        subprocess.run(
            [str(GIT), "-c", "credential.helper=", "ls-remote", url],
            env=env,
            pass_fds=(fd,),
            capture_output=True,
            timeout=20,
            cwd=tmp_path,
        )
    finally:
        os.close(fd)
        server.shutdown()
    assert seen == [("x-access-token", token)]
