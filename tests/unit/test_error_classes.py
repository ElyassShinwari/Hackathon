# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-05 (a), (c): the error-class table, table-driven through the SDK's own typed errors, and the
`retry-after` rules of the model client (REG C3; 16 L-I21, L-I22).

Offline: scripted errors only, labelled "scripted fault injection" (L-J9).
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent / "llm"))

from llm_fakes import make_request  # noqa: E402
from test_llm_client import TEXT, rig  # noqa: E402

from sentinel.domain.llm import ErrorClass  # noqa: E402
from sentinel.domain.run import BudgetStopCause  # noqa: E402
from sentinel.llm.errors import classify_error  # noqa: E402
from sentinel.llm.scripted import (  # noqa: E402
    ScriptedFault,
    ScriptedTurn,
    api_status_error,
    connection_error,
    transport_error,
)

T, P = ErrorClass.TRANSIENT, ErrorClass.PERMANENT

STATUS_TABLE = [
    (400, "invalid_request_error", P), (401, "authentication_error", P),
    (402, "billing_error", P), (403, "permission_error", P), (404, "not_found_error", P),
    (413, "request_too_large", P), (408, "request_timeout", T), (409, "conflict_error", T),
    (429, "rate_limit_error", T), (500, "api_error", T), (502, "api_error", T),
    (503, "api_error", T), (504, "timeout_error", T), (529, "overloaded_error", T),
    (418, "unknown_error", P), (422, "invalid_request_error", P),
]


@pytest.mark.parametrize(("status", "error_type", "expected"), STATUS_TABLE)
def test_every_status_maps_to_its_class(status: int, error_type: str, expected: ErrorClass) -> None:
    assert classify_error(api_status_error(status, error_type=error_type)).error_class is expected


@pytest.mark.parametrize(("status", "error_type", "expected"), STATUS_TABLE)
def test_should_retry_false_makes_any_error_permanent(
    status: int, error_type: str, expected: ErrorClass
) -> None:
    error = api_status_error(status, error_type=error_type, should_retry="false")
    assert classify_error(error).error_class is P


@pytest.mark.parametrize(("status", "error_type", "expected"), STATUS_TABLE)
def test_should_retry_true_never_makes_a_permanent_error_retryable(
    status: int, error_type: str, expected: ErrorClass
) -> None:
    error = api_status_error(status, error_type=error_type, should_retry="true")
    assert classify_error(error).error_class is expected


@pytest.mark.parametrize("error_type", ["overloaded_error", "api_error", "timeout_error"])
def test_mid_stream_errors_are_transient(error_type: str) -> None:
    assert classify_error(api_status_error(200, error_type=error_type)).error_class is T


def test_a_mid_stream_error_of_another_type_is_permanent() -> None:
    error = api_status_error(200, error_type="invalid_request_error")
    assert classify_error(error).error_class is P


def test_transport_connection_timeout_and_unknown_errors() -> None:
    assert classify_error(connection_error()).error_class is T
    assert classify_error(transport_error()).error_class is T
    timed_out = classify_error(TimeoutError())
    assert timed_out.error_class is T and timed_out.timed_out
    assert classify_error(RuntimeError("anything else")).error_class is P  # fails closed
    assert classify_error(KeyError("x")).error_class is P


def test_budget_stops_are_their_own_class_and_never_retryable() -> None:
    spend = classify_error(api_status_error(
        429, error_type="rate_limit_error", error_code="enforced_spend_limit_reached"))
    assert spend.error_class is ErrorClass.BUDGET_STOP and not spend.retryable
    assert spend.budget_stop is BudgetStopCause.SPEND_LIMIT_429
    console = classify_error(api_status_error(
        400, error_type="invalid_request_error",
        message="You have reached your specified API usage limits."))
    assert console.error_class is ErrorClass.BUDGET_STOP
    assert console.budget_stop is BudgetStopCause.CONSOLE_LIMIT_400
    ramp = classify_error(api_status_error(
        429, error_type="rate_limit_error", error_code="ramp_limit_exceeded"))
    assert ramp.error_class is ErrorClass.RAMP_LIMIT and ramp.retryable


# --- the client around the table (matrix row 8) --------------------------------------------------


@pytest.mark.asyncio
async def test_retry_after_beyond_the_remaining_wall_time_fails_without_sleeping(
    tmp_path: Path,
) -> None:
    r = rig(tmp_path, [
        ScriptedFault(api_status_error(429, error_type="rate_limit_error", retry_after="120")),
        ScriptedTurn(content=TEXT),
    ])
    r.client._wall_remaining = lambda run_id: 60.0  # noqa: SLF001 - the production seam
    result = await r.call()
    assert result.error_class is T and result.attempts == 1
    assert r.sleeper.delays == []  # never slept
    assert len(r.adapter.requests) == 1


@pytest.mark.asyncio
async def test_retry_after_within_the_wall_time_is_honoured(tmp_path: Path) -> None:
    r = rig(tmp_path, [
        ScriptedFault(api_status_error(429, error_type="rate_limit_error", retry_after="7")),
        ScriptedTurn(content=TEXT),
    ])
    r.client._wall_remaining = lambda run_id: 600.0  # noqa: SLF001
    result = await r.call()
    assert result.error_class is None and r.sleeper.delays == [7.0]


@pytest.mark.asyncio
async def test_a_ramp_limit_calls_the_concurrency_signal_once_per_429(tmp_path: Path) -> None:
    calls: list[int] = []
    ramp = api_status_error(429, error_type="rate_limit_error", error_code="ramp_limit_exceeded")
    r = rig(tmp_path, [ScriptedFault(ramp), ScriptedFault(ramp), ScriptedTurn(content=TEXT)])
    r.client._on_ramp_limit = lambda: calls.append(1)  # noqa: SLF001
    result = await r.call()
    assert result.error_class is None and len(calls) == 2


@pytest.mark.asyncio
async def test_a_failing_ramp_signal_never_changes_the_calls_outcome(tmp_path: Path) -> None:
    def boom() -> None:
        raise RuntimeError("signal failed")

    ramp = api_status_error(429, error_type="rate_limit_error", error_code="ramp_limit_exceeded")
    r = rig(tmp_path, [ScriptedFault(ramp), ScriptedTurn(content=TEXT)])
    r.client._on_ramp_limit = boom  # noqa: SLF001
    assert (await r.call()).error_class is None


@pytest.mark.asyncio
async def test_a_kill_during_a_backoff_ends_the_call_within_a_bound(tmp_path: Path) -> None:
    r = rig(tmp_path, [ScriptedFault(api_status_error(529, error_type="overloaded_error"))] * 4)

    async def long_sleep(seconds: float) -> None:
        r.token.cancel("kill during backoff")
        await asyncio.sleep(30)

    r.client._sleep = long_sleep  # noqa: SLF001
    started = asyncio.get_running_loop().time()
    result = await asyncio.wait_for(r.call(make_request(run_id=r.run_id)), timeout=5)
    assert asyncio.get_running_loop().time() - started < 2.0
    assert result.error_class is ErrorClass.CANCELLED and len(r.adapter.requests) == 1
