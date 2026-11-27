# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""LIVE-01: two real Haiku calls in the Phase 2 tool-loop shape, a cache write then a cache read
(13 §4 P2-04 "Without a live API key"; 13 §2 L49; 12 §1, §2, §5-§7).

Marked `live`: deselected by default and never run in CI (05 §9). Only the lead runs it, in the
main checkout, after the merge (a worktree has no `.env`):

    uv run pytest -q -s -m live tests/e2e/test_llm_live.py

It needs `ANTHROPIC_API_KEY` in `.env` and skips with a printed reason otherwise. Test budget:
$0.01 per run (C-LQ-19); the worst case is about $0.0025 per call. The spend is real, so it is
recorded where real spend belongs: the host records (`$XDG_STATE_HOME/sentinel`,
`$XDG_CACHE_HOME/sentinel`) and the data directory's StateStore (P2-03), whose persisted budget
stop it also honours. The $120 lifetime total must count every real dollar (14 L194). It never
triggers a refusal, a rate limit or a spend limit on purpose. The gate and event sink are the test
doubles of `tests/unit/llm/llm_fakes.py` until P2-06a and the production sink are on `main`.
"""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit" / "llm"))

from llm_fakes import FakeGate, RecordingSink  # noqa: E402

from sentinel.config import ConfigError, ProfileSettings, load_settings  # noqa: E402
from sentinel.domain.common import Provenance, new_ulid  # noqa: E402
from sentinel.domain.events import EventType  # noqa: E402
from sentinel.domain.llm import LlmCallRequest, Role, StopReason  # noqa: E402
from sentinel.domain.run import CancellationToken, RunState  # noqa: E402
from sentinel.llm.adapter import AnthropicAdapter  # noqa: E402
from sentinel.llm.budget import SpendLedger  # noqa: E402
from sentinel.llm.client import ModelClient  # noqa: E402
from sentinel.llm.pricing import UsageCounts, cost_usd  # noqa: E402
from sentinel.wiring import open_state_store  # noqa: E402

pytestmark = [pytest.mark.live, pytest.mark.asyncio]

TEST_BUDGET_USD = Decimal("0.01")
HAIKU = "claude-haiku-5-5"
TOOL = {
    "name": "record_answer",
    "description": (
        "Records the one-word answer the user asks for. Call it exactly once with the word in "
        "the answer field. The answer is a single lowercase word. Nothing else is recorded."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {"answer": {"type": "string", "description": "One lowercase word."}},
        "required": ["answer"],
        "additionalProperties": False,
    },
}
# A stable prefix of well over 512 tokens (12 §2 minimum for Haiku 5.5), with no nonce or time.
SYSTEM = (
    "You are a test harness for a model client. Follow these numbered house rules.\n"
    + "\n".join(
        f"Rule {n}: answer with the record_answer tool only, keep the answer to one lowercase word, "
        f"and do not add commentary, because rule {n} exists to keep this prefix long and stable."
        for n in range(1, 41)
    )
)


@pytest.fixture
def live_settings():  # noqa: ANN201
    try:
        settings = load_settings()
    except ConfigError as error:
        pytest.skip(f"LIVE-01 not run: configuration not loadable: {error}")
    if settings.anthropic_api_key is None:
        pytest.skip("LIVE-01 not run: no ANTHROPIC_API_KEY in .env (a worktree has no .env)")
    return settings


async def test_live01_two_haiku_calls_cache_write_then_read(live_settings) -> None:  # noqa: ANN001
    settings = live_settings
    sink = RecordingSink()
    # The real host records and the real StateStore: real spend is counted (14 L194; L35).
    ledger = SpendLedger.from_settings(settings, state_store=open_state_store(settings), sink=sink)
    token = CancellationToken()
    gate = FakeGate(ledger, sink, token=token)
    run_id = new_ulid()
    ledger.register_run(run_id, run_usd=TEST_BUDGET_USD, day_usd=TEST_BUDGET_USD)
    judge = settings.profile("judge").model_dump()
    judge.update(run_usd=TEST_BUDGET_USD, day_usd=TEST_BUDGET_USD)
    judge["reproducer"].update(
        model=HAIKU, fallback="claude-sonnet-5-5", effort="low", max_tokens=4096
    )
    profile = ProfileSettings.model_validate(judge, strict=False)
    adapter = AnthropicAdapter.from_settings(settings)
    client = ModelClient(
        profile=profile,
        llm_settings=settings.llm,
        adapter=adapter,
        gate=gate,
        budget=ledger,
        sink=sink,
    )
    request = LlmCallRequest(
        run_id=run_id,
        state=RunState.REPRODUCING,
        role=Role.REPRODUCER,
        prompt_id="live01@1",
        system=SYSTEM,
        messages=({"role": "user", "content": "Call record_answer with the answer ready."},),
        tools=(TOOL,),
    )
    try:
        first = await client.call(request, cancel=token)
        second = await client.call(request, cancel=token)
    finally:
        await adapter.aclose()

    responses = sink.payloads(EventType.LLM_RESPONSE)
    for n, (result, response) in enumerate(zip((first, second), responses, strict=True), 1):
        # (1)-(3): authenticated, the model ID resolves, no 400 for our request shape.
        assert result.error_class is None, f"call {n} failed: {result.error_class}"
        # (4): stop_reason read first; a tool_use input validates against its schema.
        assert result.stop_reason in (StopReason.TOOL_USE, StopReason.END_TURN)
        for block in result.content:
            if block["type"] == "tool_use":
                assert block["name"] == "record_answer"
                assert set(block["input"]) == {"answer"} and isinstance(
                    block["input"]["answer"], str
                )
        # (5): costed with the 12 §6 formula and settled at or below the reservation.
        usage = response.usage
        counts = UsageCounts(
            usage.input_tokens,
            usage.cache_creation_input_tokens,
            0,
            usage.cache_read_input_tokens,
            usage.output_tokens,
        )
        assert response.usd == cost_usd(HAIKU, counts)
        reserved = gate.attempts[n - 1].worst_case_usd
        assert response.usd <= reserved
        # (6), (7): request_id recorded; events labelled live.
        assert response.request_id and not response.request_id.startswith("scripted")
        assert response.provenance is Provenance.LIVE and result.provenance is Provenance.LIVE
        print(
            f"LIVE-01 call {n}: reserved ${reserved} settled ${response.usd} "
            f"request_id {response.request_id} cache_creation_input_tokens "
            f"{usage.cache_creation_input_tokens} cache_read_input_tokens "
            f"{usage.cache_read_input_tokens} stop_reason {response.stop_reason.value}"
        )
    # (5) caching: a write on the first call (or a read if re-run within 5 minutes), a read next.
    assert (
        responses[0].usage.cache_creation_input_tokens > 0
        or responses[0].usage.cache_read_input_tokens > 0
    )
    assert responses[1].usage.cache_read_input_tokens > 0
    assert ledger.run_settled(run_id) <= TEST_BUDGET_USD
    print(f"LIVE-01 anthropic-workspace-id: {adapter.last_workspace_id}")
    print(f"LIVE-01 lifetime total now ${ledger.lifetime_total()} of ${ledger.lifetime_cap}")
