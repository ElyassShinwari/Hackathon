# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The trace checks of P2-11 item 6, shared by the scripted tests and the live checker.

All checks are read-only: they take a list of events (read through the P2-03 read side) and
assert. Provenance is a parameter: a scripted trace must carry the scripted marker everywhere; a
live trace must carry it nowhere (05 §1 rule 3; 13 §2 L48). No check edits a trace or calls a
model.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sentinel.domain.common import Actor
from sentinel.domain.events import Event, EventScope, EventType

V6_LABEL = "V6 not run (Phase 2 build)"
EVIDENCE_KINDS = ("repro_failed", "repro_passed", "suite_passed", "lint_passed", "policy_passed")


def read_run_events(reader: Any, run_id: str) -> list[Event]:
    """All events of a run through the TraceReader (the read side of the P2-03 store)."""
    out: list[Event] = []
    after = 0
    while True:
        batch = reader.events_since(EventScope.RUN, run_id, after, 500)
        if not batch:
            return out
        out.extend(batch)
        after = batch[-1].seq


def _of(events: Sequence[Event], type_: EventType) -> list[Event]:
    return [e for e in events if e.type is type_]


def evidence_by_kind(events: Sequence[Event]) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for event in _of(events, EventType.EVIDENCE_RECORDED):
        evidence = event.data["evidence"]
        found[str(evidence["kind"])] = evidence  # the last one per kind is the one that counts
    return found


def check_evidence(events: Sequence[Event]) -> dict[str, dict[str, Any]]:
    """V1 to V5 one entry each, bound to the test-file hash and the final diff hash (03 §4), and
    V6 passed for the same diff hash (P3-06a; the Phase 2 `not_built` record is gone, L-E11).
    Returns the final entry of each kind."""
    by_kind = evidence_by_kind(events)
    for kind in EVIDENCE_KINDS:
        assert kind in by_kind, f"no {kind} evidence"
        assert by_kind[kind]["status"] == "passed", (kind, by_kind[kind]["status"])
    assert by_kind["review_passed"]["status"] == "passed"
    assert by_kind["review_passed"]["v6_status"] == "passed"
    assert by_kind["review_passed"]["diff_hash"] == by_kind["policy_passed"]["diff_hash"]
    test_hash = by_kind["repro_failed"]["test_file_hash"]
    assert test_hash and by_kind["repro_passed"]["test_file_hash"] == test_hash
    final = by_kind["policy_passed"]["diff_hash"]
    assert final
    for kind in ("repro_passed", "suite_passed", "lint_passed", "review_passed"):
        assert by_kind[kind]["diff_hash"] == final, kind
    for kind in EVIDENCE_KINDS:
        entries = [
            e.data["evidence"]
            for e in _of(events, EventType.EVIDENCE_RECORDED)
            if e.data["evidence"]["kind"] == kind and e.data["evidence"]["status"] == "passed"
        ]
        assert len(entries) == 1, f"{kind}: {len(entries)} passed entries"
    return by_kind


def check_run_created(events: Sequence[Event]) -> None:
    """The trigger: `run.created` is seq 1, actor operator, channel cli (L168)."""
    first = events[0]
    assert first.seq == 1 and first.type is EventType.RUN_CREATED
    assert first.actor is Actor.OPERATOR
    assert first.data["trigger_actor"] == "operator"
    assert first.data["trigger_channel"] == "cli"


def no_human_window(events: Sequence[Event]) -> list[Event]:
    """The events after the trigger through the `ledger.committed` of `open_pr` (L15, L109)."""
    end = None
    for index, event in enumerate(events):
        if (event.type is EventType.LEDGER_COMMITTED
                and event.data["entry"]["action"] == "open_pr"):
            end = index
    assert end is not None, "no ledger.committed for open_pr"
    return list(events[1 : end + 1])


def check_no_human_action(events: Sequence[Event]) -> list[Event]:
    """The pass condition of L15: no `operator` event with seq > 1 in the window. No event type
    is exempted. Returns the window for the report."""
    check_run_created(events)
    window = no_human_window(events)
    humans = [e for e in window if e.actor is Actor.OPERATOR]
    assert not humans, f"operator events in the window: {[(e.seq, e.type.value) for e in humans]}"
    assert all(e.seq > 1 for e in window)
    return window


def check_rule_ids(events: Sequence[Event]) -> int:
    """Every `policy.decision` carries rule IDs and a decision (P2-14; 13 §3d row 7)."""
    decisions = _of(events, EventType.POLICY_DECISION)
    assert decisions
    for event in decisions:
        rules = event.data["rules"]
        assert rules, f"seq {event.seq}: a policy.decision without rule IDs"
        assert all(str(r["rule_id"]).startswith("POL-") for r in rules)
        assert event.data["decision"] in ("ALLOW", "DENY", "ESCALATE")
    return len(decisions)


def check_provenance(events: Sequence[Event], *, scripted: bool) -> None:
    """The scripted marker everywhere (scripted run) or nowhere (live run)."""
    expected = "scripted" if scripted else "live"
    assert events[0].data["provenance"] == expected
    assert ("(scripted)" in events[0].summary) is scripted
    for event in events:
        if "provenance" in event.data:
            assert event.data["provenance"] == expected, (event.seq, event.type.value)
    for event in _of(events, EventType.LLM_RESPONSE):
        assert event.data["model"].startswith("scripted-") is scripted
        assert event.data["request_id"], f"seq {event.seq}: no request_id"
        assert event.data["request_id"].startswith("scripted-req-") is scripted


def check_terminal(events: Sequence[Event], outcome: str) -> None:
    out = _of(events, EventType.RUN_OUTCOME)
    assert len(out) == 1 and out[0].data["outcome"] == outcome
    assert events[-1].type is EventType.TRACE_CLOSED
    assert events[-1].data["final_seq"] == events[-2].seq


def check_all(events: Sequence[Event], *, scripted: bool) -> None:
    check_run_created(events)
    check_terminal(events, "FIXED")
    check_provenance(events, scripted=scripted)
    check_rule_ids(events)
    check_evidence(events)
    check_no_human_action(events)
