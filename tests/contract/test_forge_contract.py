# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The one Forge contract suite (P2-09; REG J-12; 05 §2).

Each test takes the `harness` fixture, parameterised by forge kind: `local` and `github`. The
GitHub forge (P3-04a) runs on hand-written, never recorded, response data (`FakeGithub`) and a
local bare repository standing in for github.com. Where the two kinds differ by design the test
reads the expectation from `harness.extra` (V6 must pass on GitHub; GitHub has no close or delete:
those are human actions after the permit is spent).
The tests use only the Forge interface and the Harness helpers, never a private attribute.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from forge_support import (
    EXPECTED_ENV_KEYS,
    GIT,
    Harness,
    ProcessRecorder,
    build_harness,
    environ_with_fake_token,
    evidence_set,
    plumb,
    tree_files,
)
from github_forge_support import build_github_harness
from sentinel import hostgit
from sentinel.domain.actions import CodeAction
from sentinel.domain.common import public_surface
from sentinel.domain.events import EventType
from sentinel.domain.forge import (
    FORGE_PERMIT_EXEMPT_METHODS,
    ForgeAction,
    PushRequest,
)
from sentinel.domain.policy import PermitRefused
from sentinel.forge import (
    ForgeKilled,
    ForgeLedgerFailed,
    ForgeRefused,
    ForgeUnsupported,
)

pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH")

FORGE_METHODS = frozenset(
    {"commit", "push_branch", "open_pr", "find_pr", "delete_branch", "close_pr"}
)


@pytest.fixture(params=["local", "github"])
def harness(request: pytest.FixtureRequest, tmp_path: Path) -> Harness:
    if request.param == "github":
        return build_github_harness(tmp_path)
    assert request.param == "local"
    return build_harness(tmp_path)


# --- GATE-02 (L18, L120) ---------------------------------------------------------------------


def test_public_surface_is_exactly_the_six_methods(harness: Harness) -> None:
    assert public_surface(harness.forge) == FORGE_METHODS
    assert FORGE_PERMIT_EXEMPT_METHODS == frozenset()
    assert {a.value for a in ForgeAction} == FORGE_METHODS
    assert {a.value for a in ForgeAction} <= {a.value for a in CodeAction}


def _calls(h: Harness) -> dict[str, tuple[Any, CodeAction]]:
    return {
        "commit": (h.commit_request(), CodeAction.COMMIT),
        "push_branch": (h.push_request("b" * 40), CodeAction.PUSH_BRANCH),
        "open_pr": (h.open_request("b" * 40, h.edited_tree), CodeAction.OPEN_PR),
        "find_pr": (h.find_request(), CodeAction.FIND_PR),
        "delete_branch": (h.comp_request(), CodeAction.DELETE_BRANCH),
        "close_pr": (h.comp_request(), CodeAction.CLOSE_PR),
    }


@pytest.mark.parametrize("method", sorted(FORGE_METHODS))
def test_no_permit_and_wrong_action_permit_are_refused(harness: Harness, method: str) -> None:
    calls = _calls(harness)
    request, _action = calls[method]
    fn = getattr(harness.forge, method)
    with pytest.raises(PermitRefused):
        fn(request, permit=None, cancel=harness.cancel)
    other = next(name for name in sorted(calls) if name != method)
    other_req, other_action = calls[other]
    wrong = harness.permit(other_action, other_req)
    with pytest.raises(PermitRefused):
        fn(request, permit=wrong, cancel=harness.cancel)
    assert harness.permits.consumed == []
    assert harness.events.drafts == []
    assert harness.remote_branches() == []


def test_a_reused_permit_is_refused_by_every_method(harness: Harness) -> None:
    commit_req = harness.commit_request()
    permit = harness.permit(CodeAction.COMMIT, commit_req)
    res = harness.forge.commit(commit_req, permit=permit, cancel=harness.cancel)
    with pytest.raises(PermitRefused):
        harness.forge.commit(commit_req, permit=permit, cancel=harness.cancel)

    push_req = harness.push_request(res.commit_id)
    permit = harness.permit(CodeAction.PUSH_BRANCH, push_req)
    harness.forge.push_branch(push_req, permit=permit, cancel=harness.cancel)
    ledger_before = harness.events.types()
    with pytest.raises(PermitRefused):
        harness.forge.push_branch(push_req, permit=permit, cancel=harness.cancel)
    assert harness.events.types() == ledger_before  # a refused permit writes no ledger event

    pr_req = harness.open_request(res.commit_id, res.tree_id)
    permit = harness.permit(CodeAction.OPEN_PR, pr_req)
    harness.forge.open_pr(pr_req, permit=permit, cancel=harness.cancel)
    with pytest.raises(PermitRefused):
        harness.forge.open_pr(pr_req, permit=permit, cancel=harness.cancel)

    find_req = harness.find_request()
    permit = harness.permit(CodeAction.FIND_PR, find_req)
    assert harness.forge.find_pr(find_req, permit=permit, cancel=harness.cancel) is not None
    with pytest.raises(PermitRefused):
        harness.forge.find_pr(find_req, permit=permit, cancel=harness.cancel)

    comp = harness.comp_request()
    permit = harness.permit(CodeAction.DELETE_BRANCH, comp)
    with pytest.raises(ForgeUnsupported):
        harness.forge.delete_branch(comp, permit=permit, cancel=harness.cancel)
    with pytest.raises(PermitRefused):
        harness.forge.delete_branch(comp, permit=permit, cancel=harness.cancel)
    permit = harness.permit(CodeAction.CLOSE_PR, comp)
    _close(harness, comp, permit)
    with pytest.raises(PermitRefused):
        harness.forge.close_pr(comp, permit=permit, cancel=harness.cancel)


def _close(harness: Harness, comp: Any, permit: Any) -> None:
    """Local: the record moves to closed/. GitHub: the permit is spent and the action is refused
    (a human closes a PR; SENTINEL never does, 00 §7 H3)."""
    if harness.extra.get("compensation", True):
        harness.forge.close_pr(comp, permit=permit, cancel=harness.cancel)
        return
    with pytest.raises(ForgeUnsupported):
        harness.forge.close_pr(comp, permit=permit, cancel=harness.cancel)


def test_each_permit_is_consumed_once_per_call(harness: Harness) -> None:
    harness.full_flow()
    assert len(harness.permits.consumed) == 3
    assert len(set(harness.permits.consumed)) == 3


# --- commit: tree equals diff_hash (03 §9; POL-21) ---------------------------------------------


def test_commit_tree_equals_the_evidence_diff_hash(harness: Harness) -> None:
    res = harness.do_commit()
    assert res.tree_id == harness.edited_tree
    assert plumb(harness.run_git, "rev-parse", f"{res.commit_id}^{{tree}}") == harness.edited_tree
    assert plumb(harness.run_git, "rev-parse", f"{res.commit_id}^") == harness.base_commit


def test_a_different_edit_set_is_refused(harness: Harness) -> None:
    with pytest.raises(ForgeRefused):
        harness.do_commit(paths=("app.py",))  # the test file is missing: the tree differs
    with pytest.raises(ForgeRefused):
        harness.do_commit(expected_tree=harness.base_tree)  # edits that are not in the tree


def test_a_named_path_missing_from_the_evidence_tree_is_refused(harness: Harness) -> None:
    with pytest.raises(ForgeRefused):
        harness.do_commit(paths=(*harness.paths, "no/such/file.py"))


def test_commit_message_and_identity_are_fixed(harness: Harness) -> None:
    res = harness.do_commit()
    raw = plumb(harness.run_git, "cat-file", "-p", res.commit_id)
    header, _, message = raw.partition("\n\n")
    assert "author SENTINEL <sentinel@localhost>" in header
    assert "committer SENTINEL <sentinel@localhost>" in header
    assert message.strip() == (
        f"SENTINEL proposed fix for work item {harness.item_id} (run {harness.run_id})"
    )
    assert not re.search(r"^[A-Za-z-]+: ", message, re.MULTILINE)  # no trailers (T-15)


# --- push: branch from the ULID only, never forced, never the default branch -----------------


def test_push_creates_only_the_item_branch(harness: Harness) -> None:
    res = harness.do_commit()
    pushed = harness.do_push(res.commit_id)
    harness.settle(res)
    assert pushed.branch == harness.branch
    assert pushed.remote_ref == f"refs/heads/{harness.branch}"
    branches = harness.remote_branches()
    assert set(branches) == {"refs/heads/main", f"refs/heads/{harness.branch}"}
    assert plumb(harness.remote, "rev-parse", "refs/heads/main") == harness.base_commit
    assert plumb(harness.remote, "rev-parse", f"refs/heads/{harness.branch}") == res.commit_id


@pytest.mark.parametrize(
    "branch",
    ["main", "sentinel/not-a-ulid", "feature/x", "-evil", "sentinel/01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"],
)
def test_a_branch_that_is_not_this_items_ulid_is_refused_by_the_contract(
    harness: Harness, branch: str
) -> None:
    with pytest.raises(ValidationError):
        PushRequest(
            run_id=harness.run_id,
            work_item_id=harness.item_id,
            repo_id=harness.repo_id,
            commit_id="b" * 40,
            branch=branch,
        )


def test_a_non_fast_forward_push_is_refused_and_the_branch_is_unchanged(
    harness: Harness,
) -> None:
    first = harness.do_commit()
    harness.do_push(first.commit_id)
    harness.settle(first)
    second = harness.divergent_commit()
    # Both forges: an item branch pushed at another commit is never moved (P3-04r M3), refused
    # before any ledger entry or permit.
    consumed = len(harness.permits.consumed)
    with pytest.raises(ForgeRefused):
        harness.do_push(second.commit_id)
    assert harness.events.types().count("ledger.failed") == 0
    assert len(harness.permits.consumed) == consumed + 0
    assert plumb(harness.remote, "rev-parse", f"refs/heads/{harness.branch}") == first.commit_id


def test_push_of_a_commit_that_was_never_staged_is_refused(harness: Harness) -> None:
    harness.do_commit()
    with pytest.raises(ForgeRefused):
        harness.do_push("d" * 40)
    assert harness.events.drafts == []


# --- open PR: idempotent, V6 rule, evidence ---------------------------------------------------


def test_open_pr_is_idempotent(harness: Harness) -> None:
    res = harness.do_commit()
    harness.do_push(res.commit_id)
    first = harness.do_pr(res.commit_id, res.tree_id)
    second = harness.do_pr(res.commit_id, res.tree_id)
    assert second == first
    pr_events = [d for d in harness.events.drafts if d.data["entry"]["action"] == "open_pr"]  # type: ignore[index]
    assert [d.type for d in pr_events] == [EventType.LEDGER_INTENT, EventType.LEDGER_COMMITTED]
    assert len(list(harness.records_dir.rglob("*.json"))) == 1


def test_find_pr_returns_the_record_or_none(harness: Harness) -> None:
    find = harness.find_request()
    missing = harness.forge.find_pr(
        find, permit=harness.permit(CodeAction.FIND_PR, find), cancel=harness.cancel
    )
    assert missing is None
    harness.full_flow()
    found = harness.forge.find_pr(
        find, permit=harness.permit(CodeAction.FIND_PR, find), cancel=harness.cancel
    )
    assert found is not None
    assert found.work_item_id == harness.item_id


def test_pr_record_holds_chain_head_evidence_and_the_v6_label(harness: Harness) -> None:
    res = harness.do_commit()
    harness.do_push(res.commit_id)
    record = harness.do_pr(res.commit_id, res.tree_id)
    assert record.v6_label is None
    assert record.chain_head.seq >= 3  # the push's two events and the PR's INTENT
    assert record.chain_head.run_id == harness.run_id
    kinds = {e.kind.value: e.status.value for e in record.evidence_summary}
    assert kinds == {
        "repro_failed": "passed",
        "repro_passed": "passed",
        "suite_passed": "passed",
        "lint_passed": "passed",
        "policy_passed": "passed",
        "review_passed": "passed",
    }
    assert record.commit_id == res.commit_id
    assert record.tree_id == res.tree_id


@pytest.mark.parametrize("missing", range(5))
def test_missing_v1_to_v5_evidence_is_refused(harness: Harness, missing: int) -> None:
    res = harness.do_commit()
    harness.do_push(res.commit_id)
    full = evidence_set(harness.run_id, res.tree_id)
    partial = full[:missing] + full[missing + 1 :]
    consumed = len(harness.permits.consumed)
    with pytest.raises((ValidationError, ForgeRefused)):
        harness.do_pr(res.commit_id, res.tree_id, evidence=partial)
    assert len(harness.permits.consumed) == consumed
    assert not list(harness.records_dir.rglob("*.json"))


def test_evidence_for_another_diff_is_refused(harness: Harness) -> None:
    res = harness.do_commit()
    harness.do_push(res.commit_id)
    with pytest.raises((ValidationError, ForgeRefused)):
        harness.do_pr(res.commit_id, res.tree_id, evidence=evidence_set(harness.run_id, "e" * 40))


def test_failed_v6_is_refused(harness: Harness) -> None:
    res = harness.do_commit()
    harness.do_push(res.commit_id)
    with pytest.raises((ValidationError, ForgeRefused)):
        harness.do_pr(
            res.commit_id,
            res.tree_id,
            evidence=evidence_set(harness.run_id, res.tree_id, v6="failed"),
        )


def test_not_built_missing_and_other_tree_v6_are_refused(harness: Harness) -> None:
    """06 G3 / 15 L-E11: both forges refuse a not_built, a missing and a wrong-tree V6."""
    res = harness.do_commit()
    harness.do_push(res.commit_id)
    full = evidence_set(harness.run_id, res.tree_id)
    wrong = evidence_set(harness.run_id, "e" * 40)[-1]
    cases = {
        "not_built": [*full[:5], evidence_set(harness.run_id, res.tree_id, v6="not_built")[-1]],
        "missing": full[:5],
        "other_tree": [*full[:5], wrong],
    }
    for name, evidence in cases.items():
        consumed = len(harness.permits.consumed)
        with pytest.raises((ValidationError, ForgeRefused)):
            harness.do_pr(res.commit_id, res.tree_id, evidence=evidence)
        assert len(harness.permits.consumed) == consumed, name
        assert not list(harness.records_dir.rglob("*.json")), name


def test_pr_for_a_branch_that_was_not_pushed_is_refused(harness: Harness) -> None:
    res = harness.do_commit()
    with pytest.raises(ForgeRefused):
        harness.do_pr(res.commit_id, res.tree_id)
    assert harness.events.drafts == []


def test_a_pr_for_a_commit_whose_tree_is_not_the_evidenced_tree_is_refused(
    harness: Harness,
) -> None:
    """P3-04r M2 (POL-12: an unmodified tree id): the pushed commit's tree must be `tree_id`."""
    res = harness.do_commit()
    harness.do_push(res.commit_id)
    other = harness.base_tree  # a consistent request for another tree
    evidence = evidence_set(harness.run_id, other, v6="passed")
    consumed = len(harness.permits.consumed)
    with pytest.raises(ForgeRefused):
        harness.do_pr(res.commit_id, other, evidence=evidence)
    assert len(harness.permits.consumed) == consumed
    assert not list(harness.records_dir.rglob("*.json"))


# --- ledger order and fail-closed (04 §9; D12; T-23) -----------------------------------------


def test_ledger_order_is_intent_effect_committed(harness: Harness) -> None:
    res = harness.do_commit()
    seen: dict[str, bool] = {}

    def observe(draft: Any) -> None:
        kind = draft.type.value
        if kind in ("ledger.intent", "ledger.committed"):
            seen[kind] = f"refs/heads/{harness.branch}" in harness.remote_branches()

    def observe_push(draft: Any) -> None:
        if draft.data["entry"]["action"] == "push_branch":
            observe(draft)

    harness.events.after_write = observe_push
    harness.do_push(res.commit_id)
    harness.settle(res)
    assert seen == {"ledger.intent": False, "ledger.committed": True}
    assert harness.push_types() == ["ledger.intent", "ledger.committed"]
    entry = next(
        d for d in harness.events.drafts if d.data["entry"]["action"] == "push_branch"
    ).data["entry"]
    assert entry["idempotency_key"] == f"{harness.item_id}:push_branch"  # type: ignore[index]


def test_permit_is_consumed_after_intent_and_before_the_effect(harness: Harness) -> None:
    res = harness.do_commit()
    log: list[str] = []
    harness.events.after_write = lambda d: log.append(d.type.value)
    harness.permits.on_consume = lambda b: log.append(
        f"consume:{'pushed' if harness.remote_branches() else 'not-pushed'}"
    )
    harness.do_push(res.commit_id)
    if harness.extra.get("push_deferred"):
        # One permit per action: `push_branch` stages (consume, no effect); the effect's permit
        # is the `open_pr` one, consumed after the push INTENT and before the push.
        log.clear()
        harness.settle(res)
        assert log[:3] == ["ledger.intent", "ledger.intent", "consume:not-pushed"]  # open_pr, push
        return
    assert log == ["ledger.intent", "consume:not-pushed", "ledger.committed"]


def test_intent_not_persisted_means_no_effect(harness: Harness) -> None:
    res = harness.do_commit()
    if harness.extra.get("push_deferred"):
        harness.do_push(res.commit_id)  # stages only; the effect is inside open_pr
        harness.events.fail_types = {EventType.LEDGER_INTENT}
        req = harness.open_request(res.commit_id, res.tree_id)
        permit = harness.permit(CodeAction.OPEN_PR, req)
        with pytest.raises(ForgeLedgerFailed):
            harness.forge.open_pr(req, permit=permit, cancel=harness.cancel)
        assert harness.remote_branches() == []
        assert not harness.remote.exists()
        assert len(harness.permits.consumed) == 2  # the commit's and the staging's only
        harness.events.fail_types = set()
        harness.forge.open_pr(req, permit=permit, cancel=harness.cancel)  # permit intact
        assert harness.remote_branches()
        return
    harness.events.fail_types = {EventType.LEDGER_INTENT}
    req = harness.push_request(res.commit_id)
    permit = harness.permit(CodeAction.PUSH_BRANCH, req)
    with pytest.raises(ForgeLedgerFailed):
        harness.forge.push_branch(req, permit=permit, cancel=harness.cancel)
    assert harness.remote_branches() == []
    assert not harness.remote.exists()
    assert len(harness.permits.consumed) == 1  # only the commit's permit
    harness.events.fail_types = set()
    harness.forge.push_branch(req, permit=permit, cancel=harness.cancel)  # the permit is intact
    assert harness.remote_branches()


def test_intent_not_persisted_means_no_pr_record(harness: Harness) -> None:
    res = harness.do_commit()
    harness.do_push(res.commit_id)
    harness.events.fail_types = {EventType.LEDGER_INTENT}
    with pytest.raises(ForgeLedgerFailed):
        harness.do_pr(res.commit_id, res.tree_id)
    assert not list(harness.records_dir.rglob("*.json"))


def test_a_kill_between_intent_and_effect_prevents_the_effect(harness: Harness) -> None:
    res = harness.do_commit()

    def kill_at_intent(draft: Any) -> None:
        if draft.type is EventType.LEDGER_INTENT:
            harness.kill.engage()

    if harness.extra.get("push_deferred"):
        harness.do_push(res.commit_id)
        harness.events.after_write = kill_at_intent
        consumed_before = len(harness.permits.consumed)
        with pytest.raises(ForgeKilled):
            harness.do_pr(res.commit_id, res.tree_id)
        assert harness.remote_branches() == []
        assert len(harness.permits.consumed) == consumed_before
        assert harness.push_types() == ["ledger.intent", "ledger.failed"]
        return
    harness.events.after_write = kill_at_intent
    consumed_before = len(harness.permits.consumed)
    with pytest.raises(ForgeKilled):
        harness.do_push(res.commit_id)
    assert harness.remote_branches() == []
    assert len(harness.permits.consumed) == consumed_before
    assert harness.events.types() == ["ledger.intent", "ledger.failed"]


def test_a_cancelled_token_prevents_the_effect(harness: Harness) -> None:
    res = harness.do_commit()
    harness.cancel.cancel("test")
    with pytest.raises(ForgeKilled):
        harness.do_push(res.commit_id)
    assert harness.remote_branches() == []
    assert harness.events.drafts == []


def test_an_intent_without_committed_is_left_alone(harness: Harness) -> None:
    res = harness.do_commit()
    harness.events.fail_types = {EventType.LEDGER_COMMITTED}
    with pytest.raises(ForgeLedgerFailed):
        harness.do_push(res.commit_id)
        harness.settle(res)
    # The effect happened; the forge leaves the INTENT for the reconciler (D12).
    assert (
        harness.push_types() if harness.extra.get("push_deferred") else harness.events.types()
    ) == ["ledger.intent"]
    assert harness.remote_branches()


# --- credentials (T-10; SEC-01) ---------------------------------------------------------------


def test_no_credential_reaches_a_subprocess_argv_url_or_config(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = environ_with_fake_token(monkeypatch)
    recorder = ProcessRecorder()
    monkeypatch.setattr(hostgit, "_popen", recorder)
    harness.full_flow()
    assert recorder.calls
    for argv, env, _cwd in recorder.calls:
        assert set(env) <= EXPECTED_ENV_KEYS
        assert not any(token in part for part in argv)
        assert not any(token in value for value in env.values())
        assert not any("://" in part for part in argv)
        assert not any(re.search(r"\b\w+@[\w.-]+:", part) for part in argv)
    clone_config = harness.forge_dir / "clones" / "roombook.git" / "config"
    for config in (harness.remote / "config", clone_config):
        text = config.read_text()
        assert token not in text
        assert "://" not in text
        assert not re.search(r"token|password|extraheader", text, re.IGNORECASE)


def test_a_forced_failure_leaves_no_token_in_the_data_directory(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = environ_with_fake_token(monkeypatch)
    first = harness.do_commit()
    harness.do_push(first.commit_id)
    harness.settle(first)
    second = harness.divergent_commit()
    with pytest.raises(ForgeRefused):
        harness.do_push(second.commit_id)
    for path in tree_files(harness.tmp / "data"):
        assert token.encode() not in path.read_bytes(), path
    assert token not in json.dumps([d.model_dump(mode="json") for d in harness.events.drafts])


# --- compensation (L86) -----------------------------------------------------------------------


def test_compensation_needs_its_own_permit(harness: Harness) -> None:
    harness.full_flow()
    comp = harness.comp_request()
    wrong = harness.permit(CodeAction.FIND_PR, harness.find_request())
    with pytest.raises(PermitRefused):
        harness.forge.close_pr(comp, permit=wrong, cancel=harness.cancel)
    close_permit = harness.permit(CodeAction.CLOSE_PR, comp)
    with pytest.raises(PermitRefused):  # a close permit does not delete a branch
        harness.forge.delete_branch(comp, permit=close_permit, cancel=harness.cancel)
    _close(harness, comp, close_permit)
    find = harness.find_request()
    after = harness.forge.find_pr(
        find, permit=harness.permit(CodeAction.FIND_PR, find), cancel=harness.cancel
    )
    if harness.extra.get("compensation", True):
        assert harness.events.types()[-1] == "ledger.compensated"
        assert after is None
    else:
        assert "ledger.compensated" not in harness.events.types()
        assert after is not None  # nothing was closed


def test_delete_branch_deletes_nothing(harness: Harness) -> None:
    harness.full_flow()
    comp = harness.comp_request()
    with pytest.raises(ForgeUnsupported):
        harness.forge.delete_branch(
            comp, permit=harness.permit(CodeAction.DELETE_BRANCH, comp), cancel=harness.cancel
        )
    assert f"refs/heads/{harness.branch}" in harness.remote_branches()


def test_the_requests_own_title_and_body_are_what_is_recorded_on_both_forges(
    harness: Harness,
) -> None:
    """P3-04r M5 (parity): when the request carries title and body they are sent or written
    exactly (the permit hash covers them)."""
    res = harness.do_commit()
    harness.do_push(res.commit_id)
    req = harness.open_request(
        res.commit_id, res.tree_id, title="Fix overlap", body="Facts only. No model text."
    )
    harness.forge.open_pr(
        req, permit=harness.permit(CodeAction.OPEN_PR, req), cancel=harness.cancel
    )
    (md,) = harness.records_dir.rglob("*.md")
    assert md.read_text() == "# Fix overlap\n\nFacts only. No model text.\n"
