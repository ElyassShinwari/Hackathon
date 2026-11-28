# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-04 re-check N2: on the GitHub forge `push_branch` only stages and the real push runs
inside `open_pr` on its permit (the deferred push, `push_deferred` in the forge contract
suite). POL-12's push rules therefore hold for `open_pr` too, on every forge kind: the head
branch is `sentinel/<ULID>` of this run, never the default branch, on the bound allowlisted
repository, never a force push, with V1-V6 evidence for the current diff hash, and its commit is
this run's gated commit of the PR's tree. Offline; no forge effect."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from gate_fakes import REPO_ENTRY, RUN_ID, make_world  # noqa: E402
from p312_support import (  # noqa: E402
    DIFF,
    OLD_DIFF,
    OTHER_ITEM,
    REPO,
    WORK_ITEM_ID,
    FactHooks,
    evidence_set,
    run_record,
    v6_passed,
)
from pydantic import BaseModel  # noqa: E402

from sentinel.domain.actions import CodeAction  # noqa: E402
from sentinel.domain.common import Requester, branch_name, request_hash  # noqa: E402
from sentinel.domain.forge import (  # noqa: E402
    CommitRequest,
    CommitResult,
    ForgeKind,
    OpenPrRequest,
    PushRequest,
    PushResult,
)
from sentinel.domain.policy import Decision, GateRequest  # noqa: E402
from sentinel.domain.run import RunState  # noqa: E402
from sentinel.policy.engine import PolicyEngine  # noqa: E402
from sentinel.tools.gate import ToolGate  # noqa: E402

BRANCH = branch_name(WORK_ITEM_ID)
RECORDED = evidence_set()
KINDS = [ForgeKind.LOCAL, ForgeKind.GITHUB]


def _gate(tmp_path, hooks: FactHooks, forge_kind: ForgeKind, repos=None):
    world = make_world(tmp_path)
    world.hooks = hooks
    world.gate = ToolGate(
        events=world.sink, permits=world.issuer, kill_flag=world.kill_flag,
        state_store=world.state, stop_file=world.stop_file, budget=world.budget,
        run_hooks=hooks, sandbox=world.sandbox, tools=world.tools,
        engine=PolicyEngine(repos=repos if repos is not None else {REPO: REPO_ENTRY},
                            write_policy=world.write_policy, forge_kind=forge_kind),
        redactor=world.redactor,
    )  # fmt: skip
    return world


def _run(world, action: CodeAction, typed: BaseModel, commit_tree: str = DIFF):
    request = GateRequest(
        run_id=RUN_ID, state=RunState.PROPOSING, requester=Requester.CODE, action=action,
        arguments={"request_sha256": request_hash(typed)},
        permit_request_hash=request_hash(typed),
    )  # fmt: skip
    results = {
        CodeAction.COMMIT: CommitResult(commit_id="c" * 40, tree_id=commit_tree),
        CodeAction.PUSH_BRANCH: PushResult(branch=BRANCH, commit_id="c" * 40, remote_ref="r"),
    }
    ran: list[bool] = []

    def execute(permit):
        ran.append(True)
        return results.get(action)

    return world.gate.run_code_action(request, execute, typed_request=typed), ran


def _commit() -> CommitRequest:
    return CommitRequest(run_id=RUN_ID, work_item_id=WORK_ITEM_ID, repo_id=REPO, git_dir="/tmp/g",
                         base_commit="b" * 40, paths=("roombook/x.py",),
                         expected_tree=DIFF)  # fmt: skip


def _pr(**update: Any) -> OpenPrRequest:
    data = dict(run_id=RUN_ID, work_item_id=WORK_ITEM_ID, repo_id=REPO, branch=BRANCH,
                base_branch="main", commit_id="c" * 40, tree_id=DIFF, evidence=RECORDED,
                title="SENTINEL proposed fix", body="Evidence: V1-V6 passed.\n")  # fmt: skip
    data.update(update)
    return OpenPrRequest.model_construct(**data) if update else OpenPrRequest(**data)


def _deferred_flow(world) -> None:
    """commit, then push_branch, which on GitHub only stages (`push_deferred`)."""
    assert _run(world, CodeAction.COMMIT, _commit())[0].executed
    push = PushRequest(run_id=RUN_ID, work_item_id=WORK_ITEM_ID, repo_id=REPO,
                       commit_id="c" * 40, branch=BRANCH)  # fmt: skip
    assert _run(world, CodeAction.PUSH_BRANCH, push)[0].executed


def _denied(world, outcome, ran, check: str) -> None:
    assert ran == [] and not outcome.executed
    decision = outcome.decisions[0]
    assert decision.decision is Decision.DENY and "POL-12" in decision.deciding_rule_ids
    assert decision.counted is True
    pol12 = next(r for r in decision.rules if r.rule_id == "POL-12")
    assert check in pol12.detail


@pytest.mark.parametrize("kind", KINDS)
def test_n2_the_deferred_push_flow_is_allowed_with_every_rule_met(tmp_path, kind):
    world = _gate(tmp_path, FactHooks(evidence_values=RECORDED), kind)
    _deferred_flow(world)
    outcome, ran = _run(world, CodeAction.OPEN_PR, _pr())
    assert outcome.executed and ran == [True]
    assert outcome.decisions[0].decision is Decision.ALLOW


@pytest.mark.parametrize("kind", KINDS)
def test_n2_open_pr_without_this_runs_gated_commit_is_refused(tmp_path, kind):
    world = _gate(tmp_path, FactHooks(evidence_values=RECORDED), kind)
    outcome, ran = _run(world, CodeAction.OPEN_PR, _pr())  # no gated commit, nothing staged
    _denied(world, outcome, ran, "gated commit")


@pytest.mark.parametrize("kind", KINDS)
def test_n2_open_pr_whose_commit_is_of_another_tree_is_refused(tmp_path, kind):
    world = _gate(tmp_path, FactHooks(evidence_values=RECORDED), kind)
    assert _run(world, CodeAction.COMMIT, _commit(), commit_tree=OLD_DIFF)[0].executed
    outcome, ran = _run(world, CodeAction.OPEN_PR, _pr())
    _denied(world, outcome, ran, "gated commit")


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("name", "update", "check"),
    [("head branch of another item", {"branch": branch_name(OTHER_ITEM)}, "(3)"),
     ("head branch is the default branch", {"branch": "main"}, "(5)"),
     ("another repository", {"repo_id": "otherrepo"}, "(4)")],
)  # fmt: skip
def test_n2_open_pr_is_held_to_the_push_rules(tmp_path, kind, name, update, check):
    world = _gate(tmp_path, FactHooks(evidence_values=RECORDED), kind)
    _deferred_flow(world)
    outcome, ran = _run(world, CodeAction.OPEN_PR, _pr(**update))
    _denied(world, outcome, ran, check)


@pytest.mark.parametrize("kind", KINDS)
def test_n2_open_pr_on_a_repository_off_the_allowlist_is_refused(tmp_path, kind):
    world = _gate(tmp_path, FactHooks(run_value=run_record(repo_id="otherrepo"),
                                      evidence_values=RECORDED), kind)  # fmt: skip
    outcome, ran = _run(world, CodeAction.OPEN_PR, _pr(repo_id="otherrepo"))
    _denied(world, outcome, ran, "(4)")


class _ForcedPr(BaseModel):
    """A PR request shape the contract does not have: one that asks to force the push."""

    run_id: str = RUN_ID
    work_item_id: str = WORK_ITEM_ID
    repo_id: str = REPO
    branch: str = BRANCH
    commit_id: str = "c" * 40
    tree_id: str = DIFF
    force: bool = True


@pytest.mark.parametrize("kind", KINDS)
def test_n2_open_pr_never_force_pushes(tmp_path, kind):
    world = _gate(tmp_path, FactHooks(evidence_values=RECORDED), kind)
    _deferred_flow(world)
    outcome, ran = _run(world, CodeAction.OPEN_PR, _ForcedPr())
    _denied(world, outcome, ran, "(6)")


@pytest.mark.parametrize("kind", KINDS)
def test_n2_open_pr_needs_v1_v6_for_the_current_diff_hash(tmp_path, kind):
    hooks = FactHooks(evidence_values=RECORDED)
    world = _gate(tmp_path, hooks, kind)
    _deferred_flow(world)
    hooks.evidence_values = evidence_set(v6=v6_passed(OLD_DIFF))  # V6 for an older diff
    outcome, ran = _run(world, CodeAction.OPEN_PR, _pr())
    _denied(world, outcome, ran, "(2)")
