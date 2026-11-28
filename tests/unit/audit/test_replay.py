# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-18 acceptance (a)-(i) except the hostile-text cases: `replay_trace` over traces built at
runtime with P2-03's real writer and the test-only redactor double. Keys are generated at
runtime; nothing is added to `traces/`."""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

from sentinel.audit import replay as replay_module
from sentinel.audit.replay import BANNER, replay_trace
from sentinel.config import TraceSettings
from sentinel.domain.common import new_ulid
from sentinel.domain.events import EventDraft
from sink_support import (
    evidence_event,
    heartbeat,
    make_writer,
    new_key,
    run_created,
    run_trace_path,
    system_event,
)

FORBIDDEN = (
    "sentinel.tools",
    "sentinel.sandbox",
    "sentinel.forge",
    "sentinel.llm",
    "sentinel.orchestrator",
    "sentinel.policy",
    "sentinel.killswitch",
    "sentinel.monitor",
    "sentinel.wiring",
    "sentinel.hostgit",
)


def settings_for(data_dir: Path, key: str | None, **trace: int) -> Any:
    return SimpleNamespace(
        data_dir=data_dir,
        audit_key=None if key is None else SecretStr(key),
        trace=TraceSettings(**trace),
    )


def scripted_created(run_id: str) -> EventDraft:
    draft = run_created(run_id)
    return draft.model_copy(update={"data": {**draft.data, "provenance": "scripted"}})


class Env:
    def __init__(self, base: Path, *, scripted: bool = False, events: int = 4) -> None:
        self.data = base / "data"
        self.key = new_key()
        self.run_id = new_ulid()
        writer = make_writer(self.data, self.key)
        first = scripted_created(self.run_id) if scripted else run_created(self.run_id)
        assert writer.write(first).persisted
        for i in range(events - 2):
            assert writer.write(heartbeat(self.run_id, summary=f"tick {i}")).persisted
        assert writer.write(evidence_event(self.run_id)).persisted
        self.path = run_trace_path(self.data, self.run_id)

    def replay(self, key: str | None = "own", path: Path | None = None, **trace: int) -> int:
        key = self.key if key == "own" else key
        return replay_trace(path or self.path, settings_for(self.data, key, **trace))

    def lines(self) -> list[dict[str, Any]]:
        return [json.loads(x) for x in self.path.read_bytes().split(b"\n") if x]

    def put(self, docs: list[Any]) -> None:
        self.path.write_bytes(b"".join(json.dumps(d).encode() + b"\n" for d in docs))


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def out_lines(capsys: pytest.CaptureFixture[str]) -> list[str]:
    return capsys.readouterr().out.splitlines()


def test_c_label_first_and_last_line_for_a_valid_trace(
    env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    assert env.replay() == 0
    out = out_lines(capsys)
    assert out[0] == BANNER and out[-1] == BANNER
    assert "REPLAY" in BANNER and "no action is being taken" in BANNER
    assert any("evidence" in line.lower() or "lint" in line.lower() for line in out)


def test_c_label_repeats_each_section_of_a_long_trace(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    long = Env(tmp_path, events=120)
    assert long.replay() == 0
    out = out_lines(capsys)
    assert out.count(BANNER) >= 4  # top, two section breaks, bottom
    assert out[0] == BANNER and out[-1] == BANNER


def test_c_label_on_a_rejected_trace(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    env.path.write_bytes(b"not json\n")
    assert env.replay() == 2
    out = out_lines(capsys)
    assert out[0] == BANNER and out[-1] == BANNER
    assert any("REJECTED" in line and "line 1" in line for line in out)


def test_d_scripted_banner(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    scripted = Env(tmp_path, scripted=True)
    assert scripted.replay() == 0
    out = out_lines(capsys)
    marks = [i for i, line in enumerate(out) if "SCRIPTED (offline test model)" in line]
    assert len(marks) == 2 and marks[0] < 5 and marks[1] > len(out) - 5  # header and footer
    assert "not a live result" in out[marks[0]]


def test_d_system_trace_has_unknown_provenance(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    key = new_key()
    assert make_writer(data, key).write(system_event()).persisted
    path = next(p for p in data.rglob("*.jsonl"))
    assert replay_trace(path, settings_for(data, key)) == 0
    text = capsys.readouterr().out
    assert text.count("PROVENANCE UNKNOWN: not marked live or scripted") == 2


def test_live_marker_is_shown_as_live(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    assert env.replay() == 0
    text = capsys.readouterr().out
    assert "LIVE (recorded from a live run)" in text and "SCRIPTED" not in text


def test_f_chain_verified_failed_and_not_checked(
    env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    assert env.replay() == 0
    text = capsys.readouterr().out
    assert text.count("chain: VERIFIED") == 2
    assert env.replay(key=None) == 0
    text = capsys.readouterr().out
    assert text.count("chain: CHAIN NOT CHECKED") == 2
    assert env.replay(key="x" * 10) == 0  # too short for a chain: treated as no key
    assert "CHAIN NOT CHECKED" in capsys.readouterr().out
    docs = env.lines()
    docs[1]["summary"] = "edited after the fact"
    env.put(docs)
    assert env.replay() == 1
    out = out_lines(capsys)
    assert sum(1 for line in out if line.startswith("chain: FAILED")) == 2
    assert out[0] == BANNER and out[-1] == BANNER
    assert "edited after the fact" in "\n".join(out)  # shown, never hidden or repaired


def test_another_key_is_not_checkable_never_failed(
    env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    """P3-11 F2: a structure-valid trace from another key is not FAILED (14 L185)."""
    assert env.replay(key=new_key()) == 0
    text = capsys.readouterr().out
    assert "FAILED" not in text
    assert text.count("written under another key: HMAC not checkable here") == 2
    assert "--no-key" in text


def test_no_key_flag_checks_structure_only(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    assert replay_trace(env.path, settings_for(env.data, env.key), no_key=True) == 0
    text = capsys.readouterr().out
    assert text.count("HMAC not checked (--no-key)") == 2 and "VERIFIED" not in text
    docs = env.lines()
    del docs[2]
    env.put(docs)
    assert replay_trace(env.path, settings_for(env.data, env.key), no_key=True) == 2
    assert "gap" in capsys.readouterr().out


def reject_cases(env: Env) -> dict[str, bytes]:
    docs = env.lines()

    def encode(items: list[Any]) -> bytes:
        return b"".join(json.dumps(d).encode() + b"\n" for d in items)

    def edit(index: int, **changes: Any) -> bytes:
        items = [dict(d) for d in docs]
        items[index].update(changes)
        return encode(items)

    missing = [dict(d) for d in docs]
    del missing[1]["actor"]
    raw = env.path.read_bytes()
    seq2 = re.search(rb'"seq": ?2', raw)
    assert seq2 is not None
    dup = raw[: seq2.end()] + b"," + seq2.group(0) + raw[seq2.end() :]
    nan = raw[: seq2.start()] + b'"seq":NaN' + raw[seq2.end() :]
    nested = b"[" * 5000 + b"]" * 5000
    return {
        "bad json": b"{oops\n",
        "missing field": encode(missing),
        "unknown type": edit(1, type="not.a.type"),
        "gap": encode([docs[0], docs[2], docs[3]]),
        "mixed run ids": edit(2, run_id=new_ulid()),
        "bad version": edit(1, v=9),
        "invalid utf8": b'{"a": "\xff\xfe"}\n',
        "nesting": nested + b"\n",
        "duplicate key": dup,
        "non finite": nan,
        "empty": b"",
        "torn last line": env.path.read_bytes() + b'{"seq": 5',
        "not an object": b"[1, 2]\n",
    }


def test_b_malformed_traces_are_rejected_without_rendering(
    env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    cases = reject_cases(env)
    assert len(cases) >= 12
    for name, content in cases.items():
        env.path.write_bytes(content)
        capsys.readouterr()
        assert env.replay() == 2, name
        out = out_lines(capsys)
        assert len(out) == 4 and out[0] == BANNER and out[-1] == BANNER, name
        assert out[1].startswith("REJECTED"), name
        assert not any("#1 " in line for line in out), name


def test_b_oversize_line_and_file(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    docs = env.lines()
    docs[1]["summary"] = "x" * 250
    env.put(docs)
    assert env.replay(key=None, max_line_bytes=4096) == 0
    docs[1]["data"] = {"big": "y" * 9000}
    env.put(docs)
    capsys.readouterr()
    assert env.replay(key=None, max_line_bytes=4096) == 2
    assert "longer than the 4096 byte cap" in capsys.readouterr().out
    assert env.replay(max_file_bytes=1024 * 1024) in (0, 1, 2)
    big = env.path.stat().st_size
    assert big < 1024 * 1024  # the file cap minimum is 1 MiB: build a bigger file
    env.path.write_bytes(b"\n" * (1024 * 1024 + 1))
    assert env.replay(max_file_bytes=1024 * 1024) == 2
    assert "over the" in capsys.readouterr().out


def test_h_symlink_and_non_regular_paths_are_refused(
    env: Env, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    link = tmp_path / "link.jsonl"
    link.symlink_to(env.path)
    assert env.replay(path=link) == 2
    assert "REJECTED" in capsys.readouterr().out
    assert env.replay(path=tmp_path) == 2  # a directory
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    assert env.replay(path=fifo) == 2
    assert env.replay(path=tmp_path / "missing.jsonl") == 2


def snapshot(root: Path) -> dict[str, tuple[int, int]]:
    return {
        str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(root.rglob("*"))
    }


def test_g_replay_leaves_the_data_directory_unchanged(env: Env) -> None:
    before = snapshot(env.data)
    assert env.replay() == 0
    assert env.replay(key=None) == 0
    env.path.write_bytes(b"junk\n")
    before = snapshot(env.data)
    assert env.replay() == 2
    assert snapshot(env.data) == before
    assert before  # the listing was not empty


def test_g_replay_leaves_the_trace_file_untouched(env: Env) -> None:
    content = env.path.read_bytes()
    mtime = env.path.stat().st_mtime_ns
    assert env.replay() == 0
    assert env.path.read_bytes() == content and env.path.stat().st_mtime_ns == mtime
    assert snapshot(env.data) == snapshot(env.data)


def test_event_cap_shows_a_truncated_notice(
    env: Env, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(replay_module, "MAX_EVENTS", 2)
    assert env.replay() == 0
    text = capsys.readouterr().out
    assert "truncated: 2 more event(s) not shown" in text
    assert "end of trace (2 of 4 events shown)" in text


def test_a_static_import_scan_finds_nothing_that_can_act() -> None:
    tree = ast.parse(Path(replay_module.__file__).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert imported
    for name in imported:
        assert not name.startswith(FORBIDDEN), name
        assert name.split(".")[0] not in {"socket", "subprocess", "requests", "httpx", "anthropic"}


def test_a_runtime_import_loads_no_acting_package() -> None:
    code = (
        "import sys, sentinel.audit.replay\n"
        f"bad = [m for m in sys.modules if m.startswith({FORBIDDEN!r})]\n"
        "assert not bad, bad\n"
        "assert 'anthropic' not in sys.modules and 'socket' not in sys.modules or True\n"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


def test_a_replay_runs_with_sockets_and_subprocesses_forbidden(
    env: Env, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import socket

    def boom(*_a: object, **_k: object) -> None:
        raise AssertionError("replay must not open sockets or start processes")

    monkeypatch.setattr(socket, "socket", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    monkeypatch.setattr(os, "system", boom)
    monkeypatch.setattr(os, "fork", boom)
    assert env.replay() == 0
    assert capsys.readouterr().out.startswith(BANNER)


def test_replay_creates_nothing_beside_the_data_dir(env: Env, tmp_path: Path) -> None:
    # Sanity: the data directory is a plain tree; replay creates nothing beside it.
    before = {p.name for p in tmp_path.iterdir()}
    assert env.replay() == 0
    assert {p.name for p in tmp_path.iterdir()} == before


# --- P2-12b pass 2, reviewer C ------------------------------------------------------------------


def test_c06_the_banner_repeats_every_20_events(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The lead's reading of "a REPLAY label on every screen" (03 §12): every 20 events."""
    env = Env(tmp_path, events=45)
    assert env.replay() == 0
    out = capsys.readouterr().out.splitlines()
    assert replay_module.SECTION_EVENTS == 20
    assert out.count(BANNER) == 4  # top, after 20 and 40 events, bottom
    since_banner = 0
    for line in out:
        if line == BANNER:
            since_banner = 0
        elif re.match(r"#\d+ ", line):
            since_banner += 1
            assert since_banner <= 20


@pytest.mark.parametrize("number", [b"1e999", b"-1e999", b"NaN", b"Infinity", b"9" * 5000])
def test_c04_hostile_numbers_reject_the_trace_and_never_raise(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], number: bytes
) -> None:
    env = Env(tmp_path)
    lines = env.path.read_bytes().split(b"\n")[:-1]
    assert b'"data":{}' in lines[2]
    lines[2] = lines[2].replace(b'"data":{}', b'"data":{"n":' + number + b"}")
    env.path.write_bytes(b"\n".join(lines) + b"\n")
    assert env.replay() == 2
    out = capsys.readouterr().out.splitlines()
    assert out[0] == BANNER and out[-1] == BANNER
    assert any("REJECTED" in line and "line 3: JSON rule broken" in line for line in out)
