# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""F-25: whatever the EventWriter accepts, `trace verify`, `replay` and the export gate can read.

Before F-25 a model tool call whose arguments nested deeper than 30 levels (the arguments
object counted as the first) was refused as input, but its `tool.requested` event was written
with those arguments. The readers stop at 32 levels of JSON per line (the export gate at 64),
so the run's own trace no longer verified or replayed; from a line of 201 levels the writer
could not read its own last line again and every later write to that trace failed
(`trace_corrupt`).

Now:

- the ToolGate records a code-written marker in place of model arguments that nest deeper than
  `MAX_DATA_FIELD_DEPTH`. The call is decided on the model's own arguments, exactly as before:
  a schema error is returned to the model and never counted (03 §5), a rule's DENY is counted
  as before (L28), and nothing of such a call ever runs;
- the EventWriter refuses (`too_deep`) any event whose line would nest deeper than
  `MAX_EVENT_LINE_DEPTH`; nothing is appended and the trace stays writable.

Real ToolGate, real EventWriter, the production redactor, scripted calls only. Our own data;
no credential-shaped string is committed (CL rule 2)."""

from __future__ import annotations

import contextlib
import io
import json
import random
import sys
from pathlib import Path
from typing import Any

import pytest
from gate_fakes import RUN_ID, ctx, make_world
from pydantic import JsonValue

from sink_support import heartbeat, make_writer, run_created

sys.path.insert(0, str(Path(__file__).parent / "audit"))
from test_export_gate import World, rules  # noqa: E402

from sentinel.audit import export_gate, replay, verify  # noqa: E402
from sentinel.audit.depth import (  # noqa: E402
    EVENT_ENVELOPE_LEVELS,
    MAX_DATA_FIELD_DEPTH,
    MAX_EVENT_LINE_DEPTH,
    nests_within,
)
from sentinel.audit.replay import replay_trace  # noqa: E402
from sentinel.audit.safeio import depth_ok, strict_loads  # noqa: E402
from sentinel.audit.verify import VerifyResult, verify_trace_result  # noqa: E402
from sentinel.domain.actions import CodeAction, ToolName  # noqa: E402
from sentinel.domain.common import (  # noqa: E402
    Actor,
    ContractModel,
    Requester,
    canonical_json_bytes,
    new_ulid,
)
from sentinel.domain.events import (  # noqa: E402
    EVENT_PAYLOADS,
    EventDraft,
    EventScope,
    EventType,
    ManagerAdmittedData,
    ToolRequestedData,
)
from sentinel.domain.policy import GateRequest, GateStage  # noqa: E402
from sentinel.domain.run import Outcome, RunState  # noqa: E402
from sentinel.domain.tools import TOOL_INPUTS  # noqa: E402
from sentinel.domain.triage import TriageResult  # noqa: E402
from sentinel.policy.redactor import Redactor  # noqa: E402
from sentinel.storage.layout import StorageLayout  # noqa: E402
from sentinel.tools.gate import CallStatus, ModelToolCall  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
#: What `tool.requested` records in place of arguments that nest too deep: constants only.
MARKER = {
    "sentinel_marker": "arguments_not_recorded",
    "reason": "nested_too_deep",
    "max_depth": MAX_DATA_FIELD_DEPTH,
}
MARKER_SUMMARY = (
    f"model requested repo_read: arguments not recorded (nested deeper than "
    f"{MAX_DATA_FIELD_DEPTH} levels)"
)
SCHEMA_ERROR = "Invalid arguments: path: Input should be a valid string"
REPO = "roombook-s01"


def nest(depth: int, *, leaf: Any = "x", key: str = "n") -> Any:
    """A value of exactly `depth` nested containers, dicts and lists in turn."""
    node = leaf
    for level in range(depth):
        node = [node] if level % 2 else {key: node}
    return node


def arguments_of_depth(depth: int, **kw: Any) -> dict[str, Any]:
    """Tool arguments whose own object nests exactly `depth` levels."""
    return {"path": nest(depth - 1, **kw)}


def data_for_line_depth(depth: int) -> dict[str, Any]:
    """Event `data` whose event line nests exactly `depth` levels (the event and `data` are two)."""
    return {"d": nest(depth - EVENT_ENVELOPE_LEVELS)}


def admitted(run_id: str) -> EventDraft:
    """The run's repository at a code-written position, as in a real run (F-22)."""
    data = ManagerAdmittedData(repo_id=REPO, active_runs=1, concurrency_limit=1)
    return EventDraft(
        scope=EventScope.RUN, run_id=run_id, type=EventType.MANAGER_ADMITTED,
        state=RunState.QUEUED, actor=Actor.SYSTEM, summary="manager: admitted",
        data=data.model_dump(mode="json"))  # fmt: skip


class Rig:
    """The real ToolGate writing through the real EventWriter, with the production redactor on
    both passes, into the export-gate tests' throwaway data directory."""

    def __init__(self, base: Path, *, run_id: str = RUN_ID, gate: bool = True) -> None:
        self.run_id = run_id
        self.export_world = World(base / "world")
        redactor = Redactor([])
        self.writer = make_writer(
            self.export_world.data,
            self.export_world.key,
            redactor=lambda text: redactor.redact(text).text,
            untrusted_redactor=lambda text: redactor.redact_untrusted(text).text,
        )
        self.path = StorageLayout(self.export_world.data).run_trace_path(run_id)
        assert self.writer.write(run_created(run_id)).persisted
        assert self.writer.write(admitted(run_id)).persisted
        if gate:
            self.world = make_world(base / "gate")
            self.world.gate._events = self.writer  # type: ignore[attr-defined]

    def call(self, name: str, arguments: Any) -> Any:
        return self.world.gate.run_model_turn(ctx(), [ModelToolCall(name, arguments, "tu_1")])

    def finish(self) -> None:
        """The trace is still writable, and it closes."""
        assert self.writer.write(heartbeat(self.run_id)).persisted
        assert self.writer.close_run(self.run_id, Outcome.NO_ACTION).persisted
        self.writer.close()

    def lines(self) -> list[str]:
        return self.path.read_text("utf-8").splitlines()

    def events(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.lines()]

    def types(self) -> list[str]:
        return [event["type"] for event in self.events()]

    def of_type(self, kind: str) -> list[dict[str, Any]]:
        return [event for event in self.events() if event["type"] == kind]

    def verify(self) -> VerifyResult:
        return verify_trace_result(self.export_world.settings, self.run_id)

    def replay(self) -> int:
        with contextlib.redirect_stdout(io.StringIO()):
            return replay_trace(self.path, self.export_world.settings)

    def assert_readable(self, *, export: bool = True) -> None:
        """Keyed verify passes with no finding, replay renders it, every reader's own parser
        takes every line and (unless `export` is off, to keep the run short) the export gate
        allows it."""
        verdict = self.verify()
        assert (verdict.verdict, verdict.exit_code, verdict.findings) == ("PASS", 0, ())
        assert self.replay() == 0
        for line in self.lines():
            for limit in (verify._MAX_JSON_DEPTH, replay.MAX_JSON_DEPTH,
                          export_gate._MAX_JSON_DEPTH):  # fmt: skip
                strict_loads(line, max_depth=limit)  # each reader's own parser and limit
        if export:
            exported = self.export_world.export(self.path, f"traces/{self.run_id}.jsonl")
            assert exported.allowed, rules(exported)


# --- the reproduction: an over-deep model call ---------------------------------------------------


# 31: the first depth that broke `verify` and `replay`; 65: past the export gate's limit; 199
# and 250: where the writer could no longer read its own last line (the trace stopped taking
# events). 250 is still an argument object the contract can represent.
@pytest.mark.parametrize("depth", [MAX_DATA_FIELD_DEPTH + 1, 40, 65, 199, 250])
def test_an_over_deep_model_call_is_refused_and_its_trace_verifies_replays_and_exports(
    tmp_path: Path, depth: int
) -> None:
    rig = Rig(tmp_path)
    turn = rig.call("repo_read", arguments_of_depth(depth))
    call = turn.calls[0]
    # Refused as input, as before: the schema error goes back to the model, the run goes on,
    # nothing is counted and nothing ran.
    assert call.status is CallStatus.REFUSED_INPUT and turn.end_run is None
    assert call.model_text == SCHEMA_ERROR and call.is_error
    assert rig.world.hooks.deny_count == 0
    assert rig.world.tools[ToolName.REPO_READ].calls == []
    rig.finish()
    # The defect: before F-25 this was DEFECT (`gap`, `malformed`), replay exit 2.
    rig.assert_readable()
    assert rig.types() == [
        "run.created", "manager.admitted", "tool.requested", "policy.decision", "tool.failed",
        "heartbeat", "trace.closed",
    ]  # fmt: skip
    request = rig.of_type("tool.requested")[0]
    assert request["data"]["arguments"] == MARKER and request["summary"] == MARKER_SUMMARY
    assert rig.of_type("policy.decision")[0]["data"]["decision"] == "ALLOW"
    assert rig.of_type("tool.failed")[0]["data"]["result_class"] == "recoverable_error"


@pytest.mark.parametrize("depth", [1, 2, MAX_DATA_FIELD_DEPTH - 1, MAX_DATA_FIELD_DEPTH])
def test_arguments_up_to_the_limit_are_recorded_as_the_model_sent_them(
    tmp_path: Path, depth: int
) -> None:
    rig = Rig(tmp_path)
    arguments = arguments_of_depth(depth)
    turn = rig.call("repo_read", arguments)
    # depth 1 is a valid call (`{"path": "x"}`); every deeper one breaks the schema
    expected = CallStatus.EXECUTED if depth == 1 else CallStatus.REFUSED_INPUT
    assert turn.calls[0].status is expected and turn.end_run is None
    rig.finish()
    request = rig.of_type("tool.requested")[0]
    assert request["data"]["arguments"] == arguments
    assert request["summary"] == "model requested repo_read"
    # The envelope is two levels: the event object and its `data` object.
    line = rig.lines()[2]
    assert depth_ok(line, depth + EVENT_ENVELOPE_LEVELS)
    assert not depth_ok(line, depth + EVENT_ENVELOPE_LEVELS - 1)
    rig.assert_readable(export=depth == MAX_DATA_FIELD_DEPTH)


def test_the_limit_is_exact_one_level_more_is_replaced(tmp_path: Path) -> None:
    at = Rig(tmp_path / "at")
    at.call("repo_read", arguments_of_depth(MAX_DATA_FIELD_DEPTH))
    at.finish()
    line = at.lines()[2]
    # At the limit the line is exactly as deep as the readers accept, and it is read.
    assert depth_ok(line, MAX_EVENT_LINE_DEPTH) and not depth_ok(line, MAX_EVENT_LINE_DEPTH - 1)
    assert at.of_type("tool.requested")[0]["data"]["arguments"] != MARKER
    at.assert_readable()
    over = Rig(tmp_path / "over")
    over.call("repo_read", arguments_of_depth(MAX_DATA_FIELD_DEPTH + 1))
    over.finish()
    assert over.of_type("tool.requested")[0]["data"]["arguments"] == MARKER
    over.assert_readable()


# --- the marker ----------------------------------------------------------------------------------


def test_the_marker_is_code_written_and_holds_no_model_text(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    arguments = {"zqtopzq": nest(60, leaf="zqleafzq", key="zqkeyzq"), "zqsecondzq": 7}
    rig.call("repo_read", arguments)
    rig.finish()
    request = rig.of_type("tool.requested")[0]
    assert request["data"] == {
        "requester": "model",
        "action": "repo_read",
        "arguments": MARKER,
        "tool_use_id": "tu_1",
    }
    assert request["actor"] == "agent" and request["summary"] == MARKER_SUMMARY
    assert nests_within(request["data"]["arguments"], 1)
    # Nothing of the nested arguments is anywhere in the trace; the top-level names are where
    # they were before (the decision's `model_supplied`), never in the request's own line.
    text = rig.path.read_text("utf-8")
    assert "zqleafzq" not in text and "zqkeyzq" not in text
    line = rig.lines()[2]
    assert "zqtopzq" not in line and "zqsecondzq" not in line
    decision = rig.of_type("policy.decision")[0]["data"]
    assert sorted(decision["model_supplied"]) == ["zqsecondzq", "zqtopzq"]
    rig.assert_readable()


def test_arguments_that_only_look_like_the_marker_are_told_apart_by_the_summary(
    tmp_path: Path,
) -> None:
    rig = Rig(tmp_path)
    turn = rig.call("repo_read", dict(MARKER))
    assert turn.calls[0].status is CallStatus.REFUSED_INPUT
    rig.finish()
    request = rig.of_type("tool.requested")[0]
    # The model's own shallow arguments, recorded as sent: the code-written summary has no
    # "arguments not recorded", and the decision lists the names as model-supplied.
    assert request["data"]["arguments"] == MARKER
    assert request["summary"] == "model requested repo_read"
    assert sorted(rig.of_type("policy.decision")[0]["data"]["model_supplied"]) == sorted(MARKER)
    rig.assert_readable(export=False)


# --- nothing is weakened: decided and counted as before ------------------------------------------

#: (tool, arguments without the junk, status, deciding rules, counted DENYs).
TWINS = [
    # A schema error: the tool's own error, returned to the model, never counted (03 §5).
    ("repo_read", {"path": "roombook/reservations.py"}, CallStatus.REFUSED_INPUT, None, 0),
    # A rule's DENY comes before the schema error and is counted (L28): POL-03.
    ("repo_read", {"path": ".env"}, CallStatus.DENIED, ["POL-03"], 1),
    # A tool that does not exist: POL-01, counted (D14b; 14 L208 (6)).
    ("no_such_tool", {"a": 1}, CallStatus.DENIED, ["POL-01"], 1),
]


def _decided(world: Any, turn: Any) -> tuple[Any, ...]:
    call = turn.calls[0]
    return (
        call.status,
        turn.end_run,
        call.model_text,
        [(d.decision, d.stage, sorted(d.deciding_rule_ids), d.counted, sorted(d.model_supplied))
         for d in call.decisions],
        world.hooks.deny_count,
        [tool.calls for tool in world.tools.values()],
    )  # fmt: skip


@pytest.mark.parametrize(("name", "base", "status", "deciding", "counted"), TWINS)
def test_an_over_deep_call_is_decided_and_counted_exactly_as_its_shallow_twin(
    tmp_path: Path, name: str, base: dict[str, Any], status: CallStatus,
    deciding: list[str] | None, counted: int,
) -> None:  # fmt: skip
    """The same call with a shallow extra argument and with an over-deep one: the same status,
    decisions, rule IDs, counting and model text, and the same event types in the same order."""
    seen = []
    for label, junk in (("shallow", {"a": 1}), ("deep", nest(60))):
        world = make_world(tmp_path / label)
        turn = world.gate.run_model_turn(
            ctx(), [ModelToolCall(name, {**base, "junk": junk}, "tu_1")]
        )
        seen.append((_decided(world, turn), world.sink.types()))
        call = turn.calls[0]
        assert call.status is status and world.hooks.deny_count == counted
        if deciding is not None:
            assert sorted(call.decisions[0].deciding_rule_ids) == deciding
            assert call.decisions[0].counted
    assert seen[0] == seen[1]


@pytest.mark.parametrize(("name", "base", "status", "deciding", "counted"), TWINS)
def test_every_kind_of_over_deep_call_leaves_a_readable_trace(
    tmp_path: Path, name: str, base: dict[str, Any], status: CallStatus,
    deciding: list[str] | None, counted: int,
) -> None:  # fmt: skip
    rig = Rig(tmp_path)
    turn = rig.call(name, {**base, "junk": nest(60)})
    assert turn.calls[0].status is status and rig.world.hooks.deny_count == counted
    rig.finish()
    assert rig.of_type("tool.requested")[0]["data"]["arguments"] == MARKER
    assert len(rig.of_type("flag.raised")) == counted
    rig.assert_readable()


class _FreeFormInput(ContractModel):
    """A tool input that would accept nested JSON (no real tool has one)."""

    path: str
    extra: JsonValue = None


def test_a_call_whose_arguments_were_not_recorded_never_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No input schema accepts deep JSON today. If one did, a call whose arguments are not in
    the trace would still not run: what is not logged is not executed."""
    monkeypatch.setitem(TOOL_INPUTS, (RunState.REPRODUCING, ToolName.REPO_READ), _FreeFormInput)
    world = make_world(tmp_path)
    tool = world.tools[ToolName.REPO_READ]
    path = "roombook/reservations.py"
    # The whole arguments object nests exactly the limit: recorded as sent, and it runs.
    within = {"path": path, "extra": nest(MAX_DATA_FIELD_DEPTH - 1)}
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall("repo_read", within, "tu_1")])
    assert turn.calls[0].status is CallStatus.EXECUTED and len(tool.calls) == 1
    assert world.sink.drafts[0].data["arguments"] == within
    # One level more: the schema would accept it, the gate does not run it.
    over = {"path": path, "extra": nest(MAX_DATA_FIELD_DEPTH)}
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall("repo_read", over, "tu_2")])
    call = turn.calls[0]
    assert call.status is CallStatus.REFUSED_INPUT and turn.end_run is None
    assert call.model_text == (
        f"Invalid arguments: nested deeper than {MAX_DATA_FIELD_DEPTH} levels."
    )
    assert len(tool.calls) == 1 and tool.prepare_calls == 0 and world.hooks.deny_count == 0
    assert world.sink.types()[-3:] == ["tool.requested", "policy.decision", "tool.failed"]
    assert world.sink.drafts[-3].data["arguments"] == MARKER


@pytest.mark.parametrize("depth", [300, 1000])
def test_arguments_the_contract_cannot_represent_stop_the_run_unlogged_as_before(
    tmp_path: Path, depth: int
) -> None:
    """Unchanged by F-25 (it passes before and after): from about 256 levels the request
    cannot be built, nothing of the call is logged and the run stops ERROR, fail closed."""
    rig = Rig(tmp_path)
    turn = rig.call("repo_read", arguments_of_depth(depth))
    assert turn.calls[0].status is CallStatus.STOPPED and turn.end_run is Outcome.ERROR
    assert turn.calls[0].model_text == "Not executed: malformed call."
    rig.finish()
    assert rig.types() == ["run.created", "manager.admitted", "heartbeat", "trace.closed"]
    rig.assert_readable(export=False)


# --- the writer's last check ---------------------------------------------------------------------


# 201 and 250: before F-25 the writer wrote such a line and then could not read it again.
@pytest.mark.parametrize("depth", [MAX_EVENT_LINE_DEPTH + 1, 64, 65, 150, 201, 250])
def test_the_writer_refuses_a_line_the_readers_could_not_read(tmp_path: Path, depth: int) -> None:
    rig = Rig(tmp_path, run_id=new_ulid(), gate=False)
    at = rig.writer.write(heartbeat(rig.run_id, data=data_for_line_depth(MAX_EVENT_LINE_DEPTH)))
    assert at.persisted
    before = rig.path.read_bytes()
    refused = rig.writer.write(heartbeat(rig.run_id, data=data_for_line_depth(depth)))
    assert not refused.persisted and refused.error_class == "too_deep"
    assert refused.seq is None and refused.hash is None
    assert rig.path.read_bytes() == before  # nothing was appended
    after = rig.writer.write(heartbeat(rig.run_id))
    assert after.persisted and after.seq == at.seq + 1  # no gap: the trace stays writable
    rig.finish()
    line = rig.lines()[2]
    assert depth_ok(line, MAX_EVENT_LINE_DEPTH) and not depth_ok(line, MAX_EVENT_LINE_DEPTH - 1)
    rig.assert_readable(export=depth == MAX_EVENT_LINE_DEPTH + 1)


def test_a_code_started_request_with_over_deep_arguments_fails_closed(tmp_path: Path) -> None:
    """Only a model's arguments are replaced. Code builds its own arguments, flat; were they
    ever too deep, the writer refuses the request and the gate fails closed at step 1: the
    action does not run, the run ends ERROR, and the refusal is in a trace that verifies."""
    rig = Rig(tmp_path)
    ran: list[Any] = []
    request = GateRequest(
        run_id=RUN_ID,
        state=RunState.FIXING,
        requester=Requester.CODE,
        action=CodeAction.WORKSPACE_DIFF,
        arguments={"named_paths": [], "deep": nest(MAX_DATA_FIELD_DEPTH)},
    )
    outcome = rig.world.gate.run_code_action(request, ran.append)
    assert not outcome.executed and outcome.end_run is Outcome.ERROR and ran == []
    decision = outcome.decisions[0]
    assert decision.stage is GateStage.REQUEST_LOG and decision.deciding_rule_ids == {"POL-18"}
    assert not decision.counted
    rig.finish()
    assert rig.types() == [
        "run.created", "manager.admitted", "policy.decision", "heartbeat", "trace.closed",
    ]  # fmt: skip
    rig.assert_readable(export=False)


@pytest.mark.parametrize("depth", [250, 2000])
def test_a_blob_that_holds_deeply_nested_json_stops_no_reader(tmp_path: Path, depth: int) -> None:
    """Unchanged by F-25 (it passes before and after). The model's whole output, its tool
    arguments included, is stored as a blob and referenced by hash. No reader applies the
    line limit to a blob: verify compares its hash, replay never opens it, and the export
    gate scans it at any depth."""
    world = World(tmp_path)
    block = {"type": "tool_use", "id": "tu_1", "name": "repo_read", "input": {"path": nest(depth)}}
    body = canonical_json_bytes({"content": [block]}).decode("utf-8")
    path, run_id, writer = world.trace(blobs=[body], close=Outcome.NO_ACTION)
    writer.close()
    verdict = verify_trace_result(world.settings, run_id)
    assert (verdict.verdict, verdict.exit_code, verdict.findings) == ("PASS", 0, ())
    with contextlib.redirect_stdout(io.StringIO()):
        assert replay_trace(path, world.settings) == 0
    exported = world.export(path, f"traces/{run_id}.jsonl")
    assert exported.allowed, rules(exported)


# --- property: what the writer takes, the readers read -------------------------------------------

_TEXTS = ("plain", "{[", "]}", 'q"uote', "back\\slash", '\\"', "[[[[[[[[", "}}}}", "é{")


def _tree(rng: random.Random, depth: int, width: int) -> Any:
    """A value whose deepest path has exactly `depth` containers, with `width` entries per
    container; the side branches are at most two levels deep, so the value stays small. Keys
    and leaves hold brackets, quotes and backslashes, which no depth count may take for
    structure."""
    if depth == 0:
        return rng.choice([*_TEXTS, 0, 1.5, True, None])
    spine = rng.randrange(width)
    children = [
        _tree(rng, depth - 1 if index == spine else rng.randrange(min(depth, 3)), width)
        for index in range(width)
    ]
    if rng.random() < 0.5:
        return children
    return {f"{rng.choice(_TEXTS)}{index}": child for index, child in enumerate(children)}


def test_what_the_writer_takes_verify_replay_and_the_export_gate_read(tmp_path: Path) -> None:
    rng = random.Random(25)
    rig = Rig(tmp_path, run_id=new_ulid(), gate=False)
    taken = refused = 0
    for depth in range(0, 41):
        for width in (1, 2, 3):
            data = {"d": _tree(rng, depth, width)}
            # The readers' own count, on the text of an object that stands for the event.
            text = canonical_json_bytes({"data": data}).decode("utf-8")
            fits = depth_ok(text, MAX_EVENT_LINE_DEPTH)
            assert fits == (depth + EVENT_ENVELOPE_LEVELS <= MAX_EVENT_LINE_DEPTH)
            assert fits == nests_within({"data": data}, MAX_EVENT_LINE_DEPTH)
            result = rig.writer.write(heartbeat(rig.run_id, data=data))
            assert result.persisted is fits, (depth, width, result.error_class)
            if fits:
                taken += 1
            else:
                refused += 1
                assert result.error_class == "too_deep"
    assert taken == 3 * (MAX_EVENT_LINE_DEPTH - EVENT_ENVELOPE_LEVELS + 1) and refused > 0
    rig.finish()
    assert len(rig.lines()) == taken + 4  # created, admitted, the events, heartbeat, closed
    rig.assert_readable()


@pytest.mark.parametrize("shape", ["dicts", "lists", "mixed"])
def test_nests_within_counts_as_the_readers_count_brackets(shape: str) -> None:
    for depth in range(0, 70):
        value: Any = 'a "quoted" {[ leaf'
        for level in range(depth):
            as_list = shape == "lists" or (shape == "mixed" and level % 2)
            value = [value, level] if as_list else {"k]": value, "s": "}{"}
        text = canonical_json_bytes(value).decode("utf-8")
        for limit in (0, 1, 2, 29, 30, 31, 32, 33, 64, 65):
            assert nests_within(value, limit) is depth_ok(text, limit), (depth, limit)
    assert nests_within((1, [2, (3,)]), 3) and not nests_within((1, [2, (3,)]), 2)


# --- one limit, in one place ---------------------------------------------------------------------


def test_the_write_side_limit_is_the_lowest_limit_of_the_readers() -> None:
    """Fails when one side changes alone: a reader's limit lowered below the writer's, or the
    writer's raised above a reader's."""
    readers = {
        "verify": verify._MAX_JSON_DEPTH,
        "replay": replay.MAX_JSON_DEPTH,
        "export gate": export_gate._MAX_JSON_DEPTH,
    }
    assert min(readers.values()) == MAX_EVENT_LINE_DEPTH, readers
    assert MAX_DATA_FIELD_DEPTH == MAX_EVENT_LINE_DEPTH - EVENT_ENVELOPE_LEVELS
    # `arguments` is a field of `data`: its envelope is the event and `data`, nothing more.
    request = ToolRequestedData(requester="model", action="repo_read", arguments={})
    event = {"data": request.model_dump(mode="json")}
    assert nests_within(event, EVENT_ENVELOPE_LEVELS + 1)
    assert not nests_within(event, EVENT_ENVELOPE_LEVELS)


def _static_depth(schema: Any, defs: dict[str, Any], seen: frozenset[str]) -> tuple[int, int]:
    """(deepest nesting a value of this JSON schema can have, free-form nodes in it)."""
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        if name in seen:
            return 0, 1  # a recursive model nests without bound
        return _static_depth(defs[name], defs, seen | {name})
    best = free = 0
    for key in ("anyOf", "oneOf", "allOf"):
        for sub in schema.get(key, ()):
            depth, more = _static_depth(sub, defs, seen)
            best, free = max(best, depth), free + more
    kind = schema.get("type")
    if kind == "object" or "properties" in schema:
        inner = 0
        subs = list(schema.get("properties", {}).values())
        extra = schema.get("additionalProperties", False)
        if isinstance(extra, dict) and extra:
            subs.append(extra)
        elif extra is not False:
            free += 1
        for sub in subs:
            depth, more = _static_depth(sub, defs, seen)
            inner, free = max(inner, depth), free + more
        best = max(best, 1 + inner)
    elif kind == "array":
        inner = 0
        items = schema.get("items")
        subs = list(schema.get("prefixItems", ()))
        if isinstance(items, dict) and items:
            subs.append(items)
        elif not subs:
            free += 1
        for sub in subs:
            depth, more = _static_depth(sub, defs, seen)
            inner, free = max(inner, depth), free + more
        best = max(best, 1 + inner)
    elif kind is None and not {"anyOf", "oneOf", "allOf", "enum", "const"} & set(schema):
        free += 1
    return best, free


def _depth_of(model: type[ContractModel]) -> tuple[int, int]:
    schema = model.model_json_schema(mode="serialization")
    return _static_depth(schema, schema.get("$defs", {}), frozenset())


def test_only_the_models_tool_arguments_can_nest_without_bound() -> None:
    """Every other place where model or report text reaches an event has a fixed shape: tool
    results, decisions, flags, evidence, the validated triage answer, intake refusals. So no
    other event can reach the writer's limit by what a model or a report says."""
    for event_type, model in EVENT_PAYLOADS.items():
        depth, free = _depth_of(model)
        if model is ToolRequestedData:
            assert free == 1, "arguments is the one free-form field"
            continue
        assert free == 0, event_type
        # the payload is the `data` object: the event object is one more level
        assert depth + 1 <= MAX_EVENT_LINE_DEPTH, event_type
    # `triage.result` has no payload model: its `result` is the validated answer's dump.
    depth, free = _depth_of(TriageResult)
    assert free == 0 and depth + EVENT_ENVELOPE_LEVELS <= MAX_EVENT_LINE_DEPTH
    # No tool input comes near the limit, so no valid call is ever replaced by the marker.
    for key, tool_input in TOOL_INPUTS.items():
        depth, free = _depth_of(tool_input)
        assert free == 0 and depth <= MAX_DATA_FIELD_DEPTH, key


# --- traces written before F-25 ------------------------------------------------------------------

_COMMITTED = [
    *sorted((ROOT / "traces" / "live").glob("*.jsonl"))[:3],
    *sorted((ROOT / "traces" / "github").glob("*.jsonl"))[:2],
]


@pytest.mark.parametrize("path", _COMMITTED, ids=lambda path: path.stem)
def test_committed_traces_still_read_and_fit_the_limit(tmp_path: Path, path: Path) -> None:
    """A trace written before F-25: `replay` still reads it without the key (the judge's
    path), the keyed verifier's parser takes every line, and every line is one the writer's
    new check accepts."""
    world = World(tmp_path)
    with contextlib.redirect_stdout(io.StringIO()):
        assert replay_trace(path, world.settings, no_key=True) == 0
    lines = path.read_text("utf-8").splitlines()
    assert lines
    for line in lines:
        doc = strict_loads(line, max_depth=verify._MAX_JSON_DEPTH)
        assert nests_within(doc, MAX_EVENT_LINE_DEPTH)
        assert doc["type"] != "tool.requested" or "sentinel_marker" not in doc["data"]["arguments"]
    # The structure-only verify, in a throwaway data directory: the run's anchor row and its
    # blobs are not here, and nothing else is found (no `malformed`, no `gap`, no chain break).
    result = verify_trace_result(world.settings, path.stem, no_key=True, trace_file=path)
    assert {cls for cls, _seq, _msg in result.findings} <= {"anchor", "blob"}


def test_the_committed_traces_are_there() -> None:
    assert len(_COMMITTED) == 5
