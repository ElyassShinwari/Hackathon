# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The scripted model: a test-only `ModelAdapter` (03 §14; 05 §1 rule 3, §2; 13 §2 L39, L48).

It plays scripted turns (text, `tool_use`, every stop reason and refusal category, usage) and
the 05 §2 fault cases, for the P2-04, P2-08 and P2-11 tests, POL-24-t and the K-tests.

- Its provenance is `scripted`, and the model name in every response is `scripted-*`, never an
  Anthropic ID. No profile can select it: `config.py` accepts only the three 12 §1 IDs, and it
  reaches a run only through `create_run(..., model_adapter=...)` (14 L178).
- Faults are the SDK's own typed errors (C-LQ-8), raised at the adapter: never an HTTP mock of
  the SDK (REG C4). The helpers below build them with the response the SDK itself would see.
- Request IDs are `scripted-req-<n>`, never a real request ID.
"""

from __future__ import annotations

import asyncio
import copy
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Final

import anthropic
import httpx2
from anthropic.types import Message

from sentinel.domain.common import Provenance
from sentinel.domain.run import CancellationToken
from sentinel.llm.request import SCRIPTED_MODEL_FALLBACK_NAME, SCRIPTED_MODEL_NAMES

#: Usage of a turn that does not set its own.
DEFAULT_USAGE: Final = {
    "input_tokens": 1000,
    "output_tokens": 100,
    "cache_creation_input_tokens": 0,
    "cache_read_input_tokens": 0,
}
_MESSAGES_URL: Final = "https://api.anthropic.com/v1/messages"


@dataclass(frozen=True)
class ScriptedTurn:
    """One model response. `stop_reason` may be any string, so unknown values can be played."""

    content: tuple[Mapping[str, Any], ...] = ()
    stop_reason: str = "end_turn"
    refusal_category: str | None = None
    #: `usage` fields; `cache_creation` (the 5m/1h split) is derived when not given.
    usage: Mapping[str, Any] = field(default_factory=lambda: dict(DEFAULT_USAGE))
    #: Overrides the scripted model name, to test the client's label check.
    model: str | None = None


@dataclass(frozen=True)
class ScriptedFault:
    """Raise this exception (an SDK typed error) instead of answering."""

    error: BaseException


@dataclass(frozen=True)
class ScriptedHang:
    """An in-flight call that never answers: it waits until it is cancelled (K01) or times out."""


ScriptedStep = ScriptedTurn | ScriptedFault | ScriptedHang


class ScriptExhausted(AssertionError):
    """The test sent more requests than it scripted."""


class ScriptedModel:
    """`ModelAdapter` that plays `steps` in order, one per `send()`."""

    provenance: Final = Provenance.SCRIPTED

    def __init__(self, steps: Iterable[ScriptedStep]) -> None:
        self._steps = list(steps)
        self._next = 0
        #: Every request received, deep-copied, with its timeout (for request-rule tests).
        self.requests: list[dict[str, Any]] = []
        self.timeouts: list[float] = []
        #: Set while a `ScriptedHang` step is in flight.
        self.in_flight = asyncio.Event()
        self.cancelled_calls = 0

    @property
    def remaining(self) -> int:
        return len(self._steps) - self._next

    async def send(
        self, params: Mapping[str, Any], *, cancel: CancellationToken, timeout_seconds: float
    ) -> Any:
        self.requests.append(copy.deepcopy(dict(params)))
        self.timeouts.append(timeout_seconds)
        if self._next >= len(self._steps):
            raise ScriptExhausted(f"request {self._next + 1} has no scripted step")
        step = self._steps[self._next]
        self._next += 1
        if isinstance(step, ScriptedFault):
            raise step.error
        if isinstance(step, ScriptedHang):
            self.in_flight.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                self.cancelled_calls += 1
                raise
            finally:
                self.in_flight.clear()
        return self._message(step, str(params.get("model", "")))

    def _message(self, turn: ScriptedTurn, requested: str) -> Message:
        usage = dict(turn.usage)
        created = int(usage.get("cache_creation_input_tokens") or 0)
        usage.setdefault(
            "cache_creation",
            {"ephemeral_5m_input_tokens": created, "ephemeral_1h_input_tokens": 0},
        )
        stop_details = None
        if turn.stop_reason == "refusal":
            stop_details = {
                "type": "refusal",
                "category": turn.refusal_category,
                "explanation": None,
            }
        payload = {
            "id": f"msg_scripted_{self._next}",
            "type": "message",
            "role": "assistant",
            "model": turn.model
            or SCRIPTED_MODEL_NAMES.get(requested, SCRIPTED_MODEL_FALLBACK_NAME),
            "content": [dict(block) for block in turn.content],
            "stop_reason": turn.stop_reason,
            "stop_details": stop_details,
            "usage": usage,
        }
        try:
            message = Message.model_validate(payload)
        except Exception:
            # An unknown stop reason or category is played as the API would send it: unvalidated.
            message = Message.model_construct(**payload)
        message._request_id = f"scripted-req-{self._next}"
        return message


# --- SDK typed errors, as the SDK raises them (C-LQ-8; REG C4) ------------------------------

_STATUS_ERRORS: Final[Mapping[int, type[anthropic.APIStatusError]]] = {
    400: anthropic.BadRequestError,
    401: anthropic.AuthenticationError,
    402: anthropic.PaymentRequiredError,
    403: anthropic.PermissionDeniedError,
    404: anthropic.NotFoundError,
    408: anthropic.RequestTimeoutError,
    409: anthropic.ConflictError,
    413: anthropic.ContentTooLargeError,
    422: anthropic.UnprocessableEntityError,
    429: anthropic.RateLimitError,
    500: anthropic.InternalServerError,
    503: anthropic.ServiceUnavailableError,
    504: anthropic.GatewayTimeoutError,
    529: anthropic.OverloadedError,
}


def _request() -> httpx2.Request:
    return httpx2.Request("POST", _MESSAGES_URL)


def api_status_error(
    status: int,
    *,
    error_type: str,
    message: str = "scripted error",
    error_code: str | None = None,
    retry_after: str | None = None,
    should_retry: str | None = None,
    request_id: str | None = "scripted-req-error",
) -> anthropic.APIStatusError:
    """An SDK status error with the documented body shape (12 §5). Status 200 builds a
    mid-stream error, which the SDK raises as a plain `APIStatusError`."""
    headers = {}
    if retry_after is not None:
        headers["retry-after"] = retry_after
    if should_retry is not None:
        headers["x-should-retry"] = should_retry
    if request_id is not None:
        headers["request-id"] = request_id
    error: dict[str, Any] = {"type": error_type, "message": message}
    if error_code is not None:
        error["details"] = {"error_code": error_code}
    body = {"type": "error", "error": error, "request_id": request_id}
    response = httpx2.Response(status, headers=headers, request=_request())
    cls = _STATUS_ERRORS.get(status)
    if cls is None:
        cls = anthropic.InternalServerError if status >= 500 else anthropic.APIStatusError
    return cls(f"Error code: {status}", response=response, body=body)


def connection_error() -> anthropic.APIConnectionError:
    return anthropic.APIConnectionError(request=_request())


def timeout_error() -> anthropic.APITimeoutError:
    return anthropic.APITimeoutError(request=_request())


def transport_error() -> httpx2.TransportError:
    """A connection dropped mid-stream, as the SDK's HTTP library raises it (12 §5)."""
    return httpx2.ReadError("scripted connection drop", request=_request())
