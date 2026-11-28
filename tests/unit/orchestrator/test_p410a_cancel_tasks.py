# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10a item 2 (P4-02b drill F1): the kill path's step 3 for a run whose task already ended and
whose loop already closed. `cancel_tasks` has nothing left to cancel, which is success: step 3
reports `tasks_cancelled` ok. Before the fix, `loop.call_soon_threadsafe` raised RuntimeError
("Event loop is closed") and the drill reported KS-I6 FAIL although every invariant held. Any
other error still fails the step. SCRIPTED: offline test output only (05 §1 rule 3)."""

from __future__ import annotations

import time

from orch_harness import make_harness, triage_answer, triage_turn

from sentinel.domain.common import Actor
from sentinel.domain.run import KillChannel, Outcome
from sentinel.domain.workitem import CharRange, Segment, SegmentKind
from sentinel.killswitch import KillSwitch, RunRegistration
from sentinel.killswitch.kill_path import KillOutcome, KillPath, KillRequest


class _Capturing(KillSwitch):
    registrations: list[RunRegistration]

    def register_run(self, registration: RunRegistration) -> None:
        self.registrations.append(registration)
        super().register_run(registration)


def _switch(**parts):  # type: ignore[no-untyped-def]
    switch = _Capturing(
        stop_file=parts["settings"].stop_file, state_store=parts["store"],
        event_sink=parts["writer"], label_killer=parts["sandbox"],
        ledger_reader=parts["writer"].index, report_dir=parts["tmp"] / "kill-reports",
        flag=parts["flag"], poll_s=0.05, exit_fn=lambda code: None,
    )  # fmt: skip
    switch.registrations = []
    return switch


def _outcome() -> KillOutcome:
    request = KillRequest(
        channel=KillChannel.CLI, actor=Actor.OPERATOR, reason="item 2",
        requested_at_ns=time.time_ns(), time_source="test",
    )  # fmt: skip
    now = time.monotonic_ns()
    return KillOutcome(
        request=request, detected_wall_ns=time.time_ns(), detected_mono_ns=now,
        gate_closed_mono_ns=now,
    )  # fmt: skip


def test_step3_on_a_run_whose_loop_has_closed_is_ok_not_failed(tmp_path):  # type: ignore[no-untyped-def]
    h = make_harness(tmp_path, kill_switch_factory=_switch)
    switch = h.orch._kill_switch
    switch.start()
    try:
        text = "hidden only"
        item = h.work_item(text, segments=[Segment(
            id="h1", kind=SegmentKind.HIDDEN, location="body",
            range=CharRange(start=0, end=len(text)), text=text)])
        answer = triage_answer(claim_segments=[], recommendation="needs_info",
                               stop_reason_id="ST-03", missing_information=["steps"])
        _run_id, outcome = h.run([], work_item=item, triage=[triage_turn(answer)])
        assert outcome is Outcome.NEEDS_INFO
        (registration,) = switch.registrations
        # The run's task is done and its loop is closed (asyncio.run returned).
        assert registration.cancel_tasks is not None
        assert registration.cancel_tasks() is None  # nothing left to cancel; no RuntimeError
        killed = _outcome()
        KillPath._step3(None, killed, [registration])  # type: ignore[arg-type]
        step = killed.steps["tasks_cancelled"]
        assert step.ok, step.detail
        assert not killed.failures
    finally:
        switch.shutdown()


def test_step3_still_fails_on_any_other_error() -> None:
    def broken() -> None:
        raise RuntimeError("something else")

    from sentinel.domain.common import Provenance
    from sentinel.domain.run import CancellationToken, RunState

    registration = RunRegistration(
        run_id="01M8A0000000000000000000AC", token=CancellationToken(),
        current_state=lambda: RunState.REPRODUCING, cancel_tasks=broken,
        provenance=Provenance.SCRIPTED,
    )  # fmt: skip
    killed = _outcome()
    KillPath._step3(None, killed, [registration])  # type: ignore[arg-type]
    assert not killed.steps["tasks_cancelled"].ok
    assert killed.failures and "RuntimeError" in killed.failures[0]
