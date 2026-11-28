# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-INT item 3 (15 L-E7, L-E10; P3-12): the VERIFYING -> PROPOSING transition guard calls the
one D14 function on the run table's facts, and the triage router's R4 calls the same POL-14
function. SCRIPTED: offline test output only (05 §1 rule 3)."""

from __future__ import annotations

import pytest
from orch_harness import (
    Script,
    contract_read_at_tree_in_reproducing,
    fix_turns,
    make_harness,
    reproduce_turns,
)

from sentinel.domain.run import Outcome


@pytest.fixture(autouse=True)
def _contract(monkeypatch: pytest.MonkeyPatch) -> None:
    contract_read_at_tree_in_reproducing(monkeypatch)


def test_the_router_and_the_gate_share_the_one_pol14_function():
    from sentinel.orchestrator import triage_route
    from sentinel.policy import d14_gate

    assert triage_route.overlap_holds is d14_gate.overlap_holds


def test_the_guard_fails_closed_without_a_recorded_claim(tmp_path):
    """No claim recorded at TRIAGING (the record is lost): the guard cannot evaluate D14 (a)
    and ends the run ERROR at POL-14 before PROPOSING (fail closed, never ALLOW)."""
    h = make_harness(tmp_path)
    h.table.set_claim_segments = lambda run_id, claim: None  # type: ignore[method-assign]
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.ERROR
    assert h.outcome_event(run_id)["rule_ids"] == ["POL-14"]
    transitions = [(e["data"]["from_state"], e["data"]["to_state"])
                   for e in h.of_type(run_id, "state.transition")]
    assert ("VERIFYING", "PROPOSING") not in transitions
    assert h.forge.calls == []


def test_the_guard_passes_a_clean_run(tmp_path):
    h = make_harness(tmp_path)
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED
    assert h.forge.calls == ["commit", "push_branch", "open_pr"]
