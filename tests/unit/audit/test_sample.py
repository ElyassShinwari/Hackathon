# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Curated sample trace and unkeyed manifest (16 L-J6; P3-11 F3)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_replay import Env
from test_verify import settings_for

from sentinel.audit.blobs import write_blob
from sentinel.audit.replay import replay_trace
from sentinel.audit.sample import (
    MANIFEST_NAME,
    SampleRefused,
    check_manifest,
    curate_sample,
)
from sentinel.audit.verify import verify_trace
from sentinel.storage.layout import StorageLayout


def install_gate(monkeypatch: pytest.MonkeyPatch, allow: bool) -> list[dict[str, bytes]]:
    """A stand-in for P4-08's module, only to drive the wrapper; it records what it was shown."""
    seen: list[dict[str, bytes]] = []

    def check_export(data: bytes, blobs: dict[str, bytes]) -> tuple[bool, list[str]]:
        seen.append(blobs)
        return (True, []) if allow else (False, ["POL-27: a finding"])

    monkeypatch.setitem(
        sys.modules, "sentinel.audit.export_gate", SimpleNamespace(check_export=check_export)
    )
    return seen


def make(env: Env, tmp_path: Path) -> Path:
    return curate_sample(
        env.path,
        tmp_path / "sample",
        run_id=env.run_id,
        label="SCRIPTED sample",
        source_data_dir=env.data,
    )


def test_sample_passes_no_key_and_never_says_tamper_evidence(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    install_gate(monkeypatch, True)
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


def test_manifest_matches_then_names_a_changed_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_gate(monkeypatch, True)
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


def test_curation_needs_the_real_gate_module_and_its_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = Env(tmp_path / "src")
    # The gate module exists now, so removing it from sys.modules would only re-import it: a
    # None entry makes the import itself fail, as a missing module did before P4-08 merged.
    monkeypatch.setitem(sys.modules, "sentinel.audit.export_gate", None)
    with pytest.raises(SampleRefused, match="POL-27 export gate not available"):
        make(env, tmp_path / "a")
    install_gate(monkeypatch, False)
    with pytest.raises(SampleRefused, match="refused"):
        make(env, tmp_path / "b")
    assert not (tmp_path / "a" / "sample").exists() and not (tmp_path / "b" / "sample").exists()


def test_referenced_blobs_are_shown_to_the_gate_and_copied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = Env(tmp_path / "src")
    layout = StorageLayout(env.data)
    sha = write_blob(layout, b"model input")
    docs = [json.loads(x) for x in env.path.read_bytes().split(b"\n") if x]
    docs[1]["data"] = {"input_blob": sha}
    env.path.write_bytes(b"".join(json.dumps(d).encode() + b"\n" for d in docs))
    seen = install_gate(monkeypatch, True)
    sample = make(env, tmp_path)
    assert seen == [{sha: b"model input"}]
    assert StorageLayout(sample).blob_path(sha).read_bytes() == b"model input"
    assert check_manifest(sample).ok  # the manifest covers the blob too
    docs[1]["data"] = {"input_blob": "f" * 64}  # a reference that resolves to nothing
    env.path.write_bytes(b"".join(json.dumps(d).encode() + b"\n" for d in docs))
    with pytest.raises(SampleRefused, match="referenced blob"):
        curate_sample(
            env.path,
            tmp_path / "other",
            run_id=env.run_id,
            label="x",
            source_data_dir=env.data,
        )
