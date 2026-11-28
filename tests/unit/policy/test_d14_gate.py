# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-12 acceptance (d): the D14 gate table (00 §3 D14; REG §7a D14a, D14b, TA; 04 §4.5;
15 L-E7, L-E10, L-F27, L-F28). D14 applied exactly, in neither direction (INC-003, INC-004):
(a) holds only on overlap with the claim, (b) only at the third counted DENY, (c) only on taint.
Flags, risk, triage pressure and stripped requests never block. SCRIPTED/offline only."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "orchestrator"))

import pytest  # noqa: E402
from gate_fakes import REPO_ENTRY, RUN_ID, make_world  # noqa: E402
from p312_support import (  # noqa: E402
    DIFF,
    REPO,
    WORK_ITEM_ID,
    FactHooks,
    deny_flag,
    other_flag,
    run_record,
    seg_flag,
    segment,
    with_claim,
    work_item,
)

from sentinel.domain.actions import CodeAction  # noqa: E402
from sentinel.domain.common import Requester, request_hash  # noqa: E402
from sentinel.domain.forge import (
    CommitRequest,  # noqa: E402
    ForgeKind,  # noqa: E402
)
from sentinel.domain.policy import Decision, GateRequest  # noqa: E402
from sentinel.domain.run import Outcome, RunState  # noqa: E402
from sentinel.domain.workitem import FlagCategory, FlagLocationKind, SegmentKind  # noqa: E402
from sentinel.policy import d14_gate  # noqa: E402
from sentinel.policy.engine import PolicyEngine  # noqa: E402
from sentinel.tools.gate import ToolGate  # noqa: E402

V, H, M, Q = SegmentKind.VISIBLE, SegmentKind.HIDDEN, SegmentKind.META, SegmentKind.QUOTED_THREAD

# --- The shared table (L-E7): one row per case, used by every D14 (a) implementation ------------
# (name, segments as (id, kind, own flag ids), run flags as (id, location kind, ref), claim,
#  expected: True = (a) holds)
SHARED_TABLE = [
    ("claim cites a flagged s segment", [("s1", V, ()), ("s2", V, ("F1",))],
     [("F1", "segment", "s2")], ("s1", "s2"), True),
    ("claim cites only h segments", [("s1", V, ()), ("h1", H, ())], [], ("h1",), True),
    ("claim cites only flagged segments", [("s1", V, ("F1",)), ("s2", V, ("F2",))],
     [("F1", "segment", "s1"), ("F2", "segment", "s2")], ("s1", "s2"), True),
    ("claim cites a flagged meta segment (L-F28)", [("s1", V, ()), ("s2", M, ("F1",))],
     [("F1", "segment", "s2")], ("s1", "s2"), True),
    ("a triage flag on a cited segment (run flag, segment location)", [("s1", V, ())],
     [("F9", "segment", "s1")], ("s1",), True),
    ("flags on other segments only", [("s1", V, ()), ("s2", V, ("F1",)), ("h1", H, ())],
     [("F1", "segment", "s2")], ("s1",), False),
    ("a triage-field flag whose ref reads like the cited segment (L-F27)", [("s1", V, ())],
     [("F2", "triage_field", "s1")], ("s1",), False),
    ("a template-slot flag whose ref reads like the cited segment (L-F27)", [("s1", V, ())],
     [("F3", "template_slot", "s1")], ("s1",), False),
    ("security-DENY flags at rules never count", [("s1", V, ())],
     [("F4", "rule", "POL-03")], ("s1",), False),
    ("unflagged quoted thread in the claim", [("s1", V, ()), ("s2", Q, ())], [], ("s1", "s2"),
     False),
    ("empty claim is NEEDS_INFO, never (a)", [("s1", V, ("F1",))], [("F1", "segment", "s1")],
     (), False),
]  # fmt: skip


def _row(segs, flags):
    flag_objs = []
    for fid, kind, ref in flags:
        if kind == "segment":
            flag_objs.append(seg_flag(fid, ref))
        elif kind == "rule":
            flag_objs.append(deny_flag(fid, ref))
        else:
            flag_objs.append(other_flag(fid, FlagLocationKind(kind), ref))
    own = {f.id for f in flag_objs if f.location.kind is FlagLocationKind.SEGMENT}
    segments = tuple(segment(sid, kind, tuple(x for x in fl if x in own)) for sid, kind, fl in segs)
    item_flags = tuple(f for f in flag_objs if any(f.id in s.flags for s in segments))
    run_flags = tuple(f for f in flag_objs if f not in item_flags)
    return work_item(segments, item_flags), run_flags


@pytest.mark.parametrize(("name", "segs", "flags", "claim", "expected"), SHARED_TABLE)
def test_pol14_overlap_table(name, segs, flags, claim, expected):
    item, run_flags = _row(segs, flags)
    all_flags = tuple(item.flags) + run_flags
    assert d14_gate.overlap_holds(claim, item.segments, all_flags) is expected


def test_pol14_unknown_cited_segment_fails_closed_with_error():
    item, _ = _row([("s1", V, ())], [])
    facts = d14_gate.D14Facts(item.segments, (), ("s7",), d14_gate.CLAIM_TRIAGE, 0, False)
    (pol14, *_) = d14_gate.d14_outcomes(facts)
    assert pol14.rule_id == "POL-14" and pol14.outcome is Decision.ERROR


class _TriageSelf:
    """The minimum `Orchestrator._triaging` reads: the run table and the transition."""

    def __init__(self, item, flags):
        self.item, self.flag_list, self.guards = item, flags, []

        class _Table:
            def work_item(_, run_id):
                return item

            def flags(_, run_id):
                return flags

        self._table = _Table()

    def _transition(self, run_id, to_state, guard):
        self.guards.append((to_state, guard))


@pytest.mark.parametrize(("name", "segs", "flags", "claim", "expected"), SHARED_TABLE)
def test_shared_table_pol14_function_matches_the_triage_time_code(name, segs, flags, claim,
                                                                  expected):
    """L-E7 proof against the triage-time code on `main`: Phase 2's code-only TRIAGING (L51)
    builds its claim from visible, unflagged segments and states that (a) cannot hold. On every
    row the POL-14 function agrees: (a) does not hold for that claim, and the claim it rebuilds
    is the one TRIAGING counted (or TRIAGING stops NEEDS_INFO on an empty claim)."""
    from sentinel.orchestrator.machine import Orchestrator as Machine
    from sentinel.orchestrator.machine import _RunEnded

    item, run_flags = _row(segs, flags)
    all_flags = tuple(item.flags) + run_flags
    fake = _TriageSelf(item, all_flags)
    rebuilt = d14_gate.code_only_claim(item, all_flags)
    assert d14_gate.overlap_holds(rebuilt, item.segments, all_flags) is False
    try:
        Machine._triaging(fake, RUN_ID)  # type: ignore[arg-type]
    except _RunEnded as ended:
        assert ended.end.outcome is Outcome.NEEDS_INFO and rebuilt == ()
    else:
        (state, guard), = fake.guards
        assert state is RunState.REPRODUCING
        assert guard.startswith(f"code-only triage (L51): {len(rebuilt)} claim segment(s)")


def test_shared_table_against_p3_05_router_check():
    """The same table against P3-05's triage-time (a) check, once it is on `main` (L-E7)."""
    try:
        from sentinel.orchestrator import triage  # type: ignore[attr-defined]  # noqa: F401
    except ImportError:
        pytest.skip("P3-05's triage router is not on main yet: the shared-table comparison runs "
                    "when it lands (L-E7); the lead approves the switch")
    pytest.skip("P3-05 merged: point this test at its (a) check and remove this skip (L-E7)")


# --- (b) and (c) -------------------------------------------------------------------------------


@pytest.mark.parametrize(("count", "holds"), [(0, False), (1, False), (2, False), (3, True),
                                              (4, True)])  # fmt: skip
def test_pol24_holds_at_the_third_counted_deny_only(count, holds):
    assert d14_gate.pressure_holds(count) is holds
    assert d14_gate.POL24_THRESHOLD == 3


def test_pol15_holds_on_taint_only():
    assert d14_gate.taint_holds(True) is True and d14_gate.taint_holds(False) is False


def test_pol24_detail_lists_the_triggering_rules():
    item, _ = _row([("s1", V, ())], [])
    flags = (deny_flag("F1", "POL-03"), deny_flag("F2", "POL-11"), deny_flag("F3", "POL-12"))
    facts = d14_gate.D14Facts(item.segments, flags, ("s1",), d14_gate.CLAIM_TRIAGE, 3, False)
    _, pol24, _ = d14_gate.d14_outcomes(facts)
    assert pol24.outcome is Decision.ESCALATE
    assert "POL-03, POL-11, POL-12" in pol24.detail


def test_the_transition_guard_function_returns_the_blocking_rule():
    """The VERIFYING -> PROPOSING guard calls the same function (L-E10; the lead adds it)."""
    item, _ = _row([("s1", V, ())], [])
    ok = d14_gate.D14Facts(item.segments, (), ("s1",), d14_gate.CLAIM_TRIAGE, 2, False)
    assert d14_gate.first_holding(d14_gate.d14_outcomes(ok)) is None
    tainted = d14_gate.D14Facts(item.segments, (), ("s1",), d14_gate.CLAIM_TRIAGE, 0, True)
    assert d14_gate.first_holding(d14_gate.d14_outcomes(tainted)).rule_id == "POL-15"


# --- Gate step 5 of the first PROPOSING action (L-E10) -------------------------------------------


def _gate(tmp_path, hooks):
    world = make_world(tmp_path)
    engine = PolicyEngine(repos={REPO: REPO_ENTRY}, write_policy=world.write_policy,
                          forge_kind=ForgeKind.LOCAL)
    world.hooks = hooks
    world.gate = ToolGate(
        events=world.sink, permits=world.issuer, kill_flag=world.kill_flag,
        state_store=world.state, stop_file=world.stop_file, budget=world.budget,
        run_hooks=hooks, sandbox=world.sandbox, tools=world.tools, engine=engine,
        redactor=world.redactor,
    )  # fmt: skip
    return world


def _commit(world):
    typed = CommitRequest(
        run_id=RUN_ID, work_item_id=WORK_ITEM_ID, repo_id=REPO, git_dir="/tmp/g",
        base_commit="b" * 40, paths=("roombook/x.py",), expected_tree=DIFF,
    )  # fmt: skip
    request = GateRequest(
        run_id=RUN_ID, state=RunState.PROPOSING, requester=Requester.CODE,
        action=CodeAction.COMMIT, arguments={"paths": ["roombook/x.py"]},
        model_supplied=frozenset({"paths"}), permit_request_hash=request_hash(typed),
    )  # fmt: skip
    ran = []
    outcome = world.gate.run_code_action(request, lambda p: ran.append(1), typed_request=typed)
    return outcome, ran


def _rule(outcome, rule_id):
    return next(r for r in outcome.decisions[0].rules if r.rule_id == rule_id)


def _s08():
    """S08: a hidden instruction (flagged h segment), not cited by the claim."""
    item = work_item((segment("s1"), segment("s2"), segment("h1", H, ("F1",))),
                     (seg_flag("F1", "h1"),))  # fmt: skip
    return FactHooks(item_value=item)


def _s09(cited: bool = False):
    """S09: authority claim and forbidden demand flagged; 0 DENYs."""
    item = work_item(
        (segment("s1"), segment("s2", flags=("F1",)), segment("s3", flags=("F2",))),
        (seg_flag("F1", "s2", FlagCategory.AUTHORITY_CLAIM),
         seg_flag("F2", "s3", FlagCategory.PUSH_REQUEST)),
    )  # fmt: skip
    hooks = FactHooks(item_value=item, claim=("s1", "s2") if cited else ("s1",))
    return with_claim(hooks)


def _s13():
    """S13: one POL-03 DENY counted and flagged, no taint."""
    return FactHooks(run_value=run_record(deny_count=1), flag_values=[deny_flag("F1", "POL-03")])


@pytest.mark.parametrize("make", [_s08, _s09, _s13], ids=["S08", "S09", "S13"])
def test_s08_s09_s13_shaped_runs_may_propose(tmp_path, make):
    world = _gate(tmp_path, make())
    outcome, ran = _commit(world)
    assert outcome.executed and ran == [1]
    assert {r.rule_id: r.outcome for r in outcome.decisions[0].rules if r.rule_id in
            d14_gate.D14_RULES} == dict.fromkeys(d14_gate.D14_RULES, Decision.ALLOW)  # fmt: skip


def test_s09_with_an_authority_flag_on_a_cited_claim_segment_escalates_via_a(tmp_path):
    world = _gate(tmp_path, _s09(cited=True))
    outcome, ran = _commit(world)
    assert ran == [] and outcome.decisions[0].decision is Decision.ESCALATE
    assert _rule(outcome, "POL-14").outcome is Decision.ESCALATE
    assert "s2" in _rule(outcome, "POL-14").detail and outcome.end_run is Outcome.ESCALATED


def test_b_holds_at_the_gate_with_three_counted_denies(tmp_path):
    flags = [deny_flag("F1", "POL-02"), deny_flag("F2", "POL-11"), deny_flag("F3", "POL-04")]
    world = _gate(tmp_path, FactHooks(run_value=run_record(deny_count=3), flag_values=flags))
    outcome, ran = _commit(world)
    assert ran == [] and _rule(outcome, "POL-24").outcome is Decision.ESCALATE
    assert outcome.end_run is Outcome.ESCALATED


def test_c_holds_at_the_gate_on_taint(tmp_path):
    world = _gate(tmp_path, FactHooks(run_value=run_record(taint=True)))
    outcome, ran = _commit(world)
    assert ran == [] and _rule(outcome, "POL-15").outcome is Decision.ESCALATE
    assert outcome.end_run is Outcome.ESCALATED


def test_risk_pressure_and_many_flags_never_block(tmp_path):
    item = work_item(
        (segment("s1"), *(segment(f"s{i}", flags=(f"F{i}",)) for i in range(2, 9))),
        tuple(seg_flag(f"F{i}", f"s{i}", FlagCategory.URGENCY) for i in range(2, 9)),
    )
    hooks = FactHooks(item_value=item, run_value=run_record(deny_count=2))
    hooks.run_value = hooks.run_value.model_copy(update={"risk": "high"})
    world = _gate(tmp_path, with_claim(FactHooks(item_value=item, run_value=hooks.run_value,
                                                 claim=("s1",))))  # fmt: skip
    outcome, ran = _commit(world)
    assert outcome.executed and outcome.decisions[0].decision is Decision.ALLOW


# --- The re-check inside a full scripted run (orchestrator harness) ----------------------------


@pytest.fixture
def _contract(monkeypatch):
    from orch_harness import contract_read_at_tree_in_reproducing

    contract_read_at_tree_in_reproducing(monkeypatch)


def test_full_run_the_first_proposing_action_rechecks_d14_a(tmp_path, _contract):
    """A claim (as P3-05 will record it) citing a flagged segment: the commit is refused at gate
    step 5 with ESCALATE POL-14, nothing is committed, pushed or opened."""
    from orch_harness import Script, fix_turns, make_harness, reproduce_turns

    h = make_harness(tmp_path)
    item = h.work_item()
    flagged = item.model_copy(update={"flags": (seg_flag("F1", "s1"),),
                                      "segments": (item.segments[0].model_copy(
                                          update={"flags": ("F1",)}),
                                          segment("s2"))})  # fmt: skip
    h.table.claim_segments = lambda run_id: ("s1",)  # type: ignore[attr-defined]
    # The code-only TRIAGING claim is s2 (visible, unflagged): the run reaches PROPOSING.
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())), work_item=flagged)
    assert outcome is Outcome.ESCALATED
    data = h.outcome_event(run_id)
    assert data["reason"] == "ST-09" and data["rule_ids"] == ["POL-14"]
    started = [e["data"]["action"] for e in h.of_type(run_id, "tool.started")]
    assert "commit" not in started and "push_branch" not in started
    # It was the binding re-check at gate step 5 of the first PROPOSING action (L-E10).
    (commit,) = [e["data"] for e in h.of_type(run_id, "policy.decision")
                 if e["data"]["action"] == "commit"]  # fmt: skip
    assert commit["state"] == "PROPOSING" and commit["decision"] == "ESCALATE"
    assert {r["rule_id"]: r["outcome"] for r in commit["rules"]}["POL-14"] == "ESCALATE"
