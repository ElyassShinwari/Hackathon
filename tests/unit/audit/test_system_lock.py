# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The system-trace lock wait is bounded inside the kill record budget, and a write that timed
out is retried, never dropped (P4-04r M4; 16 L-I16, L-J22)."""

from __future__ import annotations

import fcntl
import multiprocessing
import os
import secrets
import time
from pathlib import Path
from typing import Any

from sentinel import wiring
from sentinel.config import load_settings
from sink_support import make_writer, new_key, read_lines, system_event

REPO_TOML = Path(__file__).resolve().parents[3] / "sentinel.toml"


def _hold_lock(lock_path: str, ready: Any, seconds: float) -> None:
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    ready.set()
    time.sleep(seconds)
    fcntl.flock(fd, fcntl.LOCK_UN)


def test_production_sink_bounds_the_system_lock_and_never_drops_the_write(tmp_path: Path) -> None:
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
    elapsed = time.monotonic() - started
    assert result.error_class == "lock_timeout"
    assert elapsed < 0.6  # the 0.2 s bound plus scheduling slack, not the 10 s default
    child.join(10)
    assert sink.wait_for_retries(10)  # retried once the other process let go
    assert sink.system_write_failures == 0
    events = read_lines(Path(sink.layout.trace_path("system")))
    assert [e["seq"] for e in events] == [1, 2]
    assert "kill record" in str(events[1])


def test_a_system_write_that_never_gets_the_lock_is_reported_after_the_window(
    tmp_path: Path,
) -> None:
    w = make_writer(tmp_path / "data", new_key(), system_retry_total_s=0.6)
    assert w.write(system_event()).status.value == "persisted"
    fd = os.open(w._lock_path("system"), os.O_RDWR | os.O_CREAT)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        assert w.write(system_event("held")).error_class == "lock_timeout"
        assert w.wait_for_retries(10)
        assert w.system_write_failures == 1  # reported, not silently dropped
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
