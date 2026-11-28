# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Regression tests for the independent review P3-03r (H1-H5, M1-M10, quick LOWs). Each one is
the reviewer's reproduction, inverted: it failed on the reviewed head f58feec and passes now."""

from __future__ import annotations

import os
import resource
import subprocess
import sys
import textwrap
import threading
import time
from decimal import Decimal
from pathlib import Path

import pytest
from mgr_kit import make_item, make_kit, sha

from sentinel.domain.common import Actor, utc_now
from sentinel.domain.run import (
    KillChannel,
    KillScope,
    KillSwitchRecord,
    Outcome,
    RunState,
)
from sentinel.domain.seams import Trigger
from sentinel.orchestrator.manager import (
    AlreadyRunning,
    Dispatcher,
    ManagerConfig,
    SubmitStatus,
    Watcher,
)
from sentinel.orchestrator.manager import store as store_mod

TRIGGER = Trigger(actor=Actor.SYSTEM, channel="inbox")
HERE = Path(__file__).resolve().parent
PATHS = os.pathsep.join([str(HERE), str(HERE.parents[2])])


def _ingest(repo="roombook"):
    def ingest(data: bytes, name: str):
        return make_item(data.decode("utf-8", "replace"), repo=repo, key=sha(data + b"eml"))

    return ingest


def _kill(kit):
    kit.state.engage_kill(KillSwitchRecord(scope=KillScope.GLOBAL, engaged=True, reason="t",
                                           actor="operator", channel=KillChannel.CLI,
                                           engaged_at=utc_now()))


def _rearm(kit):
    kit.state.rearm_kill(kit.state.read_kill_switch().engaged_at, utc_now())


def _drain(kit):
    while (adm := kit.manager.admit_next()) is not None:
        kit.manager.run_admitted(adm)


def _watcher(kit, inbox, **kw):
    w = Watcher(kit.manager, inbox, kw.pop("ingest", _ingest()), profile="judge",
                trigger=TRIGGER, **kw)
    w.start()
    return w


# --- H1 / M3: a file refused as full is retried; rejected files do not starve new ones ------------


def test_h1_queue_full_file_is_read_again_after_the_queue_drains(tmp_path):
    kit = make_kit(tmp_path)  # defaults: per-channel cap 25
    inbox = tmp_path / "inbox"
    w = _watcher(kit, inbox)
    for i in range(30):
        (inbox / f"f{i:02}.eml").write_bytes(f"distinct report {i}".encode())
    w.poll_once()
    w.poll_once()
    assert kit.manager.store.count("QUEUED") == 25
    assert [n for n in kit.manager.store.notes() if n[0] == "backpressure"]  # fired, once
    _drain(kit)
    for _ in range(4):
        w.poll_once()
        _drain(kit)
    assert [p for p in inbox.iterdir() if p.is_file()] == []  # all 30 were processed
    assert len(kit.engine.started) == 30
    assert len([n for n in kit.manager.store.notes() if n[0] == "backpressure"]) <= 2
    w.close()


def test_m3_rejected_files_do_not_starve_new_ones(tmp_path):
    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"
    w = _watcher(kit, inbox, max_file_bytes=64, max_files_per_poll=10)
    for i in range(30):
        (inbox / f"junk{i:03}.eml").write_bytes(b"x" * 100)
    for _ in range(8):  # 10 candidates per poll: all 30 end rejected, then no longer counted
        w.poll_once()
    assert len(kit.manager.store.rejection_codes()) == 30
    (inbox / "zz-legit.eml").write_bytes(b"legit report")
    w.poll_once()
    w.poll_once()
    assert w.reads == 1 and kit.manager.store.count("QUEUED") == 1
    w.close()


# --- H2: after a rearm, older files are held, not started ---------------------------------------


def test_h2_files_from_before_the_rearm_are_held(tmp_path):
    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"
    w = Watcher(kit.manager, inbox, _ingest(), profile="judge", trigger=TRIGGER)
    disp = Dispatcher(kit.manager, poll_s=0.02, watcher=w)
    _kill(kit)
    disp.start()
    (inbox / "dropped-during-kill.eml").write_bytes(b"report dropped while stopped")
    time.sleep(0.2)
    _rearm(kit)
    time.sleep(0.5)
    assert kit.engine.started == [] and w.reads == 0
    assert w.held == ["dropped-during-kill.eml"]
    assert [n for n in kit.manager.store.notes() if n[0] == "held_after_rearm"]
    time.sleep(0.05)
    (inbox / "redropped.eml").write_bytes(b"report dropped while stopped")  # a human re-drops
    end = time.monotonic() + 5
    while not kit.engine.started and time.monotonic() < end:
        time.sleep(0.02)
    disp.stop()
    assert len(kit.engine.started) == 1  # only the new trigger ran


def test_h2_process_flag_blocks_admission(tmp_path):
    kit = make_kit(tmp_path)
    kit.manager.submit(make_item("q"), "judge")
    kit.manager.deps.process_flag = lambda: True  # the kill thread's in-memory flag
    assert kit.manager.admit_next() is None
    assert kit.manager.submit(make_item("n"), "judge").status is SubmitStatus.REFUSED_KILL


# --- H3: items of an exited process run, in order, and do not fill the caps ----------------------

CHILD = textwrap.dedent("""
    import sys
    from pathlib import Path
    from sink_support import make_writer
    from mgr_kit import FakeEngine, build_manager, make_item
    from sentinel.storage.state import SqliteStateStore
    root, key = Path(sys.argv[1]), sys.argv[2]
    writer = make_writer(root / "data", key)
    engine = FakeEngine(writer)
    mgr = build_manager(root, writer, engine, SqliteStateStore(writer.database), root / "STOP",
                        root / "reports")
    for i in range(int(sys.argv[3])):
        print(mgr.submit(make_item(f"ingest while busy {i}", repo="roombook"), "judge").status)
""")


def _child_submit(tmp_path, key, n):
    env = {**os.environ, "PYTHONPATH": PATHS}
    out = subprocess.run([sys.executable, "-c", CHILD, str(tmp_path), key, str(n)], env=env,
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    return out.stdout.split()


def test_h3_orphans_run_first_in_arrival_order(tmp_path):
    kit = make_kit(tmp_path)
    assert _child_submit(tmp_path, kit.key, 2) == ["queued", "queued"]  # `ingest` exited, busy
    older = kit.manager.store.items("QUEUED")
    newer = kit.manager.submit(make_item("later report", repo="roombook"), "judge")
    order = []
    while (adm := kit.manager.admit_next()) is not None:
        order.append(adm.item.item_id)
        kit.manager.run_admitted(adm)
    assert order == [i.item_id for i in older] + [newer.item_id]
    for item in older:  # the never-started orphan run is closed, not left QUEUED
        assert kit.writer.index.read_run(item.run_id).outcome is Outcome.NO_ACTION
    assert len(kit.engine.started) == 3
    again = kit.manager.submit(make_item("ingest while busy 0", repo="roombook"), "judge")
    assert again.status is SubmitStatus.DUPLICATE


def test_h3_orphans_do_not_fill_the_queue_for_good(tmp_path):
    kit = make_kit(tmp_path, max_queue=5, max_queue_per_channel=5)
    assert _child_submit(tmp_path, kit.key, 5) == ["queued"] * 5
    assert kit.manager.submit(make_item("new", repo="other"), "judge").status is SubmitStatus.REFUSED_FULL
    _drain(kit)
    assert kit.manager.submit(make_item("new", repo="other"), "judge").status is SubmitStatus.QUEUED


def test_h3_failed_adoption_blocks_only_its_own_repository(tmp_path):
    kit = make_kit(tmp_path)
    _child_submit(tmp_path, kit.key, 1)  # one orphan in "roombook"
    other = kit.manager.submit(make_item("other repo", repo="elsewhere"), "judge")
    real = kit.engine.create_run
    state = {"calls": 0}

    def flaky(wi, profile, trigger=None, **kw):
        state["calls"] += 1
        if wi.repo_id == "roombook":
            raise RuntimeError("cannot adopt")
        return real(wi, profile, trigger, **kw) if trigger else real(wi, profile, **kw)

    kit.manager.deps.create_run = flaky
    adm = kit.manager.admit_next()
    assert adm is not None and adm.item.item_id == other.item_id  # not head-of-line blocked
    assert kit.manager.state_of(kit.manager.store.items("QUEUED")[0].item_id) == "QUEUED"


# --- H4: liveness fails safe -----------------------------------------------------------------------

EMFILE_CHILD = textwrap.dedent("""
    import os, resource
    from sentinel.orchestrator.manager.store import pid_alive, process_start_token
    me = os.getpid(); tok = process_start_token(me)
    before = pid_alive(me, tok)
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, hard))
    fds = []
    try:
        while True:
            fds.append(os.open("/dev/null", os.O_RDONLY))
    except OSError:
        pass
    print(before, pid_alive(me, tok))
""")


def test_h4_pid_alive_stays_true_for_itself_under_emfile():
    out = subprocess.run([sys.executable, "-c", EMFILE_CHILD], capture_output=True, text=True,
                         timeout=60)
    assert out.stdout.split() == ["True", "True"], out.stderr
    assert resource  # imported for the child's parent side only


def test_h4_transient_proc_failure_never_interrupts_a_live_run(tmp_path, monkeypatch):
    kit = make_kit(tmp_path, recover_interval_s=0.0)
    kit.engine.gate = threading.Event()
    a = kit.manager.submit(make_item("long running", repo="r"), "judge")
    kit.manager.submit(make_item("waiting", repo="r"), "judge")
    adm = kit.manager.admit_next()
    t = threading.Thread(target=kit.manager.run_admitted, args=(adm,))
    t.start()
    assert kit.engine.entered.wait(10)
    monkeypatch.setattr(store_mod, "_read_stat", lambda pid: (None, "error"))
    assert kit.manager.admit_next() is None  # the repository stays locked
    assert kit.manager.recover_dead().interrupted == []
    kit.engine.gate.set()
    t.join(10)
    assert kit.manager.store.get(a.item_id).outcome == "FIXED"  # not INTERRUPTED
    assert kit.engine.max_overlap["r"] == 1


def test_h4_gone_needs_kill_to_agree(monkeypatch):
    monkeypatch.setattr(store_mod, "_read_stat", lambda pid: (None, "gone"))
    assert store_mod.pid_alive(os.getpid(), "") is True  # /proc says gone, kill(0) says alive
    assert store_mod.pid_alive(2_000_000_000, "") is False


def test_l4_other_boot_is_dead(monkeypatch):
    token = store_mod.process_start_token(os.getpid())
    boot, _, ticks = token.rpartition("/")
    assert store_mod.pid_alive(os.getpid(), token)
    assert not store_mod.pid_alive(os.getpid(), f"other-boot/{ticks}")


def test_l10_recovery_sweep_is_not_run_on_every_admission(tmp_path, monkeypatch):
    kit = make_kit(tmp_path, recover_interval_s=3600)
    calls = []
    real = kit.manager.recover_dead
    kit.manager.recover_dead = lambda: (calls.append(1), real())[1]
    for _ in range(5):
        kit.manager.admit_next()
    assert calls == []
    kit.manager.startup()
    assert calls == [1]


# --- H5: ingest gets the bytes of the checked descriptor, never a path -----------------------------


def test_h5_swap_after_open_cannot_redirect_the_read(tmp_path, monkeypatch):
    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"
    secret = tmp_path / "outside-secret.txt"
    secret.write_text("SECRET-OUTSIDE-INBOX")
    seen = []

    def ingest(data: bytes, name: str):
        seen.append(data)
        # the attacker swaps the name AFTER the watcher opened it: it changes nothing now
        os.unlink(inbox / name)
        os.symlink(secret, inbox / name)
        return make_item(data.decode(), key=sha(data + b"eml"))

    w = _watcher(kit, inbox, ingest=ingest)
    (inbox / "a.eml").write_bytes(b"benign")
    w.poll_once()
    w.poll_once()
    assert seen == [b"benign"]
    texts = [i.work_item for i in kit.manager.store.items("QUEUED")]
    assert texts and all("SECRET-OUTSIDE-INBOX" not in t for t in texts)
    w.close()


# --- M1: processed/ is a real directory ---------------------------------------------------------


def test_m1_processed_symlink_is_refused(tmp_path):
    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    os.symlink(elsewhere, inbox / "processed")
    w = Watcher(kit.manager, inbox, _ingest(), profile="judge", trigger=TRIGGER)
    with pytest.raises(ValueError):
        w.start()
    assert list(elsewhere.iterdir()) == []


# --- M2: transient failures are retried, then rejected; create_run errors leave the file -----------


def test_m2_rename_during_poll_is_not_a_rejection(tmp_path, monkeypatch):
    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"
    w = _watcher(kit, inbox)
    (inbox / "tmp-1").write_bytes(b"a real report")
    w.poll_once()
    real = Watcher._read_checked
    once = {"n": 1}

    def renaming(self, name, key):
        if once["n"]:
            once["n"] = 0
            os.rename(inbox / name, inbox / "final.eml")  # the delivery agent's final rename
        return real(self, name, key)

    monkeypatch.setattr(Watcher, "_read_checked", renaming)
    for _ in range(4):
        w.poll_once()
    assert kit.manager.store.rejection_codes() == []
    assert w.reads == 1 and kit.manager.store.count("QUEUED") == 1
    w.close()


def test_m2_poison_file_ends_rejected_after_bounded_retries(tmp_path):
    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"

    def bad(data, name):
        raise RuntimeError("parse failed")

    w = _watcher(kit, inbox, ingest=bad)
    (inbox / "poison.eml").write_bytes(b"x")
    for _ in range(10):
        w.poll_once()
    assert kit.manager.store.rejection_codes() == ["ingest_failed"]
    assert w.reads == 5


def test_m2_create_run_error_leaves_the_file_and_the_key_free(tmp_path):
    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"
    w = _watcher(kit, inbox)
    f = inbox / "a.eml"
    f.write_bytes(b"report")
    real = kit.engine.create_run
    kit.manager.deps.create_run = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x"))
    w.poll_once()
    w.poll_once()
    assert f.exists()
    kit.manager.deps.create_run = real
    w.poll_once()
    assert not f.exists() and kit.manager.store.count("QUEUED") == 1


# --- M4: a kill mid-poll stops the pass ----------------------------------------------------------------


def test_m4_kill_mid_poll_stops_reading(tmp_path):
    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"
    parsed = []

    def ingest(data, name):
        parsed.append(name)
        if len(parsed) == 1:
            _kill(kit)
        return make_item(data.decode(), key=sha(data + b"eml"))

    w = _watcher(kit, inbox, ingest=ingest)
    for i in range(5):
        (inbox / f"f{i}.eml").write_bytes(f"r{i}".encode())
    w.poll_once()
    w.poll_once()
    assert len(parsed) == 1
    w.close()


# --- M5: the kill thread still receives every queued run ID -----------------------------------------


def test_m5_backstop_does_not_steal_the_ids(tmp_path):
    kit = make_kit(tmp_path)
    rs = [kit.manager.submit(make_item(f"q{i}", repo=f"r{i}"), "judge") for i in range(10)]
    _kill(kit)
    assert kit.manager.admit_next() is None
    assert set(kit.manager.cancel_queued()) == {r.run_id for r in rs}


def test_m5_the_startup_under_a_kill_hands_ids_to_the_callback(tmp_path):
    """P4-INT D: the startup cancel under a persisted kill is the reconciler's (L-I10, L-I39),
    through `wiring.ManagerStartupRuns`; the dispatcher's own start no longer recovers."""
    from sentinel import wiring
    from sentinel.domain.sandbox import ContainerScope, LabelKillReport
    from sentinel.killswitch.reconciler import reconcile_startup

    class _Reaper:
        def reap_startup(self):
            return LabelKillReport(scope=ContainerScope.INSTANCE, duration_seconds=0.0)

    kit = make_kit(tmp_path)
    r = kit.manager.submit(make_item("q"), "judge")
    _kill(kit)
    got = []
    kit.manager.deps.on_cancelled = got.extend
    disp = Dispatcher(kit.manager, poll_s=0.05)
    disp.start()
    disp.stop()
    assert got == []  # no recovery at the dispatcher's start any more
    result = reconcile_startup(
        reaper=_Reaper(), ledger_reader=kit.writer.index, state_store=kit.state,
        event_sink=kit.writer, runs=wiring.ManagerStartupRuns(kit.manager, kit.writer.index),
        stop_file=kit.stop_file)
    assert result.queued_cancelled == (r.run_id,)
    assert got == [r.run_id]


# --- M6: the repository is released on every path -------------------------------------------------


@pytest.mark.parametrize("exc", [KeyboardInterrupt(), SystemExit(1)])
def test_m6_base_exception_releases_the_repository(tmp_path, exc):
    kit = make_kit(tmp_path)
    kit.engine.raises = exc
    kit.manager.submit(make_item("one", repo="r"), "judge")
    kit.manager.submit(make_item("two", repo="r"), "judge")
    adm = kit.manager.admit_next()
    with pytest.raises(type(exc)):
        kit.manager.run_admitted(adm)
    kit.engine.raises = None
    assert kit.manager.store.count("ACTIVE") == 0
    assert kit.manager.admit_next() is not None


def test_m6_writer_failure_in_error_path_still_releases(tmp_path):
    import sqlite3

    kit = make_kit(tmp_path)
    kit.engine.raises = RuntimeError("boom")
    kit.manager.submit(make_item("one", repo="r"), "judge")
    adm = kit.manager.admit_next()

    def end(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    kit.manager.deps.writer.end = end
    assert kit.manager.run_admitted(adm) is Outcome.ERROR
    assert kit.manager.store.count("ACTIVE") == 0


# --- M7: the daily cap is required and enforced ------------------------------------------------------


def test_m7_cap_is_required():
    with pytest.raises(ValueError):
        ManagerConfig()
    with pytest.raises(ValueError):
        ManagerConfig(day_cap_usd=None)


def test_m7_default_kit_cap_blocks_when_reached(tmp_path):
    kit = make_kit(tmp_path, day_cap_usd=Decimal("5"))
    kit.state.add_day_spend(utc_now().date(), Decimal("5"))
    kit.manager.submit(make_item("q"), "judge")
    assert kit.manager.admit_next() is None


# --- M8: a PENDING item cannot escape a kill ----------------------------------------------------------


def test_m8_pending_item_does_not_start_after_kill_and_rearm(tmp_path):
    kit = make_kit(tmp_path)
    real = kit.engine.create_run
    entered, release = threading.Event(), threading.Event()

    def slow_create(*a, **k):
        entered.set()
        assert release.wait(10)
        return real(*a, **k)

    kit.manager.deps.create_run = slow_create
    box = {}
    t = threading.Thread(target=lambda: box.update(r=kit.manager.submit(make_item("p"), "judge")))
    t.start()
    assert entered.wait(10)
    _kill(kit)
    kit.manager.cancel_queued()  # the stand-in kill thread
    _rearm(kit)
    release.set()
    t.join(10)
    assert kit.manager.state_of(box["r"].item_id) == "CANCELLED"
    assert kit.manager.admit_next() is None
    assert kit.engine.started == []


# --- M10: the runner lock comes before recovery, with or without a watcher ------------------------------


def test_m10_second_runner_refuses_before_recovery(tmp_path):
    kit = make_kit(tmp_path)
    d1 = Dispatcher(kit.manager, poll_s=0.05)
    d1.start()
    other = kit.new_manager()
    calls = []
    other.startup = lambda: calls.append("startup")
    with pytest.raises(AlreadyRunning):
        Dispatcher(other, poll_s=0.05).start()
    assert calls == []
    d1.stop()
    d2 = Dispatcher(other, poll_s=0.05)
    other.startup = lambda: None
    d2.start()
    d2.stop()


# --- LOWs ---------------------------------------------------------------------------------------------


def test_l3_recovery_keeps_the_real_outcome_of_an_ended_run(tmp_path, monkeypatch):
    kit = make_kit(tmp_path)
    r = kit.manager.submit(make_item("x"), "judge")
    adm = kit.manager.admit_next()
    assert adm is not None
    run = kit.writer.index.read_run(r.run_id)  # the run ended FIXED but the item row is stale
    ended = type(run).model_validate({**run.model_dump(), "state": RunState.ENDED,
                                      "outcome": Outcome.FIXED, "ended_at": utc_now()})
    kit.writer.index.save_run(ended)
    monkeypatch.setattr("sentinel.orchestrator.manager.core.pid_alive", lambda p, s: False)
    survivor = kit.new_manager()
    monkeypatch.setattr(survivor.store, "pid", 999_999_999)
    report = survivor.startup()
    assert report.interrupted == []
    assert survivor.store.get(r.item_id).outcome == "FIXED"


def test_l5_orphan_run_of_a_dead_submitter_is_closed(tmp_path, monkeypatch):
    kit = make_kit(tmp_path)
    item = make_item("half")
    handle = kit.engine.create_run(item, "judge")  # create_run done, item row never saved
    with kit.manager.store.tx() as conn:
        conn.execute("INSERT INTO keys (idem_key, first_item) VALUES (?,?)",
                     (item.idempotency_key, item.id))
        conn.execute(
            "INSERT INTO items (item_id, repo_id, channel, idem_key, state, profile, "
            "trigger_actor, trigger_chan, work_item, creator_pid, creator_start, created_at, "
            "updated_at) VALUES (?,?,?,?,'PENDING','judge','operator','cli','{}',?,?,'x','x')",
            (item.id, "roombook", "eml", item.idempotency_key, 999_999_999, "nope"))
    monkeypatch.setattr("sentinel.orchestrator.manager.core.pid_alive", lambda p, s: False)
    kit.manager.recover_dead()
    assert kit.writer.index.read_run(handle.run_id).state is RunState.ENDED


def test_l9_wait_note_resets_when_released_to_queue(tmp_path):
    kit = make_kit(tmp_path)
    r = kit.manager.submit(make_item("x"), "judge")
    with kit.manager.store.tx() as conn:
        conn.execute("UPDATE items SET wait_noted=1, state='ACTIVE' WHERE item_id=?", (r.item_id,))
    kit.manager._release_to_queue(r.item_id)
    assert not kit.manager.store.get(r.item_id).wait_noted


# === Re-check P3-03r (N1-N4, H4 residual): each failed on d3e0fec and passes now ==================


def _held_notes(mgr):
    return [d for n, d in mgr.store.notes() if n == "held_after_kill"]


def test_n1_item_queued_before_an_unseen_kill_never_starts_after_rearm(tmp_path):
    """No runner was up during the kill: `ingest` left the item QUEUED and exited, then `stop`
    and `rearm`. The next runner holds it by the persisted record and never adopts it."""
    kit = make_kit(tmp_path)
    assert _child_submit(tmp_path, kit.key, 1) == ["queued"]
    item = kit.manager.store.items("QUEUED")[0]
    _kill(kit)
    _rearm(kit)
    restarted = kit.new_manager()
    got = []
    restarted.deps.on_cancelled = got.extend
    report = restarted.startup()
    assert restarted.admit_next() is None
    assert kit.engine.started == []
    assert report.held_after_kill == [item.run_id] and got == [item.run_id]
    assert restarted.state_of(item.item_id) == "CANCELLED"
    assert _held_notes(restarted) == [item.run_id]
    assert kit.writer.index.read_run(item.run_id).outcome is None  # the manager wrote no record


def test_n1b_kill_and_rearm_between_two_passes_hold_the_item(tmp_path):
    kit = make_kit(tmp_path)
    old = kit.manager.submit(make_item("queued before the kill", repo="r"), "judge")
    _kill(kit)
    _rearm(kit)  # no admission pass saw the kill
    got = []
    kit.manager.deps.on_cancelled = got.extend
    assert kit.manager.admit_next() is None
    assert kit.manager.state_of(old.item_id) == "CANCELLED" and got == [old.run_id]
    time.sleep(0.01)  # a new trigger after the rearm (millisecond timestamps)
    new = kit.manager.submit(make_item("a new trigger", repo="r"), "judge")
    adm = kit.manager.admit_next()
    assert adm is not None and adm.item.item_id == new.item_id
    kit.manager.run_admitted(adm)
    assert kit.engine.started == [new.run_id]


def test_n1c_kill_and_rearm_during_create_run_cancel_the_item(tmp_path):
    kit = make_kit(tmp_path)
    real = kit.engine.create_run
    entered, release = threading.Event(), threading.Event()

    def slow_create(*a, **k):
        entered.set()
        assert release.wait(10)
        return real(*a, **k)

    kit.manager.deps.create_run = slow_create
    box = {}
    t = threading.Thread(target=lambda: box.update(r=kit.manager.submit(make_item("p"), "judge")))
    t.start()
    assert entered.wait(10)
    _kill(kit)
    _rearm(kit)  # no kill thread ran `cancel_queued`
    release.set()
    t.join(10)
    assert box["r"].status is SubmitStatus.REFUSED_KILL
    assert kit.manager.state_of(box["r"].item_id) == "CANCELLED"
    assert kit.manager.admit_next() is None and kit.engine.started == []


def test_n2_persistent_create_run_error_is_bounded_with_one_rejection(tmp_path):
    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"
    calls = {"n": 0}

    def failing(*a, **k):
        calls["n"] += 1
        raise ValueError("repository 'roombook' is not registered")  # a configuration error

    kit.manager.deps.create_run = failing
    w = _watcher(kit, inbox)
    (inbox / "a.eml").write_bytes(b"one report")
    for _ in range(40):
        w.poll_once()
    assert w.reads == 5 and calls["n"] == 5
    assert kit.manager.store.count("FAILED") == 5
    assert kit.manager.store.rejection_codes() == ["create_run_failed"]  # one record
    assert (inbox / "a.eml").exists()  # a rejected file stays in the inbox (L-G7)
    w.close()


def test_n3_a_sender_at_its_cap_stalls_no_other_sender(tmp_path):
    kit = make_kit(tmp_path, max_queue_per_sender=2)
    inbox = tmp_path / "inbox"

    def ingest(data, name):
        sender = "spoofed@example.org" if name.startswith("a") else "other@example.org"
        return make_item(data.decode(), sender=sender, key=sha(data + b"eml"))

    w = _watcher(kit, inbox, ingest=ingest)
    for i in range(3):  # cap 2: the third is refused at the sender cap
        (inbox / f"a{i}.eml").write_bytes(f"spoof {i}".encode())
    (inbox / "z-real.eml").write_bytes(b"a real report from someone else")
    for _ in range(10):
        w.poll_once()
    queued = kit.manager.store.items("QUEUED")
    assert [i.sender for i in queued].count("other@example.org") == 1
    assert w.reads == 4  # the capped file is not re-read while its sender stays at the cap
    assert not [n for n in kit.manager.store.notes() if n[0] == "backpressure"]
    assert (inbox / "a2.eml").exists()  # left for later, not seen
    _drain(kit)
    w.poll_once()
    assert not (inbox / "a2.eml").exists() and w.reads == 5  # read once the sender has room
    w.close()


def test_n4_future_mtime_file_dropped_during_the_kill_is_held(tmp_path):
    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"
    w = _watcher(kit, inbox)
    _kill(kit)
    f = inbox / "dropped-during-kill.eml"
    f.write_bytes(b"dropped while stopped")
    future = time.time_ns() + 3600 * 10**9
    os.utime(f, ns=(future, future))  # the writer sets mtime (touch -d, cp -p); ctime stays
    time.sleep(0.05)
    _rearm(kit)
    w.poll_once()
    w.poll_once()
    assert w.reads == 0 and w.held == ["dropped-during-kill.eml"]
    w.close()


def test_n4_a_file_from_the_rearm_millisecond_is_held(tmp_path):
    """The record keeps milliseconds: a file changed earlier in the rearm's own millisecond
    must not look newer than the rearm (deterministic: the rearm is set to that millisecond)."""
    from datetime import UTC, datetime, timedelta

    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"
    w = _watcher(kit, inbox)
    _kill(kit)
    f = inbox / "same-ms.eml"
    f.write_bytes(b"dropped while stopped")
    changed = min(f.stat().st_mtime_ns, f.stat().st_ctime_ns)
    at = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=changed // 1_000_000)
    kit.state.rearm_kill(kit.state.read_kill_switch().engaged_at, at)
    w.poll_once()
    w.poll_once()
    assert w.reads == 0 and w.held == ["same-ms.eml"]
    w.close()


def _system(kit, etype):
    import json

    path = kit.writer.layout.system_trace_path
    lines = path.read_text().splitlines() if path.exists() else []
    return [e for e in map(json.loads, filter(None, lines)) if e["type"] == etype]


def test_m9_pol19_wait_is_a_policy_decision_and_run_events_are_typed(tmp_path):
    kit = make_kit(tmp_path)
    first = kit.manager.submit(make_item("one", repo="r"), "judge")
    second = kit.manager.submit(make_item("two", repo="r"), "judge")
    assert kit.manager.admit_next() is not None
    assert kit.manager.admit_next() is None  # the second waits: POL-19 QUEUE
    pol = [e for e in kit.events(second.run_id) if e["type"] == "policy.decision"]
    assert len(pol) == 1 and pol[0]["actor"] == "policy" and pol[0]["state"] == "QUEUED"
    data = pol[0]["data"]
    assert (data["decision"], data["action"], data["requester"]) == ("QUEUE", "admit", "code")
    assert [r["rule_id"] for r in data["rules"]] == ["POL-19"] and data["counted"] is False
    types = [e["type"] for e in kit.events(first.run_id)]
    assert "manager.queued" in types and "manager.admitted" in types
    assert "plan.updated" not in types  # the stand-in is gone
    admitted = [e for e in kit.events(first.run_id) if e["type"] == "manager.admitted"][0]
    assert admitted["data"] == {"repo_id": "r", "active_runs": 1, "concurrency_limit": 1}
    dup = kit.manager.submit(make_item("one", repo="r"), "judge")
    ev = [e for e in kit.events(dup.run_id) if e["type"] == "manager.duplicate"]
    assert len(ev) == 1 and ev[0]["data"]["first_work_item_id"] == first.item_id
    assert ev[0]["data"]["first_run_id"] == first.run_id and ev[0]["data"]["duplicate_record"] == 1


def test_m9_watcher_and_admission_decisions_are_system_events(tmp_path):
    kit = make_kit(tmp_path, max_queue=2, max_queue_per_channel=10)
    inbox = tmp_path / "inbox"
    w = _watcher(kit, inbox, max_file_bytes=64)
    (inbox / "big.eml").write_bytes(b"x" * 100)
    for i in range(3):
        (inbox / f"f{i}.eml").write_bytes(f"report {i}".encode())
    w.poll_once()
    w.poll_once()
    rejected = _system(kit, "manager.rejected")
    assert [(e["data"]["code"], e["data"]["count"]) for e in rejected] == [("oversize", 1)]
    bp = _system(kit, "manager.backpressure")
    assert len(bp) == 1 and bp[0]["data"] == {"queue_depth": 2, "max_queue": 2}
    ids = {i.run_id for i in kit.manager.store.items("QUEUED")}
    _kill(kit)
    assert kit.manager.admit_next() is None
    _rearm(kit)
    assert kit.manager.admit_next() is None
    skipped = _system(kit, "manager.skipped")
    assert [e["data"]["reason"] for e in skipped] == ["kill", "kill_cancelled_queued"]
    assert set(skipped[1]["data"]["cancelled_queued_runs"]) == ids
    assert all(e["scope"] == "system" and e.get("run_id") is None for e in skipped + bp)
    w.close()


def test_m9_recovery_writes_one_system_event_only_when_it_finds_something(tmp_path, monkeypatch):
    kit = make_kit(tmp_path)
    a = kit.manager.submit(make_item("x"), "judge")
    assert kit.manager.admit_next() is not None  # ACTIVE, owned by this process
    monkeypatch.setattr("sentinel.orchestrator.manager.core.pid_alive", lambda p, s: False)
    survivor = kit.new_manager()
    monkeypatch.setattr(survivor.store, "pid", 999_999_999)
    survivor.startup()
    rec = _system(kit, "manager.recovered")
    assert len(rec) == 1 and rec[0]["data"]["interrupted_runs"] == [a.run_id]
    survivor.recover_dead()  # nothing left: no event
    assert len(_system(kit, "manager.recovered")) == 1


def test_h4_owner_in_another_pid_namespace_counts_as_alive():
    token = store_mod.process_start_token(os.getpid())
    boot, ns, ticks = token.split("/")
    assert ns == os.readlink("/proc/self/ns/pid")
    gone = 2_000_000_000  # no such PID here
    assert store_mod.pid_alive(gone, f"{boot}/{ns}/{ticks}") is False  # ours: judged, dead
    assert store_mod.pid_alive(gone, f"{boot}/pid:[1]/{ticks}") is True  # another namespace
    assert store_mod.pid_alive(gone, f"{boot}//{ticks}") is True  # its namespace unknown
    assert store_mod.pid_alive(gone, f"other-boot/pid:[1]/{ticks}") is False  # another boot
    assert store_mod.pid_alive(os.getpid(), token) is True
