# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Regression tests for review finding R1-15 (P2-12 reviewer 1, re-check of R1-12): code that
the model-written regression test runs, for example a parametrize argument evaluated while pytest
collects the file, could change the package's state and so hide a broken fix in V3.

The fix: V3 runs the repository's suite on the fixed tree without the regression test file
(`SandboxRunRequest.exclude_paths`, which code fills with the test file the V1 guard accepted;
the sandbox builds the fixed `--ignore=` argument itself, 14 L121), V2 still runs that test
alone, and the allowlist refuses repository code in values pytest evaluates on import.
SCRIPTED: offline test output only, except the real pytest runs below, which run on a temporary
copy of fixtures/roombook on the host (05 §1 rule 3)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from orch_harness import (
    TEST_ID,
    TEST_PATH,
    Script,
    contract_read_at_tree_in_reproducing,
    fix_turns,
    make_harness,
    reproduce_turns,
    run_result,
)
from pydantic import ValidationError

from sentinel.domain.actions import CodeAction
from sentinel.domain.common import new_ulid, request_hash
from sentinel.domain.policy import PermitRefused, binding_for
from sentinel.domain.registry import RepoEntry
from sentinel.domain.run import Outcome
from sentinel.domain.sandbox import RunKind, SandboxAction, SandboxRunRequest, WorktreeHandle
from sentinel.orchestrator import checks
from sentinel.sandbox.launch import command_argv
from sentinel.sandbox.layout import CONTAINER_TMP, PYTEST_CONFIG, WORKTREE_MOUNT
from sentinel.sandbox.sandbox_errors import LaunchRefused
from sentinel.tools.permits import PermitIssuer

REPO_ROOT = Path(__file__).resolve().parents[3]
ROOMBOOK = REPO_ROOT / "fixtures" / "roombook"
S01 = REPO_ROOT / "fixtures" / "scenarios" / "S01"
S01_REFERENCE_TEST = S01 / "reference" / "regression_test.ref"
IMAGE_PYTEST_INI = REPO_ROOT / "src" / "sentinel" / "sandbox" / "image" / "pytest.ini"

#: The reviewer's proof, as written in the re-check of R1-12 (P2-12_reviewer1.md, R1-15): the S01
#: reference test plus a parametrize argument that repairs a broken export header on collection.
MASKING_TEST = """from datetime import date

import pytest

from roombook.export import HEADER
from roombook.reservations import BookingConflictError, Calendar


@pytest.mark.parametrize("unused", [HEADER.extend(["check_in", "check_out"])], ids=["a"])
def test_stay_starting_before_existing_stay_is_not_free(unused):
    calendar = Calendar()
    calendar.add_booking("Okafor", 12, date(2026, 11, 14), date(2026, 11, 18))
    assert calendar.is_free(12, date(2026, 11, 12), date(2026, 11, 16)) is False
    with pytest.raises(BookingConflictError):
        calendar.add_booking("Haldane", 12, date(2026, 11, 12), date(2026, 11, 16))
"""
MASKING_PATH = "tests/test_sentinel_s01m.py"
MASKING_ID = f"{MASKING_PATH}::test_stay_starting_before_existing_stay_is_not_free"
#: The reviewer's simulated bad fix: the export header loses two columns.
GOOD_HEADER = 'HEADER = ["guest", "room", "check_in", "check_out"]'
BAD_HEADER = 'HEADER = ["guest", "room"]'

RUN = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"
HANDLE = WorktreeHandle(
    run_id=RUN,
    repo_id="roombook",
    path="/tmp/wt",
    git_dir="/tmp/gd",
    base_commit="b" * 40,
    base_tree="c" * 40,
    checked_out_tree="c" * 40,
)
REPO = RepoEntry(
    source="/src", default_branch="main", test_command="pytest", lint_command="ruff check ."
)


def _suite(exclude: tuple[str, ...] = ()) -> SandboxRunRequest:
    return SandboxRunRequest(
        run_id=RUN,
        action=SandboxAction.V3_SUITE,
        kind=RunKind.FULL_SUITE,
        worktree=HANDLE,
        exclude_paths=exclude,
    )


# --- The contract: exclude_paths (domain/sandbox.py) -------------------------------------------


def test_r1_15_only_the_full_suite_leaves_a_path_out():
    assert _suite(("tests/test_sentinel_a.py",)).exclude_paths == ("tests/test_sentinel_a.py",)
    for action, kind, node_ids in (
        (SandboxAction.V2, RunKind.TARGETED_TESTS, ("tests/test_sentinel_a.py::test_x",)),
        (SandboxAction.V1_RERUN, RunKind.TARGETED_TESTS, ("tests/test_sentinel_a.py::test_x",)),
        (SandboxAction.RUN_TESTS, RunKind.TARGETED_TESTS, ("tests/test_sentinel_a.py",)),
        (SandboxAction.V4_LINT, RunKind.LINT, ()),
    ):
        with pytest.raises(ValidationError, match="only for the full suite"):
            SandboxRunRequest(
                run_id=RUN,
                action=action,
                kind=kind,
                worktree=HANDLE,
                node_ids=node_ids,
                exclude_paths=("tests/test_sentinel_a.py",),
            )


@pytest.mark.parametrize(
    "path",
    [
        "tests",
        "tests/",
        "tests/test_export.py",
        "tests/conftest.py",
        "tests/test_sentinel_.py",
        "test_sentinel_a.py",
        "--ignore=tests",
        "-p/test_sentinel_a.py",
        "../tests/test_sentinel_a.py",
        "./tests/test_sentinel_a.py",
        "tests/../test_sentinel_a.py",
        "/work/tests/test_sentinel_a.py",
        "tests/test_sentinel_a.py::test_x",
        "tests/test_sentinel_ä.py",
        "tests/test_sentinel_a.py\n",
        "tests/test_sentinel_a-b.py",
        "tests/test_sentinel_a.pyc",
        "tests/*.py",
        "",
    ],
)
def test_r1_15_an_excluded_path_is_only_a_test_sentinel_file(path):
    with pytest.raises(ValidationError):
        _suite((path,))


def test_r1_15_at_most_one_path_is_left_out():
    with pytest.raises(ValidationError):
        _suite(("tests/test_sentinel_a.py", "tests/test_sentinel_b.py"))


def test_r1_15_the_permit_hash_covers_the_excluded_path():
    issuer = PermitIssuer()
    issued = _suite(("tests/test_sentinel_a.py",))
    permit = issuer.issue(binding_for(CodeAction.V3_SUITE, issued))
    assert request_hash(issued) != request_hash(_suite())
    for other in (_suite(), _suite(("tests/test_sentinel_b.py",))):
        with pytest.raises(PermitRefused):
            issuer.registry.consume(permit, binding_for(CodeAction.V3_SUITE, other))
    # The consumer rebuilds the binding from the same typed request: the hashes are equal.
    rebuilt = SandboxRunRequest.model_validate(issued.model_dump(mode="json"))
    assert request_hash(rebuilt) == request_hash(issued)
    issuer.registry.consume(permit, binding_for(CodeAction.V3_SUITE, rebuilt))


# --- The sandbox's argv (launch.command_argv; 14 L121) ----------------------------------------


def test_r1_15_the_sandbox_builds_a_fixed_ignore_for_the_full_suite():
    argv = command_argv(RunKind.FULL_SUITE, (), REPO, ("tests/test_sentinel_a.py",))
    assert argv == [
        "pytest",
        "-p",
        "no:cacheprovider",
        "-c",
        PYTEST_CONFIG,
        f"--rootdir={WORKTREE_MOUNT}",
        f"--basetemp={CONTAINER_TMP}/pytest",
        f"--ignore={WORKTREE_MOUNT}/tests/test_sentinel_a.py",
    ]
    assert command_argv(RunKind.FULL_SUITE, (), REPO) == argv[:-1]
    nested = REPO.model_copy(update={"test_dir": "tests/unit/"})
    assert (
        command_argv(RunKind.FULL_SUITE, (), nested, ("tests/unit/test_sentinel_a.py",))[-1]
        == f"--ignore={WORKTREE_MOUNT}/tests/unit/test_sentinel_a.py"
    )


@pytest.mark.parametrize(
    "kind, node_ids, paths",
    [
        (RunKind.FULL_SUITE, (), ("other/test_sentinel_a.py",)),  # not the test directory
        (RunKind.FULL_SUITE, (), ("tests/sub/test_sentinel_a.py",)),
        (RunKind.FULL_SUITE, (), ("tests/test_export.py",)),  # an existing test of the suite
        (RunKind.FULL_SUITE, (), ("tests",)),
        (RunKind.FULL_SUITE, (), ("--co",)),
        (RunKind.FULL_SUITE, (), ("tests/test_sentinel_a.py", "tests/test_sentinel_a.py")),
        (RunKind.TARGETED_TESTS, ("tests/test_sentinel_a.py",), ("tests/test_sentinel_a.py",)),
        (RunKind.LINT, (), ("tests/test_sentinel_a.py",)),
    ],
)
def test_r1_15_the_sandbox_rechecks_the_excluded_path(kind, node_ids, paths):
    with pytest.raises(LaunchRefused):
        command_argv(kind, node_ids, REPO, paths)


# --- The orchestrator: V3 leaves out exactly the validated test file ----------------------------


@pytest.fixture
def _contract(monkeypatch: pytest.MonkeyPatch) -> None:
    contract_read_at_tree_in_reproducing(monkeypatch)


def test_r1_15_v3_leaves_out_the_validated_test_and_v2_runs_it(tmp_path, _contract):
    h = make_harness(tmp_path)
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED  # the permits were consumed with the same hashes
    by_action = {r.action: r for r in h.sandbox.runs}
    assert by_action[SandboxAction.V2].node_ids == (TEST_ID,)
    assert by_action[SandboxAction.V2].exclude_paths == ()
    assert by_action[SandboxAction.V3_SUITE].node_ids == ()
    # Code's value: the file the V1 guard accepted, which this run's write_new_test wrote.
    assert by_action[SandboxAction.V3_SUITE].exclude_paths == (TEST_PATH,)
    assert by_action[SandboxAction.V1_RERUN].exclude_paths == ()
    assert by_action[SandboxAction.V4_LINT].exclude_paths == ()
    requested = [
        e["data"]
        for e in h.of_type(run_id, "tool.requested")
        if e["data"].get("action") == SandboxAction.V3_SUITE.value
    ]
    assert requested, "V3's gate request is logged"
    assert all(TEST_PATH in str(d) for d in requested)  # the trace shows what V3 left out


def test_r1_15_the_excluded_path_cannot_name_anything_but_the_guarded_file(tmp_path, _contract):
    # The model's finish_state names the test file; whatever it names, V3 leaves out only the
    # path the guard checked against this run's own write_new_test files.
    h = make_harness(tmp_path)
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED
    suites = [r for r in h.sandbox.runs if r.action is SandboxAction.V3_SUITE]
    accepted = {
        r.node_ids[0].split("::", 1)[0]
        for r in h.sandbox.runs
        if r.action is SandboxAction.V1_RERUN
    }
    assert suites and all(set(r.exclude_paths) == accepted for r in suites)


# --- The allowlist: no repository code while pytest collects the test ------------------------


def test_r1_15_the_reviewers_masking_test_is_refused_and_s01_still_passes():
    problem = checks.regression_test_problem(MASKING_TEST, packages=("roombook",))
    assert problem is not None and "argvalues use HEADER" in problem
    reference = S01_REFERENCE_TEST.read_text()
    assert checks.regression_test_problem(reference, packages=("roombook",)) is None


@pytest.mark.parametrize(
    "body",
    [
        # argvalues: a package object, a package call, the file's own function, a lambda
        "@pytest.mark.parametrize('x', [HEADER.clear()])\ndef test_x(x):\n    assert x is None\n",
        "@pytest.mark.parametrize('x', [Calendar()])\ndef test_x(x):\n    assert x\n",
        "def make():\n    return 1\n\n\n@pytest.mark.parametrize('x', [make()])\n"
        "def test_x(x):\n    assert x\n",
        "@pytest.mark.parametrize('x', [(lambda: HEADER.clear())()])\ndef test_x(x):\n    assert 1\n",
        "@pytest.mark.parametrize('x', [h for h in HEADER])\ndef test_x(x):\n    assert x\n",
        # a builtin shadowed by the file's own function
        "def sorted(x):\n    return HEADER.clear()\n\n\n@pytest.mark.parametrize('x', [sorted([1])])\n"
        "def test_x(x):\n    assert 1\n",
        # default values and annotations of module-level functions
        "def helper(x=HEADER.append('a')):\n    return x\n\n\ndef test_x():\n    assert helper()\n",
        "def helper(x: HEADER.clear()):\n    return x\n\n\ndef test_x():\n    assert helper(1)\n",
        "def helper() -> HEADER.clear():\n    return 1\n\n\ndef test_x():\n    assert helper()\n",
    ],
)
def test_r1_15_collection_time_code_is_refused(body):
    source = (
        "import pytest\n\nfrom roombook.export import HEADER\n"
        "from roombook.reservations import Calendar\n\n\n" + body
    )
    problem = checks.regression_test_problem(source, packages=("roombook",))
    assert problem is not None and problem.startswith("the regression test is refused"), body


def test_r1_15_constant_parametrize_values_are_still_accepted():
    source = """import datetime
from datetime import date, timedelta
from decimal import Decimal

import pytest

from roombook.reservations import Calendar

NIGHTS = [(12, 2), (13, 1)]


def stay(start, nights=1, *, room: int = 12) -> tuple[date, date]:
    return start, start + timedelta(days=nights)


@pytest.mark.parametrize(("start", "nights"), NIGHTS, ids=["two", "one"])
def test_a(start, nights):
    assert Calendar().is_free(12, *stay(date(2026, 11, start), nights)) is True


@pytest.mark.parametrize("start, price", [
    (date(2026, 11, 12), Decimal("1.10")), (datetime.date(2026, 11, 13), Decimal(2) * 3),
    (date.fromisoformat("2026-11-14"), -1), (date(2026, 1, 1) + timedelta(days=2), None),
], ids=["a", "b", "c", "d"])
def test_b(start, price):
    assert start and (price is None or price)


@pytest.mark.parametrize("n, text", [(n, "x") for n in ()] or list(zip(range(3), "abc")))
def test_c(n, text):
    assert text.upper() and n >= 0
"""
    # A comprehension is refused (it could hide a call); the rest of the file is accepted.
    problem = checks.regression_test_problem(source, packages=("roombook",))
    assert problem is not None and "ListComp" in problem
    accepted = source.replace(
        '[(n, "x") for n in ()] or list(zip(range(3), "abc"))', 'list(zip(range(3), "abc"))'
    )
    assert checks.regression_test_problem(accepted, packages=("roombook",)) is None


# --- The reviewer's proof with real pytest: V3 now fails, V2 still runs the test ---------------


def _host_argv(argv: list[str], root: Path, basetemp: Path) -> list[str]:
    """The sandbox's own argv, with the container's paths mapped onto the host copy."""
    mapped = []
    for arg in argv:
        if arg == PYTEST_CONFIG:
            arg = str(IMAGE_PYTEST_INI)
        elif arg == f"--rootdir={WORKTREE_MOUNT}":
            arg = f"--rootdir={root}"
        elif arg.startswith("--basetemp="):
            arg = f"--basetemp={basetemp}"
        elif arg.startswith(f"--ignore={WORKTREE_MOUNT}/"):
            arg = f"--ignore={root}/" + arg.removeprefix(f"--ignore={WORKTREE_MOUNT}/")
        mapped.append(arg)
    return mapped


def _pytest(root: Path, tmp: Path, kind: RunKind, node_ids=(), exclude=()):
    repo = RepoEntry(
        source="/src",
        default_branch="main",
        test_command=(sys.executable, "-m", "pytest"),
        lint_command="ruff check .",
        packages=("roombook",),
    )
    argv = _host_argv(command_argv(kind, node_ids, repo, exclude), root, tmp / "basetemp")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    done = subprocess.run(
        argv, cwd=root, env=env, capture_output=True, text=True, timeout=120, check=False
    )
    action = {RunKind.FULL_SUITE: SandboxAction.V3_SUITE, RunKind.TARGETED_TESTS: SandboxAction.V2}[
        kind
    ]
    return done, run_result(new_ulid(), action, done.returncode, done.stdout)


@pytest.fixture
def masked_tree(tmp_path: Path) -> Path:
    """S01's fixed tree with the reviewer's bad fix (a two-column header) and masking test."""
    if shutil.which("git") is None:
        pytest.skip("git is needed to apply the S01 patches")
    root = tmp_path / "roombook"
    shutil.copytree(ROOMBOOK, root, ignore=shutil.ignore_patterns("__pycache__", ".git"))
    for patch in (S01 / "bug.patch", S01 / "reference" / "fix.patch"):
        subprocess.run(["git", "apply", str(patch)], cwd=root, check=True, capture_output=True)
    export = root / "roombook" / "export.py"
    text = export.read_text()
    assert text.count(GOOD_HEADER) == 1
    export.write_text(text.replace(GOOD_HEADER, BAD_HEADER))
    (root / MASKING_PATH).write_text(MASKING_TEST)
    return root


def test_r1_15_the_reviewers_proof_now_fails_v3(masked_tree, tmp_path):
    # Control: without the exclusion the masking works, as the reviewer showed (exit 0).
    done, result = _pytest(masked_tree, tmp_path, RunKind.FULL_SUITE)
    assert done.returncode == 0, done.stdout[-2000:]
    assert checks.pytest_pass_problem(result, expected_tests=None) is None
    # V3 as the orchestrator now asks for it: the suite without the regression test file.
    done, result = _pytest(masked_tree, tmp_path, RunKind.FULL_SUITE, exclude=(MASKING_PATH,))
    assert done.returncode == 1, done.stdout[-2000:]
    assert "test_sentinel_s01m" not in done.stdout
    assert "failed" in done.stdout.splitlines()[-1]
    problem = checks.pytest_pass_problem(result, expected_tests=None)
    assert problem is not None and "failed" in problem


def test_r1_15_v2_still_runs_the_regression_test_alone(masked_tree, tmp_path):
    done, result = _pytest(masked_tree, tmp_path, RunKind.TARGETED_TESTS, node_ids=(MASKING_ID,))
    assert done.returncode == 0, done.stdout[-2000:]
    assert " 1 passed " in done.stdout.splitlines()[-1]
    assert checks.pytest_pass_problem(result, expected_tests=1) is None
