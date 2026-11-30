# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Decision L285, the model client with a model the operator declared: the cost limits must
never count too little for it.

These cases come from the independent review of the first version of L285, which found three
ways a declared model could be under-counted: a reservation below what the call can cost, an
endpoint that reports no input tokens, and Anthropic's "a refusal before any output is not
billed" rule applied to another endpoint. No call leaves the process: the adapter is a fake
whose provenance is `live`, as the reviewer's probe used."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from llm_fakes import FakeGate, MemoryStateStore, RecordingSink, make_ledger, make_request

from sentinel.config import LlmSettings, Settings, load_settings
from sentinel.domain.common import Provenance, new_ulid
from sentinel.domain.events import EventType
from sentinel.domain.llm import Role
from sentinel.domain.run import CancellationToken
from sentinel.llm import pricing
from sentinel.llm.client import ModelClient
from sentinel.llm.pricing import UsageCounts, cost_usd, worst_case_usd

REPO_TOML = Path(__file__).resolve().parents[3] / "sentinel.toml"
OTHER = "other-model-1"
PLAIN = "input_usd_per_mtok = 3\noutput_usd_per_mtok = 15\n"


@pytest.fixture(autouse=True)
def _no_declared_prices_left_behind():
    yield
    pricing.register_custom_prices({})


def _settings(tmp_path: Path, prices: str = PLAIN, *, fallback: str = OTHER) -> Settings:
    """The committed file with the judge profile's fixer on a declared model."""
    text = REPO_TOML.read_text(encoding="utf-8")
    route = '[profiles.judge.fixer]\nmodel = "claude-sonnet-5-5"\nfallback = "claude-opus-5-5"'
    assert text.count(route) == 1
    text = text.replace(route, f'[profiles.judge.fixer]\nmodel = "{OTHER}"\nfallback = "{fallback}"')
    root = tmp_path / "project"
    root.mkdir(parents=True, exist_ok=True)
    (root / "sentinel.toml").write_text(text + f'\n[llm.models."{OTHER}"]\n{prices}', "utf-8")
    environ = {"HOME": str(tmp_path / "home"), "XDG_STATE_HOME": str(tmp_path / "state"),
               "XDG_CACHE_HOME": str(tmp_path / "cache")}  # fmt: skip
    return load_settings(root, environ=environ)


class _Live:
    """An adapter that answers with prepared messages and says it is live."""

    provenance = Provenance.LIVE

    def __init__(self, messages: list[Any]) -> None:
        self.messages, self.sent = list(messages), []

    async def send(self, params: Any, *, cancel: Any, timeout_seconds: float) -> Any:
        self.sent.append(params)
        return self.messages.pop(0)


def _message(input_tokens: Any, output_tokens: Any, *, stop: str = "end_turn", **extra: Any) -> Any:
    message = SimpleNamespace(
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens),
        model=OTHER, stop_reason=stop, content=[{"type": "text", "text": "Done."}], **extra,
    )  # fmt: skip
    message._request_id = "req_local"
    return message


def _call(settings: Settings, messages: list[Any]) -> tuple[Any, _Live, RecordingSink]:
    store, sink = MemoryStateStore(), RecordingSink()
    ledger = make_ledger(settings, store, sink)
    token = CancellationToken()
    gate = FakeGate(ledger, sink, token=token)
    caps = settings.profile("judge")
    run_id = new_ulid()
    ledger.register_run(run_id, run_usd=caps.run_usd, day_usd=caps.day_usd)
    adapter = _Live(messages)
    client = ModelClient(
        profile=caps, adapter=adapter, gate=gate, budget=ledger, sink=sink,
        llm_settings=LlmSettings(max_retries=3, backoff_initial_s=0.001, backoff_max_s=0.002,
                                 models=settings.llm.models),
    )  # fmt: skip
    result = asyncio.run(client.call(make_request(Role.FIXER, run_id=run_id), cancel=token))
    return result, adapter, sink


@pytest.mark.parametrize("prices", [
    PLAIN,
    PLAIN + "cache_write_usd_per_mtok = 0.01\ncache_read_usd_per_mtok = 0.3\n",  # a cheap write
    PLAIN + "cache_read_usd_per_mtok = 30\n",                                     # a dear read
])  # fmt: skip
def test_the_reservation_is_never_below_what_the_call_can_cost(tmp_path: Path, prices: str) -> None:
    pricing.register_declared_models(_settings(tmp_path, prices).llm.models)
    reserved = worst_case_usd(OTHER, 100_000, 8192)
    for counts in (UsageCounts(100_000, 0, 0, 0, 8192), UsageCounts(0, 100_000, 0, 0, 8192),
                   UsageCounts(0, 0, 100_000, 0, 8192), UsageCounts(0, 0, 0, 100_000, 8192)):  # fmt: skip
        assert cost_usd(OTHER, counts) <= reserved, (prices, counts)


def test_the_built_in_models_reserve_exactly_as_before() -> None:
    # 13 §2 L33: the input bound at the 5-minute cache-write price, plus max_tokens at output.
    for model, write, output in (("claude-haiku-5-5", "0.125", "0.50"),
                                 ("claude-sonnet-5-5", "2.50", "10"),
                                 ("claude-opus-5-5", "5", "20")):  # fmt: skip
        expected = (50_000 * Decimal(write) + 4_000 * Decimal(output)) / 1_000_000
        assert worst_case_usd(model, 50_000, 4_000) == expected
    assert worst_case_usd("claude-haiku-5-5", 150_000, 4_000) == (
        150_000 * Decimal("0.625") + 4_000 * Decimal("2.50")) / 1_000_000  # fmt: skip


def test_a_declared_model_is_charged_at_its_declared_prices(tmp_path: Path) -> None:
    result, adapter, _ = _call(_settings(tmp_path), [_message(1_000, 200)])
    assert [params["model"] for params in adapter.sent] == [OTHER]
    assert result.usd == (1_000 * Decimal(3) + 200 * Decimal(15)) / 1_000_000


@pytest.mark.parametrize("usage", [(0, 0), (None, None), (0, 7)])
def test_an_answer_without_input_tokens_settles_at_the_reservation(tmp_path: Path, usage) -> None:
    result, _, sink = _call(_settings(tmp_path), [_message(*usage), _message(*usage)])
    attempt = sink.payloads(EventType.LLM_ATTEMPT)[0]
    assert attempt.settled_at_reservation is True
    assert result.usd > 0  # never free: the full reservation of each attempt is counted


def test_a_refusal_of_a_declared_model_is_charged(tmp_path: Path) -> None:
    refusal = [_message(100, 0, stop="refusal", stop_details=SimpleNamespace(category=None))
               for _ in range(4)]  # fmt: skip
    result, adapter, _ = _call(_settings(tmp_path), refusal)
    assert result.usd > 0
    # With itself as its fallback there is no second model: two attempts, then the call ends.
    assert [params["model"] for params in adapter.sent] == [OTHER, OTHER]
