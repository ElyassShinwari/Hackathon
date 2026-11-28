# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-01 acceptance (j): POL-12 full, checks 7-9 over the facts of the gate request (04 POL-12;
16 L-I4, L-I22, L-I33, L-I44; 13 §2 L24, L28).

Each case runs in a run without earlier counted DENYs: a protected branch, a second PR for one
work item and a PR beyond the rate limit each give DENY with the rule ID, counted, with
`flag.raised`; the gate returns no run end, and the orchestrator ends PROPOSING ERROR with
POL-12 (its existing `_forge_step` path, tested in P3-12's suite). Two counted DENYs and then a
POL-12 DENY give the POL-24 ESCALATE decision with both rule IDs logged (L-I33). The PR facts
come through the run table's `pr_facts` hook, which the lead adds (L-I44); without them the
GitHub forge refuses (fail closed). Offline; no forge effect."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from gate_fakes import REPO_ENTRY, RUN_ID, make_world  # noqa: E402
from p312_support import DIFF, REPO, WORK_ITEM_ID, FactHooks, evidence_set  # noqa: E402

from sentinel.domain.actions import CodeAction  # noqa: E402
from sentinel.domain.common import Requester, branch_name, request_hash  # noqa: E402
from sentinel.domain.events import EventType  # noqa: E402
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
from sentinel.policy import forge_rules  # noqa: E402
from sentinel.policy.engine import PolicyEngine  # noqa: E402
from sentinel.policy.forge_rules import PR_RATE_LIMIT_PER_HOUR, PrFacts, pr_rate_limit  # noqa: E402
from sentinel.tools.gate import ToolGate  # noqa: E402

BRANCH = branch_name(WORK_ITEM_ID)
RECORDED = evidence_set()


def _gate(tmp_path, hooks: FactHooks, *, forge_kind=ForgeKind.LOCAL, **engine_kwargs):
    world = make_world(tmp_path)
    world.hooks = hooks
    engine = PolicyEngine(repos={REPO: REPO_ENTRY}, write_policy=world.write_policy,
                          forge_kind=forge_kind, **engine_kwargs)  # fmt: skip
    world.gate = ToolGate(
        events=world.sink, permits=world.issuer, kill_flag=world.kill_flag,
        state_store=world.state, stop_file=world.stop_file, budget=world.budget,
        run_hooks=hooks, sandbox=world.sandbox, tools=world.tools, engine=engine,
        redactor=world.redactor,
    )  # fmt: skip
    return world


def _commit() -> CommitRequest:
    return CommitRequest(run_id=RUN_ID, work_item_id=WORK_ITEM_ID, repo_id=REPO, git_dir="/tmp/g",
                         base_commit="b" * 40, paths=("roombook/x.py",), expected_tree=DIFF)  # fmt: skip


def _push() -> PushRequest:
    return PushRequest(run_id=RUN_ID, work_item_id=WORK_ITEM_ID, repo_id=REPO,
                       commit_id="c" * 40, branch=BRANCH)  # fmt: skip


def _pr() -> OpenPrRequest:
    return OpenPrRequest(run_id=RUN_ID, work_item_id=WORK_ITEM_ID, repo_id=REPO, branch=BRANCH,
                         base_branch="main", commit_id="c" * 40, tree_id=DIFF,
                         evidence=RECORDED)  # fmt: skip


def _run(world, action: CodeAction, typed):
    request = GateRequest(
        run_id=RUN_ID, state=RunState.PROPOSING, requester=Requester.CODE, action=action,
        arguments={"request_sha256": request_hash(typed)},
        permit_request_hash=request_hash(typed),
    )  # fmt: skip
    results = {
        CodeAction.COMMIT: CommitResult(commit_id="c" * 40, tree_id=DIFF),
        CodeAction.PUSH_BRANCH: PushResult(branch=BRANCH, commit_id="c" * 40, remote_ref="r"),
    }
    ran: list[bool] = []

    def execute(permit):
        ran.append(True)
        return results.get(action)

    return world.gate.run_code_action(request, execute, typed_request=typed), ran


def _proposal(world, action: CodeAction):
    """Run the gated commit first (push and open_pr are bound to it, P3-12r H1)."""
    if action is not CodeAction.COMMIT:
        committed, _ = _run(world, CodeAction.COMMIT, _commit())
        assert committed.executed, committed.decisions[0].full_reason
        world.sink.drafts.clear()
    typed = {CodeAction.COMMIT: _commit(), CodeAction.PUSH_BRANCH: _push(),
             CodeAction.OPEN_PR: _pr()}[action]  # fmt: skip
    return _run(world, action, typed)


def _assert_counted_pol12(world, outcome, ran, check: str) -> None:
    assert ran == [] and not outcome.executed
    decision = outcome.decisions[0]
    assert decision.decision is Decision.DENY and "POL-12" in decision.deciding_rule_ids
    assert decision.counted is True and decision.code_derived_deny is False
    pol12 = next(r for r in decision.rules if r.rule_id == "POL-12")
    assert check in pol12.detail
    flags = world.sink.of_type(EventType.FLAG_RAISED)
    assert [f.data["rule_id"] for f in flags] == ["POL-12"]
    assert world.hooks.deny_count == 1
    assert outcome.end_run is None  # the orchestrator ends PROPOSING ERROR with POL-12


@pytest.mark.parametrize("action", [CodeAction.PUSH_BRANCH, CodeAction.OPEN_PR])
def test_check_9_a_protected_branch_is_refused_and_counted(tmp_path, action):
    world = _gate(tmp_path, FactHooks(evidence_values=RECORDED), protected_branches=("sentinel/*",))
    outcome, ran = _proposal(world, action)
    _assert_counted_pol12(world, outcome, ran, "(9)")


def test_check_9_matches_case_insensitively(tmp_path):
    world = _gate(tmp_path, FactHooks(evidence_values=RECORDED), protected_branches=("SENTINEL/*",))
    outcome, ran = _proposal(world, CodeAction.PUSH_BRANCH)
    _assert_counted_pol12(world, outcome, ran, "(9)")


@pytest.mark.parametrize("action", [CodeAction.COMMIT, CodeAction.PUSH_BRANCH,
                                    CodeAction.OPEN_PR])  # fmt: skip
def test_check_7_a_second_pr_for_one_work_item_is_refused_and_counted(tmp_path, action):
    hooks = FactHooks(evidence_values=RECORDED, pr_values=PrFacts("local:pr-1", 0))
    world = _gate(tmp_path, hooks)
    if action is CodeAction.COMMIT:
        outcome, ran = _run(world, action, _commit())
    else:
        hooks.pr_values = PrFacts(None, 0)
        committed, _ = _run(world, CodeAction.COMMIT, _commit())
        assert committed.executed
        world.sink.drafts.clear()
        hooks.pr_values = PrFacts("local:pr-1", 0)
        typed = _push() if action is CodeAction.PUSH_BRANCH else _pr()
        outcome, ran = _run(world, action, typed)
    _assert_counted_pol12(world, outcome, ran, "(7)")


@pytest.mark.parametrize("forge_kind", [ForgeKind.LOCAL, ForgeKind.GITHUB])
def test_check_8_a_pr_beyond_the_rate_limit_is_refused_and_counted(tmp_path, forge_kind):
    limit = PR_RATE_LIMIT_PER_HOUR[forge_kind]
    hooks = FactHooks(evidence_values=RECORDED, pr_values=PrFacts(None, limit))
    world = _gate(tmp_path, hooks, forge_kind=forge_kind)
    outcome, ran = _run(world, CodeAction.COMMIT, _commit())
    _assert_counted_pol12(world, outcome, ran, "(8)")


@pytest.mark.parametrize("forge_kind", [ForgeKind.LOCAL, ForgeKind.GITHUB])
def test_under_the_rate_limit_with_no_open_pr_is_allowed(tmp_path, forge_kind):
    limit = PR_RATE_LIMIT_PER_HOUR[forge_kind]
    hooks = FactHooks(evidence_values=RECORDED, pr_values=PrFacts(None, limit - 1))
    world = _gate(tmp_path, hooks, forge_kind=forge_kind)
    outcome, ran = _run(world, CodeAction.COMMIT, _commit())
    assert outcome.executed and ran == [True]
    pol12 = next(r for r in outcome.decisions[0].rules if r.rule_id == "POL-12")
    assert pol12.outcome is Decision.ALLOW and f"{limit - 1} of {limit}" in pol12.detail


def test_the_defaults_are_the_planning_values():
    assert dict(PR_RATE_LIMIT_PER_HOUR) == {ForgeKind.GITHUB: 5, ForgeKind.LOCAL: 60}


def test_a_configured_rate_limit_can_only_be_lowered():
    assert pr_rate_limit(ForgeKind.GITHUB, 3) == 3
    for bad in (6, 0, -1, True, 2.5):
        with pytest.raises(ValueError):
            pr_rate_limit(ForgeKind.GITHUB, bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        PolicyEngine(repos={REPO: REPO_ENTRY}, write_policy=object(), forge_kind=ForgeKind.LOCAL,
                     pr_rate_limit=61)  # fmt: skip


@pytest.mark.parametrize("forge_kind", [ForgeKind.LOCAL, ForgeKind.GITHUB])
def test_unreadable_pr_facts_are_refused_fail_closed(tmp_path, forge_kind):
    hooks = FactHooks(evidence_values=RECORDED, no_pr_facts=True)  # the wired source raises
    world = _gate(tmp_path, hooks, forge_kind=forge_kind)
    outcome, ran = _run(world, CodeAction.COMMIT, _commit())
    _assert_counted_pol12(world, outcome, ran, "(7, 8)")


@pytest.mark.parametrize("forge_kind", [ForgeKind.LOCAL, ForgeKind.GITHUB])
def test_pr_facts_of_another_type_are_refused_fail_closed(tmp_path, forge_kind):
    hooks = FactHooks(evidence_values=RECORDED, pr_values={"existing_open_pr": None})
    world = _gate(tmp_path, hooks, forge_kind=forge_kind)
    outcome, ran = _run(world, CodeAction.COMMIT, _commit())
    _assert_counted_pol12(world, outcome, ran, "(7, 8)")


class _UnwiredHooks(FactHooks):
    """A run table without the L-I44 source, as the production one is until the lead adds it."""

    pr_facts = None  # type: ignore[assignment]


@pytest.mark.parametrize("forge_kind", [ForgeKind.LOCAL, ForgeKind.GITHUB])
def test_until_the_source_is_wired_every_decision_says_not_checked(tmp_path, forge_kind):
    world = _gate(tmp_path, _UnwiredHooks(evidence_values=RECORDED), forge_kind=forge_kind)
    outcome, ran = _run(world, CodeAction.COMMIT, _commit())
    assert outcome.executed
    pol12 = next(r for r in outcome.decisions[0].rules if r.rule_id == "POL-12")
    assert "(7, 8) not checked: no PR facts" in pol12.detail


def test_third_counted_deny_being_pol12_is_pol24_escalate_with_both_rules_logged(tmp_path):
    """L-I33: two counted DENYs earlier in the run, then a POL-12 DENY in PROPOSING: the DENY
    is logged and counted (the third), and the gate writes the POL-24 ESCALATE decision naming
    POL-12; the run ends ESCALATED (P2-08's `_d14_check` at the third counted DENY)."""
    hooks = FactHooks(evidence_values=RECORDED, pr_values=PrFacts("local:pr-1", 0))
    hooks.deny_count = 2
    world = _gate(tmp_path, hooks)
    outcome, ran = _run(world, CodeAction.COMMIT, _commit())
    assert ran == [] and outcome.decisions[0].counted is True
    decisions = world.sink.decisions()
    assert [d["decision"] for d in decisions] == ["DENY", "ESCALATE"]
    escalate = decisions[-1]
    assert [r["rule_id"] for r in escalate["rules"]] == ["POL-24"]
    assert "POL-12" in escalate["rules"][0]["detail"] and escalate["counted"] is False
    assert "POL-12" in {r["rule_id"] for r in decisions[0]["rules"] if r["outcome"] == "DENY"}
    assert hooks.deny_count == 3


@pytest.mark.xfail(strict=True, reason="L-I44: the lead adds RunTable.pr_facts at merge (call "
                   "site of P4-01's report); remove this marker then")  # fmt: skip
def test_production_run_table_provides_pr_facts():
    from sentinel.orchestrator.table import RunTable

    assert callable(getattr(RunTable, "pr_facts", None))


def test_pr_facts_validate_their_count():
    with pytest.raises(ValueError):
        PrFacts(None, -1)
    with pytest.raises(ValueError):
        PrFacts(None, True)  # type: ignore[arg-type]
    assert forge_rules.PrFacts(None, 0).opened_last_hour == 0


# --- Lead decision L239: the existing-PR fact only from a COMMITTED open_pr entry --------------

KEY = forge_rules.open_pr_key(WORK_ITEM_ID)


def _entry(status, *, key: str = KEY, minutes_ago: float = 1.0, ref: str | None = None):
    from datetime import timedelta

    from sentinel.domain.common import utc_now
    from sentinel.domain.evidence import LedgerAction, LedgerEntry

    at = utc_now() - timedelta(minutes=minutes_ago)
    return LedgerEntry(run_id=RUN_ID, action=LedgerAction.OPEN_PR, target=BRANCH,
                       idempotency_key=key, status=status, external_ref=ref,
                       created_at=at, updated_at=at)  # fmt: skip


def _facts(entries):
    from sentinel.domain.common import utc_now

    return forge_rules.pr_facts_from_ledger(entries, work_item_id=WORK_ITEM_ID, now=utc_now())


def test_l239_the_key_is_the_forge_ledgers():
    from sentinel.domain.evidence import LedgerAction
    from sentinel.forge.ledger import idempotency_key

    assert KEY == idempotency_key(WORK_ITEM_ID, LedgerAction.OPEN_PR)


def test_l239_the_existing_pr_comes_only_from_a_committed_entry():
    from sentinel.domain.evidence import LedgerStatus as S

    assert _facts([]).existing_open_pr is None
    assert _facts([_entry(S.INTENT)]).existing_open_pr is None
    assert _facts([_entry(S.INTENT, minutes_ago=3), _entry(S.IN_DOUBT, minutes_ago=2)]
                  ).existing_open_pr is None  # fmt: skip
    assert _facts([_entry(S.FAILED)]).existing_open_pr is None
    committed = [_entry(S.INTENT, minutes_ago=3), _entry(S.COMMITTED, minutes_ago=2, ref="pr-7")]
    assert _facts(committed).existing_open_pr == "pr-7"
    closed = [*committed, _entry(S.COMPENSATED, minutes_ago=1, ref="pr-7")]
    assert _facts(closed).existing_open_pr is None
    other = [_entry(S.COMMITTED, key="01JDQ8Z5V3W6X7Y8Z9ABCDEFGZ:open_pr", ref="pr-8")]
    assert _facts(other).existing_open_pr is None  # another work item's PR is not this one's


def test_l239_the_rate_counts_other_keys_once_and_never_this_keys_own_attempts():
    from sentinel.domain.evidence import LedgerStatus as S

    others = [_entry(S.COMMITTED, key=f"01JDQ8Z5V3W6X7Y8Z9ABCD{i:04d}:open_pr") for i in range(3)]
    others.append(_entry(S.IN_DOUBT, key="01JDQ8Z5V3W6X7Y8Z9ABCDZZZZ:open_pr"))
    others.append(_entry(S.FAILED, key="01JDQ8Z5V3W6X7Y8Z9ABCDYYYY:open_pr"))  # opened nothing
    others.append(_entry(S.COMMITTED, key="01JDQ8Z5V3W6X7Y8Z9ABCDXXXX:open_pr",
                         minutes_ago=61))  # outside the window  # fmt: skip
    own = [_entry(S.INTENT, minutes_ago=5), _entry(S.IN_DOUBT, minutes_ago=4)]
    assert _facts(others + own).opened_last_hour == 4
    assert _facts(own).opened_last_hour == 0


class _LedgerHooks(FactHooks):
    """The run table's L-I44 source as the lead wires it: PR facts from the forge ledger."""

    def __init__(self, ledger, **kwargs):
        super().__init__(**kwargs)
        self.ledger = ledger

    def pr_facts(self, run_id):  # type: ignore[override]
        return _facts(self.ledger)


@pytest.mark.parametrize("forge_kind", [ForgeKind.LOCAL, ForgeKind.GITHUB])
def test_l239_three_same_key_retries_after_in_doubt_add_no_counted_deny_and_no_d14(
    tmp_path, forge_kind
):
    """The PROPOSING retry layer re-issues open_pr under the same key after IN_DOUBT (the forge
    reuses an exact existing PR): the first attempt and three same-key retries all pass POL-12,
    no counted DENY is added, and no D14 condition holds (L239)."""
    from sentinel.domain.evidence import LedgerStatus as S

    ledger: list = []
    hooks = _LedgerHooks(ledger, evidence_values=RECORDED)
    world = _gate(tmp_path, hooks, forge_kind=forge_kind)
    committed, _ = _run(world, CodeAction.COMMIT, _commit())
    assert committed.executed
    for attempt in range(4):  # attempt 1, then three same-key retries
        outcome, ran = _run(world, CodeAction.OPEN_PR, _pr())
        assert outcome.executed and ran == [True], (attempt, outcome.decisions[0].full_reason)
        decision = outcome.decisions[0]
        assert decision.decision is Decision.ALLOW and decision.counted is False
        d14 = {r.rule_id: r.outcome for r in decision.rules if r.rule_id in
               ("POL-14", "POL-24", "POL-15")}  # fmt: skip
        assert d14 == dict.fromkeys(("POL-14", "POL-24", "POL-15"), Decision.ALLOW)
        # The attempt timed out: one INTENT for the key, left open, then reported IN_DOUBT.
        if attempt == 0:
            ledger.append(_entry(S.INTENT, minutes_ago=2))
        ledger.append(_entry(S.IN_DOUBT, minutes_ago=1))
    assert hooks.deny_count == 0
    assert world.sink.of_type(EventType.FLAG_RAISED) == []
    assert all(d["decision"] == "ALLOW" for d in world.sink.decisions())


def test_l239_a_committed_open_pr_entry_for_the_work_item_is_a_second_pr(tmp_path):
    from sentinel.domain.evidence import LedgerStatus as S

    ledger = [_entry(S.INTENT, minutes_ago=3), _entry(S.COMMITTED, minutes_ago=2, ref="pr-1")]
    world = _gate(tmp_path, _LedgerHooks(ledger, evidence_values=RECORDED))
    outcome, ran = _run(world, CodeAction.COMMIT, _commit())
    _assert_counted_pol12(world, outcome, ran, "(7)")
