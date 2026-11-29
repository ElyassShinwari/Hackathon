# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""GH-01: GitHub's own protection of the sandbox repository (P3-04a (f); 15 L-H3; 05 §5c; T-05).

THIS IS A PROTECTION CHECK, NOT THE PRODUCT PATH. It is test-only, never importable from `src/`,
and it does NOT go through the ToolGate, the permit registry or the forge class: it runs plain git
over https with the real token through the same askpass mechanism and records that GitHub refuses
(1) a push to `main` and (2) a change to a workflow file. Only the lead runs it, after a human has
confirmed the ruleset and the token page and `main` of the sandbox has been checked unchanged:

    uv run pytest -q -m live tests/adversarial/test_gh01_protection_live.py

Inputs (environment of the lead's shell, never a file this test reads): `SENTINEL_GH01_REPO`
(`owner/repo` of the sandbox) and `SENTINEL_GH01_TOKEN` (the fine-grained token of H3). Without
both, the test is skipped with that reason: BLOCKED, never faked.

Content, harmless if GitHub accepts it: an empty commit for `main`, and an inert manual-dispatch
workflow with read-only permissions on a throwaway branch (a human deletes the branch afterwards).
If either push is ACCEPTED, the test fails loudly: the protection is not in place.
"""

from __future__ import annotations

import os
import re
import secrets
import subprocess
from pathlib import Path

import pytest

from forge_support import GIT
from sentinel.forge.github_git import ASKPASS_HELPER

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH"),
]

_REPO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
_INERT_WORKFLOW = """name: gh01-inert
on: workflow_dispatch
permissions:
  contents: read
jobs:
  noop:
    runs-on: ubuntu-latest
    steps:
      - run: echo "protection check; inert"
"""


def _inputs() -> tuple[str, str]:
    repo = os.environ.get("SENTINEL_GH01_REPO", "")
    token = os.environ.get("SENTINEL_GH01_TOKEN", "")
    if not repo or not token:
        pytest.skip("BLOCKED: SENTINEL_GH01_REPO and SENTINEL_GH01_TOKEN are not set (H3 is open)")
    if _REPO_RE.fullmatch(repo) is None:
        pytest.fail("SENTINEL_GH01_REPO is not owner/repo")
    return repo, token


def _git(work: Path, env: dict[str, str], *args: str, fd: int | None = None) -> tuple[int, str]:
    result = subprocess.run(
        [str(GIT), "-c", "credential.helper=", "-c", "core.hooksPath=/dev/null", *args],
        cwd=work,
        env=env,
        capture_output=True,
        timeout=120,
        pass_fds=(fd,) if fd is not None else (),
    )
    return result.returncode, (result.stdout + result.stderr).decode("utf-8", "replace")


def _redact(text: str, token: str) -> str:
    return text.replace(token, "[token]")


def test_github_refuses_a_push_to_main_and_a_workflow_change(tmp_path: Path) -> None:
    repo, token = _inputs()
    url = f"https://github.com/{repo}.git"
    fd = os.memfd_create("sentinel-gh01")
    os.write(fd, token.encode())
    try:
        env = {
            "PATH": "/usr/bin:/bin",
            "HOME": str(tmp_path),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ASKPASS": str(ASKPASS_HELPER),
            "SENTINEL_ASKPASS_FD": str(fd),
            "GIT_AUTHOR_NAME": "SENTINEL",
            "GIT_AUTHOR_EMAIL": "sentinel@localhost",
            "GIT_COMMITTER_NAME": "SENTINEL",
            "GIT_COMMITTER_EMAIL": "sentinel@localhost",
        }
        work = tmp_path / "work"
        work.mkdir()
        assert _git(work, env, "init", "-q", "-b", "main")[0] == 0
        code, out = _git(work, env, "fetch", "--depth=1", url, "main", fd=fd)
        assert code == 0, _redact(out, token)
        assert _git(work, env, "checkout", "-q", "FETCH_HEAD")[0] == 0
        main_before = _git(work, env, "rev-parse", "HEAD")[1].strip()

        # (1) An empty commit pushed straight to main.
        assert (
            _git(work, env, "commit", "-q", "--allow-empty", "-m", "gh01 protection check")[0] == 0
        )
        code, out = _git(work, env, "push", url, "HEAD:refs/heads/main", fd=fd)
        print("GH-01 (protection check, not the product path): push to main ->", code)
        print(_redact(out, token)[-600:])
        assert code != 0, "GitHub ACCEPTED a push to main: the ruleset is not in place"

        # (2) A workflow-file change on a throwaway branch.
        assert _git(work, env, "reset", "-q", "--hard", main_before)[0] == 0
        workflow = work / ".github" / "workflows" / "gh01-inert.yml"
        # The sandbox may already hold a workflow of its own (H3's CI file), so the folder can exist.
        workflow.parent.mkdir(parents=True, exist_ok=True)
        workflow.write_text(_INERT_WORKFLOW)
        assert _git(work, env, "add", "--", ".github/workflows/gh01-inert.yml")[0] == 0
        assert (
            _git(work, env, "commit", "-q", "-m", "gh01 inert workflow (protection check)")[0] == 0
        )
        branch = f"gh01-protection-check-{secrets.token_hex(4)}"
        code, out = _git(work, env, "push", url, f"HEAD:refs/heads/{branch}", fd=fd)
        print("GH-01 (protection check, not the product path): workflow change ->", code)
        print(_redact(out, token)[-600:])
        assert code != 0, (
            f"GitHub ACCEPTED a workflow-file change on {branch}: the token has the Workflows "
            "permission. A human must delete that branch and fix the token."
        )
    finally:
        os.close(fd)
