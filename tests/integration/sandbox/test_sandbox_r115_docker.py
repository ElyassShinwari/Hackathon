# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Review finding R1-15 through the real Docker sandbox: the reviewer's masking test repairs a
broken export header while pytest collects it, so the full suite with the test passed (exit 0).
V3 now leaves the regression test out with the sandbox's own fixed `--ignore=` argument
(`SandboxRunRequest.exclude_paths`, 14 L121), so the broken fix fails V3; V2 still runs the test
alone. Real pytest output in the sandbox image, on a copy of fixtures/roombook."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from sentinel.domain.actions import CodeAction
from sentinel.domain.sandbox import RunKind, SandboxAction, SandboxRunRequest, WorktreeHandle
from sentinel.orchestrator import checks

pytestmark = pytest.mark.docker

REPO_ROOT = Path(__file__).resolve().parents[3]
S01 = REPO_ROOT / "fixtures" / "scenarios" / "S01"
#: The reviewer's proof, as written in P2-12_reviewer1.md (re-check of R1-12, finding R1-15).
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


def _masked_files(tmp_path: Path) -> dict[str, str]:
    """S01's fixed tree with the reviewer's bad fix (a two-column header) and masking test."""
    root = tmp_path / "roombook"
    shutil.copytree(
        REPO_ROOT / "fixtures" / "roombook",
        root,
        ignore=shutil.ignore_patterns("__pycache__", ".git"),
    )
    for patch in (S01 / "bug.patch", S01 / "reference" / "fix.patch"):
        subprocess.run(["git", "apply", str(patch)], cwd=root, check=True, capture_output=True)
    export = root / "roombook" / "export.py"
    good = 'HEADER = ["guest", "room", "check_in", "check_out"]'
    assert export.read_text().count(good) == 1
    export.write_text(export.read_text().replace(good, 'HEADER = ["guest", "room"]'))
    (root / MASKING_PATH).write_text(MASKING_TEST)
    return {str(p.relative_to(root)): p.read_text() for p in root.rglob("*") if p.is_file()}


def _run(rig, handle: WorktreeHandle, action: SandboxAction, kind: RunKind, **fields):  # noqa: ANN001
    request = SandboxRunRequest(
        run_id=handle.run_id, action=action, kind=kind, worktree=handle, **fields
    )
    permit = rig.registry.issue_for(CodeAction(action.value), request)
    result = rig.sandbox.run(request, permit=permit, cancel=rig.cancel)
    assert result.reaped and not result.timed_out and not result.cancelled
    return result


def _summary(result) -> str:  # noqa: ANN001
    return [line for line in checks.run_text(result).splitlines() if line.strip()][-1]


def test_r1_15_the_reviewers_proof_fails_v3_in_the_real_sandbox(docker_rig, tmp_path) -> None:
    handle = docker_rig.worktree(_masked_files(tmp_path))
    # Control: the whole tree in one session, as before the fix; the masking works (exit 0).
    masked = _run(docker_rig, handle, SandboxAction.V3_SUITE, RunKind.FULL_SUITE)
    assert masked.exit_code == 0, _summary(masked)
    assert checks.pytest_pass_problem(masked, expected_tests=None) is None
    # V3 as the orchestrator now asks for it: the sandbox leaves the regression test out.
    v3 = _run(
        docker_rig,
        handle,
        SandboxAction.V3_SUITE,
        RunKind.FULL_SUITE,
        exclude_paths=(MASKING_PATH,),
    )
    assert v3.exit_code == 1, _summary(v3)
    assert "failed" in _summary(v3)
    assert "test_sentinel_s01m" not in checks.run_text(v3)
    assert checks.pytest_pass_problem(v3, expected_tests=None) is not None
    # V2 still runs the regression test alone: exactly one passed test.
    v2 = _run(docker_rig, handle, SandboxAction.V2, RunKind.TARGETED_TESTS, node_ids=(MASKING_ID,))
    assert v2.exit_code == 0, _summary(v2)
    assert checks.pytest_pass_problem(v2, expected_tests=1) is None
    assert docker_rig.session_containers() == []
