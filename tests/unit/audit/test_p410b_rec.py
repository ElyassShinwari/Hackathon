# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10b-rec: the variants next to the red team's REC findings. A rebuild never blesses a cut
(RT-REC-01, -02): REBUILT is its own verdict, and a run trace cut to nothing and started again
by the writer fails; the export gate refuses a REBUILT trace; a curated sample is recognised by
its whole shape only (RT-REC-03). Keys are generated at runtime; scripted, offline."""

from __future__ import annotations

import contextlib
import io
import shutil
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

from sentinel.audit.keyproof import SAMPLE_WARNING, is_curated_sample
from sentinel.audit.replay import EXIT_REBUILT as REPLAY_EXIT_REBUILT
from sentinel.audit.replay import replay_trace
from sentinel.audit.sample import LABEL_NAME, write_manifest
from sentinel.audit.verify import EXIT_DEFECT, EXIT_OTHER_KEY, EXIT_REBUILT, verify_trace_result
from sentinel.config import TraceSettings
from sentinel.domain.common import Actor, new_ulid
from sentinel.domain.events import EventDraft, EventScope, EventType, RunOutcomeData
from sentinel.domain.run import Outcome, RunState
from sentinel.storage.layout import StorageLayout
from sink_support import heartbeat, make_writer, new_key, run_created


def settings_for(data: Path, key: str) -> Any:
    return SimpleNamespace(data_dir=data, audit_key=SecretStr(key), trace=TraceSettings())


def outcome(run_id: str, value: Outcome) -> EventDraft:
    return EventDraft(scope=EventScope.RUN, run_id=run_id, type=EventType.RUN_OUTCOME,
                      state=RunState.ENDED, actor=Actor.SYSTEM, summary="outcome",
                      data=RunOutcomeData(outcome=value).model_dump(mode="json"))


def closed_run(data: Path, key: str) -> tuple[str, Path]:
    writer = make_writer(data, key)
    run_id = new_ulid()
    assert writer.write(run_created(run_id)).persisted
    for _ in range(3):
        assert writer.write(heartbeat(run_id)).persisted
    assert writer.write(outcome(run_id, Outcome.ESCALATED)).persisted
    assert writer.close_run(run_id, Outcome.ESCALATED).persisted
    writer.close()
    return run_id, StorageLayout(data).run_trace_path(run_id)


def drop_row(data: Path, trace_id: str) -> None:
    with sqlite3.connect(StorageLayout(data).db_path) as conn:
        conn.execute("DELETE FROM traces WHERE trace_id = ?", (trace_id,))


def test_a_run_trace_cut_to_nothing_is_never_started_again_by_the_writer(tmp_path: Path) -> None:
    """The cut-to-nothing variant of RT-REC-01: the writer refuses to start a run trace with
    anything but run.created (the contract), so the recovery path cannot re-seal an emptied
    trace; verify also fails any run trace whose seq 1 is not run.created (defence in depth)."""
    data, key = tmp_path / "data", new_key()
    run_id, path = closed_run(data, key)
    path.write_bytes(b"")  # key-less: the whole history is gone ...
    drop_row(data, run_id)  # ... and its anchor row
    writer = make_writer(data, key)  # SENTINEL's recovery would write the run's end again
    assert not writer.write(outcome(run_id, Outcome.INTERRUPTED)).persisted
    assert not writer.close_run(run_id, Outcome.INTERRUPTED).persisted
    writer.close()
    assert verify_trace_result(settings_for(data, key), run_id).exit_code != 0


def test_a_rebuilt_anchor_is_its_own_verdict_and_says_so(tmp_path: Path) -> None:
    data, key = tmp_path / "data", new_key()
    writer = make_writer(data, key)
    run_id = new_ulid()
    assert writer.write(run_created(run_id)).persisted
    writer.close()
    drop_row(data, run_id)  # e.g. the index row was lost
    writer = make_writer(data, key)
    assert writer.write(heartbeat(run_id)).persisted  # rebuilt from the file, sealed REBUILT
    writer.close()
    result = verify_trace_result(settings_for(data, key), run_id)
    assert result.verdict == "REBUILT" and result.exit_code == EXIT_REBUILT
    assert ("SQLite anchor", "REBUILT") in {(n, s) for n, s, _ in result.anchors}
    assert any("NOT VERIFIED: REBUILT" in line for line in result.lines)
    # replay says the same: REBUILT, never VERIFIED, and its own exit code
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = replay_trace(StorageLayout(data).run_trace_path(run_id), settings_for(data, key))
    assert code == REPLAY_EXIT_REBUILT
    assert "chain: REBUILT" in buffer.getvalue() and "chain: VERIFIED" not in buffer.getvalue()
    # deleting the rebuilt row again does not help: a local trace without its anchor
    drop_row(data, run_id)
    assert verify_trace_result(settings_for(data, key), run_id).exit_code == EXIT_DEFECT


@pytest.mark.skipif(shutil.which("gitleaks") is None, reason="gitleaks binary not installed")
def test_the_export_gate_refuses_a_rebuilt_trace(tmp_path: Path) -> None:
    from test_export_gate import World

    world = World(tmp_path)
    path, run_id, writer = world.trace()
    writer.close()
    drop_row(world.data, run_id)
    writer = make_writer(world.data, world.key)
    assert writer.write(heartbeat(run_id)).persisted
    writer.close()
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    assert not verdict.allowed
    assert "trace:keyed-verify-rebuilt-anchor" in {f.rule for f in verdict.findings}


def test_marker_files_with_a_valid_manifest_never_make_a_recorded_directory_a_sample(
    tmp_path: Path,
) -> None:
    data, key = tmp_path / "data", new_key()
    run_id, path = closed_run(data, key)
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(f"{StorageLayout(data).db_path}{suffix}").unlink(missing_ok=True)
    (data / LABEL_NAME).write_text("label\n", encoding="utf-8")
    write_manifest(data)  # a valid manifest over everything there, lock files included
    assert not is_curated_sample(data)  # a lock file is not part of a sample
    result = verify_trace_result(settings_for(data, key), run_id)
    assert result.exit_code == EXIT_DEFECT, result.lines


def test_a_directory_cut_down_to_a_samples_shape_is_not_checked_with_the_warning(
    tmp_path: Path,
) -> None:
    """The documented limit: key-less, everything else removed and the label and manifest made
    again. It reads NOT CHECKED (never PASS) and always with the sample warning."""
    data, key = tmp_path / "data", new_key()
    run_id, path = closed_run(data, key)
    keep = path.read_bytes()
    shutil.rmtree(data)  # every other file of the data directory removed
    path.parent.mkdir(parents=True)
    path.write_bytes(keep)
    (data / LABEL_NAME).write_text("label\n", encoding="utf-8")
    write_manifest(data)
    assert is_curated_sample(data)
    # seen with a key that does not verify it (as a key-less rewrite of every keyed value is)
    result = verify_trace_result(settings_for(data, new_key()), run_id)
    assert result.exit_code == EXIT_OTHER_KEY
    assert any(SAMPLE_WARNING in line for line in result.lines)
