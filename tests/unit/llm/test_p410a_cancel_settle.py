# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10a item 10 (P4-05r L-a, L-b): repeated cancels never leave a reservation open or an
attempt without its `llm.attempt` event.

- L-a: a second cancel while the gate is still admitting: the wait goes on to the admission's
  end, and the reservation is settled in full with its event.
- L-b: a cancel while the answer's settle runs: the settle finishes in its thread and the
  attempt still gets its event (outcome `cancelled`); the answer is discarded.
Scripted adapter only; no live call."""

from __future__ import annotations

import asyncio
import threading

import pytest
from test_llm_client import _usage, rig

from sentinel.domain.events import EventType
from sentinel.llm.scripted import ScriptedTurn


def _attempts(r) -> list:  # type: ignore[no-untyped-def]
    return [d for d in r.sink.drafts if d.type is EventType.LLM_ATTEMPT]


@pytest.mark.asyncio
async def test_l_a_a_double_cancel_during_admission_still_settles(tmp_path):  # type: ignore[no-untyped-def]
    r = rig(tmp_path, [ScriptedTurn(content=({"type": "text", "text": "never"},),
                                    usage=_usage())])
    entered, release = threading.Event(), threading.Event()
    real_admit = r.gate.admit_model_attempt

    def slow_admit(attempt):  # type: ignore[no-untyped-def]
        admission = real_admit(attempt)  # the reservation is made here
        entered.set()
        assert release.wait(10)
        return admission

    r.gate.admit_model_attempt = slow_admit
    task = asyncio.create_task(r.call())
    assert await asyncio.to_thread(entered.wait, 10)
    task.cancel()
    await asyncio.sleep(0.05)
    task.cancel()  # the second cancel, while the admission is still in flight
    await asyncio.sleep(0.05)
    task.cancel()
    await asyncio.sleep(0.05)
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert r.adapter.requests == []  # nothing was sent
    assert r.ledger.run_settled(r.run_id) > 0  # settled in full, never left open
    attempts = _attempts(r)
    assert [a.data["outcome"] for a in attempts] == ["cancelled"]
    assert attempts[0].data["settled_at_reservation"] is True


@pytest.mark.asyncio
async def test_l_b_a_cancel_during_the_answer_settle_still_logs_the_attempt(tmp_path):  # type: ignore[no-untyped-def]
    r = rig(tmp_path, [ScriptedTurn(content=({"type": "text", "text": "answer"},),
                                    usage=_usage())])
    entered, release = threading.Event(), threading.Event()
    real_settle = r.ledger.settle

    def slow_settle(reservation, actual):  # type: ignore[no-untyped-def]
        entered.set()
        assert release.wait(10)
        return real_settle(reservation, actual)

    r.ledger.settle = slow_settle
    task = asyncio.create_task(r.call())
    assert await asyncio.to_thread(entered.wait, 10)
    task.cancel()  # the answer arrived; the cancel lands while its settle runs
    await asyncio.sleep(0.05)
    task.cancel()  # and a second one
    await asyncio.sleep(0.05)
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert r.ledger.run_settled(r.run_id) > 0  # the settle finished in its thread
    attempts = _attempts(r)
    assert [a.data["outcome"] for a in attempts] == ["cancelled"]
    assert attempts[0].data["settled_at_reservation"] is False  # the actual cost, not the hold
    assert not [d for d in r.sink.drafts if d.type is EventType.LLM_RESPONSE]  # discarded
