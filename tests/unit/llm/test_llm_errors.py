# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The error table: every 03 §5 row and every 12 §5 status, table-driven (13 §2 L37).

Faults are the SDK's own typed errors built by `sentinel.llm.scripted` (C-LQ-8), never HTTP mocks.
"""

from __future__ import annotations

import random

import anthropic
import pytest

from sentinel.domain.llm import ErrorClass
from sentinel.domain.run import BudgetStopCause
from sentinel.llm.errors import RETRY_AFTER_CAP_S, backoff_delay, classify_error
from sentinel.llm.scripted import (
    api_status_error,
    connection_error,
    timeout_error,
    transport_error,
)

T, R, B, P = (
    ErrorClass.TRANSIENT,
    ErrorClass.RAMP_LIMIT,
    ErrorClass.BUDGET_STOP,
    ErrorClass.PERMANENT,
)

CONSOLE_ORG = "You have reached your specified API usage limits. You will regain access on a date."
CONSOLE_WS = (
    "You have reached your specified workspace API usage limits. You will regain access later."
)

ROWS = [
    # (case, error, class, budget stop cause)
    ("400 invalid request", api_status_error(400, error_type="invalid_request_error"), P, None),
    (
        "400 Console limit",
        api_status_error(400, error_type="invalid_request_error", message=CONSOLE_ORG),
        B,
        BudgetStopCause.CONSOLE_LIMIT_400,
    ),
    (
        "400 workspace limit",
        api_status_error(400, error_type="invalid_request_error", message=CONSOLE_WS),
        B,
        BudgetStopCause.CONSOLE_LIMIT_400,
    ),
    ("401", api_status_error(401, error_type="authentication_error"), P, None),
    ("402", api_status_error(402, error_type="billing_error"), P, None),
    ("403", api_status_error(403, error_type="permission_error"), P, None),
    ("404", api_status_error(404, error_type="not_found_error"), P, None),
    ("408", api_status_error(408, error_type="timeout_error"), T, None),
    ("409", api_status_error(409, error_type="conflict_error"), T, None),
    ("413", api_status_error(413, error_type="request_too_large"), P, None),
    ("422 unknown 4xx", api_status_error(422, error_type="invalid_request_error"), P, None),
    (
        "429 rate limit",
        api_status_error(429, error_type="rate_limit_error", retry_after="7"),
        T,
        None,
    ),
    (
        "429 ramp limit",
        api_status_error(429, error_type="rate_limit_error", error_code="ramp_limit_exceeded"),
        R,
        None,
    ),
    (
        "429 spend cap",
        api_status_error(
            429, error_type="rate_limit_error", error_code="enforced_spend_limit_reached"
        ),
        B,
        BudgetStopCause.SPEND_LIMIT_429,
    ),
    ("500", api_status_error(500, error_type="api_error"), T, None),
    ("501 unknown 5xx", api_status_error(501, error_type="api_error"), P, None),
    ("502", api_status_error(502, error_type="api_error"), T, None),
    ("503", api_status_error(503, error_type="api_error"), T, None),
    ("504", api_status_error(504, error_type="timeout_error"), T, None),
    ("529", api_status_error(529, error_type="overloaded_error"), T, None),
    ("mid-stream overloaded", api_status_error(200, error_type="overloaded_error"), T, None),
    ("mid-stream api_error", api_status_error(200, error_type="api_error"), T, None),
    (
        "mid-stream invalid request",
        api_status_error(200, error_type="invalid_request_error"),
        P,
        None,
    ),
    (
        "x-should-retry false on 500",
        api_status_error(500, error_type="api_error", should_retry="false"),
        P,
        None,
    ),
    (
        "x-should-retry false on 429",
        api_status_error(429, error_type="rate_limit_error", should_retry="false"),
        P,
        None,
    ),
    (
        "x-should-retry true on 400",
        api_status_error(400, error_type="invalid_request_error", should_retry="true"),
        P,
        None,
    ),
    (
        "x-should-retry true on 401",
        api_status_error(401, error_type="authentication_error", should_retry="true"),
        P,
        None,
    ),
    (
        "spend cap even with x-should-retry true",
        api_status_error(
            429,
            error_type="rate_limit_error",
            error_code="enforced_spend_limit_reached",
            should_retry="true",
        ),
        B,
        BudgetStopCause.SPEND_LIMIT_429,
    ),
    ("connection error", connection_error(), T, None),
    ("SDK timeout", timeout_error(), T, None),
    ("transport error mid-stream", transport_error(), T, None),
    ("our own attempt timeout", TimeoutError(), T, None),
    ("unknown exception", RuntimeError("boom"), P, None),
    ("unknown value error", ValueError("bad json"), P, None),
]


@pytest.mark.parametrize(("case", "error", "expected", "cause"), ROWS, ids=[row[0] for row in ROWS])
def test_error_table(
    case: str, error: BaseException, expected: ErrorClass, cause: BudgetStopCause | None
) -> None:
    classified = classify_error(error)
    assert classified.error_class is expected, case
    assert classified.budget_stop is cause
    assert classified.retryable is (expected in (T, R))


def test_status_error_fields_are_captured() -> None:
    error = api_status_error(
        429,
        error_type="rate_limit_error",
        error_code="ramp_limit_exceeded",
        retry_after="2.5",
        request_id="scripted-req-77",
    )
    assert isinstance(error, anthropic.RateLimitError)
    classified = classify_error(error)
    assert classified.http_status == 429
    assert classified.error_type == "rate_limit_error"
    assert classified.error_code == "ramp_limit_exceeded"
    assert classified.request_id == "scripted-req-77"
    assert classified.retry_after_s == 2.5


def test_spend_cap_has_no_retry_after_and_is_never_retried() -> None:
    classified = classify_error(
        api_status_error(
            429, error_type="rate_limit_error", error_code="enforced_spend_limit_reached"
        )
    )
    assert classified.retry_after_s is None
    assert not classified.retryable


def test_timeouts_are_marked_for_the_attempt_outcome() -> None:
    assert classify_error(timeout_error()).timed_out
    assert classify_error(TimeoutError()).timed_out
    assert not classify_error(connection_error()).timed_out


def test_backoff_doubles_to_the_cap_with_jitter() -> None:
    rng = random.Random(7)
    for retry in range(1, 8):
        base = min(1.0 * 2 ** (retry - 1), 30.0)
        delay = backoff_delay(retry, initial_s=1.0, max_s=30.0, retry_after_s=None, rng=rng)
        assert base / 2 <= delay <= base


def test_retry_after_wins_and_is_capped() -> None:
    rng = random.Random(1)
    assert backoff_delay(1, initial_s=1.0, max_s=30.0, retry_after_s=12.0, rng=rng) == 12.0
    assert backoff_delay(3, initial_s=1.0, max_s=30.0, retry_after_s=0.0, rng=rng) == 0.0
    assert (
        backoff_delay(1, initial_s=1.0, max_s=30.0, retry_after_s=10_000.0, rng=rng)
        == RETRY_AFTER_CAP_S
    )
    with pytest.raises(ValueError):
        backoff_delay(0, initial_s=1.0, max_s=30.0, retry_after_s=None, rng=rng)


def test_unparseable_retry_after_falls_back_to_backoff() -> None:
    error = api_status_error(429, error_type="rate_limit_error", retry_after="Wed, 21 Oct 2026")
    assert classify_error(error).retry_after_s is None
