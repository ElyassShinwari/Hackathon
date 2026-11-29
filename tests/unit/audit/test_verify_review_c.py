# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-12b pass 2, reviewer C: C-01 to C-05 against the real P2-03 writer and `verify_trace`.

C-01 and C-02 are the 14 L184 tests: cut the tail and rewrite every host anchor without the key,
and verify must fail. C-03 is 14 L185 (another key, `--no-key`, an edited key fingerprint).
C-04 and C-05 feed hostile numbers and hostile file types. Keys are generated at runtime."""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

from sentinel.audit.chain import Chain
from sentinel.audit.verify import (
    EXIT_CANNOT_RUN,
    EXIT_DEFECT,
    EXIT_OK,
    EXIT_OTHER_KEY,
    EXIT_REBUILT,
    NO_KEY_LABEL,
    OTHER_KEY_TEXT,
    verify_trace,
)
from sentinel.config import TraceSettings
from sentinel.domain.common import Actor, new_ulid
from sentinel.domain.events import EventDraft, EventScope, EventType, RunOutcomeData
from sentinel.domain.run import Outcome, RunState
from sentinel.storage.layout import StorageLayout
from sink_support import heartbeat, make_writer, new_key, run_created, system_event


def settings_for(data_dir: Path, key: str | None) -> Any:
    return SimpleNamespace(
        data_dir=data_dir,
        audit_key=None if key is None else SecretStr(key),
        trace=TraceSettings(),
    )


def outcome_event(run_id: str, outcome: Outcome) -> EventDraft:
    return EventDraft(
        scope=EventScope.RUN,
        run_id=run_id,
        type=EventType.RUN_OUTCOME,
        state=RunState.ENDED,
        actor=Actor.SYSTEM,
        summary="outcome",
        data=RunOutcomeData(outcome=outcome).model_dump(mode="json"),
    )


class Run:
    """A closed run (run.created, ticks, run.outcome, trace.closed) from the real writer."""

    def __init__(self, base: Path, *, ticks: int = 4, close: bool = True) -> None:
        self.data = base / "data"
        self.key = new_key()
        self.writer = make_writer(self.data, self.key)
        self.run_id = new_ulid()
        assert self.writer.write(run_created(self.run_id)).persisted
        for i in range(ticks):
            assert self.writer.write(heartbeat(self.run_id, summary=f"tick {i}")).persisted
        if close:
            assert self.writer.write(outcome_event(self.run_id, Outcome.NO_ACTION)).persisted
            assert self.writer.close_run(self.run_id, Outcome.NO_ACTION).persisted
        self.layout = StorageLayout(self.data)
        self.path = self.layout.run_trace_path(self.run_id)

    def verify(self, key: str | None = None, **kw: Any) -> int:
        key = self.key if key is None else key
        return verify_trace(settings_for(self.data, key), self.run_id, system=False, **kw)

    def lines(self) -> list[bytes]:
        return self.path.read_bytes().split(b"\n")[:-1]

    def put(self, lines: list[bytes]) -> None:
        self.path.write_bytes(b"\n".join(lines) + b"\n")

    def db(self) -> sqlite3.Connection:
        return sqlite3.connect(self.layout.db_path, isolation_level=None)


def rewrite_anchor_without_the_key(
    data: Path, trace_id: str, lines: list[bytes], mac: str | None
) -> None:
    """What someone without the key can do: point the row at the cut head, clear `final` and
    `rebuilt`, drop the later index rows, and write any seal they can make up."""
    last = json.loads(lines[-1])
    conn = sqlite3.connect(StorageLayout(data).db_path, isolation_level=None)
    try:
        conn.execute("DELETE FROM events WHERE trace_id = ? AND seq > ?", (trace_id, last["seq"]))
        conn.execute(
            "UPDATE traces SET seq = ?, hash = ?, final = 0, rebuilt = 0, mac = ? "
            "WHERE trace_id = ?",
            (last["seq"], last["hash"], mac, trace_id),
        )
    finally:
        conn.close()


def sqlite_anchor_line(out: str) -> str:
    return next(line for line in out.splitlines() if line.startswith("SQLite anchor:"))


# --- C-01: a cut tail of a closed run (14 L184) --------------------------------------------------


def test_closed_run_verifies_with_a_sealed_anchor(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = Run(tmp_path)
    assert run.verify() == EXIT_OK
    out = capsys.readouterr().out
    assert "SQLite anchor: MATCH" in out and " final;" in out
    assert "closing: trace.closed at seq 7 is the last event" in out


@pytest.mark.parametrize("cut", [1, 2, 3])
@pytest.mark.parametrize("seal", ["made-up", "kept", "null"])
def test_l184_cut_tail_and_rewritten_anchor_without_the_key_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], cut: int, seal: str
) -> None:
    run = Run(tmp_path)
    old_mac = run.db().execute("SELECT mac FROM traces").fetchone()[0]
    lines = run.lines()[:-cut]
    run.put(lines)
    mac = {"made-up": secrets.token_hex(32), "kept": old_mac, "null": None}[seal]
    rewrite_anchor_without_the_key(run.data, run.run_id, lines, mac)
    assert run.verify() == EXIT_DEFECT
    out = capsys.readouterr().out
    line = sqlite_anchor_line(out)
    assert line.startswith("SQLite anchor: MISMATCH")
    why = "carries no keyed seal" if seal == "null" else "keyed seal does not verify"
    assert why in line
    if cut == 1:  # run.outcome is still there: the missing trace.closed fails on its own too
        assert "[closing]" in out and "run.outcome at seq 6 says the run ended" in out


@pytest.mark.parametrize("how", ["row", "database"])
def test_l184_cut_tail_and_removed_anchor_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], how: str
) -> None:
    run = Run(tmp_path)
    run.put(run.lines()[:-3])
    if how == "row":
        conn = run.db()
        conn.execute("DELETE FROM events")
        conn.execute("DELETE FROM traces")
        conn.close()
    else:
        run.writer.close()
        for path in run.data.glob("sentinel.db*"):
            path.unlink()
    assert run.verify() == EXIT_DEFECT
    out = capsys.readouterr().out
    assert "MISMATCH" in sqlite_anchor_line(out) and "keyed anchor is missing" in out


def test_l184_cut_closing_event_fails_even_against_a_valid_seal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Strongest anchor case: the row is re-sealed with the key for the cut head. The missing
    trace.closed still fails, because run.outcome and the runs record say the run ended."""
    run = Run(tmp_path)
    lines = run.lines()[:-1]
    run.put(lines)
    last = json.loads(lines[-1])
    sealed = Chain(run.key).anchor_mac(run.run_id, last["seq"], last["hash"], False, False)
    rewrite_anchor_without_the_key(run.data, run.run_id, lines, sealed)
    assert run.verify() == EXIT_DEFECT
    out = capsys.readouterr().out
    assert "SQLite anchor: MATCH" in out
    assert "[closing]" in out and "no trace.closed although run.outcome at seq 6" in out


def test_l184_runs_record_or_kill_report_naming_the_run_needs_trace_closed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = Run(tmp_path, close=False)  # an open run: valid on its own
    assert run.verify() == EXIT_OK
    capsys.readouterr()
    reports = run.data / "reports"
    reports.mkdir()
    (reports / "kill-20261127T000000000000Z-0000.txt").write_text(
        f"SENTINEL kill report (v0)\nruns:\n  {run.run_id} [live] from REPRODUCING: cancelled\n"
    )
    assert run.verify() == EXIT_DEFECT
    assert "names this run" in capsys.readouterr().out


@pytest.mark.parametrize(
    "column,value", [("final", 1), ("rebuilt", 1), ("seq", 3), ("hash", "e" * 64)]
)
def test_l184_anchor_fields_cannot_be_changed_without_the_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], column: str, value: object
) -> None:
    run = Run(tmp_path, close=False)
    conn = run.db()
    conn.execute(f"UPDATE traces SET {column} = ?", (value,))
    conn.close()
    assert run.verify() == EXIT_DEFECT
    assert "keyed seal does not verify" in capsys.readouterr().out


def test_writer_refuses_a_tampered_anchor_and_rebuilds_an_unsealed_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = Run(tmp_path, close=False)
    conn = run.db()
    conn.execute("UPDATE traces SET mac = ?", (secrets.token_hex(32),))
    result = run.writer.write(heartbeat(run.run_id))
    assert not result.persisted and result.error_class == "anchor_mismatch"
    assert run.verify() == EXIT_DEFECT  # the evidence is kept, never re-sealed
    capsys.readouterr()
    conn.execute("UPDATE traces SET mac = NULL")  # unsealed (schema 1) row
    conn.close()
    assert run.writer.write(heartbeat(run.run_id)).persisted
    assert run.verify() == EXIT_REBUILT  # re-sealed as REBUILT: never a pass (RT-REC-01)
    out = capsys.readouterr().out
    assert "SQLite anchor: REBUILT" in out and "not independent" in out


def test_a_schema_1_database_is_unsealed_until_the_writer_migrates_and_rebuilds_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = Run(tmp_path, close=False)
    run.writer.close()
    conn = run.db()
    conn.execute("ALTER TABLE traces DROP COLUMN mac")
    conn.execute("PRAGMA user_version = 1")
    conn.close()
    assert run.verify() == EXIT_DEFECT  # read-only: no seal, never MATCH
    assert "carries no keyed seal" in sqlite_anchor_line(capsys.readouterr().out)
    writer = make_writer(run.data, run.key)  # migrates to the current schema (3)
    assert writer.write(heartbeat(run.run_id)).persisted
    assert run.verify() == EXIT_REBUILT  # the rebuilt row is honest, and never a pass
    assert "SQLite anchor: REBUILT" in capsys.readouterr().out
    conn = run.db()
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 3
    conn.close()
    writer.close()


# --- C-02: the system trace and the kill report head (14 L184) ----------------------------------


def system_trace(base: Path, events: int = 5) -> tuple[Path, str, Any]:
    data = base / "data"
    key = new_key()
    writer = make_writer(data, key)
    for _ in range(events):
        assert writer.write(system_event()).persisted
    return data, key, writer


def test_l184_cut_system_trace_and_rewritten_anchor_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data, key, _ = system_trace(tmp_path)
    assert verify_trace(settings_for(data, key), None, system=True) == EXIT_OK
    capsys.readouterr()
    path = StorageLayout(data).system_trace_path
    lines = path.read_bytes().split(b"\n")[:-1][:-2]  # e.g. a kill and its rearm removed
    path.write_bytes(b"\n".join(lines) + b"\n")
    rewrite_anchor_without_the_key(data, "system", lines, secrets.token_hex(32))
    assert verify_trace(settings_for(data, key), None, system=True) == EXIT_DEFECT
    assert "MISMATCH" in sqlite_anchor_line(capsys.readouterr().out)


def test_l184_kill_report_head_anchors_the_system_trace(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data, key, writer = system_trace(tmp_path)
    head = writer.head(EventScope.SYSTEM)
    reports = data / "reports"
    reports.mkdir()
    (reports / "kill-20261127T000000000000Z-0001.txt").write_text(
        f"SENTINEL kill report (v0)\nsystem trace head: seq {head.seq} hash {head.hash}\n"
    )
    assert verify_trace(settings_for(data, key), None, system=True) == EXIT_OK
    out = capsys.readouterr().out
    assert "Kill report anchor (kill-20261127T000000000000Z-0001.txt): MATCH" in out
    assert head.hash not in out  # short prefixes only
    # Cut below the reported head and re-seal the row with the key: the report still catches it.
    path = StorageLayout(data).system_trace_path
    lines = path.read_bytes().split(b"\n")[:-1][:-1]
    path.write_bytes(b"\n".join(lines) + b"\n")
    last = json.loads(lines[-1])
    sealed = Chain(key).anchor_mac("system", last["seq"], last["hash"], False, False)
    rewrite_anchor_without_the_key(data, "system", lines, sealed)
    assert verify_trace(settings_for(data, key), None, system=True) == EXIT_DEFECT
    out = capsys.readouterr().out
    assert "Kill report anchor (kill-20261127T000000000000Z-0001.txt): MISMATCH" in out
    assert "ahead of the file" in out


# --- C-03: another key, --no-key, an edited key fingerprint (14 L185) ----------------------------


def test_l185_another_key_has_its_own_exit_code_and_never_says_edited(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = Run(tmp_path)
    assert run.verify(key=new_key()) == EXIT_OTHER_KEY
    out = capsys.readouterr().out
    assert OTHER_KEY_TEXT in out and "edit" not in out.lower()
    assert EXIT_OTHER_KEY not in (EXIT_OK, EXIT_DEFECT, EXIT_CANNOT_RUN, 3, 4, 5, 6, 7)


@pytest.mark.parametrize("also_edit_content", [False, True])
def test_l185_an_edited_fingerprint_does_not_hide_edits(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], also_edit_content: bool
) -> None:
    run = Run(tmp_path)
    lines = run.lines()
    created = json.loads(lines[0])
    created["data"]["key_fingerprint"] = "0123456789abcdef"
    lines[0] = json.dumps(created).encode()
    if also_edit_content:
        tick = json.loads(lines[2])
        tick["summary"] = "changed"
        lines[2] = json.dumps(tick).encode()
    run.put(lines)
    assert run.verify() == EXIT_DEFECT
    out = capsys.readouterr().out
    assert OTHER_KEY_TEXT not in out
    assert "[edit] seq 1" in out and "the fingerprint was changed" in out
    assert ("[edit] seq 3" in out) is also_edit_content


def test_l185_no_key_runs_structure_only_and_labels_every_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = Run(tmp_path)
    s = settings_for(run.data, None)
    assert verify_trace(s, run.run_id, system=False) == EXIT_CANNOT_RUN
    assert "--no-key" in capsys.readouterr().out
    assert verify_trace(s, run.run_id, system=False, no_key=True) == EXIT_OK
    out = capsys.readouterr().out.splitlines()
    assert out and all(line.startswith(NO_KEY_LABEL) for line in out)
    assert any("structure: intact" in line for line in out)
    assert not any("chain: intact" in line for line in out)
    lines = run.lines()
    del lines[2]
    run.put(lines)
    assert verify_trace(s, run.run_id, system=False, no_key=True) == EXIT_DEFECT
    out = capsys.readouterr().out.splitlines()
    assert all(line.startswith(NO_KEY_LABEL) for line in out)
    assert any("[gap]" in line for line in out)


# --- C-04: hostile numbers are malformed lines, never a crash -----------------------------------


@pytest.mark.parametrize("number", [b"1e999", b"-1e999", b"NaN", b"Infinity", b"9" * 5000])
def test_hostile_numbers_are_reported_not_raised(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], number: bytes
) -> None:
    run = Run(tmp_path, close=False)
    lines = run.lines()
    assert b'"data":{}' in lines[2]
    lines[2] = lines[2].replace(b'"data":{}', b'"data":{"n":' + number + b"}")
    run.put(lines)
    assert run.verify() == EXIT_DEFECT
    out = capsys.readouterr().out
    assert "[malformed] file: line 3" in out and "JSON rule broken" in out


# --- C-05: verify opens only regular files, never through a symlink ------------------------------


def test_a_symlinked_trace_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = Run(tmp_path, close=False)
    elsewhere = tmp_path / "elsewhere.jsonl"
    run.path.rename(elsewhere)
    run.path.symlink_to(elsewhere)
    assert run.verify() == EXIT_CANNOT_RUN
    assert "refused" in capsys.readouterr().out


def test_a_fifo_trace_is_refused_without_blocking(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = Run(tmp_path, close=False)
    run.path.unlink()
    os.mkfifo(run.path)
    result: list[int] = []
    worker = threading.Thread(target=lambda: result.append(run.verify()), daemon=True)
    worker.start()
    worker.join(timeout=10)
    if worker.is_alive():  # unblock the old behaviour's open() so the thread can end
        fd = os.open(run.path, os.O_WRONLY | os.O_NONBLOCK)
        os.close(fd)
        pytest.fail("trace verify blocked on a FIFO")
    assert result == [EXIT_CANNOT_RUN]
    assert "not a regular file" in capsys.readouterr().out
