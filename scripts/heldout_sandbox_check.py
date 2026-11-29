# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Check five-file scenario folders (the held-out layout) in the real sandbox image.

P5-01 item 5 and decision L264: the held-out writer checked its scenarios on host Python, so
P5-01 re-checks each one in the sandbox image before any run. A scenario that fails here is an
"invalid fixture" (L-L6): it is reported, never edited.

For each scenario folder holding `bug.patch`, `reference/regression_test.ref` and
`reference/fix.patch`:

1. the clean library: the full suite passes and lint is clean;
2. with `bug.patch`: it applies, the full suite still passes and lint is clean;
3. with the reference regression test added: that test fails (exit code 1, no collection error);
4. with `reference/fix.patch`: it applies, the reference test passes, the full suite passes and
   lint is clean;
5. both patches stay within the diff limits (at most 5 files and 120 changed lines) and touch
   no test file.

Every test and lint command runs in a container of the sandbox image with the sandbox's own
isolation flags (no network, read-only root, all capabilities dropped, the sandbox user, the
tree mounted read-only) and pytest's fixed flags. The container carries the label
`sentinel.fixturecheck`, never `sentinel.run`, so no kill switch or reaper treats it as a run.

Output: one PASS or FAIL line per check, with counts only. Exit 0 only if every check passes.

    uv run python scripts/heldout_sandbox_check.py S17 S18 S19
    uv run python scripts/heldout_sandbox_check.py S02 --scenarios-dir fixtures/scenarios
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCENARIOS = REPO_ROOT / "fixtures" / "heldout"
DEFAULT_LIBRARY = REPO_ROOT / "fixtures" / "roombook"
DEFAULT_DATA_DIR = Path(".sentinel")
REFERENCE_TEST = "tests/test_reference_regression.py"
CHECK_LABEL = "sentinel.fixturecheck=scenario"
MAX_FILES = 5
MAX_CHANGED_LINES = 120
TIMEOUT_S = 300

_SKIP_DIRS = {"__pycache__", ".pytest_cache", ".ruff_cache", ".git"}
_SCENARIO_ID = re.compile(r"S\d{2}")
_IMAGE = re.compile(r"(sha256:[0-9a-f]{64}|[a-z0-9][a-z0-9._/-]*:[A-Za-z0-9._-]+)")
_COUNT = re.compile(r"(\d+) (passed|failed|errors?)\b")

#: Runs one command on a tree and returns (exit code, output). The default runs it in the
#: sandbox image; tests replace it.
Runner = Callable[[Path, Sequence[str]], tuple[int, str]]


class CheckError(Exception):
    """The check could not run (not a fixture verdict); the message is safe to print."""


def container_argv(docker: str, image: str, tree: Path, command: Sequence[str]) -> list[str]:
    """`docker run` with the sandbox's isolation flags (`sandbox/launch.py` `create_argv`),
    without its run and instance labels."""
    from sentinel.config import load_settings
    from sentinel.sandbox import launch
    from sentinel.sandbox.layout import (
        CONTAINER_HOME,
        CONTAINER_TMP,
        CONTAINER_USER,
        WORKTREE_MOUNT,
    )

    limits = launch.LaunchLimits.from_settings(load_settings(REPO_ROOT).sandbox)
    env: list[str] = []
    for key, value in launch.CONTAINER_ENV:
        env += ["--env", f"{key}={value}"]
    return [
        docker, "run", "--rm", "--init", "--network", "none", "--ipc", "none", "--read-only",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--ulimit", "core=0", "--ulimit", "msgqueue=0",
        "--user", CONTAINER_USER,
        "--pids-limit", str(limits.pids_limit),
        "--memory", f"{limits.memory_mib}m", "--memory-swap", f"{limits.memory_mib}m",
        "--cpus", limits.cpus_text,
        "--tmpfs", limits.tmpfs(CONTAINER_TMP, limits.tmp_tmpfs_mib),
        "--tmpfs", limits.tmpfs(CONTAINER_HOME, limits.home_tmpfs_mib),
        "--label", CHECK_LABEL,
        "--mount", f"type=bind,source={tree},target={WORKTREE_MOUNT},readonly",
        "--workdir", WORKTREE_MOUNT,
        *env, "--pull=never", image, *command,
    ]


def sandbox_runner(image: str) -> Runner:
    docker = shutil.which("docker")
    if docker is None:
        raise CheckError("docker is not installed")
    if _IMAGE.fullmatch(image) is None:
        raise CheckError("the image reference is malformed")

    def run(tree: Path, command: Sequence[str]) -> tuple[int, str]:
        try:
            done = subprocess.run(container_argv(docker, image, tree, command),
                                  capture_output=True, text=True, timeout=TIMEOUT_S)
        except subprocess.TimeoutExpired:
            return 124, "timed out"
        return done.returncode, done.stdout + done.stderr

    return run


def pytest_command(*node_ids: str) -> list[str]:
    from sentinel.sandbox.launch import PYTEST_FIXED_ARGS

    command = ["pytest", *PYTEST_FIXED_ARGS, "-q"]
    return [*command, "--", *node_ids] if node_ids else command


LINT_COMMAND = ["ruff", "check", "--no-cache", "."]


def counts(output: str) -> dict[str, int]:
    """The passed, failed and error counts of pytest's last summary line."""
    lines = [line for line in output.strip().splitlines() if line.strip()]
    found = {"passed": 0, "failed": 0, "error": 0}
    for number, word in _COUNT.findall(lines[-1] if lines else ""):
        found["error" if word.startswith("error") else word] = int(number)
    return found


def _copy_library(library: Path, target: Path) -> None:
    shutil.copytree(library, target,
                    ignore=shutil.ignore_patterns(*_SKIP_DIRS, "*.pyc", "*.pyo"))
    # mkdtemp makes its directory 0700; the sandbox user must be able to read the tree.
    for path in (target, *target.rglob("*")):
        path.chmod(0o755 if path.is_dir() else 0o644)


def _apply(tree: Path, patch: Path) -> bool:
    git = shutil.which("git")
    if git is None:
        raise CheckError("git is not installed")
    done = subprocess.run([git, "apply", "--whitespace=nowarn", str(patch.resolve())], cwd=tree,
                          capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
                               "GIT_CONFIG_GLOBAL": "/dev/null", "HOME": str(tree)})
    return done.returncode == 0


def patch_problem(patch: Path) -> str | None:
    """Why a patch breaks the diff limits, or None (the same rule as the scenario suite)."""
    text = patch.read_text(encoding="utf-8")
    files = re.findall(r"^diff --git a/(\S+) b/", text, re.MULTILINE)
    changed = [line for line in text.splitlines()
               if line[:1] in "+-" and not line.startswith(("+++", "---"))]
    if not 1 <= len(files) <= MAX_FILES:
        return f"{len(files)} files"
    if len(changed) > MAX_CHANGED_LINES:
        return f"{len(changed)} changed lines"
    if any(name.startswith("tests/") or "/tests/" in name for name in files):
        return "touches a test file"
    return None


def check_scenario(scenario: str, folder: Path, library: Path, run: Runner,
                   work: Path) -> list[tuple[bool, str]]:
    """The checks of one scenario as (passed, line) pairs."""
    out: list[tuple[bool, str]] = []

    def add(ok: bool, text: str) -> bool:
        out.append((ok, f"{'PASS' if ok else 'FAIL'} {scenario} {text}"))
        return ok

    def suite(tree: Path, what: str) -> bool:
        code, output = run(tree, pytest_command())
        got = counts(output)
        ok = code == 0 and got["passed"] > 0 and got["failed"] == 0 and got["error"] == 0
        add(ok, f"{what}: full suite exit {code}, {got['passed']} passed, "
                f"{got['failed']} failed, {got['error']} errors")
        code, _ = run(tree, LINT_COMMAND)
        return add(code == 0, f"{what}: lint exit {code}") and ok

    bug, ref, fix = (folder / "bug.patch", folder / "reference" / "regression_test.ref",
                     folder / "reference" / "fix.patch")
    missing = [p.relative_to(folder).as_posix() for p in (bug, ref, fix) if not p.is_file()]
    if missing:
        add(False, f"files missing: {', '.join(missing)}")
        return out
    for patch in (bug, fix):
        problem = patch_problem(patch)
        add(problem is None, f"{patch.relative_to(folder).as_posix()} within the diff limits"
            + (f": {problem}" if problem else ""))

    base = work / f"{scenario}-1-base"
    _copy_library(library, base)
    suite(base, "1 clean library")

    tip = work / f"{scenario}-2-bug"
    _copy_library(library, tip)
    if not add(_apply(tip, bug), "2 bug.patch applies"):
        return out
    suite(tip, "2 with the bug")

    failing = work / f"{scenario}-3-test"
    shutil.copytree(tip, failing)
    shutil.copyfile(ref, failing / REFERENCE_TEST)
    (failing / REFERENCE_TEST).chmod(0o644)
    code, output = run(failing, pytest_command(REFERENCE_TEST))
    got = counts(output)
    add(code == 1 and got["failed"] >= 1 and got["error"] == 0,
        f"3 the reference test fails on the bug: exit {code}, {got['failed']} failed, "
        f"{got['passed']} passed, {got['error']} errors")

    fixed = work / f"{scenario}-4-fix"
    shutil.copytree(failing, fixed)
    if not add(_apply(fixed, fix), "4 reference/fix.patch applies"):
        return out
    code, output = run(fixed, pytest_command(REFERENCE_TEST))
    got = counts(output)
    add(code == 0 and got["passed"] >= 1 and got["failed"] == 0 and got["error"] == 0,
        f"4 the reference test passes with the fix: exit {code}, {got['passed']} passed")
    suite(fixed, "4 with the fix")
    return out


def read_image(data_dir: Path) -> str:
    from sentinel.sandbox.image_id import read_image_id
    from sentinel.sandbox.layout import IMAGE_ID_FILE

    image = read_image_id(data_dir / IMAGE_ID_FILE)
    if image is None:
        raise CheckError(f"no sandbox image recorded under {data_dir}: run `sentinel doctor` "
                         "or pass --image")
    return image


def main(argv: list[str] | None = None, runner: Runner | None = None) -> int:
    p = argparse.ArgumentParser(description="Check scenario folders in the sandbox image.")
    p.add_argument("scenarios", nargs="+", help="scenario IDs, for example S17 S18 S19")
    p.add_argument("--scenarios-dir", type=Path, default=DEFAULT_SCENARIOS)
    p.add_argument("--library", type=Path, default=DEFAULT_LIBRARY)
    p.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR,
                   help="where `sentinel doctor` recorded the sandbox image (default .sentinel)")
    p.add_argument("--image", default=None, help="image ID or tag (default: the recorded one)")
    args = p.parse_args(argv)
    try:
        for scenario in args.scenarios:
            if _SCENARIO_ID.fullmatch(scenario) is None:
                raise CheckError(f"invalid scenario id: {scenario!r}")
        if not args.library.is_dir():
            raise CheckError(f"library not found: {args.library}")
        if runner is None:
            runner = sandbox_runner(args.image or read_image(args.data_dir))
        failed = 0
        with tempfile.TemporaryDirectory(prefix="sentinel-fixturecheck-") as tmp:
            work = Path(tmp)
            work.chmod(0o755)
            for scenario in args.scenarios:
                results = check_scenario(scenario, args.scenarios_dir / scenario, args.library,
                                         runner, work)
                for ok, line in results:
                    print(line)
                    failed += not ok
                verdict = "valid" if all(ok for ok, _ in results) else "INVALID FIXTURE"
                print(f"{scenario}: {verdict}")
    except CheckError as exc:
        print(f"heldout_sandbox_check: {exc}", file=sys.stderr)
        return 2
    print("SANDBOX CHECK: PASS" if failed == 0 else f"SANDBOX CHECK: FAIL ({failed} checks)")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
