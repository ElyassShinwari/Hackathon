# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Tests for scripts/heldout_sandbox_check.py.

The check logic runs on synthetic five-file scenario folders built in tmp_path from a tuned
scenario (S02), with a host runner standing in for the container. One `docker` test runs the
real container path. `fixtures/heldout/` is never read."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "heldout_sandbox_check.py"
LIBRARY = ROOT / "fixtures" / "roombook"
SOURCE = ROOT / "fixtures" / "scenarios" / "S02"

_spec = importlib.util.spec_from_file_location("heldout_sandbox_check", SCRIPT)
assert _spec is not None and _spec.loader is not None
checker = importlib.util.module_from_spec(_spec)
sys.modules["heldout_sandbox_check"] = checker
_spec.loader.exec_module(checker)


def host_runner(tree: Path, command: Sequence[str]) -> tuple[int, str]:
    """The same commands on the host: pytest's container-only flags are replaced."""
    env = {"PATH": os.environ["PATH"], "PYTHONDONTWRITEBYTECODE": "1",
           "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    if command[0] == "pytest":
        nodes = list(command[command.index("--") + 1:]) if "--" in command else []
        argv = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *nodes]
    else:
        assert list(command) == checker.LINT_COMMAND
        argv = [sys.executable, "-m", "ruff", "check", "--no-cache", "."]
    done = subprocess.run(argv, cwd=tree, env=env, capture_output=True, text=True, timeout=120)
    return done.returncode, done.stdout + done.stderr


def _scenario(tmp_path: Path, sid: str = "S90") -> Path:
    """A five-file folder in the held-out layout, made from S02's own files."""
    root = tmp_path / "scenarios"
    folder = root / sid
    (folder / "reference").mkdir(parents=True)
    shutil.copyfile(SOURCE / "bug.patch", folder / "bug.patch")
    shutil.copyfile(SOURCE / "report.html", folder / "report.html")
    (folder / "spec.md").write_text("synthetic\n", encoding="utf-8")
    for name in ("regression_test.ref", "fix.patch"):
        shutil.copyfile(SOURCE / "reference" / name, folder / "reference" / name)
    return root


def _run(root: Path, capsys, *sids: str) -> tuple[int, str]:
    rc = checker.main([*(sids or ("S90",)), "--scenarios-dir", str(root), "--library",
                       str(LIBRARY)], runner=host_runner)
    return rc, capsys.readouterr().out


def test_a_valid_scenario_passes_every_check(tmp_path, capsys):
    rc, out = _run(_scenario(tmp_path), capsys)
    assert rc == 0, out
    assert out.rstrip().endswith("SANDBOX CHECK: PASS")
    assert "S90: valid" in out
    assert "FAIL" not in out
    assert "PASS S90 3 the reference test fails on the bug: exit 1, 1 failed" in out
    assert "PASS S90 4 the reference test passes with the fix: exit 0, 1 passed" in out


def test_a_reference_test_that_passes_on_the_bug_is_an_invalid_fixture(tmp_path, capsys):
    root = _scenario(tmp_path)
    (root / "S90" / "reference" / "regression_test.ref").write_text(
        "def test_nothing():\n    assert True\n", encoding="utf-8")
    rc, out = _run(root, capsys)
    assert rc == 1
    assert "FAIL S90 3 the reference test fails on the bug: exit 0, 0 failed" in out
    assert "S90: INVALID FIXTURE" in out
    assert "SANDBOX CHECK: FAIL" in out


def test_a_fix_that_does_not_apply_is_an_invalid_fixture(tmp_path, capsys):
    root = _scenario(tmp_path)
    fix = root / "S90" / "reference" / "fix.patch"
    # The bug patch applied a second time cannot apply on the bug tree.
    shutil.copyfile(root / "S90" / "bug.patch", fix)
    rc, out = _run(root, capsys)
    assert rc == 1
    assert "FAIL S90 4 reference/fix.patch applies" in out


def test_a_missing_file_is_reported_and_nothing_runs(tmp_path, capsys):
    root = _scenario(tmp_path)
    (root / "S90" / "reference" / "fix.patch").unlink()
    calls: list[Sequence[str]] = []

    def runner(tree: Path, command: Sequence[str]) -> tuple[int, str]:
        calls.append(command)
        return 0, ""

    rc = checker.main(["S90", "--scenarios-dir", str(root), "--library", str(LIBRARY)],
                      runner=runner)
    out = capsys.readouterr().out
    assert rc == 1 and calls == []
    assert "FAIL S90 files missing: reference/fix.patch" in out


def test_the_output_never_holds_test_or_report_text(tmp_path, capsys):
    root = _scenario(tmp_path)
    rc, out = _run(root, capsys)
    assert rc == 0
    ref = (root / "S90" / "reference" / "regression_test.ref").read_text(encoding="utf-8")
    names = [line.split("(")[0].removeprefix("def ") for line in ref.splitlines()
             if line.startswith("def test_")]
    assert names and not any(name in out for name in names)
    assert "synthetic" not in out


@pytest.mark.parametrize("line, expected", [
    ("80 passed in 0.13s", {"passed": 80, "failed": 0, "error": 0}),
    ("1 failed, 80 passed in 0.20s", {"passed": 80, "failed": 1, "error": 0}),
    ("1 failed in 0.03s", {"passed": 0, "failed": 1, "error": 0}),
    ("2 errors in 0.10s", {"passed": 0, "failed": 0, "error": 2}),
    ("1 error in 0.10s", {"passed": 0, "failed": 0, "error": 1}),
    ("no tests ran in 0.01s", {"passed": 0, "failed": 0, "error": 0}),
    ("", {"passed": 0, "failed": 0, "error": 0}),
])
def test_counts_reads_the_last_summary_line(line, expected):
    assert checker.counts("collected 81 items\n....\n" + line) == expected


def test_patch_limits(tmp_path):
    ok = tmp_path / "ok.patch"
    shutil.copyfile(SOURCE / "reference" / "fix.patch", ok)
    assert checker.patch_problem(ok) is None
    big = tmp_path / "big.patch"
    big.write_text("diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n"
                   + "".join(f"+line {i}\n" for i in range(121)), encoding="utf-8")
    assert checker.patch_problem(big) == "121 changed lines"
    many = tmp_path / "many.patch"
    many.write_text("".join(f"diff --git a/f{i}.py b/f{i}.py\n+x\n" for i in range(6)),
                    encoding="utf-8")
    assert checker.patch_problem(many) == "6 files"
    tests = tmp_path / "tests.patch"
    tests.write_text("diff --git a/tests/test_a.py b/tests/test_a.py\n+x\n", encoding="utf-8")
    assert checker.patch_problem(tests) == "touches a test file"


def test_container_argv_keeps_the_isolation_flags_and_its_own_label(tmp_path):
    image = "sha256:" + "a" * 64
    argv = checker.container_argv("/usr/bin/docker", image, tmp_path, ["ruff", "check"])
    assert argv[:3] == ["/usr/bin/docker", "run", "--rm"]
    for flag, value in (("--network", "none"), ("--ipc", "none"), ("--cap-drop", "ALL"),
                        ("--security-opt", "no-new-privileges"), ("--user", "10001:10001"),
                        ("--label", checker.CHECK_LABEL), ("--workdir", "/work")):
        assert argv[argv.index(flag) + 1] == value
    assert "--read-only" in argv and "--pull=never" in argv
    assert f"type=bind,source={tmp_path},target=/work,readonly" in argv
    assert not any(arg.startswith(("sentinel.run", "sentinel.instance")) for arg in argv)
    assert argv[-3:] == [image, "ruff", "check"]


def test_bad_inputs_are_usage_errors(tmp_path, capsys):
    assert checker.main(["../S17", "--library", str(LIBRARY)], runner=host_runner) == 2
    assert checker.main(["S90", "--library", str(tmp_path / "none")], runner=host_runner) == 2
    with pytest.raises(checker.CheckError):
        checker.sandbox_runner("not an image; rm -rf")
    capsys.readouterr()


@pytest.mark.docker
def test_the_real_sandbox_image_runs_the_check(tmp_path, capsys, sandbox_image):
    """The container path: the image's own pytest and ruff, the tree mounted read-only."""
    root = _scenario(tmp_path)
    rc = checker.main(["S90", "--scenarios-dir", str(root), "--library", str(LIBRARY),
                       "--image", sandbox_image])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert out.rstrip().endswith("SANDBOX CHECK: PASS")
