# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The kill path's system-trace lock wait is bounded inside the kill record budget, and a write
that did not get the lock is deferred, never reported FAILED and then persisted (P4-04r M4 and
R-MED-1; 16 L-I16, L-J22). The queue is bounded, and at process exit the deferred writes get a
bounded flush, after which every write not persisted is reported by count and event type."""

from __future__ import annotations

import fcntl
import multiprocessing
import os
import secrets
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from typing import Any

from sentinel import wiring
from sentinel.config import load_settings
from sentinel.domain.common import Actor
from sentinel.domain.events import EventDraft, EventScope, EventType, KillRearmedData
from sink_support import make_writer, new_key, read_lines, system_event

REPO = Path(__file__).resolve().parents[3]
REPO_TOML = REPO / "sentinel.toml"


def _hold_lock(lock_path: str, ready: Any, seconds: float) -> None:
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    ready.set()
    time.sleep(seconds)
    fcntl.flock(fd, fcntl.LOCK_UN)


class Held:
    """The system-trace lock held by this process (another process's view of it)."""

    def __init__(self, lock_path: Path) -> None:
        self.fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(self.fd, fcntl.LOCK_EX)

    def release(self) -> None:
        fcntl.flock(self.fd, fcntl.LOCK_UN)
        os.close(self.fd)


def test_production_sink_bounds_the_system_lock_and_defers_never_fails(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "sentinel.toml").write_text(REPO_TOML.read_text(encoding="utf-8"), encoding="utf-8")
    env = root / ".env"
    env.write_text(f"SENTINEL_AUDIT_KEY={secrets.token_hex(32)}\n", encoding="utf-8")
    os.chmod(env, 0o600)
    settings = load_settings(root, environ={"HOME": str(tmp_path / "home")})
    sink = wiring.make_event_sink(settings)
    assert sink.write(system_event("first")).status.value == "persisted"
    lock_path = sink._lock_path("system")
    ctx = multiprocessing.get_context("fork")
    ready = ctx.Event()
    child = ctx.Process(target=_hold_lock, args=(str(lock_path), ready, 1.0))
    child.start()
    assert ready.wait(10)
    started = time.monotonic()
    result = sink.write(system_event("kill record"))
    second = sink.write(system_event("kill acknowledged"))  # queued behind it, in order
    elapsed = time.monotonic() - started
    assert result.error_class == "deferred" and second.error_class == "deferred"
    assert elapsed < 2.0  # two 0.2 s bounds plus slack on a loaded host, not the 10 s wait
    child.join(10)
    assert sink.wait_for_retries(10)  # retried once the other process let go
    assert sink.system_write_failures == 0
    finals = sink.deferred_results()
    assert [kind for kind, _ in finals] == ["kill.requested", "kill.requested"]
    assert all(final is not None and final.persisted for _, final in finals)
    events = read_lines(Path(sink.layout.trace_path("system")))
    assert [e["seq"] for e in events] == [1, 2, 3]
    assert "kill record" in str(events[1]) and "kill acknowledged" in str(events[2])
    sink.close()  # the exit hook runs now, not at the end of the test session (R3-LOW-1)


def test_a_deferred_write_that_never_gets_the_lock_is_reported_after_the_window(
    tmp_path: Path,
) -> None:
    w = make_writer(tmp_path / "data", new_key(), system_retry_total_s=0.6)
    assert w.write(system_event()).status.value == "persisted"
    held = Held(w._lock_path("system"))
    try:
        assert w.write(system_event("held")).error_class == "deferred"
        assert w.wait_for_retries(10)
        assert w.system_write_failures == 1  # reported, not silently dropped
        assert w.unpersisted == {"kill.requested": 1}
        [(kind, final)] = w.deferred_results()
        assert kind == "kill.requested" and final is not None and not final.persisted
    finally:
        held.release()
    w.close()  # reports the unpersisted write now, inside the test (R3-LOW-1)


def test_the_queue_is_bounded_and_a_full_queue_fails_closed(tmp_path: Path) -> None:
    w = make_writer(tmp_path / "data", new_key(), system_retry_max_queued=2)
    assert w.write(system_event()).persisted
    held = Held(w._lock_path("system"))
    try:
        results = [w.write(system_event(f"k{i}")).error_class for i in range(3)]
        assert results == ["deferred", "deferred", "retry_queue_full"]
        assert w.unpersisted == {"kill.requested": 1}  # the refused one, visibly
    finally:
        held.release()
    assert w.wait_for_retries(10)
    assert [e["seq"] for e in read_lines(Path(w.layout.trace_path("system")))] == [1, 2, 3]
    w.close()


def test_other_system_writers_keep_the_configured_wait_and_a_final_answer(tmp_path: Path) -> None:
    """Only the kill path's own events are bounded at 0.2 s and deferred; a rearm waits for the
    lock and is persisted, or truly FAILED (P4-04r R-MED-1: no deferral where the caller acts on
    the answer)."""
    w = make_writer(tmp_path / "data", new_key(), lock_timeout_s=2.0)
    assert w.write(system_event()).persisted
    lock_path = w._lock_path("system")
    ctx = multiprocessing.get_context("fork")
    ready = ctx.Event()
    child = ctx.Process(target=_hold_lock, args=(str(lock_path), ready, 0.6))
    child.start()
    assert ready.wait(10)
    rearm = EventDraft(
        scope=EventScope.SYSTEM,
        type=EventType.KILL_REARMED,
        actor=Actor.OPERATOR,
        summary="rearmed",
        data=KillRearmedData(scope="kill", rearmed_by="cli").model_dump(mode="json"),
    )
    try:
        started = time.monotonic()
        result = w.write(rearm)
        elapsed = time.monotonic() - started
    finally:
        child.join(10)
    assert result.persisted  # it waited for the lock instead of giving up at 0.2 s
    assert elapsed > 0.2
    assert w.deferred_results() == []


def test_cli_exit_flushes_with_a_bound_and_reports_what_was_not_persisted(
    tmp_path: Path,
) -> None:
    data = tmp_path / "data"
    w = make_writer(data, new_key())
    assert w.write(system_event()).persisted
    held = Held(w._lock_path("system"))
    script = textwrap.dedent(
        f"""
        import sys
        sys.path.insert(0, {str(REPO / "tests")!r})
        from pathlib import Path
        from sink_support import make_writer, new_key, system_event
        w = make_writer(Path({str(data)!r}), new_key())
        print("result:", w.write(system_event("from the cli")).error_class, flush=True)
        """
    )
    try:
        started = time.monotonic()
        done = subprocess.run(
            [sys.executable, "-c", script], capture_output=True, text=True, timeout=60, check=False
        )
        elapsed = time.monotonic() - started
    finally:
        held.release()
    assert "result: deferred" in done.stdout
    assert "1 system-trace write(s) were not persisted: kill.requested x1" in done.stderr
    assert elapsed < 20  # the bounded flush (5 s), never the 30 s retry window
