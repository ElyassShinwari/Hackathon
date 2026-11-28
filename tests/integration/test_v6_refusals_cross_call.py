# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-06a acceptance (d), the L-E25 cross-call case: refusals in different calls never add up
(13 §2 L41; 14 L180; 15 L-E25). Scripted model, offline: SCRIPTED test output only (05 §1
rule 3), never a reported result.

L-F39 (3): whichever of P3-05 and P3-06a merges second makes the triage half pass. P3-05 is
merged, so both halves run: a triage refusal and a reproducer refusal, each with a V6a `cyber`
refusal, each followed by a successful fallback.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit" / "orchestrator"))

from orch_harness import (  # noqa: E402
    Script,
    fix_turns,
    make_harness,
    reproduce_turns,
    triage_turn,
    v6_answer,
)

from sentinel.domain.run import Outcome  # noqa: E402
from sentinel.llm.scripted import ScriptedTurn  # noqa: E402


def _cyber_refusal() -> ScriptedTurn:
    return ScriptedTurn(stop_reason="refusal", refusal_category="cyber")


def test_a_reproducer_refusal_and_a_v6a_cyber_refusal_each_with_a_fallback_end_fixed(tmp_path):
    h = make_harness(tmp_path)
    script = Script()
    script.raw(_cyber_refusal())  # the reproducer's first call: refused, its fallback answers
    fix_turns(reproduce_turns(script))
    script.raw(_cyber_refusal())  # V6a: refused, its fallback answers
    script.raw(v6_answer())
    script.raw(v6_answer())  # V6b
    run_id, outcome = h.run(script, v6_pass=False)
    assert outcome is Outcome.FIXED  # two refusals in two calls: never added up (L41)
    refusals = [(e["data"]["role"], e["data"]["refusal_category"])
                for e in h.of_type(run_id, "llm.response")
                if e["data"]["stop_reason"] == "refusal"]
    assert refusals == [("reproducer", "cyber"), ("v6a", "cyber")]
    (v6,) = [e for e in h.evidence(run_id) if e["kind"] == "review_passed"]
    assert (v6["status"], v6["v6_status"]) == ("passed", "passed")


def test_a_triage_refusal_and_a_v6a_cyber_refusal_each_with_a_fallback_end_fixed(tmp_path):
    h = make_harness(tmp_path)
    script = fix_turns(reproduce_turns(Script()))
    script.raw(_cyber_refusal())  # V6a: refused, its fallback answers
    script.raw(v6_answer())
    script.raw(v6_answer())  # V6b
    run_id, outcome = h.run(script, triage=[_cyber_refusal(), triage_turn()], v6_pass=False)
    assert outcome is Outcome.FIXED  # two refusals in two calls: never added up (L41)
    refusals = [(e["data"]["role"], e["data"]["refusal_category"])
                for e in h.of_type(run_id, "llm.response")
                if e["data"]["stop_reason"] == "refusal"]
    assert refusals == [("triage", "cyber"), ("v6a", "cyber")]
    # The V6 refusal is in the run's outcome event (P3-06ar M6).
    assert "V6 refusals: v6a:" in h.of_type(run_id, "run.outcome")[0]["summary"]
