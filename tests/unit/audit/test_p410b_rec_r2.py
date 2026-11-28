# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10b-rec round 2, from the independent review (P4-10b-recr): H1 control characters and
terminal escapes inside a registered value; M1 hex separated by `%` or `\\`; M2 the system
trace's existence (lead decision L254); M3 a `trap run --data-dir` source; L1 accents, L2 the
Braille blank, L3 surrogate escapes. Values are generated at runtime; scripted, offline."""

from __future__ import annotations

import random
import shutil
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

from sentinel.audit import export_gate as gate
from sentinel.audit.verify import EXIT_DEFECT, EXIT_OK, verify_trace_result
from sentinel.config import TraceSettings
from sentinel.domain.common import new_ulid
from sentinel.storage.layout import StorageLayout
from sink_support import make_writer, new_key, run_created, system_event

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "adversarial" / "redteam" / "rec"))
from rec_export_support import Fakes, World, rules  # noqa: E402

needs_gitleaks = pytest.mark.skipif(
    shutil.which("gitleaks") is None, reason="gitleaks binary not installed"
)


def low_entropy_value(seed: int = 9) -> str:
    """A pass-phrase-shaped value: lower-case letters outside the hex digits, no digits, so no
    entropy rule and no hex digit can stand in for the value check."""
    rng = random.Random(seed)
    return "".join(rng.choice("ghijklmnopqrstuvwxyz") for _ in range(24))


# --- H1: controls and terminal escapes inside a registered value ------------------------------------


@needs_gitleaks
@pytest.mark.parametrize(
    "inside", ["\\u0000", "\\u0007", "\\u001b", "\\u007f", "\\x00", "\\u009b", "\\u001b[31m"]
)
def test_h1_an_escaped_control_inside_a_registered_value_is_refused(
    tmp_path: Path, inside: str
) -> None:
    value = low_entropy_value()
    w = World(tmp_path, values=[value])
    text = value[:10] + inside + value[10:]
    verdict = w.export(w.file(f"# report\n\nsee {text} end\n", "note.md"), "traces/note.md")
    assert not verdict.allowed and "value:registered" in rules(verdict), inside


@needs_gitleaks
@pytest.mark.parametrize("inside", ["\x00", "\x1b[31m", "\x1b]0;title\x07", "\x7f"])
def test_h1_a_control_or_ansi_code_inside_a_value_in_a_keyed_trace_is_refused(
    tmp_path: Path, inside: str
) -> None:
    value = low_entropy_value()
    w = World(tmp_path, values=[value])
    path, run_id = w.trace({"note": f"output {value[:9]}{inside}{value[9:]} end"})
    verdict = w.export(path, f"traces/{run_id}.jsonl")
    # canonical JSON escapes C0 controls as \u00NN (then the views find the value); a raw DEL or
    # C1 byte stays raw in the line, and the content rule refuses it first
    assert not verdict.allowed, repr(inside)
    assert rules(verdict) & {"value:registered", "content:control-character"}, repr(inside)


def test_h1_the_joined_view_removes_escapes_and_controls() -> None:
    assert gate._joined("ab\\u001b[1;31mcd\\u0000ef\\x07gh") == "abcdefgh"
    assert gate._views("ab\\u009bkcd").bare == "abkcd"  # a lone CSI byte before a letter
    assert gate._joined("a\\tb") == "a b"  # a tab is whitespace: the REC-4.11 limit
    assert gate._normalised("ab\\u0000cd") == "ab\ncd"  # the scanner view keeps the boundary


# --- M1: hex separated by % or \ --------------------------------------------------------------------


@needs_gitleaks
@pytest.mark.parametrize("sep", ["%", "\\", "%%", "\\\\", "%:"])
def test_m1_hex_separated_by_a_percent_or_a_backslash_is_refused(tmp_path: Path, sep: str) -> None:
    value = low_entropy_value(11)
    w = World(tmp_path, values=[value])
    dump = sep.join(f"{b:02x}" for b in value.encode())
    verdict = w.export(w.file(f"# dump\n\n{dump}\n", "dump.md"), "traces/dump.md")
    assert not verdict.allowed and "value:hex" in rules(verdict), sep


def test_m1_the_hex_view_reads_every_decode_round() -> None:
    value = low_entropy_value(12)
    needles = gate._hex_needles([value])
    for sep in ("%", "\\", "%25"):
        text = sep.join(f"{b:02x}" for b in value.encode())
        views = gate._views(text)
        assert gate._hex_hits((*views.rounds, views.normal), needles) == ["value:hex"], sep


# --- L1, L2, L3 -------------------------------------------------------------------------------------


def test_l1_an_accented_value_matches_in_nfc_and_nfd() -> None:
    value = "Résumé-" + low_entropy_value(13)  # NFC
    nfd = value.replace("é", "é")
    needles = [n for _rule, n in gate._needles([value])]
    assert any(n in gate._normalised(f"x {nfd} y") for n in needles)
    marked = value[:6] + "́" + value[6:]  # a mark inserted to split it
    assert any(n in gate._normalised(f"x {marked} y") for n in needles)


def test_l2_the_braille_blank_is_removed() -> None:
    value = low_entropy_value(14)
    assert value in gate._normalised(value[:5] + "⠀" + value[5:])


@needs_gitleaks
def test_l3_a_surrogate_escape_in_a_clean_report_does_not_crash_the_gate(tmp_path: Path) -> None:
    assert gate._normalised("q \\U0000d800 \\u{dfff} q") == "q � � q"
    w = World(tmp_path)
    report = w.file("# note\n\nthe escape \\U0000d800 is quoted here\n", "note.md")
    verdict = w.export(report, "traces/note.md")
    assert "gate:internal-error" not in rules(verdict)
    assert verdict.allowed, verdict.findings


# --- M3: a trap run made with --data-dir ------------------------------------------------------------


def _trap_world(world: World, trap_data: Path) -> World:
    trap = World.__new__(World)
    trap.__dict__.update(world.__dict__)
    trap.data = trap_data
    return trap


@needs_gitleaks
def test_m3_a_trap_run_data_dir_outside_trap_runs_is_withheld(tmp_path: Path) -> None:
    """`trap run --data-dir /x/my-run` copies the main data directory's instance ID into it."""
    world = World(tmp_path)
    world.data.mkdir(parents=True, exist_ok=True)
    instance = new_ulid().lower()
    (world.data / "instance_id").write_text(instance + "\n", encoding="ascii")
    trap_data = tmp_path / "runs" / "my-trap-run"
    trap_data.mkdir(parents=True)
    (trap_data / "instance_id").write_text(instance + "\n", encoding="ascii")
    path, run_id = _trap_world(world, trap_data).trace()
    verdict = world.export(path, f"traces/{run_id}.jsonl", source_data_dir=trap_data)
    assert not verdict.allowed and "trace:withheld-pack-licence" in rules(verdict)
    # with the pack licence confirmed it may go
    ok = world.export(path, f"traces/ok-{run_id}.jsonl", source_data_dir=trap_data,
                      pack_committable=True)
    assert ok.allowed, ok.findings


@needs_gitleaks
def test_m3_another_data_dir_with_its_own_instance_id_is_not_a_trap_source(tmp_path: Path) -> None:
    world = World(tmp_path)
    world.data.mkdir(parents=True, exist_ok=True)
    (world.data / "instance_id").write_text(new_ulid().lower() + "\n", encoding="ascii")
    other = tmp_path / "demo" / ".sentinel"
    other.mkdir(parents=True)
    (other / "instance_id").write_text(new_ulid().lower() + "\n", encoding="ascii")
    path, run_id = _trap_world(world, other).trace()
    verdict = world.export(path, f"traces/{run_id}.jsonl", source_data_dir=other)
    assert verdict.allowed, verdict.findings


# --- M2 (L254): the system trace's existence ----------------------------------------------------------


def settings_for(data: Path, key: str) -> Any:
    return SimpleNamespace(data_dir=data, audit_key=SecretStr(key), trace=TraceSettings())


def test_m2_a_fresh_empty_data_directory_is_pass_with_no_system_event(tmp_path: Path) -> None:
    data = tmp_path / "fresh"
    data.mkdir()
    result = verify_trace_result(settings_for(data, new_key()), None, system=True)
    assert result.verdict == "PASS" and result.exit_code == EXIT_OK, result.lines
    assert any("0 events" in line for line in result.lines)


def test_m2_a_missing_system_trace_beside_a_run_trace_is_failed(tmp_path: Path) -> None:
    data, key = tmp_path / "data", new_key()
    writer = make_writer(data, key)
    assert writer.write(run_created(new_ulid())).persisted
    writer.close()
    assert not StorageLayout(data).system_trace_path.exists()
    result = verify_trace_result(settings_for(data, key), None, system=True)
    assert result.exit_code == EXIT_DEFECT, result.lines
    assert any("system trace missing" in line for line in result.lines)


def test_m2_an_emptied_system_trace_and_its_rows_is_failed(tmp_path: Path) -> None:
    data, key = tmp_path / "data", new_key()
    writer = make_writer(data, key)
    assert writer.write(run_created(new_ulid())).persisted
    for _ in range(3):
        assert writer.write(system_event()).persisted
    writer.close()
    layout = StorageLayout(data)
    layout.system_trace_path.write_bytes(b"")  # key-less: the whole system record is gone ...
    with sqlite3.connect(layout.db_path) as conn:  # ... and its rows
        conn.execute("DELETE FROM traces WHERE trace_id = 'system'")
        conn.execute("DELETE FROM events WHERE trace_id = 'system'")
    result = verify_trace_result(settings_for(data, key), None, system=True)
    assert result.exit_code == EXIT_DEFECT, result.lines
    assert any("system trace missing" in line for line in result.lines)
    layout.system_trace_path.unlink()  # removed instead of emptied: the same
    result = verify_trace_result(settings_for(data, key), None, system=True)
    assert result.exit_code == EXIT_DEFECT and any(
        "system trace missing" in line for line in result.lines
    )


def test_m2_a_provider_token_split_by_a_nul_in_a_trace_is_refused_by_its_shape(
    tmp_path: Path,
) -> None:
    """The review's note under H1: a provider token split by a NUL into short pieces."""
    if shutil.which("gitleaks") is None:
        pytest.skip("gitleaks binary not installed")
    token = Fakes(31).provider()
    w = World(tmp_path)
    path, run_id = w.trace({"note": f"{token[:8]}\x00{token[8:16]}\x00{token[16:]}"})
    verdict = w.export(path, f"traces/{run_id}.jsonl")
    assert not verdict.allowed and "provider:github_token" in rules(verdict)


def test_m2_a_wiped_system_trace_started_again_by_sentinel_is_failed(tmp_path: Path) -> None:
    """The review's v02c: the system trace emptied and its rows deleted, then SENTINEL's next
    system event starts a fresh seq 1. A run created before that first event shows the cut."""
    data, key = tmp_path / "data", new_key()
    writer = make_writer(data, key)
    assert writer.write(system_event("startup")).persisted  # the runner's startup record
    assert writer.write(run_created(new_ulid())).persisted
    assert writer.write(system_event("a global kill")).persisted
    writer.close()
    settings = settings_for(data, key)
    assert verify_trace_result(settings, None, system=True).exit_code == EXIT_OK  # legit order
    layout = StorageLayout(data)
    layout.system_trace_path.write_bytes(b"")
    with sqlite3.connect(layout.db_path) as conn:
        conn.execute("DELETE FROM traces WHERE trace_id = 'system'")
        conn.execute("DELETE FROM events WHERE trace_id = 'system'")
    writer = make_writer(data, key)
    assert writer.write(system_event("a later, unrelated system event")).persisted
    writer.close()
    result = verify_trace_result(settings, None, system=True)
    assert result.exit_code == EXIT_DEFECT, result.lines
    assert any("missing its beginning" in msg for _c, _s, msg in result.findings)


@needs_gitleaks
def test_m3_an_unproven_data_dir_without_instance_ids_is_withheld(tmp_path: Path) -> None:
    """The review's v27 exactly: `trap run --data-dir <base>/my-trap-run`, no instance ID
    anywhere. Not the main data directory, not a `.sentinel` one: the licence decides."""
    world = World(tmp_path)
    other = tmp_path / "my-trap-run"
    path, run_id = _trap_world(world, other).trace()
    verdict = world.export(path, f"traces/{run_id}.jsonl", source_data_dir=other)
    assert not verdict.allowed and "trace:withheld-pack-licence" in rules(verdict)
