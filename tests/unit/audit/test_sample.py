# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Curated sample trace and unkeyed manifest (16 L-J6; P3-11 F3), exported through the one gate
path, `export_gate.export_artefact` (RT-REC-23)."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr
from test_replay import Env
from test_verify import settings_for

from sentinel.audit import export_gate
from sentinel.audit.blobs import write_blob
from sentinel.audit.keyproof import is_curated_sample
from sentinel.audit.replay import replay_trace
from sentinel.audit.sample import (
    MANIFEST_NAME,
    SampleRefused,
    check_manifest,
    curate_sample,
)
from sentinel.audit.verify import verify_trace
from sentinel.config import TraceSettings
from sentinel.storage.layout import StorageLayout
from sink_support import make_writer


def install_gate(monkeypatch: pytest.MonkeyPatch, allow: bool) -> list[dict[str, bytes]]:
    """A stand-in for P4-08's module, only to drive the wrapper: it records the staged files it
    was shown and copies them (allow) or refuses."""
    seen: list[dict[str, bytes]] = []

    def export_artefact(settings: Any, source: Path, dest: Path, **_kw: Any) -> Any:
        files = {
            p.relative_to(source).as_posix(): p.read_bytes()
            for p in sorted(source.rglob("*"))
            if p.is_file()
        }
        seen.append(files)
        if not allow:
            return SimpleNamespace(allowed=False, findings=("POL-27: a finding",))
        shutil.copytree(source, dest)
        return SimpleNamespace(allowed=True, findings=())

    stand_in = SimpleNamespace(export_artefact=export_artefact, _load_settings=lambda: None)
    monkeypatch.setitem(sys.modules, "sentinel.audit.export_gate", stand_in)
    return seen


def make(env: Env, tmp_path: Path, name: str = "sample") -> Path:
    return curate_sample(
        env.path,
        tmp_path / name,
        run_id=env.run_id,
        label="SCRIPTED sample",
        source_data_dir=env.data,
        repo_root=tmp_path,
        settings=settings_for(env.data, env.key),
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
    assert is_curated_sample(sample)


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
    # the staging directory is always removed
    assert not any((env.data / "export-quarantine").glob("sample-*"))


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
    assert len(seen) == 1 and seen[0][f"blobs/{sha[:2]}/{sha}"] == b"model input"
    assert set(seen[0]) == {
        f"traces/runs/{env.run_id}.jsonl", f"blobs/{sha[:2]}/{sha}", "SAMPLE_LABEL.txt",
        MANIFEST_NAME,
    }  # the label and the manifest are shown to the gate too: no file skips it
    assert StorageLayout(sample).blob_path(sha).read_bytes() == b"model input"
    assert check_manifest(sample).ok  # the manifest covers the blob too
    docs[1]["data"] = {"input_blob": "f" * 64}  # a reference that resolves to nothing
    env.path.write_bytes(b"".join(json.dumps(d).encode() + b"\n" for d in docs))
    with pytest.raises(SampleRefused, match="referenced blob"):
        make(env, tmp_path, "other")


def test_no_repository_root_refuses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    install_gate(monkeypatch, True)
    env = Env(tmp_path / "src")
    with pytest.raises(SampleRefused, match="no repository root"):
        curate_sample(env.path, tmp_path / "s", run_id=env.run_id, label="x",
                      source_data_dir=env.data, settings=settings_for(env.data, env.key))


# --- Through the real gate (RT-REC-23): the trace conditions and the destinations hold -------------

needs_gitleaks = pytest.mark.skipif(
    shutil.which("gitleaks") is None, reason="gitleaks binary not installed"
)


class GateEnv:
    """A keyed trace with a fixture repo_id in a throwaway data directory, and a throwaway
    repository root (the export gate's test pattern)."""

    def __init__(self, base: Path, *, scripted: bool = False, repo_id: str = "roombook-s01") -> None:
        from test_export_gate import World

        self.world = World(base)
        self.path, self.run_id, writer = self.world.trace(scripted=scripted, repo_id=repo_id)
        writer.close()
        self.settings = SimpleNamespace(
            data_dir=self.world.data,
            audit_key=SecretStr(self.world.key),
            dashboard_token=None,
            trace=TraceSettings(),
            redaction_values=(),
            github=SimpleNamespace(repo_id=None),
            project_root=self.world.repo,
        )

    def curate(self, dest: str) -> Path:
        sink = make_writer(self.world.data, self.world.key)
        try:
            return curate_sample(
                self.path, self.world.repo / dest, run_id=self.run_id, label="sample",
                source_data_dir=self.world.data, settings=self.settings, events=sink,
            )
        finally:
            sink.close()

    def checked(self) -> list[dict[str, Any]]:
        path = StorageLayout(self.world.data).system_trace_path
        events = [json.loads(x) for x in path.read_text("utf-8").splitlines() if x]
        return [e["data"] for e in events if e["type"] == "export.checked"]


@needs_gitleaks
def test_real_gate_curates_a_live_trace_under_traces_and_a_judge_can_check_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = GateEnv(tmp_path)
    sample = env.curate(f"traces/sample-{env.run_id}")
    assert StorageLayout(sample).run_trace_path(env.run_id).read_bytes() == env.path.read_bytes()
    assert check_manifest(sample).ok and is_curated_sample(sample)
    assert {r["verdict"] for r in env.checked()} == {"ALLOW"}  # every file was recorded
    judge: Any = settings_for(sample, None)
    assert verify_trace(judge, env.run_id, system=False, no_key=True) == 0
    assert "HMAC not checked" in capsys.readouterr().out


@needs_gitleaks
@pytest.mark.parametrize(
    "dest,scripted,repo_id,rule",
    [
        ("docs/samples/x", False, "roombook-s01", "dest:not-allowlisted"),
        ("traces/x", True, "roombook-s01", "trace:scripted"),
        ("traces/scripted/x", False, "roombook-s01", "trace:scripted-folder-needs-a-scripted-trace"),
        ("traces/x", False, "acme-prod", "trace:repo-not-allowlisted"),
    ],
)
def test_real_gate_refusals_reach_the_sample(
    tmp_path: Path, dest: str, scripted: bool, repo_id: str, rule: str
) -> None:
    env = GateEnv(tmp_path, scripted=scripted, repo_id=repo_id)
    with pytest.raises(SampleRefused, match=rule):
        env.curate(dest)
    assert not (env.world.repo / dest).exists()
    assert "DENY" in {r["verdict"] for r in env.checked()}


@needs_gitleaks
def test_real_gate_curates_a_scripted_trace_only_into_traces_scripted(tmp_path: Path) -> None:
    env = GateEnv(tmp_path, scripted=True)
    sample = env.curate(f"traces/scripted/sample-{env.run_id}")
    assert is_curated_sample(sample)


@needs_gitleaks
def test_real_gate_refuses_an_edited_trace(tmp_path: Path) -> None:
    env = GateEnv(tmp_path)
    lines = env.path.read_text("utf-8").split("\n")
    event = json.loads(lines[1])
    event["data"]["note"] = "edited after writing"
    lines[1] = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    env.path.write_text("\n".join(lines), "utf-8")
    with pytest.raises(SampleRefused, match="trace:keyed-verify-failed"):
        env.curate("traces/x")
    assert not (env.world.repo / "traces/x").exists()


def test_the_gate_module_still_has_no_second_entry() -> None:
    assert not hasattr(export_gate, "check_export")
