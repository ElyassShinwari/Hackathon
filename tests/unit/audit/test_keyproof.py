# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Decision L244 (P4-04r HIGH-1, MEDIUM-1, R-HIGH-1): when replay and verify may say "not
checked". Only this trace's own anchor row counts; a trace recorded here is always keyed; a
shipped trace on a judge's machine is never a false FAILED, whatever sealed rows that machine
holds (14 L185; P3-11 F2; 16 L-J6)."""

from __future__ import annotations

import json
import os
import secrets
import shutil
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

import pytest
from test_verify import Env, settings_for

from sentinel.audit.chain import Chain
from sentinel.audit.keyproof import SAMPLE_MARKERS
from sentinel.audit.replay import replay_trace
from sentinel.audit.verify import (
    EXIT_OTHER_KEY,
    OTHER_KEY_TEXT,
    verify_trace,
    verify_trace_result,
)
from sentinel.domain.common import new_ulid
from sentinel.storage.layout import StorageLayout
from sink_support import make_writer, new_key, run_created, system_event

T = TypeVar("T")


def rewrite_everything(env: Env) -> None:
    docs = [json.loads(x) for x in env.path.read_bytes().split(b"\n") if x]
    for doc in docs:
        doc["summary"] = "rewritten by someone without the key"
        if doc["type"] == "run.created":
            doc["data"]["key_fingerprint"] = "f" * 16
    docs[0]["prev_hash"] = "a" * 64
    env.path.write_bytes(b"".join(json.dumps(d).encode() + b"\n" for d in docs))


def shipped_copy(path: Path, tmp_path: Path) -> Path:
    """The judge path: a trace shipped in the repository's `traces/`, outside any data
    directory's own traces folder."""
    target = tmp_path / "repo" / "traces" / path.name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, target)
    return target


def chain_line(out: str) -> str:
    return next(line for line in out.splitlines() if line.startswith("chain:"))


def run_sql(data: Path, sql: str, *args: object) -> None:
    db = sqlite3.connect(StorageLayout(data).db_path)
    db.execute(sql, args)
    db.commit()
    db.close()


# --- case 1: this trace's row is sealed under the current key --------------------------------


def test_case1_good_trace_is_verified(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    env = Env(tmp_path / "h")
    settings = settings_for(env.data, env.key)
    assert replay_trace(env.path, settings) == 0
    assert chain_line(capsys.readouterr().out) == "chain: VERIFIED (6 events)"
    assert verify_trace(settings, env.run_id, system=False) == 0


def test_case1_rewritten_trace_with_the_anchor_present_is_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path / "h")
    rewrite_everything(env)
    settings = settings_for(env.data, env.key)
    assert replay_trace(env.path, settings) == 1
    out = capsys.readouterr().out
    assert "chain: FAILED (HMAC does not recompute" in out and "NOT CHECKED" not in out
    assert verify_trace(settings, env.run_id, system=False) == 1
    out = capsys.readouterr().out
    assert "HMAC does not recompute" in out and "SQLite anchor" in out
    assert "another key" not in out
    # the same file shipped elsewhere is still this key's: its own row is sealed here
    copy = shipped_copy(env.path, tmp_path)
    assert replay_trace(copy, settings) == 1


def test_case1_a_cut_tail_fails_replay_through_the_sealed_anchor(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path / "h")
    env.put(env.lines()[:-2])  # every remaining HMAC still recomputes
    settings = settings_for(env.data, env.key)
    assert replay_trace(env.path, settings) == 1
    assert "the tail was cut" in chain_line(capsys.readouterr().out)
    assert verify_trace(settings, env.run_id, system=False) == 1


def test_case1_a_row_ahead_because_a_live_run_appended_is_not_a_cut(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Replay reads the row after the file: an append in between is re-read, never a cut."""
    from sentinel.audit import replay as replay_module
    from sink_support import heartbeat

    env = Env(tmp_path / "h")
    real = replay_module._read_trace
    snapshot = real(env.path, 1 << 28, 1 << 20)
    assert env.writer.write(heartbeat(env.run_id)).persisted  # the row moves past the snapshot
    calls: list[int] = []

    def first_the_snapshot(*args: object) -> object:
        calls.append(1)
        return snapshot if len(calls) == 1 else real(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(replay_module, "_read_trace", first_the_snapshot)
    assert replay_trace(env.path, settings_for(env.data, env.key)) == 0
    assert chain_line(capsys.readouterr().out) == "chain: VERIFIED (6 events)"
    assert len(calls) == 2


# --- case 2: the row exists but its seal fails under the current key -------------------------


def test_case2_a_whole_directory_key_rotation_is_not_checked_never_edited(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """L244 (2): the key changed and nothing in this directory is sealed under the new key."""
    data = tmp_path / "rot"
    k1, k2 = new_key(), new_key()
    w1 = make_writer(data, k1)
    r1 = new_ulid()
    assert w1.write(run_created(r1)).persisted
    assert w1.write(system_event()).persisted  # the system trace's row is under k1 too
    w1.close()
    settings = settings_for(data, k2)
    path = StorageLayout(data).run_trace_path(r1)
    assert replay_trace(path, settings) == 0
    line = chain_line(capsys.readouterr().out)
    assert "CHAIN NOT CHECKED" in line and "FAILED" not in line
    assert f"recorded under another key (fingerprint {Chain(k1).fingerprint()})" in line
    assert "not tamper evidence" in line
    assert verify_trace(settings, r1, system=False) == EXIT_OTHER_KEY
    out = capsys.readouterr().out
    assert "written under another key: HMAC not checkable here" in out
    assert "recorded under another key" in out and "edit" not in out.lower()


WARNING_LINE = (
    "WARNING: this data directory holds no record under the current key: if you did not rotate "
    "the key, treat this trace as tampered"
)


def test_the_rotation_warning_appears_only_for_a_whole_directory_rotation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The accepted limit of L244 (2) is said wherever it applies, and nowhere else."""
    data = tmp_path / "rot"
    k1, k2 = new_key(), new_key()
    w1 = make_writer(data, k1)
    r1 = new_ulid()
    assert w1.write(run_created(r1)).persisted
    w1.close()
    rotated = settings_for(data, k2)
    path = StorageLayout(data).run_trace_path(r1)
    assert replay_trace(path, rotated) == 0
    assert capsys.readouterr().out.splitlines().count(WARNING_LINE) == 2  # header and footer
    assert verify_trace(rotated, r1, system=False) == EXIT_OTHER_KEY
    assert WARNING_LINE in capsys.readouterr().out.splitlines()
    # never on the judge path (no row for the trace), never for a genuine trace
    ours = Env(tmp_path / "ours")
    judge = Env(tmp_path / "judge")
    shipped = shipped_copy(ours.path, tmp_path)
    judge_settings = settings_for(judge.data, judge.key)
    assert replay_trace(shipped, judge_settings) == 0
    assert "WARNING" not in capsys.readouterr().out
    result = verify_trace_result(judge_settings, ours.run_id, trace_file=shipped)
    assert result.verdict == "OTHER_KEY" and not any("WARNING" in x for x in result.lines)
    own = settings_for(ours.data, ours.key)
    assert replay_trace(ours.path, own) == 0
    assert verify_trace(own, ours.run_id, system=False) == 0
    assert "WARNING" not in capsys.readouterr().out


def test_case2_a_mixed_key_directory_is_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """L244 (2) as tightened: once a row of this directory is sealed under the new key, an
    old-key trace is FAILED (mixed-key directories already fail kill writes); never "[edit]"."""
    data = tmp_path / "mixed"
    k1, k2 = new_key(), new_key()
    w1 = make_writer(data, k1)
    r1 = new_ulid()
    assert w1.write(run_created(r1)).persisted
    w1.close()
    w2 = make_writer(data, k2)
    assert w2.write(run_created(new_ulid())).persisted  # a new run, sealed under k2
    settings = settings_for(data, k2)
    path = StorageLayout(data).run_trace_path(r1)
    assert replay_trace(path, settings) == 1
    line = chain_line(capsys.readouterr().out)
    assert "FAILED" in line and "other anchor rows of this index verify under it" in line
    assert verify_trace(settings, r1, system=False) == 1
    out = capsys.readouterr().out
    assert OTHER_KEY_TEXT not in out and "[edit]" not in out


def test_case2_the_sql_update_attack_is_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """P4-04r R3-HIGH-1: a key-less rewrite of a local trace (another fingerprint) plus one
    UPDATE that gives its row a random seal, in a directory whose other rows are sealed under
    the current key, is FAILED, not a rotation."""
    env = Env(tmp_path / "att")
    assert env.writer.write(system_event()).persisted  # a sealed row of the current key
    rewrite_everything(env)
    run_sql(
        env.data, "UPDATE traces SET mac = ? WHERE trace_id = ?", secrets.token_hex(32), env.run_id
    )
    settings = settings_for(env.data, env.key)
    assert replay_trace(env.path, settings) == 1
    line = chain_line(capsys.readouterr().out)
    assert "FAILED" in line and "NOT CHECKED" not in line
    assert verify_trace(settings, env.run_id, system=False) == 1
    out = capsys.readouterr().out
    assert OTHER_KEY_TEXT not in out and "FAILED" in out


def test_case2_one_forged_row_among_sealed_rows_is_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path / "h")
    other = new_ulid()
    assert env.writer.write(run_created(other)).persisted
    rewrite_everything(env)
    run_sql(env.data, "UPDATE traces SET mac = ? WHERE trace_id = ?", "e" * 64, env.run_id)
    settings = settings_for(env.data, env.key)
    assert replay_trace(env.path, settings) == 1
    assert verify_trace(settings, env.run_id, system=False) == 1
    capsys.readouterr()
    # the untouched trace of the same directory still verifies
    assert verify_trace(settings, other, system=False) == 0
    assert "chain: intact" in capsys.readouterr().out


def test_case2_a_forged_row_claiming_the_current_key_is_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path / "h")
    run_sql(env.data, "UPDATE traces SET mac = ? WHERE trace_id = ?", "0" * 64, env.run_id)
    settings = settings_for(env.data, env.key)
    assert replay_trace(env.path, settings) == 1
    line = chain_line(capsys.readouterr().out)
    assert "FAILED" in line and "a forged or changed row" in line
    assert verify_trace(settings, env.run_id, system=False) == 1
    assert "SQLite anchor: MISMATCH" in capsys.readouterr().out
    # also when the trace was rewritten to claim the current key while nothing verifies
    docs = [json.loads(x) for x in env.lines()]
    for doc in docs:
        doc["summary"] = "forged"
    docs[0]["prev_hash"] = "a" * 64
    env.put([json.dumps(d).encode() for d in docs])
    assert replay_trace(env.path, settings) == 1
    assert "a forged or changed row" in chain_line(capsys.readouterr().out)
    assert verify_trace(settings, env.run_id, system=False) == 1
    assert "another key" not in capsys.readouterr().out


def test_case2_a_cleared_seal_with_a_foreign_fingerprint_is_failed_not_rotation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A rotated key leaves its row sealed under the old key; a row with no seal is cleared."""
    env = Env(tmp_path / "h")
    rewrite_everything(env)  # a foreign fingerprint, nothing verifies under this key
    run_sql(env.data, "UPDATE traces SET mac = NULL WHERE trace_id = ?", env.run_id)
    settings = settings_for(env.data, env.key)
    assert replay_trace(env.path, settings) == 1
    line = chain_line(capsys.readouterr().out)
    assert "carries no keyed seal" in line and "NOT CHECKED" not in line
    assert verify_trace(settings, env.run_id, system=False) == 1
    assert OTHER_KEY_TEXT not in capsys.readouterr().out


# --- case 3: no row for this trace -----------------------------------------------------------


def test_case3_a_local_trace_with_its_row_deleted_is_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path / "h")
    assert env.writer.write(run_created(new_ulid())).persisted  # other rows stay sealed
    run_sql(env.data, "DELETE FROM traces WHERE trace_id = ?", env.run_id)
    settings = settings_for(env.data, env.key)
    assert replay_trace(env.path, settings) == 1  # unchanged, but its anchor is gone
    assert "a local trace without its anchor" in chain_line(capsys.readouterr().out)
    assert verify_trace(settings, env.run_id, system=False) == 1
    assert "SQLite anchor: MISMATCH" in capsys.readouterr().out
    rewrite_everything(env)
    assert replay_trace(env.path, settings) == 1
    line = chain_line(capsys.readouterr().out)
    assert "a local trace without its anchor" in line and "NOT CHECKED" not in line
    assert verify_trace(settings, env.run_id, system=False) == 1
    out = capsys.readouterr().out
    assert "FAILED: a local trace without its anchor" in out
    assert "[edit]" not in out and OTHER_KEY_TEXT not in out  # no event is claimed changed


def test_case3_a_foreign_trace_with_other_sealed_rows_is_not_checked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The judge path: the judge has run SENTINEL once (sealed rows of their own) and replays
    a shipped trace, unchanged: NOT CHECKED, never FAILED (P3-11 F2; P4-04r R-HIGH-1 S1)."""
    ours = Env(tmp_path / "ours")
    judge = Env(tmp_path / "judge")
    shipped = shipped_copy(ours.path, tmp_path)
    settings = settings_for(judge.data, judge.key)
    for path in (ours.path, shipped):
        assert replay_trace(path, settings) == 0
        line = chain_line(capsys.readouterr().out)
        assert "CHAIN NOT CHECKED" in line and "FAILED" not in line
        assert "no anchor for this trace in this data directory" in line
        assert "not tamper evidence" in line
    result = verify_trace_result(settings, ours.run_id, trace_file=shipped)
    assert result.verdict == "OTHER_KEY" and result.exit_code == EXIT_OTHER_KEY
    assert not any("edit" in line.lower() for line in result.lines)
    # an empty data directory gives the same answer
    empty = tmp_path / "empty"
    empty.mkdir()
    assert replay_trace(shipped, settings_for(empty, judge.key)) == 0
    assert "CHAIN NOT CHECKED" in capsys.readouterr().out


def test_case3_a_curated_sample_with_a_key_is_not_a_false_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """P4-04r R3-MED-1: a judge with a key checks a curated sample as its data directory
    (`--data-dir`): its trace was not recorded there, so it is NOT CHECKED, never FAILED."""
    from sentinel.audit.sample import LABEL_NAME, MANIFEST_NAME, write_manifest

    assert (LABEL_NAME, MANIFEST_NAME) == SAMPLE_MARKERS
    ours = Env(tmp_path / "ours")
    sample = tmp_path / "sample"
    target = StorageLayout(sample).run_trace_path(ours.run_id)
    target.parent.mkdir(parents=True)
    shutil.copy(ours.path, target)
    (sample / LABEL_NAME).write_text("SCRIPTED sample\n", encoding="utf-8")
    write_manifest(sample)
    judge = settings_for(sample, new_key())
    assert verify_trace(judge, ours.run_id, system=False) == EXIT_OTHER_KEY
    out = capsys.readouterr().out
    assert "FAILED" not in out and "no anchor for this trace in this data directory" in out
    assert replay_trace(target, judge) == 0
    line = chain_line(capsys.readouterr().out)
    assert "CHAIN NOT CHECKED" in line and "not tamper evidence" in line
    # the documented command still works: --no-key checks the structure only
    assert verify_trace(judge, ours.run_id, system=False, no_key=True) == 0


def test_case3_sample_markers_never_hide_a_local_trace_while_the_index_exists(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path / "h")
    for name in SAMPLE_MARKERS:
        (env.data / name).write_text("planted\n", encoding="utf-8")
    run_sql(env.data, "DELETE FROM traces WHERE trace_id = ?", env.run_id)
    settings = settings_for(env.data, env.key)
    assert replay_trace(env.path, settings) == 1
    assert "a local trace without its anchor" in chain_line(capsys.readouterr().out)
    assert verify_trace(settings, env.run_id, system=False) == 1


def test_case3_the_judge_path_stays_not_checkable_for_a_rewritten_foreign_trace(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path / "h")
    rewrite_everything(env)  # any foreign key looks like this to the judge's key
    judge = tmp_path / "judge"
    judge.mkdir()
    shipped = shipped_copy(env.path, tmp_path)
    assert replay_trace(shipped, settings_for(judge, env.key)) == 0
    assert "CHAIN NOT CHECKED" in capsys.readouterr().out


def test_reading_the_anchor_creates_and_changes_no_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Replay writes nothing (REPLAY-01): a read-only SQLite open would create the -wal and
    -shm files when the writer has closed the database; the anchor read must not."""
    env = Env(tmp_path / "h")
    env.writer.close()

    def files() -> dict[str, int]:
        return {p.name: p.stat().st_mtime_ns for p in env.data.rglob("*") if p.is_file()}

    before = files()
    settings = settings_for(env.data, env.key)
    assert replay_trace(env.path, settings) == 0
    assert verify_trace(settings, env.run_id, system=False) == 0
    assert "SQLite anchor: MATCH" in capsys.readouterr().out
    assert files() == before


def test_a_fifo_as_the_index_database_never_blocks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """P4-04r R-MED-2: the database (or a side file) is lstat-checked before any open."""
    ours = Env(tmp_path / "ours")
    judge = tmp_path / "judge"
    judge.mkdir()
    os.mkfifo(StorageLayout(judge).db_path)
    shipped = shipped_copy(ours.path, tmp_path)
    settings = settings_for(judge, new_key())
    assert bounded(lambda: replay_trace(shipped, settings)) == 0  # not checked, never blocked
    assert "CHAIN NOT CHECKED" in capsys.readouterr().out
    side = tmp_path / "side"
    side.mkdir()
    shutil.copy(StorageLayout(ours.data).db_path, StorageLayout(side).db_path)
    os.mkfifo(str(StorageLayout(side).db_path) + "-wal")
    side_settings = settings_for(side, ours.key)
    result = bounded(lambda: verify_trace_result(side_settings, ours.run_id, trace_file=shipped))
    assert result.verdict == "DEFECT"  # the anchor is refused, never opened
    assert any("refused" in detail for _, _, detail in result.anchors)
    local = tmp_path / "local"
    local_env = Env(local)
    os.unlink(StorageLayout(local_env.data).db_path)
    os.mkfifo(StorageLayout(local_env.data).db_path)
    local_settings = settings_for(local_env.data, local_env.key)
    assert bounded(lambda: replay_trace(local_env.path, local_settings)) == 1
    assert "a local trace without its anchor" in capsys.readouterr().out
    assert bounded(lambda: verify_trace(local_settings, local_env.run_id, system=False)) == 1


def bounded(fn: Callable[[], T], seconds: float = 20.0) -> T:
    """Run `fn` on a thread; a blocked open fails the test instead of hanging it."""
    box: list[T] = []
    worker = threading.Thread(target=lambda: box.append(fn()), daemon=True)
    worker.start()
    worker.join(seconds)
    assert not worker.is_alive(), "the call blocked"
    return box[0]
