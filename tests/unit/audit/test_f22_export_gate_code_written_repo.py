# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""F-22: the POL-27 export gate takes a run's repository only from code-written events.

Before F-22 any `repo_id` in any event satisfied the gate's "this trace names a repository"
condition: the model's triage answer, a model's tool arguments, an event with actor `agent`.
Now a run trace must name its repository at a position that only SENTINEL's code writes, with
actor `system`, always from the run's bound repository:

- `manager.queued`, `manager.admitted` and `manager.duplicate`: the top-level `data.repo_id`;
- the orchestrator's own `prepare_from_revision` request (`tool.requested`, requester `code`):
  `data.arguments.repo_id`.

None of them present: `trace:no-repo-id`. Two that disagree, or one without an ID beside one
with it: `trace:repo-ids-disagree`. Every `repo_id` anywhere is still checked against the
allowlist, as before. The new rule only refuses more: a test compares it with the rule of
before on every sequence of up to three events from a vocabulary of event shapes.

Traces are written by the real EventWriter under a throwaway key (the helpers of
`test_export_gate.py` and `test_export_gate_repo_source.py`). No credential-shaped string is
committed (CL rule 2)."""

from __future__ import annotations

import itertools
import json
import shutil
import sys
import tomllib
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_export_gate import World, checked, nothing_new, recorded_text, rules, shown
from test_export_gate_repo_source import (
    FOREIGN,
    OTHER,
    REPO,
    Drafts,
    admitted,
    duplicate_data,
    event,
    outcome,
    prepare_request,
    queued,
    transition,
    triage_result,
    write_run,
)

from sentinel.audit import export_gate as gate
from sentinel.audit.export_gate import ExportVerdict
from sentinel.domain.common import Actor
from sentinel.domain.events import EventDraft, EventType, ToolRequestedData
from sentinel.domain.policy import UnknownTool
from sentinel.domain.run import Outcome, ReasonCode, RunState

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "adversarial" / "redteam" / "rec"))
import rec_export_support  # noqa: E402

needs_gitleaks = pytest.mark.skipif(
    shutil.which("gitleaks") is None, reason="gitleaks binary not installed"
)

REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


# --- Events and runs ----------------------------------------------------------------------------------


def as_actor(draft: EventDraft, actor: Actor) -> EventDraft:
    """The same event attributed to another actor."""
    return event(draft.type, draft.state, dict(draft.data), actor)


def tool_request(
    repo: str,
    *,
    action: Any = "prepare_from_revision",
    requester: str = "code",
    actor: Actor = Actor.SYSTEM,
    state: RunState = RunState.REPRODUCING,
) -> EventDraft:
    """`tool.requested` with a `repo_id` argument. The defaults are the orchestrator's own
    request to prepare the run's repository; the ToolGate writes a model's tool call with
    requester `model` and actor `agent`."""
    data = ToolRequestedData(requester=requester, action=action,
                             arguments={"repo_id": repo, "revision": None})
    return event(EventType.TOOL_REQUESTED, state, data.model_dump(mode="json"), actor)


def triage_run(
    world: World, first: Drafts = (), *, answer: str | None = None, at_triage: Drafts = ()
) -> tuple[Path, str]:
    """A run that ended at triage (QUEUED, TRIAGING, ENDED; NO_ACTION ST-01). `first` are the
    events before triage (the run manager's, in a real run), `at_triage` further events of the
    TRIAGING state, and `answer` is the `repo_id` of the model's triage answer."""
    drafts = [
        *first,
        transition(RunState.QUEUED, RunState.TRIAGING),
        *at_triage,
        triage_result(answer),
        transition(RunState.TRIAGING, RunState.ENDED),
        outcome(Outcome.NO_ACTION, ReasonCode.ST_01),
    ]
    return write_run(world, drafts, Outcome.NO_ACTION)


def prepared_run(world: World, first: Drafts, prepared: str) -> tuple[Path, str]:
    """A run that reached REPRODUCING and asked for the repository `prepared`."""
    drafts = [
        *first,
        transition(RunState.QUEUED, RunState.TRIAGING),
        triage_result(prepared),
        transition(RunState.TRIAGING, RunState.REPRODUCING),
        prepare_request(prepared),
        transition(RunState.REPRODUCING, RunState.ENDED),
        outcome(Outcome.ESCALATED, ReasonCode.ST_06),
    ]
    return write_run(world, drafts, Outcome.ESCALATED)


def export(world: World, path: Path, run_id: str) -> ExportVerdict:
    return world.export(path, f"traces/{run_id}.jsonl")


# --- Code-written sources that disagree are refused -------------------------------------------


@needs_gitleaks
def test_two_manager_events_that_name_different_repositories_are_refused(world: World) -> None:
    """Both IDs are on the allowlist, so only the disagreement refuses. The decision is
    recorded like every other one, and no ID is shown or recorded."""
    path, run_id = triage_run(world, [queued(REPO), admitted(OTHER)])
    verdict = export(world, path, run_id)
    assert not verdict.allowed and rules(verdict) == {"trace:repo-ids-disagree"}
    assert [f.line for f in verdict.findings] == [3]  # `manager.admitted`, the second source
    assert verdict.fallback == 0 and verdict.unrecorded == 0
    assert [(r["verdict"], r["rule"], r["line"]) for r in checked(world)] == [
        ("DENY", "trace:repo-ids-disagree", 3)]
    assert REPO not in shown(verdict) and OTHER not in shown(verdict)
    assert REPO not in recorded_text(world) and OTHER not in recorded_text(world)
    assert nothing_new(world)


@needs_gitleaks
def test_a_prepared_repository_that_is_not_the_managers_is_refused(world: World) -> None:
    """The run manager bound one repository and the orchestrator asked for another."""
    path, run_id = prepared_run(world, [queued(REPO), admitted(REPO)], prepared=OTHER)
    verdict = export(world, path, run_id)
    assert not verdict.allowed and rules(verdict) == {"trace:repo-ids-disagree"}
    assert nothing_new(world)


@needs_gitleaks
def test_a_disagreement_with_a_repository_off_the_allowlist_keeps_the_allowlist_rule(
    world: World,
) -> None:
    path, run_id = triage_run(world, [queued(REPO), admitted(FOREIGN)])
    assert rules(export(world, path, run_id)) == {"trace:repo-not-allowlisted"}
    assert nothing_new(world)


@needs_gitleaks
@pytest.mark.parametrize("shape", ["null", "old-shaped"])
def test_a_duplicate_event_without_a_repository_beside_a_named_source_is_refused(
    world: World, shape: str
) -> None:
    """A source without an ID beside one with it, written by the real writer: a
    `manager.duplicate` whose `repo_id` is null (the manager's store held no valid ID), or one
    of before F-21 (no `repo_id` field), beside a `manager.admitted` that names a fixture. Only
    the disagreement refuses, at the line of the source that names nothing."""
    data = duplicate_data(None)
    if shape == "old-shaped":
        del data["repo_id"]
    drafts = [
        admitted(REPO),
        event(EventType.MANAGER_DUPLICATE, RunState.QUEUED, data),
        transition(RunState.QUEUED, RunState.ENDED),
        outcome(Outcome.NO_ACTION, ReasonCode.ST_02),
    ]
    path, run_id = write_run(world, drafts, Outcome.NO_ACTION)
    text = path.read_text("utf-8")
    assert text.count('"repo_id":"roombook-s01"') == 1
    assert text.count('"repo_id":null') == (1 if shape == "null" else 0)
    assert text.count('"repo_id"') == (2 if shape == "null" else 1)
    verdict = export(world, path, run_id)
    assert not verdict.allowed and rules(verdict) == {"trace:repo-ids-disagree"}
    assert [f.line for f in verdict.findings] == [3]  # `manager.duplicate`
    assert nothing_new(world)


# --- A repository hint that is not code-written is never enough ------------------------------


def _model_tool_call(repo: str) -> Drafts:
    """A model's tool call, as the ToolGate logs it: the model chose the arguments."""
    return [tool_request(repo, action="repo_read", requester="model", actor=Actor.AGENT,
                         state=RunState.TRIAGING)]


def _model_names_the_code_action(repo: str) -> Drafts:
    """A model's call to a tool named like the code action, as the ToolGate logs it: the action
    is an `UnknownTool` object, never the code action itself (14 L211)."""
    unknown = UnknownTool.of("prepare_from_revision", redact=lambda text: text)
    assert unknown.name == "prepare_from_revision"
    return [tool_request(repo, action=unknown, requester="model", actor=Actor.AGENT,
                         state=RunState.TRIAGING)]


#: Events that name a repository at a position that is NOT a code-written source.
HINTS: dict[str, Callable[[str], Drafts]] = {
    # An event attributed to the model.
    "an event with actor agent": lambda repo: [
        event(EventType.PLAN_UPDATED, RunState.TRIAGING, {"repo_id": repo}, Actor.AGENT)],
    "the arguments of a tool call of the model": _model_tool_call,
    "a tool call of the model that names the code action": _model_names_the_code_action,
    # The run manager's event types under another actor: only `system` writes them.
    "manager.queued with actor agent": lambda repo: [as_actor(queued(repo), Actor.AGENT)],
    "manager.admitted with actor operator": lambda repo: [
        as_actor(admitted(repo), Actor.OPERATOR)],
    # The prepare request's shape with one of its three marks changed.
    "a prepare request with actor agent": lambda repo: [tool_request(repo, actor=Actor.AGENT)],
    "a prepare request of the model": lambda repo: [tool_request(repo, requester="model")],
    "another code action": lambda repo: [tool_request(repo, action="open_pr")],
    # Any other event type or depth, also with actor system.
    "a heartbeat": lambda repo: [
        event(EventType.HEARTBEAT, RunState.TRIAGING, {"repo_id": repo})],
    "a nested repo_id": lambda repo: [
        event(EventType.HEARTBEAT, RunState.TRIAGING,
              {"binding": {"repo_id": repo}, "ids": [{"repo_id": repo}]})],
}


@needs_gitleaks
@pytest.mark.parametrize("name", sorted(HINTS))
def test_a_hint_without_a_code_written_source_is_refused(world: World, name: str) -> None:
    """The hint names an allowlisted repository, so nothing but the missing code-written source
    refuses: a forged repository hint is never enough."""
    path, run_id = triage_run(world, at_triage=HINTS[name](REPO))
    assert '"repo_id":"roombook-s01"' in path.read_text("utf-8")
    verdict = export(world, path, run_id)
    assert not verdict.allowed and rules(verdict) == {"trace:no-repo-id"}, name
    assert nothing_new(world)


@needs_gitleaks
def test_the_triage_answer_of_the_model_alone_is_refused(world: World) -> None:
    """`triage.result` has actor `system`, but `data.result` is the model's answer."""
    path, run_id = triage_run(world, answer=REPO)
    assert '"repo_id":"roombook-s01"' in path.read_text("utf-8")
    verdict = export(world, path, run_id)
    assert not verdict.allowed and rules(verdict) == {"trace:no-repo-id"}
    assert nothing_new(world)


@needs_gitleaks
def test_every_hint_together_is_still_not_a_source(world: World) -> None:
    hints = [draft for name in sorted(HINTS) for draft in HINTS[name](REPO)]
    path, run_id = triage_run(world, answer=REPO, at_triage=hints)
    assert rules(export(world, path, run_id)) == {"trace:no-repo-id"}
    assert nothing_new(world)


@needs_gitleaks
def test_a_hint_neither_adds_to_nor_contradicts_the_code_written_sources(world: World) -> None:
    """Beside the manager's events a hint changes nothing: with the same repository or another
    allowlisted one, the trace is exported as it was before F-22. A hint off the allowlist
    refuses, also as before (every `repo_id` is checked, whoever wrote it)."""
    first = [queued(REPO), admitted(REPO)]
    same, same_id = triage_run(world, first, answer=REPO, at_triage=_model_tool_call(REPO))
    assert export(world, same, same_id).allowed
    other, other_id = triage_run(world, first, at_triage=_model_tool_call(OTHER))
    assert export(world, other, other_id).allowed
    foreign, foreign_id = triage_run(world, first, at_triage=_model_tool_call(FOREIGN))
    assert rules(export(world, foreign, foreign_id)) == {"trace:repo-not-allowlisted"}


# --- The helper traces of the two suites ------------------------------------------------------------


@needs_gitleaks
def test_a_clean_helper_trace_of_either_suite_is_exported(tmp_path: Path) -> None:
    """The trace helpers of the unit tests and of the red-team tests name their repository as a
    real run does (`manager.admitted`). So a clean helper trace is exported, and a test of
    either suite that expects a refusal gets it for the reason it tests, never for a missing
    repository."""
    unit = World(tmp_path / "unit")
    path, run_id, writer = unit.trace()
    writer.close()
    assert path.read_text("utf-8").count('"type":"manager.admitted"') == 1
    verdict = unit.export(path, f"traces/{run_id}.jsonl")
    assert verdict.allowed, verdict.findings
    red = rec_export_support.World(tmp_path / "redteam")
    path, run_id = red.trace()
    assert path.read_text("utf-8").count('"type":"manager.admitted"') == 1
    verdict = red.export(path, f"traces/{run_id}.jsonl")
    assert verdict.allowed, verdict.findings


# --- The rule itself, also on shapes the writer never produces ---------------------------------


def _findings(events: list[Any], *, system: bool = False, h3: str | None = None) -> list[str]:
    found: list[gate.ExportFinding] = []
    settings = SimpleNamespace(github=SimpleNamespace(repo_id=h3))
    gate._repo_ids(gate._Item(1, b""), events, system, settings, found)
    return [f.rule for f in found]


def _raw(kind: Any, data: Any, actor: Any = "system") -> dict[str, Any]:
    return {"type": kind, "actor": actor, "scope": "run", "data": data}


_PREPARE: dict[str, Any] = {
    "requester": "code",
    "action": "prepare_from_revision",
    "arguments": {"repo_id": REPO, "revision": None},
}
#: `manager.duplicate` as written before F-21: four fields, no `repo_id`.
_OLD_DUPLICATE: dict[str, Any] = {
    "first_work_item_id": "01ARZ3NDEKTSV4RRFFQ69G5FAV",
    "first_run_id": "01ARZ3NDEKTSV4RRFFQ69G5FAW",
    "dedupe_sha256": "0" * 64,
    "duplicate_record": 1,
}


def test_the_code_written_positions_are_an_explicit_list() -> None:
    source = gate._code_written_repo_id
    assert gate._REPO_SOURCE_TYPES == {"manager.queued", "manager.admitted", "manager.duplicate"}
    for kind in sorted(gate._REPO_SOURCE_TYPES):
        assert source(_raw(kind, {"repo_id": REPO})) == (True, REPO), kind
    assert source(_raw("tool.requested", _PREPARE)) == (True, REPO)
    # Every other event type is no source, whatever it carries and whoever wrote it.
    for kind in ("manager.rejected", "manager.skipped", "manager.recovered", "heartbeat",
                 "run.created", "triage.result", "intake.received", "plan.updated",
                 "report.written", "policy.decision", "tool.finished", "Manager.Queued",
                 "manager.queued ", ["manager.queued"], None):
        assert source(_raw(kind, {"repo_id": REPO})) == (False, None), kind
    # Only actor `system` writes a source.
    for actor in ("agent", "policy", "operator", "System", "", None, ["system"]):
        for kind in sorted(gate._REPO_SOURCE_TYPES):
            assert source(_raw(kind, {"repo_id": REPO}, actor)) == (False, None), (kind, actor)
        assert source(_raw("tool.requested", _PREPARE, actor)) == (False, None), actor
    # A tool request is a source only as the code's own request to prepare the repository.
    unknown = UnknownTool.of("prepare_from_revision", redact=lambda text: text)
    for change in ({"requester": "model"}, {"requester": None}, {"action": "prepare_from_tree"},
                   {"action": "open_pr"}, {"action": None},
                   {"action": unknown.model_dump(mode="json")}):
        assert source(_raw("tool.requested", {**_PREPARE, **change})) == (False, None), change
    # Each source carries its ID at one position only.
    assert source(_raw("tool.requested", {**_PREPARE, "arguments": {}, "repo_id": REPO})) == (
        True, None)
    assert source(_raw("manager.queued", {"arguments": {"repo_id": REPO}})) == (True, None)
    for odd in (None, "manager.queued", [], 7):
        assert source(odd) == (False, None)


def test_a_duplicate_is_a_source_only_with_its_own_repository() -> None:
    """`manager.duplicate` names the duplicate's own repository since F-21. An event written
    before has no `repo_id`: it is a source that names nothing, so the trace is refused as it
    always was."""
    new = {**_OLD_DUPLICATE, "repo_id": REPO}
    assert _findings([_raw("manager.duplicate", new)]) == []
    assert _findings([_raw("manager.duplicate", _OLD_DUPLICATE)]) == ["trace:no-repo-id"]
    assert _findings([_raw("manager.duplicate", {**new, "repo_id": None})]) == [
        "trace:no-repo-id"]
    assert _findings([_raw("manager.duplicate", new, "agent")]) == ["trace:no-repo-id"]
    assert _findings([_raw("manager.duplicate", {**new, "repo_id": FOREIGN})]) == [
        "trace:repo-not-allowlisted"]
    assert _findings([_raw("manager.duplicate", {**new, "repo_id": "sandbox"})],
                     h3="sandbox") == []
    # The first delivery's IDs in the event are IDs, never a repository.
    assert _findings([_raw("manager.duplicate", new),
                      _raw("manager.queued", {"repo_id": OTHER})]) == ["trace:repo-ids-disagree"]


def test_a_source_without_an_id_never_passes() -> None:
    """The writer cannot produce most of these (the payload models require a `repo_id`, except
    `manager.duplicate`); the rule still fails closed on them."""
    named = _raw("manager.admitted", {"repo_id": REPO})
    assert _findings([named]) == []
    for empty in (
        _raw("manager.queued", {}),
        _raw("manager.queued", {"repo_id": None}),
        _raw("manager.queued", None),
        _raw("manager.queued", REPO),
        _raw("manager.duplicate", _OLD_DUPLICATE),
        _raw("tool.requested", {**_PREPARE, "arguments": None}),
        _raw("tool.requested", {**_PREPARE, "arguments": {"revision": None}}),
    ):
        assert _findings([empty]) == ["trace:no-repo-id"], empty
        assert _findings([empty, named]) == ["trace:repo-ids-disagree"], empty
        assert _findings([named, empty]) == ["trace:repo-ids-disagree"], empty
    # A value that is not a string is refused by the allowlist rule, as before.
    for value in (7, True, [REPO], {"id": REPO}):
        assert _findings([_raw("manager.queued", {"repo_id": value}), named]) == [
            "trace:repo-not-allowlisted"], value


def test_the_rule_on_raw_events() -> None:
    queued_raw = _raw("manager.queued", {"repo_id": REPO})
    assert _findings([queued_raw, _raw("manager.admitted", {"repo_id": REPO}),
                      _raw("tool.requested", _PREPARE)]) == []
    assert _findings([queued_raw, _raw("manager.admitted", {"repo_id": OTHER})]) == [
        "trace:repo-ids-disagree"]
    assert _findings([_raw("heartbeat", {"repo_id": REPO})]) == ["trace:no-repo-id"]
    assert _findings([_raw("triage.result", {"result": {"repo_id": REPO}})]) == [
        "trace:no-repo-id"]
    assert _findings([]) == ["trace:no-repo-id"]
    # The H3 repository comes from the settings only, for a source as for any other `repo_id`.
    sandbox = _raw("manager.queued", {"repo_id": "sandbox"})
    assert _findings([sandbox]) == ["trace:repo-not-allowlisted"]
    assert _findings([sandbox], h3="sandbox") == []
    assert _findings([sandbox, queued_raw], h3="sandbox") == ["trace:repo-ids-disagree"]


def test_the_system_trace_belongs_to_no_run_and_needs_no_repository() -> None:
    """Unchanged: the system trace is checked against the allowlist and nothing more."""
    assert _findings([_raw("kill.requested", {"reason": "stop"})], system=True) == []
    assert _findings([_raw("manager.queued", {"repo_id": REPO}),
                      _raw("manager.admitted", {"repo_id": OTHER})], system=True) == []
    assert _findings([_raw("heartbeat", {"repo_id": FOREIGN})], system=True) == [
        "trace:repo-not-allowlisted"]


# --- The new rule refuses everything the old rule refused ----------------------------------------


def _rule_before_f22(events: list[Any], system: bool, settings: Any) -> list[tuple[str, Any]]:
    """The repository rule of the gate as it was before F-22 (`_repo_ids` up to and including
    4d8baf2), transcribed: every `repo_id` anywhere is allowlisted, and a run trace holds at
    least one. The reference of the comparison below."""
    h3 = gate._h3_repo(settings)
    registered = gate._registered_repos(settings)
    seen = False
    for number, item in enumerate(events, start=1):
        for _where, key, value in gate._nodes(item):
            if key != "repo_id" or value is None:
                continue
            seen = True
            fixture = (
                isinstance(value, str)
                and gate.FIXTURE_REPO_RE.fullmatch(value) is not None
                and (registered is None or value in registered)
            )
            if not isinstance(value, str) or not (fixture or (h3 is not None and value == h3)):
                return [("trace:repo-not-allowlisted", number)]
    if not system and not seen:
        return [("trace:no-repo-id", None)]
    return []


def _rule_now(events: list[Any], system: bool, settings: Any) -> list[tuple[str, Any]]:
    found: list[gate.ExportFinding] = []
    gate._repo_ids(gate._Item(1, b""), events, system, settings, found)
    return [(f.rule, f.line) for f in found]


def _vocabulary() -> list[dict[str, Any]]:
    """Event shapes of every kind the rule tells apart: each source with a fixture, another
    fixture, the H3 name, a repository off the allowlist, null and no ID; the same types under
    another actor; the model-influenced positions; other types and depths; odd values."""
    prepare = {"requester": "code", "action": "prepare_from_revision"}
    shapes: list[dict[str, Any]] = []
    for repo in (REPO, OTHER, FOREIGN, None):
        shapes.append(_raw("manager.queued", {"repo_id": repo}))
        shapes.append(_raw("manager.duplicate", {**_OLD_DUPLICATE, "repo_id": repo}))
        shapes.append(_raw("tool.requested", {**prepare, "arguments": {"repo_id": repo}}))
        shapes.append(_raw("triage.result", {"result": {"repo_id": repo}}))
    shapes += [
        _raw("manager.admitted", {"repo_id": REPO}),
        _raw("manager.admitted", {"repo_id": "sandbox"}),
        _raw("manager.duplicate", _OLD_DUPLICATE),
        _raw("manager.queued", {"repo_id": REPO}, "agent"),
        _raw("tool.requested", {**prepare, "arguments": {"repo_id": REPO}}, "agent"),
        _raw("tool.requested", {"requester": "model", "action": "repo_read",
                                "arguments": {"repo_id": REPO}}, "agent"),
        _raw("tool.requested", {"requester": "code", "action": "open_pr",
                                "arguments": {"repo_id": OTHER}}),
        _raw("heartbeat", {"nested": [{"repo_id": REPO}]}),
        _raw("heartbeat", {"steps": 1}),
        _raw("manager.queued", {"repo_id": 7}),
    ]
    return shapes


def test_the_new_rule_refuses_everything_the_old_rule_refused() -> None:
    """On every sequence of up to three events of the vocabulary, as a run trace and as the
    system trace, without and with an H3 repository: whatever the rule of before F-22 refused,
    the rule refuses now, with the same rule name at the same line. What it refuses in addition
    is a run trace with no code-written source (`trace:no-repo-id`) or with sources that
    disagree (`trace:repo-ids-disagree`); a system trace is judged exactly as before."""
    shapes = _vocabulary()
    settings = [SimpleNamespace(github=SimpleNamespace(repo_id=h3)) for h3 in (None, "sandbox")]
    seen: Counter[str] = Counter()
    for length in range(4):
        for events in itertools.product(shapes, repeat=length):
            for config in settings:
                for system in (False, True):
                    old = _rule_before_f22(list(events), system, config)
                    new = _rule_now(list(events), system, config)
                    if old:
                        assert new == old, (events, system, old, new)
                        seen["refused by both, same rule and line"] += 1
                    elif new:
                        assert not system and len(new) == 1, (events, system, new)
                        assert new[0][0] in ("trace:no-repo-id", "trace:repo-ids-disagree")
                        seen["refused by the new rule only: " + new[0][0]] += 1
                    else:
                        seen["allowed by both"] += 1
    # Every class occurs, so the comparison is not empty in any direction.
    assert set(seen) == {
        "refused by both, same rule and line",
        "refused by the new rule only: trace:no-repo-id",
        "refused by the new rule only: trace:repo-ids-disagree",
        "allowed by both",
    }, seen
    assert min(seen.values()) > 100, seen


# --- The traces already in the repository ------------------------------------------------------------


def _committed(folder: str) -> list[Path]:
    return sorted((REPO_ROOT / "traces" / folder).glob("*.jsonl"))


def _events(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]


#: The H3 repository ID each committed GitHub run was made under (`traces/INDEX.md`, "GitHub
#: mode": set A registered the sandbox repository as `sandbox`, set B as `roombook`). Pinned
#: here, never read from the trace: a trace that names another repository fails the test.
_H3_OF_GITHUB_RUN: dict[str, str] = {
    "01M8KXPX2RGFXS094JRTEV18AZ": "sandbox",
    "01M8KXWHCJNTDY6J2Y3S9W0CJR": "sandbox",
    "01M8KY33H8ATM0FQ2JA1GDZGSA": "sandbox",
    "01M8KYJQFAS6WS2R3A53K1EGZ9": "sandbox",
    "01M8KYND5716ABNHQHSVM9M12G": "sandbox",
    "01M8KYP49NWNG5B3HN5ZYXZNJH": "sandbox",
    "01M8KYT2PVDJ9YZ1VPWGZ4C1C7": "roombook",
    "01M8KYWG9JREV85WJXZF28D85G": "roombook",
    "01M8KYWQYPJWJH47R9ZE3D2H2E": "roombook",
    "01M8M16G921T3910ECAKS3Y8SC": "roombook",
    "01M8M18EAAS916WTFDMKF2MMWZ": "roombook",
    "01M8M1JJYPNJ7QTSTP0T3P3A57": "roombook",
    "01M8M22GJWQP153EEA34AAFJSF": "roombook",
    "01M8M29Z4F987E3PF5RWW12YPY": "roombook",
    "01M8M2CS6E7A7F066HH5PEJDK8": "roombook",
}
#: The two IDs the one sandbox repository was registered under. A GitHub trace committed after
#: this table was written must name one of them.
_H3_IDS: frozenset[str] = frozenset(_H3_OF_GITHUB_RUN.values())


def test_every_committed_live_and_github_trace_still_satisfies_the_rule() -> None:
    """The traces under `traces/live/` and `traces/github/` were exported before F-22. Each
    names exactly one repository at its code-written positions: a registered fixture (live), or
    the H3 repository of the checkout that made the run (github; the pinned ID of the run,
    never the trace's own). The rule finds nothing in any of them, also in the runs that ended
    at triage, and it refuses each GitHub trace under the other pinned ID. Their keyed verify
    needs each run's own data directory and is not repeated here. Only our own fixture runs are
    read."""
    live, github = _committed("live"), _committed("github")
    if not live and not github:
        pytest.skip("no committed live or github trace")
    with open(REPO_ROOT / "sentinel.toml", "rb") as handle:
        registered = set(tomllib.load(handle)["repos"])
    for path in [*live, *github]:
        events = _events(path)
        sources = [gate._code_written_repo_id(item) for item in events]
        named = {repo for is_source, repo in sources if is_source}
        assert len(named) == 1 and None not in named, path.name
        (repo,) = named
        if path in live:
            assert repo in registered, path.name
            h3 = None
        else:
            assert repo in _H3_IDS, path.name
            h3 = _H3_OF_GITHUB_RUN.get(path.stem, repo)
            assert repo == h3, path.name
        settings = SimpleNamespace(github=SimpleNamespace(repo_id=h3), repos=registered)
        assert _rule_now(events, False, settings) == [], path.name
        assert _rule_before_f22(events, False, settings) == [], path.name
        if h3 is not None:
            # The allowlist half can fail: under the other pinned ID the trace is refused.
            (other,) = _H3_IDS - {h3}
            wrong = SimpleNamespace(github=SimpleNamespace(repo_id=other), repos=registered)
            refused = _rule_now(events, False, wrong)
            assert [rule for rule, _line in refused] == ["trace:repo-not-allowlisted"], path.name
    assert not github or set(_H3_OF_GITHUB_RUN) <= {path.stem for path in github}
