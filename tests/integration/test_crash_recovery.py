# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-05 (i): crash recovery. A runner killed with SIGKILL mid-run leaves an ACTIVE item and open
reservations; at restart, through the one recovery path (`recover_interrupted`, reached from the
manager's `startup`/`recover_dead`, which P4-02a's reconciler calls), the run is INTERRUPTED with
a recovery report, its reservations are settled at their full value, its repository claim is
freed, and it is never resumed (02 §5; 16 L-I10, L-I25, L-I39, L-I47).

SCRIPTED FAULT INJECTION (L-J9): test results only.
"""

from __future__ import annotations

import json
import signal
import sys
from decimal import Decimal
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "unit" / "orchestrator" / "manager"),
                str(HERE.parent / "unit" / "llm"), str(HERE.parent / "unit" / "orchestrator")]

from llm_fakes import MemoryStateStore, RecordingSink, make_ledger, make_settings  # noqa: E402
from mgr_kit import make_item, make_kit  # noqa: E402
from test_mgr_processes import _spawn  # noqa: E402

from sentinel.domain.run import Outcome, RunState  # noqa: E402
from sentinel.orchestrator.manager import Deps, ManagerConfig, RunManager, SubmitStatus  # noqa: E402
from sentinel.orchestrator.recovery import (  # noqa: E402
    ResumeRefused,
    recover_interrupted,
    refuse_resume,
    tools_from_writer,
)

D = Decimal


def _crash_with_reservation(tmp_path: Path):
    """A child runner holds a run (ACTIVE) and dies by SIGKILL. A ledger of the same data
    directory, then discarded, plays the dead process's open reservation."""
    kit = make_kit(tmp_path)
    child = _spawn("hold", tmp_path, kit.key_for_children())
    line = child.stdout.readline()
    assert line, child.stderr.read()
    info = json.loads(line)
    (tmp_path / "ledger").mkdir()
    settings = make_settings(tmp_path / "ledger")
    store = MemoryStateStore()
    dead = make_ledger(settings, store, RecordingSink())
    dead.register_run(info["run"], run_usd=D("5"), day_usd=D("10"))
    reservation = dead.reserve(info["run"], "fixer", "claude-sonnet-5-5", 1, D("0.25"))
    assert not hasattr(reservation, "refusal") and reservation.worst_case_usd == D("0.25")
    child.send_signal(signal.SIGKILL)
    child.wait(30)
    return kit, info, settings, store


def _restart(kit, settings, store, *, reaped=()):
    survivor = make_ledger(settings, store, RecordingSink())  # a new process: no memory of it
    deps = Deps(
        create_run=kit.engine.create_run, start_run=kit.engine.start_run, state_store=kit.state,
        stop_file=kit.stop_file, writer=kit.manager.deps.writer,
        settle_reservations=survivor.settle_orphaned_reservations)
    manager = RunManager(kit.root / "data", deps, ManagerConfig(day_cap_usd=D("1000000")))
    return manager, survivor


def test_restart_interrupts_the_run_settles_reservations_and_frees_the_claim(tmp_path):
    kit, info, settings, store = _crash_with_reservation(tmp_path)
    queued = kit.manager.submit(make_item("waits", repo="elsewhere"), "judge")
    manager, survivor = _restart(kit, settings, store)
    before = survivor._data_day.load()  # noqa: SLF001
    assert sum(len(s.reservations) for s in before.values()) == 1  # the open reservation

    report = manager.startup(reaped=("sentinel-container-1",))

    assert report.interrupted == [info["run"]]
    (interrupted,) = report.interrupted_reports
    assert interrupted.ended and interrupted.run_id == info["run"]
    assert interrupted.containers_reaped == ("sentinel-container-1",)
    assert interrupted.settled_total == D("0.25")
    assert interrupted.last_state == "QUEUED" and interrupted.attempts
    run = kit.writer.index.read_run(info["run"])
    assert run.state is RunState.ENDED and run.outcome is Outcome.INTERRUPTED
    text = (kit.reports / f"{info['run']}.md").read_text()
    assert "INTERRUPTED" in text and "not resumed" in text
    assert "containers reaped: sentinel-container-1" in text
    assert "settled at their full value" in text and "0.25" in text
    # Spend is never under-counted: moved from open to settled in the data-dir day record.
    after = survivor._data_day.load()  # noqa: SLF001
    assert sum(len(s.reservations) for s in after.values()) == 0
    assert sum((s.settled for s in after.values()), D("0")) >= D("0.25")
    assert store.read_day_spend(next(iter(after))).usd >= D("0.25")
    # The POL-19 claim is free: the item is DONE, another item of that repository may start.
    assert manager.state_of(info["item"]) == "DONE"
    assert manager.state_of(queued.item_id) == "QUEUED"  # stays queued
    # Idempotent: a second pass recovers nothing and settles nothing twice.
    again = manager.startup()
    assert again.interrupted == [] and survivor.settle_orphaned_reservations() == ()


def test_a_restarted_run_is_never_resumed_and_a_resubmit_is_a_duplicate(tmp_path):
    kit, info, settings, store = _crash_with_reservation(tmp_path)
    manager, _ = _restart(kit, settings, store)
    manager.startup()
    assert manager.admit_next() is None  # nothing is admitted: the dead run is not re-queued
    assert info["run"] not in kit.engine.started
    again = manager.submit(make_item("crashing report"), "judge")
    assert again.status is SubmitStatus.DUPLICATE  # re-ingest of the same item: NO_ACTION


def test_no_path_moves_an_interrupted_or_cancelled_run_to_another_outcome(tmp_path):
    kit, info, settings, store = _crash_with_reservation(tmp_path)
    manager, _ = _restart(kit, settings, store)
    manager.startup()
    writer = manager.deps.writer
    for outcome in (Outcome.ERROR, Outcome.NO_ACTION, Outcome.INTERRUPTED):
        assert writer.end(info["run"], outcome, None, "second end") is True  # idempotent
    assert kit.writer.index.read_run(info["run"]).outcome is Outcome.INTERRUPTED
    run = kit.writer.index.read_run(info["run"])
    with pytest.raises(ResumeRefused):
        refuse_resume(run)
    cancelled = run.model_copy(update={"outcome": Outcome.CANCELLED})
    with pytest.raises(ResumeRefused):
        refuse_resume(cancelled)
    refuse_resume(run.model_copy(update={"outcome": Outcome.FIXED}))  # others are not blocked
    refuse_resume(None)


def test_recover_interrupted_lists_every_ledger_entry_and_names_the_in_doubt_ones(tmp_path):
    from sentinel.domain.common import utc_now
    from sentinel.domain.evidence import LedgerAction, LedgerEntry, LedgerStatus

    kit = make_kit(tmp_path)
    item = kit.manager.submit(make_item("ledger report"), "judge")
    now = utc_now()

    def entry(action, status):
        return LedgerEntry(run_id=item.run_id, action=action, target="t", status=status,
                           idempotency_key=f"{item.item_id}:{action.value}",
                           created_at=now, updated_at=now)

    class Ledger:
        def entries_for_run(self, run_id):
            return (entry(LedgerAction.PUSH_BRANCH, LedgerStatus.INTENT),
                    entry(LedgerAction.PUSH_BRANCH, LedgerStatus.COMMITTED),
                    entry(LedgerAction.OPEN_PR, LedgerStatus.INTENT))

    tools = tools_from_writer(kit.manager.deps.writer, Ledger(), None)
    report = recover_interrupted(item.run_id, ["c1"], tools)
    assert report.ended
    assert len(report.ledger) == 2 and len(report.in_doubt) == 1
    assert "open_pr" in report.in_doubt[0] and "IN_DOUBT" in report.in_doubt[0]
    text = (kit.reports / f"{item.run_id}.md").read_text()
    assert "IN_DOUBT entries for a human" in text and "open_pr" in text


def test_a_settle_that_fails_never_blocks_the_interrupted_record(tmp_path):
    kit = make_kit(tmp_path)
    item = kit.manager.submit(make_item("settle fails"), "judge")

    def boom():
        raise OSError("record not writable")

    report = recover_interrupted(
        item.run_id, [], tools_from_writer(kit.manager.deps.writer, None, boom))
    assert report.ended and report.settled_reservations == ()  # the reservation stays counted
    assert kit.writer.index.read_run(item.run_id).outcome is Outcome.INTERRUPTED


def test_start_run_of_an_interrupted_run_is_refused(tmp_path):
    from orch_harness import make_harness

    h = make_harness(tmp_path)
    handle = h.orch.create_run(h.work_item(), "judge")
    from sentinel.orchestrator.manager import TerminalWriter

    writer = TerminalWriter(events=h.writer, index=h.writer.index, report_dir=tmp_path / "reports")
    assert writer.end(handle.run_id, Outcome.INTERRUPTED, None, "crashed", notes=("n",))
    with pytest.raises(ResumeRefused):
        h.orch.start_run(handle)
    assert h.forge.calls == []


def test_the_manager_has_one_recovery_path_through_recover_interrupted(tmp_path):
    """P3-03's own end-of-run write is gone from `recover_dead`: it calls `recover_interrupted`."""
    import inspect

    source = inspect.getsource(RunManager.recover_dead)
    assert "recover_interrupted(" in source
    assert "Outcome.INTERRUPTED, None" not in source  # no second, inline INTERRUPTED writer
