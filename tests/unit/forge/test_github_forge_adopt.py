# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-04r re-check 2 (R1): a PR found only AFTER the POST is adopted as COMMITTED only when it is
provably ours; otherwise the open_pr INTENT stays open (IN_DOUBT) for the reconciler."""

from __future__ import annotations

import copy
from typing import Any

import httpx
import pytest

from forge_support import GIT, Harness
from github_forge_support import OWNER_REPO, GithubParts, build_github_harness
from sentinel.forge import ForgeInDoubt

pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH")


@pytest.fixture
def h(tmp_path) -> Harness:  # type: ignore[no-untyped-def]
    return build_github_harness(tmp_path)


def parts(h: Harness) -> GithubParts:
    return h.extra["parts"]  # type: ignore[no-any-return]


def pr_for(h: Harness, sha: str, **over: Any) -> dict[str, Any]:
    pr: dict[str, Any] = {
        "number": 5,
        "state": "open",
        "html_url": f"https://github.com/{OWNER_REPO}/pull/5",
        "head": {"ref": h.branch, "sha": sha, "repo": {"full_name": OWNER_REPO}},
        "base": {"ref": "main", "repo": {"full_name": OWNER_REPO}},
    }
    pr.update(over)
    return pr


def pr_ledger(h: Harness) -> list[str]:
    return [d.type.value for d in h.events.drafts if d.data["entry"]["action"] == "open_pr"]  # type: ignore[index]


def staged(h: Harness) -> Any:
    res = h.do_commit()
    h.do_push(res.commit_id)
    return res


def appear_after_post(
    h: Harness, pr: dict[str, Any], answer: Any, also: dict[str, Any] | None = None
) -> None:
    """The PR becomes visible only once the POST has been made (so the first lookup misses)."""

    def hook(request: httpx.Request) -> httpx.Response | None:
        parts(h).fake.prs[h.branch] = pr
        if also is not None:
            parts(h).fake.extra_listed.append(also)
        if isinstance(answer, Exception):
            raise answer
        return answer

    parts(h).fake.post_hook = hook


def test_a_422_with_a_pr_at_another_head_stays_in_doubt(h: Harness) -> None:
    res = staged(h)
    appear_after_post(h, pr_for(h, "f" * 40), httpx.Response(422, json={"message": "exists"}))
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    assert pr_ledger(h) == ["ledger.intent"]  # no COMMITTED, no FAILED: the reconciler reports it
    assert not list(h.records_dir.rglob("*.json"))


def test_a_timeout_then_a_lookup_finding_another_head_stays_in_doubt(h: Harness) -> None:
    res = staged(h)
    appear_after_post(h, pr_for(h, "f" * 40), httpx.ReadTimeout("lost"))
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    assert pr_ledger(h) == ["ledger.intent"]


def test_a_timeout_then_a_lookup_finding_the_exact_match_is_committed(h: Harness) -> None:
    res = staged(h)
    parts(h).fake.lose_next_post = True
    record = h.do_pr(res.commit_id, res.tree_id)
    assert record.external_ref.endswith("/pull/1")
    assert pr_ledger(h) == ["ledger.intent", "ledger.committed"]


def test_a_422_with_the_exact_match_is_committed(h: Harness) -> None:
    res = staged(h)
    appear_after_post(h, pr_for(h, res.commit_id), httpx.Response(422, json={"message": "exists"}))
    h.do_pr(res.commit_id, res.tree_id)
    assert pr_ledger(h) == ["ledger.intent", "ledger.committed"]


def test_two_matching_prs_are_in_doubt(h: Harness) -> None:
    res = staged(h)
    appear_after_post(
        h,
        pr_for(h, res.commit_id),
        httpx.ReadTimeout("lost"),
        also=pr_for(h, res.commit_id, number=6),
    )
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    assert pr_ledger(h) == ["ledger.intent"]


@pytest.mark.parametrize(
    "mutate",
    [
        lambda pr: pr.update(state="closed"),
        lambda pr: pr["base"].update(ref="release"),
        lambda pr: pr["base"].update(repo={"full_name": "someone/else"}),
        lambda pr: pr["base"].update(repo=None),
        lambda pr: pr["head"].update(repo={"full_name": "someone/else"}),
    ],
)
def test_a_near_match_is_not_adopted(h: Harness, mutate: Any) -> None:
    res = staged(h)
    pr = copy.deepcopy(pr_for(h, res.commit_id))
    mutate(pr)
    appear_after_post(h, pr, httpx.ReadTimeout("lost"))
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    assert pr_ledger(h) == ["ledger.intent"]


def test_the_repository_comparison_ignores_case(h: Harness) -> None:
    res = staged(h)
    pr = pr_for(h, res.commit_id)
    pr["head"]["repo"] = {"full_name": OWNER_REPO.upper()}
    pr["base"]["repo"] = {"full_name": OWNER_REPO.upper()}
    appear_after_post(h, pr, httpx.ReadTimeout("lost"))
    h.do_pr(res.commit_id, res.tree_id)
    assert pr_ledger(h) == ["ledger.intent", "ledger.committed"]
