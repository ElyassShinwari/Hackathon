# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Prices, the cost formula and the worst-case reservation bound.

Sources: 12 §1 (prices, the 286-token tool-use system prompt), §4 (refusal billing), §6 (the
cost formula); 13 §2 L33 (worst case), L36 (no usage settles at the reservation).

Prices were re-checked on 2026-11-27 (UTC) against the official pricing page (S-PRICE) and the
models overview (S-MODELS): the three IDs and every price below match 12 §1.

All amounts are `Decimal` USD; nothing here uses floats, so totals never drift.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType
from typing import Any, Final

from sentinel.domain.llm import RefusalCategory, TokenUsage

#: Prices are quoted per million tokens (MTok).
MTOK: Final = Decimal(1_000_000)
#: Each request that carries tools adds this system prompt (12 §1; `auto` and `none`).
TOOL_USE_SYSTEM_PROMPT_TOKENS: Final = 286
#: Haiku 5.5 bills a prompt above this many input tokens (reads, writes and uncached input
#: together) at its long-context rates (12 §1 notes).
HAIKU_LONG_CONTEXT_THRESHOLD: Final = 100_000
#: Refusal categories billed even before any output (12 §4).
BILLED_REFUSAL_CATEGORIES: Final = frozenset(
    {RefusalCategory.BIO, RefusalCategory.FRONTIER_LLM, RefusalCategory.REASONING_EXTRACTION}
)


@dataclass(frozen=True)
class PriceTier:
    """USD per MTok for one model and prompt-length tier."""

    input: Decimal
    output: Decimal
    cache_read: Decimal
    cache_write_5m: Decimal
    cache_write_1h: Decimal


@dataclass(frozen=True)
class ModelPrices:
    base: PriceTier
    #: Haiku 5.5 only: the tier for prompts above `HAIKU_LONG_CONTEXT_THRESHOLD` tokens.
    long_context: PriceTier | None = None

    def tier(self, prompt_tokens: int) -> PriceTier:
        if self.long_context is not None and prompt_tokens > HAIKU_LONG_CONTEXT_THRESHOLD:
            return self.long_context
        return self.base


def _tier(inp: str, out: str, read: str, w5: str, w1: str) -> PriceTier:
    return PriceTier(Decimal(inp), Decimal(out), Decimal(read), Decimal(w5), Decimal(w1))


#: 12 §1, re-checked 2026-11-27: base input, output, cache read, 5-minute write, 1-hour write.
MODEL_PRICES: Final[Mapping[str, ModelPrices]] = MappingProxyType(
    {
        "claude-haiku-5-5": ModelPrices(
            base=_tier("0.10", "0.50", "0.01", "0.125", "0.20"),
            long_context=_tier("0.50", "2.50", "0.05", "0.625", "1"),
        ),
        "claude-sonnet-5-5": ModelPrices(base=_tier("2", "10", "0.10", "2.50", "4")),
        "claude-opus-5-5": ModelPrices(base=_tier("4", "20", "0.20", "5", "8")),
    }
)


class UnknownModelPrice(KeyError):
    """No price is known for a model: the client refuses to call it (fail closed)."""


#: L285: the prices of the models an operator declared under `[llm.models]` in `sentinel.toml`,
#: set when a model client is built from the settings. Empty unless the operator declared a
#: model. A built-in model's prices can never be replaced.
_CUSTOM_PRICES: dict[str, ModelPrices] = {}


def custom_prices(
    input_usd: Decimal,
    output_usd: Decimal,
    cache_read_usd: Decimal | None = None,
    cache_write_usd: Decimal | None = None,
) -> ModelPrices:
    """The price row of a declared model (USD per MTok). A cache price that is not given is
    taken on the dear side: a cache read at the full input price, a cache write at twice the
    input price (the highest ratio in 12 §1), so the cost limits never count too little."""
    read = input_usd if cache_read_usd is None else cache_read_usd
    write = input_usd * 2 if cache_write_usd is None else cache_write_usd
    return ModelPrices(base=PriceTier(input_usd, output_usd, read, write, write))


def register_custom_prices(prices: Mapping[str, ModelPrices]) -> None:
    """Replace the declared models' prices."""
    clash = sorted(set(prices) & set(MODEL_PRICES))
    if clash:
        raise ValueError("a built-in model's prices cannot be replaced: " + ", ".join(clash))
    _CUSTOM_PRICES.clear()
    _CUSTOM_PRICES.update(prices)


def register_declared_models(models: Mapping[str, Any] | None) -> None:
    """Take the prices of the models a settings object declares (`[llm.models]`), replacing
    those of any earlier settings. Called when a model client is built."""
    register_custom_prices(
        {
            name: custom_prices(
                row.input_usd_per_mtok,
                row.output_usd_per_mtok,
                row.cache_read_usd_per_mtok,
                row.cache_write_usd_per_mtok,
            )
            for name, row in (models or {}).items()
        }
    )


def known_model(model: str) -> bool:
    return model in MODEL_PRICES or model in _CUSTOM_PRICES


def builtin_model(model: str) -> bool:
    """One of the three models of 12 §1, whose billing rules this module was written for."""
    return model in MODEL_PRICES


def prices_for(model: str) -> ModelPrices:
    try:
        return MODEL_PRICES[model]
    except KeyError:
        pass
    try:
        return _CUSTOM_PRICES[model]
    except KeyError:
        raise UnknownModelPrice(f"no price is known for model {model!r}") from None


@dataclass(frozen=True)
class UsageCounts:
    """The `usage` of one response, split as the 12 §6 formula needs it."""

    uncached_input: int
    cache_write_5m: int
    cache_write_1h: int
    cache_read: int
    output: int

    @property
    def prompt_tokens(self) -> int:
        """Total input: reads + writes + uncached (12 §2), which picks Haiku's tier."""
        return self.uncached_input + self.cache_write_5m + self.cache_write_1h + self.cache_read

    def token_usage(self) -> TokenUsage:
        return TokenUsage(
            input_tokens=self.uncached_input,
            output_tokens=self.output,
            cache_creation_input_tokens=self.cache_write_5m + self.cache_write_1h,
            cache_read_input_tokens=self.cache_read,
        )


def _count(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("a usage count is a non-negative integer")
    return value


def usage_counts(usage: Any) -> UsageCounts:
    """Read an SDK `usage` object. Cache writes not attributed to the 5-minute TTL by the
    `cache_creation` split are priced as 1-hour writes, the higher rate, so cost is never
    under-counted (SENTINEL only sets 5-minute breakpoints, so the split normally covers all)."""
    uncached = _count(getattr(usage, "input_tokens", None))
    output = _count(getattr(usage, "output_tokens", None))
    created = _count(getattr(usage, "cache_creation_input_tokens", None))
    read = _count(getattr(usage, "cache_read_input_tokens", None))
    split = getattr(usage, "cache_creation", None)
    five = _count(getattr(split, "ephemeral_5m_input_tokens", None)) if split is not None else 0
    five = min(five, created)
    return UsageCounts(
        uncached_input=uncached,
        cache_write_5m=five,
        cache_write_1h=created - five,
        cache_read=read,
        output=output,
    )


def cost_usd(model: str, counts: UsageCounts) -> Decimal:
    """12 §6: uncached x input + 5m writes x 1.25 x input + 1h writes x 2 x input + reads x read
    price + output x output price; Haiku's tier is chosen by total input above 100,000."""
    tier = prices_for(model).tier(counts.prompt_tokens)
    micro = (
        counts.uncached_input * tier.input
        + counts.cache_write_5m * tier.cache_write_5m
        + counts.cache_write_1h * tier.cache_write_1h
        + counts.cache_read * tier.cache_read
        + counts.output * tier.output
    )
    return micro / MTOK


def refusal_billed(category: RefusalCategory | None, output_tokens: int) -> bool:
    """12 §4: a refusal before any output is billed for `bio`, `frontier_llm` and
    `reasoning_extraction` only; a mid-stream refusal (output already produced) is billed."""
    if output_tokens > 0:
        return True
    return category in BILLED_REFUSAL_CATEGORIES


def worst_case_usd(model: str, input_bound_tokens: int, max_tokens: int) -> Decimal:
    """13 §2 L33: the input bound at the 5-minute cache-write rate (1.25x) plus `max_tokens` at
    the output price; Haiku's long-context tier applies when the bound crosses 100,000."""
    if input_bound_tokens < 0 or max_tokens < 1:
        raise ValueError("the input bound is non-negative and max_tokens is positive")
    tier = prices_for(model).tier(input_bound_tokens)
    # The dearest way the input can be billed. For the three built-in models that is the
    # 5-minute cache write (1.25x input); a declared model's operator may have written a cache
    # price below its input price or a read price above it (L285), and the reservation must
    # not fall below what the call can cost.
    input_price = max(tier.input, tier.cache_read, tier.cache_write_5m)
    return (input_bound_tokens * input_price + max_tokens * tier.output) / MTOK
