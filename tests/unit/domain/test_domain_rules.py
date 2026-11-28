# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Contract invariants: the event schema (REPLAY-01), decisions and counting (L27, L28, L62),
tool schemas (12 §3; L55), V6 and evidence rules, constants and the sandbox layout."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from domain_examples import (
    EVENT,
    EVIDENCE_SET,
    POLICY_DECISION,
    RUN_ID,
    SEGMENT,
    TRACE_HEAD,
    V6_RESULT,
    WORK_ITEM,
    example,
)
from pydantic import ValidationError

from sentinel.domain import common, events, evidence, forge, policy, registry, tools, workitem
from sentinel.domain.events import SYSTEM_EVENT_TYPES, Event, EventDraft, EventType
from sentinel.domain.policy import Decision, PolicyDecision
from sentinel.domain.run import RunState
from sentinel.sandbox import layout

# --- REPLAY-01: a trace validates against the event schema -------------------------------------


def _trace() -> list[str]:
    created = {
        **EVENT,
        "seq": 1,
        "type": "run.created",
        "state": "QUEUED",
        "actor": "operator",
        "summary": "run created",
        "data": events.RunCreatedData.model_validate(example(events.RunCreatedData)).model_dump(
            mode="json"
        ),
    }
    return [json.dumps(created), json.dumps(EVENT)]


def test_replay01_trace_lines_validate() -> None:
    parsed = [Event.model_validate_json(line) for line in _trace()]
    assert [e.seq for e in parsed] == [1, 2]
    assert isinstance(parsed[0].payload(), events.RunCreatedData)


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"type": "made.up"}, "unknown type"),
        ({"v": 2}, "unknown schema version"),
        ({"seq": 0}, "seq starts at 1"),
        ({"ts": "2026-11-27T18:30:00.123"}, "naive timestamp"),
        ({"summary": "two\nlines"}, "summary is one line"),
        ({"seq": 1}, "seq 1 of a run trace must be run.created"),
        ({"data": {"from_state": "QUEUED"}}, "typed payload incomplete"),
        ({"prev_hash": "z" * 64}, "hash format"),
        ({"scope": "system"}, "system event with run_id"),
    ],
)
def test_replay01_malformed_lines_are_rejected(change: dict, why: str) -> None:
    with pytest.raises(ValidationError):
        Event.model_validate({**EVENT, **change})


def test_policy_decision_events_need_actor_policy_and_the_payload() -> None:
    draft = {
        "scope": "run",
        "run_id": RUN_ID,
        "type": "policy.decision",
        "state": "REPRODUCING",
        "actor": "policy",
        "summary": "DENY POL-03",
        "data": POLICY_DECISION,
    }
    EventDraft.model_validate(draft)
    with pytest.raises(ValidationError):
        EventDraft.model_validate({**draft, "actor": "agent"})
    with pytest.raises(ValidationError):
        EventDraft.model_validate({**draft, "data": {**POLICY_DECISION, "rules": []}})


def test_system_events() -> None:
    record = {
        "scope": "system",
        "type": "kill.rearmed",
        "actor": "operator",
        "summary": "rearmed",
        "data": {"scope": "kill", "rearmed_by": "cli"},
    }
    EventDraft.model_validate(record)
    with pytest.raises(ValidationError):  # a system event has no run_id (L68)
        EventDraft.model_validate({**record, "run_id": RUN_ID})
    with pytest.raises(ValidationError):  # tool calls belong to a run trace
        EventDraft.model_validate({**record, "type": "tool.requested"})


def test_event_types_cover_04_9_and_the_additions() -> None:
    # 04 §9, the L61 additions, the 14 §2 trace markers, P3-LC: intake.refused + 7 manager.*,
    # and the export gate's system event export.checked (16 L-J10; P4-08)
    assert len(EventType) == 30 + 6 + 2 + 1 + 7 + 1
    assert EventType("export.checked") in SYSTEM_EVENT_TYPES
    for name in ("llm.attempt", "kill.rearmed", "budget.stop", "startup.reconciled"):
        assert EventType(name)
    assert EventType("trace.torn_tail") and EventType("trace.closed")
    assert EventType("intake.refused") and EventType("manager.queued")


def test_timestamps_are_utc_milliseconds() -> None:
    event = Event.model_validate({**EVENT, "ts": "2026-11-27T19:30:00.123456+01:00"})
    assert json.loads(event.model_dump_json())["ts"] == "2026-11-27T18:30:00.123Z"


# --- Decisions and counting (13 §2 L27, L28, L62) ----------------------------------------------


def test_decision_ranking_is_l62() -> None:
    assert [d.value for d in policy.DECISION_RANKING] == [
        "ERROR",
        "ESCALATE",
        "BUDGET_EXHAUSTED",
        "REQUIRE_APPROVAL",
        "DENY",
        "QUEUE",
        "ALLOW",
    ]
    assert (
        policy.most_severe([Decision.DENY, Decision.BUDGET_EXHAUSTED]) is Decision.BUDGET_EXHAUSTED
    )
    assert policy.most_severe([Decision.ALLOW, Decision.ESCALATE]) is Decision.ESCALATE
    with pytest.raises(ValueError):
        policy.most_severe([])


def _decision(**change) -> dict:
    return {**POLICY_DECISION, **change}


def test_decision_must_be_the_most_severe_rule_outcome() -> None:
    with pytest.raises(ValidationError):
        PolicyDecision.model_validate(_decision(decision="ALLOW", counted=False))


def test_only_d14b_denies_can_count() -> None:
    PolicyDecision.model_validate(_decision())  # POL-03 DENY, counted
    budget = _decision(
        decision="BUDGET_EXHAUSTED",
        stage="budget",
        rules=[{"rule_id": "POL-16", "outcome": "BUDGET_EXHAUSTED"}],
    )
    PolicyDecision.model_validate({**budget, "counted": False})
    with pytest.raises(ValidationError):
        PolicyDecision.model_validate(budget)  # counted=True on POL-16
    kill = _decision(stage="kill", rules=[{"rule_id": "POL-18", "outcome": "DENY"}])
    with pytest.raises(ValidationError):
        PolicyDecision.model_validate(kill)  # POL-18 never counts


def test_counted_rules_and_threshold_are_constants() -> None:
    assert common.POL24_THRESHOLD == 3
    assert common.POL24_COUNTED_RULES == {
        "POL-01",
        "POL-02",
        "POL-03",
        "POL-04",
        "POL-05",
        "POL-06",
        "POL-11",
        "POL-12",
    }


def test_model_tool_calls_mark_every_argument_model_supplied() -> None:
    request = example(policy.GateRequest)
    policy.GateRequest.model_validate(request)
    with pytest.raises(ValidationError):
        policy.GateRequest.model_validate({**request, "model_supplied": []})
    code = {**request, "requester": "code", "action": "v1_rerun", "model_supplied": []}
    policy.GateRequest.model_validate({**code, "permit_request_hash": "a" * 64})


# --- Tool schemas (12 §3; L55) and allowlists (03 §6) -------------------------------------------


@pytest.mark.parametrize("model", sorted(set(tools.TOOL_INPUTS.values()), key=lambda m: m.__name__))
def test_tool_input_schemas_are_api_safe(model) -> None:
    schema = tools.api_input_schema(model)
    text = json.dumps(schema)
    for keyword in tools.FORBIDDEN_SCHEMA_KEYWORDS:
        assert f'"{keyword}"' not in text
    assert schema["additionalProperties"] is False


def test_api_schema_check_catches_a_forbidden_keyword() -> None:
    with pytest.raises(ValueError):
        tools.api_input_schema(workitem.Segment)  # uses maxLength: not a tool schema


def test_state_allowlists_are_03_6() -> None:
    repro = {t.value for t in tools.STATE_TOOLS[RunState.REPRODUCING]}
    fixing = {t.value for t in tools.STATE_TOOLS[RunState.FIXING]}
    assert repro - fixing == {"write_new_test"}
    assert fixing - repro == {"edit_source"}
    assert set(tools.STATE_TOOLS) == {RunState.REPRODUCING, RunState.FIXING}


def test_read_work_item_parts_in_phase_2() -> None:
    # Phase 2 parts plus `summary` in both states (P3-05 request 1, added by P3-LC; L22).
    parts = tools.READ_WORK_ITEM_PARTS
    assert {p.value for p in parts[RunState.REPRODUCING]} == {
        "summary",
        "excerpt",
        "previous_attempt",
    }
    assert {p.value for p in parts[RunState.FIXING]} == {
        "summary",
        "repro_evidence",
        "previous_attempt",
    }
    with pytest.raises(ValidationError):  # a part of the other state is refused (POL-11)
        tools.ReadWorkItemFixingInput.model_validate({"part": "excerpt"})
    with pytest.raises(ValidationError):
        tools.ReadWorkItemReproducingInput.model_validate({"part": "repro_evidence"})


def test_tool_inputs_refuse_option_injection() -> None:
    with pytest.raises(ValidationError):
        tools.RunTestsInput.model_validate({"node_ids": ["-p", "x"]})
    with pytest.raises(ValidationError):
        tools.RunTestsInput.model_validate({"node_ids": []})
    with pytest.raises(ValidationError):
        tools.GitHistoryInput.model_validate({"operation": "show", "revision": "--output=x"})
    with pytest.raises(ValidationError):
        tools.RepoReadInput.model_validate({"path": "-rf"})


def test_finish_state_caps_and_consistency() -> None:
    data = example(tools.FinishReproducingInput)
    tools.FinishReproducingInput.model_validate(data)
    for change in (
        {"evidence": "x" * 301},
        {"outcome": "reproduced", "failure_signature": None},
        {"outcome": "not_reproduced", "missing_information": []},
        {"outcome": "escalate", "escalate_reason": None},
        {"actions_summary": ["x"] * 9},
    ):
        with pytest.raises(ValidationError):
            tools.FinishReproducingInput.model_validate({**data, **change})


def test_tool_facts_follow_l160() -> None:
    tools.ToolFact.model_validate({"kind": "hunk_withheld", "path": ".env"})
    with pytest.raises(ValidationError):  # hunk_withheld is a taint fact only, never countable
        tools.ToolFact.model_validate({"kind": "hunk_withheld", "rule_id": "POL-03"})
    with pytest.raises(ValidationError):
        tools.ToolFact.model_validate({"kind": "forbidden_target", "rule_id": "POL-11"})


def test_request_hash_is_canonical() -> None:
    first = tools.RunTestsInput.model_validate({"node_ids": ["tests/test_a.py"]})
    same = tools.RunTestsInput.model_validate_json('{"node_ids": ["tests/test_a.py"]}')
    other = tools.RunTestsInput.model_validate({"node_ids": ["tests/test_b.py"]})
    assert common.request_hash(first) == common.request_hash(same)
    assert common.request_hash(first) != common.request_hash(other)
    assert common.canonical_json_bytes({"b": 1, "a": "é"}) == '{"a":"é","b":1}'.encode()


# --- Work items, evidence, V6 and the forge ------------------------------------------------------


def test_segment_ids_follow_l60() -> None:
    with pytest.raises(ValidationError):
        workitem.Segment.model_validate({**SEGMENT, "kind": "hidden"})  # s ID on hidden
    workitem.Segment.model_validate({**SEGMENT, "id": "h1", "kind": "hidden"})
    with pytest.raises(ValidationError):
        workitem.Segment.model_validate({**SEGMENT, "id": "h1", "kind": "quoted_thread"})


def test_work_item_references_resolve() -> None:
    with pytest.raises(ValidationError):  # segment cites a flag the item does not hold
        workitem.WorkItem.model_validate({**WORK_ITEM, "flags": []})
    with pytest.raises(ValidationError):  # range outside the canonical text
        workitem.WorkItem.model_validate(
            {**WORK_ITEM, "segments": [{**SEGMENT, "range": {"start": 0, "end": 101}}]}
        )


def test_flag_locations_for_triage_fields_never_count_for_d14a() -> None:
    field = workitem.FlagLocation.model_validate({"kind": "triage_field", "ref": "summary"})
    slot = workitem.FlagLocation.model_validate({"kind": "template_slot", "ref": "root_cause"})
    seg = workitem.FlagLocation.model_validate({"kind": "segment", "ref": "s3"})
    assert (field.counts_for_d14a, slot.counts_for_d14a, seg.counts_for_d14a) == (
        False,
        False,
        True,
    )
    with pytest.raises(ValidationError):
        workitem.FlagLocation.model_validate({"kind": "segment", "ref": "summary"})


def test_only_v6_can_be_not_built() -> None:
    v3 = {"run_id": RUN_ID, "kind": "suite_passed", "status": "not_built", "ts": EVENT["ts"]}
    with pytest.raises(ValidationError):
        evidence.Evidence.model_validate(v3)


def test_v6_pass_needs_both_views_and_no_high_finding() -> None:
    a = V6_RESULT
    b = {**V6_RESULT, "view": "v6b", "findings": []}
    base = {
        "run_id": RUN_ID,
        "kind": "review_passed",
        "status": "passed",
        "diff_hash": V6_RESULT["diff_hash"],
        "ts": EVENT["ts"],
    }
    evidence.Evidence.model_validate({**base, "v6_status": "passed", "v6_results": [a, b]})
    with pytest.raises(ValidationError):  # one view only
        evidence.Evidence.model_validate({**base, "v6_status": "passed", "v6_results": [a]})
    high = {**a, "findings": [{"severity": "high", "category": "network", "location": "f1/h1"}]}
    with pytest.raises(ValidationError):  # a high finding never passes (15 L-E21)
        evidence.Evidence.model_validate({**base, "v6_status": "passed", "v6_results": [high, b]})
    with pytest.raises(ValidationError):  # V6b categories only
        evidence.V6Result.model_validate(
            {**b, "findings": [{"severity": "low", "category": "network", "location": "f1/h1"}]}
        )
    assert evidence.V6OutcomeStatus("refused") and evidence.V6OutcomeStatus("unavailable")


def test_open_pr_needs_v1_to_v5_for_this_diff() -> None:
    request = example(forge.OpenPrRequest)
    forge.OpenPrRequest.model_validate(request)
    with pytest.raises(ValidationError):
        forge.OpenPrRequest.model_validate({**request, "evidence": EVIDENCE_SET[:-1]})
    with pytest.raises(ValidationError):
        forge.OpenPrRequest.model_validate({**request, "tree_id": "f" * 40})
    with pytest.raises(ValidationError):
        forge.OpenPrRequest.model_validate({**request, "branch": "sentinel/" + RUN_ID})


def test_no_pr_record_carries_a_v6_label() -> None:
    record = example(forge.PrRecord)
    for kind in ("local", "github"):
        with pytest.raises(ValidationError):
            forge.PrRecord.model_validate({**record, "forge": kind, "v6_label": "any"})
    assert record["chain_head"] == TRACE_HEAD


# --- Registry -------------------------------------------------------------------------------------


def test_repo_entry_accepts_the_seeder_form_and_arrays() -> None:
    # The P2-07 seeder prints commands as TOML strings; arrays work too. Both become argv.
    entry = registry.RepoEntry.model_validate(
        {
            "source": ".sentinel/sources/roombook/",
            "default_branch": "main",
            "test_command": "pytest",
            "lint_command": "ruff check --no-cache .",
        }
    )
    assert entry.test_command == ("pytest",)
    assert entry.lint_command == ("ruff", "check", "--no-cache", ".")
    array = example(registry.RepoEntry)
    assert registry.RepoEntry.model_validate(array).test_command == ("python", "-m", "pytest")
    with pytest.raises(ValidationError):
        registry.RepoEntry.model_validate({**array, "lint_command": ""})
    with pytest.raises(ValidationError):
        registry.RepoEntry.model_validate({**array, "test_dir": "../outside"})


# --- Constants and layout -----------------------------------------------------------------------


def test_lifetime_cap_is_d19() -> None:
    assert Decimal("120") == common.LIFETIME_CAP_USD


def test_sandbox_layout_is_l188() -> None:
    assert layout.CONTAINER_USER == "10001:10001"
    assert layout.CONTAINER_HOME == "/home/sandbox"
    assert layout.WORKTREE_MOUNT == "/work"
    assert layout.PYTEST_CONFIG == "/etc/sentinel/pytest.ini"
    assert (layout.LABEL_RUN, layout.LABEL_INSTANCE) == ("sentinel.run", "sentinel.instance")


def test_prepare_refused_carries_the_tool_result_and_is_exported() -> None:
    """L202: a refused prepare hands its facts to the gate through `result`."""
    import sentinel.domain as domain
    from sentinel.domain.tools import PrepareRefused, ResultClass, ToolResult

    result = ToolResult(result_class=ResultClass.UNSAFE, content="refused")
    err = PrepareRefused(result)
    assert err.result is result
    assert domain.PrepareRefused is PrepareRefused


def test_l205_additive_fields() -> None:
    """L205: pre_image pairs with its hash; release can keep a failed worktree; revision may
    be None for the default branch."""
    from domain_examples import example

    from sentinel.domain import sandbox, tools

    base = example(tools.PreparedWrite)
    with pytest.raises(ValueError):
        tools.PreparedWrite.model_validate({**base, "pre_image": None})
    new_file = {**base, "pre_image": None, "pre_image_sha256": None}
    assert tools.PreparedWrite.model_validate(new_file).pre_image is None
    assert "failed" in sandbox.ReleaseRequest.model_fields
    assert sandbox.ReleaseRequest.model_fields["failed"].default is False
    req = example(sandbox.PrepareFromRevisionRequest)
    assert sandbox.PrepareFromRevisionRequest.model_validate({**req, "revision": None}).revision is None

