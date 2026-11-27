# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`finish_state`: the control tool that ends REPRODUCING or FIXING with a structured result
(13 §2 L54; 03 §6; 09 §5, §6; REG Q2).

It passes the gate like every tool (POL-01 allowlist, POL-11 on its raw arguments, the strict
schema of its state, L55). It has no side effect and no permit. Executing it only acknowledges
the call: the orchestrator validates the arguments again from the `tool_use` block, runs the
transition guard, and sends the guard's verdict back as this call's `tool_result` (03 §5 step 8).
The tool never decides anything itself.
"""

from __future__ import annotations

from sentinel.domain.actions import ToolName
from sentinel.domain.common import ContractModel
from sentinel.domain.policy import Permit
from sentinel.domain.run import CancellationToken, RunState
from sentinel.domain.tools import (
    TOOL_INPUTS,
    PreparedWrite,
    ResultClass,
    RunContext,
    ToolResult,
)

__all__ = ["ACKNOWLEDGED", "FinishStateTool"]

#: What the tool returns; the orchestrator replaces it with the guard's verdict.
ACKNOWLEDGED = "finish_state received; code is checking it."


class FinishStateTool:
    """The P2-02 Tool for `finish_state` (L54)."""

    name = ToolName.FINISH_STATE

    def input_model(self, state: RunState) -> type[ContractModel]:
        model = TOOL_INPUTS.get((state, ToolName.FINISH_STATE))
        if model is None:
            raise ValueError(f"finish_state is not offered in {state}")
        return model

    def prepare(self, ctx: RunContext, args: ContractModel) -> PreparedWrite:
        raise ValueError("finish_state does not write")

    def permit_request(
        self, ctx: RunContext, args: ContractModel, prepared: PreparedWrite | None
    ) -> ContractModel | None:
        return None

    def execute(
        self,
        ctx: RunContext,
        args: ContractModel,
        *,
        permit: Permit | None,
        cancel: CancellationToken,
    ) -> ToolResult:
        if cancel.is_cancelled():
            return ToolResult(result_class=ResultClass.PERMANENT_ERROR, content="cancelled")
        return ToolResult(result_class=ResultClass.OK, content=ACKNOWLEDGED)
