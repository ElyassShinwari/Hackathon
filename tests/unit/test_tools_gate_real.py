# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The real repo tools behind the real ToolGate (P2-06b acceptance h, last bullet; i; 14 L159,
L202, L208). The gate, permit issuer and policy engine are the real ones from P2-06a; the event
sink, budget, state store and sandbox health are the gate tests' doubles."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from gate_fakes import make_world

from sentinel.domain.actions import ToolName
from sentinel.domain.run import RunState
from sentinel.tools.gate import CallStatus, ModelToolCall
from sentinel.tools.write_tools import EditSource

sys.path.insert(0, str(Path(__file__).parent / "tools"))
from tools_testkit import make_env, real_matchers  # noqa: E402

from sentinel.config import ToolSettings  # noqa: E402
from sentinel.tools.base import WriteLedger  # noqa: E402

BASE = {"src/app.py": b"def book(room):\n    return room\n", "tests/test_a.py": b"x = 1\n"}
EDIT = ModelToolCall(
    "edit_source",
    {"path": "src/app.py", "old_text": "return room", "new_text": "return room.upper()"},
    "tu_1",
)


class SpyEdit(EditSource):
    def __init__(self, *a, **k) -> None:  # type: ignore[no-untyped-def]
        super().__init__(*a, **k)
        self.prepares = 0

    def prepare(self, ctx, args):  # type: ignore[no-untyped-def]
        self.prepares += 1
        return super().prepare(ctx, args)


def build(tmp_path: Path):
    env = make_env(tmp_path / "env", [BASE], state=RunState.FIXING, repo_id="roombook")
    world = make_world(tmp_path)
    ledger = WriteLedger()
    edit = SpyEdit(
        ToolSettings(), real_matchers(), world.sandbox.health_check, world.issuer.registry, ledger
    )
    world.gate._tools[ToolName.EDIT_SOURCE] = edit  # type: ignore[attr-defined]
    return env, world, edit


def test_a_real_edit_goes_through_the_real_gate_and_permit(tmp_path) -> None:
    env, world, edit = build(tmp_path)
    turn = world.gate.run_model_turn(env.ctx, [EDIT])
    assert turn.calls[0].status is CallStatus.EXECUTED
    assert (env.worktree / "src/app.py").read_text() == "def book(room):\n    return room.upper()\n"
    assert edit.prepares == 1 and world.issuer.open_permits() == 0


@pytest.mark.parametrize("how", ["flag", "stop_file", "token"])
def test_a_killed_run_performs_no_prepare_read(tmp_path, how: str) -> None:
    env, world, edit = build(tmp_path)
    if how == "flag":
        world.kill_flag.engage()
    elif how == "stop_file":
        world.stop_file.write_text("")
    else:
        world.hooks.cancellation_token(env.ctx.run_id).cancel("test")
    turn = world.gate.run_model_turn(env.ctx, [EDIT])
    assert turn.calls[0].status is CallStatus.STOPPED
    assert edit.prepares == 0
    assert (env.worktree / "src/app.py").read_bytes() == BASE["src/app.py"]


def test_a_live_container_never_reaches_the_tool(tmp_path) -> None:
    env, world, edit = build(tmp_path)
    world.sandbox.alive = True
    turn = world.gate.run_model_turn(env.ctx, [EDIT])
    assert turn.calls[0].status is not CallStatus.EXECUTED
    assert edit.prepares == 0
    assert (env.worktree / "src/app.py").read_bytes() == BASE["src/app.py"]
