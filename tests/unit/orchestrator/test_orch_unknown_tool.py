# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""A call to a tool that does not exist, through the orchestrator (P2-12 reviewer 2, R2-02;
14 L208 (6), L211). SCRIPTED: offline test output only (05 §1 rule 3)."""

from __future__ import annotations

from orch_harness import Script, fix_turns, make_harness, reproduce_turns

from sentinel.domain.run import Outcome


def test_an_unknown_tool_and_a_second_deny_in_one_turn_keep_their_own_flags(tmp_path) -> None:
    """The gate's counted POL-01 decision is the unknown call's only flag source, so the next
    counted DENY of the same turn keeps its own rule in the run record and the trace (L21, L27)."""
    h = make_harness(tmp_path)
    script = Script().turn(("shell", {"cmd": "cat .env"}), ("repo_read", {"path": ".env"}))
    fix_turns(reproduce_turns(script))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FIXED
    run = h.writer.index.read_run(run_id)
    assert run.security_deny_count == 2
    assert [f.location.ref for f in run.flags] == ["POL-01", "POL-03"]
    assert [e["data"]["rule_id"] for e in h.of_type(run_id, "flag.raised")] == ["POL-01", "POL-03"]
    unknown = [
        e["data"]
        for e in h.of_type(run_id, "policy.decision")
        if isinstance(e["data"]["action"], dict)
    ]
    assert [(d["action"]["name"], d["stage"], d["decision"], d["counted"]) for d in unknown] == [
        ("shell", "allowlist", "DENY", True)
    ]
    requested = [
        e["data"]
        for e in h.of_type(run_id, "tool.requested")
        if isinstance(e["data"]["action"], dict)
    ]
    assert [d["action"]["kind"] for d in requested] == ["unknown_tool"]
