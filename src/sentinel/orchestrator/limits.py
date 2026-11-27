# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Loop limits and the run's POL-16 limits (03 §5; 09 §5, §6; 04 POL-16; REG Q4).

The loop limits come from `[limits]` in `sentinel.toml` (the lead's `config.LoopLimits`). The
run's `BudgetLimits` need four values that have no configuration key yet (steps, tool calls,
tokens, wall time); they are derived or fixed here as proposals, and the PR asks the lead for the
keys (13 §2 L25). The USD cap is the profile's `run_usd`; the reservation in `llm/` is the
primary money guard (L33, L35).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final

from sentinel.domain.run import BudgetLimits

#: The heartbeat interval (04 §8: every 2 s, read by the watchdog, 03 §3.2).
HEARTBEAT_SECONDS: Final = 2.0
#: Proposal (no key yet): a run's wall-clock limit. V3 alone may take 300 s (03 §8).
MAX_WALL_SECONDS: Final = 3600
#: Proposal (no key yet): input plus output tokens per run; USD is the binding money cap.
MAX_TOKENS_PER_RUN: Final = 10_000_000
#: Tool calls per model turn allowed on average before POL-16 stops the run. One call per turn
#: is the design (parallel calls are disabled); 2 leaves room for a model that ignores it.
TOOL_CALLS_PER_TURN: Final = 2
#: The fixer conversation restarts from `previous_attempt` instead of continuing when its
#: history is larger than this many bytes of JSON (09 §6: "only when the history would exceed
#: the context"). A token covers at least one byte (13 §2 L33), so this bounds the tokens.
CONTEXT_RESTART_BYTES: Final = 300_000
#: Model-facing cap on code-written verification feedback (03 §4: "capped output").
FEEDBACK_MAX_CHARS: Final = 4000


@dataclass(frozen=True)
class LoopLimits:
    """The `[limits]` table (03 §5; 09 §5, §6)."""

    reproduce_turns: int = 12
    fix_turns: int = 20
    reproduce_attempts: int = 2
    fix_attempts: int = 3
    consecutive_tool_errors: int = 3
    finish_state_reprompts: int = 2
    guard_rejections: int = 2

    def __post_init__(self) -> None:
        for name in ("reproduce_turns", "fix_turns", "reproduce_attempts", "fix_attempts"):
            if getattr(self, name) < 1:
                raise ValueError(f"{name} is at least 1")
        if self.consecutive_tool_errors < 1:
            raise ValueError("consecutive_tool_errors is at least 1")
        if not 0 <= self.finish_state_reprompts <= 2 or not 0 <= self.guard_rejections <= 2:
            raise ValueError("re-prompts and guard rejections are at most 2 (03 §5)")

    @classmethod
    def from_settings(cls, limits: Any) -> LoopLimits:
        """From `config.LoopLimits` (the lead's settings object)."""
        return cls(
            reproduce_turns=int(limits.reproduce_turns),
            fix_turns=int(limits.fix_turns),
            reproduce_attempts=int(limits.reproduce_attempts),
            fix_attempts=int(limits.fix_attempts),
            consecutive_tool_errors=int(limits.consecutive_tool_errors),
            finish_state_reprompts=int(limits.finish_state_reprompts),
            guard_rejections=int(limits.guard_rejections),
        )

    @property
    def max_model_calls(self) -> int:
        """Every model call is a turn of some attempt, so the turn caps bound the steps."""
        return (
            self.reproduce_attempts * self.reproduce_turns + self.fix_attempts * self.fix_turns
        )


def budget_limits(loop: LoopLimits, run_usd: Decimal) -> BudgetLimits:
    """The run's POL-16 limits (04 POL-16): steps from the turn caps, the profile's USD cap and
    the proposals above."""
    steps = loop.max_model_calls
    return BudgetLimits(
        max_steps=steps,
        max_tool_calls=steps * TOOL_CALLS_PER_TURN,
        max_tokens=MAX_TOKENS_PER_RUN,
        max_usd=run_usd,
        max_wall_seconds=MAX_WALL_SECONDS,
    )
