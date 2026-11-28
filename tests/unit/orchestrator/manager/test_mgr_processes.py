# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Real processes on one data directory: a dedupe race across two processes, and a crash
mid-run (SIGKILL) followed by an INTERRUPTED recovery that never resumes the run."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import textwrap
from pathlib import Path

from mgr_kit import build_manager, make_item, make_kit

from sentinel.domain.run import Outcome, ReasonCode, RunState
from sentinel.orchestrator.manager import SubmitStatus

HERE = Path(__file__).resolve().parent
PATHS = [str(HERE), str(HERE.parents[2])]  # mgr_kit, and tests/ for sink_support

CHILD = textwrap.dedent(
    """
    import json, sys, time, threading
    from pathlib import Path
    from sink_support import make_writer
    from mgr_kit import FakeEngine, build_manager, make_item
    from sentinel.storage.state import SqliteStateStore

    mode, root, key = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
    writer = make_writer(root / "data", key)
    engine = FakeEngine(writer)
    state = SqliteStateStore(writer.database)
    mgr = build_manager(root, writer, engine, state, root / "STOP", root / "reports",
                        max_queue=100, max_queue_per_channel=100)
    if mode == "submit":
        out = [mgr.submit(make_item("racing report"), "judge").status.value for _ in range(20)]
        print(json.dumps(out))
    else:  # "hold": admit one item and sit in start_run until killed
        r = mgr.submit(make_item("crashing report"), "judge")
        adm = mgr.admit_next()
        assert adm is not None
        engine.gate = threading.Event()
        threading.Thread(target=mgr.run_admitted, args=(adm,), daemon=True).start()
        engine.entered.wait(10)
        print(json.dumps({"item": r.item_id, "run": r.run_id}), flush=True)
        time.sleep(300)
    """
)


def _spawn(mode: str, root: Path, key: str) -> subprocess.Popen[str]:
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(PATHS)}
    return subprocess.Popen(
        [sys.executable, "-c", CHILD, mode, str(root), key],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )


def test_two_processes_one_data_dir_one_winner(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    procs = [_spawn("submit", tmp_path, kit.key_for_children()) for _ in range(2)]
    statuses: list[str] = []
    for p in procs:
        out, err = p.communicate(timeout=120)
        assert p.returncode == 0, err
        statuses += json.loads(out)
    assert statuses.count("queued") == 1
    assert statuses.count("duplicate") == 3
    assert statuses.count("duplicate_counted") == 36
    assert kit.manager.store.count("QUEUED") == 1


def test_crash_mid_run_then_recovery_reports_interrupted(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    queued = kit.manager.submit(make_item("waits elsewhere", repo="elsewhere"), "judge")
    child = _spawn("hold", tmp_path, kit.key_for_children())
    line = child.stdout.readline()
    assert line, child.stderr.read()
    info = json.loads(line)
    assert kit.manager.state_of(info["item"]) == "ACTIVE"
    # the repository is locked by the live child: nothing else starts, nothing is recovered
    assert kit.manager.recover_dead().interrupted == []
    child.send_signal(signal.SIGKILL)
    child.wait(30)
    # a restart (a new manager on the same data directory) recovers before accepting work
    restarted = build_manager(
        tmp_path, kit.writer, kit.engine, kit.state, kit.stop_file, kit.reports, max_queue=100
    )
    report = restarted.startup()
    assert report.interrupted == [info["run"]]
    run = kit.writer.index.read_run(info["run"])
    assert run.state is RunState.ENDED and run.outcome is Outcome.INTERRUPTED
    assert run.reason is None or run.reason is not ReasonCode.ST_13
    assert "INTERRUPTED" in (kit.reports / f"{info['run']}.md").read_text()
    assert restarted.state_of(info["item"]) == "DONE"
    assert restarted.state_of(queued.item_id) == "QUEUED"  # stays queued
    # no automatic resume: the dead run is never started again; only the queued item runs
    adm = restarted.admit_next()
    assert adm is not None and adm.item.item_id == queued.item_id
    assert info["run"] not in kit.engine.started
    assert restarted.admit_next() is None
    # and the same bytes are still a duplicate (L-G2): a stopped job is never retried by resubmit
    again = restarted.submit(make_item("crashing report"), "judge")
    assert again.status is SubmitStatus.DUPLICATE
