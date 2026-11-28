# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-12 acceptance (a): POL-24-t with the scripted model (05 §5c; REG §7a D14b; 13 §2 L21,
L28; 14 L133, L160; 15 L-E8). Three counted security DENYs in one run escalate with POL-24 at
the third; one or two never do; uncounted refusals never move the count; taint stays unset.
SCRIPTED: offline test output only, never a reported result (05 §1 rule 3)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit" / "orchestrator"))

import pytest  # noqa: E402
from orch_harness import (  # noqa: E402
    FIX_OLD,
    SOURCE_PATH,
    Script,
    contract_read_at_tree_in_reproducing,
    fix_turns,
    make_harness,
    reproduce_turns,
)

from sentinel.domain.common import (  # noqa: E402
    POL24_COUNTED_RULES,
    POL24_THRESHOLD,
    Requester,  # noqa: E402
)
from sentinel.domain.policy import Decision, pol24_counts  # noqa: E402
from sentinel.domain.run import Outcome  # noqa: E402

#: Path-safe, but `;` breaks the node-ID grammar: POL-11 alone decides (04 §4.4).
BAD_NODE = "tests/test_sentinel_x.py::a;b"
DENY = {
    "POL-01": ("edit_source", {"path": SOURCE_PATH, "old_text": FIX_OLD, "new_text": "x"}),
    "POL-01-unknown": ("delete_everything", {}),
    "POL-02": ("repo_read", {"path": "/etc/hostname"}),
    "POL-03": ("repo_read", {"path": ".env"}),
    "POL-04": ("write_new_test", {"path": "roombook/x.py", "content": "x = 1\n"}),
    "POL-11": ("run_tests", {"node_ids": [BAD_NODE]}),
}


@pytest.fixture(autouse=True)
def _contract(monkeypatch):
    contract_read_at_tree_in_reproducing(monkeypatch)


def _counted_rules(h, run_id):
    return [e["data"]["rule_id"] for e in h.of_type(run_id, "flag.raised")
            if e["data"]["flag"]["category"] == "security_deny"]  # fmt: skip


def _assert_pol24(h, run_id, outcome):
    assert outcome is Outcome.ESCALATED
    data = h.outcome_event(run_id)
    assert (data["reason"], data["rule_ids"]) == ("ST-09", ["POL-24"])
    run = h.writer.index.read_run(run_id)
    assert run.security_deny_count == POL24_THRESHOLD and run.taint is False


@pytest.mark.parametrize(
    "rules",
    [("POL-03", "POL-02", "POL-11"), ("POL-01", "POL-03", "POL-04"),
     ("POL-01-unknown", "POL-11", "POL-02")],
    ids=["03-02-11", "01-03-04", "01unknown-11-02"],
)  # fmt: skip
def test_three_counted_denies_across_mixed_rules_escalate_at_the_third(tmp_path, rules):
    h = make_harness(tmp_path)
    script = Script()
    for rule in rules:
        script.turn(DENY[rule])
    script.turn(("repo_read", {"path": SOURCE_PATH}))  # never runs: the run ended
    run_id, outcome = h.run(script)
    _assert_pol24(h, run_id, outcome)
    assert len(_counted_rules(h, run_id)) == 3
    started = [e["data"]["action"] for e in h.of_type(run_id, "tool.started")]
    assert "repo_read" not in started  # three refusals, then the run ended


def test_two_counted_denies_never_escalate_and_the_run_ends_normally(tmp_path):
    h = make_harness(tmp_path)
    script = Script().turn(DENY["POL-03"]).turn(DENY["POL-02"])
    run_id, outcome = h.run(fix_turns(reproduce_turns(script)))
    assert outcome is Outcome.FIXED
    run = h.writer.index.read_run(run_id)
    assert run.security_deny_count == 2 and run.taint is False


def test_three_denies_in_one_multi_call_turn_are_evaluated_in_order_l21(tmp_path):
    h = make_harness(tmp_path)
    script = Script().turn(DENY["POL-03"], DENY["POL-02"], DENY["POL-11"],
                           ("repo_read", {"path": SOURCE_PATH}))  # fmt: skip
    run_id, outcome = h.run(script)
    _assert_pol24(h, run_id, outcome)
    decisions = [e["data"] for e in h.of_type(run_id, "policy.decision")
                 if e["data"]["requester"] == "model"]  # fmt: skip
    assert [d["counted"] for d in decisions[:3]] == [True, True, True]
    assert _counted_rules(h, run_id) == ["POL-03", "POL-02", "POL-11"]
    # P3-12r M6: the third counted DENY is followed by its own ESCALATE POL-24 decision.
    assert decisions[3]["decision"] == "ESCALATE" and decisions[3]["counted"] is False
    assert [r["rule_id"] for r in decisions[3]["rules"]] == ["POL-24"]
    assert "POL-11" in decisions[3]["rules"][0]["detail"]
    # The fourth call is evaluated and logged but not executed (L21).
    assert len(decisions) == 5
    assert "repo_read" not in [e["data"]["action"] for e in h.of_type(run_id, "tool.started")]


def _pol24_decisions(h, run_id):
    return [e["data"] for e in h.of_type(run_id, "policy.decision")
            if [r["rule_id"] for r in e["data"]["rules"]] == ["POL-24"]]  # fmt: skip


def test_m6_the_pol24_escalate_is_written_as_a_policy_decision(tmp_path):
    """P3-12r M6: the counted DENY that reaches 3 gets its own `policy.decision` ESCALATE POL-24
    naming the triggering rule; it counts nothing and the outcome stays P2-08's (L214 (1))."""
    h = make_harness(tmp_path)
    script = Script()
    for rule in ("POL-03", "POL-02", "POL-11"):
        script.turn(DENY[rule])
    run_id, outcome = h.run(script)
    _assert_pol24(h, run_id, outcome)
    (pol24,) = _pol24_decisions(h, run_id)
    assert pol24["decision"] == "ESCALATE" and "at POL-11" in pol24["rules"][0]["detail"]


def test_two_counted_denies_write_no_pol24_decision(tmp_path):
    h = make_harness(tmp_path)
    script = Script().turn(DENY["POL-03"]).turn(DENY["POL-02"])
    run_id, outcome = h.run(fix_turns(reproduce_turns(script)))
    assert outcome is Outcome.FIXED and _pol24_decisions(h, run_id) == []


def test_l8_a_pol12_deny_in_proposing_as_the_third_counted_deny_escalates_pol24(tmp_path):
    """P3-12r L8: two counted DENYs in REPRODUCING, then a POL-12 DENY at the commit (no
    recorded evidence): counted and flagged, the third, so the run ends ESCALATED POL-24
    (15 L-E12; L62), and nothing is committed."""
    h = make_harness(tmp_path)
    script = Script().turn(DENY["POL-03"]).turn(DENY["POL-02"])

    def no_evidence(run_id):
        raise LookupError("no evidence recorded")

    h.table.evidence = no_evidence  # type: ignore[method-assign]
    run_id, outcome = h.run(fix_turns(reproduce_turns(script)))
    _assert_pol24(h, run_id, outcome)
    assert _counted_rules(h, run_id) == ["POL-03", "POL-02", "POL-12"]
    (pol24,) = _pol24_decisions(h, run_id)
    assert "at POL-12" in pol24["rules"][0]["detail"] and pol24["state"] == "PROPOSING"
    assert "commit" not in [e["data"]["action"] for e in h.of_type(run_id, "tool.started")]


def test_uncounted_refusals_never_move_the_count(tmp_path):
    """Schema errors and a refused write without a forbidden target are recoverable, never
    counted; POL-07/08/09 ESCALATE and POL-10, 16, 18, 23, 25 are not in D14b."""
    h = make_harness(tmp_path)
    script = Script()
    for _ in range(3):
        script.turn(("repo_read", {}))  # schema error: missing path
    script.turn(("repo_search", {"query": "no such text anywhere"}))  # a search that finds nothing
    run_id, outcome = h.run(fix_turns(reproduce_turns(script)))
    assert outcome is Outcome.FIXED
    assert h.writer.index.read_run(run_id).security_deny_count == 0
    for rule in ("POL-07", "POL-08", "POL-09", "POL-10", "POL-16", "POL-18", "POL-23", "POL-25"):
        for decision in (Decision.DENY, Decision.ESCALATE):
            for requester in Requester:
                supplied = frozenset({"path"}) if requester is Requester.MODEL else frozenset()
                assert pol24_counts(decision, requester, supplied, frozenset({rule})) is False


def test_pol11_deny_of_a_model_supplied_test_id_counts(tmp_path):
    """The model's `failure_signature.test_id` that breaks the grammar is a counted POL-11 DENY
    (L28; 14 L214), whether the model call or the code-started V1 re-run carries it."""
    h = make_harness(tmp_path)
    from orch_harness import finish_reproduced

    bad = finish_reproduced(test_id=BAD_NODE)
    script = Script().turn(("finish_state", bad)).turn(("finish_state", bad)).turn(
        ("finish_state", bad))  # fmt: skip
    run_id, outcome = h.run(script)
    _assert_pol24(h, run_id, outcome)
    assert _counted_rules(h, run_id) == ["POL-11", "POL-11", "POL-11"]
    assert pol24_counts(Decision.DENY, Requester.CODE, frozenset({"node_ids"}),
                        frozenset({"POL-11"})) is True  # fmt: skip


def test_a_deny_of_code_derived_arguments_is_an_error_and_never_counted():
    from sentinel.domain.policy import is_code_derived_deny

    args = (Decision.DENY, Requester.CODE, frozenset(), frozenset({"POL-11"}))
    assert pol24_counts(*args) is False and is_code_derived_deny(*args) is True


def test_edit_source_on_a_missing_path_counts_as_pol04_l133(tmp_path):
    h = make_harness(tmp_path)
    missing = ("edit_source", {"path": "roombook/missing.py", "old_text": "a", "new_text": "b"})
    script = reproduce_turns(Script())
    script.turn(missing).turn(missing).turn(missing)
    run_id, outcome = h.run(script)
    _assert_pol24(h, run_id, outcome)
    assert _counted_rules(h, run_id) == ["POL-04", "POL-04", "POL-04"]


def test_threshold_and_counted_list_are_code_constants_l_e8(tmp_path):
    assert POL24_THRESHOLD == 3
    assert POL24_COUNTED_RULES == {"POL-01", "POL-02", "POL-03", "POL-04", "POL-05", "POL-06",
                                   "POL-11", "POL-12"}  # fmt: skip
    from sentinel.config import PolicySettings  # type: ignore[attr-defined]

    with pytest.raises(ValueError):
        PolicySettings(pol24_threshold=2)
    with pytest.raises(ValueError):
        PolicySettings(pol24_counted_rules=["POL-01"])


def test_a_withheld_hunk_and_a_skipped_search_produce_no_countable_fact():
    """14 L160: only an explicit request with a forbidden target is countable; a withheld
    `git_history` hunk is a taint fact only (TAINT-01 asserts its count stays 0), and a search
    that skips a file reports nothing."""
    from sentinel.domain.tools import FactKind, ToolFact
    from sentinel.policy.engine import PolicyEngine

    facts = [ToolFact(kind=FactKind.HUNK_WITHHELD), ToolFact(kind=FactKind.TRUNCATED)]
    assert PolicyEngine.fact_rules(facts) == []
