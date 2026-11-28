# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-05 (f), review M3/M4 (lead decision L239): the PROPOSING layer re-issues `open_pr` under the
SAME idempotency key after IN_DOUBT, and the forge's own pre-POST lookup reuses an exact existing
PR. Tested against the real `GithubForge` (an httpx `MockTransport` over a hand-written fake
GitHub, never recorded) and the real `LocalForge`, asserting the actual ledger events.

SCRIPTED FAULT INJECTION (L-J9): test results only."""

from __future__ import annotations

import httpx
import pytest

from forge_support import GIT, Harness, build_harness
from github_forge_support import build_github_harness
from sentinel.forge import ForgeInDoubt

pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH")


class LaggyPrs(dict):  # type: ignore[type-arg]
    """GitHub's list lags behind a create: the first `hidden` membership tests (the pre-POST
    list, the POST's own check, the lookup after the lost answer) see no PR."""

    def __init__(self, hidden: int, always: bool = False) -> None:
        super().__init__()
        self.hidden = hidden
        self.always = always
        self.calls = 0

    def __contains__(self, key: object) -> bool:
        self.calls += 1
        if self.always or self.calls <= self.hidden:
            return False
        return super().__contains__(key)


def intents(h: Harness, action: str) -> list[str]:
    return [d.type.value for d in h.events.drafts if d.data["entry"]["action"] == action]


def posts(h: Harness) -> int:
    return len([r for r in h.extra["parts"].fake.requests if r[0] == "POST"])


def test_github_timeout_then_the_retry_reuses_the_pr_with_one_intent_and_one_post(tmp_path):
    h = build_github_harness(tmp_path)
    fake = h.extra["parts"].fake
    fake.prs = LaggyPrs(hidden=3)
    fake.lose_next_post = True  # the PR is created, the answer is lost
    res = h.do_commit()
    h.do_push(res.commit_id)
    with pytest.raises(ForgeInDoubt):  # attempt 1: the list lags, so the outcome is unknown
        h.do_pr(res.commit_id, res.tree_id)
    assert intents(h, "open_pr") == ["ledger.intent"]
    # attempt 2, a fresh permit and the same key: the pre-POST lookup finds the exact PR.
    record = h.do_pr(res.commit_id, res.tree_id)
    assert record.external_ref.endswith("/pull/1")
    assert posts(h) == 1  # never a second create
    assert intents(h, "open_pr") == ["ledger.intent", "ledger.committed"]  # one INTENT


def test_github_a_retry_while_the_list_still_lags_is_in_doubt_and_never_a_second_pr(tmp_path):
    h = build_github_harness(tmp_path)
    fake = h.extra["parts"].fake
    fake.prs = LaggyPrs(hidden=0, always=True)
    created = {"n": 0}

    def hook(request: httpx.Request) -> httpx.Response | None:
        created["n"] += 1
        if created["n"] == 1:
            raise httpx.ReadTimeout("lost", request=request)
        return httpx.Response(422, json={"message": "already exists"})  # GitHub's duplicate

    fake.post_hook = hook
    res = h.do_commit()
    h.do_push(res.commit_id)
    for _ in range(2):
        with pytest.raises(ForgeInDoubt):
            h.do_pr(res.commit_id, res.tree_id)
    assert not any(d.type.value == "ledger.committed" for d in h.events.drafts
                   if d.data["entry"]["action"] == "open_pr")
    assert not list(h.records_dir.rglob("*.json"))  # no PR record: nothing was adopted
    kinds = intents(h, "open_pr")
    assert set(kinds) == {"ledger.intent"}  # no FAILED either: the entry stays open for a human


def test_github_each_in_doubt_attempt_records_its_own_intent_and_never_a_second_pr(tmp_path):
    """The reviewed P3-04r R4 design, kept by the lead (L239 as amended): an attempt whose
    outcome stays unknown leaves its own open INTENT naming what it may push (R4-2), so the
    reconciler sees every attempt; nothing is closed and no second PR is created."""
    h = build_github_harness(tmp_path)
    fake = h.extra["parts"].fake
    fake.prs = LaggyPrs(hidden=0, always=True)
    fake.post_hook = lambda _r: httpx.Response(502)
    res = h.do_commit()
    h.do_push(res.commit_id)
    for _ in range(2):
        with pytest.raises(ForgeInDoubt):
            h.do_pr(res.commit_id, res.tree_id)
    assert intents(h, "open_pr") == ["ledger.intent", "ledger.intent"]  # one per attempt
    assert not list(h.records_dir.rglob("*.json"))  # no PR record, no COMMITTED


def test_local_forge_a_repeated_open_pr_returns_the_recorded_pr_with_one_intent(tmp_path):
    h = build_harness(tmp_path)
    res = h.do_commit()
    h.do_push(res.commit_id)
    first = h.do_pr(res.commit_id, res.tree_id)
    second = h.do_pr(res.commit_id, res.tree_id)  # a retry with a fresh permit, same key
    assert second.external_ref == first.external_ref
    assert intents(h, "open_pr").count("ledger.intent") == 1
    assert intents(h, "open_pr").count("ledger.committed") == 1
