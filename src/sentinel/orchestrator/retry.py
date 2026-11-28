# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The one retry layer of the PROPOSING step (16 L-I21, L-I22, L-I44, L-I53; 03 §5, §9).

Every attempt of a forge action goes through the ToolGate on its own, with a fresh single-use
permit and the kill re-check. The forge clients never retry internally. This module holds only
the decisions: which failure is retried, how long to wait, and the cancel-aware wait.

Values are planning defaults (L-I22), re-set from measurements and never reported as measured.

Classes (forge, L-I53):
- transient: a `GithubTransientError` (5xx, connection error, timeout, secondary rate limit), and
  an unknown `open_pr` outcome (`ForgeInDoubt`). The second is safe to retry only because
  `open_pr` lists the PRs of the item's branch BEFORE any POST: an existing exact PR is reused
  and recorded COMMITTED, never created twice (03 §9).
- kill: `ForgeKilled`.
- permanent (fail closed): everything else, also `ForgeInDoubt` of a push, which the forge itself
  refuses to repeat until a human reconciles it (D12).
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from sentinel.domain.actions import CodeAction
from sentinel.domain.run import CancellationToken

#: Planning defaults (L-I22): at most 3 retries, 1 s doubling to a 30 s cap, with jitter.
FORGE_MAX_RETRIES: Final = 3
FORGE_BACKOFF_INITIAL_S: Final = 1.0
FORGE_BACKOFF_MAX_S: Final = 30.0


class ForgeFailureClass(StrEnum):
    TRANSIENT = "transient"
    PERMANENT = "permanent"
    KILLED = "killed"


@dataclass(frozen=True)
class ForgeRetryPolicy:
    max_retries: int = FORGE_MAX_RETRIES
    backoff_initial_s: float = FORGE_BACKOFF_INITIAL_S
    backoff_max_s: float = FORGE_BACKOFF_MAX_S

    def __post_init__(self) -> None:
        if self.max_retries < 0 or self.backoff_initial_s <= 0 or (
            self.backoff_max_s < self.backoff_initial_s
        ):
            raise ValueError("an invalid forge retry policy")

    def delay(self, retry_number: int, *, retry_after_s: float | None,
              rng: random.Random) -> float:
        """Equal jitter in [base / 2, base]; a `retry-after` wins (capped at the backoff cap)."""
        if retry_number < 1:
            raise ValueError("retries are numbered from 1")
        if retry_after_s is not None and retry_after_s >= 0:
            return retry_after_s  # never less than the server asked (the caller bounds it)
        base = min(self.backoff_initial_s * (2 ** (retry_number - 1)), self.backoff_max_s)
        return base / 2 + rng.uniform(0, base / 2)


#: GitHub's rate-limit answers (decision L240; review M2).
RATE_LIMIT_STATUSES: Final = frozenset({403, 429})


def classify_forge_error(
    error: BaseException, action: CodeAction, *, max_retry_after_s: float = FORGE_BACKOFF_MAX_S
) -> ForgeFailureClass:
    """Fails closed: an unknown exception is permanent.

    A 429 or 403 rate-limit answer is permanent (decision L240) unless it carries `retry-after`
    and that is at most `max_retry_after_s` (the cap, and the caller also checks the remaining
    wall time): then it is retried after exactly the wait the server asked for. A primary limit
    (`x-ratelimit-remaining: 0`, no `retry-after`) is never retried."""
    from sentinel.forge import ForgeInDoubt, ForgeKilled
    from sentinel.forge.github_api import GithubTransientError

    if isinstance(error, ForgeKilled):
        return ForgeFailureClass.KILLED
    if isinstance(error, GithubTransientError):
        if error.status in RATE_LIMIT_STATUSES:
            asked = retry_after_of(error)
            if asked is None or asked > max_retry_after_s:
                return ForgeFailureClass.PERMANENT
        return ForgeFailureClass.TRANSIENT
    if isinstance(error, ForgeInDoubt) and action is CodeAction.OPEN_PR:
        return ForgeFailureClass.TRANSIENT
    return ForgeFailureClass.PERMANENT


def retry_after_of(error: BaseException) -> float | None:
    value = getattr(error, "retry_after", None)
    return float(value) if isinstance(value, (int, float)) and value >= 0 else None


async def cancellable_sleep(
    delay: float,
    token: CancellationToken,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> bool:
    """Wait `delay` s. False when the token fired before or during the wait (KS-I1): the wait
    ends at once and no further attempt starts."""
    if token.is_cancelled():
        return False
    loop = asyncio.get_running_loop()
    task = loop.create_task(sleep(delay))

    def _on_cancel() -> None:
        if task.done():
            return  # a stale callback of a finished wait does nothing (review L9)
        try:
            loop.call_soon_threadsafe(task.cancel)
        except RuntimeError:
            pass  # the loop is closed: nothing is waiting any more

    token.add_callback(_on_cancel)
    try:
        await task
    except asyncio.CancelledError:
        if token.is_cancelled() and task.cancelled():
            return False
        raise
    return not token.is_cancelled()
