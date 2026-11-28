# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-05 re-check items N3 and N5 (P4-05r re-check; decision L240). N1, N2 and N4 are in
`test_heartbeat_loop.py`.

SCRIPTED FAULT INJECTION (L-J9): test results only, never a measurement."""

from __future__ import annotations

import gc
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_matrix_components import (  # noqa: E402
    _contract,  # noqa: F401 - the autouse fixture of the matrix tests
    _end_detail,
    fixed_script,
    rig,
)

from sentinel.domain.actions import CodeAction  # noqa: E402
from sentinel.domain.run import Outcome  # noqa: E402
from sentinel.forge.github_api import GithubTransientError  # noqa: E402
from sentinel.orchestrator import entry, retry  # noqa: E402
from support.faults.forge_faults import Before  # noqa: E402

pytestmark = pytest.mark.usefixtures("_contract")


def _unavailable(retry_after: float | None, status: int = 503) -> GithubTransientError:
    return GithubTransientError("unavailable", status=status, retry_after=retry_after)


# --- N3: a 5xx `retry-after` is bounded like every other ------------------------------------------


@pytest.mark.parametrize(("status", "asked", "klass"), [
    (503, 1800.0, retry.ForgeFailureClass.PERMANENT),  # above the 30 s cap: never slept short
    (502, 30.5, retry.ForgeFailureClass.PERMANENT),
    (503, 30.0, retry.ForgeFailureClass.TRANSIENT),  # at most the cap
    (504, 5.0, retry.ForgeFailureClass.TRANSIENT),
    (503, None, retry.ForgeFailureClass.TRANSIENT),  # no `retry-after`: the capped backoff
    (429, None, retry.ForgeFailureClass.PERMANENT),  # L240, unchanged
    (403, 31.0, retry.ForgeFailureClass.PERMANENT),
])
def test_n3_every_status_shares_the_retry_after_cap(status, asked, klass):
    error = _unavailable(asked, status)
    assert retry.classify_forge_error(error, CodeAction.OPEN_PR) is klass


def test_n3_a_5xx_asking_for_half_an_hour_is_not_retried(tmp_path):
    h, faults, _, sleeper = rig(tmp_path, {CodeAction.OPEN_PR: [Before(_unavailable(1800.0))] * 5})
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.ERROR
    assert faults.calls.count("open_pr") == 1 and sleeper.delays == []
    assert not h.of_type(run_id, "retry.scheduled")
    assert "0 retries used" in _end_detail(h, run_id)


def test_n3_a_5xx_retry_after_within_the_cap_is_slept_exactly(tmp_path):
    h, faults, _, sleeper = rig(tmp_path, {CodeAction.OPEN_PR: [Before(_unavailable(12.0))]})
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.FIXED, h.outcome_event(run_id)
    assert sleeper.delays == [12.0]  # exactly what the server asked, never less
    assert faults.calls.count("open_pr") == 2


def test_n3_a_retry_after_longer_than_the_remaining_wall_time_is_not_counted(tmp_path):
    """min(30 s, the remaining wall time): a 20 s wait does not fit a 10 s wall limit, so the run
    ends ERROR at once, and the retry it did not make is not reported as used."""
    h, faults, _, sleeper = rig(tmp_path, {CodeAction.OPEN_PR: [Before(_unavailable(20.0))] * 2})
    real = h.table.limits
    h.table.limits = lambda run_id: real(run_id).model_copy(update={"max_wall_seconds": 10})
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.ERROR and sleeper.delays == []
    assert faults.calls.count("open_pr") == 1
    assert "0 retries used" in _end_detail(h, run_id)


# --- N5: every registered ramp-limit handler is signalled -----------------------------------------


class _Manager:
    def __init__(self) -> None:
        self.signals = 0

    def note_ramp_limit(self) -> None:
        self.signals += 1


@pytest.fixture
def _no_handlers():
    entry.register_ramp_limit_handler(None)
    yield
    entry.register_ramp_limit_handler(None)


@pytest.mark.usefixtures("_no_handlers")
def test_n5_every_registered_manager_gets_the_signal_not_only_the_last():
    first, second = _Manager(), _Manager()
    remove_first = entry.register_ramp_limit_handler(first.note_ramp_limit)
    entry.register_ramp_limit_handler(second.note_ramp_limit)
    entry.register_ramp_limit_handler(second.note_ramp_limit)  # twice: still called once
    entry._ramp_limit_signal()  # noqa: SLF001
    assert (first.signals, second.signals) == (1, 1)
    remove_first()
    entry._ramp_limit_signal()  # noqa: SLF001
    assert (first.signals, second.signals) == (1, 2)


@pytest.mark.usefixtures("_no_handlers")
def test_n5_a_manager_that_is_gone_drops_out_and_a_failing_handler_stops_no_other():
    kept, gone = _Manager(), _Manager()
    entry.register_ramp_limit_handler(kept.note_ramp_limit)
    entry.register_ramp_limit_handler(gone.note_ramp_limit)
    del gone
    gc.collect()
    assert entry.ramp_limit_handlers() == (kept.note_ramp_limit,)  # held weakly

    def broken() -> None:
        raise RuntimeError("a broken handler")

    entry.register_ramp_limit_handler(broken)
    entry.register_ramp_limit_handler(_Manager().note_ramp_limit)  # gone at once
    entry._ramp_limit_signal()  # noqa: SLF001
    assert kept.signals == 1
