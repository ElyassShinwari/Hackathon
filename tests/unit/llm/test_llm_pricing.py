# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Cost formula (12 §6), Haiku's long-context tier, refusal billing (12 §4) and the L33 worst case.

Expected values are computed by hand from the 12 §1 prices, written out per term.
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest

from sentinel.domain.llm import RefusalCategory
from sentinel.llm.pricing import (
    MODEL_PRICES,
    TOOL_USE_SYSTEM_PROMPT_TOKENS,
    UnknownModelPrice,
    UsageCounts,
    cost_usd,
    refusal_billed,
    usage_counts,
    worst_case_usd,
)

D = Decimal


def test_price_table_matches_12_section_1() -> None:
    haiku = MODEL_PRICES["claude-haiku-5-5"]
    assert (haiku.base.input, haiku.base.output) == (D("0.10"), D("0.50"))
    assert (haiku.base.cache_read, haiku.base.cache_write_5m, haiku.base.cache_write_1h) == (
        D("0.01"),
        D("0.125"),
        D("0.20"),
    )
    assert haiku.long_context is not None
    assert (haiku.long_context.input, haiku.long_context.output) == (D("0.50"), D("2.50"))
    assert (
        haiku.long_context.cache_read,
        haiku.long_context.cache_write_5m,
        haiku.long_context.cache_write_1h,
    ) == (D("0.05"), D("0.625"), D("1"))
    sonnet = MODEL_PRICES["claude-sonnet-5-5"].base
    assert (sonnet.input, sonnet.output, sonnet.cache_read) == (D("2"), D("10"), D("0.10"))
    assert (sonnet.cache_write_5m, sonnet.cache_write_1h) == (D("2.50"), D("4"))
    opus = MODEL_PRICES["claude-opus-5-5"].base
    assert (opus.input, opus.output, opus.cache_read) == (D("4"), D("20"), D("0.20"))
    assert (opus.cache_write_5m, opus.cache_write_1h) == (D("5"), D("8"))
    assert set(MODEL_PRICES) == {"claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"}
    assert TOOL_USE_SYSTEM_PROMPT_TOKENS == 286


def test_cost_formula_every_term_opus() -> None:
    counts = UsageCounts(
        uncached_input=1_000,
        cache_write_5m=2_000,
        cache_write_1h=500,
        cache_read=10_000,
        output=3_000,
    )
    expected = (
        1_000 * D("4") + 2_000 * D("5") + 500 * D("8") + 10_000 * D("0.20") + 3_000 * D("20")
    ) / D(1_000_000)
    assert cost_usd("claude-opus-5-5", counts) == expected == D("0.080")


def test_cost_formula_sonnet() -> None:
    counts = UsageCounts(
        uncached_input=4_000, cache_write_5m=0, cache_write_1h=0, cache_read=20_000, output=1_500
    )
    expected = (4_000 * D("2") + 20_000 * D("0.10") + 1_500 * D("10")) / D(1_000_000)
    assert cost_usd("claude-sonnet-5-5", counts) == expected == D("0.025")


def test_haiku_tier_is_chosen_by_total_input_above_100k() -> None:
    at_threshold = UsageCounts(
        uncached_input=10_000, cache_write_5m=0, cache_write_1h=0, cache_read=90_000, output=1_000
    )
    assert at_threshold.prompt_tokens == 100_000
    low = (10_000 * D("0.10") + 90_000 * D("0.01") + 1_000 * D("0.50")) / D(1_000_000)
    assert cost_usd("claude-haiku-5-5", at_threshold) == low
    # One more cache-read token crosses the threshold: every term moves to the higher tier,
    # even though most of the prompt is a cache hit (12 §1 notes).
    above = UsageCounts(
        uncached_input=10_000, cache_write_5m=0, cache_write_1h=0, cache_read=90_001, output=1_000
    )
    high = (10_000 * D("0.50") + 90_001 * D("0.05") + 1_000 * D("2.50")) / D(1_000_000)
    assert cost_usd("claude-haiku-5-5", above) == high


def test_usage_split_attributes_unsplit_writes_to_the_1h_rate() -> None:
    full = SimpleNamespace(
        input_tokens=100,
        output_tokens=10,
        cache_creation_input_tokens=1_000,
        cache_read_input_tokens=0,
        cache_creation=SimpleNamespace(
            ephemeral_5m_input_tokens=1_000, ephemeral_1h_input_tokens=0
        ),
    )
    assert usage_counts(full) == UsageCounts(100, 1_000, 0, 0, 10)
    unsplit = SimpleNamespace(
        input_tokens=100,
        output_tokens=10,
        cache_creation_input_tokens=1_000,
        cache_read_input_tokens=None,
        cache_creation=None,
    )
    counts = usage_counts(unsplit)
    assert counts == UsageCounts(100, 0, 1_000, 0, 10)
    # The higher (1-hour) rate: never under-counted.
    assert cost_usd("claude-sonnet-5-5", counts) > cost_usd(
        "claude-sonnet-5-5", UsageCounts(100, 1_000, 0, 0, 10)
    )
    with pytest.raises(ValueError):
        usage_counts(SimpleNamespace(input_tokens=-1, output_tokens=0))


@pytest.mark.parametrize(
    ("category", "output_tokens", "billed"),
    [
        (RefusalCategory.BIO, 0, True),
        (RefusalCategory.FRONTIER_LLM, 0, True),
        (RefusalCategory.REASONING_EXTRACTION, 0, True),
        (RefusalCategory.CYBER, 0, False),
        (RefusalCategory.GENERAL_HARMS, 0, False),
        (None, 0, False),
        # Mid-stream: output already produced is billed whatever the category (12 §4).
        (RefusalCategory.CYBER, 12, True),
        (None, 1, True),
    ],
)
def test_refusal_billing_by_category(
    category: RefusalCategory | None, output_tokens: int, billed: bool
) -> None:
    assert refusal_billed(category, output_tokens) is billed


def test_worst_case_is_input_at_cache_write_rate_plus_max_tokens_output() -> None:
    # L33: input bound x 1.25 x input price + max_tokens x output price.
    assert worst_case_usd("claude-opus-5-5", 10_000, 8_192) == (
        10_000 * D("5") + 8_192 * D("20")
    ) / D(1_000_000)
    assert worst_case_usd("claude-haiku-5-5", 1_000, 4_096) == (
        1_000 * D("0.125") + 4_096 * D("0.50")
    ) / D(1_000_000)
    # Above 100K the Haiku long-context tier applies to both terms.
    assert worst_case_usd("claude-haiku-5-5", 100_001, 4_096) == (
        100_001 * D("0.625") + 4_096 * D("2.50")
    ) / D(1_000_000)


def test_unknown_model_has_no_price() -> None:
    with pytest.raises(UnknownModelPrice):
        worst_case_usd("scripted-opus", 10, 10)
