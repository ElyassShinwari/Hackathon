# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Run manager core: dedupe (S16, TH-12), the per-repository lock (POL-19), the limit, the
gates, recovery and the terminal paths. Fakes of create_run and start_run; no model call."""

from __future__ import annotations

import threading
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from mgr_kit import Kit, make_item, make_kit, run_threads, sha

from sentinel.domain.common import utc_now
from sentinel.domain.grammars import ULID_RE, matches
from sentinel.domain.run import (
    BudgetStop,
    BudgetStopCause,
    KillChannel,
    KillScope,
    KillSwitchRecord,
    Outcome,
    ReasonCode,
    RunState,
)
from sentinel.orchestrator.manager import EXIT_BUSY, SubmitStatus


def _kill(kit: Kit) -> None:
    kit.state.engage_kill(
        KillSwitchRecord(
            scope=KillScope.GLOBAL,
            engaged=True,
            reason="test",
            actor="operator",
            channel=KillChannel.CLI,
            engaged_at=utc_now(),
        )
    )


def _budget_stop(kit: Kit) -> None:
    kit.state.engage_budget_stop(
        BudgetStop(
            engaged=True, cause=next(iter(BudgetStopCause)), detail="test", engaged_at=utc_now()
        )
    )


def _drain(kit: Kit) -> None:
    while (adm := kit.manager.admit_next()) is not None:
        kit.manager.run_admitted(adm)


# --- (a) S16, both timings ----------------------------------------------------------------------


def test_s16_second_is_duplicate_while_first_is_running(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    kit.engine.gate = threading.Event()
    first = kit.manager.submit(make_item("same bytes"), "judge")
    adm = kit.manager.admit_next()
    assert adm is not None
    worker = threading.Thread(target=kit.manager.run_admitted, args=(adm,))
    worker.start()
    assert kit.engine.entered.wait(10)
    second = kit.manager.submit(make_item("same bytes"), "judge")
    assert second.status is SubmitStatus.DUPLICATE and second.dup_of == first.item_id
    run = kit.writer.index.read_run(second.run_id)
    assert run.state is RunState.ENDED and run.outcome is Outcome.NO_ACTION
    assert run.reason is ReasonCode.ST_02
    report = (kit.reports / f"{second.run_id}.md").read_text()
    assert first.item_id in report and "Outcome: NO_ACTION" in report
    kit.engine.gate.set()
    worker.join(10)
    assert kit.engine.started == [first.run_id]  # start_run called once, never for the duplicate
    assert kit.manager.admit_next() is None


@pytest.mark.parametrize(
    "outcome",
    [
        Outcome.FIXED,
        Outcome.ERROR,
        Outcome.CANCELLED,
        Outcome.INTERRUPTED,
        Outcome.BUDGET_EXHAUSTED,
    ],
)
def test_s16_second_is_duplicate_after_any_first_outcome(tmp_path: Path, outcome: Outcome) -> None:
    kit = make_kit(tmp_path)
    kit.engine.outcome = outcome
    kit.manager.submit(make_item("same bytes"), "judge")
    _drain(kit)
    second = kit.manager.submit(make_item("same bytes"), "judge")
    assert second.status is SubmitStatus.DUPLICATE
    assert len(kit.engine.started) == 1


def test_byte_different_resend_is_not_a_duplicate(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    assert kit.manager.submit(make_item("a\n"), "judge").status is SubmitStatus.QUEUED
    assert kit.manager.submit(make_item("a\r\n"), "judge").status is SubmitStatus.QUEUED


# --- (b) dedupe race ---------------------------------------------------------------------------


def test_dedupe_race_50_threads(tmp_path: Path) -> None:
    kit = make_kit(tmp_path, max_queue=100, max_queue_per_channel=100)
    results = run_threads(50, lambda i: kit.manager.submit(make_item("one report"), "judge"))
    statuses = [r.status for r in results]
    assert statuses.count(SubmitStatus.QUEUED) == 1
    assert statuses.count(SubmitStatus.DUPLICATE) == 3
    assert statuses.count(SubmitStatus.DUPLICATE_COUNTED) == 46
    assert kit.manager.duplicate_counter(sha("one report" + "eml")) == 46
    _drain(kit)
    assert len(kit.engine.started) == 1
    assert kit.manager.store.count("DUPLICATE") == 3


def test_dedupe_race_two_managers_one_data_dir(tmp_path: Path) -> None:
    kit = make_kit(tmp_path, max_queue=100, max_queue_per_channel=100)
    other = kit.new_manager(max_queue=100, max_queue_per_channel=100)
    managers = [kit.manager, other]
    results = run_threads(40, lambda i: managers[i % 2].submit(make_item("one report"), "judge"))
    statuses = [r.status for r in results]
    assert statuses.count(SubmitStatus.QUEUED) == 1
    assert statuses.count(SubmitStatus.DUPLICATE) == 3
    assert statuses.count(SubmitStatus.DUPLICATE_COUNTED) == 36


def test_duplicate_record_cap_follows_config(tmp_path: Path) -> None:
    kit = make_kit(tmp_path, max_duplicate_records=1)
    statuses = [kit.manager.submit(make_item("x"), "judge").status for _ in range(4)]
    assert statuses == [
        SubmitStatus.QUEUED,
        SubmitStatus.DUPLICATE,
        SubmitStatus.DUPLICATE_COUNTED,
        SubmitStatus.DUPLICATE_COUNTED,
    ]


def test_failed_create_run_releases_the_key(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    real = kit.engine.create_run
    kit.manager.deps.create_run = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x"))
    assert kit.manager.submit(make_item("r"), "judge").status is SubmitStatus.ERROR
    kit.manager.deps.create_run = real
    assert kit.manager.submit(make_item("r"), "judge").status is SubmitStatus.QUEUED


# --- (c) lock race and POL-19 ------------------------------------------------------------------


def test_one_repo_never_overlaps_and_waiters_get_pol19(tmp_path: Path) -> None:
    kit = make_kit(tmp_path, max_concurrency=3, max_queue=100, max_queue_per_channel=100)
    repos = ["r1", "r2", "r3"]
    items = [make_item(f"report {i}", repo=repos[i % 3]) for i in range(12)]
    run_threads(12, lambda i: kit.manager.submit(items[i], "judge"))
    stop = threading.Event()

    def worker() -> None:
        while not stop.is_set():
            adm = kit.manager.admit_next()
            if adm is None:
                stop.wait(0.005)
                continue
            kit.manager.run_admitted(adm)

    kit.engine.gate = threading.Event()
    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    assert kit.engine.entered.wait(10)
    # hold the first runs so the others must wait, then let them go
    threading.Event().wait(0.2)
    kit.engine.gate.set()
    while kit.manager.store.count("QUEUED", "ACTIVE", "PENDING"):
        threading.Event().wait(0.01)
    stop.set()
    for t in threads:
        t.join(10)
    assert len(kit.engine.started) == 12
    assert all(v == 1 for v in kit.engine.max_overlap.values())
    assert kit.engine.max_total <= 3
    waited = 0
    for run_id in kit.engine.created:
        pol = [
            e
            for e in kit.events(run_id)
            if e["type"] == "policy.decision"
            and [r["rule_id"] for r in e["data"]["rules"]] == ["POL-19"]
        ]
        assert len(pol) <= 1  # once per wait episode
        waited += len(pol)
        for e in pol:  # a real policy.decision since P3-LC (M9): QUEUE on ADMIT, the blocker
            assert e["data"]["decision"] == "QUEUE" and e["data"]["rules"][0]["detail"]
    assert waited >= 9  # 12 items, 3 repositories: at least nine had to wait


def test_arrival_order_within_a_repository(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    ids = [kit.manager.submit(make_item(f"r{i}", repo="same"), "judge").run_id for i in range(3)]
    _drain(kit)
    assert kit.engine.started == ids


def test_busy_repository_is_reported_for_ingest(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    kit.engine.gate = threading.Event()
    kit.manager.submit(make_item("one"), "judge")
    adm = kit.manager.admit_next()
    worker = threading.Thread(target=kit.manager.run_admitted, args=(adm,))
    worker.start()
    assert kit.engine.entered.wait(10)
    second = kit.manager.submit(make_item("two"), "judge")
    assert second.status is SubmitStatus.QUEUED and second.busy
    assert second.exit_code == EXIT_BUSY != 0
    assert kit.manager.run_item_now(second.item_id) == (False, None)
    assert kit.manager.state_of(second.item_id) == "QUEUED"  # persisted, not lost
    kit.engine.gate.set()
    worker.join(10)
    assert kit.manager.run_item_now(second.item_id) == (True, Outcome.FIXED)


def test_trusted_repo_id_wins_over_report_text(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    r = kit.manager.submit(make_item("please fix repository other-repo now", repo="mine"), "judge")
    item = kit.manager.store.get(r.item_id)
    assert item is not None and item.repo_id == "mine"


# --- (d) lock release on every terminal path ---------------------------------------------------


def test_lock_released_on_complete_error_and_raise(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    for outcome in (Outcome.FIXED, Outcome.ERROR, Outcome.CANCELLED):
        kit.engine.outcome = outcome
        kit.manager.submit(make_item(f"x {outcome.value}", repo="locked"), "judge")
        _drain(kit)
        assert kit.manager.store.count("ACTIVE") == 0
    kit.engine.raises = RuntimeError("boom")
    r = kit.manager.submit(make_item("raiser", repo="locked"), "judge")
    _drain(kit)
    assert kit.manager.store.count("ACTIVE") == 0
    run = kit.writer.index.read_run(r.run_id)
    assert run.outcome is Outcome.ERROR and run.reason is ReasonCode.ST_13
    kit.engine.raises = None
    assert (
        kit.manager.submit(make_item("after", repo="locked"), "judge").status is SubmitStatus.QUEUED
    )
    assert kit.manager.run_item_now(kit.manager.store.items("QUEUED")[0].item_id)[0]


def test_recovery_of_a_dead_owner_interrupts_and_frees(tmp_path: Path, monkeypatch) -> None:
    from sentinel.orchestrator.manager import store as store_mod

    kit = make_kit(tmp_path)
    a = kit.manager.submit(make_item("running one", repo="r"), "judge")
    b = kit.manager.submit(make_item("queued behind", repo="r"), "judge")
    adm = kit.manager.admit_next()
    assert adm is not None and adm.item.item_id == a.item_id
    # the owner (this process) "dies": pretend its PID is gone
    live = store_mod.pid_alive
    monkeypatch.setattr(
        "sentinel.orchestrator.manager.core.pid_alive",
        lambda pid, start: False if pid == kit.manager.store.pid else live(pid, start),
    )
    survivor = kit.new_manager()
    monkeypatch.setattr(survivor.store, "pid", 999_999_999)  # the survivor is another process
    report = survivor.startup()
    assert report.interrupted == [a.run_id]
    run = kit.writer.index.read_run(a.run_id)
    assert run.state is RunState.ENDED and run.outcome is Outcome.INTERRUPTED
    assert (kit.reports / f"{a.run_id}.md").exists()
    types = [e["type"] for e in kit.events(a.run_id)]
    assert types[-1] == "trace.closed" and "run.outcome" in types
    assert survivor.state_of(a.item_id) == "DONE"
    assert survivor.state_of(b.item_id) == "QUEUED"  # stays queued, not cancelled
    assert kit.engine.started == []  # never resumed: start_run was not called by recovery
    # idempotent: a second recovery changes nothing
    assert survivor.recover_dead().interrupted == []


def test_live_owner_is_left_alone(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    r = kit.manager.submit(make_item("running"), "judge")
    adm = kit.manager.admit_next()
    assert adm is not None
    other = kit.new_manager()
    assert other.recover_dead().interrupted == []
    assert other.state_of(r.item_id) == "ACTIVE"


def test_two_recoverers_race_one_wins(tmp_path: Path, monkeypatch) -> None:
    kit = make_kit(tmp_path)
    r = kit.manager.submit(make_item("running"), "judge")
    adm = kit.manager.admit_next()
    assert adm is not None
    monkeypatch.setattr(
        "sentinel.orchestrator.manager.core.pid_alive",
        lambda pid, start: pid != kit.manager.store.pid,
    )
    managers = [kit.new_manager() for _ in range(4)]
    for i, m in enumerate(managers):
        monkeypatch.setattr(m.store, "pid", 900_000_000 + i)
    reports = run_threads(4, lambda i: managers[i].recover_dead())
    assert sum(len(x.interrupted) for x in reports) == 1
    assert kit.writer.index.read_run(r.run_id).outcome is Outcome.INTERRUPTED
    assert [e["type"] for e in kit.events(r.run_id)].count("run.outcome") == 1


def test_pending_item_of_a_dead_creator_releases_its_key(tmp_path: Path, monkeypatch) -> None:
    kit = make_kit(tmp_path)
    item = make_item("half submitted")
    with kit.manager.store.tx() as conn:  # a submit that died between its two steps
        conn.execute(
            "INSERT INTO keys (idem_key, first_item) VALUES (?,?)", (item.idempotency_key, item.id)
        )
        conn.execute(
            "INSERT INTO items (item_id, repo_id, channel, idem_key, state, profile, "
            "trigger_actor, trigger_chan, work_item, creator_pid, creator_start, created_at, "
            "updated_at) VALUES (?,?,?,?,'PENDING','judge','operator','cli','{}',?,?,'x','x')",
            (item.id, "roombook", "eml", item.idempotency_key, 999_999_999, "nope"),
        )
    report = kit.manager.recover_dead()
    assert report.abandoned_pending == [item.id]
    assert kit.manager.submit(make_item("half submitted"), "judge").status is SubmitStatus.QUEUED


# --- (e1) kill gate, (e2) budget gate ----------------------------------------------------------


def test_kill_gate_refuses_and_cancels_queue_without_manager_records(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    queued = [kit.manager.submit(make_item(f"q{i}", repo=f"r{i}"), "judge") for i in range(2)]
    _kill(kit)
    refused = kit.manager.submit(make_item("new"), "judge")
    assert refused.status is SubmitStatus.REFUSED_KILL and refused.exit_code == 3
    assert kit.manager.admit_next() is None  # the backstop only blocks; it takes no run IDs
    for q in queued:
        assert kit.manager.state_of(q.item_id) == "QUEUED"
    # the kill thread's hook still receives every ID (M5)
    assert set(kit.manager.cancel_queued()) == {q.run_id for q in queued}
    for q in queued:
        assert kit.manager.state_of(q.item_id) == "CANCELLED"
        assert kit.writer.index.read_run(q.run_id).outcome is None  # manager wrote no record
    kit.state.rearm_kill(kit.state.read_kill_switch().engaged_at, utc_now())
    assert kit.manager.admit_next() is None  # nothing starts by itself after a rearm
    assert kit.engine.started == []


def test_uncollected_kill_pending_items_are_cancelled_after_rearm(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    ids = {kit.manager.submit(make_item(f"q{i}", repo=f"r{i}"), "judge").run_id for i in range(12)}
    _kill(kit)
    assert kit.manager.admit_next() is None
    kit.state.rearm_kill(kit.state.read_kill_switch().engaged_at, utc_now())
    assert kit.manager.admit_next() is None
    assert kit.manager.store.count("QUEUED") == 0
    noted = {d for n, d in kit.manager.store.notes() if n == "kill_cancelled_queued"}
    assert noted == ids  # every ID, none truncated
    assert kit.engine.started == []


def test_stop_file_gate(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    kit.manager.submit(make_item("q"), "judge")
    kit.stop_file.write_text("stop")
    assert kit.manager.submit(make_item("n"), "judge").status is SubmitStatus.REFUSED_KILL
    assert kit.manager.admit_next() is None


def test_standin_kill_thread_hook(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    ids = {kit.manager.submit(make_item(f"q{i}", repo=f"r{i}"), "judge").run_id for i in range(3)}
    assert set(kit.manager.cancel_queued()) == ids
    assert kit.manager.store.count("QUEUED") == 0


def test_startup_under_persisted_kill_cancels_queue(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    r = kit.manager.submit(make_item("q"), "judge")
    _kill(kit)
    report = kit.new_manager().startup()
    assert report.cancelled_queued == [r.run_id]


def test_budget_stop_keeps_items_queued_until_rearm(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    r = kit.manager.submit(make_item("q"), "judge")
    _budget_stop(kit)
    assert kit.manager.admit_next() is None
    assert kit.manager.state_of(r.item_id) == "QUEUED"
    # a submit is still accepted (queued, busy), not lost
    r2 = kit.manager.submit(make_item("q2", repo="other"), "judge")
    assert r2.status is SubmitStatus.QUEUED and r2.busy
    kit.state.clear_budget_stop(kit.state.read_budget_stop().engaged_at, utc_now())
    assert kit.manager.admit_next() is not None


def test_daily_cap_waits_for_next_utc_day(tmp_path: Path) -> None:
    kit = make_kit(tmp_path, day_cap_usd=Decimal("10"))
    today = utc_now().date()
    clock = {"d": today}
    kit.manager.deps.today = lambda: clock["d"]
    kit.state.add_day_spend(today, Decimal("10"))
    r = kit.manager.submit(make_item("q"), "judge")
    assert kit.manager.admit_next() is None
    assert kit.manager.state_of(r.item_id) == "QUEUED"
    _budget_stop(kit)
    kit.state.clear_budget_stop(kit.state.read_budget_stop().engaged_at, utc_now())
    assert kit.manager.admit_next() is None  # rearm --budget does not lift the cap
    clock["d"] = today + timedelta(days=1)  # the fake clock reaches the next UTC day
    assert kit.manager.admit_next() is not None


# --- (f) lower(), (h) ULIDs, (j) no report text, caps -----------------------------------------


def test_lower_never_raises_never_below_one(tmp_path: Path) -> None:
    kit = make_kit(tmp_path, max_concurrency=3)
    assert kit.manager.lower() == 2 and kit.manager.lower() == 1
    assert kit.manager.lower() == 1 and kit.manager.lower(to=5) == 1
    kit2 = make_kit(tmp_path / "b", max_concurrency=4)
    assert kit2.manager.lower(to=2) == 2 and kit2.manager.lower(to=3) == 2
    assert kit2.manager.lower(to=0) == 1


def test_lowered_limit_applies_to_later_admissions(tmp_path: Path) -> None:
    kit = make_kit(tmp_path, max_concurrency=2)
    kit.manager.submit(make_item("a", repo="r1"), "judge")
    kit.manager.submit(make_item("b", repo="r2"), "judge")
    kit.manager.lower()
    assert kit.manager.admit_next() is not None
    assert kit.manager.admit_next() is None  # limit is now 1; the second waits, is not dropped
    assert kit.manager.store.count("QUEUED") == 1


def test_ids_are_ulids_unrelated_to_input_duplicates_included(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    rs = [kit.manager.submit(make_item("same"), "judge") for _ in range(2)]
    for r in rs:
        assert matches(ULID_RE, r.item_id) and matches(ULID_RE, r.run_id)
        assert sha("same") not in r.item_id


def test_events_carry_no_report_text(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    marker = "MARKER-" + sha("m")[:20]
    first = kit.manager.submit(make_item(f"body {marker}"), "judge")
    dup = kit.manager.submit(make_item(f"body {marker}"), "judge")
    other = kit.manager.submit(make_item(f"body {marker} 2", repo="r2"), "judge")
    kit.manager.admit_next()
    for run_id in (first.run_id, dup.run_id, other.run_id):
        assert marker not in "\n".join(str(e) for e in kit.events(run_id))
    assert marker not in (kit.reports / f"{dup.run_id}.md").read_text()


def test_queue_caps(tmp_path: Path) -> None:
    kit = make_kit(tmp_path, max_queue=3, max_queue_per_sender=2, max_queue_per_channel=10)
    assert kit.manager.submit(make_item("a", sender="s"), "judge").status is SubmitStatus.QUEUED
    assert kit.manager.submit(make_item("b", sender="s"), "judge").status is SubmitStatus.QUEUED
    full = kit.manager.submit(make_item("c", sender="s"), "judge")
    assert full.status is SubmitStatus.REFUSED_FULL and full.exit_code == 11
    assert kit.manager.submit(make_item("d", sender="t"), "judge").status is SubmitStatus.QUEUED
    assert (
        kit.manager.submit(make_item("e", sender="u"), "judge").status is SubmitStatus.REFUSED_FULL
    )
    # a duplicate is still answered when the queue is full (it adds no queue entry)
    assert kit.manager.submit(make_item("a", sender="s"), "judge").status is SubmitStatus.DUPLICATE


def test_queued_run_cancelled_by_kill_thread_is_indexed_not_started(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    r = kit.manager.submit(make_item("q"), "judge")
    # the kill thread ended the run (its own record); the manager only indexes it
    from sentinel.orchestrator.manager import TerminalWriter  # noqa: F401

    run = kit.writer.index.read_run(r.run_id)
    ended = type(run).model_validate(
        {
            **run.model_dump(),
            "state": RunState.ENDED,
            "outcome": Outcome.CANCELLED,
            "reason": ReasonCode.ST_12,
            "ended_at": utc_now(),
        }
    )
    kit.writer.index.save_run(ended)
    assert kit.manager.admit_next() is None
    assert kit.manager.state_of(r.item_id) == "CANCELLED"
    assert kit.engine.started == []
