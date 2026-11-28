# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Test-only support for the GitHub forge (P3-04a): a hand-written fake GitHub and a harness.

HAND-WRITTEN, NOT RECORDED: `FakeGithub` is a stateful stand-in written from GitHub's documented
REST shapes. It is never called "recorded" (CL rule 3). No test here touches the network: the
HTTP layer is an `httpx.MockTransport`, and the "remote" is a local bare repository that a
stand-in pusher fills (the https push itself is covered by the recording-git test).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from pydantic import SecretStr

from forge_support import (
    GIT,
    EventSinkDouble,
    Harness,
    PermitDouble,
    build_harness,
    plumb,
)
from sentinel.domain.run import CancellationToken, KillFlag
from sentinel.forge.github import GithubForge
from sentinel.forge.github_api import GithubApi
from sentinel.hostgit import HostGit

OWNER_REPO = "example-org/roombook-sandbox"
FAKE_TOKEN = "fake-" + "t" * 8  # replaced per test by a runtime-random value where it matters

_ = GIT


@dataclass
class FakeGithub:
    """Answers the allowlisted endpoints. Records every request (method, path, query, auth)."""

    remote: Path
    prs: dict[str, dict[str, Any]] = field(default_factory=dict)
    requests: list[tuple[str, str, dict[str, str], bool]] = field(default_factory=list)
    #: A callable that may raise or return a response for the next POST (a failure injection).
    post_hook: Callable[[httpx.Request], httpx.Response | None] | None = None
    #: Create the PR but lose the answer (timeout): the lost-response simulation.
    lose_next_post: bool = False
    #: Further PRs the list endpoint returns for any head (a duplicate-match simulation).
    extra_listed: list[dict[str, Any]] = field(default_factory=list)

    def _branch_sha(self, branch: str) -> str | None:
        if not self.remote.is_dir():
            return None
        out = plumb(self.remote, "for-each-ref", "--format=%(objectname) %(refname)")
        for line in out.splitlines():
            sha, _, ref = line.partition(" ")
            if ref == f"refs/heads/{branch}":
                return sha
        return None

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        query = dict(request.url.params)
        self.requests.append((request.method, path, query, "authorization" in request.headers))
        pulls = f"/repos/{OWNER_REPO}/pulls"
        if request.method == "GET" and path == pulls:
            head = query.get("head", "")
            branch = head.partition(":")[2]
            found = ([self.prs[branch]] if branch in self.prs else []) + list(self.extra_listed)
            return httpx.Response(200, json=found)
        if request.method == "POST" and path == pulls:
            if self.post_hook is not None:
                answer = self.post_hook(request)
                if answer is not None:
                    return answer
            body = json.loads(request.content)
            branch = body["head"]
            sha = self._branch_sha(branch)
            if sha is None:
                return httpx.Response(422, json={"message": "Validation Failed"})
            if branch in self.prs:
                return httpx.Response(422, json={"message": "already exists"})
            number = len(self.prs) + 1
            self.prs[branch] = {
                "number": number,
                "state": "open",
                "html_url": f"https://github.com/{OWNER_REPO}/pull/{number}",
                "title": body["title"],
                "body": body["body"],
                "head": {"ref": branch, "sha": sha, "repo": {"full_name": OWNER_REPO}},
                "base": {"ref": body["base"], "repo": {"full_name": OWNER_REPO}},
            }
            if self.lose_next_post:
                self.lose_next_post = False
                raise httpx.ReadTimeout("lost response", request=request)
            return httpx.Response(201, json=self.prs[branch])
        return httpx.Response(404, json={"message": "Not Found"})


class StandInPusher:
    """Pushes into a local bare repository instead of github.com (offline). It checks the URL the
    forge would have used and the ref, then reuses the local `file` push of the hardened runner."""

    def __init__(self, git: HostGit, remote: Path, source: Path) -> None:
        self._git = git
        self._remote = remote
        self._source = source
        self.urls: list[str] = []
        self.fail_with: Exception | None = None

    def push_https(self, git_dir: Path, remote_url: str, oid: str, dst_ref: str) -> None:
        self.urls.append(remote_url)
        assert remote_url == f"https://github.com/{OWNER_REPO}.git"
        if self.fail_with is not None:
            raise self.fail_with
        if not (self._remote / "HEAD").is_file():
            self._remote.parent.mkdir(parents=True, exist_ok=True)
            self._git.clone_bare(self._source, self._remote)
        self._git.push(git_dir, self._remote, oid, dst_ref, protocol="file")


@dataclass
class GithubParts:
    fake: FakeGithub
    pusher: StandInPusher
    api: GithubApi


def build_github_harness(
    tmp: Path,
    *,
    token: SecretStr | None = None,
    pusher: Any = None,
    max_prs_per_hour: int = 5,
) -> Harness:
    """A `Harness` whose forge is the GitHub forge over the fake API and the stand-in pusher."""
    base = build_harness(tmp)
    data = tmp / "data"
    remote = base.forge_dir / f"{base.repo_id}.git"
    fake = FakeGithub(remote=remote)
    api = GithubApi(
        owner_repo=OWNER_REPO,
        token=token or SecretStr("fake-token-value"),
        transport=httpx.MockTransport(fake.handler),
    )
    stand_in = StandInPusher(HostGit(tmp / "state" / "push", timeout_s=30.0), remote, base.source)
    permits = PermitDouble()
    events = EventSinkDouble()
    kill = KillFlag()
    extra_kwargs: dict[str, Any] = {"max_prs_per_hour": max_prs_per_hour}
    forge = GithubForge(
        git=base.runner,
        pusher=pusher or stand_in,
        api=api,
        permits=permits,
        events=events,
        kill_flag=kill,
        repo_id=base.repo_id,
        forge_dir=base.forge_dir,
        records_dir=base.records_dir,
        source_for=lambda _repo: base.source,
        default_branch_for=lambda _repo: "main",
        **extra_kwargs,
    )
    base.forge = forge  # type: ignore[assignment]
    base.permits = permits
    base.events = events
    base.kill = kill
    base.cancel = CancellationToken()
    base.extra.update(
        {
            "kind": "github",
            "v6": "passed",
            "v6_label": None,
            "compensation": False,
            "push_deferred": True,
            "needs_text": True,
            "parts": GithubParts(fake=fake, pusher=stand_in, api=api),
            "data": data,
        }
    )
    return base
