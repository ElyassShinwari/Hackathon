# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""One scripted S01 run for the whole pytest session (P2-11): T1, T4, T5 and the L15 checks
read the same trace, so the real sandbox runs once. Test modules import `s01_run` from here;
the run is cached in this module (not a conftest: other integration tests import `conftest`
for the project-level helpers). SCRIPTED: offline only (05 §1 rule 3).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest
from p211_kit import (
    Env,
    build_env,
    containers_left,
    disarm,
    install,
    run_s01,
    s01_turns,
    sweep_instance,
)

from sentinel.domain.run import Outcome
from sentinel.llm.scripted import ScriptedModel


@dataclass
class S01Run:
    env: Env
    run_id: str
    outcome: Outcome
    model: ScriptedModel
    containers_after: list[str]


def build_sandbox_image(env: Env) -> None:
    from sentinel.sandbox.builder import build_image

    build_image(env.settings)


_CACHE: dict[str, S01Run] = {}


@pytest.fixture(scope="session")
def s01_run(tmp_path_factory: pytest.TempPathFactory, docker_session) -> S01Run:  # noqa: ANN001
    """The scripted S01 run through `create_run`, `arm` and `start_run`, in a temporary project.
    The host-wide Docker lock is held by `docker_session` for the whole session."""
    if "run" in _CACHE:
        return _CACHE["run"]
    base: Path = tmp_path_factory.mktemp("p211-s01")
    env = build_env(base)
    build_sandbox_image(env)
    mp = pytest.MonkeyPatch()
    try:
        install(mp, env)
        try:
            run_id, outcome, model = run_s01(env, s01_turns())
        finally:
            disarm()
        left = containers_left(env, run_id)
    finally:
        sweep_instance(env)
        mp.undo()
    _CACHE["run"] = S01Run(env=env, run_id=run_id, outcome=outcome, model=model,
                           containers_after=left)
    return _CACHE["run"]
