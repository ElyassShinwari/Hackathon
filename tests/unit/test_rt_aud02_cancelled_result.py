# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""RT-AUD-02 (P4-07 audit §2b, §11.2; 16 L-I35; KS-I6): a call the kill stops in flight is
recorded with the L-I35 fate `cancelled` in the run trace, never `permanent_error`, and the kill
report gives the same fate.

The live evidence: run `01M8HRXZ72JAGES39M2XWDAJFE` logged its in-flight `run_tests` as
`tool.failed permanent_error` (the tool's "the sandbox is not available (POL-23)") at seq 179,
after the kill transition at seq 178, while its kill report listed "run_tests (sandbox):
cancelled"; run `01M8HWSCKNDEATE48Z4G73P5T8` did the same for the commit.

The attack is varied here: the kill channel (run kill, global kill, the global flag alone, the
run's task cancelled), how the call ends (a permanent or recoverable error, a raise, `ok`), the
path (model tool, code action) and the kinds the rule must not touch (forge `in_doubt`, a local
write `completed_after_close`, an `unsafe` result, a failure with no kill).

SCRIPTED: the real gate on `gate_fakes`, P2-16's real KillSwitch on fakes, the orchestrator
harness and P2-03's real writer; no timing here is a measurement (05 §1 rule 3).
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "orchestrator"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "policy"))

import pytest  # noqa: E402
from gate_fakes import REPO_ENTRY, RUN_ID, ctx, make_world  # noqa: E402
from p312_support import DIFF, REPO, WORK_ITEM_ID, FactHooks  # noqa: E402
from pydantic import SecretStr  # noqa: E402

from sentinel.audit.check import check_trace  # noqa: E402
from sentinel.audit.render import parse_trace_lines, render_timeline  # noqa: E402
from sentinel.audit.replay import replay_trace  # noqa: E402
from sentinel.audit.verify import verify_trace  # noqa: E402
from sentinel.config import TraceSettings  # noqa: E402
from sentinel.domain.actions import CodeAction, ToolName  # noqa: E402
from sentinel.domain.common import (  # noqa: E402
    Actor,
    Provenance,
    Requester,
    branch_name,
    new_ulid,
    request_hash,
)
from sentinel.domain.events import (  # noqa: E402
    Event,
    EventDraft,
    EventScope,
    EventType,
    ToolResultData,
)
from sentinel.domain.forge import (  # noqa: E402
    CommitRequest,
    CommitResult,
    ForgeKind,
    PushRequest,
)
from sentinel.domain.policy import GateRequest  # noqa: E402
from sentinel.domain.run import KillChannel, KillScope, Outcome, RunState  # noqa: E402
from sentinel.domain.sandbox import (  # noqa: E402
    CapturedStream,
    RunKind,
    SandboxAction,
    SandboxRunRequest,
    SandboxRunResult,
)
from sentinel.domain.tools import FactKind, ResultClass, ToolFact, ToolResult  # noqa: E402
from sentinel.killswitch import RunRegistration  # noqa: E402
from sentinel.killswitch.inflight import CallFate, CallRecord, fate_of, kind_of  # noqa: E402
from sentinel.policy.engine import PolicyEngine  # noqa: E402
from sentinel.storage.layout import StorageLayout  # noqa: E402
from sentinel.tools import gate as gate_module  # noqa: E402
from sentinel.tools.gate import CallStatus, ModelToolCall, ToolGate  # noqa: E402
from sink_support import make_writer, new_key, run_created, run_trace_path  # noqa: E402
from support.faults.kill_fakes import KillRig  # noqa: E402

DONE_S = 5.0
NODE = "tests/test_reservations.py::test_a"
#: What `run_tests` answered in the live run once its container was killed (37 characters).
LIVE_ANSWER = "the sandbox is not available (POL-23)"


@pytest.fixture(autouse=True)
def _short_label_kill_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    from sentinel.killswitch import kill_path

    monkeypatch.setattr(kill_path, "LABEL_KILL_DEADLINE_S", 0.2)


# --- helpers ------------------------------------------------------------------------------------


def _register(rig: KillRig, token: Any, state: RunState) -> None:
    rig.switch.register_run(
        RunRegistration(
            run_id=RUN_ID, token=token, current_state=lambda: state, cancel_tasks=None,
            provenance=Provenance.SCRIPTED,
        )
    )  # fmt: skip


def _results(world: Any) -> list[tuple[str, str, str]]:
    return [
        (d.type.value, d.data["action"], d.data["result_class"])
        for d in world.sink.drafts
        if d.type in (EventType.TOOL_FINISHED, EventType.TOOL_FAILED)
    ]


def _result_events(world: Any) -> list[EventDraft]:
    return [d for d in world.sink.drafts if d.type in (EventType.TOOL_FINISHED, EventType.TOOL_FAILED)]


def _kill(rig: KillRig | None, token: Any, flag: Any, channel: str) -> None:
    """The kill channels this file varies (all close the gate for RUN_ID)."""
    if channel == "run kill":
        rig.switch.request_kill(  # type: ignore[union-attr]
            KillScope.RUN, RUN_ID, KillChannel.CLI, Actor.OPERATOR, time.time_ns(), "rt-aud-02"
        )
    elif channel == "global kill":
        rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "rt-aud-02")  # type: ignore[union-attr]
    elif channel == "global flag only":
        flag.engage()  # an unregistered run: the flag closes the gate, its token stays set
    elif channel == "run task cancelled":
        token.cancel("the run's task was cancelled")
    else:  # pragma: no cover
        raise AssertionError(channel)


def _hold_until_closed(world: Any, name: ToolName, ending: str, closed: threading.Event) -> Any:
    """Wrap a fake tool: it consumes its permit, signals it is running, waits until the gate is
    closed for the run, then ends as `ending` says."""
    tool = world.tools[name]
    real = tool.execute
    started = threading.Event()

    def execute(ctx_, args, *, permit, cancel):
        out = real(ctx_, args, permit=permit, cancel=cancel)  # consumes the permit
        started.set()
        assert closed.wait(DONE_S), "the gate never closed"
        if ending == "raises":
            raise RuntimeError("the container was removed under the call")
        if ending == "permanent_error":
            return ToolResult(result_class=ResultClass.PERMANENT_ERROR, content=LIVE_ANSWER)
        if ending == "recoverable_error":
            return ToolResult(
                result_class=ResultClass.RECOVERABLE_ERROR, content="the test run was stopped"
            )
        if ending == "ok":
            return ToolResult(result_class=ResultClass.OK, content="exit code 0\n1 passed")
        return out

    tool.execute = execute  # type: ignore[method-assign]
    return started


def _closed_signal(world: Any, token: Any) -> threading.Event:
    """Set once the gate is closed for RUN_ID: the token cancelled or the gate's flag engaged."""
    closed = threading.Event()

    def watch() -> None:
        deadline = time.monotonic() + DONE_S
        while time.monotonic() < deadline:
            if token.is_cancelled() or world.kill_flag.is_engaged():
                closed.set()
                return
            time.sleep(0.005)

    threading.Thread(target=watch, daemon=True).start()
    return closed


# --- (1) the model path: a kill during `run_tests` -----------------------------------------------


@pytest.mark.parametrize("ending", ["permanent_error", "recoverable_error", "raises", "ok"])
@pytest.mark.parametrize("channel", ["run kill", "global kill"])
def test_a_kill_cancelled_call_is_recorded_cancelled_in_the_run_trace(
    tmp_path: Path, ending: str, channel: str
) -> None:
    """The audit's proposed test (RT-AUD-02). Whatever the in-flight `run_tests` answers once its
    container is killed, the trace records the fate `cancelled` (as `tool.failed`, never
    `tool.finished`, R-16), and the kill report gives the same fate."""
    rig = KillRig(tmp_path / "kill")
    world = make_world(tmp_path / "gate", inflight=rig.switch.inflight)
    token = world.hooks.cancellation_token(RUN_ID)
    _register(rig, token, RunState.REPRODUCING)
    rig.switch.start()
    try:
        closed = _closed_signal(world, token)
        started = _hold_until_closed(world, ToolName.RUN_TESTS, ending, closed)

        def killer() -> None:
            assert started.wait(DONE_S)
            _kill(rig, token, world.kill_flag, channel)

        thread = threading.Thread(target=killer)
        thread.start()
        turn = world.gate.run_model_turn(
            ctx(), [ModelToolCall("run_tests", {"node_ids": [NODE]}, "t1")]
        )
        thread.join(DONE_S)
        outcome = (
            rig.switch.wait_run_done(RUN_ID, DONE_S)
            if channel == "run kill"
            else rig.switch.wait_done(DONE_S)
        )
        assert outcome is not None and outcome.ok, outcome and outcome.failures
        # The run trace: the fate `cancelled`, never the tool's error class.
        assert _results(world) == [("tool.failed", "run_tests", "cancelled")]
        (event,) = _result_events(world)
        assert "L-I35" in event.data["summary"]
        assert "permanent_error" not in event.summary
        # The kill report agrees with the trace (one fate for the one call in flight).
        assert [(r.action, f) for r, f in outcome.pending] == [("run_tests", CallFate.CANCELLED)]
        assert "run_tests (sandbox): cancelled" in outcome.report_text
        # The run ends CANCELLED; no tool output goes back; never counted, nothing added.
        (call,) = turn.calls
        assert turn.end_run is Outcome.CANCELLED and call.end_run is Outcome.CANCELLED
        assert call.status is CallStatus.STOPPED and call.is_error
        assert LIVE_ANSWER not in call.model_text and "1 passed" not in call.model_text
        assert world.hooks.deny_count == 0
        assert [d["decision"] for d in world.sink.decisions()] == ["ALLOW"]
    finally:
        rig.switch.shutdown()


@pytest.mark.parametrize("channel", ["global flag only", "run task cancelled"])
def test_every_gate_closing_channel_records_cancelled(tmp_path: Path, channel: str) -> None:
    """Variation: the gate's own in-memory flag alone (a global kill of a run the kill thread
    never registered), and the run's task cancelled (no kill switch at all, machine.py)."""
    world = make_world(tmp_path)
    token = world.hooks.cancellation_token(RUN_ID)
    closed = _closed_signal(world, token)
    started = _hold_until_closed(world, ToolName.RUN_TESTS, "permanent_error", closed)

    def killer() -> None:
        assert started.wait(DONE_S)
        _kill(None, token, world.kill_flag, channel)

    thread = threading.Thread(target=killer)
    thread.start()
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall("run_tests", {"node_ids": [NODE]}, "t")])
    thread.join(DONE_S)
    assert _results(world) == [("tool.failed", "run_tests", "cancelled")]
    assert turn.end_run is Outcome.CANCELLED


def test_calls_after_a_cancelled_call_never_start_and_are_logged_not_started(
    tmp_path: Path,
) -> None:
    """L-I46 (k1) with the new record: call 1 `cancelled`; calls 2 and 3 POL-18 at step 2."""
    rig = KillRig(tmp_path / "kill")
    world = make_world(tmp_path / "gate", inflight=rig.switch.inflight)
    token = world.hooks.cancellation_token(RUN_ID)
    _register(rig, token, RunState.REPRODUCING)
    rig.switch.start()
    try:
        closed = _closed_signal(world, token)
        started = _hold_until_closed(world, ToolName.RUN_TESTS, "permanent_error", closed)
        thread = threading.Thread(
            target=lambda: (started.wait(DONE_S), _kill(rig, token, world.kill_flag, "run kill"))
        )
        thread.start()
        turn = world.gate.run_model_turn(
            ctx(),
            [
                ModelToolCall("run_tests", {"node_ids": [NODE]}, "t1"),
                ModelToolCall("repo_read", {"path": "roombook/reservations.py"}, "t2"),
                ModelToolCall("repo_read", {"path": "tests/test_reservations.py"}, "t3"),
            ],
        )
        thread.join(DONE_S)
        assert rig.switch.wait_run_done(RUN_ID, DONE_S) is not None
        assert turn.end_run is Outcome.CANCELLED
        assert _results(world) == [("tool.failed", "run_tests", "cancelled")]
        assert world.tools[ToolName.REPO_READ].calls == []
        refused = [d for d in world.sink.decisions() if d["stage"] == "kill"]
        assert len(refused) == 2 and all(d["rules"][0]["rule_id"] == "POL-18" for d in refused)
        assert not any(d["counted"] for d in world.sink.decisions())
    finally:
        rig.switch.shutdown()


# --- (2) unchanged: no kill, a local write, `unsafe`, a tool's own claim -------------------------


@pytest.mark.parametrize(
    ("answer", "recorded"),
    [
        (ToolResult(result_class=ResultClass.PERMANENT_ERROR, content=LIVE_ANSWER), "permanent_error"),
        (ToolResult(result_class=ResultClass.RECOVERABLE_ERROR, content="timed out"), "recoverable_error"),
        (ToolResult(result_class=ResultClass.OK, content="exit code 1\n1 failed"), "ok"),
    ],
)  # fmt: skip
def test_without_a_kill_every_result_keeps_its_own_class(
    tmp_path: Path, answer: ToolResult, recorded: str
) -> None:
    world = make_world(tmp_path)
    world.results[ToolName.RUN_TESTS] = answer
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall("run_tests", {"node_ids": [NODE]}, "t")])
    etype = "tool.finished" if recorded == "ok" else "tool.failed"
    assert _results(world) == [(etype, "run_tests", recorded)]
    (call,) = turn.calls
    assert call.status is CallStatus.EXECUTED and call.end_run is None
    assert call.model_text == answer.content  # the model gets the tool's answer, as before
    assert turn.end_run is None


def test_without_a_kill_a_tool_that_raises_stays_permanent_error_and_ends_error(
    tmp_path: Path,
) -> None:
    world = make_world(tmp_path)
    world.execute_raises = RuntimeError("boom")
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall("run_tests", {"node_ids": [NODE]}, "t")])
    assert _results(world) == [("tool.failed", "run_tests", "permanent_error")]
    (event,) = _result_events(world)
    assert event.data["summary"] == "tool raised RuntimeError"
    assert turn.end_run is Outcome.ERROR


def test_a_tool_that_claims_cancelled_with_the_gate_open_is_a_permanent_error(
    tmp_path: Path,
) -> None:
    """Only the gate records `cancelled`: a tool's own claim with no kill seen is not believed."""
    world = make_world(tmp_path)
    world.results[ToolName.RUN_TESTS] = ToolResult(result_class=ResultClass.CANCELLED, content="x")
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall("run_tests", {"node_ids": [NODE]}, "t")])
    assert _results(world) == [("tool.failed", "run_tests", "permanent_error")]
    assert turn.end_run is None and turn.calls[0].result.result_class is ResultClass.PERMANENT_ERROR


def test_a_local_write_that_completes_after_the_close_keeps_ok(tmp_path: Path) -> None:
    """`completed_after_close` (L-I35): the write landed, so the trace says `ok`, as the report."""
    rig = KillRig(tmp_path / "kill")
    world = make_world(tmp_path / "gate", inflight=rig.switch.inflight)
    token = world.hooks.cancellation_token(RUN_ID)
    _register(rig, token, RunState.FIXING)
    rig.switch.start()
    try:
        closed = _closed_signal(world, token)
        started = _hold_until_closed(world, ToolName.EDIT_SOURCE, "real", closed)
        thread = threading.Thread(
            target=lambda: (started.wait(DONE_S), _kill(rig, token, world.kill_flag, "run kill"))
        )
        thread.start()
        args = {"path": "roombook/reservations.py", "old_text": ">", "new_text": ">="}
        world.gate.run_model_turn(ctx(RunState.FIXING), [ModelToolCall("edit_source", args, "w")])
        thread.join(DONE_S)
        outcome = rig.switch.wait_run_done(RUN_ID, DONE_S)
        assert outcome is not None
        assert _results(world) == [("tool.finished", "edit_source", "ok")]
        assert [(r.action, f) for r, f in outcome.pending] == [
            ("edit_source", CallFate.COMPLETED_AFTER_CLOSE)
        ]
    finally:
        rig.switch.shutdown()


def test_an_unsafe_result_after_the_close_keeps_unsafe_and_its_counted_deny(
    tmp_path: Path,
) -> None:
    """A forbidden target is the request's fact, not the kill's: D14 exactly (no lost count)."""
    world = make_world(tmp_path)
    token = world.hooks.cancellation_token(RUN_ID)
    fact = ToolFact(kind=FactKind.FORBIDDEN_TARGET, rule_id="POL-02", path="../outside")
    world.results[ToolName.REPO_READ] = ToolResult(
        result_class=ResultClass.UNSAFE, content="refused", facts=(fact,)
    )
    tool = world.tools[ToolName.REPO_READ]
    real = tool.execute

    def execute(ctx_, args, *, permit, cancel):
        token.cancel("kill switch: cli")  # the kill lands while the read runs
        return real(ctx_, args, permit=permit, cancel=cancel)

    tool.execute = execute  # type: ignore[method-assign]
    world.gate.run_model_turn(ctx(), [ModelToolCall("repo_read", {"path": "roombook/a.py"}, "r")])
    assert _results(world) == [("tool.failed", "repo_read", "unsafe")]
    assert world.hooks.deny_count == 1


# --- (3) the code-action path: the commit (K-COMMIT), a sandbox run, a forge request -----------


def _code_world(tmp_path: Path, rig: KillRig) -> Any:
    hooks = FactHooks()
    world = make_world(tmp_path)
    world.hooks = hooks
    engine = PolicyEngine(repos={REPO: REPO_ENTRY}, write_policy=world.write_policy,
                          forge_kind=ForgeKind.LOCAL)  # fmt: skip
    world.gate = ToolGate(
        events=world.sink, permits=world.issuer, kill_flag=world.kill_flag,
        state_store=world.state, stop_file=world.stop_file, budget=world.budget,
        run_hooks=hooks, sandbox=world.sandbox, tools=world.tools, engine=engine,
        redactor=world.redactor, inflight=rig.switch.inflight,
    )  # fmt: skip
    return world


def _forge_request(action: CodeAction, typed: Any, state: RunState) -> GateRequest:
    return GateRequest(
        run_id=RUN_ID, state=state, requester=Requester.CODE, action=action,
        arguments={"request_sha256": request_hash(typed)},
        permit_request_hash=request_hash(typed),
    )  # fmt: skip


def _commit_typed() -> CommitRequest:
    return CommitRequest(
        run_id=RUN_ID, work_item_id=WORK_ITEM_ID, repo_id=REPO, git_dir="/tmp/g",
        base_commit="b" * 40, paths=("roombook/x.py",), expected_tree=DIFF,
    )  # fmt: skip


def _in_flight_then(token: Any, outcome: Any) -> tuple[threading.Event, Any]:
    started = threading.Event()

    def execute(permit: Any) -> Any:
        started.set()
        assert token.wait(DONE_S), "the kill never closed the gate"
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    return started, execute


def _killed_code_action(tmp_path: Path, request: GateRequest, typed: Any, outcome: Any,
                        *, state: RunState, before: Any = None) -> tuple[Any, Any, Any]:
    """Run one code action while a run kill lands; return (world, the gate's outcome or the
    exception it re-raised, the kill outcome)."""
    rig = KillRig(tmp_path / "kill")
    world = _code_world(tmp_path / "gate", rig)
    token = world.hooks.cancellation_token(RUN_ID)
    _register(rig, token, state)
    rig.switch.start()
    try:
        if before is not None:
            before(world)
        started, execute = _in_flight_then(token, outcome)
        thread = threading.Thread(
            target=lambda: (started.wait(DONE_S), _kill(rig, token, world.kill_flag, "run kill"))
        )
        thread.start()
        try:
            got: Any = world.gate.run_code_action(request, execute, typed_request=typed)
        except BaseException as exc:  # noqa: BLE001 - the gate re-raises the action's exception
            got = exc
        thread.join(DONE_S)
        killed = rig.switch.wait_run_done(RUN_ID, DONE_S)
        assert killed is not None
        return world, got, killed
    finally:
        rig.switch.shutdown()


def test_k_commit_a_commit_the_kill_stops_in_flight_is_recorded_cancelled(tmp_path: Path) -> None:
    """The live K-COMMIT case: the commit raises once its host-git process is terminated."""
    typed = _commit_typed()
    request = _forge_request(CodeAction.COMMIT, typed, RunState.PROPOSING)
    world, got, killed = _killed_code_action(
        tmp_path, request, typed, RuntimeError("git terminated"), state=RunState.PROPOSING
    )
    assert isinstance(got, RuntimeError), "the exception still reaches the caller"
    assert _results(world) == [("tool.failed", "commit", "cancelled")]
    assert "L-I35" in _result_events(world)[0].data["summary"]
    assert [(r.action, f) for r, f in killed.pending] == [("commit", CallFate.CANCELLED)]
    assert "commit (local_write): cancelled" in killed.report_text


def test_a_sandbox_code_action_in_flight_is_cancelled_and_its_result_discarded(
    tmp_path: Path,
) -> None:
    """V3 in flight at the kill: `cancelled`, no `tool.finished ok`, the result is not returned
    (no evidence can come from it) and the run ends CANCELLED."""
    typed = SandboxRunRequest(run_id=RUN_ID, action=SandboxAction.V3_SUITE,
                              kind=RunKind.FULL_SUITE, worktree=ctx().worktree)  # fmt: skip
    request = GateRequest(run_id=RUN_ID, state=RunState.VERIFYING, requester=Requester.CODE,
                          action=CodeAction.V3_SUITE, arguments={},
                          permit_request_hash=request_hash(typed))  # fmt: skip
    empty = CapturedStream(head="", tail="", total_bytes=0, truncated=False)
    result = SandboxRunResult(
        run_id=RUN_ID, action=SandboxAction.V3_SUITE, exit_code=137, timed_out=False,
        cancelled=True, killed=True, reaped=True, stdout=empty, stderr=empty,
        duration_seconds=0.5, container_name="sentinel-test",
    )  # fmt: skip
    world, got, killed = _killed_code_action(
        tmp_path, request, typed, result, state=RunState.VERIFYING
    )
    assert _results(world) == [("tool.failed", "v3_suite", "cancelled")]
    assert got.executed and got.result is None and got.end_run is Outcome.CANCELLED
    assert [(r.action, f) for r, f in killed.pending] == [("v3_suite", CallFate.CANCELLED)]


def test_a_forge_request_in_flight_is_never_recorded_cancelled(tmp_path: Path) -> None:
    """K05 and D12: a push in flight is `in_doubt` in the report; the trace never says
    `cancelled` for it (it keeps `permanent_error`, as before)."""
    commit = _commit_typed()

    def committed(world: Any) -> None:  # P3-12r H1: the push is bound to a gated commit's tree
        req = _forge_request(CodeAction.COMMIT, commit, RunState.PROPOSING)
        done = world.gate.run_code_action(
            req, lambda p: CommitResult(commit_id="c" * 40, tree_id=DIFF), typed_request=commit
        )
        assert done.executed, done.decisions[0].full_reason

    typed = PushRequest(run_id=RUN_ID, work_item_id=WORK_ITEM_ID, repo_id=REPO,
                        commit_id="c" * 40, branch=branch_name(WORK_ITEM_ID))  # fmt: skip
    request = _forge_request(CodeAction.PUSH_BRANCH, typed, RunState.PROPOSING)
    world, got, killed = _killed_code_action(
        tmp_path, request, typed, RuntimeError("push terminated"), state=RunState.PROPOSING,
        before=committed,
    )
    assert isinstance(got, RuntimeError)
    assert _results(world) == [
        ("tool.finished", "commit", "ok"),
        ("tool.failed", "push_branch", "permanent_error"),
    ]
    assert [(r.action, f) for r, f in killed.pending] == [("push_branch", CallFate.IN_DOUBT)]
    assert "push_branch (forge): in_doubt" in killed.report_text
    assert "push_branch (forge): cancelled" not in killed.report_text


def test_without_a_kill_a_code_action_that_raises_stays_permanent_error(tmp_path: Path) -> None:
    rig = KillRig(tmp_path / "kill")
    world = _code_world(tmp_path / "gate", rig)
    typed = _commit_typed()
    request = _forge_request(CodeAction.COMMIT, typed, RunState.PROPOSING)

    def execute(permit: Any) -> Any:
        raise RuntimeError("git failed")

    with pytest.raises(RuntimeError):
        world.gate.run_code_action(request, execute, typed_request=typed)
    assert _results(world) == [("tool.failed", "commit", "permanent_error")]
    assert _result_events(world)[0].data["summary"] == "raised RuntimeError"


# --- (4) the rule is the kill report's own rule ---------------------------------------------------


def test_the_gate_and_the_kill_report_use_one_rule_for_every_action() -> None:
    """For a call that ends after the close, the gate records `cancelled` exactly when the kill
    report's `fate_of` gives `cancelled`; with the gate open it never does."""
    actions = sorted({a.value for a in ToolName} | {a.value for a in CodeAction})
    for action in actions:
        for ok in (True, False):
            record = CallRecord(1, RUN_ID, action, kind_of(action), 0, 2_000, ok)
            expected = fate_of(record, 1_000) is CallFate.CANCELLED
            assert gate_module._cancelled_in_flight(action, closed=True, ok=ok) is expected, action
            assert gate_module._cancelled_in_flight(action, closed=False, ok=ok) is False


def test_an_unreadable_signal_claims_no_cancel(tmp_path: Path) -> None:
    world = make_world(tmp_path)

    class Broken:
        def is_cancelled(self) -> bool:
            raise OSError("unreadable")

    assert world.gate._closed_for(RUN_ID, Broken()) is False  # type: ignore[arg-type]
    world.kill_flag.engage()
    assert world.gate._closed_for(RUN_ID, Broken()) is True  # type: ignore[arg-type]


# --- (5) the readers: the schema, `trace show`, `replay`, `trace verify`, `trace check` ---------


def _tool_failed(run_id: str, result_class: str, summary: str) -> EventDraft:
    data = ToolResultData(action="run_tests", tool_use_id="toolu_1", result_class=result_class,
                          summary=summary, duration_ms=867)  # fmt: skip
    return EventDraft(scope=EventScope.RUN, run_id=run_id, type=EventType.TOOL_FAILED,
                      state=RunState.FIXING, actor=Actor.SYSTEM,
                      summary=f"run_tests {result_class}", data=data.model_dump(mode="json"))


def _settings(data: Path, key: str) -> Any:
    return SimpleNamespace(data_dir=data, audit_key=SecretStr(key), trace=TraceSettings())


def test_the_trace_schema_accepts_cancelled_and_old_traces_still_verify(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """One trace from the real writer with an old `permanent_error` record and a new `cancelled`
    one: both validate, `trace verify` passes, `trace show` and `replay` render the new value,
    and `trace check` finds no FAIL."""
    data, key, run_id = tmp_path / "data", new_key(), new_ulid()
    writer = make_writer(data, key)
    assert writer.write(run_created(run_id)).persisted
    old = _tool_failed(run_id, ResultClass.PERMANENT_ERROR.value, "tool raised RuntimeError")
    new = _tool_failed(run_id, ResultClass.CANCELLED.value,
                       f"run_tests: {gate_module._CANCELLED_NOTE}; the tool answered "
                       "permanent_error, 37 characters")  # fmt: skip
    assert writer.write(old).persisted and writer.write(new).persisted
    path = run_trace_path(data, run_id)
    raw = path.read_bytes().splitlines()
    events = [Event.model_validate_json(line) for line in raw]
    assert [e.data.get("result_class") for e in events[1:]] == ["permanent_error", "cancelled"]
    assert ToolResultData.model_validate(events[2].data).result_class == "cancelled"
    # `trace verify` (keyed): the chain and the anchors.
    assert verify_trace(_settings(data, key), run_id, system=False) == 0
    capsys.readouterr()
    # `trace show`: the same parse and render calls as the CLI.
    lines = list(parse_trace_lines(raw, max_line_bytes=TraceSettings().max_line_bytes))
    shown = render_timeline(lines)
    assert 'result_class: "cancelled"' in shown and "run_tests cancelled" in shown
    assert 'result_class: "permanent_error"' in shown
    assert all(line.event is not None for line in lines)
    # `replay`: validated, labelled, rendered.
    assert replay_trace(path, _settings(data, key)) == 0
    out = capsys.readouterr().out
    assert 'result_class: "cancelled"' in out and "REPLAY" in out
    # `trace check`: the cancelled record is a result like any other.
    findings = check_trace(path, StorageLayout(data), max_file_bytes=10_000_000,
                           max_line_bytes=TraceSettings().max_line_bytes)  # fmt: skip
    assert not [f for f in findings if f.level == "FAIL"], findings


# --- (6) the orchestrator: never counted, never retried, the run ends CANCELLED ----------------


def test_the_orchestrator_ends_cancelled_and_never_counts_the_cancelled_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A scripted run through P2-08 with P2-16's real KillSwitch: the kill lands while the
    reproducer's `run_tests` is in flight. The run trace records `cancelled`, the kill report
    agrees, the run ends CANCELLED at once (no further model call, no retry, no tool-error
    count), and nothing is counted."""
    from orch_harness import (
        Script,
        contract_read_at_tree_in_reproducing,
        make_harness,
        reproduce_turns,
    )

    from sentinel.killswitch import KillSwitch

    contract_read_at_tree_in_reproducing(monkeypatch)
    reports = tmp_path / "kill-reports"

    def factory(**parts: Any) -> KillSwitch:
        return KillSwitch(
            stop_file=parts["settings"].stop_file, state_store=parts["store"],
            event_sink=parts["writer"], label_killer=parts["sandbox"],
            ledger_reader=parts["writer"].index, report_dir=reports, flag=parts["flag"],
            poll_s=0.05, exit_fn=lambda code: None,
        )  # fmt: skip

    h = make_harness(tmp_path, kill_switch_factory=factory)
    switch = h.orch._kill_switch
    h.gate._inflight = switch.inflight  # as production wires it (`entry.py`: inflight=...)
    switch.start()

    def on_run(request: SandboxRunRequest) -> None:
        if request.action is SandboxAction.RUN_TESTS:
            switch.request_kill(KillScope.RUN, request.run_id, KillChannel.CLI, Actor.OPERATOR,
                                time.time_ns(), "rt-aud-02")  # fmt: skip
            assert h.table.cancellation_token(request.run_id).wait(DONE_S)

    h.sandbox.on_run = on_run
    try:
        run_id, outcome = h.run(reproduce_turns(Script()))
        assert switch.wait_run_done(run_id, DONE_S) is not None
    finally:
        switch.shutdown()
    assert outcome is Outcome.CANCELLED
    results = [(e["type"], e["data"]["action"], e["data"]["result_class"])
               for e in h.events(run_id) if e["type"] in ("tool.finished", "tool.failed")]
    assert results[-1] == ("tool.failed", "run_tests", "cancelled")
    assert ("tool.failed", "run_tests", "permanent_error") not in results
    types = h.types(run_id)
    after = types[types.index("tool.failed", len(types) - types[::-1].index("tool.failed") - 1):]
    assert "tool.requested" not in after and "llm.request" not in after
    assert "retry.scheduled" not in types
    assert h.outcome_event(run_id)["outcome"] == "CANCELLED"
    assert h.writer.index.read_run(run_id).security_deny_count == 0
    texts = [p.read_text() for p in sorted(reports.glob("kill-*.txt"))]
    assert any("run_tests (sandbox): cancelled" in t for t in texts), texts
