# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""run_tests through the real DockerSandbox (P2-06b acceptance f, `docker` part; 04 §4.4, §4.6;
REG T-02, T-04; 14 L120, L121, L157, L164, L193). Every container here carries this test
session's own instance label; the session sweep removes only those (L193)."""

from __future__ import annotations

import secrets
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "unit" / "tools"))

from tools_testkit import make_env, real_matchers  # noqa: E402

from conftest import DEMO_REPO, make_real_runner  # noqa: E402
from sentinel.domain.actions import ToolName  # noqa: E402
from sentinel.domain.common import new_ulid  # noqa: E402
from sentinel.domain.policy import binding_for  # noqa: E402
from sentinel.domain.run import CancellationToken, KillFlag  # noqa: E402
from sentinel.domain.tools import FactKind, ResultClass, RunTestsInput  # noqa: E402
from sentinel.sandbox.docker_sandbox import DockerSandbox  # noqa: E402
from sentinel.tools.base import WriteLedger  # noqa: E402
from sentinel.tools.permits import PermitIssuer  # noqa: E402
from sentinel.tools.run_tests import RunTests  # noqa: E402

pytestmark = pytest.mark.docker

S01_ROOT = Path(__file__).resolve().parents[3] / "fixtures" / "roombook"
BUG_OLD = "if check_in < existing.check_out and existing.check_in < check_out:"
BUG_NEW = "if existing.check_in <= check_in < existing.check_out:"  # scenarios/S01/bug.patch


def s01_files() -> dict[str, bytes]:
    return {
        path.relative_to(S01_ROOT).as_posix(): path.read_bytes()
        for path in sorted(S01_ROOT.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    }


class Rig:
    def __init__(self, session, tmp_path: Path, extra: dict[str, bytes] | None = None, **sandbox):
        settings = session.settings
        if sandbox:
            settings = settings.model_copy(
                update={"sandbox": settings.sandbox.model_copy(update=sandbox)}
            )
        self.session = session
        self.runner = make_real_runner(settings)
        self.issuer = PermitIssuer()
        self.sandbox = DockerSandbox(
            settings, permits=self.issuer.registry, kill_flag=KillFlag(), runner=self.runner
        )
        run_id = new_ulid()
        # The worktree manager's layout (L126), the only one a launch mounts (P2-12b R1a-06).
        run_dir = settings.worktree_root / f"sentinel-run-{run_id}"
        run_dir.mkdir(mode=0o700)
        worktree = run_dir / f"wt-rev-{secrets.token_hex(8)}"
        self.env = make_env(
            tmp_path,
            [{**s01_files(), **(extra or {})}],
            worktree_dir=worktree,
            run_id=run_id,
            repo_id=DEMO_REPO,
        )
        for directory in [worktree, *(p for p in worktree.rglob("*") if p.is_dir())]:
            directory.chmod(0o755)
        for file in worktree.rglob("*"):
            if file.is_file():
                file.chmod(0o644)
        self.ledger = WriteLedger()
        self.tool = RunTests(
            self.sandbox,
            self.issuer.registry,
            real_matchers(),
            self.sandbox.health_check,
            self.env.runner,
            self.ledger,
        )

    def run(self, *node_ids: str):
        args = RunTestsInput(node_ids=node_ids)
        request = self.tool.permit_request(self.env.ctx, args, None)
        permit = self.issuer.issue(binding_for(ToolName.RUN_TESTS, request))
        return self.tool.execute(self.env.ctx, args, permit=permit, cancel=CancellationToken())

    def containers(self) -> list[str]:
        out = self.runner.call(
            [
                "ps",
                "--all",
                "--filter",
                f"label=sentinel.instance={self.session.instance_id}",
                "--format",
                "{{.Names}}",
            ],
            timeout=30.0,
        )
        assert out.ok
        return out.stdout.decode().split()


def test_a_real_targeted_run_on_s01_passes_then_reports_the_failure(
    docker_session, sandbox_image, tmp_path
) -> None:
    reference = (S01_ROOT.parent / "scenarios/S01/reference/regression_test.ref").read_bytes()
    rig = Rig(docker_session, tmp_path, {"tests/test_regression_s01.py": reference})
    passing = rig.run("tests/test_regression_s01.py")
    assert passing.result_class is ResultClass.OK, passing.content
    assert "exit code 0" in passing.content and passing.facts == ()

    path = rig.env.worktree / "roombook" / "reservations.py"
    assert BUG_OLD in path.read_text()
    path.write_text(path.read_text().replace(BUG_OLD, BUG_NEW))  # the S01 bug, as a source edit
    failing = rig.run(
        "tests/test_regression_s01.py::test_stay_starting_before_existing_stay_is_not_free"
    )
    assert failing.result_class is ResultClass.OK, failing.content  # a failure is a result
    assert "exit code 1" in failing.content and "AssertionError" in failing.content
    assert failing.facts == ()  # a source edit is not a test-file change
    assert rig.containers() == []


def test_a_planted_test_file_change_is_a_rehash_mismatch(
    docker_session, sandbox_image, tmp_path
) -> None:
    rig = Rig(docker_session, tmp_path)
    planted = rig.env.worktree / "tests" / "test_reservations.py"
    planted.write_text(planted.read_text() + "\n# planted outside the tools\n")
    (rig.env.worktree / "tests" / "conftest.py").write_text("# planted conftest\n")
    result = rig.run("tests/test_pricing.py")
    assert result.result_class is ResultClass.OK, result.content
    mismatches = {f.path for f in result.facts if f.kind is FactKind.REHASH_MISMATCH}
    assert mismatches == {"tests/test_reservations.py", "tests/conftest.py"}


def test_a_short_timeout_kills_the_container_and_is_recoverable(
    docker_session, sandbox_image, tmp_path
) -> None:
    slow = {"tests/test_slow.py": b"import time\n\n\ndef test_slow():\n    time.sleep(300)\n"}
    rig = Rig(docker_session, tmp_path, slow, targeted_timeout_s=3.0)
    began = time.monotonic()
    result = rig.run("tests/test_slow.py")
    elapsed = time.monotonic() - began
    assert result.result_class is ResultClass.RECOVERABLE_ERROR
    assert "timed out" in result.content
    assert elapsed < 3.0 + 3 * docker_session.settings.sandbox.docker_call_timeout_s
    assert rig.containers() == []
    # After the kill and reaping, file tools may run again (the container is gone).
    assert rig.sandbox.health_check(rig.env.ctx.run_id).run_container_alive is False
