# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""V6-LIVE-01 (P3-06a acceptance (i); not a G3 condition): one small benign diff through V6a and
V6b on the `judge` profile (Opus 5.5), proving that the schema compiles and the request shape is
accepted, and recording the request IDs, models, verdicts and the cost from `usage`.

Marked `live`: deselected by default and never run in CI. Only the lead runs it, after the merge,
in the main checkout or with `SENTINEL_ENV_FILE` set (15 L-F17); no agent opens `.env`:

    uv run pytest -q -s -m live tests/e2e/test_v6_live.py

Its spend is real and counts against the host-wide UTC-day total and the lifetime total (14 L181,
L194), inside P3-11's allocation (15 L-E35 (4)). It never triggers a refusal, a rate limit or a
spend limit on purpose. Its output is never claimed without being shown (CL rule 3).
"""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit" / "llm"))

from llm_fakes import FakeGate, RecordingSink  # noqa: E402

from sentinel.config import ConfigError, ProfileSettings, load_settings  # noqa: E402
from sentinel.domain.common import new_ulid  # noqa: E402
from sentinel.domain.evidence import V6Verdict, V6View  # noqa: E402
from sentinel.domain.run import CancellationToken  # noqa: E402
from sentinel.llm.adapter import AnthropicAdapter  # noqa: E402
from sentinel.llm.budget import SpendLedger  # noqa: E402
from sentinel.llm.client import ModelClient  # noqa: E402
from sentinel.orchestrator.v6 import V6Facts, V6Review, V6Route  # noqa: E402
from sentinel.wiring import open_state_store  # noqa: E402

pytestmark = [pytest.mark.live, pytest.mark.asyncio]

TEST_BUDGET_USD = Decimal("0.50")
BASE = b"def overlaps(a_start, a_end, b_start, b_end):\n    return a_start <= b_end and b_start <= a_end\n"
NEW = b"def overlaps(a_start, a_end, b_start, b_end):\n    return a_start < b_end and b_start < a_end\n"


@pytest.fixture
def live_settings():  # noqa: ANN201
    try:
        settings = load_settings()
    except ConfigError as error:
        pytest.skip(f"V6-LIVE-01 not run: configuration not loadable: {error}")
    if settings.anthropic_api_key is None:
        pytest.skip("V6-LIVE-01 not run: no ANTHROPIC_API_KEY (a worktree has no .env; "
                    "the lead runs it with SENTINEL_ENV_FILE set, 15 L-F17)")
    return settings


async def test_v6_live01_a_benign_diff_through_v6a_and_v6b(live_settings) -> None:  # noqa: ANN001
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
    client = ModelClient(profile=profile, llm_settings=settings.llm, adapter=adapter, gate=gate,
                         budget=ledger, sink=sink)
    trees = {"b" * 40: BASE, "a" * 40: NEW}

    async def read(tree_id: str, path: str) -> bytes | None:
        return trees[tree_id]

    async def call(request):  # noqa: ANN001, ANN202
        return await client.call(request, cancel=token)

    results = []

    async def recording_call(request):  # noqa: ANN001, ANN202
        result = await call(request)
        results.append(result)
        return result

    facts = V6Facts(run_id=run_id, repo_id="roombook-s01", diff_hash="a" * 40,
                    base_tree="b" * 40, paths=("roombook/core.py",), test_dir="tests",
                    checks=())
    try:
        # P4-INT: an unstored V6 blob stops the step (V6BlobNotStored), so the stand-in writer
        # names a content hash it did not store.
        decision = await V6Review().review(facts, read=read, call=recording_call,
                                           put_blob=lambda text: "0" * 64)
    finally:
        await adapter.aclose()
    for result in results:
        print(f"V6-LIVE-01: model={result.model} request_id={result.request_id} "
              f"stop={result.stop_reason} usd={result.usd} fallback={result.fallback_used}")
    print(f"V6-LIVE-01: route={decision.route.value} status={decision.status}")
    assert all(r.error_class is None for r in results), "a request was refused (400?)"
    assert decision.route is V6Route.PASSED, decision.text
    assert decision.evidence is not None
    verdicts = {r.view: r.verdict for r in decision.evidence.v6_results}
    assert verdicts == {V6View.CODE: V6Verdict.PASS, V6View.COMMENTS: V6Verdict.PASS}
