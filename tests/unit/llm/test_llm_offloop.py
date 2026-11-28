# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-05r N1 in the client: the gate's admission, the settles and the event writes run off the
event loop (16 L-I37), and a cancel that lands while the admission is in flight still settles
its reservation in full and logs the attempt (L36), as a cancel during the send does."""

from __future__ import annotations

import asyncio
import threading

import pytest
from test_llm_client import _usage, rig

from sentinel.domain.events import EventType
from sentinel.llm.scripted import ScriptedTurn


@pytest.mark.asyncio
async def test_the_gate_admission_and_the_writes_run_off_the_loop(tmp_path):
    r = rig(tmp_path, [ScriptedTurn(content=({"type": "text", "text": "ok"},),
                                    usage=_usage())])
    loop_thread = threading.get_ident()
    seen: dict[str, int] = {}
    real_admit, real_write = r.gate.admit_model_attempt, r.sink.write

    def admit(attempt):
        seen["admit"] = threading.get_ident()
        return real_admit(attempt)

    def write(draft):
        if draft.type is EventType.LLM_ATTEMPT:
            seen["attempt"] = threading.get_ident()
        return real_write(draft)

    r.gate.admit_model_attempt = admit
    r.sink.write = write
    result = await r.call()
    assert result.error_class is None
    assert seen["admit"] != loop_thread and seen["attempt"] != loop_thread


@pytest.mark.asyncio
async def test_a_cancel_during_the_admission_settles_the_reservation_in_full(tmp_path):
    r = rig(tmp_path, [ScriptedTurn(content=({"type": "text", "text": "never"},),
                                    usage=_usage())])
    entered, release = threading.Event(), threading.Event()
    real_admit = r.gate.admit_model_attempt

    def slow_admit(attempt):
        admission = real_admit(attempt)  # the reservation is made here
        entered.set()
        assert release.wait(10)
        return admission

    r.gate.admit_model_attempt = slow_admit
    task = asyncio.create_task(r.call())
    assert await asyncio.to_thread(entered.wait, 10)
    task.cancel()
    await asyncio.sleep(0.05)  # the cancel lands while the admission is still in flight
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert r.adapter.requests == []  # nothing was sent
    assert r.ledger.run_settled(r.run_id) > 0  # settled in full, not left open
    attempts = [d for d in r.sink.drafts if d.type is EventType.LLM_ATTEMPT]
    assert [a.data["outcome"] for a in attempts] == ["cancelled"]
    assert attempts[0].data["settled_at_reservation"] is True
