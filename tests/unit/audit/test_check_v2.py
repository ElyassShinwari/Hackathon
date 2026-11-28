# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`trace check` v2 (P4-04r MEDIUM-2 and 3): gate-shaped traces, kill explanations, transitions,
evidence before a PR, nested blob references, torn-line offsets. The call checks run on
duck-typed events: a policy.decision payload is the policy engine's, not this module's."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from test_check import fails, run_check

from sentinel.audit import check as check_module
from sentinel.audit.blobs import write_blob
from sentinel.domain.common import new_ulid
from sentinel.domain.events import EventType as T
from sentinel.storage.layout import StorageLayout
from sink_support import heartbeat, make_writer, new_key, run_created, run_trace_path


def ev(seq: int, kind: T, **data: Any) -> Any:
    return SimpleNamespace(type=kind, seq=seq, data=data, run_id="R")


def messages(findings: list, level: str = "FAIL") -> list[str]:
    return [f.message for f in findings if f.level == level]


def test_allowed_call_needs_a_result_but_a_deny_does_not() -> None:
    allow = [ev(1, T.TOOL_REQUESTED), ev(2, T.POLICY_DECISION, decision="ALLOW")]
    assert any("no result" in m for m in messages(check_module._calls(allow, None)))
    for decision in ("DENY", "ESCALATE", "QUEUE", "ERROR"):  # ESCALATE: a POL-24 escalation
        denied = [ev(1, T.TOOL_REQUESTED), ev(2, T.POLICY_DECISION, decision=decision)]
        assert check_module._calls(denied, None) == []


def test_missing_decision_is_a_fail() -> None:
    findings = check_module._calls([ev(1, T.TOOL_REQUESTED), ev(2, T.TOOL_FINISHED)], None)
    assert any("no policy.decision" in m for m in messages(findings))


def test_a_killed_run_explains_open_calls_as_info() -> None:
    open_calls = [
        ev(1, T.TOOL_REQUESTED),
        ev(2, T.POLICY_DECISION, decision="ALLOW"),
        ev(3, T.LLM_REQUEST),
    ]
    findings = check_module._calls(open_calls, "the run's own CANCELLED outcome")
    assert messages(findings) == [] and len(messages(findings, "INFO")) == 2
    nowhere = StorageLayout(Path("/nonexistent"))
    cancelled = [ev(1, T.RUN_OUTCOME, outcome="CANCELLED")]
    assert check_module._explained(cancelled, nowhere) is not None
    assert check_module._explained([ev(1, T.RUN_OUTCOME, outcome="FIXED")], nowhere) is None


def test_a_kill_report_naming_the_run_explains(tmp_path: Path) -> None:
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "kill-1.txt").write_text("fates\n  R [cancelled]\n", encoding="utf-8")
    assert check_module._explained([ev(1, T.HEARTBEAT)], StorageLayout(tmp_path)) is not None


def test_a_model_call_with_both_blobs_has_no_warning(tmp_path: Path) -> None:
    layout = StorageLayout(tmp_path)
    a, b = write_blob(layout, b"in"), write_blob(layout, b"out")
    events = [ev(1, T.LLM_REQUEST, input_blob=a), ev(2, T.LLM_RESPONSE, output_blob=b)]
    assert check_module._blobs(events, layout) == []
    nested = [ev(3, T.EVIDENCE_RECORDED, evidence={"output_ref": "c" * 64})]
    assert any("output_ref" in m for m in messages(check_module._blobs(nested, layout)))
    bad = [ev(4, T.LLM_REQUEST, input_blob="../x")]
    assert any("64 lowercase hex" in m for m in messages(check_module._blobs(bad, layout)))


def transition(seq: int, a: str, b: str) -> Any:
    return ev(seq, T.STATE_TRANSITION, from_state=a, to_state=b)


def test_illegal_and_discontinuous_transitions_fail() -> None:
    good = [transition(1, "QUEUED", "TRIAGING"), transition(2, "TRIAGING", "REPRODUCING")]
    assert check_module._transitions(good) == []
    loop = [
        *good,
        transition(3, "REPRODUCING", "FIXING"),
        transition(4, "FIXING", "VERIFYING"),
        transition(5, "VERIFYING", "FIXING"),
    ]
    assert check_module._transitions(loop) == []
    skipped = check_module._transitions([transition(1, "QUEUED", "PROPOSING")])
    assert any("illegal" in m for m in messages(skipped))
    broken = check_module._transitions(
        [transition(1, "QUEUED", "TRIAGING"), transition(2, "FIXING", "VERIFYING")]
    )
    assert any("last one ended" in m for m in messages(broken))
    after_end = check_module._transitions([transition(1, "ENDED", "QUEUED")])
    assert any("illegal" in m for m in messages(after_end))


def evidence(seq: int, kind: str, status: str = "passed") -> Any:
    return ev(seq, T.EVIDENCE_RECORDED, evidence={"kind": kind, "status": status})


def open_pr(seq: int) -> Any:
    return ev(seq, T.LEDGER_INTENT, entry={"action": "open_pr", "status": "INTENT"})


def test_evidence_must_precede_a_pr() -> None:
    kinds = list(check_module._REQUIRED_EVIDENCE)
    full = [evidence(i + 1, k) for i, k in enumerate(kinds)] + [open_pr(10)]
    assert check_module._evidence_before_pr(full) == []
    missing_v6 = [evidence(i + 1, k) for i, k in enumerate(kinds[:-1])] + [open_pr(10)]
    assert any("review_passed" in m for m in messages(check_module._evidence_before_pr(missing_v6)))
    failed = [evidence(1, "repro_failed", "failed"), open_pr(2)]
    assert any("repro_failed" in m for m in messages(check_module._evidence_before_pr(failed)))
    assert check_module._evidence_before_pr([evidence(1, "lint_passed")]) == []  # no PR yet


def test_torn_line_named_by_a_marker_gets_its_byte_offset(tmp_path: Path) -> None:
    data = tmp_path / "data"
    key = new_key()
    run_id = new_ulid()
    assert make_writer(data, key).write(run_created(run_id)).status.value == "persisted"
    path = run_trace_path(data, run_id)
    size = path.stat().st_size
    path.write_bytes(path.read_bytes() + b'{"seq": 9, "ty')
    writer = make_writer(data, key)
    assert writer.write(heartbeat(run_id)).status.value == "persisted"
    found = fails(run_check(data, run_id))
    assert any(f"byte offset {size}" in m and "torn line" in m for m in found)
    assert any("trace.torn_tail marker" in m for m in found)


def test_a_kill_explains_only_the_calls_still_pending_at_the_end() -> None:
    """P4-04r R-LOW-1: a result missing in the middle of a CANCELLED run stays a FAIL."""
    events = [
        ev(1, T.TOOL_REQUESTED),
        ev(2, T.POLICY_DECISION, decision="ALLOW"),
        ev(3, T.TOOL_REQUESTED),  # the first call never got its result: not explained
        ev(4, T.POLICY_DECISION, decision="ALLOW"),
    ]
    findings = check_module._calls(events, "the run's own CANCELLED outcome")
    assert [f.seq for f in findings if f.level == "FAIL"] == [1]
    assert [f.seq for f in findings if f.level == "INFO"] == [3]


def test_a_run_starts_its_transitions_at_queued() -> None:
    created = ev(1, T.RUN_CREATED)
    late = [created, transition(2, "TRIAGING", "REPRODUCING")]
    assert any("starts at TRIAGING" in m for m in messages(check_module._transitions(late)))
    right = [created, transition(2, "QUEUED", "TRIAGING")]
    assert messages(check_module._transitions(right)) == []
