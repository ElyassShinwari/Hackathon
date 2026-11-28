# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-05 (b), (d), (f), (g), (h): the component-level behaviour of reliability-matrix rows 6-9, 11,
14 and 15 (05 §4), through the real orchestrator, the real gate and event sink, and fault
wrappers at the P2-02 interfaces.

SCRIPTED FAULT INJECTION (L-J9): every result here is a unit or integration test result, never a
measurement, a demo or a cost figure.
"""

from __future__ import annotations

import asyncio
import sys
import time
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit" / "orchestrator"))

from orch_harness import (  # noqa: E402
    FakeForge,
    Script,
    contract_read_at_tree_in_reproducing,
    fix_turns,
    make_harness,
    reproduce_turns,
)

from sentinel.domain.actions import CodeAction  # noqa: E402
from sentinel.domain.run import Outcome, SandboxLevel  # noqa: E402
from sentinel.domain.sandbox import HealthReport  # noqa: E402
from sentinel.forge import ForgeFailed, ForgeInDoubt, ForgeRefused  # noqa: E402
from sentinel.forge.github_api import GithubTransientError  # noqa: E402
from sentinel.sandbox.capture import StreamCapture  # noqa: E402
from sentinel.tools.run_tests import _stream_text  # noqa: E402
from support.faults.forge_faults import After, Before, ForgeFaults, Slow  # noqa: E402
from support.faults.sandbox_faults import SandboxFaults  # noqa: E402


@pytest.fixture(autouse=True)
def _contract(monkeypatch: pytest.MonkeyPatch) -> None:
    contract_read_at_tree_in_reproducing(monkeypatch)


class ReusingForge(FakeForge):
    """The local forge's idempotence in memory: a repeated `open_pr` for the same item returns
    the recorded PR and writes no second INTENT (the real forges look up before they create).

    P4-INT (lead decision L239, now that POL-12 check 7 reads the ledger): as on the real
    forges, an answer lost after the PR was created leaves the key at INTENT (`lose_answer`),
    and the retry's reuse is what records COMMITTED."""

    def __init__(self, *a, **k) -> None:
        super().__init__(*a, **k)
        self.created: dict[str, object] = {}
        self.creations = 0
        self.lose_answer = False

    def open_pr(self, request, *, permit, cancel):
        if request.work_item_id in self.created:
            from sentinel.domain.evidence import LedgerAction, LedgerStatus
            from sentinel.domain.policy import binding_for

            self.registry.consume(permit, binding_for(CodeAction.OPEN_PR, request))
            self.calls.append("open_pr(reuse)")
            record = self.created[request.work_item_id]
            if self.lose_answer:
                self._ledger(request.run_id, LedgerAction.OPEN_PR, record.external_ref,
                             f"{request.work_item_id}:open_pr", LedgerStatus.COMMITTED)
            return record
        self.skip_commit_ledger = self.lose_answer
        record = super().open_pr(request, permit=permit, cancel=cancel)
        self.created[request.work_item_id] = record
        self.creations += 1
        return record


class Sleeper:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)
        await asyncio.sleep(0)


def rig(tmp_path: Path, plan, *, reusing: bool = False):
    h = make_harness(tmp_path)
    inner = ReusingForge(h.issuer, h.writer, tmp_path) if reusing else h.forge
    faults = ForgeFaults(inner, plan)
    h.orch._forge = faults  # noqa: SLF001 - the test composition (a wrapper at the interface)
    sleeper = Sleeper()
    h.orch._retry_sleep = sleeper  # noqa: SLF001 - the delay seam (it can only change timing)
    return h, faults, inner, sleeper


def _end_detail(h, run_id: str) -> str:
    """The detail of the end, which the closing state transition carries as its guard."""
    ends = [e for e in h.events(run_id) if e["type"] == "state.transition"
            and e["data"]["to_state"] == "ENDED"]
    assert ends
    return ends[-1]["data"]["guard"]


def fixed_script() -> Script:
    return fix_turns(reproduce_turns(Script()))


def transient(status: int = 502) -> GithubTransientError:
    return GithubTransientError("scripted transient", status=status)


# --- row 7: the forge ----------------------------------------------------------------------------


@pytest.mark.parametrize("status", [502, 503, 504])
def test_row7_forge_5xx_retries_with_a_new_permit_each_time_then_succeeds(tmp_path, status):
    h, faults, _, sleeper = rig(tmp_path, {CodeAction.OPEN_PR: [Before(transient(status))] * 3})
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.FIXED, h.outcome_event(run_id)
    assert faults.calls.count("open_pr") == 4
    pr_permits = [p for p, c in zip(faults.permits, faults.calls, strict=True) if c == "open_pr"]
    assert len({id(p) for p in pr_permits}) == 4  # each attempt had its own permit
    assert len({getattr(p, "id", repr(p)) for p in pr_permits}) == 4
    retries = h.of_type(run_id, "retry.scheduled")
    assert [r["data"]["attempt"] for r in retries] == [1, 2, 3]
    assert len(sleeper.delays) == 3 and all(0 < d <= 30 for d in sleeper.delays)
    # Every attempt went through the gate: one request and one decision pair per attempt.
    decisions = [e for e in h.events(run_id) if e["type"] == "policy.decision"
                 and e["data"].get("action") == "open_pr"]
    assert len(decisions) == 4


def test_row7_forge_retries_are_bounded_then_the_run_ends_error_with_a_report(tmp_path):
    h, faults, _, sleeper = rig(tmp_path, {CodeAction.OPEN_PR: [Before(transient(502))] * 5})
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.ERROR
    assert faults.calls.count("open_pr") == 4  # one attempt plus at most 3 retries
    assert len(sleeper.delays) == 3
    assert "3 retries used" in _end_detail(h, run_id)
    assert h.of_type(run_id, "report.written") and h.of_type(run_id, "trace.closed")


def test_row7_a_forge_timeout_after_the_request_was_sent_never_creates_a_second_pr(tmp_path):
    """Row 9 (f): the PR is created, the answer is lost (ForgeInDoubt). The retry's lookup finds
    the PR; one PR exists and one INTENT was written for the key."""
    h, faults, inner, _ = rig(
        tmp_path, {CodeAction.OPEN_PR: [After(ForgeInDoubt("answer lost"))]}, reusing=True)
    inner.lose_answer = True  # the key stays at INTENT until the reuse (L239)
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.FIXED, h.outcome_event(run_id)
    assert inner.creations == 1
    assert faults.calls.count("open_pr") == 2 and inner.calls.count("open_pr(reuse)") == 1
    intents = [e for e in h.events(run_id) if e["type"] == "ledger.intent"
               and e["data"]["entry"]["action"] == "open_pr"]
    assert len(intents) == 1  # one INTENT per idempotency key


def test_row9_push_committed_then_pr_never_found_leaves_the_push_and_an_open_intent(tmp_path):
    h, faults, inner, _ = rig(
        tmp_path, {CodeAction.OPEN_PR: [Before(ForgeInDoubt("outcome unknown"))] * 5})
    inner.skip_commit_ledger = True  # the PR creation never reaches COMMITTED
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.ERROR
    assert "IN_DOUBT" in _end_detail(h, run_id)
    push = [e for e in h.events(run_id) if e["type"] == "ledger.committed"
            and e["data"]["entry"]["action"] == "push_branch"]
    assert len(push) == 1  # the report can list the push for its compensation (human command)


def test_a_push_in_doubt_is_never_retried(tmp_path):
    h, faults, _, sleeper = rig(tmp_path, {CodeAction.PUSH_BRANCH: [Before(ForgeInDoubt("x"))]})
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.ERROR
    assert faults.calls.count("push_branch") == 1 and sleeper.delays == []


@pytest.mark.parametrize("error", [ForgeFailed("nope"), ForgeRefused("nope"), RuntimeError("x")])
def test_permanent_forge_errors_are_never_retried(tmp_path, error):
    h, faults, _, sleeper = rig(tmp_path, {CodeAction.OPEN_PR: [Before(error)] * 5})
    _, outcome = h.run(fixed_script())
    assert outcome is Outcome.ERROR
    assert faults.calls.count("open_pr") == 1 and sleeper.delays == []


def test_each_forge_attempt_sends_exactly_one_forge_call(tmp_path):
    h, faults, _, _ = rig(tmp_path, {})
    _, outcome = h.run(fixed_script())
    assert outcome is Outcome.FIXED
    assert faults.calls == ["commit", "push_branch", "open_pr"]


# --- kill during a backoff -----------------------------------------------------------------------


def test_a_kill_during_the_retry_wait_ends_the_run_cancelled_and_starts_no_attempt(tmp_path):
    h, faults, _, _ = rig(tmp_path, {CodeAction.OPEN_PR: [Before(transient(503))] * 5})

    async def kill_in_the_wait(seconds: float) -> None:
        for run_id in list(h.orch._memory):  # noqa: SLF001
            h.table.cancellation_token(run_id).cancel("kill during the retry wait")
        await asyncio.sleep(30)

    h.orch._retry_sleep = kill_in_the_wait  # noqa: SLF001
    began = time.monotonic()
    run_id, outcome = h.run(fixed_script())
    assert time.monotonic() - began < 20
    assert outcome is Outcome.CANCELLED  # never ERROR (L-I36)
    assert faults.calls.count("open_pr") == 1  # no attempt after the kill


def test_a_kill_between_the_attempts_starts_no_further_attempt(tmp_path):
    h, faults, _, _ = rig(tmp_path, {CodeAction.OPEN_PR: [Before(transient(503))] * 5})
    sleeper = h.orch._retry_sleep  # noqa: SLF001

    async def kill_then_return(seconds: float) -> None:
        await sleeper(seconds)
        for run_id in list(h.orch._memory):  # noqa: SLF001
            h.table.cancellation_token(run_id).cancel("kill after the wait")

    h.orch._retry_sleep = kill_then_return  # noqa: SLF001
    _, outcome = h.run(fixed_script())
    assert outcome is Outcome.CANCELLED
    assert faults.calls.count("open_pr") == 1


def test_a_retry_wait_that_would_outlive_the_run_is_not_slept(tmp_path):
    h, faults, _, sleeper = rig(tmp_path, {CodeAction.OPEN_PR: [Before(transient(503))] * 5})
    err = GithubTransientError("rate limited", status=429, retry_after=29.0)
    faults._plan[CodeAction.OPEN_PR] = [Before(err)] * 5  # noqa: SLF001
    real = h.table.limits
    h.table.limits = lambda run_id: real(run_id).model_copy(update={"max_wall_seconds": 1})
    _, outcome = h.run(fixed_script())
    assert outcome is Outcome.ERROR and sleeper.delays == []
    assert faults.calls.count("open_pr") == 1


# --- row 15, row 14 ------------------------------------------------------------------------------


def test_row15_a_lost_docker_daemon_ends_error_with_nothing_external_done(tmp_path):
    h = make_harness(tmp_path)
    down = HealthReport(level=SandboxLevel.NONE, ready=False, reason="daemon unreachable")
    h.orch._sandbox = SandboxFaults(h.sandbox, health=down)  # noqa: SLF001
    run_id, outcome = h.run(Script())
    assert outcome is Outcome.ERROR
    assert h.forge.calls == []
    assert h.of_type(run_id, "report.written")


def test_row15_a_health_check_that_raises_ends_error_with_a_report(tmp_path):
    h = make_harness(tmp_path)
    h.orch._sandbox = SandboxFaults(  # noqa: SLF001
        h.sandbox, health_error=OSError("docker.sock: connection refused"))
    run_id, outcome = h.run(Script())
    assert outcome is Outcome.ERROR and h.forge.calls == []
    assert h.of_type(run_id, "report.written")


def test_row14_a_tiny_budget_ends_budget_exhausted_with_a_partial_report(tmp_path):
    h = make_harness(tmp_path, run_usd=Decimal("0.0001"))
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.BUDGET_EXHAUSTED
    assert h.of_type(run_id, "report.written") and h.forge.calls == []


# --- row 11 --------------------------------------------------------------------------------------


@pytest.mark.parametrize("payload", [
    b"\xff\xfe\x00garbage\x80\x81" * 2000,
    b"x" * 5_000_000,
    (b"line of output\n" * 200_000) + b"\xc3\x28 broken",
], ids=["non-utf8", "huge", "huge-with-bad-tail"])
def test_row11_garbage_and_huge_output_is_capped_marked_and_never_crashes(payload):
    capture = StreamCapture(head_bytes=4096, tail_bytes=4096)
    for start in range(0, len(payload), 65536):
        capture.feed(payload[start:start + 65536])
    stream = capture.result()
    text = _stream_text(stream)  # decodes with replacement, closes key blocks, marks the cut
    assert isinstance(text, str) and len(text) < 20_000
    if len(payload) > 8192:
        assert stream.truncated and "bytes omitted" in text
    assert stream.total_bytes == len(payload)


def test_slow_hook_runs_before_the_forge(tmp_path):
    seen: list[str] = []
    h, faults, _, _ = rig(tmp_path, {CodeAction.COMMIT: [Slow(lambda: seen.append("slow"))]})
    _, outcome = h.run(fixed_script())
    assert outcome is Outcome.FIXED and seen == ["slow"]


# --- M2: rate limits (decision L240) -------------------------------------------------------------


def _limited(status: int, retry_after: float | None) -> GithubTransientError:
    return GithubTransientError("rate limited", status=status, retry_after=retry_after)


@pytest.mark.parametrize("status", [429, 403])
def test_m2_a_rate_limit_with_retry_after_beyond_the_cap_is_not_retried(tmp_path, status):
    h, faults, _, sleeper = rig(
        tmp_path, {CodeAction.OPEN_PR: [Before(_limited(status, 600.0))] * 5})
    _, outcome = h.run(fixed_script())
    assert outcome is Outcome.ERROR
    assert faults.calls.count("open_pr") == 1 and sleeper.delays == []


@pytest.mark.parametrize("status", [429, 403])
def test_m2_a_primary_rate_limit_without_retry_after_is_never_retried(tmp_path, status):
    h, faults, _, sleeper = rig(
        tmp_path, {CodeAction.OPEN_PR: [Before(_limited(status, None))] * 5})
    _, outcome = h.run(fixed_script())
    assert outcome is Outcome.ERROR
    assert faults.calls.count("open_pr") == 1 and sleeper.delays == []


def test_m2_a_short_retry_after_is_slept_in_full_never_less(tmp_path):
    h, faults, _, sleeper = rig(tmp_path, {CodeAction.OPEN_PR: [Before(_limited(429, 7.0))]})
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.FIXED, h.outcome_event(run_id)
    assert sleeper.delays == [7.0]
