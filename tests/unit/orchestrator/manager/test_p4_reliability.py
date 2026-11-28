# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-05: the ramp-limit concurrency signal (halve, minimum 1, restore one step after 5 minutes;
planning defaults, 16 L-I22) and the forge retry policy (L-I21, L-I22)."""

from __future__ import annotations

import asyncio
import random
from pathlib import Path

import pytest
from mgr_kit import make_kit

from sentinel.domain.actions import CodeAction
from sentinel.domain.run import CancellationToken
from sentinel.forge import ForgeFailed, ForgeInDoubt, ForgeKilled, ForgeRefused
from sentinel.forge.github_api import GithubTransientError
from sentinel.orchestrator import retry
from sentinel.orchestrator.manager import RunManager


def test_a_ramp_limit_halves_concurrency_never_below_one(tmp_path: Path) -> None:
    kit = make_kit(tmp_path, max_concurrency=8)
    assert kit.manager.note_ramp_limit() == 4
    assert kit.manager.note_ramp_limit() == 2
    assert kit.manager.note_ramp_limit() == 1
    assert kit.manager.note_ramp_limit() == 1
    assert kit.manager.limit == 1


def test_concurrency_is_restored_one_step_after_the_quiet_period(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kit = make_kit(tmp_path, max_concurrency=8)
    clock = [1000.0]
    monkeypatch.setattr("sentinel.orchestrator.manager.core.time.monotonic", lambda: clock[0])
    kit.manager.note_ramp_limit()
    assert kit.manager.limit == 4
    clock[0] += RunManager.RAMP_RESTORE_AFTER_S - 1
    assert kit.manager.restore_concurrency() == 4  # not yet
    clock[0] += 2
    assert kit.manager.restore_concurrency() == 5  # one step
    clock[0] += 10
    assert kit.manager.restore_concurrency() == 5  # the timer restarted
    kit.manager.note_ramp_limit()  # another ramp limit resets the wait and halves again
    assert kit.manager.limit == 2
    for _ in range(20):
        clock[0] += RunManager.RAMP_RESTORE_AFTER_S + 1
        kit.manager.restore_concurrency()
    assert kit.manager.limit == 8  # never above the configured maximum


# --- the forge retry policy ----------------------------------------------------------------------


def test_the_policy_is_the_planning_default_and_validates() -> None:
    policy = retry.ForgeRetryPolicy()
    assert (policy.max_retries, policy.backoff_initial_s, policy.backoff_max_s) == (3, 1.0, 30.0)
    for bad in ({"max_retries": -1}, {"backoff_initial_s": 0}, {"backoff_max_s": 0.5}):
        with pytest.raises(ValueError):
            retry.ForgeRetryPolicy(**bad)


def test_backoff_doubles_to_the_cap_with_jitter_and_retry_after_wins() -> None:
    policy = retry.ForgeRetryPolicy()
    rng = random.Random(7)
    for n, base in [(1, 1.0), (2, 2.0), (3, 4.0), (6, 30.0), (9, 30.0)]:
        for _ in range(50):
            assert base / 2 <= policy.delay(n, retry_after_s=None, rng=rng) <= base
    assert policy.delay(1, retry_after_s=12.0, rng=rng) == 12.0
    assert policy.delay(1, retry_after_s=500.0, rng=rng) == 500.0  # never less than asked
    with pytest.raises(ValueError):
        policy.delay(0, retry_after_s=None, rng=rng)


@pytest.mark.parametrize(("error", "action", "expected"), [
    (GithubTransientError("x", status=502), CodeAction.OPEN_PR, "transient"),
    (GithubTransientError("x", status=503), CodeAction.PUSH_BRANCH, "transient"),
    (ForgeInDoubt("x"), CodeAction.OPEN_PR, "transient"),  # `open_pr` looks up before it posts
    (ForgeInDoubt("x"), CodeAction.PUSH_BRANCH, "permanent"),  # the forge refuses a repeat
    (ForgeInDoubt("x"), CodeAction.COMMIT, "permanent"),
    (ForgeFailed("x"), CodeAction.OPEN_PR, "permanent"),
    (ForgeRefused("x"), CodeAction.OPEN_PR, "permanent"),
    (ForgeKilled("x"), CodeAction.OPEN_PR, "killed"),
    (RuntimeError("unknown"), CodeAction.OPEN_PR, "permanent"),  # unknown fails closed
])
def test_forge_failures_are_classified(error, action, expected) -> None:
    assert retry.classify_forge_error(error, action).value == expected


def test_the_wait_ends_at_once_when_the_token_fires() -> None:
    async def scenario() -> tuple[bool, bool, float]:
        token = CancellationToken()
        loop = asyncio.get_running_loop()
        loop.call_later(0.05, token.cancel, "kill")
        began = loop.time()
        fired = await retry.cancellable_sleep(30.0, token)
        elapsed = loop.time() - began
        already = await retry.cancellable_sleep(30.0, token)  # a fired token never sleeps
        return fired, already, elapsed

    fired, already, elapsed = asyncio.run(scenario())
    assert fired is False and already is False and elapsed < 2.0


def test_an_unfired_token_lets_the_wait_finish() -> None:
    async def scenario() -> bool:
        return await retry.cancellable_sleep(0.01, CancellationToken())

    assert asyncio.run(scenario()) is True
