# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Many threads and several processes on one trace: gap-free `seq`, no interleaved lines, every
hash recomputes (P2-03 acceptance (b), (r))."""

from __future__ import annotations

import multiprocessing
import threading
from pathlib import Path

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
    worker_write,
    worker_write_system,
)


def test_b_threads_write_one_trace_gap_free(tmp_path: Path) -> None:
    key = new_key()
    w = make_writer(tmp_path / "data", key)
    run_id = new_ulid()
    w.write(run_created(run_id))
    per_thread, threads = 25, 8
    seqs: list[int] = []
    guard = threading.Lock()

    def work(n: int) -> None:
        for i in range(per_thread):
            result = w.write(heartbeat(run_id, summary=f"t{n}-{i}"))
            assert result.persisted, result
            with guard:
                seqs.append(result.seq)

    pool = [threading.Thread(target=work, args=(n,)) for n in range(threads)]
    for t in pool:
        t.start()
    for t in pool:
        t.join()
    total = 1 + per_thread * threads
    assert sorted(seqs) == list(range(2, total + 1))
    path = run_trace_path(tmp_path / "data", run_id)
    assert check_chain(path, key, run_id) == total  # no interleaved or torn lines, hashes hold
    assert w.index.anchor(EventScope.RUN, run_id).seq == total


def test_b_and_r_two_processes_and_this_one_write_the_same_trace(tmp_path: Path) -> None:
    key = new_key()
    data = tmp_path / "data"
    w = make_writer(data, key)
    run_id = new_ulid()
    w.write(run_created(run_id))
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(2) as pool:
        jobs = [
            pool.apply_async(worker_write, (str(data), key, run_id, 30, f"p{n}")) for n in range(2)
        ]
        mine = [w.write(heartbeat(run_id, summary=f"main-{i}")).seq for i in range(30)]
        theirs = [seq for job in jobs for seq in job.get(timeout=120)]
    assert sorted(mine + theirs) == list(range(2, 92))
    path = run_trace_path(data, run_id)
    assert check_chain(path, key, run_id) == 91
    w.catch_up()
    assert w.index.anchor(EventScope.RUN, run_id).seq == 91
    assert len(w.index.events_since(EventScope.RUN, run_id, 0, 1000)) == 91


def test_system_trace_from_two_processes_is_gap_free(tmp_path: Path) -> None:
    key = new_key()
    data = tmp_path / "data"
    w = make_writer(data, key)
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(2) as pool:
        jobs = [pool.apply_async(worker_write_system, (str(data), key, 20)) for _ in range(2)]
        mine = [w.write(system_event()).seq for _ in range(20)]
        theirs = [seq for job in jobs for seq in job.get(timeout=120)]
    assert sorted(mine + theirs) == list(range(1, 61))
    assert check_chain(w.layout.system_trace_path, key, "system") == 60
