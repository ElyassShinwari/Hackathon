# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Fail closed, the slow writer, and the torn tail (P2-03 acceptance (d), (e), (k); 14 L83;
16 L-I24)."""

from __future__ import annotations

import errno
import fcntl
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path

import pytest

from sentinel.audit.writer import EventWriter
from sentinel.domain.common import new_ulid
from sentinel.domain.events import EventScope
from sink_support import (
    check_chain,
    heartbeat,
    make_writer,
    new_key,
    run_created,
    run_trace_path,
    system_event,
)


@pytest.fixture
def key() -> str:
    return new_key()


def _lock_path(writer: EventWriter, run_id: str) -> Path:
    path = writer.layout.run_trace_path(run_id)
    return path.with_name(path.name + ".lock")


def test_d_disk_full_leaves_nothing_partly_written(
    tmp_path: Path, key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id = new_ulid()
    w.write(run_created(run_id))
    w.write(heartbeat(run_id))
    path = run_trace_path(tmp_path / "data", run_id)
    before = path.read_bytes()

    def half_then_full(fd: int, data: bytes) -> None:
        os.write(fd, data[: len(data) // 2])
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(w, "_write_bytes", half_then_full)
    result = w.write(heartbeat(run_id))
    assert not result.persisted and result.error_class == "disk_full"
    assert path.read_bytes() == before  # the half line was removed, nothing else touched
    assert w.index.anchor(EventScope.RUN, run_id).seq == 2
    monkeypatch.undo()
    after = w.write(heartbeat(run_id))
    assert after.persisted and after.seq == 3  # gap-free
    assert check_chain(path, key, run_id) == 3


def test_d_fsync_failure_is_not_acknowledged(
    tmp_path: Path, key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id = new_ulid()
    w.write(run_created(run_id))
    path = run_trace_path(tmp_path / "data", run_id)
    before = path.read_bytes()

    def failing_fsync(_fd: int) -> None:
        raise OSError(errno.EIO, "I/O error")

    monkeypatch.setattr("sentinel.audit.writer.os.fsync", failing_fsync)
    result = w.write(heartbeat(run_id))
    assert result.error_class == "io_error"
    monkeypatch.undo()
    assert path.read_bytes() == before
    assert w.write(heartbeat(run_id)).seq == 2


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
def test_d_read_only_trace_directory_fails_closed(tmp_path: Path, key: str) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id = new_ulid()
    w.write(run_created(run_id))
    runs_dir = w.layout.runs_dir
    before = run_trace_path(tmp_path / "data", run_id).read_bytes()
    other = new_ulid()
    runs_dir.chmod(0o500)
    try:
        assert w.write(run_created(other)).error_class == "io_error"
        assert not w.layout.run_trace_path(other).exists()
    finally:
        runs_dir.chmod(0o700)
    # The existing file can still be appended to only if its own lock file is creatable; here
    # the lock file already exists, so a write to the existing trace works with a read-only dir
    assert run_trace_path(tmp_path / "data", run_id).read_bytes() == before


def test_a_failed_index_update_does_not_fail_the_write_and_is_replayed(
    tmp_path: Path, key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id = new_ulid()
    w.write(run_created(run_id))

    def broken(*_a: object, **_k: object) -> None:
        raise RuntimeError("index down")

    monkeypatch.setattr("sentinel.audit.writer.apply_event", broken)
    lagging = w.write(heartbeat(run_id))
    assert lagging.persisted and lagging.seq == 2  # the JSONL has it: that is the truth
    monkeypatch.undo()
    assert w.index.anchor(EventScope.RUN, run_id).seq == 1
    nxt = w.write(heartbeat(run_id))  # replays seq 2 first, then appends seq 3
    assert nxt.seq == 3
    assert w.index.anchor(EventScope.RUN, run_id).seq == 3
    assert [e.seq for e in w.index.events_since(EventScope.RUN, run_id, 0, 10)] == [1, 2, 3]


def test_e_a_slow_writer_completes_later_in_order(tmp_path: Path, key: str) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id = new_ulid()
    w.write(run_created(run_id))
    lock_fd = os.open(_lock_path(w, run_id), os.O_RDWR)
    fcntl.flock(lock_fd, fcntl.LOCK_EX)  # a test hook: someone else holds the trace lock
    pool = ThreadPoolExecutor(max_workers=4)
    try:
        slow = pool.submit(w.write, heartbeat(run_id, summary="slow-1"))
        with pytest.raises(FutureTimeout):
            slow.result(timeout=0.2)  # the 200 ms wrapper gives up (L29)
        more = pool.submit(w.write, heartbeat(run_id, summary="slow-2"))
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)
    results = [slow.result(timeout=10), more.result(timeout=10)]
    pool.shutdown()
    assert all(r.persisted for r in results)
    assert sorted(r.seq for r in results) == [2, 3]
    assert w.write(heartbeat(run_id)).seq == 4
    assert check_chain(run_trace_path(tmp_path / "data", run_id), key, run_id) == 4


def test_a_lock_that_is_never_released_times_out_and_writes_nothing(
    tmp_path: Path, key: str
) -> None:
    w = make_writer(tmp_path / "data", key, lock_timeout_s=0.1)
    run_id = new_ulid()
    w.write(run_created(run_id))
    before = run_trace_path(tmp_path / "data", run_id).read_bytes()
    lock_fd = os.open(_lock_path(w, run_id), os.O_RDWR)
    fcntl.flock(lock_fd, fcntl.LOCK_EX)
    try:
        result = w.write(heartbeat(run_id))
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)
    assert result.error_class == "lock_timeout"
    assert run_trace_path(tmp_path / "data", run_id).read_bytes() == before
    assert w.write(heartbeat(run_id)).seq == 2


def test_k_a_torn_last_line_stays_and_a_marker_follows_on_a_new_line(
    tmp_path: Path, key: str
) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id = new_ulid()
    for draft in (run_created(run_id), heartbeat(run_id), heartbeat(run_id)):
        w.write(draft)
    path = run_trace_path(tmp_path / "data", run_id)
    torn = b'{"actor":"system","data":{},"hash":"ab'
    with open(path, "ab") as handle:  # a crash mid-append
        handle.write(torn)
    before = path.read_bytes()

    result = w.write(heartbeat(run_id, summary="after the crash"))
    assert result.persisted and result.seq == 5  # seq 4 is the marker

    data = path.read_bytes()
    assert data.startswith(before)  # no byte moved or rewritten
    tail = data[len(before) :]
    assert tail.startswith(b"\n")  # the marker is on a new line
    lines = data.split(b"\n")
    assert lines[3] == torn
    events = read_lines_skipping_torn(path)
    assert [e["seq"] for e in events] == [1, 2, 3, 4, 5]
    marker = events[3]
    assert marker["type"] == "trace.torn_tail"
    assert marker["data"] == {"torn_line_number": 4, "torn_bytes": len(torn)}
    assert marker["prev_hash"] == events[2]["hash"]
    assert events[4]["prev_hash"] == marker["hash"]
    assert w.write(heartbeat(run_id)).seq == 6


def read_lines_skipping_torn(path: Path) -> list[dict]:
    import json

    out = []
    for line in path.read_bytes().split(b"\n"):
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def test_k_catch_up_reports_a_torn_tail_and_marks_it(tmp_path: Path, key: str) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id = new_ulid()
    w.write(run_created(run_id))
    w.write(system_event())
    path = run_trace_path(tmp_path / "data", run_id)
    sys_path = w.layout.system_trace_path
    for p in (path, sys_path):
        with open(p, "ab") as handle:
            handle.write(b'{"partial')
    w.close()

    w2 = make_writer(tmp_path / "data", key)
    report = w2.catch_up()
    torn = dict(report.torn_tails)
    assert set(torn) == {run_id, "system"}
    assert torn[run_id].line_number == 2 and torn[run_id].torn_bytes == len(b'{"partial')
    assert torn[run_id].marker_seq == 2
    assert not report.clean and any("torn" in d for d in report.defects)
    assert w2.head(EventScope.RUN, run_id).seq == 2
    # A second catch-up finds the tail marked and reports nothing new to mark.
    second = w2.catch_up()
    assert second.torn_tails == ()
    assert w2.write(heartbeat(run_id)).seq == 3


def test_a_torn_first_line_of_a_run_trace_is_left_alone_until_run_created(
    tmp_path: Path, key: str
) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id = new_ulid()
    path = run_trace_path(tmp_path / "data", run_id)
    path.write_bytes(b'{"never acknowledged')
    report = w.catch_up()
    assert dict(report.torn_tails)[run_id].marker_seq is None
    assert path.read_bytes() == b'{"never acknowledged'
    result = w.write(run_created(run_id))
    assert result.persisted and result.seq == 1
    assert path.read_bytes().startswith(b'{"never acknowledged\n')


def test_a_corrupt_complete_last_line_refuses_writes(tmp_path: Path, key: str) -> None:
    w = make_writer(tmp_path / "data", key)
    run_id = new_ulid()
    w.write(run_created(run_id))
    path = run_trace_path(tmp_path / "data", run_id)
    with open(path, "ab") as handle:
        handle.write(b"this is not json\n")
    assert w.write(heartbeat(run_id)).error_class == "trace_corrupt"


def test_the_write_never_raises_even_for_unexpected_errors(
    tmp_path: Path, key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_writer(tmp_path / "data", key)

    def boom(*_a: object, **_k: object) -> None:
        raise ZeroDivisionError

    monkeypatch.setattr(w, "_make", boom)
    result = w.write(run_created(new_ulid()))
    assert result.error_class == "internal_error"
    assert threading.active_count() >= 1
