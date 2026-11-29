# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Tests for scripts/heldout_reveal_check.py, with synthetic folders in tmp_path only.

The real fixtures/heldout/SHA256SUMS is never read: every test passes --committed explicitly.
"""

from __future__ import annotations

import hashlib
import importlib.util
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "heldout_reveal_check.py"
LIBRARY = ROOT / "fixtures" / "roombook"

_spec = importlib.util.spec_from_file_location("heldout_reveal_check", SCRIPT)
assert _spec is not None and _spec.loader is not None
checker = importlib.util.module_from_spec(_spec)
sys.modules["heldout_reveal_check"] = checker
_spec.loader.exec_module(checker)

SCENARIO_FILES = ("spec.md", "report.txt", "bug.patch", "reference/regression_test.ref",
                  "reference/fix.patch")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _build(tmp_path: Path) -> tuple[Path, Path]:
    """A synthetic hand-over folder and its committed list."""
    hand = tmp_path / "hand"
    base = hand / "base"
    base.mkdir(parents=True)
    shutil.copytree(LIBRARY, base, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", ".ruff_cache",
                                                  "*.pyc"))
    for sid in ("S17", "S18", "S19"):
        for rel in SCENARIO_FILES:
            f = hand / sid / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(f"synthetic {sid} {rel}\n", encoding="utf-8")
    lines = sorted(
        f"{_sha(p)}  {p.relative_to(hand).as_posix()}" for p in hand.rglob("*") if p.is_file()
    )
    committed = tmp_path / "committed" / "SHA256SUMS"
    committed.parent.mkdir()
    committed.write_text("\n".join(lines) + "\n", encoding="utf-8")
    shutil.copyfile(committed, hand / "SHA256SUMS")
    return hand, committed


def _run(hand: Path, committed: Path, capsys, *extra: str) -> tuple[int, str]:
    rc = checker.main([str(hand), "--committed", str(committed), "--library", str(LIBRARY),
                       *extra])
    return rc, capsys.readouterr().out


def test_pass(tmp_path, capsys):
    hand, committed = _build(tmp_path)
    rc, out = _run(hand, committed, capsys)
    assert rc == 0
    assert out.rstrip().endswith("REVEAL CHECK: PASS")
    assert "MISMATCH=0 MISSING=0 EXTRA=0" in out
    assert "OK S17/spec.md" in out


def test_one_byte_changed_is_mismatch(tmp_path, capsys):
    hand, committed = _build(tmp_path)
    target = hand / "S18" / "bug.patch"
    target.write_bytes(target.read_bytes() + b"x")
    rc, out = _run(hand, committed, capsys)
    assert rc == 1
    assert "MISMATCH S18/bug.patch" in out
    assert out.rstrip().endswith("REVEAL CHECK: FAIL")
    assert "synthetic" not in out


def test_missing_file(tmp_path, capsys):
    hand, committed = _build(tmp_path)
    (hand / "S19" / "reference" / "fix.patch").unlink()
    rc, out = _run(hand, committed, capsys)
    assert rc == 1
    assert "MISSING S19/reference/fix.patch" in out


def test_extra_file(tmp_path, capsys):
    hand, committed = _build(tmp_path)
    (hand / "S17" / "notes.txt").write_text("secret contents\n", encoding="utf-8")
    (hand / "base" / "extra.py").write_text("x = 1\n", encoding="utf-8")
    rc, out = _run(hand, committed, capsys)
    assert rc == 1
    assert "EXTRA S17/notes.txt" in out
    assert "EXTRA base/extra.py" in out
    assert "secret contents" not in out


def test_differing_commitment(tmp_path, capsys):
    hand, committed = _build(tmp_path)
    (hand / "SHA256SUMS").write_bytes(committed.read_bytes() + b"\n")
    rc, out = _run(hand, committed, capsys)
    assert rc == 1
    assert "COMMITMENT MISMATCH" in out


def test_malformed_line(tmp_path, capsys):
    hand, committed = _build(tmp_path)
    bad = committed.read_bytes() + b"not a hash line\n"
    committed.write_bytes(bad)
    (hand / "SHA256SUMS").write_bytes(bad)
    rc, out = _run(hand, committed, capsys)
    assert rc == 1
    assert "BAD COMMITTED LIST" in out


@pytest.mark.parametrize("path", ["../escape.txt", "/abs/path.txt", "S17/../x"])
def test_unsafe_path_is_rejected(tmp_path, capsys, path):
    hand, committed = _build(tmp_path)
    bad = committed.read_bytes() + f"{'0' * 64}  {path}\n".encode()
    committed.write_bytes(bad)
    (hand / "SHA256SUMS").write_bytes(bad)
    rc, out = _run(hand, committed, capsys)
    assert rc == 1
    assert "unsafe path" in out


def test_base_must_equal_library(tmp_path, capsys):
    hand, committed = _build(tmp_path)
    # Change the hand-over base file and its listed hash consistently: still not the library.
    rel = "base/" + sorted(p.name for p in LIBRARY.iterdir() if p.is_file())[0]
    target = hand / rel
    target.write_bytes(target.read_bytes() + b"\n#\n")
    text = committed.read_text(encoding="utf-8").splitlines()
    text = [f"{_sha(target)}  {rel}" if ln.endswith(f"  {rel}") else ln for ln in text]
    committed.write_text("\n".join(text) + "\n", encoding="utf-8")
    shutil.copyfile(committed, hand / "SHA256SUMS")
    rc, out = _run(hand, committed, capsys)
    assert rc == 1
    assert f"MISMATCH {rel}" in out


def test_tools_folder_and_sums_ignored(tmp_path, capsys):
    hand, committed = _build(tmp_path)
    (hand / "tools").mkdir()
    (hand / "tools" / "helper.py").write_text("print('hi')\n", encoding="utf-8")
    rc, out = _run(hand, committed, capsys)
    assert rc == 0
    assert "tools" not in out


def _repo_copy(tmp_path: Path) -> tuple[Path, Path]:
    hand, committed = _build(tmp_path)
    repo_heldout = tmp_path / "repo_heldout"
    repo_heldout.mkdir()
    for sid in ("S17", "S18", "S19"):
        shutil.copytree(hand / sid, repo_heldout / sid)
    shutil.copyfile(committed, repo_heldout / "SHA256SUMS")
    return repo_heldout, committed


def _run_repo(repo_heldout: Path, committed: Path, capsys) -> tuple[int, str]:
    rc = checker.main(["--repo-copy", "--committed", str(committed), "--library", str(LIBRARY),
                       "--repo-heldout", str(repo_heldout)])
    return rc, capsys.readouterr().out


def test_repo_copy_pass(tmp_path, capsys):
    repo_heldout, committed = _repo_copy(tmp_path)
    rc, out = _run_repo(repo_heldout, committed, capsys)
    assert rc == 0
    assert out.rstrip().endswith("REVEAL CHECK: PASS")
    assert "OK base/" in out


def test_repo_copy_fail_on_change_and_extra(tmp_path, capsys):
    repo_heldout, committed = _repo_copy(tmp_path)
    (repo_heldout / "S17" / "spec.md").write_text("changed\n", encoding="utf-8")
    (repo_heldout / "S19" / "stray.txt").write_text("stray\n", encoding="utf-8")
    rc, out = _run_repo(repo_heldout, committed, capsys)
    assert rc == 1
    assert "MISMATCH S17/spec.md" in out
    assert "EXTRA S19/stray.txt" in out


def test_repo_copy_fail_on_missing(tmp_path, capsys):
    repo_heldout, committed = _repo_copy(tmp_path)
    (repo_heldout / "S18" / "spec.md").unlink()
    rc, out = _run_repo(repo_heldout, committed, capsys)
    assert rc == 1
    assert "MISSING S18/spec.md" in out


def test_usage_requires_exactly_one_mode(tmp_path):
    with pytest.raises(SystemExit):
        checker.main(["--committed", str(tmp_path / "x")])


def test_symlink_in_place_of_a_listed_file_is_mismatch(tmp_path, capsys):
    """A link with the right target bytes is still refused: only regular files count (lead)."""
    hand, committed = _build(tmp_path)
    target = hand / "S17" / "spec.md"
    stash = tmp_path / "elsewhere.md"
    shutil.move(target, stash)
    target.symlink_to(stash)
    rc, out = _run(hand, committed, capsys)
    assert rc == 1
    assert "MISMATCH S17/spec.md" in out
    assert out.rstrip().endswith("REVEAL CHECK: FAIL")
