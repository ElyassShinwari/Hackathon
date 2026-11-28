# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-04r re-check 4 follow-ups (P3-04b-fix4; D12).

R4-1: the ledger key is per item (`<ULID>:open_pr`), so a later attempt's FAILED would close an
EARLIER attempt's IN_DOUBT. While an earlier POST's outcome is unknown, a later attempt writes no
FAILED: a definite refusal ends IN_DOUBT and the open INTENT stays for the reconciler.
R4-2: every `open_pr` and `push_branch` entry names the commit and tree of its attempt.
Offline: the hand-written fake GitHub of `github_forge_support`.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from forge_support import GIT, Harness
from github_forge_support import OWNER_REPO, GithubParts, build_github_harness
from sentinel.domain.events import EventType
from sentinel.forge import ForgeFailed, ForgeInDoubt, ForgeKilled

pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH")


@pytest.fixture
def h(tmp_path) -> Harness:  # type: ignore[no-untyped-def]
    return build_github_harness(tmp_path)


def parts(h: Harness) -> GithubParts:
    return h.extra["parts"]  # type: ignore[no-any-return]


def entries(h: Harness, action: str) -> list[dict[str, Any]]:
    return [
        {"type": d.type.value, **d.data["entry"]}  # type: ignore[dict-item]
        for d in h.events.drafts
        if d.data["entry"]["action"] == action  # type: ignore[index]
    ]


def pr_ledger(h: Harness) -> list[str]:
    return [e["type"] for e in entries(h, "open_pr")]


def posted_marker(h: Harness) -> Any:
    return h.forge_dir / "posted" / h.repo_id / h.item_id


def staged(h: Harness) -> Any:
    res = h.do_commit()
    h.do_push(res.commit_id)
    return res


def first_attempt_in_doubt(h: Harness) -> Any:
    """Attempt A: pushed, then the POST answers 502 (it may have created the PR): IN_DOUBT."""
    res = staged(h)
    parts(h).fake.post_hook = lambda _r: httpx.Response(502)
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    assert pr_ledger(h) == ["ledger.intent"]
    assert posted_marker(h).is_file()  # the POST's outcome is unknown
    return res


# --- R4-1: a later attempt never closes an earlier IN_DOUBT as FAILED ------------------------


@pytest.mark.parametrize("status", [400, 401, 403, 404, 409])
def test_a_later_definite_refusal_keeps_the_earlier_in_doubt_open(h: Harness, status: int) -> None:
    res = first_attempt_in_doubt(h)
    parts(h).fake.post_hook = lambda _r: httpx.Response(status, json={"message": "Refused"})
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    assert pr_ledger(h) == ["ledger.intent", "ledger.intent"]  # no FAILED closes the key
    assert posted_marker(h).is_file()


def test_a_later_connection_failure_keeps_the_earlier_in_doubt_open(h: Harness) -> None:
    res = first_attempt_in_doubt(h)

    def hook(request: httpx.Request) -> httpx.Response | None:
        raise httpx.ConnectError("no route", request=request)

    parts(h).fake.post_hook = hook
    with pytest.raises(ForgeInDoubt):
        h.do_pr(res.commit_id, res.tree_id)
    assert pr_ledger(h) == ["ledger.intent", "ledger.intent"]


def test_a_later_kill_before_the_post_keeps_the_earlier_in_doubt_open(h: Harness) -> None:
    res = first_attempt_in_doubt(h)
    parts(h).fake.post_hook = None
    seen: list[int] = []

    def kill_at_second_intent(draft) -> None:  # type: ignore[no-untyped-def]
        if draft.type is EventType.LEDGER_INTENT and draft.data["entry"]["action"] == "open_pr":
            seen.append(1)
            if len(seen) == 1:  # attempt B's INTENT (attempt A's was written before the hook)
                h.kill.engage()

    h.events.after_write = kill_at_second_intent
    with pytest.raises(ForgeKilled):
        h.do_pr(res.commit_id, res.tree_id)
    assert pr_ledger(h) == ["ledger.intent", "ledger.intent"]
    assert len([r for r in parts(h).fake.requests if r[0] == "POST"]) == 1  # only A's


def test_the_earlier_in_doubt_still_closes_on_the_exact_match(h: Harness) -> None:
    res = first_attempt_in_doubt(h)
    parts(h).fake.post_hook = None  # attempt B: the list is empty, its POST creates the PR
    record = h.do_pr(res.commit_id, res.tree_id)
    assert record.external_ref == f"https://github.com/{OWNER_REPO}/pull/1"
    assert pr_ledger(h) == ["ledger.intent", "ledger.intent", "ledger.committed"]
    assert not posted_marker(h).exists()  # the outcome is known again


def test_a_refusal_with_no_earlier_post_in_doubt_is_failed_and_clears_its_marker(
    h: Harness,
) -> None:
    res = staged(h)
    parts(h).fake.post_hook = lambda _r: httpx.Response(409, json={"message": "Refused"})
    with pytest.raises(ForgeFailed):
        h.do_pr(res.commit_id, res.tree_id)
    assert pr_ledger(h) == ["ledger.intent", "ledger.failed"]
    assert not posted_marker(h).exists()
    # The next attempt is not blocked by its own definite refusal.
    parts(h).fake.post_hook = lambda _r: httpx.Response(404, json={"message": "Refused"})
    with pytest.raises(ForgeFailed):
        h.do_pr(res.commit_id, res.tree_id)
    assert pr_ledger(h)[-1] == "ledger.failed"


class Crash(BaseException):
    """A process death at a chosen point (not an Exception, so nothing in the forge catches it)."""


def test_a_crash_before_the_post_made_no_effect_so_a_later_refusal_may_fail(h: Harness) -> None:
    res = staged(h)

    def crash_at_intent(draft) -> None:  # type: ignore[no-untyped-def]
        if draft.type is EventType.LEDGER_INTENT and draft.data["entry"]["action"] == "open_pr":
            raise Crash

    h.events.after_write = crash_at_intent
    with pytest.raises(Crash):
        h.do_pr(res.commit_id, res.tree_id)
    assert pr_ledger(h) == ["ledger.intent"]
    assert not posted_marker(h).exists()  # no POST was made, so nothing can be in doubt
    h.events.after_write = None
    parts(h).fake.post_hook = lambda _r: httpx.Response(400, json={"message": "Refused"})
    with pytest.raises(ForgeFailed):
        h.do_pr(res.commit_id, res.tree_id)
    assert pr_ledger(h)[-1] == "ledger.failed"


# --- R4-2: the commit and tree of each attempt are in its ledger entries ---------------------


def test_every_open_pr_and_push_branch_entry_names_its_commit_and_tree(h: Harness) -> None:
    res = staged(h)
    h.do_pr(res.commit_id, res.tree_id)
    expected = f"{h.branch} commit={res.commit_id} tree={res.tree_id}"
    for action in ("open_pr", "push_branch"):
        found = entries(h, action)
        assert [e["type"] for e in found] == ["ledger.intent", "ledger.committed"]
        assert {e["target"] for e in found} == {expected}


def test_an_in_doubt_intent_names_the_commit_it_may_have_pushed(h: Harness) -> None:
    res = first_attempt_in_doubt(h)
    (intent,) = entries(h, "open_pr")
    assert f"commit={res.commit_id}" in intent["target"]
    assert f"tree={res.tree_id}" in intent["target"]
    assert intent["external_ref"] == f"refs/heads/{h.branch}"


def test_a_reuse_commit_names_the_commit_too(h: Harness) -> None:
    res = first_attempt_in_doubt(h)
    parts(h).fake.post_hook = None
    parts(h).fake.prs[h.branch] = {
        "number": 5,
        "state": "open",
        "html_url": f"https://github.com/{OWNER_REPO}/pull/5",
        "head": {"ref": h.branch, "sha": res.commit_id, "repo": {"full_name": OWNER_REPO}},
        "base": {"ref": "main", "repo": {"full_name": OWNER_REPO}},
    }
    h.do_pr(res.commit_id, res.tree_id)
    last = entries(h, "open_pr")[-1]
    assert last["type"] == "ledger.committed"
    assert last["target"] == f"{h.branch} commit={res.commit_id} tree={res.tree_id}"
    assert not posted_marker(h).exists()
