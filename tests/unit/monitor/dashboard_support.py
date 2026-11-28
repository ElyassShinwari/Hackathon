# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""One run with an event for every 04 section 8 item, hostile text in each free-text field the
contract allows (P4-03 M4). Written through the real P2-03 writer."""

from __future__ import annotations

from monitor_testkit import Env, _draft, make_run, policy_decision, run_created, transition

from sentinel.domain.common import Actor, new_ulid
from sentinel.domain.events import EventType
from sentinel.domain.run import Outcome, RunState

HOSTILE = '<img src=x onerror="window.__pwned=1">'
HOSTILE_SCRIPT = "<script>window.__pwned=1</script>"
HOSTILE_JS = "javascript:window.__pwned=1"
HOSTILE_SVG = '<svg onload="window.__pwned=1"></svg>'
HOSTILE_BIDI = "evil‮gpj.exe​ harmless.txt"

S = RunState.REPRODUCING
NOW = "2026-11-28T00:00:00Z"


def _entry(run_id: str, status: str) -> dict:
    return {
        "entry": {
            "run_id": run_id,
            "action": "open_pr",
            "target": HOSTILE_JS,
            "idempotency_key": "k1",
            "status": status,
            "created_at": NOW,
            "updated_at": NOW,
        }
    }


def write_full_run(env: Env, *, scripted: bool = False) -> str:
    run_id = new_ulid()
    env.writer.index.save_run(make_run(run_id, scripted=scripted))
    decision = policy_decision(run_id)
    decision = decision.model_copy(
        update={"data": {**decision.data, "short_reason": HOSTILE, "full_reason": HOSTILE_SCRIPT}}
    )
    drafts = [
        run_created(run_id, scripted=scripted),
        transition(run_id),
        _draft(
            run_id,
            EventType.LLM_REQUEST,
            S,
            Actor.AGENT,
            "request",
            {
                "role": "fixer",
                "model": "m",
                "attempt": 1,
                "prompt_id": "p",
                "prompt_sha256": "a" * 64,
                "reservation_usd": "0.05",
                "provenance": "live",
            },
        ),
        _draft(
            run_id,
            EventType.LLM_ATTEMPT,
            S,
            Actor.AGENT,
            "attempt",
            {
                "role": "fixer",
                "model": "m",
                "attempt": 1,
                "fallback": False,
                "outcome": "error",
                "error_class": "transient",
                "usd": "0.01",
                "settled_at_reservation": True,
                "provenance": "live",
            },
        ),
        _draft(
            run_id,
            EventType.RETRY_SCHEDULED,
            S,
            Actor.SYSTEM,
            "retry",
            {
                "role": "fixer",
                "model": "m",
                "attempt": 1,
                "error_class": "transient",
                "delay_seconds": 1.5,
            },
        ),
        _draft(
            run_id,
            EventType.TOOL_REQUESTED,
            S,
            Actor.AGENT,
            HOSTILE_SVG,
            {"requester": "model", "action": "repo_read", "arguments": {"path": HOSTILE_SCRIPT}},
        ),
        decision,
        _draft(
            run_id,
            EventType.TOOL_STARTED,
            S,
            Actor.SYSTEM,
            "started",
            {"action": "repo_read"},
        ),
        _draft(
            run_id,
            EventType.TOOL_FINISHED,
            S,
            Actor.SYSTEM,
            "finished",
            {"action": "repo_read", "result_class": "ok", "summary": HOSTILE_SVG, "duration_ms": 5},
        ),
        _draft(
            run_id,
            EventType.TOOL_FAILED,
            S,
            Actor.SYSTEM,
            "failed",
            {"action": "repo_read", "result_class": "error", "summary": HOSTILE, "duration_ms": 7},
        ),
        _draft(
            run_id,
            EventType.FLAG_RAISED,
            S,
            Actor.POLICY,
            "flag",
            {
                "flag": {
                    "id": "F1",
                    "category": "hidden_content",
                    "location": {"kind": "rule", "ref": "POL-03"},
                    "source": "security_deny",
                },
                "rule_id": "POL-03",
            },
        ),
        _draft(
            run_id,
            EventType.TAINT_SET,
            S,
            Actor.POLICY,
            "taint",
            {"fact": "registered_secret", "action": "repo_read", "path": HOSTILE_BIDI},
        ),
        _draft(
            run_id,
            EventType.BUDGET_EXCEEDED,
            S,
            Actor.SYSTEM,
            "exceeded",
            {"refusal": "run_usd", "requested_usd": "0.5", "detail": HOSTILE_JS},
        ),
        _draft(run_id, EventType.LEDGER_INTENT, S, Actor.SYSTEM, "i", _entry(run_id, "INTENT")),
        _draft(
            run_id, EventType.LEDGER_COMMITTED, S, Actor.SYSTEM, "c", _entry(run_id, "COMMITTED")
        ),
        _draft(run_id, EventType.LEDGER_FAILED, S, Actor.SYSTEM, "f", _entry(run_id, "FAILED")),
        _draft(run_id, EventType.LEDGER_IN_DOUBT, S, Actor.SYSTEM, "d", _entry(run_id, "IN_DOUBT")),
        _draft(
            run_id,
            EventType.LEDGER_COMPENSATED,
            S,
            Actor.SYSTEM,
            "p",
            _entry(run_id, "COMPENSATED"),
        ),
        _draft(
            run_id,
            EventType.KILL_REQUESTED,
            S,
            Actor.OPERATOR,
            "kill",
            {
                "channel": "dashboard",
                "scope": "run",
                "run_id": run_id,
                "actor": "operator",
                "reason": HOSTILE,
                "requested_at": NOW,
            },
        ),
        _draft(
            run_id,
            EventType.KILL_ACKNOWLEDGED,
            S,
            Actor.SYSTEM,
            "ack",
            {"record_persisted": True, "latency_ms": 12},
        ),
        _draft(
            run_id,
            EventType.KILL_COMPLETED,
            S,
            Actor.SYSTEM,
            "done",
            {
                "backend": "docker",
                "steps": [{"step": "gate_closed", "at_ms": 3, "ok": True, "detail": HOSTILE_SVG}],
                "measured_how": HOSTILE_JS,
            },
        ),
        _draft(
            run_id,
            EventType.BUDGET_UPDATE,
            S,
            Actor.SYSTEM,
            "settled",
            {
                "reservation_id": "ab" * 16,
                "settled_usd": "0.01",
                "run_settled_usd": "0.02",
                "day_settled_usd": "0.02",
            },
        ),
        _draft(
            run_id,
            EventType.RUN_OUTCOME,
            RunState.ENDED,
            Actor.SYSTEM,
            "outcome",
            {"outcome": Outcome.FAILED.value},
        ),
    ]
    for d in drafts:
        result = env.writer.write(d)
        assert result.status.value == "persisted", (d.type, result)
    assert env.writer.close_run(run_id, Outcome.FAILED).status.value == "persisted"
    return run_id
