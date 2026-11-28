# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-05 review fixes (P4-05r): M5 production wiring, L2, L3, L4, L5, L7.

SCRIPTED FAULT INJECTION (L-J9): test results only."""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "unit" / "orchestrator" / "manager"),
                str(HERE.parent / "unit" / "llm"), str(HERE.parent / "unit" / "orchestrator")]

from llm_fakes import MemoryStateStore, make_settings  # noqa: E402
from mgr_kit import make_item, make_kit  # noqa: E402
from test_crash_recovery import _crash_with_reservation, _restart  # noqa: E402
from test_matrix_components import Before, fixed_script, rig  # noqa: E402,F401

from sentinel.domain.actions import CodeAction  # noqa: E402
from sentinel.domain.events import EventType  # noqa: E402
from sentinel.domain.run import Outcome, RunState  # noqa: E402
from sentinel.forge.github_api import GithubTransientError  # noqa: E402,I001
from sentinel.orchestrator import entry  # noqa: E402
from sentinel.orchestrator.recovery import ResumeRefused  # noqa: E402
from sink_support import make_writer, new_key  # noqa: E402


@pytest.fixture(autouse=True)
def _contract_autouse(monkeypatch):  # the harness' read-at-tree contract (as the matrix tests)
    from orch_harness import contract_read_at_tree_in_reproducing

    contract_read_at_tree_in_reproducing(monkeypatch)


# --- M5: the production composition --------------------------------------------------------------


def test_m5_make_run_manager_settles_through_the_process_ledger_and_registers_the_ramp_signal(
    tmp_path,
):
    from sentinel.wiring import make_run_manager

    settings = make_settings(tmp_path)
    writer = make_writer(settings.data_dir, new_key())
    store = MemoryStateStore()
    manager = make_run_manager(
        settings, create_run=lambda *a, **k: None, start_run=lambda h: Outcome.FIXED,
        state_store=store, events=writer, index=writer.index)
    ledger = entry.process_ledger(settings, state_store=store, events=writer)
    deps = manager.deps
    assert deps.settle_reservations.__self__ is ledger  # the SAME instance the runs reserve through
    assert deps.unattributed_reservations.__self__ is ledger
    assert deps.ledger is writer.index
    assert entry._RAMP_HANDLER == manager.note_ramp_limit  # noqa: SLF001
    before = manager.limit
    entry._ramp_limit_signal()  # noqa: SLF001
    assert manager.limit == max(1, before // 2)
    entry.register_ramp_limit_handler(None)


def test_m5_build_orchestrator_takes_the_ledger_and_the_ramp_callback():
    import inspect

    params = inspect.signature(entry.build_orchestrator).parameters
    assert params["ledger"].default is None and params["on_ramp_limit"].default is None


# --- L2: an unpersisted retry.scheduled ends the run ---------------------------------------------


def test_l2_an_unpersisted_retry_event_ends_the_run_error(tmp_path):
    h, faults, _, sleeper = rig(
        tmp_path, {CodeAction.OPEN_PR: [Before(GithubTransientError("x", status=503))] * 5})
    original = h.orch._write  # noqa: SLF001

    def write(run_id, state, etype, *args, **kwargs):
        if etype is EventType.RETRY_SCHEDULED:
            return False
        return original(run_id, state, etype, *args, **kwargs)

    h.orch._write = write  # noqa: SLF001
    _, outcome = h.run(fixed_script())
    assert outcome is Outcome.ERROR
    assert faults.calls.count("open_pr") == 1 and sleeper.delays == []


# --- L3: a refused resume keeps the recorded outcome ---------------------------------------------


def test_l3_a_refused_resume_is_not_recorded_as_an_item_error(tmp_path):
    kit = make_kit(tmp_path)
    kit.manager.submit(make_item("never resumed"), "judge")
    adm = kit.manager.admit_next()
    assert adm is not None
    kit.manager.deps.writer.end(adm.item.run_id, Outcome.INTERRUPTED, None, "crashed")
    kit.engine.raises = ResumeRefused("never resumed")
    assert kit.manager.run_admitted(adm) is Outcome.INTERRUPTED
    assert kit.manager.store.get(adm.item.item_id).outcome == "INTERRUPTED"


# --- L4: every terminal writer leaves INTERRUPTED and CANCELLED runs alone -----------------------


def test_l4_no_terminal_writer_moves_an_interrupted_run(tmp_path):
    from sentinel.wiring import CancelledRunCloser

    kit = make_kit(tmp_path)
    item = kit.manager.submit(make_item("interrupted"), "judge")
    writer = kit.manager.deps.writer
    assert writer.end(item.run_id, Outcome.INTERRUPTED, None, "crashed")
    closer = CancelledRunCloser(events=kit.writer, index=kit.writer.index, report_dir=kit.reports)
    closer((item.run_id,))  # the kill hand-off for a run that is no longer QUEUED
    writer.close_orphans(kit.writer.index.read_run(item.run_id).work_item_id)
    assert closer.closed == []
    kit.manager.recover_dead()  # the dead-owner sweep
    run = kit.writer.index.read_run(item.run_id)
    assert run.state is RunState.ENDED and run.outcome is Outcome.INTERRUPTED


def test_l4_a_cancelled_run_is_not_ended_again_by_the_orchestrator(tmp_path):
    from orch_harness import make_harness

    h = make_harness(tmp_path)
    handle = h.orch.create_run(h.work_item(), "judge")
    assert h.orch.end_unstarted(handle, Outcome.CANCELLED, "killed") is Outcome.CANCELLED
    assert h.orch.end_unstarted(handle, Outcome.ERROR, "again") is Outcome.CANCELLED
    run = h.writer.index.read_run(handle.run_id)
    assert run.outcome is Outcome.CANCELLED
    with pytest.raises(ResumeRefused):
        h.orch.start_run(handle)


# --- L5: an ENDED run without its report gets one ------------------------------------------------


def test_l5_a_crash_after_the_ended_record_still_gets_its_report(tmp_path):
    kit = make_kit(tmp_path)
    item = kit.manager.submit(make_item("lost report"), "judge")
    writer = kit.manager.deps.writer
    assert writer.end(item.run_id, Outcome.INTERRUPTED, None, "crashed", notes=("n",))
    report = kit.reports / f"{item.run_id}.md"
    report.unlink()  # the crash happened after save_run(ENDED), before the report
    assert writer.end(item.run_id, Outcome.INTERRUPTED, None, "crashed", notes=("n",))
    assert report.is_file() and "INTERRUPTED" in report.read_text()
    first = report.read_text()
    assert writer.end(item.run_id, Outcome.INTERRUPTED, None, "crashed")  # never rewritten
    assert report.read_text() == first


# --- L7: containers reaped are reported per run --------------------------------------------------


def test_l7_the_reconciler_passes_reaped_containers_per_run(tmp_path):
    kit, info, settings, store = _crash_with_reservation(tmp_path)
    manager, _ = _restart(kit, settings, store)
    report = manager.startup(reaped={info["run"]: ("mine-1",), "01OTHERRUN": ("other-9",)})
    (interrupted,) = report.interrupted_reports
    assert interrupted.containers_reaped == ("mine-1",)
    text = (kit.reports / f"{info['run']}.md").read_text()
    assert "mine-1" in text and "other-9" not in text
    assert Decimal("0.25") == interrupted.settled_total
