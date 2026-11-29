# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The model client with the scripted model: request rules, routing and fallback, the retry
layer, spend stops, refusals and stop reasons, cost, reservations (BUD-01 client part), caching
layout, cancellation (feeds K01), events, labels and fail-closed audit.

Offline: the scripted model and SDK typed errors only (05 §1 rule 3; REG C4; C-LQ-8).
"""

from __future__ import annotations

import asyncio
import json
import threading
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from llm_fakes import (
    FakeGate,
    MemoryStateStore,
    RecordingSink,
    make_ledger,
    make_request,
    make_settings,
    strict_tool,
)

from sentinel.config import LlmSettings, ProfileSettings
from sentinel.domain.common import Provenance, new_ulid
from sentinel.domain.events import EventType
from sentinel.domain.llm import ErrorClass, LlmCallRequest, RefusalCategory, Role, StopReason
from sentinel.domain.run import BudgetStopCause, CancellationToken, RunState
from sentinel.llm.client import ModelClient
from sentinel.llm.pricing import UsageCounts, cost_usd, worst_case_usd
from sentinel.llm.request import (
    LlmRequestError,
    build_params,
    json_bytes,
    render_prefix,
    request_bytes,
)
from sentinel.llm.scripted import (
    ScriptedFault,
    ScriptedHang,
    ScriptedModel,
    ScriptedStep,
    ScriptedTurn,
    api_status_error,
    connection_error,
    transport_error,
)

D = Decimal
#: Never sent (REG C11): the current API version returns 400 for any of them.
SAMPLING_KEYS = frozenset({"temperature", "top_p", "top_k"})
pytestmark = pytest.mark.asyncio

TEXT = ({"type": "text", "text": "Done."},)
TOOL_CALL = (
    {"type": "thinking", "thinking": "", "signature": "c2lnbmF0dXJl"},
    {"type": "tool_use", "id": "toolu_01", "name": "finish_state", "input": {"summary": "ok"}},
)


class Sleeper:
    """Records each backoff delay and returns at once."""

    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)
        await asyncio.sleep(0)


@dataclass
class Rig:
    client: ModelClient
    adapter: ScriptedModel
    sink: RecordingSink
    store: MemoryStateStore
    ledger: Any
    gate: FakeGate
    sleeper: Sleeper
    run_id: str
    settings: Any
    token: CancellationToken = field(default_factory=CancellationToken)

    async def call(self, request: LlmCallRequest | None = None, role: Role = Role.FIXER):
        request = request or make_request(role, run_id=self.run_id)
        return await self.client.call(request, cancel=self.token)


def rig(
    tmp_path: Path,
    steps: list[ScriptedStep],
    *,
    profile: str = "judge",
    run_usd: Decimal | None = None,
    day_usd: Decimal | None = None,
    profile_override: Any = None,
    adapter: ScriptedModel | None = None,
) -> Rig:
    settings = make_settings(tmp_path)
    store = MemoryStateStore()
    sink = RecordingSink()
    ledger = make_ledger(settings, store, sink)
    token = CancellationToken()
    gate = FakeGate(ledger, sink, token=token)
    caps = settings.profile(profile)
    run_id = new_ulid()
    ledger.register_run(run_id, run_usd=run_usd or caps.run_usd, day_usd=day_usd or caps.day_usd)
    model = adapter or ScriptedModel(steps)
    sleeper = Sleeper()
    client = ModelClient(
        profile=profile_override or caps,
        llm_settings=LlmSettings(max_retries=3, backoff_initial_s=0.001, backoff_max_s=0.002),
        adapter=model,
        gate=gate,
        budget=ledger,
        sink=sink,
        sleep=sleeper,
    )
    return Rig(client, model, sink, store, ledger, gate, sleeper, run_id, settings, token)


def _usage(inp: int = 1000, out: int = 100, write: int = 0, read: int = 0) -> dict[str, int]:
    return {
        "input_tokens": inp,
        "output_tokens": out,
        "cache_creation_input_tokens": write,
        "cache_read_input_tokens": read,
    }


# --- Request rules (REG C9-C11, O3; 09 §3) ------------------------------------------------------

EXPECTED_ROUTES = {
    # profile, role: model, effort, max_tokens (sentinel.toml; 09 §3)
    ("default", Role.TRIAGE): ("claude-haiku-5-5", "low", 4096),
    ("default", Role.REPRODUCER): ("claude-sonnet-5-5", "medium", 8192),
    ("default", Role.FIXER): ("claude-sonnet-5-5", "medium", 8192),
    ("default", Role.V6A): ("claude-opus-5-5", "medium", 6144),
    ("default", Role.V6B): ("claude-opus-5-5", "low", 2048),
    ("judge", Role.TRIAGE): ("claude-haiku-5-5", "low", 4096),
    ("judge", Role.REPRODUCER): ("claude-sonnet-5-5", "medium", 8192),
    ("judge", Role.FIXER): ("claude-sonnet-5-5", "medium", 8192),
    ("judge", Role.V6A): ("claude-opus-5-5", "medium", 6144),
    ("judge", Role.V6B): ("claude-opus-5-5", "low", 2048),
}


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for item in value.values() for k in _keys(item)}
    if isinstance(value, list):
        return {k for item in value for k in _keys(item)}
    return set()


@pytest.mark.parametrize(("profile", "role"), sorted(EXPECTED_ROUTES, key=str))
async def test_request_rules_for_every_role_and_profile(
    tmp_path: Path, profile: str, role: Role
) -> None:
    r = rig(tmp_path, [ScriptedTurn(content=TEXT)], profile=profile)
    result = await r.call(role=role)
    assert result.error_class is None
    (params,) = r.adapter.requests
    model, effort, max_tokens = EXPECTED_ROUTES[(profile, role)]
    assert params["model"] == model
    assert params["max_tokens"] == max_tokens
    assert params["output_config"]["effort"] == effort
    assert params["thinking"] == {"type": "adaptive"}
    assert not SAMPLING_KEYS & _keys(params)
    assert r.adapter.timeouts == [600.0]
    if role in (Role.REPRODUCER, Role.FIXER):
        assert params["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True}
        assert params["tools"] and all(tool["strict"] is True for tool in params["tools"])
        assert "format" not in params["output_config"]
    else:
        assert "tools" not in params and "tool_choice" not in params
        assert params["output_config"]["format"]["type"] == "json_schema"
    assert set(params) <= {
        "model",
        "max_tokens",
        "system",
        "messages",
        "thinking",
        "output_config",
        "cache_control",
        "tools",
        "tool_choice",
    }


async def test_request_shape_is_refused_before_any_spend(tmp_path: Path) -> None:
    r = rig(tmp_path, [])
    base = make_request(Role.FIXER, run_id=r.run_id)
    bad = [
        base.model_copy(update={"tools": ()}),
        make_request(Role.TRIAGE, run_id=r.run_id).model_copy(update={"output_format": None}),
        base.model_copy(update={"tools": ({**strict_tool(), "strict": False},)}),
        base.model_copy(update={"tools": ({**strict_tool(), "type": "web_search_20260209"},)}),
        base.model_copy(update={"messages": ({"role": "assistant", "content": "hi"},)}),
    ]
    for request in bad:
        with pytest.raises(LlmRequestError):
            await r.client.call(request, cancel=r.token)
    assert r.adapter.requests == [] and r.gate.attempts == []


# --- Caching layout (12 §2; 09 §9) -------------------------------------------------------------


async def test_two_renders_are_byte_identical_up_to_the_breakpoint() -> None:
    first = make_request(Role.FIXER)
    later = first.model_copy(
        update={
            "messages": first.messages
            + (
                {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "t1",
                            "name": "finish_state",
                            "input": {"z": 1, "a": 2},
                        }
                    ],
                },
                {
                    "role": "user",
                    "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}],
                },
            )
        }
    )
    reordered_tools = first.model_copy(
        update={"tools": (dict(reversed(list(strict_tool().items()))),)}
    )
    p1 = build_params(first, model="claude-sonnet-5-5", effort="medium", max_tokens=8192)
    p2 = build_params(later, model="claude-sonnet-5-5", effort="medium", max_tokens=8192)
    p3 = build_params(reordered_tools, model="claude-sonnet-5-5", effort="medium", max_tokens=8192)
    assert render_prefix(p1) == render_prefix(p2) == render_prefix(p3)
    # The earlier messages render byte-identically too (append-only history, L43).
    assert json.dumps(p2["messages"][: len(p1["messages"])]) == json.dumps(p1["messages"])
    # tool_use inputs are serialised deterministically.
    assert list(p2["messages"][1]["content"][0]["input"]) == ["a", "z"]
    # Exactly two breakpoint slots: the end of the system prompt and top-level automatic.
    assert p1["system"][-1]["cache_control"] == {"type": "ephemeral"}
    assert p1["cache_control"] == {"type": "ephemeral"}
    assert json.dumps(p2).count("cache_control") == 2


async def test_turn_two_with_zero_cache_reads_is_marked(tmp_path: Path) -> None:
    r = rig(
        tmp_path,
        [
            ScriptedTurn(content=TOOL_CALL, stop_reason="tool_use", usage=_usage(write=2000)),
            ScriptedTurn(content=TEXT, usage=_usage(read=0)),
        ],
    )
    first = make_request(Role.FIXER, run_id=r.run_id)
    await r.client.call(first, cancel=r.token)
    second = first.model_copy(
        update={
            "messages": first.messages
            + (
                {"role": "assistant", "content": list(TOOL_CALL)},
                {
                    "role": "user",
                    "content": [
                        {"type": "tool_result", "tool_use_id": "toolu_01", "content": "ok"}
                    ],
                },
            )
        }
    )
    await r.client.call(second, cancel=r.token)
    assert len(r.client.cold_cache_marks) == 1
    assert "turn 2 read 0 cached tokens" in r.sink.of_type(EventType.LLM_RESPONSE)[-1].summary
    usage = r.sink.payloads(EventType.LLM_RESPONSE)[0].usage
    assert usage.cache_creation_input_tokens == 2000  # both cache fields logged per call


async def test_turn_two_with_cache_reads_is_not_marked(tmp_path: Path) -> None:
    r = rig(
        tmp_path,
        [
            ScriptedTurn(content=TOOL_CALL, stop_reason="tool_use", usage=_usage(write=2000)),
            ScriptedTurn(content=TEXT, usage=_usage(read=2000)),
        ],
    )
    first = make_request(Role.FIXER, run_id=r.run_id)
    await r.client.call(first, cancel=r.token)
    second = first.model_copy(
        update={
            "messages": first.messages
            + ({"role": "assistant", "content": "x"}, {"role": "user", "content": "y"})
        }
    )
    await r.client.call(second, cancel=r.token)
    assert r.client.cold_cache_marks == []


# --- A normal call: events, cost, label (04 §9; 12 §6; 05 §1 rule 3) ----------------------------


async def test_answered_call_events_cost_and_label(tmp_path: Path) -> None:
    usage = _usage(inp=1200, out=300, write=900, read=0)
    r = rig(tmp_path, [ScriptedTurn(content=TOOL_CALL, stop_reason="tool_use", usage=usage)])
    result = await r.call()
    assert result.error_class is None and result.stop_reason is StopReason.TOOL_USE
    assert result.content == TOOL_CALL  # content unchanged, thinking included
    expected = cost_usd("claude-sonnet-5-5", UsageCounts(1200, 900, 0, 0, 300))
    assert result.usd == expected
    assert result.attempts == 1 and not result.fallback_used
    assert result.provenance is Provenance.SCRIPTED
    assert result.model == "scripted-sonnet"
    assert result.request_id == "scripted-req-1"
    assert r.sink.types() == [
        EventType.LLM_REQUEST,
        EventType.BUDGET_UPDATE,
        EventType.LLM_RESPONSE,
        EventType.LLM_ATTEMPT,
    ]
    response = r.sink.payloads(EventType.LLM_RESPONSE)[0]
    assert response.usd == expected and response.request_id == "scripted-req-1"
    assert response.output_blob in r.sink.blobs
    update = r.sink.payloads(EventType.BUDGET_UPDATE)[0]
    assert update.settled_usd == expected and update.run_settled_usd == expected
    assert r.ledger.run_settled(r.run_id) == expected
    assert r.ledger.lifetime_total() == expected
    attempt = r.sink.payloads(EventType.LLM_ATTEMPT)[0]
    assert attempt.outcome == "ok" and not attempt.settled_at_reservation
    # Scripted events are labelled, with a model name that is never an Anthropic ID.
    for draft in r.sink.drafts:
        payload = draft.payload()
        if hasattr(payload, "provenance"):
            assert payload.provenance is Provenance.SCRIPTED
        if hasattr(payload, "model"):
            assert payload.model.startswith("scripted-")


async def test_scripted_answer_with_an_anthropic_id_is_refused(tmp_path: Path) -> None:
    r = rig(tmp_path, [ScriptedTurn(content=TEXT, model="claude-sonnet-5-5")])
    result = await r.call()
    assert result.error_class is ErrorClass.PERMANENT and result.content == ()


async def test_first_reservation_is_bounded_by_request_bytes_then_by_usage(tmp_path: Path) -> None:
    r = rig(
        tmp_path,
        [
            ScriptedTurn(
                content=TOOL_CALL, stop_reason="tool_use", usage=_usage(inp=700, write=300, read=0)
            ),
            ScriptedTurn(content=TEXT),
        ],
    )
    first = make_request(Role.FIXER, run_id=r.run_id)
    await r.client.call(first, cancel=r.token)
    added = (
        {"role": "assistant", "content": list(TOOL_CALL)},
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "toolu_01", "content": "ok"}],
        },
    )
    second = first.model_copy(update={"messages": first.messages + added})
    await r.client.call(second, cancel=r.token)
    p1 = build_params(first, model="claude-sonnet-5-5", effort="medium", max_tokens=8192)
    p2 = build_params(second, model="claude-sonnet-5-5", effort="medium", max_tokens=8192)
    bound1 = request_bytes(p1) + 286
    bound2 = 700 + 300 + json_bytes(p2["messages"][1:]) + 286
    assert r.gate.attempts[0].worst_case_usd == worst_case_usd("claude-sonnet-5-5", bound1, 8192)
    assert r.gate.attempts[1].worst_case_usd == worst_case_usd("claude-sonnet-5-5", bound2, 8192)


# --- Retry layer (05 §4 rows 7, 8; 13 §2 L36, L37, L40) -----------------------------------------


@pytest.mark.parametrize(
    ("status", "error_type"),
    [(500, "api_error"), (504, "timeout_error"), (529, "overloaded_error")],
)
async def test_transient_errors_retry_three_times_then_fail(
    tmp_path: Path, status: int, error_type: str
) -> None:
    r = rig(tmp_path, [ScriptedFault(api_status_error(status, error_type=error_type))] * 4)
    result = await r.call()
    assert result.error_class is ErrorClass.TRANSIENT and result.stop_reason is None
    assert result.attempts == 4
    attempts = r.sink.payloads(EventType.LLM_ATTEMPT)
    assert [a.attempt for a in attempts] == [1, 2, 3, 4]
    assert all(a.outcome == "error" and a.settled_at_reservation for a in attempts)
    assert all(a.http_status == status and a.usd > 0 for a in attempts)  # each attempt costed
    retries = r.sink.payloads(EventType.RETRY_SCHEDULED)
    assert [x.attempt for x in retries] == [1, 2, 3]
    assert all(x.http_status == status and x.error_type == error_type for x in retries)
    assert len(r.gate.attempts) == 4  # every attempt re-entered the gate (L36)
    assert len(r.sleeper.delays) == 3
    assert result.usd == sum(a.usd for a in attempts) == r.ledger.run_settled(r.run_id)


async def test_transient_error_then_success(tmp_path: Path) -> None:
    r = rig(
        tmp_path,
        [
            ScriptedFault(api_status_error(529, error_type="overloaded_error")),
            ScriptedFault(connection_error()),
            ScriptedFault(transport_error()),
            ScriptedTurn(content=TEXT),
        ],
    )
    result = await r.call()
    assert result.error_class is None and result.attempts == 4
    assert result.stop_reason is StopReason.END_TURN


async def test_retry_after_is_honoured(tmp_path: Path) -> None:
    r = rig(
        tmp_path,
        [
            ScriptedFault(api_status_error(429, error_type="rate_limit_error", retry_after="7")),
            ScriptedTurn(content=TEXT),
        ],
    )
    result = await r.call()
    assert result.error_class is None
    assert r.sleeper.delays == [7.0]
    assert r.sink.payloads(EventType.RETRY_SCHEDULED)[0].delay_seconds == 7.0


async def test_ramp_limit_signals_and_retries(tmp_path: Path) -> None:
    r = rig(
        tmp_path,
        [
            ScriptedFault(
                api_status_error(
                    429, error_type="rate_limit_error", error_code="ramp_limit_exceeded"
                )
            ),
            ScriptedTurn(content=TEXT),
        ],
    )
    result = await r.call()
    assert result.error_class is None and r.client.ramp_limit_signals == 1
    assert r.sink.payloads(EventType.RETRY_SCHEDULED)[0].error_class is ErrorClass.RAMP_LIMIT


@pytest.mark.parametrize(
    ("status", "error_type"),
    [
        (400, "invalid_request_error"),
        (401, "authentication_error"),
        (402, "billing_error"),
        (403, "permission_error"),
        (404, "not_found_error"),
        (413, "request_too_large"),
    ],
)
async def test_permanent_errors_are_never_retried(
    tmp_path: Path, status: int, error_type: str
) -> None:
    r = rig(
        tmp_path,
        [ScriptedFault(api_status_error(status, error_type=error_type, should_retry="true"))],
    )
    result = await r.call()
    assert result.error_class is ErrorClass.PERMANENT and result.attempts == 1
    assert r.sink.of_type(EventType.RETRY_SCHEDULED) == []


@pytest.mark.parametrize(
    ("error", "cause"),
    [
        (
            api_status_error(
                429, error_type="rate_limit_error", error_code="enforced_spend_limit_reached"
            ),
            BudgetStopCause.SPEND_LIMIT_429,
        ),
        (
            api_status_error(
                400,
                error_type="invalid_request_error",
                message="You have reached your specified API usage limits. Access resumes later.",
            ),
            BudgetStopCause.CONSOLE_LIMIT_400,
        ),
        (
            api_status_error(
                400,
                error_type="invalid_request_error",
                message="You have reached your specified workspace API usage limits.",
            ),
            BudgetStopCause.CONSOLE_LIMIT_400,
        ),
    ],
)
async def test_console_spend_stops_set_the_persisted_stop(
    tmp_path: Path, error: Exception, cause: BudgetStopCause
) -> None:
    r = rig(tmp_path, [ScriptedFault(error), ScriptedTurn(content=TEXT)])
    result = await r.call()
    assert result.error_class is ErrorClass.BUDGET_STOP and result.attempts == 1
    assert r.sink.of_type(EventType.RETRY_SCHEDULED) == []
    stop = r.store.read_budget_stop()
    assert stop is not None and stop.engaged and stop.cause is cause
    assert [p.cause for p in r.sink.payloads(EventType.BUDGET_STOP)] == [cause]
    # Every later call is refused at the gate's budget step until a human clears the stop.
    later = await r.call()
    assert later.error_class is ErrorClass.BUDGET_STOP
    assert r.adapter.remaining == 1  # nothing more was sent
    exceeded = r.sink.payloads(EventType.BUDGET_EXCEEDED)
    assert [e.refusal.value for e in exceeded] == ["budget_stop"]


async def test_tiny_budget_ends_budget_exhausted_without_sending(tmp_path: Path) -> None:
    r = rig(tmp_path, [ScriptedTurn(content=TEXT)], run_usd=D("0.001"))
    result = await r.call()
    assert result.error_class is ErrorClass.BUDGET_STOP and result.stop_reason is None
    assert r.adapter.requests == []
    (exceeded,) = r.sink.payloads(EventType.BUDGET_EXCEEDED)
    assert exceeded.refusal.value == "run_usd" and exceeded.requested_usd > D("0.001")
    assert r.store.read_budget_stop() is None  # a run cap is not a global stop


async def test_bud01_concurrent_calls_never_exceed_the_cap(tmp_path: Path) -> None:
    class HeldModel(ScriptedModel):
        def __init__(self, steps: list[ScriptedStep]) -> None:
            super().__init__(steps)
            self.release = asyncio.Event()

        async def send(self, params: Any, *, cancel: Any, timeout_seconds: float) -> Any:
            await self.release.wait()
            return await super().send(params, cancel=cancel, timeout_seconds=timeout_seconds)

    request = make_request(Role.FIXER)
    one = worst_case_usd(
        "claude-sonnet-5-5",
        request_bytes(
            build_params(request, model="claude-sonnet-5-5", effort="medium", max_tokens=8192)
        )
        + 286,
        8192,
    )
    adapter = HeldModel([ScriptedTurn(content=TEXT, usage=_usage(inp=900, out=50))] * 6)
    r = rig(tmp_path, [], run_usd=one * D("2.5"), adapter=adapter)
    request = request.model_copy(update={"run_id": r.run_id})
    tasks = [asyncio.create_task(r.client.call(request, cancel=r.token)) for _ in range(6)]
    await asyncio.sleep(0.05)
    assert r.ledger.run_reserved(r.run_id) == one * 2  # reserved under the lock before sending
    adapter.release.set()
    results = await asyncio.gather(*tasks)
    answered = [x for x in results if x.error_class is None]
    refused = [x for x in results if x.error_class is ErrorClass.BUDGET_STOP]
    assert len(answered) == 2 and len(refused) == 4
    actual = cost_usd("claude-sonnet-5-5", UsageCounts(900, 0, 0, 0, 50))
    assert r.ledger.run_settled(r.run_id) == actual * 2  # settled from usage
    assert r.ledger.run_settled(r.run_id) <= one * D("2.5")
    assert r.ledger.run_reserved(r.run_id) == 0


# --- Refusals and stop reasons (03 §5; 09 §3; 12 §4; 13 §2 L41, L50; 14 L180) ------------------


async def test_refusal_then_successful_fallback(tmp_path: Path) -> None:
    r = rig(
        tmp_path,
        [
            ScriptedTurn(
                content=({"type": "text", "text": "partial"},),
                stop_reason="refusal",
                refusal_category="cyber",
                usage=_usage(out=0),
            ),
            ScriptedTurn(content=TEXT),
        ],
    )
    result = await r.call()
    assert result.stop_reason is StopReason.END_TURN and result.fallback_used
    assert result.attempts == 2 and result.model == "scripted-opus"  # judge fixer: Sonnet -> Opus
    assert [p["model"] for p in r.adapter.requests] == ["claude-sonnet-5-5", "claude-opus-5-5"]
    refusal = r.sink.payloads(EventType.LLM_RESPONSE)[0]
    assert refusal.stop_reason is StopReason.REFUSAL
    assert refusal.refusal_category is RefusalCategory.CYBER
    assert refusal.usd == 0  # cyber before any output is not billed (12 §4)
    # The refusal's partial output is in its blob, the exact model output (04 §9; L-J7;
    # RT-REC-42; it was `[]` before), and never returned: the caller gets the fallback's answer.
    assert json.loads(r.sink.blobs[refusal.output_blob]) == [{"type": "text", "text": "partial"}]
    assert result.content == TEXT
    assert [a.fallback for a in r.sink.payloads(EventType.LLM_ATTEMPT)] == [False, True]
    assert r.gate.attempts[1].fallback


async def test_refusals_in_different_calls_never_add_up(tmp_path: Path) -> None:
    # 14 L180: each call has its own single fallback; a later call starts on the primary again.
    refuse = ScriptedTurn(stop_reason="refusal", refusal_category="cyber", usage=_usage(out=0))
    r = rig(tmp_path, [refuse, ScriptedTurn(content=TEXT), refuse, ScriptedTurn(content=TEXT)])
    first = await r.call()
    second = await r.call()
    for result in (first, second):
        assert result.stop_reason is StopReason.END_TURN and result.fallback_used
        assert result.attempts == 2
    assert [p["model"] for p in r.adapter.requests] == [
        "claude-sonnet-5-5",
        "claude-opus-5-5",
        "claude-sonnet-5-5",
        "claude-opus-5-5",
    ]


async def test_refused_fallback_is_still_refused(tmp_path: Path) -> None:
    refuse = ScriptedTurn(
        content=({"type": "text", "text": "partial"},),
        stop_reason="refusal",
        refusal_category="bio",
    )
    r = rig(tmp_path, [refuse, refuse])
    result = await r.call()
    assert result.stop_reason is StopReason.REFUSAL and result.fallback_used
    assert result.content == () and result.attempts == 2
    assert result.refusal_category is RefusalCategory.BIO
    assert result.usd > 0  # bio is billed


async def test_reasoning_extraction_gets_no_fallback(tmp_path: Path) -> None:
    r = rig(
        tmp_path,
        [
            ScriptedTurn(
                stop_reason="refusal", refusal_category="reasoning_extraction", usage=_usage(out=0)
            ),
            ScriptedTurn(content=TEXT),
        ],
    )
    result = await r.call()
    assert result.stop_reason is StopReason.REFUSAL and not result.fallback_used
    assert result.attempts == 1 and result.refusal_category is RefusalCategory.REASONING_EXTRACTION
    assert result.usd > 0  # billed before any output (12 §4)
    assert r.adapter.remaining == 1


async def test_triage_refusal_falls_back_from_haiku_to_sonnet(tmp_path: Path) -> None:
    r = rig(
        tmp_path,
        [ScriptedTurn(stop_reason="refusal", refusal_category=None), ScriptedTurn(content=TEXT)],
    )
    result = await r.call(role=Role.TRIAGE)
    assert [p["model"] for p in r.adapter.requests] == ["claude-haiku-5-5", "claude-sonnet-5-5"]
    assert result.fallback_used and result.model == "scripted-sonnet"


async def test_mid_stream_refusal_is_billed(tmp_path: Path) -> None:
    r = rig(
        tmp_path,
        [
            ScriptedTurn(stop_reason="refusal", refusal_category="cyber", usage=_usage(out=40)),
            ScriptedTurn(stop_reason="refusal", refusal_category="cyber", usage=_usage(out=0)),
        ],
    )
    result = await r.call()
    first = r.sink.payloads(EventType.LLM_RESPONSE)[0]
    assert first.usd == cost_usd("claude-sonnet-5-5", UsageCounts(1000, 0, 0, 0, 40))
    assert result.usd == first.usd  # the second (cyber, no output) is not billed


@pytest.mark.parametrize("stop", ["max_tokens", "model_context_window_exceeded", "pause_turn"])
async def test_truncated_or_paused_output_never_returns_a_tool_call(
    tmp_path: Path, stop: str
) -> None:
    r = rig(tmp_path, [ScriptedTurn(content=TOOL_CALL, stop_reason=stop)])
    result = await r.call()
    assert result.stop_reason is StopReason(stop) and result.error_class is None
    assert all(block["type"] != "tool_use" for block in result.content)
    assert result.content == TOOL_CALL[:1]
    assert result.attempts == 1  # no automatic retry with a higher limit (L50)


async def test_unknown_stop_reason_is_an_error(tmp_path: Path) -> None:
    r = rig(tmp_path, [ScriptedTurn(content=TOOL_CALL, stop_reason="something_new")])
    result = await r.call()
    assert result.error_class is ErrorClass.PERMANENT and result.content == ()
    assert result.usd > 0  # the call is still costed


# --- Cancellation and timeouts (03 §3.2 step 3; REG C12; feeds K01) ------------------------------


async def test_token_ends_an_in_flight_call_without_retry(tmp_path: Path) -> None:
    r = rig(tmp_path, [ScriptedHang(), ScriptedTurn(content=TEXT)])
    task = asyncio.create_task(r.call())
    await asyncio.wait_for(r.adapter.in_flight.wait(), timeout=5)
    threading.Thread(target=r.token.cancel, args=("kill",)).start()  # the kill thread
    result = await asyncio.wait_for(task, timeout=5)
    assert result.error_class is ErrorClass.CANCELLED and result.attempts == 1
    assert r.adapter.cancelled_calls == 1 and r.adapter.remaining == 1
    assert r.sink.of_type(EventType.RETRY_SCHEDULED) == []
    (attempt,) = r.sink.payloads(EventType.LLM_ATTEMPT)
    assert attempt.outcome == "cancelled" and attempt.settled_at_reservation
    assert r.ledger.run_settled(r.run_id) == r.gate.attempts[0].worst_case_usd  # L36


async def test_token_fired_before_the_call_sends_nothing(tmp_path: Path) -> None:
    r = rig(tmp_path, [ScriptedTurn(content=TEXT)])
    r.token.cancel("stop")
    result = await r.call()
    assert result.error_class is ErrorClass.CANCELLED
    assert r.adapter.requests == [] and r.ledger.run_settled(r.run_id) == 0


async def test_token_fired_during_backoff_stops_the_retries(tmp_path: Path) -> None:
    r = rig(tmp_path, [ScriptedFault(api_status_error(529, error_type="overloaded_error"))] * 4)

    async def cancelling_sleep(seconds: float) -> None:
        r.token.cancel("kill during backoff")
        await asyncio.sleep(10)

    r.client._sleep = cancelling_sleep  # noqa: SLF001 - test hook
    result = await asyncio.wait_for(r.call(), timeout=5)
    assert result.error_class is ErrorClass.CANCELLED and result.attempts == 1
    assert len(r.adapter.requests) == 1


async def test_attempt_timeout_is_transient_and_retried(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    judge = settings.profile("judge").model_dump()
    judge["fixer"]["timeout_s"] = 0.05
    profile = ProfileSettings.model_validate(judge, strict=False)
    r = rig(tmp_path, [ScriptedHang(), ScriptedTurn(content=TEXT)], profile_override=profile)
    result = await asyncio.wait_for(r.call(), timeout=5)
    assert result.error_class is None and result.attempts == 2
    first = r.sink.payloads(EventType.LLM_ATTEMPT)[0]
    assert first.outcome == "timeout" and first.error_class is ErrorClass.TRANSIENT
    assert r.adapter.timeouts == [0.05, 0.05]


# --- Fail-closed audit -----------------------------------------------------------------------


async def test_unpersisted_response_event_withholds_the_answer(tmp_path: Path) -> None:
    r = rig(tmp_path, [ScriptedTurn(content=TOOL_CALL, stop_reason="tool_use")])
    r.sink.fail_types.add(EventType.LLM_RESPONSE)
    result = await r.call()
    assert result.error_class is ErrorClass.PERMANENT and result.content == ()
    assert r.ledger.run_settled(r.run_id) > 0  # the spend is still counted


async def test_unpersisted_output_blob_withholds_the_answer(tmp_path: Path) -> None:
    r = rig(tmp_path, [ScriptedTurn(content=TOOL_CALL, stop_reason="tool_use")])
    r.sink.fail_blobs = True
    result = await r.call()
    assert result.error_class is ErrorClass.PERMANENT and result.content == ()
    # R2-05: the billed attempt still writes exactly one `llm.attempt`, with its cost (L36).
    (attempt,) = r.sink.payloads(EventType.LLM_ATTEMPT)
    assert attempt.outcome == "error" and attempt.error_class is ErrorClass.PERMANENT
    assert attempt.usd == r.ledger.run_settled(r.run_id) > 0
    assert not attempt.settled_at_reservation


async def test_outside_cancellation_writes_the_attempt_and_settles_in_full(tmp_path: Path) -> None:
    # R2-05: the run's task cancelled from outside (not the token) still logs the attempt.
    r = rig(tmp_path, [ScriptedHang()])
    task = asyncio.create_task(r.call())
    await asyncio.wait_for(r.adapter.in_flight.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=5)
    (attempt,) = r.sink.payloads(EventType.LLM_ATTEMPT)
    assert attempt.outcome == "cancelled" and attempt.error_class is ErrorClass.CANCELLED
    assert attempt.settled_at_reservation
    assert attempt.usd == r.gate.attempts[0].worst_case_usd == r.ledger.run_settled(r.run_id)


async def test_gate_failure_sends_nothing(tmp_path: Path) -> None:
    r = rig(tmp_path, [ScriptedTurn(content=TEXT)])

    def broken(attempt: Any) -> Any:
        raise RuntimeError("gate down")

    r.gate.admit_model_attempt = broken  # type: ignore[method-assign]
    result = await r.call()
    assert result.error_class is ErrorClass.PERMANENT and r.adapter.requests == []


async def test_state_is_carried_on_every_event(tmp_path: Path) -> None:
    r = rig(tmp_path, [ScriptedTurn(content=TEXT)])
    request = make_request(Role.REPRODUCER, run_id=r.run_id, state=RunState.REPRODUCING)
    await r.client.call(request, cancel=r.token)
    assert {d.state for d in r.sink.drafts} == {RunState.REPRODUCING}
    assert {d.run_id for d in r.sink.drafts} == {r.run_id}


# --- P3-INT: refusal categories and the output blob on the result (P3-LC items 6, 7; P3-06a M6) ---


async def test_p3int_result_carries_refusal_categories_primary_first_and_output_blob(
    tmp_path: Path,
) -> None:
    refuse = ScriptedTurn(stop_reason="refusal", refusal_category="cyber", usage=_usage(out=0))
    r = rig(tmp_path, [refuse, ScriptedTurn(content=TEXT)])
    result = await r.call()
    assert result.stop_reason is StopReason.END_TURN and result.fallback_used
    assert result.refusal_categories == (RefusalCategory.CYBER,)
    responses = r.sink.payloads(EventType.LLM_RESPONSE)
    assert result.output_blob == responses[-1].output_blob  # the answer the model gave
    assert json.loads(r.sink.blobs[result.output_blob]) == list(TEXT)


async def test_p3int_two_refusals_and_a_null_category(tmp_path: Path) -> None:
    for name in ("a", "b", "c"):
        (tmp_path / name).mkdir()
    bio = ScriptedTurn(stop_reason="refusal", refusal_category="bio")
    both = await rig(tmp_path / "a", [bio, bio]).call()
    assert both.stop_reason is StopReason.REFUSAL
    assert both.refusal_categories == (RefusalCategory.BIO, RefusalCategory.BIO)
    null = ScriptedTurn(stop_reason="refusal", refusal_category=None, usage=_usage(out=0))
    plain = await rig(tmp_path / "b", [null, ScriptedTurn(content=TEXT)]).call()
    assert plain.fallback_used and plain.refusal_categories == ()  # a null category adds none
    clean = await rig(tmp_path / "c", [ScriptedTurn(content=TEXT)]).call()
    assert clean.refusal_categories == () and clean.output_blob is not None
