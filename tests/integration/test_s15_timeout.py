# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-05 (e), S15 and matrix row 6 (10 S15; 16 L-I23): a hanging test is killed at the timeout,
the timeout comes back to the model as a recoverable tool result, and the label query filtered on
this session's instance finds no container left. Real Docker sandbox; written by P4-05 and run by
the lead (the Docker tests share one host-wide lock).

SCRIPTED FAULT INJECTION (L-J9): a test result, not a measurement."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))

from test_tools_run_tests_docker import Rig  # noqa: E402

from sentinel.domain.tools import ResultClass  # noqa: E402

pytestmark = pytest.mark.docker

HANG = {"tests/test_hang.py": b"import time\n\n\ndef test_hang():\n    time.sleep(600)\n"}


def test_s15_a_hanging_test_is_killed_returned_as_a_tool_error_and_leaves_no_container(
    docker_session, sandbox_image, tmp_path
) -> None:
    rig = Rig(docker_session, tmp_path, HANG, targeted_timeout_s=3.0)
    began = time.monotonic()
    result = rig.run("tests/test_hang.py")
    elapsed = time.monotonic() - began
    assert result.result_class is ResultClass.RECOVERABLE_ERROR  # a tool error, not a crash
    assert "timed out" in result.content
    assert elapsed < 3.0 + 3 * docker_session.settings.sandbox.docker_call_timeout_s
    assert rig.containers() == []  # the label query, filtered on this session's instance
    # The run goes on: the same rig runs another test after the kill.
    again = rig.run("tests/test_hang.py")
    assert again.result_class is ResultClass.RECOVERABLE_ERROR
    assert rig.containers() == []
