# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`verify_trace_result`: the function P4-08's export gate calls on a quarantined copy."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from test_verify import Env, settings_for

from sentinel.audit.verify import NO_KEY_LABEL, verify_trace, verify_trace_result
from sentinel.storage.layout import StorageLayout
from sink_support import heartbeat, read_lines


def quarantine(env: Env, tmp_path: Path) -> Path:
    copy = tmp_path / "quarantine" / "copy.jsonl"
    copy.parent.mkdir()
    shutil.copy(env.path, copy)
    return copy


def test_a_quarantined_copy_passes_against_the_host_anchors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path)
    copy = quarantine(env, tmp_path)
    result = verify_trace_result(settings_for(env.data, env.key), env.run_id, trace_file=copy)
    assert result.verdict == "PASS" and result.exit_code == 0 and result.findings == ()
    assert any(name == "SQLite anchor" and status == "MATCH" for name, status, _ in result.anchors)
    assert capsys.readouterr().out == ""  # it printed nothing; the lines are in the result


def test_an_edited_copy_fails_and_the_host_file_is_untouched(tmp_path: Path) -> None:
    env = Env(tmp_path)
    copy = quarantine(env, tmp_path)
    copy.write_bytes(copy.read_bytes().replace(b"tick 1", b"tick X"))
    original = env.path.read_bytes()
    result = verify_trace_result(settings_for(env.data, env.key), env.run_id, trace_file=copy)
    assert result.verdict == "DEFECT" and any(cls == "edit" for cls, _, _ in result.findings)
    assert env.path.read_bytes() == original


def test_anchors_passed_in_must_lie_on_the_chain(tmp_path: Path) -> None:
    env = Env(tmp_path)
    copy = quarantine(env, tmp_path)
    events = read_lines(copy)
    good = ("PR body", events[2]["seq"], events[2]["hash"])
    bad = ("PR body", events[2]["seq"], "0" * 64)
    settings = settings_for(env.data, env.key)
    ok = verify_trace_result(settings, env.run_id, trace_file=copy, extra_heads=[good])
    assert ok.verdict == "PASS" and any("passed in" in name for name, _, _ in ok.anchors)
    refused = verify_trace_result(settings, env.run_id, trace_file=copy, extra_heads=[bad])
    assert refused.verdict == "DEFECT"
    assert any(status == "MISMATCH" for _, status, _ in refused.anchors)


def test_no_key_and_other_key_verdicts(tmp_path: Path) -> None:
    env = Env(tmp_path)
    copy = quarantine(env, tmp_path)
    nokey = verify_trace_result(
        settings_for(env.data, None), env.run_id, trace_file=copy, no_key=True
    )
    assert nokey.verdict == "PASS" and all("HMAC not checked" in line for line in nokey.lines)
    cannot = verify_trace_result(settings_for(env.data, None), env.run_id, trace_file=copy)
    assert cannot.verdict == "CANNOT_RUN"


def test_verify_checks_blob_hashes_with_and_without_the_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """16 L-J6 lists blob hashes among the `--no-key` checks (P4-04r LOW-2)."""
    env = Env(tmp_path)
    stored = env.writer.put_blob(b"model output")
    assert stored.status.value == "persisted" and stored.sha256 is not None
    assert env.writer.write(heartbeat(env.run_id, data={"output_blob": stored.sha256})).persisted
    settings = settings_for(env.data, env.key)
    assert verify_trace(settings, env.run_id, system=False) == 0
    assert verify_trace(settings, env.run_id, system=False, no_key=True) == 0
    capsys.readouterr()
    blob = StorageLayout(env.data).blob_path(stored.sha256)
    blob.chmod(0o600)
    blob.write_bytes(b"model output, changed")
    assert verify_trace(settings, env.run_id, system=False) == 1
    assert "[blob]" in capsys.readouterr().out
    assert verify_trace(settings, env.run_id, system=False, no_key=True) == 1
    lines = capsys.readouterr().out.splitlines()
    assert any("[blob]" in line for line in lines)
    assert all(line.startswith(NO_KEY_LABEL) for line in lines)
