# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-19: the `judge` profile: Haiku triage, Sonnet reproducer and fixer, Opus V6, low caps.

Sources: 13 §4 P2-19 (with its D19/L194 addition); 13 §2 L33, L41, L44, L45; 03 §7, §11; 09 §3;
05 §4 row 14, §5a BUD-01; 14 L194 item 4.

Offline only: the committed `sentinel.toml`, the scripted model and test-owned temporary state,
cache and data directories. No cost figure is claimed here: P5-01 measures the profile's cost.
Every amount below is computed from the configured caps and the 12 §1 price table, never
written down as a result.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from llm_fakes import CONFIG_FILE, FakeGate, RecordingSink, make_ledger, make_settings

from sentinel.config import ConfigError, LlmSettings, Settings, load_settings
from sentinel.domain.common import LIFETIME_CAP_USD, new_ulid
from sentinel.domain.events import EventType
from sentinel.domain.llm import ErrorClass, LlmCallRequest, Role, StopReason
from sentinel.domain.run import CancellationToken, RunState
from sentinel.domain.tools import TOOL_INPUTS, api_input_schema
from sentinel.llm.client import ModelClient
from sentinel.llm.pricing import TOOL_USE_SYSTEM_PROMPT_TOKENS, worst_case_usd
from sentinel.llm.request import build_params, request_bytes, route_for
from sentinel.llm.scripted import ScriptedModel, ScriptedTurn
from sentinel.wiring import open_state_store

D = Decimal
ANTHROPIC_IDS = {"claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"}
SAMPLING_KEYS = frozenset({"temperature", "top_p", "top_k"})

#: The brief's table (13 §4 P2-19 item 5; L44; 09 §3): model, effort, fallback (L41), max_tokens.
EXPECTED_JUDGE = {
    "triage": ("claude-haiku-5-5", "low", "claude-sonnet-5-5", 4096),
    "reproducer": ("claude-sonnet-5-5", "medium", "claude-opus-5-5", 8192),
    "fixer": ("claude-sonnet-5-5", "medium", "claude-opus-5-5", 8192),
    "v6a": ("claude-opus-5-5", "medium", "claude-sonnet-5-5", 6144),
    "v6b": ("claude-opus-5-5", "low", "claude-sonnet-5-5", 2048),
}
EXPECTED_RUN_USD = D("1.50")
EXPECTED_DAY_USD = D("15")
#: The `default` caps the judge caps must sit below (03 §7).
DEFAULT_RUN_USD = D("2")
DEFAULT_DAY_USD = D("40")


def _judge(tmp_path: Path) -> tuple[Settings, Any]:
    settings = make_settings(tmp_path)
    return settings, settings.profile("judge")


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for item in value.values() for k in _keys(item)}
    if isinstance(value, list):
        return {k for item in value for k in _keys(item)}
    return set()


# --- The resolved table -------------------------------------------------------------------------


def test_judge_resolves_every_role_and_prints_the_table(tmp_path: Path) -> None:
    _, judge = _judge(tmp_path)
    lines = ["resolved judge profile (sentinel.toml):"]
    for role in Role:
        route = route_for(judge, role)
        resolved = (route.model, route.effort, route.fallback, route.max_tokens)
        assert resolved == EXPECTED_JUDGE[role.value], role
        assert route.timeout_s == 600.0  # L40: the per-attempt timeout
        assert route.model in ANTHROPIC_IDS and route.fallback in ANTHROPIC_IDS
        lines.append(
            f"  {role.value:<10} model {route.model:<17} effort {route.effort:<6} "
            f"fallback {route.fallback:<17} max_tokens {route.max_tokens}"
        )
    assert judge.run_usd == EXPECTED_RUN_USD and judge.day_usd == EXPECTED_DAY_USD
    lines.append(f"  caps: run_usd {judge.run_usd}, day_usd {judge.day_usd}")
    print("\n".join(lines))


@pytest.mark.asyncio
@pytest.mark.parametrize("role", list(Role))
async def test_judge_requests_follow_the_rules_for_every_role(tmp_path: Path, role: Role) -> None:
    settings, judge = _judge(tmp_path)
    sink = RecordingSink()
    ledger = make_ledger(settings, sink=sink)
    run_id = new_ulid()
    ledger.register_run(run_id, run_usd=judge.run_usd, day_usd=judge.day_usd)
    model = ScriptedModel([ScriptedTurn(content=({"type": "text", "text": "ok"},))])
    client = ModelClient(
        profile=judge,
        llm_settings=settings.llm,
        adapter=model,
        gate=FakeGate(ledger, sink),
        budget=ledger,
        sink=sink,
    )
    result = await client.call(
        _first_call(role, run_id, system_bytes=2048), cancel=CancellationToken()
    )
    assert result.error_class is None and result.model.startswith("scripted-")
    (params,) = model.requests
    expected_model, effort, _, max_tokens = EXPECTED_JUDGE[role.value]
    assert params["model"] == expected_model and params["max_tokens"] == max_tokens
    assert params["output_config"]["effort"] == effort
    assert params["thinking"] == {"type": "adaptive"}
    assert not SAMPLING_KEYS & _keys(params)
    if role in (Role.REPRODUCER, Role.FIXER):
        assert params["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True}
        assert "format" not in params["output_config"]
    else:
        assert "tools" not in params and "format" in params["output_config"]


def test_judge_cannot_name_the_scripted_model(tmp_path: Path) -> None:
    text = CONFIG_FILE.read_text(encoding="utf-8")
    head, judge_part = text.split("[profiles.judge.fixer]", 1)
    judge_part = judge_part.replace('model = "claude-sonnet-5-5"', 'model = "scripted-sonnet"', 1)
    path = tmp_path / "sentinel-judge-scripted.toml"
    path.write_text(head + "[profiles.judge.fixer]" + judge_part, encoding="utf-8")
    with pytest.raises(ConfigError, match="model"):
        load_settings(tmp_path, config_file=path, environ={"HOME": str(tmp_path)})


# --- Caps -------------------------------------------------------------------------------------


def test_judge_caps_sit_below_default_and_no_cap_exceeds_the_lifetime_cap(tmp_path: Path) -> None:
    settings, judge = _judge(tmp_path)
    default = settings.profile("default")
    assert (default.run_usd, default.day_usd) == (DEFAULT_RUN_USD, DEFAULT_DAY_USD)
    assert judge.run_usd < default.run_usd and judge.day_usd < default.day_usd
    # 14 L194 item 4: no profile's per-run or daily cap exceeds the lifetime cap.
    assert settings.budget.lifetime_usd <= LIFETIME_CAP_USD
    for name, profile in settings.profiles.items():
        assert profile.run_usd <= profile.day_usd <= settings.budget.lifetime_usd, name


# --- Reservations fit (L33) ----------------------------------------------------------------------

#: Generous first-call sizes, chosen above what any first call can carry:
#: - system prompt: 32 KiB of role text and repository facts (09 §9);
#: - triage user turn: the intake maximum (`intake.max_text_chars`), every character 4 bytes in
#:   UTF-8 (the byte bound of L33 counts bytes, not tokens);
#: - reproducer and fixer: the real strict tool schemas of the state, plus an 8 KiB goal turn;
#: - V6a and V6b: a 64 KiB diff and summary, far above POL-08's 5 files / 120 changed lines.
SYSTEM_BYTES = 32 * 1024
FOUR_BYTE_CHAR = "\U0001d538"  # 4 bytes in UTF-8


def _tools(state: RunState) -> tuple[dict[str, Any], ...]:
    return tuple(
        {
            "name": name.value,
            "description": f"The {name.value} tool. " * 12,
            "strict": True,
            "input_schema": api_input_schema(model),
        }
        for (tool_state, name), model in sorted(TOOL_INPUTS.items(), key=lambda kv: kv[0][1].value)
        if tool_state is state
    )


def _first_call(
    role: Role, run_id: str, *, system_bytes: int = SYSTEM_BYTES, user_text: str | None = None
) -> LlmCallRequest:
    loop = role in (Role.REPRODUCER, Role.FIXER)
    state = {
        Role.TRIAGE: RunState.TRIAGING,
        Role.REPRODUCER: RunState.REPRODUCING,
        Role.FIXER: RunState.FIXING,
        Role.V6A: RunState.VERIFYING,
        Role.V6B: RunState.VERIFYING,
    }[role]
    if user_text is None:
        user_text = "g" * (8 * 1024) if loop else "d" * (64 * 1024)
    return LlmCallRequest(
        run_id=run_id,
        state=state,
        role=role,
        prompt_id=f"{role.value}@1",
        system="s" * system_bytes,
        messages=({"role": "user", "content": user_text},),
        tools=_tools(state) if loop else (),
        output_format=None
        if loop
        else {
            "type": "json_schema",
            "schema": {
                "type": "object",
                "properties": {"verdict": {"type": "string"}},
                "required": ["verdict"],
                "additionalProperties": False,
            },
        },
    )


def _first_call_worst_case(
    request: LlmCallRequest, model: str, effort: str, max_tokens: int
) -> Decimal:
    params = build_params(request, model=model, effort=effort, max_tokens=max_tokens)
    bound = request_bytes(params) + (TOOL_USE_SYSTEM_PROMPT_TOKENS if params.get("tools") else 0)
    return worst_case_usd(model, bound, max_tokens)


def test_judge_first_call_of_every_role_fits_the_run_cap(tmp_path: Path) -> None:
    settings, judge = _judge(tmp_path)
    run_id = new_ulid()
    for role in Role:
        route = route_for(judge, role)
        if role is Role.TRIAGE:
            # The largest work item intake accepts, in 4-byte characters: the primary fits.
            request = _first_call(
                role, run_id, user_text=FOUR_BYTE_CHAR * settings.intake.max_text_chars
            )
        else:
            request = _first_call(role, run_id)
        primary = _first_call_worst_case(request, route.model, route.effort, route.max_tokens)
        assert primary < judge.run_usd, role
    for role in Role:
        # The L41 fallback of the same first call fits too, at the intake maximum in ASCII.
        route = route_for(judge, role)
        text = "a" * settings.intake.max_text_chars if role is Role.TRIAGE else None
        request = _first_call(role, run_id, user_text=text)
        fallback = _first_call_worst_case(request, route.fallback, route.effort, route.max_tokens)
        assert fallback < judge.run_usd, role


# --- Scripted conversations through the client and the ledger ----------------------------------

TOOL_RESULT_BYTES = 12 * 1024  # one repo_read of a few hundred lines


def _client(
    settings: Settings, judge: Any, steps: list[ScriptedTurn], store: Any = None, **ledger_args: Any
):
    sink = RecordingSink()
    ledger = make_ledger(settings, store, sink, **ledger_args)
    gate = FakeGate(ledger, sink)
    client = ModelClient(
        profile=judge,
        llm_settings=LlmSettings(max_retries=3, backoff_initial_s=0.001, backoff_max_s=0.002),
        adapter=ScriptedModel(steps),
        gate=gate,
        budget=ledger,
        sink=sink,
    )
    return client, ledger, gate, sink


def _turn(n: int) -> tuple[dict[str, Any], dict[str, Any]]:
    tool_use_id = f"toolu_{n:03d}"
    assistant = {
        "role": "assistant",
        "content": [
            {"type": "thinking", "thinking": "", "signature": f"sig{n:03d}"},
            {
                "type": "tool_use",
                "id": tool_use_id,
                "name": "repo_read",
                "input": {"path": f"src/module_{n}.py"},
            },
        ],
    }
    result = {
        "role": "user",
        "content": [
            {"type": "tool_result", "tool_use_id": tool_use_id, "content": "x" * TOOL_RESULT_BYTES}
        ],
    }
    return assistant, result


async def _run_conversation(client: ModelClient, first: LlmCallRequest, turns: int) -> list[Any]:
    results = []
    request = first
    token = CancellationToken()
    for n in range(1, turns + 1):
        result = await client.call(request, cancel=token)
        results.append(result)
        if result.error_class is not None:
            break
        request = request.model_copy(update={"messages": request.messages + _turn(n)})
    return results


def _growing_usage(turns: int, base: int, per_turn: int, output: int) -> list[ScriptedTurn]:
    """Usage that grows with the history: turn n reads turn n-1's prompt from the cache and
    writes the new part (09 §9)."""
    steps = []
    previous = 0
    for n in range(1, turns + 1):
        total = base + (n - 1) * per_turn
        steps.append(
            ScriptedTurn(
                content=(
                    {
                        "type": "tool_use",
                        "id": f"toolu_{n:03d}",
                        "name": "repo_read",
                        "input": {"path": "a.py"},
                    },
                ),
                stop_reason="tool_use",
                usage={
                    "input_tokens": 50,
                    "output_tokens": output,
                    "cache_creation_input_tokens": total - previous - 50,
                    "cache_read_input_tokens": previous,
                },
            )
        )
        previous = total - 50
    return steps


@pytest.mark.asyncio
async def test_judge_twenty_turn_fixer_conversation_keeps_every_reservation_under_the_cap(
    tmp_path: Path,
) -> None:
    settings, judge = _judge(tmp_path)
    route = route_for(judge, Role.FIXER)
    # About 4 bytes per token: each turn adds a 12 KiB tool result, about 3K tokens.
    steps = _growing_usage(20, base=12_000, per_turn=3_200, output=600)
    client, ledger, gate, sink = _client(settings, judge, steps)
    run_id = new_ulid()
    ledger.register_run(run_id, run_usd=judge.run_usd, day_usd=judge.day_usd)
    first = _first_call(
        Role.FIXER, run_id, system_bytes=24 * 1024, user_text="Fix the reported bug."
    )
    results = await _run_conversation(client, first, 20)
    assert len(results) == 20
    assert all(r.error_class is None and r.stop_reason is StopReason.TOOL_USE for r in results)
    reservations = [attempt.worst_case_usd for attempt in gate.attempts]
    assert len(reservations) == 20
    assert all(amount < judge.run_usd for amount in reservations)
    assert ledger.run_settled(run_id) <= judge.run_usd
    assert sink.of_type(EventType.BUDGET_EXCEEDED) == []
    # L33 at work: turn 20 is bounded by turn 19's exact usage plus the new bytes, which is
    # below the whole-request byte bound a first call would use.
    last = first.model_copy(
        update={"messages": first.messages + tuple(m for n in range(1, 20) for m in _turn(n))}
    )
    whole = _first_call_worst_case(last, route.model, route.effort, route.max_tokens)
    assert reservations[-1] < whole


#: Expensive turns: 60K uncached input tokens and 8K output tokens each.
HEAVY = {
    "input_tokens": 60_000,
    "output_tokens": 8_000,
    "cache_creation_input_tokens": 0,
    "cache_read_input_tokens": 0,
}


def _heavy(turns: int) -> list[ScriptedTurn]:
    return [
        ScriptedTurn(
            content=(
                {
                    "type": "tool_use",
                    "id": f"toolu_{n:03d}",
                    "name": "repo_read",
                    "input": {"path": "a.py"},
                },
            ),
            stop_reason="tool_use",
            usage=dict(HEAVY),
        )
        for n in range(1, turns + 1)
    ]


@pytest.mark.asyncio
async def test_judge_run_crossing_the_run_cap_ends_budget_exhausted(tmp_path: Path) -> None:
    settings, judge = _judge(tmp_path)
    store = open_state_store(settings)  # P2-03's StateStore in the test's own data directory
    client, ledger, gate, sink = _client(settings, judge, _heavy(30), store)
    run_id = new_ulid()
    ledger.register_run(run_id, run_usd=judge.run_usd, day_usd=judge.day_usd)
    first = _first_call(Role.FIXER, run_id, system_bytes=4096, user_text="Fix the reported bug.")
    results = await _run_conversation(client, first, 30)
    assert results[-1].error_class is ErrorClass.BUDGET_STOP  # P2-08 maps it to BUDGET_EXHAUSTED
    assert all(r.error_class is None for r in results[:-1]) and len(results) > 1
    (exceeded,) = sink.payloads(EventType.BUDGET_EXCEEDED)
    assert exceeded.refusal.value == "run_usd"
    assert ledger.run_settled(run_id) <= judge.run_usd
    assert ledger.run_settled(run_id) + exceeded.requested_usd > judge.run_usd  # it would cross
    assert store.read_budget_stop() is None  # a run cap is not the global stop


@pytest.mark.asyncio
async def test_judge_run_crossing_the_daily_cap_ends_budget_exhausted(tmp_path: Path) -> None:
    settings, judge = _judge(tmp_path)
    store = open_state_store(settings)
    now = datetime(2026, 11, 27, 20, 0, tzinfo=UTC)  # a fixed clock: no midnight race
    client, ledger, gate, sink = _client(settings, judge, _heavy(30), store, clock=lambda: now)
    # Earlier runs today, settled through the StateStore as P2-03 persists them.
    store.add_day_spend(now.date(), judge.day_usd - D("0.90"))
    run_id = new_ulid()
    ledger.register_run(run_id, run_usd=judge.run_usd, day_usd=judge.day_usd)
    first = _first_call(Role.FIXER, run_id, system_bytes=4096, user_text="Fix the reported bug.")
    results = await _run_conversation(client, first, 30)
    assert results[-1].error_class is ErrorClass.BUDGET_STOP  # P2-08 maps it to BUDGET_EXHAUSTED
    assert all(r.error_class is None for r in results[:-1]) and len(results) > 1
    (exceeded,) = sink.payloads(EventType.BUDGET_EXCEEDED)
    assert exceeded.refusal.value == "day"
    day_total = open_state_store(settings).read_day_spend(now.date()).usd
    assert day_total <= judge.day_usd
    assert day_total + exceeded.requested_usd > judge.day_usd  # the refused call would cross it
    assert ledger.run_settled(run_id) <= judge.run_usd  # the run cap held too
