# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Audit v2 (P4-04): blob caps, the run report anchor, rebuild (AUD-03), a killed writer
(AUD-08) and the system-trace lock budget (L-I16, L-J22)."""

from __future__ import annotations

import fcntl
import multiprocessing
import os
import signal
import time
from pathlib import Path

import pytest
from test_check import run_check
from test_verify import Env, settings_for

from sentinel.audit.check import Finding
from sentinel.audit.replay import replay_trace
from sentinel.domain.events import WriteStatus
from sentinel.storage.layout import StorageLayout
from sink_support import (
    heartbeat,
    make_writer,
    new_key,
    read_lines,
    system_event,
)


def test_blob_caps_fail_closed_and_drop_nothing(tmp_path: Path) -> None:
    w = make_writer(tmp_path / "data", max_blob_bytes=10, max_run_blob_bytes=15)
    layout = StorageLayout(tmp_path / "data")
    big = w.put_blob(b"x" * 11, run_id="r1")
    assert big.status is not WriteStatus.PERSISTED and big.error_class == "too_large"
    first = w.put_blob(b"a" * 9, run_id="r1")
    assert first.status is WriteStatus.PERSISTED
    over = w.put_blob(b"b" * 9, run_id="r1")  # 18 > 15
    assert over.status is not WriteStatus.PERSISTED and over.error_class == "too_large"
    import hashlib

    assert not layout.blob_path(hashlib.sha256(b"b" * 9).hexdigest()).exists()
    assert (
        w.put_blob(b"b" * 9, run_id="r2").status is WriteStatus.PERSISTED
    )  # another run has its own budget
    assert layout.blob_path(first.sha256).read_bytes() == b"a" * 9  # kept whole


def _report(env: Env, line: str) -> None:
    folder = env.data / "reports"
    folder.mkdir(exist_ok=True)
    (folder / f"{env.run_id}.md").write_text(f"# Run report\n\n{line}\n", encoding="utf-8")


def test_run_report_anchor_match_mismatch_absent(
    env_dir: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    env = env_dir
    events = read_lines(env.path)
    mid = events[2]
    assert env.verify() == 0
    assert "Run report anchor: ABSENT" in capsys.readouterr().out
    _report(env, f"- Chain head: seq {mid['seq']}, hash {mid['hash']}")
    assert env.verify() == 0
    out = capsys.readouterr().out
    assert "Run report anchor" in out and ": MATCH" in out and "event(s) follow it" in out
    _report(env, f"- Chain head: seq {mid['seq']}, hash {'0' * 64}")
    assert env.verify() == 1
    assert "Run report anchor" in capsys.readouterr().out


@pytest.fixture
def env_dir(tmp_path: Path) -> Env:
    return Env(tmp_path)


def test_aud03_rebuild_from_jsonl_prints_rebuilt_never_match(
    env_dir: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    env = env_dir
    layout = StorageLayout(env.data)
    for suffix in ("", "-wal", "-shm"):
        Path(str(layout.db_path) + suffix).unlink(missing_ok=True)
    fresh = make_writer(env.data, env.key)
    report = fresh.rebuild_index()
    assert report.traces  # the trace was found and re-indexed
    assert fresh.head(*_scope(env)).seq == len(read_lines(env.path))
    assert env.verify() == 0
    out = capsys.readouterr().out
    assert "SQLite anchor: REBUILT" in out and "SQLite anchor: MATCH" not in out


def _scope(env: Env):
    from sentinel.domain.events import EventScope

    return EventScope.RUN, env.run_id


def _die_mid_append(data_dir: str, key: str, run_id: str) -> None:
    w = make_writer(Path(data_dir), key)
    real = w._write_bytes

    def tear(fd: int, data: bytes) -> None:
        real(fd, data[: len(data) // 2])
        os.kill(os.getpid(), signal.SIGKILL)

    w._write_bytes = tear  # type: ignore[method-assign]
    w.write(heartbeat(run_id, summary="never acknowledged"))


def test_aud08_kill9_during_append_leaves_a_torn_line_that_verify_and_check_name(
    env_dir: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    env = env_dir
    good = env.path.read_bytes()
    ctx = multiprocessing.get_context("fork")
    child = ctx.Process(target=_die_mid_append, args=(str(env.data), env.key, env.run_id))
    child.start()
    child.join(10)
    assert child.exitcode == -signal.SIGKILL
    torn = env.path.read_bytes()
    assert torn.startswith(good) and len(torn) > len(good)  # torn bytes stay in place
    assert env.verify() == 1
    assert f"byte {len(good)}" in capsys.readouterr().out  # verify names the offset
    findings: list[Finding] = run_check(env.data, env.run_id)
    assert any(f.level == "FAIL" and f"offset {len(good)}" in f.message for f in findings)
    restarted = make_writer(env.data, env.key)  # restart: marker on a new line, no rewrite
    assert restarted.write(heartbeat(env.run_id)).persisted
    after = env.path.read_bytes()
    assert after.startswith(torn)
    assert b'"type":"trace.torn_tail"' in after.replace(b" ", b"")
    capsys.readouterr()
    assert replay_trace(env.path, settings_for(env.data, env.key)) == 1  # rendered, defect marked
    shown = capsys.readouterr().out
    assert f"TORN LINE at byte {len(good)}" in shown and "never acknowledged" not in shown
    assert any(f"byte offset {len(good)}" in f.message for f in run_check(env.data, env.run_id))
    assert env.verify() == 1  # the torn line is still a detected defect
    out = capsys.readouterr().out
    assert "torn" in out


def test_system_trace_lock_held_gives_up_inside_the_kill_budget(tmp_path: Path) -> None:
    w = make_writer(tmp_path / "data", new_key(), lock_timeout_s=0.2)
    assert w.write(system_event()).persisted
    lock_path = w._lock_path("system")
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        start = time.monotonic()
        result = w.write(system_event("kill"))
        elapsed = time.monotonic() - start
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    assert result.error_class == "lock_timeout"
    assert elapsed < 0.5  # the 200 ms budget plus scheduling slack; it never waits unbounded
    assert w.wait_for_retries(5)  # the queued record lands once the lock is free
    assert w.write(system_event("after")).persisted  # and the kill path continues
