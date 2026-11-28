# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-04b-fix3: every open_pr path that can write COMMITTED goes through ONE rule,
`_is_exact_open_match`, with exactly one listed PR, or through "this POST returned 201".
Everything else raises ForgeInDoubt and leaves the INTENT open; a 422 with no listed PR is never
closed FAILED (P3-04r re-check 3, R3-1 and R3-2; D12).

The paths under test (module docstring of `sentinel.forge.github`):
* `reuse`: a rerun after an IN_DOUBT attempt, whose FIRST lookup (before any POST) lists the PR;
* `422` and `timeout`: the PR becomes visible only after this attempt's POST;
* `201`: this POST itself returned the PR.
Offline: the hand-written fake GitHub of `github_forge_support`.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from forge_support import GIT, Harness
from github_forge_support import OWNER_REPO, GithubParts, build_github_harness
from sentinel.forge import ForgeFailed, ForgeInDoubt

pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH")

Mutation = Callable[[dict[str, Any], str], None]


@pytest.fixture
def h(tmp_path) -> Harness:  # type: ignore[no-untyped-def]
    return build_github_harness(tmp_path)


def parts(h: Harness) -> GithubParts:
    return h.extra["parts"]  # type: ignore[no-any-return]


def pr_for(h: Harness, sha: str, number: int = 5) -> dict[str, Any]:
    return {
        "number": number,
        "state": "open",
        "merged_at": None,
        "html_url": f"https://github.com/{OWNER_REPO}/pull/{number}",
        "head": {"ref": h.branch, "sha": sha, "repo": {"full_name": OWNER_REPO}},
        "base": {"ref": "main", "repo": {"full_name": OWNER_REPO}},
    }


def pr_entries(h: Harness) -> list[dict[str, Any]]:
    return [
        {"type": d.type.value, **d.data["entry"]}  # type: ignore[dict-item]
        for d in h.events.drafts
        if d.data["entry"]["action"] == "open_pr"  # type: ignore[index]
    ]


def pr_ledger(h: Harness) -> list[str]:
    return [e["type"] for e in pr_entries(h)]


def posts(h: Harness) -> int:
    return len([r for r in parts(h).fake.requests if r[0] == "POST"])


def staged(h: Harness) -> Any:
    res = h.do_commit()
    h.do_push(res.commit_id)
    return res


def first_attempt_in_doubt(h: Harness) -> Any:
    """Attempt 1: pushed, then the POST answers 502 and no PR is listed: IN_DOUBT."""
    res = staged(h)
    parts(h).fake.post_hook = lambda _r: httpx.Response(502)
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    assert pr_ledger(h) == ["ledger.intent"]
    parts(h).fake.post_hook = None
    return res


def appear_after_post(h: Harness, prs: list[dict[str, Any]], answer: Any) -> None:
    """The PRs become visible only once this attempt's POST is made."""

    def hook(request: httpx.Request) -> httpx.Response | None:
        parts(h).fake.prs[h.branch] = prs[0]
        parts(h).fake.extra_listed.extend(prs[1:])
        if isinstance(answer, Exception):
            raise answer
        return answer  # type: ignore[no-any-return]

    parts(h).fake.post_hook = hook


def kelvin(pr: dict[str, Any], _sha: str) -> None:
    # "K" (U+212A KELVIN SIGN) lower-cases to ASCII "k": a look-alike of "roombook".
    look_alike = OWNER_REPO.replace("k", "K")
    assert look_alike != OWNER_REPO and look_alike.lower() == OWNER_REPO
    pr["head"]["repo"] = {"full_name": look_alike}
    pr["base"]["repo"] = {"full_name": look_alike}


NEAR_MATCHES: dict[str, Mutation] = {
    "closed": lambda pr, _s: pr.update(state="closed"),
    "merged": lambda pr, _s: pr.update(state="closed", merged=True, merged_at="2026-11-28T00:00Z"),
    "open_but_merged_at_set": lambda pr, _s: pr.update(merged_at="2026-11-28T00:00:00Z"),
    "open_but_merged_true": lambda pr, _s: pr.update(merged=True),
    "other_base": lambda pr, _s: pr["base"].update(ref="release"),
    "base_ref_other_case": lambda pr, _s: pr["base"].update(ref="Main"),
    "other_head_sha": lambda pr, _s: pr["head"].update(sha="f" * 40),
    "head_sha_differs_in_last_char": lambda pr, s: pr["head"].update(
        sha=s[:-1] + ("0" if s[-1] != "0" else "1")
    ),
    "prefix_sha": lambda pr, s: pr["head"].update(sha=s[:7]),
    "head_ref_other_case": lambda pr, _s: pr["head"].update(ref=pr["head"]["ref"].upper()),
    "fork": lambda pr, _s: pr.update(
        html_url="https://github.com/someone/fork/pull/9",
        head={**pr["head"], "repo": {"full_name": "someone/fork"}},
    ),
    "deleted_fork": lambda pr, _s: pr["head"].update(repo=None),
    "base_repo_other": lambda pr, _s: pr["base"].update(repo={"full_name": "someone/else"}),
    "url_of_another_repo": lambda pr, _s: pr.update(html_url="https://github.com/a/b/pull/5"),
    "unicode_look_alike_repo": kelvin,
}


def near_match(h: Harness, sha: str, name: str) -> dict[str, Any]:
    pr = copy.deepcopy(pr_for(h, sha))
    NEAR_MATCHES[name](pr, sha)
    return pr


def assert_still_in_doubt(h: Harness, intents: int) -> None:
    assert pr_ledger(h) == ["ledger.intent"] * intents  # no COMMITTED, no FAILED
    assert not list(h.records_dir.rglob("*.json"))


# --- path 5: the lookup BEFORE the POST (rerun after IN_DOUBT; P3-04r R3-1) ------------------


@pytest.mark.parametrize("name", sorted(NEAR_MATCHES))
def test_reuse_never_commits_a_near_match(h: Harness, name: str) -> None:
    res = first_attempt_in_doubt(h)
    parts(h).fake.prs[h.branch] = near_match(h, res.commit_id, name)
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    # A PR the pre-POST filter does not count as ours (fork, prefix SHA, other head ref, ...)
    # leads to one POST, whose 422 is IN_DOUBT too: at most one more INTENT, never a close.
    assert pr_ledger(h) in (["ledger.intent"], ["ledger.intent"] * 2)
    assert not list(h.records_dir.rglob("*.json"))


@pytest.mark.parametrize("name", ["closed", "merged", "other_base", "other_head_sha"])
def test_reuse_of_a_listed_pr_of_ours_makes_no_post(h: Harness, name: str) -> None:
    res = first_attempt_in_doubt(h)
    parts(h).fake.prs[h.branch] = near_match(h, res.commit_id, name)
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    assert posts(h) == 1  # only attempt 1's
    assert_still_in_doubt(h, intents=1)


def test_reuse_with_two_matching_prs_is_in_doubt(h: Harness) -> None:
    res = first_attempt_in_doubt(h)
    parts(h).fake.prs[h.branch] = pr_for(h, res.commit_id)
    parts(h).fake.extra_listed.append(pr_for(h, res.commit_id, number=6))
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    assert posts(h) == 1
    assert_still_in_doubt(h, intents=1)


def test_reuse_with_an_exact_pr_and_a_second_closed_one_is_in_doubt(h: Harness) -> None:
    res = first_attempt_in_doubt(h)
    parts(h).fake.prs[h.branch] = pr_for(h, res.commit_id)
    other = pr_for(h, res.commit_id, number=6)
    other["state"] = "closed"
    parts(h).fake.extra_listed.append(other)
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    assert_still_in_doubt(h, intents=1)


def test_reuse_commits_exactly_one_exact_open_match(h: Harness) -> None:
    res = first_attempt_in_doubt(h)
    parts(h).fake.prs[h.branch] = pr_for(h, res.commit_id)
    record = h.do_pr(res.commit_id, res.tree_id)
    assert record.external_ref == f"https://github.com/{OWNER_REPO}/pull/5"
    assert posts(h) == 1  # no second POST
    assert pr_ledger(h) == ["ledger.intent", "ledger.committed"]


def test_a_recorded_pr_is_returned_in_any_state_without_a_ledger_write(h: Harness) -> None:
    res = staged(h)
    first = h.do_pr(res.commit_id, res.tree_id)
    parts(h).fake.prs[h.branch].update(state="closed", merged=True, merged_at="2026-11-28T00:00Z")
    assert h.do_pr(res.commit_id, res.tree_id) == first
    assert pr_ledger(h) == ["ledger.intent", "ledger.committed"]  # nothing new
    assert posts(h) == 1


# --- path 4: the lookup AFTER the POST (422 or an unknown outcome) ---------------------------

ANSWERS: dict[str, Callable[[], Any]] = {
    "422": lambda: httpx.Response(422, json={"message": "Validation Failed"}),
    "timeout": lambda: httpx.ReadTimeout("lost"),
    "502": lambda: httpx.Response(502),
}


@pytest.mark.parametrize("answer", sorted(ANSWERS))
@pytest.mark.parametrize("name", sorted(NEAR_MATCHES))
def test_a_near_match_seen_after_the_post_is_in_doubt(h: Harness, name: str, answer: str) -> None:
    res = staged(h)
    pr = near_match(h, res.commit_id, name)
    appear_after_post(h, [pr], ANSWERS[answer]())
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    assert_still_in_doubt(h, intents=1)


@pytest.mark.parametrize("answer", sorted(ANSWERS))
def test_two_matches_seen_after_the_post_are_in_doubt(h: Harness, answer: str) -> None:
    res = staged(h)
    appear_after_post(
        h, [pr_for(h, res.commit_id), pr_for(h, res.commit_id, number=6)], ANSWERS[answer]()
    )
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    assert_still_in_doubt(h, intents=1)


@pytest.mark.parametrize("answer", sorted(ANSWERS))
def test_exactly_one_exact_match_after_the_post_is_committed(h: Harness, answer: str) -> None:
    res = staged(h)
    appear_after_post(h, [pr_for(h, res.commit_id)], ANSWERS[answer]())
    record = h.do_pr(res.commit_id, res.tree_id)
    assert record.external_ref == f"https://github.com/{OWNER_REPO}/pull/5"
    assert pr_ledger(h) == ["ledger.intent", "ledger.committed"]


def test_a_timeout_then_the_exact_match_created_by_this_post_is_committed(h: Harness) -> None:
    res = staged(h)
    parts(h).fake.lose_next_post = True  # GitHub creates the PR; the answer is lost
    record = h.do_pr(res.commit_id, res.tree_id)
    assert record.external_ref == f"https://github.com/{OWNER_REPO}/pull/1"
    assert pr_ledger(h) == ["ledger.intent", "ledger.committed"]
    assert posts(h) == 1


# --- a 422 with no listed PR stays IN_DOUBT (P3-04r R3-2) ----------------------------------


def test_a_422_then_a_lookup_miss_stays_in_doubt(h: Harness) -> None:
    res = staged(h)
    parts(h).fake.post_hook = lambda _r: httpx.Response(422, json={"message": "Validation Failed"})
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    assert_still_in_doubt(h, intents=1)


def test_a_rerun_422_then_a_miss_does_not_close_the_earlier_in_doubt(h: Harness) -> None:
    res = first_attempt_in_doubt(h)
    parts(h).fake.post_hook = lambda _r: httpx.Response(422, json={"message": "already exists"})
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    assert_still_in_doubt(h, intents=2)


# --- paths 2 and 3: this POST returned 201 ----------------------------------------------------


def test_a_201_with_a_moved_head_is_committed_with_its_url_and_ends_as_an_error(
    h: Harness,
) -> None:
    res = staged(h)
    created = pr_for(h, "f" * 40, number=7)  # a collaborator moved the branch (L7)
    parts(h).fake.post_hook = lambda _r: httpx.Response(201, json=created)
    with pytest.raises(ForgeFailed):
        h.do_pr(res.commit_id, res.tree_id)
    entries = pr_entries(h)
    assert [e["type"] for e in entries] == ["ledger.intent", "ledger.committed"]
    assert entries[-1]["external_ref"] == f"https://github.com/{OWNER_REPO}/pull/7"
    assert not list(h.records_dir.rglob("*.json"))  # never recorded as the item's PR


def test_a_201_naming_a_pr_of_another_repository_is_in_doubt(h: Harness) -> None:
    res = staged(h)
    created = pr_for(h, res.commit_id)
    created["html_url"] = "https://github.com/someone/else/pull/5"
    parts(h).fake.post_hook = lambda _r: httpx.Response(201, json=created)
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    assert_still_in_doubt(h, intents=1)


def test_a_201_with_the_exact_pr_is_committed(h: Harness) -> None:
    res = staged(h)
    record = h.do_pr(res.commit_id, res.tree_id)
    assert record.external_ref == f"https://github.com/{OWNER_REPO}/pull/1"
    assert pr_ledger(h) == ["ledger.intent", "ledger.committed"]
