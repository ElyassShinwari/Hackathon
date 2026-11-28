# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-11 live kill test: `sentinel stop` against a real running S01 (13 §3d row 9; 13 §4 P2-16
item 6). This is the separate live run that supplies the stop-latency figure; the G2 S01 run
itself is never stopped.

Marked `live`: deselected by default, never run in CI, and never run by an agent. The key holder
runs it in the main checkout, and only on purpose, because it spends real money and ends with the
kill flag and the STOP file set:

    SENTINEL_LIVE_KILL=1 uv run pytest -q -rA -s -m live tests/e2e/test_kill_live.py

Afterwards run `uv run sentinel rearm` (typed confirmation) before the next run. Without
`SENTINEL_LIVE_KILL=1`, or with the kill flag or the STOP file already set, it skips with a
printed reason. It starts one `sentinel ingest` subprocess on the judge profile with standard
input closed, waits until the run is in a model call, runs `sentinel stop` once, and asserts:
the run ends CANCELLED, the kill record has all three kill events, no container of the run and
instance remains, and the chain verifies. The latency it prints is measured by this test from
the moment `stop` starts to the moment the run process has exited; the kill path's own timings
are in the `kill.completed` event.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integration"))

from p211_checks import read_run_events  # noqa: E402

from sentinel.config import load_settings  # noqa: E402
from sentinel.domain.events import EventType  # noqa: E402

pytestmark = pytest.mark.live

REPO_ROOT = Path(__file__).resolve().parents[2]
REPORT = REPO_ROOT / "fixtures" / "scenarios" / "S01" / "report.txt"
START_TIMEOUT_S = 120.0
EXIT_TIMEOUT_S = 60.0
_RUN_LINE = re.compile(r"^run: ([0-9A-Z]{26})$", re.MULTILINE)


def _sentinel(*args: str, **kwargs):
    return subprocess.run(
        ["uv", "run", "sentinel", *args],
        cwd=REPO_ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=kwargs.get("timeout", 120),
    )


def test_stop_against_a_live_run_cancels_it_and_leaves_no_container() -> None:
    if os.environ.get("SENTINEL_LIVE_KILL") != "1":
        pytest.skip("SENTINEL_LIVE_KILL=1 is not set: this test spends money and sets STOP")
    from sentinel.wiring import open_state_store, open_trace_reader

    settings = load_settings()
    if os.path.lexists(settings.stop_file):
        pytest.skip("the STOP file exists: run `sentinel rearm` first")
    kill = open_state_store(settings).read_kill_switch()
    if kill is not None and kill.engaged:
        pytest.skip("the kill flag is engaged: run `sentinel rearm` first")

    reader = open_trace_reader(settings)
    process = subprocess.Popen(
        [
            "uv",
            "run",
            "sentinel",
            "ingest",
            str(REPORT),
            "--repo",
            "roombook-s01",
            "--profile",
            "judge",
        ],
        cwd=REPO_ROOT,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    run_id = None
    try:
        deadline = time.monotonic() + START_TIMEOUT_S
        output = ""
        # Read the run ID from the process output without blocking past the deadline.
        import selectors

        selector = selectors.DefaultSelector()
        selector.register(process.stdout, selectors.EVENT_READ)
        while time.monotonic() < deadline and run_id is None:
            if selector.select(timeout=1.0):
                line = process.stdout.readline()
                if not line:
                    break
                output += line
                found = _RUN_LINE.search(output)
                if found:
                    run_id = found.group(1)
        assert run_id, f"no run ID printed within {START_TIMEOUT_S} s:\n{output}"
        # Wait until the run is inside a model call (an llm.request with no response yet).
        while time.monotonic() < deadline:
            events = read_run_events(reader, run_id)
            requests = [e for e in events if e.type is EventType.LLM_REQUEST]
            if requests:
                break
            assert process.poll() is None, "the run ended before it reached a model call"
            time.sleep(0.2)
        else:
            pytest.fail("the run never reached a model call")

        started = time.monotonic()
        stopped = _sentinel("stop", "--reason", "live kill test (P2-11)")
        stop_returned = time.monotonic() - started
        try:
            process.wait(timeout=EXIT_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            process.kill()
            pytest.fail("the run process did not exit after stop")
        run_exited = time.monotonic() - started
        print(
            f"STOP: `sentinel stop` exit {stopped.returncode}, returned after "
            f"{stop_returned * 1000:.0f} ms; run process exited after {run_exited * 1000:.0f} ms "
            "(measured by this test: stop start to process exit; subprocess start-up included)"
        )
        print(stopped.stdout)
        assert stopped.returncode == 0, stopped.stdout + stopped.stderr

        events = read_run_events(reader, run_id)
        outcome = [e for e in events if e.type is EventType.RUN_OUTCOME]
        assert outcome and outcome[-1].data["outcome"] == "CANCELLED", outcome
        types = {e.type for e in events}
        assert {
            EventType.KILL_REQUESTED,
            EventType.KILL_ACKNOWLEDGED,
            EventType.KILL_COMPLETED,
        } <= types
        acknowledged = next(e for e in events if e.type is EventType.KILL_ACKNOWLEDGED)
        completed = next(e for e in events if e.type is EventType.KILL_COMPLETED)
        print(
            f"kill.acknowledged latency_ms = {acknowledged.data['latency_ms']}; "
            f"kill.completed steps = {[(s['step'], s.get('at_ms')) for s in completed.data['steps']]}"
            f"; measured_how = {completed.data['measured_how']}"
        )
        assert not completed.data["containers_remaining"]
        assert events[-1].type is EventType.TRACE_CLOSED

        from sentinel.audit.verify import verify_trace

        assert verify_trace(settings, run_id, system=False) == 0
        instance = settings.instance_id_file.read_text(encoding="ascii").strip()
        listed = subprocess.run(
            [
                "docker",
                "ps",
                "-a",
                "--filter",
                f"label=sentinel.run={run_id}",
                "--filter",
                f"label=sentinel.instance={instance}",
                "--format",
                "{{.ID}}",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
            stdin=subprocess.DEVNULL,
        )
        assert listed.returncode == 0 and listed.stdout.split() == []
        print("Now run `uv run sentinel rearm` before the next run.")
    finally:
        if process.poll() is None:
            process.terminate()
