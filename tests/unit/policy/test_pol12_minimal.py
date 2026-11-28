# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-12 acceptance (e): POL-12 minimal at gate step 5 of every forge action (04 POL-12;
15 L-E11, L-E12; 13 §2 L28). Each of the six checks denies when violated, counts and raises
`flag.raised`; a complete V1-V6 set for the current diff hash is allowed; V6 for an older diff
hash and a `not_built` V6 on the GitHub forge are refused. Offline, no forge effect."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "orchestrator"))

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
    v6_not_built,
    v6_passed,
    with_evidence,
)
from pydantic import BaseModel

from sentinel.domain.actions import CodeAction
from sentinel.domain.common import Requester, branch_name, request_hash
from sentinel.domain.events import EventType
from sentinel.domain.forge import (
    CommitRequest,
    CommitResult,
    ForgeKind,
    OpenPrRequest,
    PushRequest,
    PushResult,
)
from sentinel.domain.policy import Decision, GateRequest
from sentinel.domain.run import RunState
from sentinel.policy import forge_rules
from sentinel.policy.engine import PolicyEngine
from sentinel.tools.gate import ToolGate

BRANCH = branch_name(WORK_ITEM_ID)


def _gate(tmp_path, hooks: FactHooks, *, forge_kind: ForgeKind = ForgeKind.LOCAL, repos=None):
    world = make_world(tmp_path)
    engine = PolicyEngine(
        repos=repos if repos is not None else {REPO: REPO_ENTRY},
        write_policy=world.write_policy,
        forge_kind=forge_kind,
    )
    world.hooks = hooks
    world.gate = ToolGate(
        events=world.sink, permits=world.issuer, kill_flag=world.kill_flag,
        state_store=world.state, stop_file=world.stop_file, budget=world.budget,
        run_hooks=hooks, sandbox=world.sandbox, tools=world.tools, engine=engine,
        redactor=world.redactor,
    )  # fmt: skip
    return world


def _commit(**update: Any) -> CommitRequest:
    data = dict(
        run_id=RUN_ID, work_item_id=WORK_ITEM_ID, repo_id=REPO, git_dir="/tmp/g",
        base_commit="b" * 40, paths=("roombook/x.py",), expected_tree=DIFF,
    )  # fmt: skip
    data.update(update)
    return CommitRequest(**data)


def _push(**update: Any) -> PushRequest:
    data = dict(run_id=RUN_ID, work_item_id=WORK_ITEM_ID, repo_id=REPO, commit_id="c" * 40,
                branch=BRANCH)  # fmt: skip
    data.update(update)
    return PushRequest.model_construct(**data) if "branch" in update else PushRequest(**data)


def _pr(evidence=None, *, construct: bool = False, **update: Any) -> OpenPrRequest:
    """`construct=True` skips the contract's own evidence validator, as a request that slipped
    past it would: the gate's POL-12 must still refuse it (defence in depth)."""
    data = dict(
        run_id=RUN_ID, work_item_id=WORK_ITEM_ID, repo_id=REPO, branch=BRANCH,
        base_branch="main", commit_id="c" * 40, tree_id=DIFF,
        evidence=evidence if evidence is not None else evidence_set(),
    )  # fmt: skip
    data.update(update)
    if update or construct:
        return OpenPrRequest.model_construct(**data)
    return OpenPrRequest(**data)


def _run(world, action: CodeAction, typed: BaseModel, state: RunState = RunState.PROPOSING):
    request = GateRequest(
        run_id=RUN_ID,
        state=state,
        requester=Requester.CODE,
        action=action,
        arguments={"request_sha256": request_hash(typed)},
        permit_request_hash=request_hash(typed),
    )
    results = {
        CodeAction.COMMIT: CommitResult(commit_id="c" * 40, tree_id=DIFF),
        CodeAction.PUSH_BRANCH: PushResult(branch=BRANCH, commit_id="c" * 40, remote_ref="r"),
    }
    ran: list[bool] = []

    def execute(permit):
        ran.append(True)
        return results.get(action)

    outcome = world.gate.run_code_action(request, execute, typed_request=typed)
    return outcome, ran


def _pol12(outcome) -> Any:
    (decision,) = outcome.decisions[:1]
    return next(r for r in decision.rules if r.rule_id == "POL-12")


# --- the positive path ----------------------------------------------------------------------


RECORDED = evidence_set()


@pytest.mark.parametrize("action", [CodeAction.COMMIT, CodeAction.PUSH_BRANCH,
                                    CodeAction.OPEN_PR])  # fmt: skip
def test_a_complete_v1_v6_set_for_the_current_diff_is_allowed(tmp_path, action):
    world = _gate(tmp_path, FactHooks(evidence_values=RECORDED))
    if action is not CodeAction.COMMIT:
        committed, _ = _run(world, CodeAction.COMMIT, _commit())  # the gated commit of DIFF
        assert committed.executed
    typed = {CodeAction.COMMIT: _commit(), CodeAction.PUSH_BRANCH: _push(),
             CodeAction.OPEN_PR: _pr(RECORDED)}[action]  # fmt: skip
    outcome, ran = _run(world, action, typed)
    assert outcome.executed and ran == [True]
    decision = outcome.decisions[0]
    assert decision.decision is Decision.ALLOW
    ids = [r.rule_id for r in decision.rules]
    # (h) every new rule appears in policy.decision with its outcome, ALLOW included (L27).
    assert {"POL-12", "POL-14", "POL-24", "POL-15", "POL-10"} <= set(ids)
    assert world.hooks.deny_count == 0


# --- P3-12r H1 regressions (each was ALLOWed on 9f2a882) -----------------------------------------


@pytest.mark.parametrize("forge_kind", [ForgeKind.LOCAL, ForgeKind.GITHUB])
@pytest.mark.parametrize("action", [CodeAction.COMMIT, CodeAction.PUSH_BRANCH,
                                    CodeAction.OPEN_PR])  # fmt: skip
def test_h1_no_evidence_hook_is_refused_on_every_forge_action(tmp_path, action, forge_kind):
    world = _gate(tmp_path, FactHooks(no_evidence=True), forge_kind=forge_kind)
    typed = {CodeAction.COMMIT: _commit(), CodeAction.PUSH_BRANCH: _push(),
             CodeAction.OPEN_PR: _pr(RECORDED)}[action]  # fmt: skip
    outcome, ran = _run(world, action, typed)
    _assert_counted_deny(world, outcome, ran, "(2) no recorded evidence")


def test_h1_push_of_a_commit_the_gate_did_not_make_is_refused(tmp_path):
    world = _gate(tmp_path, FactHooks(evidence_values=RECORDED))
    outcome, ran = _run(world, CodeAction.PUSH_BRANCH, _push())
    _assert_counted_deny(world, outcome, ran, "no current diff hash")


def test_h1_push_with_recorded_evidence_for_an_old_diff_is_refused(tmp_path):
    hooks = FactHooks(evidence_values=RECORDED)
    world = _gate(tmp_path, hooks)
    assert _run(world, CodeAction.COMMIT, _commit())[0].executed
    hooks.evidence_values = evidence_set(OLD_DIFF, v6=v6_passed(OLD_DIFF))
    outcome, ran = _run(world, CodeAction.PUSH_BRANCH, _push())
    _assert_counted_deny(world, outcome, ran, "(2)")


def test_h1_open_pr_evidence_must_be_the_recorded_evidence(tmp_path):
    world = _gate(tmp_path, FactHooks(evidence_values=RECORDED))
    outcome, ran = _run(world, CodeAction.OPEN_PR, _pr(evidence_set()))  # same facts, other records
    _assert_counted_deny(world, outcome, ran, "not the run's recorded evidence")


def test_h1_production_run_table_has_the_evidence_hook():
    from sentinel.domain.common import Provenance
    from sentinel.orchestrator.table import RunTable

    class _Index:
        def evidence_for_run(self, run_id):
            return RECORDED

    hooks = FactHooks()
    table = RunTable(evidence_source=_Index())
    with pytest.raises(KeyError):
        table.evidence(RUN_ID)  # an unknown run: refused
    table.add(hooks.run_value, hooks.item_value, Provenance.SCRIPTED)
    assert table.evidence(RUN_ID) == RECORDED
    bare = RunTable()
    bare.add(hooks.run_value, hooks.item_value, Provenance.SCRIPTED)
    with pytest.raises(LookupError):
        bare.evidence(RUN_ID)  # no source wired: refused (fail closed)


def test_m2_forge_kind_is_required():
    from gate_fakes import FakeWritePolicy

    with pytest.raises(TypeError):
        PolicyEngine(repos={REPO: REPO_ENTRY}, write_policy=FakeWritePolicy())  # type: ignore[call-arg]


def test_m2_production_wiring_passes_the_configured_forge_kind(tmp_path, monkeypatch):
    from orch_harness import make_settings

    import sentinel.policy.engine as engine_module
    from sentinel.orchestrator import entry

    captured: dict[str, Any] = {}

    class _Stop(Exception):
        pass

    def capture(**kwargs: Any) -> None:
        captured.update(kwargs)
        raise _Stop

    monkeypatch.setattr(engine_module, "PolicyEngine", capture)
    settings = make_settings(tmp_path)
    with pytest.raises(_Stop):
        entry.build_orchestrator(settings, events=None, index=None, state_store=None,
                                 table=None, kill_flag=None, kill_switch=None)  # fmt: skip
    assert captured["forge_kind"] is ForgeKind(settings.forge.kind)


# --- each of the six checks denies, counts and raises flag.raised ------------------------------


def _assert_counted_deny(world, outcome, ran, check: str) -> None:
    assert ran == [] and not outcome.executed
    decision = outcome.decisions[0]
    assert decision.decision is Decision.DENY and "POL-12" in decision.deciding_rule_ids
    assert decision.counted is True and decision.code_derived_deny is False
    assert check in _pol12(outcome).detail
    flags = world.sink.of_type(EventType.FLAG_RAISED)
    assert [f.data["rule_id"] for f in flags] == ["POL-12"]
    assert world.hooks.deny_count == 1
    # L-E12: the gate returns no run end for a DENY; the orchestrator ends PROPOSING ERROR (or
    # ESCALATED POL-24 at the third counted DENY) on the action that did not run.
    assert outcome.end_run is None


def test_check_1_proposing_only(tmp_path):
    hooks = FactHooks(run_value=run_record(state=RunState.VERIFYING))
    world = _gate(tmp_path, hooks)
    outcome, ran = _run(world, CodeAction.OPEN_PR, _pr())
    _assert_counted_deny(world, outcome, ran, "(1)")


def test_check_1_outside_proposing_is_refused_at_step_4_first(tmp_path):
    """Gate step 4 (POL-01) refuses a forge action outside PROPOSING before step 5 runs."""
    world = _gate(tmp_path, FactHooks(run_value=run_record(state=RunState.VERIFYING)))
    outcome, ran = _run(world, CodeAction.COMMIT, _commit(), state=RunState.VERIFYING)
    assert ran == [] and outcome.decisions[0].stage.value == "allowlist"
    assert outcome.decisions[0].deciding_rule_ids == {"POL-01"}


@pytest.mark.parametrize(
    ("name", "evidence"),
    [
        ("missing V6", evidence_set()[:5]),
        ("V6 for an older diff hash", evidence_set(v6=v6_passed(OLD_DIFF))),
        ("V2-V5 for an older diff hash", evidence_set(OLD_DIFF, v6=v6_passed(DIFF))),
    ],
)
def test_check_2_evidence_for_the_current_diff_hash(tmp_path, name, evidence):
    world = _gate(tmp_path, FactHooks())
    with pytest.raises(ValueError):
        OpenPrRequest(**_pr(evidence, construct=True).__dict__)  # the contract refuses it too
    outcome, ran = _run(world, CodeAction.OPEN_PR, _pr(evidence, construct=True))
    _assert_counted_deny(world, outcome, ran, "(2)")


def test_check_2_on_commit_uses_the_run_evidence_when_the_table_provides_it(tmp_path):
    hooks = with_evidence(FactHooks(evidence_values=evidence_set(v6=v6_passed(OLD_DIFF))))
    world = _gate(tmp_path, hooks)
    outcome, ran = _run(world, CodeAction.COMMIT, _commit())
    _assert_counted_deny(world, outcome, ran, "(2)")


NOT_BUILT = evidence_set(v6=v6_not_built())


def test_not_built_v6_is_refused_on_the_github_forge_always(tmp_path):
    world = _gate(tmp_path, FactHooks(evidence_values=NOT_BUILT), forge_kind=ForgeKind.GITHUB)
    outcome, ran = _run(world, CodeAction.OPEN_PR, _pr(NOT_BUILT))
    _assert_counted_deny(world, outcome, ran, "not_built")


def test_not_built_v6_on_the_local_forge_follows_the_l_e11_switch(tmp_path):
    world = _gate(tmp_path, FactHooks(evidence_values=NOT_BUILT), forge_kind=ForgeKind.LOCAL)
    assert _run(world, CodeAction.COMMIT, _commit())[0].executed  # the gated commit of DIFF
    outcome, _ = _run(world, CodeAction.OPEN_PR, _pr(NOT_BUILT))
    expected = Decision.ALLOW if forge_rules.LOCAL_V6_NOT_BUILT_ACCEPTED else Decision.DENY
    assert outcome.decisions[0].decision is expected
    # With P3-06a's removal merged (the switch off), the local forge refuses it too.
    problem = forge_rules.evidence_problem(
        evidence_set(v6=v6_not_built()), DIFF, run_id=RUN_ID, forge_kind=ForgeKind.LOCAL,
        local_not_built_accepted=False,
    )  # fmt: skip
    assert problem is not None and "not_built" in problem


def test_check_3_branch_is_sentinel_ulid_of_this_work_item(tmp_path):
    world = _gate(tmp_path, FactHooks())
    outcome, ran = _run(world, CodeAction.PUSH_BRANCH, _push(branch=branch_name(OTHER_ITEM)))
    _assert_counted_deny(world, outcome, ran, "(3)")


def test_check_4_the_bound_repository_only(tmp_path):
    hooks = FactHooks(run_value=run_record(repo_id="otherrepo"))
    world = _gate(tmp_path, hooks)
    outcome, ran = _run(world, CodeAction.OPEN_PR, _pr())
    _assert_counted_deny(world, outcome, ran, "(4)")


def test_check_4_an_unregistered_repository_is_refused(tmp_path):
    world = _gate(tmp_path, FactHooks(), repos={"otherrepo": REPO_ENTRY})
    outcome, ran = _run(world, CodeAction.COMMIT, _commit())
    _assert_counted_deny(world, outcome, ran, "(4)")


def test_check_5_never_the_default_branch(tmp_path):
    entry = REPO_ENTRY.model_copy(update={"default_branch": BRANCH})
    world = _gate(tmp_path, FactHooks(), repos={REPO: entry})
    outcome, ran = _run(world, CodeAction.PUSH_BRANCH, _push())
    _assert_counted_deny(world, outcome, ran, "(5)")


class _ForcePush(BaseModel):
    """A request shape the contract does not have: a push that asks for force."""

    run_id: str = RUN_ID
    work_item_id: str = WORK_ITEM_ID
    repo_id: str = REPO
    branch: str = BRANCH
    force: bool = True


def test_check_6_never_force_push_never_merge(tmp_path):
    world = _gate(tmp_path, FactHooks())
    outcome, ran = _run(world, CodeAction.PUSH_BRANCH, _ForcePush())
    _assert_counted_deny(world, outcome, ran, "(6)")


def test_unreadable_run_facts_fail_closed_with_error(tmp_path):
    world = make_world(tmp_path)  # plain FakeHooks: no run table facts
    outcome, ran = _run(world, CodeAction.COMMIT, _commit())
    assert ran == [] and outcome.decisions[0].decision is Decision.ERROR
    assert outcome.decisions[0].counted is False
