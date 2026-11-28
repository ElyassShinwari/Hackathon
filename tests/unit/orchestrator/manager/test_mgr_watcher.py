# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The inbox watcher, the single-instance lock, the dispatcher and the S16 command."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest
from mgr_kit import Kit, make_item, make_kit, sha

from sentinel.domain.common import Actor, utc_now
from sentinel.domain.run import (
    KillChannel,
    KillScope,
    KillSwitchRecord,
    Outcome,
)
from sentinel.domain.seams import Trigger
from sentinel.domain.workitem import WorkItem
from sentinel.orchestrator.manager import AlreadyRunning, Dispatcher, Watcher
from sentinel.orchestrator.manager.s16 import deliver_twice

TRIGGER = Trigger(actor=Actor.SYSTEM, channel="inbox")


def _ingest(repo: str):
    def ingest(data: bytes, name: str) -> WorkItem:
        return make_item(data.decode("utf-8", "replace"), repo=repo, key=sha(data + b"eml"))

    return ingest


def _watcher(kit: Kit, inbox: Path, repo: str = "roombook", **kw) -> Watcher:
    w = Watcher(kit.manager, inbox, _ingest(repo), profile="judge", trigger=TRIGGER, **kw)
    w.start()
    return w


def _two_polls(w: Watcher) -> int:
    return w.poll_once() + w.poll_once()


def test_half_written_file_waits_then_is_read_once_and_moved(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"
    w = _watcher(kit, inbox)
    f = inbox / "report.eml"
    f.write_bytes(b"part")
    assert w.poll_once() == 0  # first sight: not yet stable
    f.write_bytes(b"part and more")  # still being written
    assert w.poll_once() == 0
    assert w.poll_once() == 1  # unchanged across two polls
    assert w.reads == 1
    assert not f.exists()
    assert len(list((inbox / "processed").iterdir())) == 1
    assert w.poll_once() == 0 and w.reads == 1  # never read twice
    item = kit.manager.store.items("QUEUED")[0]
    assert item.repo_id == "roombook" and item.trigger_actor == "system"
    assert item.trigger_chan == "inbox"
    w.close()


def test_new_delivery_of_same_bytes_is_a_duplicate_item(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"
    w = _watcher(kit, inbox)
    (inbox / "a.eml").write_bytes(b"identical")
    _two_polls(w)
    (inbox / "b.eml").write_bytes(b"identical")
    _two_polls(w)
    assert kit.manager.store.count("QUEUED") == 1
    assert kit.manager.store.count("DUPLICATE") == 1
    assert w.reads == 2
    w.close()


def test_symlink_hardlink_and_oversize_become_rejections(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"
    w = _watcher(kit, inbox, max_file_bytes=64)
    secret = tmp_path / "outside.txt"
    secret.write_text("outside the inbox")
    os.symlink(secret, inbox / "link.eml")
    (inbox / "orig.eml").write_bytes(b"x")
    os.link(inbox / "orig.eml", inbox / "hard.eml")
    (inbox / "big.eml").write_bytes(b"y" * 200)
    _two_polls(w)
    codes = sorted(kit.manager.store.rejection_codes())
    assert codes.count("not_regular") == 1 and codes.count("oversize") == 1
    assert codes.count("hard_link") == 1  # both names share one inode: one record
    assert w.reads == 0
    assert kit.manager.store.count("QUEUED", "PENDING") == 0
    assert (inbox / "link.eml").is_symlink()  # left in place, never followed or moved
    w.poll_once()
    assert len(kit.manager.store.rejection_codes()) == len(codes)  # not re-recorded
    w.close()


def test_nothing_is_read_while_kill_or_stop_file(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"
    w = _watcher(kit, inbox)
    (inbox / "a.eml").write_bytes(b"one")
    w.poll_once()
    kit.stop_file.write_text("x")
    assert _two_polls(w) == 0 and w.reads == 0
    kit.stop_file.unlink()
    kit.state.engage_kill(
        KillSwitchRecord(
            scope=KillScope.GLOBAL,
            engaged=True,
            reason="t",
            actor="operator",
            channel=KillChannel.CLI,
            engaged_at=utc_now(),
        )
    )
    assert _two_polls(w) == 0 and w.reads == 0
    assert (inbox / "a.eml").exists()  # stays in the inbox (L-G7)
    time.sleep(0.05)  # the held file is clearly older than the rearm
    kit.state.rearm_kill(kit.state.read_kill_switch().engaged_at, utc_now())
    _two_polls(w)
    assert w.reads == 0 and w.held == ["a.eml"]  # older than the rearm: held (L-G35, KS-I5)
    time.sleep(0.05)
    (inbox / "b.eml").write_bytes(b"one")  # a human re-drops it: a new trigger
    _two_polls(w)
    assert w.reads == 1
    w.close()


def test_backpressure_one_note_per_episode(tmp_path: Path) -> None:
    kit = make_kit(tmp_path, max_queue=2, max_queue_per_channel=10)
    inbox = tmp_path / "inbox"
    w = _watcher(kit, inbox)
    for i in range(5):
        (inbox / f"f{i}.eml").write_bytes(f"report {i}".encode())
    w.poll_once()
    for _ in range(4):
        w.poll_once()
    assert kit.manager.store.count("QUEUED") == 2
    assert w.reads == 3  # two taken; the third was refused as full and the pass stopped
    notes = [n for n in kit.manager.store.notes() if n[0] == "backpressure"]
    assert len(notes) == 1  # one event per episode, not per poll
    w.close()


def test_every_item_carries_the_inbox_repo_whatever_the_text_says(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"
    w = _watcher(kit, inbox, repo="bound-repo")
    (inbox / "a.eml").write_bytes(b"fix repository evil-repo please")
    _two_polls(w)
    assert [i.repo_id for i in kit.manager.store.items("QUEUED")] == ["bound-repo"]
    w.close()


def test_crash_between_item_and_rename_does_not_duplicate(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"
    w = _watcher(kit, inbox)
    f = inbox / "a.eml"
    f.write_bytes(b"crashy")
    w.poll_once()
    real = Watcher._move_processed
    Watcher._move_processed = lambda *a, **k: None  # the process dies before the rename
    try:
        w.poll_once()
    finally:
        Watcher._move_processed = real
    assert f.exists() and kit.manager.store.count("QUEUED") == 1
    w2 = Watcher(kit.manager, inbox, _ingest("roombook"), profile="judge", trigger=TRIGGER)
    w.close()
    w2.start()
    _two_polls(w2)
    assert w2.reads == 0  # the seen table stopped a second read
    assert not f.exists() and kit.manager.store.count("QUEUED") == 1
    assert kit.manager.store.count("DUPLICATE") == 0  # no spurious duplicate
    w2.close()


def test_single_instance_per_data_dir(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    w1 = _watcher(kit, tmp_path / "inbox")
    other = kit.new_manager()
    w2 = Watcher(other, tmp_path / "inbox2", _ingest("roombook"), profile="judge", trigger=TRIGGER)
    with pytest.raises(AlreadyRunning):
        w2.start()
    w1.close()
    w2.start()  # the lock is free once the first watcher is gone
    w2.close()


def test_s16_command_against_dispatcher_both_timings(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    inbox = tmp_path / "inbox"
    src = tmp_path / "bug.eml"
    src.write_bytes(b"Subject: rooms clash\n\nbody")
    kit.engine.gate = threading.Event()
    w = Watcher(kit.manager, inbox, _ingest("roombook"), profile="judge", trigger=TRIGGER)
    disp = Dispatcher(kit.manager, poll_s=0.02, watcher=w)
    disp.start()
    try:
        deliver_twice(inbox, src)  # timing 1: both arrive while the first run is blocked
        assert kit.engine.entered.wait(10)
        _wait(lambda: kit.manager.store.count("DUPLICATE") == 1)
        assert len(kit.engine.started) == 1
        kit.engine.gate.set()
        _wait(lambda: kit.manager.store.count("ACTIVE", "QUEUED") == 0)
        deliver_twice(inbox, src)  # timing 2: after the first run finished (and the same twice)
        _wait(lambda: kit.manager.store.count("DUPLICATE") == 3)
        time.sleep(0.2)
        assert len(kit.engine.started) == 1
        assert kit.manager.store.count("DUPLICATE") == 3
        (key,) = {i.idem_key for i in kit.manager.store.items("DONE")}
        assert kit.manager.duplicate_counter(key) == 0  # 4 deliveries: 1 run + 3 records
    finally:
        kit.engine.gate.set()
        disp.stop()
    assert kit.engine.outcome is Outcome.FIXED


def _wait(cond, timeout: float = 15.0) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return
        time.sleep(0.01)
    raise AssertionError("condition not reached")
