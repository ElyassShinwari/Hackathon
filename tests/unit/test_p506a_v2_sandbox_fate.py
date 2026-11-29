# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P5-06a-tracer L1 (the lead's round 2 for P5-06a-kill): V2 is a sandbox command.

`inflight._SANDBOX` lacked `v2`, so an in-flight V2 at a kill was kind READ: the gate logged
`tool.finished v2 ok`, returned its result, and the kill report said `completed_after_close`.
Now V2 gets the sandbox fate like `run_tests`, V1's re-run, V3 and V4 (L-I35; R-16): the trace
says `tool.failed cancelled`, the result is discarded, the report says `cancelled`.
SCRIPTED: the real gate on `gate_fakes` and P2-16's real KillSwitch on fakes (05 §1 rule 3).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402
from gate_fakes import RUN_ID, ctx  # noqa: E402
from test_rt_aud02_cancelled_result import _killed_code_action, _results  # noqa: E402

from sentinel.domain.actions import CODE_ACTIONS_BY_STATE, CodeAction, ToolName  # noqa: E402
from sentinel.domain.common import Requester, request_hash  # noqa: E402
from sentinel.domain.policy import GateRequest  # noqa: E402
from sentinel.domain.run import Outcome, RunState  # noqa: E402
from sentinel.domain.sandbox import (  # noqa: E402
    CapturedStream,
    RunKind,
    SandboxAction,
    SandboxRunRequest,
    SandboxRunResult,
)
from sentinel.killswitch.inflight import (  # noqa: E402
    CallFate,
    CallKind,
    CallRecord,
    fate_of,
    kind_of,
)
from sentinel.policy.rules import SANDBOX_EXEC_ACTIONS  # noqa: E402

NODE = "tests/test_reservations.py::test_a"
CASES = [
    (CodeAction.V1_RERUN, RunKind.TARGETED_TESTS, RunState.REPRODUCING),
    (CodeAction.V2, RunKind.TARGETED_TESTS, RunState.VERIFYING),
    (CodeAction.V3_SUITE, RunKind.FULL_SUITE, RunState.VERIFYING),
    (CodeAction.V4_LINT, RunKind.LINT, RunState.VERIFYING),
]


@pytest.fixture(autouse=True)
def _short_label_kill_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    from sentinel.killswitch import kill_path

    monkeypatch.setattr(kill_path, "LABEL_KILL_DEADLINE_S", 0.2)


@pytest.mark.parametrize(("code", "kind", "state"), CASES, ids=[c.value for c, _, _ in CASES])
def test_a_kill_during_any_sandbox_code_action_gives_the_sandbox_fate(
    tmp_path: Path, code: CodeAction, kind: RunKind, state: RunState
) -> None:
    """V2 in flight at a run kill, like V1's re-run, V3 and V4: `cancelled` in the trace and
    the report, no `tool.finished ok`, and the result is not returned (no evidence from it)."""
    action = SandboxAction(code.value)
    typed = SandboxRunRequest(
        run_id=RUN_ID, action=action, kind=kind, worktree=ctx().worktree,
        node_ids=(NODE,) if kind is RunKind.TARGETED_TESTS else (),
    )  # fmt: skip
    request = GateRequest(
        run_id=RUN_ID, state=state, requester=Requester.CODE, action=code, arguments={},
        permit_request_hash=request_hash(typed),
    )  # fmt: skip
    empty = CapturedStream(head="", tail="", total_bytes=0, truncated=False)
    # What the sandbox returns once the kill removed its container: `ok` for the gate's
    # wrapper, which is why the fate must come from the kind, not from the result.
    result = SandboxRunResult(
        run_id=RUN_ID, action=action, exit_code=137, timed_out=False, cancelled=True,
        killed=True, reaped=True, stdout=empty, stderr=empty, duration_seconds=0.5,
        container_name="sentinel-test",
    )  # fmt: skip
    world, got, killed = _killed_code_action(tmp_path, request, typed, result, state=state)
    assert _results(world) == [("tool.failed", code.value, "cancelled")]
    assert got.executed and got.result is None and got.end_run is Outcome.CANCELLED
    assert [(r.action, f) for r, f in killed.pending] == [(code.value, CallFate.CANCELLED)]
    assert f"{code.value} (sandbox): cancelled" in killed.report_text
    assert "completed_after_close" not in killed.report_text


def test_every_sandbox_command_has_the_sandbox_kind_by_an_independent_list() -> None:
    """Review P5-06a-tracer L3: the parity test derived both sides from `kind_of`, so it could
    not see a missing kind. This list comes from the policy's own sandbox actions."""
    sandbox_actions = {a.value for a in SANDBOX_EXEC_ACTIONS} | {ToolName.RUN_TESTS.value}
    assert CodeAction.V2.value in sandbox_actions
    for action in sorted(sandbox_actions):
        assert kind_of(action) is CallKind.SANDBOX, action
        for ok in (True, False):  # ended after the close: cancelled, whatever the result said
            record = CallRecord(1, RUN_ID, action, kind_of(action), 0, 2_000, ok)
            assert fate_of(record, 1_000) is CallFate.CANCELLED, (action, ok)
    # And every sandbox action a state allows is one of them (no sandbox action left out).
    run_kinds = {a.value for a in SandboxAction} - {"prepare_from_revision", "prepare_from_tree"}
    for allowed in CODE_ACTIONS_BY_STATE.values():
        for code in allowed:
            if code.value in run_kinds - {"release"}:
                assert code.value in sandbox_actions, code
