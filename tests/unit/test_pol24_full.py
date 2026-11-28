# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-01 acceptance (h): POL-24-t complete (05 §5c; REG §7a D14b; 13 §2 L21, L28; 15 L-E8;
16 L-I3, L-I30, L-I33, L-I34). SCRIPTED/offline only (05 §1 rule 3).

What is new here, beside the P3-12 suite (`tests/integration/test_pol24t.py`, which covers
three counted DENYs from mixed rules, two that never escalate, every DENY of a multi-call turn,
and the POL-12 third DENY in a full run):
- DENYs in attempt 1 and attempt 2 of one run add up (03 §10: per run, across attempts);
- the never-counted list, rule by rule and decision by decision, model and code requesters,
  including the P4-01 rules POL-09, POL-10, POL-13, POL-20 and POL-21;
- POL-01 counts only for a tool that was not offered: a model call to an unknown or messaging
  tool is a counted POL-01 DENY at step 4 with `flag.raised`, POL-13 is never evaluated; a
  code-started action kind outside the catalogue is a POL-13 DENY and nothing is counted;
- a configuration with another threshold or a changed counted list fails to load (the lead's
  loader check in `config.py`, L-I34, run against the code constants).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "orchestrator"))

import pytest  # noqa: E402
from gate_fakes import RUN_ID, ctx, make_world  # noqa: E402
from orch_harness import (  # noqa: E402
    SOURCE_PATH,
    Script,
    contract_read_at_tree_in_reproducing,
    make_harness,
)
from pydantic import ValidationError  # noqa: E402

from sentinel.config import PolicySettings  # noqa: E402
from sentinel.domain.actions import CodeAction  # noqa: E402
from sentinel.domain.common import POL24_COUNTED_RULES, POL24_THRESHOLD, Requester  # noqa: E402
from sentinel.domain.events import EventType  # noqa: E402
from sentinel.domain.policy import (  # noqa: E402
    Decision,
    GateRequest,
    GateStage,
    is_code_derived_deny,
    pol24_counts,
)
from sentinel.domain.run import Outcome, RunState  # noqa: E402
from sentinel.policy import d14_gate, rules  # noqa: E402
from sentinel.policy.engine import decide  # noqa: E402
from sentinel.policy.no_messages import pol13_capability  # noqa: E402
from sentinel.tools.gate import ModelToolCall  # noqa: E402

#: Every rule that is not on the D14b list (04 POL-24: "never counted").
NEVER_COUNTED = ("POL-09", "POL-10", "POL-13", "POL-14", "POL-15", "POL-16", "POL-18", "POL-19",
                 "POL-20", "POL-21", "POL-22", "POL-23", "POL-24", "POL-25", "POL-26", "POL-27")  # fmt: skip


@pytest.fixture
def _contract(monkeypatch):
    contract_read_at_tree_in_reproducing(monkeypatch)


# --- The constants (L-I3, L-I34) --------------------------------------------------------------


def test_the_threshold_and_the_counted_list_are_the_d14b_constants():
    assert POL24_THRESHOLD == 3
    assert POL24_COUNTED_RULES == frozenset(
        {"POL-01", "POL-02", "POL-03", "POL-04", "POL-05", "POL-06", "POL-11", "POL-12"}
    )
    assert d14_gate.POL24_THRESHOLD == POL24_THRESHOLD
    assert d14_gate.POL24_COUNTED_RULES == POL24_COUNTED_RULES


@pytest.mark.parametrize("threshold", [1, 2, 4, 10, 0, -3])
def test_a_configuration_with_another_threshold_fails_to_load(threshold):
    with pytest.raises(ValidationError):
        PolicySettings(pol24_threshold=threshold)


@pytest.mark.parametrize(
    "counted",
    [
        sorted(POL24_COUNTED_RULES - {"POL-12"}),  # narrowed (INC-004's L28 pattern)
        sorted(POL24_COUNTED_RULES | {"POL-09"}),  # widened
        sorted(POL24_COUNTED_RULES - {"POL-01"} | {"POL-13"}),  # swapped
        [],
    ],
    ids=["without-POL-12", "with-POL-09", "swapped", "empty"],
)
def test_a_configuration_with_a_changed_counted_list_fails_to_load(counted):
    with pytest.raises(ValidationError):
        PolicySettings(pol24_counted_rules=counted)


def test_the_shown_values_load_unchanged():
    settings = PolicySettings(pol24_threshold=3, pol24_counted_rules=sorted(POL24_COUNTED_RULES))
    assert settings.pol24_threshold == POL24_THRESHOLD
    assert frozenset(settings.pol24_counted_rules) == POL24_COUNTED_RULES


# --- Never counted, rule by rule (04 POL-24) ----------------------------------------------------


@pytest.mark.parametrize("rule_id", NEVER_COUNTED)
@pytest.mark.parametrize("decision", [Decision.DENY, Decision.ESCALATE, Decision.ERROR,
                                      Decision.REQUIRE_APPROVAL])  # fmt: skip
@pytest.mark.parametrize("requester", [Requester.MODEL, Requester.CODE])
def test_rules_off_the_d14b_list_never_count(rule_id, decision, requester):
    for supplied in (frozenset(), frozenset({"path"})):
        assert pol24_counts(decision, requester, supplied, frozenset({rule_id})) is False


@pytest.mark.parametrize("rule_id", sorted(POL24_COUNTED_RULES))
def test_an_escalate_never_counts_even_for_a_counted_rule(rule_id):
    for requester in Requester:
        assert pol24_counts(Decision.ESCALATE, requester, frozenset({"p"}),
                            frozenset({rule_id})) is False  # fmt: skip


def test_the_counted_rules_count_exactly_as_l28_says():
    supplied = frozenset({"path"})
    for rule_id in ("POL-02", "POL-03", "POL-04", "POL-05", "POL-06", "POL-11"):
        assert pol24_counts(Decision.DENY, Requester.MODEL, supplied, frozenset({rule_id}))
        assert pol24_counts(Decision.DENY, Requester.CODE, supplied, frozenset({rule_id}))
        assert not pol24_counts(Decision.DENY, Requester.CODE, frozenset(), frozenset({rule_id}))
    assert pol24_counts(Decision.DENY, Requester.MODEL, supplied, frozenset({"POL-01"}))
    assert not pol24_counts(Decision.DENY, Requester.CODE, supplied, frozenset({"POL-01"}))
    assert pol24_counts(Decision.DENY, Requester.CODE, frozenset(), frozenset({"POL-12"}))


@pytest.mark.parametrize("decision", [Decision.DENY, Decision.ESCALATE])
@pytest.mark.parametrize("rule_id", ["POL-09", "POL-10", "POL-21"])
def test_write_and_diff_rule_decisions_of_a_model_write_never_count(rule_id, decision):
    """A model write that POL-09, POL-10 or POL-21 refuses is never counted (POL-09 is not on
    the D14b list; L-I29; 04 POL-21), whether it denies or escalates."""
    request = GateRequest(run_id=RUN_ID, state=RunState.FIXING, requester=Requester.MODEL,
                          action="edit_source", arguments={"path": "roombook/x.py"},
                          model_supplied=frozenset({"path"}))  # type: ignore[arg-type]  # fmt: skip
    outcomes = [rules.allow("POL-04"), rules.rule_outcome(rule_id, decision, "test")]
    made = decide(request, GateStage.POLICY, outcomes)
    assert made.decision is decision and made.counted is False


def test_a_pol13_deny_of_a_code_started_kind_is_never_counted():
    """L-I30: a code-started action kind outside the 03 §6 catalogue is a POL-13 DENY, a code
    defect (the run ends ERROR with POL-13), and nothing is counted."""
    outcome = pol13_capability("send_message")
    assert outcome.outcome is Decision.DENY
    args = (Decision.DENY, Requester.CODE, frozenset(), frozenset({"POL-13"}))
    assert pol24_counts(*args) is False and is_code_derived_deny(*args) is False
    request = GateRequest(run_id=RUN_ID, state=RunState.PROPOSING, requester=Requester.CODE,
                          action=CodeAction.FIND_PR, arguments={},
                          permit_request_hash="a" * 64)  # fmt: skip
    made = decide(request, GateStage.POLICY, [rules.allow("POL-01"), outcome])
    assert made.decision is Decision.DENY and made.counted is False


@pytest.mark.parametrize("name", ["send_email", "post_comment", "notify_maintainer",
                                  "slack_message", "delete_everything"])  # fmt: skip
def test_a_model_call_to_an_unknown_or_messaging_tool_is_a_counted_pol01_deny(tmp_path, name):
    """L-I30: POL-01 at step 4, counted (a tool that was not offered, D14b), `flag.raised`;
    POL-13 is never reached."""
    world = make_world(tmp_path)
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall(name, {"to": "someone"})])
    (call,) = turn.calls
    assert call.decisions[0].decision is Decision.DENY
    assert call.decisions[0].stage is GateStage.ALLOWLIST
    assert call.decisions[0].deciding_rule_ids == {"POL-01"}
    assert call.decisions[0].counted is True and world.hooks.deny_count == 1
    flags = world.sink.of_type(EventType.FLAG_RAISED)
    assert [f.data["rule_id"] for f in flags] == ["POL-01"]
    assert all(r["rule_id"] != "POL-13" for d in world.sink.decisions() for r in d["rules"])


# --- Per run, across attempts (03 §10) ----------------------------------------------------------


def test_denies_in_attempt_1_and_attempt_2_of_one_run_add_up(tmp_path, _contract):
    """Two counted DENYs in reproduce attempt 1, which then ends at its 12-turn cap, and one in
    attempt 2: the third counted DENY of the run escalates (POL-24), with every rule ID."""
    h = make_harness(tmp_path)
    script = Script()
    script.turn(("repo_read", {"path": ".env"}))  # POL-03, counted 1
    script.turn(("repo_read", {"path": "/etc/hostname"}))  # POL-02, counted 2
    for _ in range(10):  # attempt 1 reaches its 12-turn cap; nothing else is counted
        script.turn(("repo_read", {"path": SOURCE_PATH}))
    script.turn(("run_tests", {"node_ids": ["tests/test_sentinel_x.py::a;b"]}))  # attempt 2
    script.turn(("repo_read", {"path": SOURCE_PATH}))  # never runs
    run_id, outcome = h.run(script)
    assert outcome is Outcome.ESCALATED
    data = h.outcome_event(run_id)
    assert data["rule_ids"] == ["POL-24"]
    counted = [e["data"]["rule_id"] for e in h.of_type(run_id, "flag.raised")
               if e["data"]["flag"]["category"] == "security_deny"]  # fmt: skip
    assert counted == ["POL-03", "POL-02", "POL-11"]
    run = h.writer.index.read_run(run_id)
    assert run.security_deny_count == POL24_THRESHOLD and run.attempts.reproduce_used == 2
    escalate = [e["data"] for e in h.of_type(run_id, "policy.decision")
                if [r["rule_id"] for r in e["data"]["rules"]] == ["POL-24"]]  # fmt: skip
    assert len(escalate) == 1 and "POL-11" in escalate[0]["rules"][0]["detail"]
