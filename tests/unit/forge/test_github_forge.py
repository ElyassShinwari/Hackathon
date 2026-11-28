# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""GitHub-forge behaviour beyond the shared contract suite (P3-04a): preconditions, limits,
IN_DOUBT, reuse, one repository, capability absence, ID-01. Offline: hand-written fake GitHub."""

from __future__ import annotations

import inspect

import httpx
import pytest
from pydantic import ValidationError

from forge_support import GIT, Harness, evidence_set
from github_forge_support import OWNER_REPO, GithubParts, build_github_harness
from sentinel.domain.actions import CodeAction
from sentinel.domain.common import public_surface
from sentinel.domain.events import EventType
from sentinel.domain.forge import ForgeKind, OpenPrRequest
from sentinel.domain.policy import PermitRefused
from sentinel.forge import (
    ForgeFailed,
    ForgeInDoubt,
    ForgeKilled,
    ForgeRefused,
    GithubForge,
)
from sentinel.forge.github import MAX_BODY_CHARS, MAX_TITLE_CHARS
from sentinel.forge.github_api import GithubAuthError, GithubTransientError
from sentinel.hostgit import GitCommandFailed, GitTimeout

pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH")


@pytest.fixture
def h(tmp_path) -> Harness:  # type: ignore[no-untyped-def]
    return build_github_harness(tmp_path)


def parts(h: Harness) -> GithubParts:
    return h.extra["parts"]  # type: ignore[no-any-return]


def pushed(h: Harness) -> tuple[str, str]:
    res = h.do_commit()
    h.do_push(res.commit_id)
    return res.commit_id, res.tree_id


def ledger(h: Harness, action: str) -> list[str]:
    return [d.type.value for d in h.events.drafts if d.data["entry"]["action"] == action]  # type: ignore[index]


# --- capability absence (03 §6; POL-13) -------------------------------------------------------


def test_the_public_surface_has_no_merge_force_comment_label_review_or_dispatch(h: Harness) -> None:
    surface = public_surface(h.forge)
    assert surface == {"commit", "push_branch", "open_pr", "find_pr", "delete_branch", "close_pr"}
    banned = ("merge", "force", "comment", "label", "review", "dispatch", "setting", "edit")
    assert not [n for n in surface if any(b in n for b in banned)]
    source = inspect.getsource(GithubForge)
    for word in ("--force", "force_push", "+refs", '"PUT"', '"PATCH"', '"DELETE"'):
        assert word not in source, word


def test_delete_branch_and_close_pr_make_no_request(h: Harness) -> None:
    pushed(h)
    before = len(parts(h).fake.requests)
    comp = h.comp_request()
    for method, action in (
        ("delete_branch", CodeAction.DELETE_BRANCH),
        ("close_pr", CodeAction.CLOSE_PR),
    ):
        with pytest.raises(Exception, match="human"):
            getattr(h.forge, method)(comp, permit=h.permit(action, comp), cancel=h.cancel)
    assert len(parts(h).fake.requests) == before


# --- preconditions (POL-12; L-E11) ------------------------------------------------------------


def test_v6_not_built_is_refused_and_nothing_is_written(h: Harness) -> None:
    commit, tree = pushed(h)
    events_before = len(h.events.drafts)
    with pytest.raises(ForgeRefused):
        h.do_pr(commit, tree, evidence=evidence_set(h.run_id, tree, v6="not_built"))
    assert len(h.events.drafts) == events_before
    assert parts(h).fake.requests == []


def test_v6_failed_or_missing_cannot_even_be_built() -> None:
    with pytest.raises(ValidationError):
        evidence_set("01JDQ8Z5V3W6X7Y8Z9ABCDEFGH", "a" * 40, v6="failed")


def test_a_base_that_is_not_the_default_branch_is_refused(h: Harness) -> None:
    commit, tree = pushed(h)
    with pytest.raises(ForgeRefused):
        h.do_pr(commit, tree, base_branch="release")
    assert parts(h).fake.requests == []


def test_a_pr_without_a_push_is_refused_and_leaves_no_pushed_ref(h: Harness) -> None:
    res = h.do_commit()
    with pytest.raises(ForgeRefused):
        h.do_pr(res.commit_id, res.tree_id)
    assert h.remote_branches() == []  # a refused PR leaves no pushed ref (L-E29)
    assert parts(h).fake.requests == []


def test_a_pr_for_another_commit_than_the_pushed_one_is_refused(h: Harness) -> None:
    commit, tree = pushed(h)
    with pytest.raises(ForgeRefused):
        h.do_pr("c" * 40, tree)
    assert parts(h).fake.requests == []
    _ = commit


def test_another_repository_is_refused_by_every_method(h: Harness) -> None:
    other = "otherrepo"
    commit_req = h.commit_request(repo_id=other)
    with pytest.raises(ForgeRefused):
        h.forge.commit(commit_req, permit=h.permit(CodeAction.COMMIT, commit_req), cancel=h.cancel)
    res = h.do_commit()
    push = h.push_request(res.commit_id).model_copy(update={"repo_id": other})
    with pytest.raises(ForgeRefused):
        h.forge.push_branch(push, permit=h.permit(CodeAction.PUSH_BRANCH, push), cancel=h.cancel)
    find = h.find_request().model_copy(update={"repo_id": other})
    with pytest.raises(ForgeRefused):
        h.forge.find_pr(find, permit=h.permit(CodeAction.FIND_PR, find), cancel=h.cancel)
    assert parts(h).fake.requests == []
    assert h.events.drafts == []


def test_the_forge_never_sends_a_request_for_another_owner_repo(h: Harness) -> None:
    commit, tree = pushed(h)
    h.do_pr(commit, tree)
    requests = parts(h).fake.requests
    assert requests
    assert {"/".join(path.split("/")[2:4]) for _m, path, _q, _a in requests} == {OWNER_REPO}


# --- limits: refuse, never truncate (L-H19) ----------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [{"title": None, "body": "b"}, {"title": "t", "body": None}, {"title": None, "body": None}],
)
def test_absent_title_or_body_is_refused_on_github_before_anything_is_written(
    h: Harness, text: dict[str, str | None]
) -> None:
    """P3-04r M5: the forge sends exactly the request's text; with none it refuses."""
    commit, tree = pushed(h)
    events_before = len(h.events.drafts)
    consumed = len(h.permits.consumed)
    with pytest.raises(ForgeRefused):
        h.do_pr(commit, tree, **text)
    assert len(h.events.drafts) == events_before
    assert len(h.permits.consumed) == consumed
    assert parts(h).fake.requests == []
    assert h.remote_branches() == []


@pytest.mark.parametrize(
    "text",
    [{"title": "t" * (MAX_TITLE_CHARS + 1)}, {"body": "b" * (MAX_BODY_CHARS + 1)}, {"title": ""}],
)
def test_over_the_limit_text_cannot_even_be_requested(h: Harness, text: dict[str, str]) -> None:
    commit, tree = pushed(h)
    with pytest.raises(ValidationError):
        h.do_pr(commit, tree, **text)
    assert parts(h).fake.requests == []


def test_a_whitespace_title_is_refused_by_the_forge(h: Harness) -> None:
    commit, tree = pushed(h)
    try:
        h.do_pr(commit, tree, title="   ")
    except ValidationError:
        return  # the contract refuses it first
    except ForgeRefused:
        pass
    assert parts(h).fake.requests == []


def test_a_text_at_the_limit_is_sent_unchanged(h: Harness) -> None:
    title, body = "t" * MAX_TITLE_CHARS, "b" * MAX_BODY_CHARS
    commit, tree = pushed(h)
    h.do_pr(commit, tree, title=title, body=body)
    sent = parts(h).fake.prs[h.branch]
    assert (sent["title"], sent["body"]) == (title, body)


def test_exactly_the_requests_text_is_sent_and_the_forge_adds_nothing(h: Harness) -> None:
    commit, tree = pushed(h)
    req = h.open_request(commit, tree, title="Fix overlap", body="Facts only.")
    h.forge.open_pr(req, permit=h.permit(CodeAction.OPEN_PR, req), cancel=h.cancel)
    sent = parts(h).fake.prs[h.branch]
    assert (sent["title"], sent["body"]) == ("Fix overlap", "Facts only.")


def test_the_text_is_bound_to_the_permit(h: Harness) -> None:
    commit, tree = pushed(h)
    permitted = h.open_request(commit, tree, title="Fix overlap", body="Facts only.")
    swapped = h.open_request(commit, tree, title="Fix overlap", body="Facts only. And more.")
    with pytest.raises(PermitRefused):
        h.forge.open_pr(swapped, permit=h.permit(CodeAction.OPEN_PR, permitted), cancel=h.cancel)
    assert parts(h).fake.requests == []


# --- ledger and IN_DOUBT (D12; 03 §10) --------------------------------------------------------


def test_the_pr_record_is_a_github_record_with_the_pr_url(h: Harness) -> None:
    commit, tree = pushed(h)
    record = h.do_pr(commit, tree)
    assert record.forge is ForgeKind.GITHUB
    assert record.external_ref == f"https://github.com/{OWNER_REPO}/pull/1"
    assert record.v6_label is None
    assert ledger(h, "open_pr") == ["ledger.intent", "ledger.committed"]


def test_a_lost_response_is_looked_up_by_head_and_committed_when_the_pr_exists(h: Harness) -> None:
    commit, tree = pushed(h)
    parts(h).fake.lose_next_post = True
    record = h.do_pr(commit, tree)
    posts = [r for r in parts(h).fake.requests if r[0] == "POST"]
    assert len(posts) == 1  # never a blind retry of the create
    assert record.external_ref.endswith("/pull/1")
    assert ledger(h, "open_pr") == ["ledger.intent", "ledger.committed"]


def test_an_unknown_result_without_a_found_pr_is_in_doubt_and_keeps_the_intent(h: Harness) -> None:
    commit, tree = pushed(h)

    def hook(request: httpx.Request) -> httpx.Response | None:
        raise httpx.ReadTimeout("lost", request=request)

    parts(h).fake.post_hook = hook
    with pytest.raises(ForgeInDoubt):
        h.do_pr(commit, tree)
    assert ledger(h, "open_pr") == ["ledger.intent"]  # no FAILED, no COMMITTED
    assert len([r for r in parts(h).fake.requests if r[0] == "POST"]) == 1
    assert not list(h.records_dir.rglob("*.json"))


def test_a_5xx_on_create_is_in_doubt(h: Harness) -> None:
    commit, tree = pushed(h)
    parts(h).fake.post_hook = lambda _r: httpx.Response(502)
    with pytest.raises(ForgeInDoubt):
        h.do_pr(commit, tree)
    assert ledger(h, "open_pr") == ["ledger.intent"]


def test_a_connect_failure_provably_sent_nothing_so_it_is_failed_not_in_doubt(h: Harness) -> None:
    commit, tree = pushed(h)

    def hook(request: httpx.Request) -> httpx.Response | None:
        raise httpx.ConnectError("no route", request=request)

    parts(h).fake.post_hook = hook
    with pytest.raises(GithubTransientError):
        h.do_pr(commit, tree)
    assert ledger(h, "open_pr") == ["ledger.intent", "ledger.failed"]


@pytest.mark.parametrize("status", [400, 404, 409])
def test_a_rejected_create_is_failed_with_the_error_class(h: Harness, status: int) -> None:
    # A definite refusal with no PR listed after it. A 422 with no PR listed stays IN_DOUBT
    # instead (P3-04b-fix3; test_github_forge_exact_match.py).
    commit, tree = pushed(h)
    parts(h).fake.post_hook = lambda _r: httpx.Response(status, json={"message": "Refused"})
    with pytest.raises(ForgeFailed):
        h.do_pr(commit, tree)
    assert ledger(h, "open_pr") == ["ledger.intent", "ledger.failed"]


@pytest.mark.parametrize("status", [401, 403])
def test_a_permission_error_ends_the_action_without_echoing_the_response(
    h: Harness, status: int
) -> None:
    commit, tree = pushed(h)
    parts(h).fake.post_hook = lambda _r: httpx.Response(
        status, headers={"x-oauth-scopes": "repo, workflow"}, json={"message": "secret-ish"}
    )
    with pytest.raises(GithubAuthError) as info:
        h.do_pr(commit, tree)
    assert "workflow" not in str(info.value) and "secret-ish" not in str(info.value)
    assert ledger(h, "open_pr") == ["ledger.intent", "ledger.failed"]


def test_a_kill_after_intent_makes_no_request(h: Harness) -> None:
    commit, tree = pushed(h)

    def kill_at_intent(draft) -> None:  # type: ignore[no-untyped-def]
        if draft.type is EventType.LEDGER_INTENT and draft.data["entry"]["action"] == "open_pr":
            h.kill.engage()

    h.events.after_write = kill_at_intent
    with pytest.raises(ForgeKilled):
        h.do_pr(commit, tree)
    assert [r for r in parts(h).fake.requests if r[0] == "POST"] == []
    assert ledger(h, "open_pr") == ["ledger.intent", "ledger.failed"]


# --- one PR per item, reuse in any state, never overwrite --------------------------------------


def test_an_existing_closed_pr_for_the_head_is_reused_not_recreated(h: Harness) -> None:
    commit, tree = pushed(h)
    first = h.do_pr(commit, tree)
    parts(h).fake.prs[h.branch]["state"] = "closed"
    again = h.do_pr(commit, tree)
    assert again == first
    assert len([r for r in parts(h).fake.requests if r[0] == "POST"]) == 1


def test_a_pr_at_another_commit_is_never_overwritten(h: Harness) -> None:
    commit, tree = pushed(h)
    h.do_pr(commit, tree)
    parts(h).fake.prs[h.branch]["head"]["sha"] = "f" * 40
    with pytest.raises(ForgeRefused):
        h.do_pr(commit, tree)


def test_a_pr_from_a_fork_with_the_same_branch_name_is_not_ours(h: Harness) -> None:
    commit, tree = pushed(h)
    parts(h).fake.prs[h.branch] = {
        "number": 9,
        "state": "open",
        "html_url": "https://github.com/someone/fork/pull/9",
        "head": {"ref": h.branch, "sha": commit, "repo": {"full_name": "someone/fork"}},
        "base": {"ref": "main"},
    }
    found = h.forge.find_pr(
        h.find_request(),
        permit=h.permit(CodeAction.FIND_PR, h.find_request()),
        cancel=h.cancel,
    )
    assert found is None


def test_find_pr_rebuilds_a_record_when_only_github_has_the_pr(h: Harness) -> None:
    commit, tree = pushed(h)
    h.do_pr(commit, tree)
    for path in h.records_dir.rglob("*.json"):
        path.unlink()
    found = h.forge.find_pr(
        h.find_request(),
        permit=h.permit(CodeAction.FIND_PR, h.find_request()),
        cancel=h.cancel,
    )
    assert found is not None
    assert found.tree_id == tree and found.commit_id == commit and found.evidence_summary == ()


# --- push failure classes ---------------------------------------------------------------------


def _failed(stderr: bytes) -> GitCommandFailed:
    return GitCommandFailed("push", 1, stderr)


def test_a_rejected_push_is_failed_and_leaves_the_branch_alone(h: Harness) -> None:
    res = h.do_commit()
    parts(h).pusher.fail_with = _failed(b" ! [rejected] x -> y (non-fast-forward)\n")
    with pytest.raises(ForgeFailed, match="rejected"):
        h.do_push(res.commit_id)
        h.settle(res)
    assert ledger(h, "push_branch") == ["ledger.intent", "ledger.failed"]


def test_an_authentication_failure_on_push_is_failed_with_class_auth(h: Harness) -> None:
    res = h.do_commit()
    parts(h).pusher.fail_with = _failed(b"fatal: Authentication failed for 'https://github.com/'")
    with pytest.raises(ForgeFailed, match="auth"):
        h.do_push(res.commit_id)
        h.settle(res)


@pytest.mark.parametrize(
    "exc",
    [GitTimeout("git push timed out"), _failed(b"fatal: the remote end hung up unexpectedly")],
)
def test_an_unknown_push_outcome_is_in_doubt_and_no_marker_is_written(
    h: Harness, exc: Exception
) -> None:
    res = h.do_commit()
    parts(h).pusher.fail_with = exc
    with pytest.raises(ForgeInDoubt):
        h.do_push(res.commit_id)
        h.settle(res)
    assert ledger(h, "push_branch") == ["ledger.intent"]
    with pytest.raises(ForgeRefused):  # an IN_DOUBT push is never taken as pushed
        h.do_pr(res.commit_id, res.tree_id)


# --- ID-01 -------------------------------------------------------------------------------------


@pytest.mark.parametrize("branch", ["main", "sentinel/not-a-ulid", "feature/x", "-evil"])
def test_branch_names_come_only_from_the_item_ulid(h: Harness, branch: str) -> None:
    with pytest.raises(ValidationError):
        OpenPrRequest.model_validate(
            {**h.open_request("b" * 40, h.edited_tree).model_dump(mode="json"), "branch": branch}
        )


def test_every_remote_branch_the_forge_creates_is_sentinel_ulid(h: Harness) -> None:
    commit, tree = pushed(h)
    h.do_pr(commit, tree)
    created = set(h.remote_branches()) - {"refs/heads/main"}
    assert created == {f"refs/heads/sentinel/{h.item_id}"}
