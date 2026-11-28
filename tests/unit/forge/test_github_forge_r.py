# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Regression tests for the P3-04r findings on the GitHub forge (M2, M3, M4, M7, L4, L6).
Each fails on 6ca2104. Offline: hand-written fake GitHub, local bare repository."""

from __future__ import annotations

import pytest

from forge_support import GIT, Harness, evidence_set
from github_forge_support import GithubParts, build_github_harness
from sentinel.domain.actions import CodeAction
from sentinel.domain.common import new_ulid
from sentinel.forge import ForgeFailed, ForgeInDoubt, ForgeRefused
from sentinel.forge.github_git import TokenPusher
from sentinel.hostgit import HostGit

pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH")


@pytest.fixture
def h(tmp_path) -> Harness:  # type: ignore[no-untyped-def]
    return build_github_harness(tmp_path)


def parts(h: Harness) -> GithubParts:
    return h.extra["parts"]  # type: ignore[no-any-return]


def staged(h: Harness):  # type: ignore[no-untyped-def]
    res = h.do_commit()
    h.do_push(res.commit_id)
    return res


# --- M3: an item branch is never moved -------------------------------------------------------


def test_a_second_descendant_commit_cannot_move_the_pushed_branch(h: Harness) -> None:
    first = staged(h)
    h.do_pr(first.commit_id, first.tree_id)
    second = h.do_commit(base_commit=first.commit_id)  # a fast-forward of the first
    assert second.commit_id != first.commit_id
    consumed = len(h.permits.consumed)
    with pytest.raises(ForgeRefused):
        h.do_push(second.commit_id)
    assert len(h.permits.consumed) == consumed  # refused before the permit is spent
    assert h.remote_branches().count(f"refs/heads/{h.branch}") == 1
    from forge_support import plumb

    assert plumb(h.remote, "rev-parse", f"refs/heads/{h.branch}") == first.commit_id
    h.do_push(first.commit_id)  # the same commit stays idempotent


# --- M4: every precondition runs before the push ----------------------------------------------


@pytest.mark.parametrize("case", ["v6_not_built", "base", "text", "tree", "repo_rate"])
def test_a_refused_pr_leaves_no_pushed_ref(tmp_path, case: str) -> None:  # type: ignore[no-untyped-def]
    pr_text = (lambda _r, _p: ("t" * 300, "b")) if case == "text" else None
    h = build_github_harness(
        tmp_path, pr_text=pr_text, max_prs_per_hour=0 if case == "repo_rate" else 5
    )
    res = staged(h)  # a real stage; the push is still ahead
    over: dict = {}
    tree = res.tree_id
    if case == "v6_not_built":
        over["evidence"] = evidence_set(h.run_id, tree, v6="not_built")
    elif case == "base":
        over["base_branch"] = "release"
    elif case == "tree":
        tree = h.base_tree
        over["evidence"] = evidence_set(h.run_id, tree, v6="passed")
    with pytest.raises(ForgeRefused):
        h.do_pr(res.commit_id, tree, **over)
    assert h.remote_branches() == []  # no ref was pushed (L-E29)
    assert h.push_types() == []  # and no push ledger entry
    assert [r for r in parts(h).fake.requests if r[0] == "POST"] == []


def test_a_valid_pr_after_a_refused_one_still_works(h: Harness) -> None:
    res = staged(h)
    with pytest.raises(ForgeRefused):
        h.do_pr(res.commit_id, res.tree_id, base_branch="release")
    assert h.remote_branches() == []
    h.do_pr(res.commit_id, res.tree_id)
    assert f"refs/heads/{h.branch}" in h.remote_branches()
    assert h.push_types() == ["ledger.intent", "ledger.committed"]


def test_one_permit_covers_the_push_and_the_pr(h: Harness) -> None:
    res = staged(h)
    before = len(h.permits.consumed)
    h.do_pr(res.commit_id, res.tree_id)
    assert len(h.permits.consumed) == before + 1


def test_a_push_in_doubt_blocks_every_later_attempt_until_reconciled(h: Harness) -> None:
    from sentinel.hostgit import GitTimeout

    res = staged(h)
    parts(h).pusher.fail_with = GitTimeout("git push timed out")
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    parts(h).pusher.fail_with = None
    with pytest.raises(ForgeRefused):
        h.do_pr(res.commit_id, res.tree_id)  # no second push behind an IN_DOUBT one
    assert h.remote_branches() == []


# --- M7: the PR rate limit ---------------------------------------------------------------------


def test_the_pr_rate_limit_refuses_before_intent_and_before_the_push(tmp_path) -> None:  # type: ignore[no-untyped-def]
    h = build_github_harness(tmp_path, max_prs_per_hour=1)
    first = staged(h)
    h.do_pr(first.commit_id, first.tree_id)
    h.item_id = new_ulid()  # a second work item for the same repository
    second = staged(h)
    events_before = len(h.events.drafts)
    with pytest.raises(ForgeRefused, match="rate limit"):
        h.do_pr(second.commit_id, second.tree_id)
    assert len(h.events.drafts) == events_before  # before INTENT
    assert f"refs/heads/{h.branch}" not in h.remote_branches()  # no second branch pushed


def test_the_default_limit_is_five_per_hour(h: Harness) -> None:
    assert h.forge._max_prs_per_hour == 5  # type: ignore[attr-defined]


# --- L4: classify by what provably happened ----------------------------------------------------


def test_a_push_that_never_started_is_failed_not_in_doubt(tmp_path) -> None:  # type: ignore[no-untyped-def]
    h = build_github_harness(
        tmp_path, pusher=TokenPusher(HostGit(tmp_path / "pstate", timeout_s=5.0), None)
    )
    res = staged(h)
    with pytest.raises(ForgeFailed):
        h.do_pr(res.commit_id, res.tree_id)
    assert h.push_types() == ["ledger.intent", "ledger.failed"]


def test_an_unreadable_create_answer_is_in_doubt_not_failed(h: Harness) -> None:
    import httpx

    res = staged(h)
    parts(h).fake.post_hook = lambda _r: httpx.Response(200, content=b"x" * (9 * 1024 * 1024))
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    pr_entries = [
        d.type.value
        for d in h.events.drafts
        if d.data["entry"]["action"] == "open_pr"  # type: ignore[index]
    ]
    assert pr_entries == ["ledger.intent"]


# --- L6: the lookup --------------------------------------------------------------------------


def test_a_pr_whose_head_repo_is_null_is_not_ours(h: Harness) -> None:
    res = staged(h)
    parts(h).fake.prs[h.branch] = {
        "number": 3,
        "state": "open",
        "html_url": "https://github.com/example-org/roombook-sandbox/pull/3",
        "head": {"ref": h.branch, "sha": res.commit_id, "repo": None},
        "base": {"ref": "main"},
    }
    req = h.find_request()
    assert h.forge.find_pr(req, permit=h.permit(CodeAction.FIND_PR, req), cancel=h.cancel) is None


def test_the_repository_name_compares_without_case(h: Harness) -> None:
    res = staged(h)
    h.do_pr(res.commit_id, res.tree_id)
    parts(h).fake.prs[h.branch]["head"]["repo"]["full_name"] = "Example-Org/Roombook-Sandbox"
    req = h.find_request()
    assert h.forge.find_pr(req, permit=h.permit(CodeAction.FIND_PR, req), cancel=h.cancel)
