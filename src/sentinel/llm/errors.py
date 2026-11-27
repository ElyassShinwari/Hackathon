# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Error classes and backoff for model calls: the client's single retry layer.

Sources: 12 §4-§5, §9 C2, C3; 03 §5 (error-class table); 13 §2 L37, L38, L40, L46;
14 L194 item 2 (the documented Console spend-limit errors, read 2026-11-27).

Rules (L37):
- Transient: 408, 409, 429 (rate limit), 500, 502, 503, 504, 529, a connection error, a timeout,
  and a mid-stream `overloaded_error`, `api_error` or `timeout_error`. Retried with backoff;
  `retry-after` wins.
- Ramp limit: 429 with `error_code` `ramp_limit_exceeded`: a signal to lower concurrency, then
  retried like a transient error.
- Budget stop: any error with `error_code` `enforced_spend_limit_reached` (the tier spend-cap
  429) and any 400 whose message starts "You have reached your specified" (the Console limit,
  both the organisation and the workspace wording). Never retried; the global budget stop is set.
- Permanent: 400, 401, 402, 403, 404, 413 and every other status or exception not listed above
  (unknown cases fail closed).
- `x-should-retry: false` makes a retryable error permanent. A permanent error is never
  retried, whatever the header says.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Final

import anthropic

from sentinel.domain.llm import ErrorClass
from sentinel.domain.run import BudgetStopCause

TRANSIENT_STATUSES: Final = frozenset({408, 409, 429, 500, 502, 503, 504, 529})
#: Error types that make a mid-stream error (HTTP status already 200) transient (03 §5; 12 §5).
TRANSIENT_STREAM_ERROR_TYPES: Final = frozenset({"overloaded_error", "api_error", "timeout_error"})
SPEND_LIMIT_ERROR_CODE: Final = "enforced_spend_limit_reached"
RAMP_LIMIT_ERROR_CODE: Final = "ramp_limit_exceeded"
#: Covers "You have reached your specified API usage limits" and "...workspace API usage
#: limits" (12 §5, §7; 14 L194). The shorter prefix of the brief also catches a new wording.
CONSOLE_LIMIT_PREFIX: Final = "You have reached your specified"
#: An absurd `retry-after` is cut here; the kill switch can interrupt any wait.
RETRY_AFTER_CAP_S: Final = 300.0

# Event payload limits (domain/events.py).
_TYPE_MAX: Final = 64
_REQUEST_ID_MAX: Final = 128


@dataclass(frozen=True)
class ClassifiedError:
    """What the retry layer needs from one failed attempt. Never holds message text, so no
    provider message (or anything echoed in it) reaches an event or a log."""

    error_class: ErrorClass
    http_status: int | None = None
    error_type: str | None = None
    error_code: str | None = None
    request_id: str | None = None
    retry_after_s: float | None = None
    budget_stop: BudgetStopCause | None = None
    #: The attempt timed out (the `llm.attempt` outcome `timeout`).
    timed_out: bool = False

    @property
    def retryable(self) -> bool:
        return self.error_class in (ErrorClass.TRANSIENT, ErrorClass.RAMP_LIMIT)


def _short(value: object, limit: int) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    return value[:limit]


def _retry_after(headers: object) -> float | None:
    raw = getattr(headers, "get", lambda _key: None)("retry-after")
    if not isinstance(raw, str):
        return None
    try:
        seconds = float(raw.strip())
    except ValueError:
        return None  # an HTTP date or garbage: fall back to our own backoff
    if seconds != seconds or seconds < 0 or seconds == float("inf"):
        return None
    return seconds


def _api_message(error: anthropic.APIStatusError) -> str:
    message = error.api_message
    if isinstance(message, str):
        return message
    body = error.body
    if isinstance(body, dict):
        inner = body.get("error")
        if isinstance(inner, dict) and isinstance(inner.get("message"), str):
            return inner["message"]
    return ""


def _is_transport_error(error: BaseException) -> bool:
    # A connection dropped mid-stream can surface as the SDK HTTP library's own TransportError
    # rather than an SDK error (12 §5). Matched by class name and module so that `llm/` does
    # not import that library directly (L5: no dependency added by this task).
    for cls in type(error).__mro__:
        if cls.__name__ == "TransportError" and cls.__module__.split(".")[0] in ("httpx2", "httpx"):
            return True
    return False


def classify_error(error: BaseException) -> ClassifiedError:
    """Map one exception from the model adapter to its L37 class. Fails closed: anything
    unknown is permanent."""
    if isinstance(error, anthropic.APITimeoutError):
        return ClassifiedError(ErrorClass.TRANSIENT, timed_out=True)
    if isinstance(error, anthropic.APIConnectionError):
        return ClassifiedError(ErrorClass.TRANSIENT)
    if isinstance(error, TimeoutError):
        return ClassifiedError(ErrorClass.TRANSIENT, timed_out=True)
    if isinstance(error, anthropic.APIStatusError):
        return _classify_status(error)
    if _is_transport_error(error):
        return ClassifiedError(ErrorClass.TRANSIENT)
    return ClassifiedError(ErrorClass.PERMANENT)


def _classify_status(error: anthropic.APIStatusError) -> ClassifiedError:
    status = error.status_code
    error_type = error.type if isinstance(error.type, str) else None
    code = error.error_code if isinstance(error.error_code, str) else None
    headers = error.response.headers
    fields = {
        "http_status": status,
        "error_type": _short(error_type, _TYPE_MAX),
        "error_code": _short(code, _TYPE_MAX),
        "request_id": _short(error.request_id, _REQUEST_ID_MAX),
        "retry_after_s": _retry_after(headers),
    }
    # Budget stops first: never retried, whatever else the response says (L37, L46).
    if code == SPEND_LIMIT_ERROR_CODE:
        return ClassifiedError(
            ErrorClass.BUDGET_STOP, budget_stop=BudgetStopCause.SPEND_LIMIT_429, **fields
        )
    if status == 400 and _api_message(error).startswith(CONSOLE_LIMIT_PREFIX):
        return ClassifiedError(
            ErrorClass.BUDGET_STOP, budget_stop=BudgetStopCause.CONSOLE_LIMIT_400, **fields
        )
    if status < 400:
        # A mid-stream SSE error: the status is already 200, the type decides (12 §5).
        if error_type in TRANSIENT_STREAM_ERROR_TYPES:
            error_class = ErrorClass.TRANSIENT
        else:
            error_class = ErrorClass.PERMANENT
    elif status == 429 and code == RAMP_LIMIT_ERROR_CODE:
        error_class = ErrorClass.RAMP_LIMIT
    elif status in TRANSIENT_STATUSES:
        error_class = ErrorClass.TRANSIENT
    else:
        error_class = ErrorClass.PERMANENT
    should_retry = headers.get("x-should-retry")
    if error_class is not ErrorClass.PERMANENT and should_retry == "false":
        error_class = ErrorClass.PERMANENT
    return ClassifiedError(error_class, **fields)


def backoff_delay(
    retry_number: int,
    *,
    initial_s: float,
    max_s: float,
    retry_after_s: float | None,
    rng: random.Random,
) -> float:
    """L40: 1 s doubling to a 30 s cap (from configuration), with jitter; `retry-after` wins.

    Equal jitter: a delay in [base / 2, base], so the wait is never close to zero.
    """
    if retry_number < 1:
        raise ValueError("retries are numbered from 1")
    if retry_after_s is not None:
        return min(retry_after_s, RETRY_AFTER_CAP_S)
    base = min(initial_s * (2 ** (retry_number - 1)), max_s)
    return base / 2 + rng.uniform(0, base / 2)
