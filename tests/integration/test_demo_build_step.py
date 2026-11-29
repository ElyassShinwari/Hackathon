# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P5-06 F-14, the other side of the refusal: with a working Docker sandbox the `demo` command's
build step builds. Its check is the read-only health check, which in a fresh demo directory says
"not ready" because no image is recorded yet; only "the daemon does not answer" may refuse. The
refusals themselves are offline tests (`tests/unit/test_demo.py`). No model and no run here."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from p211_kit import build_env

from sentinel import cli
from sentinel.sandbox.docker_sandbox import make_exempt_sandbox
from sentinel.sandbox.health import REASON_IMAGE_MISSING

pytestmark = pytest.mark.docker


def test_with_a_working_sandbox_the_demo_build_step_builds_the_image(
    tmp_path: Path, docker_session: Any  # noqa: ANN401
) -> None:
    from sentinel.sandbox.builder import build_image

    settings = build_env(tmp_path / "fresh").settings  # a fresh project: no image recorded yet
    before = make_exempt_sandbox(settings).health_check()
    assert not before.ready and str(before.reason).startswith(REASON_IMAGE_MISSING)
    image_id = cli._demo_build_image(build_image)(settings)
    after = make_exempt_sandbox(settings).health_check()
    assert after.ready and after.image_id == image_id
