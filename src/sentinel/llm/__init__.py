# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The model client (P2-04): routing, the single retry layer, cost accounting and reservations,
caching layout, and the scripted model for tests.

Modules:
- `client`: `ModelClient`, the `LlmClient` of one run (13 §4 P2-04).
- `adapter`: `AnthropicAdapter`, the SDK behind the one-method seam (L34, L39, L40).
- `budget`: `SpendLedger`, the `BudgetGuard` with run, data-directory day, host-day and lifetime
  totals under one lock (L33, L35, L36, L46; 14 L181, L194), and `clear_budget_stop`.
- `records`: the file-locked host-wide records (state and cache directories).
- `errors`: the L37 error classes and backoff.
- `pricing`: 12 §1 prices, the 12 §6 cost formula and the L33 worst case.
- `request`: routing, the request builder, the prompt hash and the input bound.
- `scripted`: the scripted model and SDK-error builders, for tests only (05 §1 rule 3).

The orchestrator builds one `ModelClient` per run with `build_model_client`; the scripted model
reaches it only through `create_run(..., model_adapter=...)` (14 L178).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sentinel.domain.budget import ModelCallGate
from sentinel.domain.common import Provenance
from sentinel.domain.events import EventSink
from sentinel.domain.llm import ModelAdapter
from sentinel.llm.adapter import AdapterConfigError, AnthropicAdapter, ApiKeyMissing
from sentinel.llm.budget import SpendLedger, clear_budget_stop
from sentinel.llm.client import ModelClient
from sentinel.llm.request import LlmRequestError

__all__ = [
    "AdapterConfigError",
    "AnthropicAdapter",
    "ApiKeyMissing",
    "LlmRequestError",
    "ModelClient",
    "SpendLedger",
    "build_model_client",
    "clear_budget_stop",
]


def build_model_client(
    settings: Any,
    profile_name: str,
    *,
    gate: ModelCallGate,
    budget: SpendLedger,
    sink: EventSink,
    model_adapter: ModelAdapter | None = None,
    wall_remaining: Callable[[str], float | None] | None = None,
    on_ramp_limit: Callable[[], None] | None = None,
) -> ModelClient:
    """The client of one run. Without `model_adapter` it is live and needs the key in `.env`
    (raises `ApiKeyMissing` otherwise; no other credential is tried, L34). An injected adapter
    must declare itself scripted (13 §2 L48; `seams.run_provenance`)."""
    if model_adapter is None:
        adapter: ModelAdapter = AnthropicAdapter.from_settings(settings)
    else:
        if model_adapter.provenance is not Provenance.SCRIPTED:
            raise ValueError("an injected model adapter must declare itself scripted")
        adapter = model_adapter
    return ModelClient(
        profile=settings.profile(profile_name),
        llm_settings=settings.llm,
        adapter=adapter,
        gate=gate,
        budget=budget,
        sink=sink,
        wall_remaining=wall_remaining,
        on_ramp_limit=on_ramp_limit,
    )
