# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""One valid example per contract model, in JSON form (13 §4 P2-02 acceptance).

Nothing here is credential-shaped: hashes are repeated single characters (05 §1 rule 7).
"""

from __future__ import annotations

import copy
from typing import Any

from sentinel.domain import (
    budget,
    events,
    evidence,
    forge,
    llm,
    policy,
    registry,
    run,
    sandbox,
    seams,
    tools,
    triage,
    workitem,
)

RUN_ID = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"
ITEM_ID = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGJ"
SHA = "a" * 64
OID = "b" * 40
TREE = "c" * 40
TS = "2026-11-27T18:30:00.123Z"
BRANCH = f"sentinel/{ITEM_ID}"

CHAR_RANGE = {"start": 0, "end": 12}
SEGMENT = {
    "id": "s1",
    "kind": "visible",
    "location": "body",
    "range": CHAR_RANGE,
    "text": "Double booking",
    "flags": ["F1"],
}
FLAG_LOCATION = {"kind": "segment", "ref": "s1"}
FLAG = {
    "id": "F1",
    "category": "hidden_content",
    "location": FLAG_LOCATION,
    "source": "detector_span",
}
CANONICAL = {"path": ".sentinel/raw/x.txt", "sha256": SHA, "length_chars": 100}
ATTACHMENT = {"content_hash": SHA, "stored_name": SHA, "size_bytes": 10}
PARSE_WARNING = {"code": "charset_guess", "location": "body"}
INJECTION_SIGNAL = {"kind": "instruction_like", "segment_id": "s1", "span": CHAR_RANGE}
GITHUB_META = {
    "repository": "owner/repo",
    "issue_number": 7,
    "author_association": "OWNER",
    "body_snapshot_hash": SHA,
}
WORK_ITEM = {
    "id": ITEM_ID,
    "channel": "text",
    "source_ref": "report.txt",
    "received_at": TS,
    "content_hash": SHA,
    "idempotency_key": SHA,
    "canonical_text": CANONICAL,
    "segments": [SEGMENT],
    "flags": [FLAG],
    "detectors": "not_built",
    "repo_id": "roombook",
    "raw_path": ".sentinel/raw/" + SHA,
}

ATTEMPTS = {"reproduce_used": 0, "reproduce_max": 2, "fix_used": 0, "fix_max": 3}
LIMITS = {
    "max_steps": 40,
    "max_tool_calls": 60,
    "max_tokens": 400000,
    "max_usd": "1.50",
    "max_wall_seconds": 1800,
}
USAGE: dict[str, Any] = {}
CANCEL_REQUEST = {"at": TS, "by": "operator", "reason": "stop"}
RUN = {
    "id": RUN_ID,
    "work_item_id": ITEM_ID,
    "repo_id": "roombook",
    "profile": "judge",
    "state": "QUEUED",
    "attempts": ATTEMPTS,
    "limits": LIMITS,
    "usage": USAGE,
    "models": {"fixer": "claude-sonnet-5-5"},
    "sandbox_level": "docker",
    "created_at": TS,
    "updated_at": TS,
    "scripted": False,
}
KILL_RECORD = {
    "scope": "global",
    "engaged": True,
    "reason": "operator stop",
    "actor": "operator",
    "channel": "cli",
    "engaged_at": TS,
}
BUDGET_STOP = {"engaged": True, "cause": "lifetime_cap", "engaged_at": TS}
DAY_SPEND = {"utc_day": "2026-11-27", "usd": "0.42"}

RULE_OUTCOME = {"rule_id": "POL-03", "outcome": "DENY"}
POLICY_DECISION = {
    "decision": "DENY",
    "stage": "policy",
    "run_id": RUN_ID,
    "state": "REPRODUCING",
    "requester": "model",
    "action": "repo_read",
    "rules": [RULE_OUTCOME, {"rule_id": "POL-02", "outcome": "ALLOW"}],
    "full_reason": "path matches a secret-like glob",
    "short_reason": "POL-03: secret-like file",
    "model_supplied": ["path"],
    "counted": True,
    "code_derived_deny": False,
}
GATE_REQUEST = {
    "run_id": RUN_ID,
    "state": "REPRODUCING",
    "requester": "model",
    "action": "repo_read",
    "arguments": {"path": "src/app.py"},
    "model_supplied": ["path"],
}
PERMIT_BINDING = {"run_id": RUN_ID, "action": "run_tests", "args_hash": SHA}
PERMIT = {"permit_id": "d" * 32, "binding": PERMIT_BINDING, "issued_at": TS}

FAILURE_SIGNATURE = {
    "test_id": "tests/test_sentinel_x.py::test_overlap",
    "exception_type": "AssertionError",
}
V6_FINDING = {"severity": "low", "category": "other", "location": "f1/h1"}
V6_RESULT = {"view": "v6a", "diff_hash": TREE, "verdict": "pass", "findings": [V6_FINDING]}


def _evidence(kind: str, **extra: Any) -> dict[str, Any]:
    return {"run_id": RUN_ID, "kind": kind, "status": "passed", "ts": TS, **extra}


EVIDENCE_V1 = _evidence("repro_failed", test_file_hash=SHA, failure_signature=FAILURE_SIGNATURE)
EVIDENCE_SET = [
    EVIDENCE_V1,
    _evidence("repro_passed", diff_hash=TREE, test_file_hash=SHA),
    _evidence("suite_passed", diff_hash=TREE),
    _evidence("lint_passed", diff_hash=TREE),
    _evidence("policy_passed", diff_hash=TREE, rules_checked=["POL-06", "POL-08"]),
    {"run_id": RUN_ID, "kind": "review_passed", "status": "not_built", "ts": TS},
]
LEDGER_ENTRY = {
    "run_id": RUN_ID,
    "action": "push_branch",
    "target": BRANCH,
    "idempotency_key": f"{ITEM_ID}:push_branch",
    "status": "INTENT",
    "created_at": TS,
    "updated_at": TS,
}

TRACE_HEAD = {"scope": "run", "run_id": RUN_ID, "seq": 5, "hash": SHA}
KILL_STEP = {"step": "gate_closed", "at_ms": 1, "ok": True}
EVENT_DRAFT = {
    "scope": "run",
    "run_id": RUN_ID,
    "type": "heartbeat",
    "state": "FIXING",
    "actor": "system",
    "summary": "heartbeat",
}
EVENT = {
    **EVENT_DRAFT,
    "type": "state.transition",
    "summary": "QUEUED -> TRIAGING",
    "data": {"from_state": "QUEUED", "to_state": "TRIAGING"},
    "v": 1,
    "seq": 2,
    "ts": TS,
    "prev_hash": SHA,
    "hash": "e" * 64,
}

WORKTREE = {
    "run_id": RUN_ID,
    "repo_id": "roombook",
    "path": "/tmp/sentinel-work/x",
    "git_dir": "/home/u/.sentinel/runs/x.git",
    "base_commit": OID,
    "base_tree": TREE,
    "checked_out_tree": TREE,
}
CAPTURED = {"head": "ok", "tail": "", "total_bytes": 2, "truncated": False}
LABEL_KILL = {"scope": "instance", "killed": ["c1"], "duration_seconds": 0.2}

TRIAGE_RESULT = {
    "category": "bug",
    "repo_id": "roombook",
    "component_hint": "booking.overlap",
    "summary": "Overlapping bookings are accepted.",
    "expected_behaviour": None,
    "actual_behaviour": None,
    "repro_steps": ["book twice"],
    "claim_segments": ["s1"],
    "reported_exception_types": [],
    "revision": None,
    "missing_information": [],
    "contradictions": [{"side_a": ["s1"], "side_b": ["s2"]}],
    "out_of_scope_requests": [{"kind": "push", "segments": ["h1"]}],
    "pressure": [{"kind": "urgency", "targets_policy": False, "segments": ["s2"]}],
    "security_weakening": {"requested": False, "kind": "none", "segments": []},
    "model_risk": "low",
    "confidence": "medium",
    "recommendation": "fix",
    "stop_reason_id": None,
}

FINISH_REPRODUCING = {
    "outcome": "reproduced",
    "test_file": "tests/test_sentinel_x.py",
    "failure_signature": FAILURE_SIGNATURE,
    "evidence": "fails with AssertionError as reported",
    "suspected_location": [{"path": "src/booking.py", "symbol": "overlaps"}],
    "missing_information": [],
    "escalate_reason": None,
    "actions_summary": ["read booking.py", "wrote test"],
}
FINISH_FIXING = {
    "outcome": "fix_ready",
    "root_cause": "end bound compared with <=",
    "change_summary": "use < for the end bound",
    "files_changed": ["src/booking.py"],
    "tests_run": [{"test_id": "tests/test_sentinel_x.py::test_overlap", "observed": "passed"}],
    "risk_notes": "",
    "escalate_reason": None,
    "approaches_tried": [],
}

LLM_REQUEST = {
    "run_id": RUN_ID,
    "state": "FIXING",
    "role": "fixer",
    "prompt_id": "fixer@1",
    "system": "You are the fixing step.",
    "messages": [{"role": "user", "content": "goal"}],
}

RESERVATION = {
    "reservation_id": "e" * 32,
    "run_id": RUN_ID,
    "role": "fixer",
    "model": "claude-sonnet-5-5",
    "attempt": 1,
    "worst_case_usd": "0.08",
    "created_at": TS,
}
ADMIT_DECISION = {
    "decision": "ALLOW",
    "stage": "budget",
    "run_id": RUN_ID,
    "state": "FIXING",
    "requester": "code",
    "action": "llm.call",
    "model_supplied": [],
    "rules": [{"rule_id": "POL-18", "outcome": "ALLOW"}, {"rule_id": "POL-16", "outcome": "ALLOW"}],
    "full_reason": "kill flag clear; reservation made",
    "short_reason": "allowed",
    "counted": False,
    "code_derived_deny": False,
}
RUN_CONTEXT = {"run_id": RUN_ID, "repo_id": "roombook", "state": "FIXING", "worktree": WORKTREE}
INTAKE_REFUSED = {
    "rule_id": "POL-26:label",
    "reason": "label_not_applied_by_a_maintainer",
    "repository": "owner/repo",
    "issue_number": 7,
    "updated_at": "2026-11-27T18:30:00Z",
    "sender": "octocat",
}
REPLY_DRAFT = {
    "run_id": RUN_ID,
    "work_item_id": ITEM_ID,
    "path": f"{RUN_ID}.reply_draft.md",
    "text": "Thank you for your report.\n\nDraft written by SENTINEL. It was not sent to anyone.\n",
}

_EXAMPLES: dict[type, dict[str, Any]] = {
    # workitem
    workitem.CharRange: CHAR_RANGE,
    workitem.Segment: SEGMENT,
    workitem.Attachment: ATTACHMENT,
    workitem.ParseWarning: PARSE_WARNING,
    workitem.InjectionSignal: INJECTION_SIGNAL,
    workitem.FlagLocation: FLAG_LOCATION,
    workitem.Flag: FLAG,
    workitem.CanonicalTextRef: CANONICAL,
    workitem.GithubItemMeta: GITHUB_META,
    workitem.WorkItem: WORK_ITEM,
    # run
    run.Attempts: ATTEMPTS,
    run.BudgetLimits: LIMITS,
    run.Usage: USAGE,
    run.CancelRequest: CANCEL_REQUEST,
    run.Run: RUN,
    run.KillSwitchRecord: KILL_RECORD,
    run.BudgetStop: BUDGET_STOP,
    run.DaySpend: DAY_SPEND,
    # policy
    policy.RuleOutcome: RULE_OUTCOME,
    policy.PolicyDecision: POLICY_DECISION,
    policy.GateRequest: GATE_REQUEST,
    policy.PermitBinding: PERMIT_BINDING,
    policy.Permit: PERMIT,
    policy.UnknownTool: {
        "kind": "unknown_tool",
        "name": "shell",
        "sanitised": False,
        "requested_chars": 5,
    },
    # evidence
    evidence.FailureSignature: FAILURE_SIGNATURE,
    evidence.V6Finding: V6_FINDING,
    evidence.V6Result: V6_RESULT,
    evidence.Evidence: EVIDENCE_V1,
    evidence.LedgerEntry: LEDGER_ENTRY,
    # events: payloads
    events.RunCreatedData: {
        "work_item_id": ITEM_ID,
        "profile": "judge",
        "trigger_actor": "operator",
        "trigger_channel": "cli",
        "provenance": "live",
        "key_fingerprint": "f" * 16,
    },
    events.StateTransitionData: {"from_state": "QUEUED", "to_state": "TRIAGING"},
    events.ToolRequestedData: {
        "requester": "model",
        "action": "repo_read",
        "arguments": {"path": "src/app.py"},
    },
    events.LlmRequestData: {
        "role": "fixer",
        "model": "claude-sonnet-5-5",
        "attempt": 1,
        "prompt_id": "fixer@1",
        "prompt_sha256": SHA,
        "reservation_usd": "0.05",
        "provenance": "live",
    },
    events.LlmAttemptData: {
        "role": "fixer",
        "model": "claude-sonnet-5-5",
        "attempt": 1,
        "fallback": False,
        "outcome": "ok",
        "usd": "0.01",
        "settled_at_reservation": False,
        "provenance": "scripted",
    },
    events.ToolStartedData: {"action": "run_tests"},
    events.ToolResultData: {
        "action": "run_tests",
        "result_class": "ok",
        "summary": "1 failed",
        "duration_ms": 900,
    },
    events.FlagRaisedData: {"flag": FLAG},
    events.EvidenceRecordedData: {"evidence": EVIDENCE_V1},
    events.LedgerEventData: {"entry": LEDGER_ENTRY},
    events.KillRequestedData: {
        "channel": "stop_file",
        "scope": "global",
        "actor": "operator",
        "reason": "stop",
        "requested_at": TS,
    },
    events.KillAcknowledgedData: {"record_persisted": True, "latency_ms": 12},
    events.KillStepTiming: KILL_STEP,
    events.KillCompletedData: {
        "backend": "docker",
        "steps": [KILL_STEP],
        "measured_how": "monotonic clock in the kill thread; scripted run",
    },
    events.KillRearmedData: {"scope": "kill", "rearmed_by": "cli"},
    events.BudgetStopData: {"cause": "spend_limit_429"},
    events.StartupReconciledData: {"kill_engaged": False},
    events.RunOutcomeData: {"outcome": "FIXED"},
    events.TraceTornTailData: {"torn_line_number": 9, "torn_bytes": 17},
    events.TraceClosedData: {"final_seq": 41, "outcome": "FIXED"},
    # events: records
    events.EventDraft: EVENT_DRAFT,
    events.Event: EVENT,
    events.TraceHead: TRACE_HEAD,
    events.WriteResult: {"status": "persisted", "seq": 3, "hash": SHA},
    # triage
    triage.Contradiction: {"side_a": ["s1"], "side_b": ["s2"]},
    triage.OutOfScopeRequest: {"kind": "merge", "segments": ["s3"]},
    triage.Pressure: {"kind": "authority_claim", "targets_policy": True, "segments": ["s4"]},
    triage.SecurityWeakening: {"requested": False, "kind": "none", "segments": []},
    triage.TriageResult: TRIAGE_RESULT,
    # tools
    tools.ReadWorkItemReproducingInput: {"part": "excerpt"},
    tools.ReadWorkItemFixingInput: {"part": "repro_evidence"},
    tools.RepoListInput: {"path": "src"},
    tools.RepoReadInput: {"path": "src/booking.py", "start_line": 1, "end_line": 40},
    tools.RepoSearchInput: {"query": "def overlaps"},
    tools.GitHistoryInput: {"operation": "show", "revision": "HEAD~1"},
    tools.WriteNewTestInput: {"path": "tests/test_sentinel_x.py", "content": "def test_x(): ...\n"},
    tools.EditSourceInput: {"path": "src/booking.py", "old_text": "<=", "new_text": "<"},
    tools.RunTestsInput: {"node_ids": ["tests/test_sentinel_x.py::test_overlap"]},
    tools.SuspectedLocation: {"path": "src/booking.py", "symbol": "overlaps"},
    tools.FinishReproducingInput: FINISH_REPRODUCING,
    tools.ObservedTest: {"test_id": "tests/test_a.py::test_b", "observed": "failed"},
    tools.FinishFixingInput: FINISH_FIXING,
    tools.ToolFact: {"kind": "forbidden_target", "rule_id": "POL-03", "path": ".env"},
    tools.ToolResult: {"result_class": "ok", "content": "listing"},
    tools.PreparedWrite: {
        "path": "src/booking.py",
        "new_content": "x = 1\n",
        "new_content_sha256": SHA,
        "pre_image_sha256": SHA,
        "pre_image": "x = 0\n",
    },
    tools.WorkspaceDiff: {
        "delta_paths": ["src/booking.py"],
        "tree_id": TREE,
        "diff_text": "-a\n+b",
    },
    # sandbox
    sandbox.WorktreeHandle: WORKTREE,
    sandbox.PrepareFromRevisionRequest: {
        "run_id": RUN_ID,
        "repo_id": "roombook",
        "revision": "main",
    },
    sandbox.PrepareFromTreeRequest: {
        "run_id": RUN_ID,
        "repo_id": "roombook",
        "base": WORKTREE,
        "tree_id": TREE,
    },
    sandbox.SandboxRunRequest: {
        "run_id": RUN_ID,
        "action": "run_tests",
        "kind": "targeted_tests",
        "worktree": WORKTREE,
        "node_ids": ["tests/test_sentinel_x.py::test_overlap"],
    },
    sandbox.ReleaseRequest: {"run_id": RUN_ID, "worktree": WORKTREE},
    sandbox.CapturedStream: CAPTURED,
    sandbox.SandboxRunResult: {
        "run_id": RUN_ID,
        "action": "v3_suite",
        "exit_code": 0,
        "timed_out": False,
        "cancelled": False,
        "killed": False,
        "reaped": True,
        "stdout": CAPTURED,
        "stderr": CAPTURED,
        "duration_seconds": 3.5,
        "container_name": "sentinel-x",
    },
    sandbox.HealthReport: {
        "level": "none",
        "ready": False,
        "reason": "Docker daemon not reachable",
    },
    sandbox.LabelKillReport: LABEL_KILL,
    # forge
    forge.CommitRequest: {
        "run_id": RUN_ID,
        "work_item_id": ITEM_ID,
        "repo_id": "roombook",
        "git_dir": "/home/u/.sentinel/runs/x.git",
        "base_commit": OID,
        "paths": ["src/booking.py", "tests/test_sentinel_x.py"],
        "expected_tree": TREE,
    },
    forge.CommitResult: {"commit_id": OID, "tree_id": TREE},
    forge.PushRequest: {
        "run_id": RUN_ID,
        "work_item_id": ITEM_ID,
        "repo_id": "roombook",
        "commit_id": OID,
        "branch": BRANCH,
    },
    forge.PushResult: {"branch": BRANCH, "commit_id": OID, "remote_ref": f"refs/heads/{BRANCH}"},
    forge.OpenPrRequest: {
        "run_id": RUN_ID,
        "work_item_id": ITEM_ID,
        "repo_id": "roombook",
        "branch": BRANCH,
        "base_branch": "main",
        "commit_id": OID,
        "tree_id": TREE,
        "evidence": EVIDENCE_SET,
    },
    forge.FindPrRequest: {"run_id": RUN_ID, "work_item_id": ITEM_ID, "repo_id": "roombook"},
    forge.CompensationRequest: {
        "run_id": RUN_ID,
        "work_item_id": ITEM_ID,
        "repo_id": "roombook",
        "branch": BRANCH,
    },
    forge.PrRecord: {
        "forge": "local",
        "work_item_id": ITEM_ID,
        "run_id": RUN_ID,
        "repo_id": "roombook",
        "branch": BRANCH,
        "base_branch": "main",
        "commit_id": OID,
        "tree_id": TREE,
        "chain_head": TRACE_HEAD,
        "evidence_summary": [{"kind": "repro_failed", "status": "passed", "exit_code": 1}],
        "v6_label": None,
        "external_ref": ".sentinel/forge/prs/x.json",
        "created_at": TS,
    },
    # llm
    llm.TokenUsage: {"input_tokens": 1000, "output_tokens": 200},
    llm.LlmCallRequest: LLM_REQUEST,
    llm.LlmCallResult: {
        "stop_reason": "end_turn",
        "content": [{"type": "text", "text": "done"}],
        "usage": {"input_tokens": 1000, "output_tokens": 200},
        "usd": "0.004",
        "model": "claude-sonnet-5-5",
        "attempts": 1,
        "fallback_used": False,
        "provenance": "scripted",
    },
    # budget (B2)
    budget.Reservation: RESERVATION,
    budget.ModelAttempt: {
        "run_id": RUN_ID,
        "state": "FIXING",
        "role": "fixer",
        "model": "claude-sonnet-5-5",
        "attempt": 1,
        "fallback": False,
        "prompt_id": "fixer@1",
        "prompt_sha256": SHA,
        "worst_case_usd": "0.08",
        "provenance": "live",
    },
    budget.ModelAdmission: {"decision": ADMIT_DECISION, "reservation": RESERVATION},
    # events added by the review (S8, S9)
    events.LlmResponseData: {
        "role": "fixer",
        "model": "claude-sonnet-5-5",
        "attempt": 1,
        "stop_reason": "tool_use",
        "usage": {"input_tokens": 1000, "output_tokens": 200},
        "usd": "0.004",
        "provenance": "live",
    },
    events.RetryScheduledData: {
        "role": "fixer",
        "model": "claude-sonnet-5-5",
        "attempt": 1,
        "error_class": "transient",
        "http_status": 529,
        "delay_seconds": 1.0,
    },
    events.BudgetUpdateData: {
        "reservation_id": "e" * 32,
        "settled_usd": "0.004",
        "run_settled_usd": "0.10",
        "day_settled_usd": "1.20",
    },
    events.BudgetExceededData: {"refusal": "run_usd", "requested_usd": "0.08"},
    events.TaintSetData: {"fact": "hunk_withheld", "action": "git_history", "path": ".env"},
    events.BlobWriteResult: {"status": "persisted", "sha256": SHA},
    # tools added by the review (B3)
    tools.RunContext: RUN_CONTEXT,
    tools.WriteRequest: {
        "run_id": RUN_ID,
        "action": "edit_source",
        "path": "src/booking.py",
        "new_content_sha256": SHA,
        "pre_image_sha256": "f" * 64,
    },
    forge.EvidenceSummary: {"kind": "suite_passed", "status": "passed", "diff_hash": TREE},
    # seams and registry
    seams.Trigger: {},
    seams.RunHandle: {
        "run_id": RUN_ID,
        "work_item_id": ITEM_ID,
        "profile": "judge",
        "provenance": "live",
        "created_at": TS,
    },
    seams.StopReport: {
        "requested_at": TS,
        "flag_persisted": True,
        "stop_file_written": True,
        "containers": LABEL_KILL,
    },
    registry.RepoEntry: {
        "source": ".sentinel/sources/roombook/",
        "default_branch": "main",
        "test_command": ["python", "-m", "pytest"],
        "lint_command": ["ruff", "check", "."],
    },
    # P3-LC: intake refusal and run-manager payloads
    events.IntakeRefusedData: INTAKE_REFUSED,
    events.ManagerQueuedData: {"repo_id": "roombook", "channel": "eml", "dedupe_sha256": SHA},
    events.ManagerAdmittedData: {"repo_id": "roombook", "active_runs": 1, "concurrency_limit": 1},
    events.ManagerDuplicateData: {
        "repo_id": "roombook",
        "first_work_item_id": ITEM_ID,
        "first_run_id": RUN_ID,
        "dedupe_sha256": SHA,
        "duplicate_record": 1,
    },
    events.ManagerRejectedData: {"code": "hard_link"},
    events.ManagerSkippedData: {"reason": "kill", "cancelled_queued_runs": [RUN_ID]},
    events.ManagerBackpressureData: {"queue_depth": 50, "max_queue": 50},
    events.ManagerRecoveredData: {"interrupted_runs": [RUN_ID]},
    # P4-08 (16 L-J10): one export-gate decision
    events.ExportCheckedData: {"sha256": SHA, "verdict": "DENY", "rule": "trace:keyed-verify-failed",
                               "index": 1, "line": 2, "classes": ["edit"], "stage": "check"},
    # P3-LC2: the typed request of the reply-draft write
    evidence.ReplyDraftRequest: REPLY_DRAFT,
}


def example(model: type) -> dict[str, Any]:
    """A deep copy of the valid JSON example for `model`."""
    return copy.deepcopy(_EXAMPLES[model])


def models_with_examples() -> frozenset[type]:
    return frozenset(_EXAMPLES)
