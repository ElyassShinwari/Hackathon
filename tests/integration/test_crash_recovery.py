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


RESERVE_AND_DIE = """
import os, signal, sys
from decimal import Decimal
from pathlib import Path
sys.path[:0] = sys.argv[3:]
from llm_fakes import MemoryStateStore, RecordingSink, make_ledger, make_settings
settings = make_settings(Path(sys.argv[1]))
ledger = make_ledger(settings, MemoryStateStore(), RecordingSink())
ledger.register_run(sys.argv[2], run_usd=Decimal("5"), day_usd=Decimal("10"))
r = ledger.reserve(sys.argv[2], "fixer", "claude-sonnet-5-5", 1, Decimal("0.25"))
print(r.reservation_id, flush=True)
os.kill(os.getpid(), signal.SIGKILL)
"""


def _dead_owner_reserves(tmp_path: Path, run_id: str) -> str:
    """A real process reserves $0.25 for `run_id` on the ledger directory and dies by SIGKILL."""
    import subprocess

    done = subprocess.run(
        [sys.executable, "-c", RESERVE_AND_DIE, str(tmp_path / "ledger"), run_id,
         str(HERE.parent / "unit" / "llm"), str(HERE.parents[1] / "src")],
        capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == -9, done.stderr
    return done.stdout.split()[0]


def _crash_with_reservation(tmp_path: Path):
    """A child runner holds a run (ACTIVE) and dies by SIGKILL, and so does the process that
    held the run's open reservation."""
    kit = make_kit(tmp_path)
    child = _spawn("hold", tmp_path, kit.key_for_children())
    line = child.stdout.readline()
    assert line, child.stderr.read()
    info = json.loads(line)
    (tmp_path / "ledger").mkdir()
    settings = make_settings(tmp_path / "ledger")
    store = MemoryStateStore()
    info["rid"] = _dead_owner_reserves(tmp_path, info["run"])
    child.send_signal(signal.SIGKILL)
    child.wait(30)
    return kit, info, settings, store


def _restart(kit, settings, store, *, reaped=()):
    survivor = make_ledger(settings, store, RecordingSink())  # a new process: no memory of it
    deps = Deps(
        create_run=kit.engine.create_run, start_run=kit.engine.start_run, state_store=kit.state,
        stop_file=kit.stop_file, writer=kit.manager.deps.writer,
        settle_reservations=survivor.settle_orphaned_reservations,
        unattributed_reservations=survivor.unattributed_reservations)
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
    assert again.interrupted == [] and survivor.settle_orphaned_reservations(info["run"]) == ()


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

    def boom(run_id):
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


def test_the_manager_has_one_recovery_path_through_recover_interrupted(tmp_path, monkeypatch):
    """P3-03's own end-of-run write is gone: a dead run ends only through the one function."""
    import sentinel.orchestrator.manager.core as core

    kit, info, settings, store = _crash_with_reservation(tmp_path)
    manager, _ = _restart(kit, settings, store)
    seen: list[str] = []
    real = core.recover_interrupted

    def spy(run_id, reaped, tools):
        seen.append(run_id)
        return real(run_id, reaped, tools)

    monkeypatch.setattr(core, "recover_interrupted", spy)
    direct: list[str] = []
    real_end = manager.deps.writer.end

    def end(run_id, outcome, *args, **kwargs):
        direct.append(f"{run_id}:{outcome.value}")
        return real_end(run_id, outcome, *args, **kwargs)

    manager.deps.writer.end = end
    manager.startup()
    assert seen == [info["run"]]  # through the one function
    assert direct == [f"{info['run']}:INTERRUPTED"]  # and its single end call


# --- H1: only dead owners' reservations are settled, per run ------------------------------------


def _ledger_pair(tmp_path: Path):
    (tmp_path / "ledger").mkdir(exist_ok=True)
    settings = make_settings(tmp_path / "ledger")
    store = MemoryStateStore()
    return (settings, store, make_ledger(settings, store, RecordingSink()),
            make_ledger(settings, store, RecordingSink()))


def test_h1_two_live_ledgers_and_a_crashed_owner_settle_only_the_crashed_one(tmp_path):
    from sentinel.domain.common import new_ulid

    settings, store, live, daemon = _ledger_pair(tmp_path)
    live_run, dead_run = new_ulid(), new_ulid()
    live.register_run(live_run, run_usd=D("5"), day_usd=D("10"))
    held = live.reserve(live_run, "fixer", "claude-sonnet-5-5", 1, D("0.50"))
    dead_rid = _dead_owner_reserves(tmp_path, dead_run)

    assert daemon.settle_orphaned_reservations(live_run) == ()  # a live owner: never settled
    assert [rid for rid, _ in daemon.settle_orphaned_reservations(dead_run)] == [dead_rid]
    assert daemon.settle_orphaned_reservations(dead_run) == ()  # idempotent

    live.settle(held, D("0.10"))  # the live call ends at its real cost
    assert live.lifetime_total() == D("0.35")  # 0.25 (crashed, full value) + 0.10: no double
    days = daemon._data_day.load()  # noqa: SLF001
    assert sum(len(s.reservations) for s in days.values()) == 0


def test_h1_the_reviewers_race_no_longer_settles_a_live_reservation(tmp_path):
    from sentinel.domain.common import new_ulid

    _, _, live, daemon = _ledger_pair(tmp_path)
    run = new_ulid()
    live.register_run(run, run_usd=D("5"), day_usd=D("10"))
    r = live.reserve(run, "fixer", "claude-sonnet-5-5", 1, D("0.50"))
    assert daemon.settle_orphaned_reservations(run) == ()
    live.settle(r, D("0.10"))
    assert live.lifetime_total() == D("0.10")  # not 0.60


def test_h1_a_second_ledger_in_the_same_process_settles_nothing_live(tmp_path):
    from sentinel.domain.common import new_ulid

    _, _, orchestrator_ledger, manager_ledger = _ledger_pair(tmp_path)
    run = new_ulid()
    orchestrator_ledger.register_run(run, run_usd=D("5"), day_usd=D("10"))
    orchestrator_ledger.reserve(run, "fixer", "claude-sonnet-5-5", 1, D("0.25"))
    assert manager_ledger.settle_orphaned_reservations(run) == ()  # same pid: owner is alive


def test_h1_another_runs_dead_reservation_is_not_settled_for_this_run(tmp_path):
    from sentinel.domain.common import new_ulid

    _, _, _, daemon = _ledger_pair(tmp_path)
    run_a, run_b = new_ulid(), new_ulid()
    rid = _dead_owner_reserves(tmp_path, run_b)
    assert daemon.settle_orphaned_reservations(run_a) == ()
    assert [r for r, _ in daemon.settle_orphaned_reservations(run_b)] == [rid]


def test_h1_an_entry_without_an_owner_is_never_settled_and_is_listed(tmp_path):
    from sentinel.domain.common import new_ulid

    settings, store, _, daemon = _ledger_pair(tmp_path)
    run = new_ulid()
    rid = _dead_owner_reserves(tmp_path, run)
    # Rewrite the record as an older version would have: the same reservation, no owners.
    with daemon._data_day.record.locked():  # noqa: SLF001
        days = daemon._data_day.load()  # noqa: SLF001
        for state in days.values():
            state.owners.clear()
        daemon._data_day.store(days, next(iter(days)))  # noqa: SLF001
    assert daemon.settle_orphaned_reservations(run) == ()
    assert [r for r, _ in daemon.unattributed_reservations()] == [rid]


def test_h1_settling_adds_to_the_runs_persisted_usage_and_the_report_lists_unattributed(tmp_path):
    kit, info, settings, store = _crash_with_reservation(tmp_path)
    manager, survivor = _restart(kit, settings, store)
    report = manager.startup()
    assert report.interrupted == [info["run"]]
    run = kit.writer.index.read_run(info["run"])
    assert run.usage.usd_settled == D("0.25")
    (interrupted,) = report.interrupted_reports
    assert [rid for rid, _ in interrupted.settled_reservations] == [info["rid"]]
    assert interrupted.unattributed == ()


def test_h1_an_unattributed_reservation_is_named_for_a_human_in_the_report(tmp_path):
    kit = make_kit(tmp_path)
    item = kit.manager.submit(make_item("unattributed"), "judge")
    tools = tools_from_writer(
        kit.manager.deps.writer, None, None, unattributed=lambda: (("abc123", D("0.40")),))
    report = recover_interrupted(item.run_id, [], tools)
    assert report.ended and report.unattributed == (("abc123", D("0.40")),)
    text = (kit.reports / f"{item.run_id}.md").read_text()
    assert "unattributed open reservation abc123" in text and "settle by a human" in text
