# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Curated sample trace and unkeyed manifest (16 L-J6; P3-11 F3)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from test_replay import Env
from test_verify import settings_for

from sentinel.audit.replay import replay_trace
from sentinel.audit.sample import (
    MANIFEST_NAME,
    SampleRefused,
    check_manifest,
    curate_sample,
)
from sentinel.audit.verify import verify_trace
from sentinel.storage.layout import StorageLayout


def allow(_: bytes) -> tuple[bool, list[str]]:
    return True, []


def deny(_: bytes) -> tuple[bool, list[str]]:
    return False, ["POL-27: a finding"]


def make(env: Env, tmp_path: Path) -> Path:
    return curate_sample(
        env.path, tmp_path / "sample", run_id=env.run_id, label="SCRIPTED sample", gate=allow
    )


def test_sample_passes_no_key_and_never_says_tamper_evidence(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path / "src", scripted=True)
    sample = make(env, tmp_path)
    judge: Any = settings_for(sample, None)  # a judge: no key at all
    assert verify_trace(judge, env.run_id, system=False, no_key=True) == 0
    out = capsys.readouterr().out
    assert "HMAC not checked" in out and "FAILED" not in out
    assert all("HMAC not checked" in line for line in out.splitlines() if line.strip())
    assert verify_trace(judge, env.run_id, system=False) == 2  # no key, no --no-key: no check
    capsys.readouterr()
    path = StorageLayout(sample).run_trace_path(env.run_id)
    assert replay_trace(path, judge, no_key=True) == 0
    text = capsys.readouterr().out
    assert "FAILED" not in text and "SCRIPTED" in text
    assert "tamper evidence" not in (out + text).replace("not tamper evidence", "")


def test_manifest_matches_then_names_a_changed_file(tmp_path: Path) -> None:
    env = Env(tmp_path / "src")
    sample = make(env, tmp_path)
    assert check_manifest(sample).ok
    trace = StorageLayout(sample).run_trace_path(env.run_id)
    trace.write_bytes(trace.read_bytes() + b"x")
    result = check_manifest(sample)
    assert not result.ok and any(env.run_id in f and "changed" in f for f in result.findings)
    (sample / "extra.txt").write_text("x")
    assert any("extra.txt: not in the manifest" in f for f in check_manifest(sample).findings)
    (sample / MANIFEST_NAME).unlink()
    assert not check_manifest(sample).ok


def test_curation_needs_a_gate_that_allows(tmp_path: Path) -> None:
    env = Env(tmp_path / "src")
    with pytest.raises(SampleRefused, match="no export gate"):
        curate_sample(env.path, tmp_path / "a", run_id=env.run_id, label="x", gate=None)
    with pytest.raises(SampleRefused, match="refused"):
        curate_sample(env.path, tmp_path / "b", run_id=env.run_id, label="x", gate=deny)
    assert not (tmp_path / "a").exists() and not (tmp_path / "b").exists()
