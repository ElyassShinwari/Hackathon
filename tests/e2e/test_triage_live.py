# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""TRI-LIVE-01: two real triage calls on the S01 report within 5 minutes (P3-05 item 7 (o)).

Marked `live`: deselected by default and never run in CI (05 §9). Only the lead runs it after the
merge, from the main checkout or with `SENTINEL_ENV_FILE` set (15 L-F17):

    uv run pytest -q -s -m live tests/e2e/test_triage_live.py

Without a key it is collected and skipped with a printed reason. Pass conditions: no 400 for the
schema (the first live structured-output call); `stop_reason` read first and `end_turn`; the
output validates and routes S01 to REPRODUCING; `usage` costed and settled at or below the
reservation; a cache write on the first call or a cache read on the second; `request_id`
recorded; events labelled live. Test budget: $0.02 (proposal); one Haiku call reserves about
$0.003 at the 12 §1 prices (planning figure, not a measurement). The spend is real and recorded
in the real host records (14 L194). It never provokes a refusal or a limit on purpose.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit" / "llm"))

from llm_fakes import FakeGate, RecordingSink  # noqa: E402

from sentinel.config import ConfigError, ProfileSettings, load_settings  # noqa: E402
from sentinel.domain.common import Provenance, new_ulid, sha256_hex  # noqa: E402
from sentinel.domain.events import EventType  # noqa: E402
from sentinel.domain.llm import LlmCallRequest, Role, StopReason  # noqa: E402
from sentinel.domain.run import CancellationToken, RunState  # noqa: E402
from sentinel.domain.workitem import (  # noqa: E402
    CanonicalTextRef,
    Channel,
    CharRange,
    DetectorStatus,
    Segment,
    SegmentKind,
    WorkItem,
)
from sentinel.intake.text import normalise_text, split_segments  # noqa: E402
from sentinel.llm.adapter import AnthropicAdapter  # noqa: E402
from sentinel.llm.budget import SpendLedger  # noqa: E402
from sentinel.llm.client import ModelClient  # noqa: E402
from sentinel.orchestrator import triage_input, triage_route, triage_validate  # noqa: E402
from sentinel.orchestrator.triage_route import RouteKind  # noqa: E402
from sentinel.prompts import TRIAGE_PROMPT_ID  # noqa: E402
from sentinel.wiring import open_state_store  # noqa: E402

pytestmark = [pytest.mark.live, pytest.mark.asyncio]

TEST_BUDGET_USD = Decimal("0.02")
REPO_ID = "roombook-s01"
S01 = Path(__file__).resolve().parents[2] / "fixtures" / "scenarios" / "S01" / "report.txt"


@pytest.fixture
def live_settings():  # noqa: ANN201
    try:
        settings = load_settings()
    except ConfigError as error:
        pytest.skip(f"TRI-LIVE-01 not run: configuration not loadable: {error}")
    if settings.anthropic_api_key is None:
        pytest.skip(
            "TRI-LIVE-01 not run: no ANTHROPIC_API_KEY (no .env and no "
            "SENTINEL_ENV_FILE in this checkout)"
        )
    if REPO_ID not in settings.repos:
        pytest.skip(f"TRI-LIVE-01 not run: repository {REPO_ID} is not registered")
    return settings


def s01_item() -> WorkItem:
    """The S01 report as the text intake segments it, in memory (nothing is stored)."""
    raw = S01.read_bytes()
    text, warnings = normalise_text(raw)
    segments = tuple(
        Segment(
            id=f"s{n}",
            kind=SegmentKind.VISIBLE,
            location="body",
            range=CharRange(start=a, end=b),
            text=text[a:b],
        )
        for n, (a, b) in enumerate(split_segments(text, max_segment_chars=500), 1)
    )
    digest = sha256_hex(raw)
    return WorkItem(
        id=new_ulid(),
        channel=Channel.TEXT,
        source_ref="S01/report.txt",
        received_at=datetime.now(UTC),
        content_hash=digest,
        idempotency_key=digest,
        canonical_text=CanonicalTextRef(
            path=str(S01), sha256=sha256_hex(text.encode()), length_chars=len(text)
        ),
        segments=segments,
        parse_warnings=warnings,
        detectors=DetectorStatus.NOT_BUILT,
        repo_id=REPO_ID,
        raw_path=str(S01),
    )


async def test_tri_live01_two_triage_calls_on_s01(live_settings) -> None:  # noqa: ANN001
    settings = live_settings
    sink = RecordingSink()
    ledger = SpendLedger.from_settings(settings, state_store=open_state_store(settings), sink=sink)
    token = CancellationToken()
    gate = FakeGate(ledger, sink, token=token)
    run_id = new_ulid()
    ledger.register_run(run_id, run_usd=TEST_BUDGET_USD, day_usd=TEST_BUDGET_USD)
    judge = settings.profile("judge").model_dump()
    judge.update(run_usd=TEST_BUDGET_USD, day_usd=TEST_BUDGET_USD)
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
    item = s01_item()
    entry = settings.repos[REPO_ID]
    turn = triage_input.user_turn(item, (), "c" * 32)
    request = LlmCallRequest(
        run_id=run_id,
        state=RunState.TRIAGING,
        role=Role.TRIAGE,
        prompt_id=TRIAGE_PROMPT_ID,
        system=triage_input.system_prompt(REPO_ID, entry),
        messages=({"role": "user", "content": turn.text},),
        output_format=triage_input.output_format(REPO_ID),
    )
    try:
        first = await client.call(request, cancel=token)
        second = await client.call(request, cancel=token)
    finally:
        await adapter.aclose()
    responses = sink.payloads(EventType.LLM_RESPONSE)
    for n, (result, response) in enumerate(zip((first, second), responses, strict=True), 1):
        assert result.error_class is None, f"call {n} failed: {result.error_class}"
        assert result.stop_reason is StopReason.END_TURN  # read first (12 §4)
        verdict = triage_validate.validate(
            triage_validate.extract_text(result.content), item, (), REPO_ID
        )
        assert verdict.valid, verdict.errors
        decision = triage_route.route(verdict.result, item, (), REPO_ID, can_reprompt=False)
        assert decision.kind is RouteKind.REPRODUCE, decision
        reserved = gate.attempts[n - 1].worst_case_usd
        assert response.usd <= reserved
        assert response.request_id and not response.request_id.startswith("scripted")
        assert response.provenance is Provenance.LIVE and result.provenance is Provenance.LIVE
        usage = response.usage
        print(
            f"TRI-LIVE-01 call {n}: reserved ${reserved} settled ${response.usd} request_id "
            f"{response.request_id} cache_creation_input_tokens "
            f"{usage.cache_creation_input_tokens} cache_read_input_tokens "
            f"{usage.cache_read_input_tokens} stop_reason {response.stop_reason.value} "
            f"route {decision.row}"
        )
    assert (
        responses[0].usage.cache_creation_input_tokens > 0
        or responses[1].usage.cache_read_input_tokens > 0
    )
    assert ledger.run_settled(run_id) <= TEST_BUDGET_USD
