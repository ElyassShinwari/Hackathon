# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-04r N1: a crash at any point of `open_pr` leaves an open ledger INTENT that the reconciler
reports IN_DOUBT, and a rerun converges. A crash is a `BaseException` that no handler catches."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from forge_support import GIT, Harness
from github_forge_support import GithubParts, build_github_harness
from sentinel.domain.events import EventType

pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH")


class Crash(BaseException):
    """The process dies here (kill -9, power loss)."""


@pytest.fixture
def h(tmp_path) -> Harness:  # type: ignore[no-untyped-def]
    return build_github_harness(tmp_path)


def parts(h: Harness) -> GithubParts:
    return h.extra["parts"]  # type: ignore[no-any-return]


def open_intents(h: Harness) -> list[tuple[str, str]]:
    """(action, external_ref) of every entry whose latest status is INTENT: what the reconciler
    reports IN_DOUBT (killswitch/reconciler.py)."""
    latest: dict[str, tuple[str, str]] = {}
    for d in h.events.drafts:
        entry = d.data["entry"]  # type: ignore[index]
        latest[entry["idempotency_key"]] = (d.type.value, entry["action"], entry["external_ref"])  # type: ignore[assignment]
    return [(a, ref) for (kind, a, ref) in latest.values() if kind == "ledger.intent"]


def staged(h: Harness) -> Any:
    res = h.do_commit()
    h.do_push(res.commit_id)
    return res


def test_a_crash_before_the_push_leaves_an_open_open_pr_intent_and_no_branch(h: Harness) -> None:
    res = staged(h)

    def crash(draft: Any) -> None:
        if draft.type is EventType.LEDGER_INTENT and draft.data["entry"]["action"] == "push_branch":
            raise Crash

    h.events.after_write = crash
    with pytest.raises(Crash):
        h.do_pr(res.commit_id, res.tree_id)
    assert h.remote_branches() == []
    reported = open_intents(h)
    assert ("open_pr", f"refs/heads/{h.branch}") in reported  # the ref it may push is named
    h.events.after_write = None
    h.do_pr(res.commit_id, res.tree_id)  # the rerun converges
    assert f"refs/heads/{h.branch}" in h.remote_branches()
    assert open_intents(h) == []


def test_a_crash_between_the_push_and_the_post_is_reported_not_silent(h: Harness) -> None:
    res = staged(h)

    def crash(request: httpx.Request) -> httpx.Response | None:
        raise Crash

    parts(h).fake.post_hook = crash
    with pytest.raises(Crash):
        h.do_pr(res.commit_id, res.tree_id)
    assert f"refs/heads/{h.branch}" in h.remote_branches()  # pushed
    assert parts(h).fake.prs == {}  # no PR
    assert ("open_pr", f"refs/heads/{h.branch}") in open_intents(h)  # and it is reported
    parts(h).fake.post_hook = None
    record = h.do_pr(res.commit_id, res.tree_id)  # rerun with the same commit: PR lookup, POST
    assert record.external_ref.endswith("/pull/1")
    assert open_intents(h) == []


def test_a_crash_after_the_post_is_closed_by_the_pr_lookup_on_rerun(h: Harness) -> None:
    res = staged(h)

    def crash(*args: Any, **kwargs: Any) -> None:
        raise Crash

    h.forge._store = crash  # type: ignore[attr-defined,method-assign]
    with pytest.raises(Crash):
        h.do_pr(res.commit_id, res.tree_id)
    assert len(parts(h).fake.prs) == 1  # the PR exists on GitHub
    assert not list(h.records_dir.rglob("*.json"))  # but this forge has no record
    assert ("open_pr", f"refs/heads/{h.branch}") in open_intents(h)
    del h.forge._store  # type: ignore[attr-defined]
    record = h.do_pr(res.commit_id, res.tree_id)
    assert record.external_ref.endswith("/pull/1")
    assert len([r for r in parts(h).fake.requests if r[0] == "POST"]) == 1  # no second PR
    assert open_intents(h) == []
    assert len(list(h.records_dir.rglob("*.json"))) == 1


def test_a_clone_config_with_include_or_includeif_is_refused(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from sentinel.forge.github_git import ASKPASS_HELPER
    from sentinel.hostgit import GitRefused, HostGit

    git = HostGit(tmp_path / "state")
    for section in ("[include]\n\tpath = /tmp/evil", '[includeIf "gitdir:/"]\n\tpath = /tmp/evil'):
        clone = tmp_path / f"c{abs(hash(section))}.git"
        clone.mkdir()
        (clone / "config").write_text("[core]\n\tbare = true\n" + section + "\n")
        with pytest.raises(GitRefused):
            git.push_with_askpass(
                clone,
                "https://github.com/example-org/r.git",
                "a" * 40,
                "refs/heads/sentinel/01JDQ8Z5V3W6X7Y8Z9ABCDEFGH",
                secret="x" * 8,
                helper=ASKPASS_HELPER,
            )
