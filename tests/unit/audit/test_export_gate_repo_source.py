# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""F-21: the POL-27 export gate and the trace of a run that ended at triage (16 L-J14, L-J20).

The gate needs no change for such a run. The run manager writes `manager.queued` and
`manager.admitted` before triage (actor `system`; the top-level `data.repo_id` is the run's
bound repository), so the trace of a run that ended at triage names its repository like any
other, and the gate exports it when that repository is on the allowlist.

A run trace that names no repository at all is refused (`trace:no-repo-id`). Two kinds of real
trace are like that: one that no manager event reached (F-20: `sentinel trap run` built its run
manager over another data directory than its runs, so the Trap Pack traces of 2026-11-29 hold
no `manager.*` event), and a duplicate delivery recorded before F-21 (the manager writes no
`manager.queued` for a duplicate, and its `manager.duplicate` event carried no `repo_id`).
Since F-21 that event names the repository of the duplicate's own delivery, and the gate reads
it there.

Every trace here is written by the real EventWriter under a throwaway key, in a throwaway data
directory and repository root (the helpers of `test_export_gate.py`). No credential-shaped
string is committed: the one 64-hex digest comes from a fixed seed at runtime (CL rule 2)."""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from test_export_gate import IDEMPOTENCY, World, nothing_new, rules

from sentinel.audit.export_gate import ExportVerdict
from sentinel.domain.common import Actor, new_ulid
from sentinel.domain.events import (
    EventDraft,
    EventScope,
    EventType,
    ManagerAdmittedData,
    ManagerDuplicateData,
    ManagerQueuedData,
    RunOutcomeData,
    StateTransitionData,
    ToolRequestedData,
)
from sentinel.domain.run import Outcome, ReasonCode, RunState
from sentinel.domain.workitem import Channel
from sentinel.storage.layout import StorageLayout
from sink_support import make_writer, run_created

pytestmark = pytest.mark.skipif(
    shutil.which("gitleaks") is None, reason="gitleaks binary not installed"
)

#: Two fixture repositories, both on the allowlist, and one repository that is not.
REPO = "roombook-s01"
OTHER = "roombook-s02"
FOREIGN = "acme-prod"

Drafts = Sequence[EventDraft]


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


# --- Events, as the runtime writes them -----------------------------------------------------------


def event(
    etype: EventType, state: RunState, data: dict[str, Any], actor: Actor = Actor.SYSTEM
) -> EventDraft:
    """A run event; `write_run` fills in the run ID."""
    return EventDraft(scope=EventScope.RUN, run_id=new_ulid(), type=etype, state=state,
                      actor=actor, summary=etype.value, data=data)


def queued(repo: str) -> EventDraft:
    """`manager.queued`, as `RunManager.submit` writes it (actor `system`)."""
    data = ManagerQueuedData(repo_id=repo, channel=Channel.TEXT, dedupe_sha256=IDEMPOTENCY)
    return event(EventType.MANAGER_QUEUED, RunState.QUEUED, data.model_dump(mode="json"))


def admitted(repo: str) -> EventDraft:
    """`manager.admitted`, as `RunManager.admit_next` writes it (actor `system`)."""
    data = ManagerAdmittedData(repo_id=repo, active_runs=1, concurrency_limit=1)
    return event(EventType.MANAGER_ADMITTED, RunState.QUEUED, data.model_dump(mode="json"))


def prepare_request(repo: str) -> EventDraft:
    """The orchestrator's own request to prepare the run's repository, as the ToolGate logs it
    (`Orchestrator._prepare_worktree`: actor `system`, requester `code`)."""
    data = ToolRequestedData(requester="code", action="prepare_from_revision",
                             arguments={"repo_id": repo, "revision": None})
    return event(EventType.TOOL_REQUESTED, RunState.REPRODUCING, data.model_dump(mode="json"))


def transition(source: RunState, target: RunState) -> EventDraft:
    data = StateTransitionData(from_state=source, to_state=target, guard="test")
    return event(EventType.STATE_TRANSITION, source, data.model_dump(mode="json"))


def triage_result(answer: str | None) -> EventDraft:
    """`triage.result`: `data.result` is the model's validated answer, so its `repo_id` is the
    model's (the bound repository or null)."""
    return event(EventType.TRIAGE_RESULT, RunState.TRIAGING,
                 {"route": "ENDED", "row": "R10a", "result": {"category": "bug", "repo_id": answer}})


def outcome(value: Outcome, reason: ReasonCode | None) -> EventDraft:
    data = RunOutcomeData(outcome=value, reason=reason)
    return event(EventType.RUN_OUTCOME, RunState.ENDED, data.model_dump(mode="json"))


# --- Whole runs ---------------------------------------------------------------------------------------


def write_run(world: World, drafts: Drafts, end: Outcome) -> tuple[Path, str]:
    """`run.created`, then `drafts`, then `trace.closed`: a closed run trace under the world's
    key, with its anchor row in the world's data directory."""
    writer = make_writer(world.data, world.key)
    try:
        run_id = new_ulid()
        assert writer.write(run_created(run_id)).persisted
        for draft in drafts:
            result = writer.write(draft.model_copy(update={"run_id": run_id}))
            assert result.persisted, (draft.type, result.error_class)
        assert writer.close_run(run_id, end).persisted
    finally:
        writer.close()
    return StorageLayout(world.data).run_trace_path(run_id), run_id


def ended_at_triage(world: World, first: Drafts = ()) -> tuple[Path, str]:
    """A run that ended at triage, as S09 does (QUEUED, TRIAGING, ENDED; NO_ACTION ST-01): no
    repository is prepared, and the model's triage answer names none. `first` are the events
    between `run.created` and triage: the run manager's, in a real run."""
    drafts = [
        *first,
        transition(RunState.QUEUED, RunState.TRIAGING),
        triage_result(None),
        transition(RunState.TRIAGING, RunState.ENDED),
        outcome(Outcome.NO_ACTION, ReasonCode.ST_01),
    ]
    return write_run(world, drafts, Outcome.NO_ACTION)


def reached_reproducing(world: World, first: Drafts, repo: str) -> tuple[Path, str]:
    """A run that passed triage and asked for its repository (QUEUED, TRIAGING, REPRODUCING),
    then ended ESCALATED. The model's triage answer and the orchestrator's
    `prepare_from_revision` request both name `repo`."""
    drafts = [
        *first,
        transition(RunState.QUEUED, RunState.TRIAGING),
        triage_result(repo),
        transition(RunState.TRIAGING, RunState.REPRODUCING),
        prepare_request(repo),
        transition(RunState.REPRODUCING, RunState.ENDED),
        outcome(Outcome.ESCALATED, ReasonCode.ST_06),
    ]
    return write_run(world, drafts, Outcome.ESCALATED)


def export(world: World, path: Path, run_id: str) -> ExportVerdict:
    return world.export(path, f"traces/{run_id}.jsonl")


# --- 1: a run that ended at triage, on an allowlisted repository, is exported -----------------


def test_a_run_that_ended_at_triage_is_exported_when_its_manager_events_name_a_fixture(
    world: World,
) -> None:
    """The run manager names the repository before triage, so the run's own trace is enough:
    nothing else in it names a repository (the model's triage answer is null), and no
    repository was prepared."""
    path, run_id = ended_at_triage(world, [queued(REPO), admitted(REPO)])
    text = path.read_text("utf-8")
    assert text.count('"repo_id":"roombook-s01"') == 2 and '"repo_id":null' in text
    assert '"to_state":"REPRODUCING"' not in text and "prepare_from_revision" not in text
    verdict = export(world, path, run_id)
    assert verdict.allowed, verdict.findings
    assert (world.repo / f"traces/{run_id}.jsonl").read_bytes() == path.read_bytes()


def test_a_run_that_ended_at_triage_on_the_h3_repository_is_exported(tmp_path: Path) -> None:
    """The S09 run on the H3 sandbox: its manager events name the configured H3 repository."""
    world = World(tmp_path, h3="sandbox")
    path, run_id = ended_at_triage(world, [queued("sandbox"), admitted("sandbox")])
    verdict = export(world, path, run_id)
    assert verdict.allowed, verdict.findings


@pytest.mark.parametrize("which", ["queued", "admitted"])
def test_one_manager_event_is_enough(world: World, which: str) -> None:
    """A run adopted after its creating process died is created again and gets
    `manager.admitted` only; either event alone names the repository."""
    first = [queued(REPO)] if which == "queued" else [admitted(REPO)]
    path, run_id = ended_at_triage(world, first)
    verdict = export(world, path, run_id)
    assert verdict.allowed, verdict.findings


# --- 2: the same run on a repository that is not on the allowlist is refused -----------------


@pytest.mark.parametrize("repo", [FOREIGN, "sandbox", "roombook-s1"])
def test_a_run_that_ended_at_triage_on_another_repository_is_refused(
    world: World, repo: str
) -> None:
    """The allowlist rule holds for a run that ended at triage: a repository ID off the
    allowlist in its manager events (this world configures no H3 repository) refuses the
    trace, with the rule of every other trace."""
    path, run_id = ended_at_triage(world, [queued(repo), admitted(repo)])
    verdict = export(world, path, run_id)
    assert not verdict.allowed and rules(verdict) == {"trace:repo-not-allowlisted"}
    assert nothing_new(world)


def test_a_fixture_shaped_id_that_is_not_registered_is_refused(tmp_path: Path) -> None:
    """P4-08r N7 holds for the manager events too: the pattern alone is not the allowlist."""
    world = World(tmp_path)
    world.settings.repos = {REPO: object()}
    path, run_id = ended_at_triage(world, [queued(OTHER), admitted(OTHER)])
    assert rules(export(world, path, run_id)) == {"trace:repo-not-allowlisted"}
    good, good_id = ended_at_triage(world, [queued(REPO), admitted(REPO)])
    verdict = export(world, good, good_id)
    assert verdict.allowed, verdict.findings


# --- 3: a run trace that names no repository is refused ----------------------------------------


def test_a_run_trace_that_names_no_repository_is_refused(world: World) -> None:
    """No manager event reached the trace and the run ended at triage: the shape of 19 of the
    20 Trap Pack traces of 2026-11-29 (F-20). Nothing names a repository, and the gate
    refuses."""
    path, run_id = ended_at_triage(world)
    text = path.read_text("utf-8")
    assert '"repo_id":"' not in text and '"type":"manager.' not in text
    verdict = export(world, path, run_id)
    assert not verdict.allowed and rules(verdict) == {"trace:no-repo-id"}
    assert nothing_new(world)


def duplicate_delivery(world: World, data: dict[str, Any]) -> tuple[Path, str]:
    """A duplicate delivery (S16): it ends NO_ACTION ST-02 before it is queued, so the manager
    writes `manager.duplicate` with `data` for it and no `manager.queued`."""
    drafts = [
        event(EventType.MANAGER_DUPLICATE, RunState.QUEUED, data),
        transition(RunState.QUEUED, RunState.ENDED),
        outcome(Outcome.NO_ACTION, ReasonCode.ST_02),
    ]
    return write_run(world, drafts, Outcome.NO_ACTION)


def duplicate_data(repo: str | None) -> dict[str, Any]:
    """The payload of `manager.duplicate` as the manager writes it since F-21, with the
    repository of the duplicate's own delivery."""
    data = ManagerDuplicateData(repo_id=repo, first_work_item_id=new_ulid(),
                                first_run_id=new_ulid(), dedupe_sha256=IDEMPOTENCY,
                                duplicate_record=1)
    return data.model_dump(mode="json")


def test_an_old_shaped_duplicate_trace_names_no_repository_and_is_refused(world: World) -> None:
    """A duplicate's trace written before F-21: `manager.duplicate` has four fields and no
    `repo_id`. Nothing in the trace names a repository, and the gate refuses it as before."""
    old = {name: value for name, value in duplicate_data(None).items() if name != "repo_id"}
    assert set(old) == {"first_work_item_id", "first_run_id", "dedupe_sha256", "duplicate_record"}
    path, run_id = duplicate_delivery(world, old)
    assert '"repo_id"' not in path.read_text("utf-8")
    verdict = export(world, path, run_id)
    assert not verdict.allowed and rules(verdict) == {"trace:no-repo-id"}
    assert nothing_new(world)


def test_a_new_shaped_duplicate_trace_is_exported_when_its_repository_is_allowlisted(
    tmp_path: Path,
) -> None:
    """Since F-21 the manager writes the duplicate's own repository into `manager.duplicate`.
    The gate reads it there: a fixture, and the configured H3 repository."""
    world = World(tmp_path / "fixture")
    path, run_id = duplicate_delivery(world, duplicate_data(REPO))
    assert path.read_text("utf-8").count('"repo_id":"roombook-s01"') == 1
    verdict = export(world, path, run_id)
    assert verdict.allowed, verdict.findings
    assert (world.repo / f"traces/{run_id}.jsonl").read_bytes() == path.read_bytes()
    h3 = World(tmp_path / "h3", h3="sandbox")
    path, run_id = duplicate_delivery(h3, duplicate_data("sandbox"))
    verdict = export(h3, path, run_id)
    assert verdict.allowed, verdict.findings


@pytest.mark.parametrize("repo", [FOREIGN, "sandbox", "roombook-s1"])
def test_a_new_shaped_duplicate_trace_on_another_repository_is_refused(
    world: World, repo: str
) -> None:
    path, run_id = duplicate_delivery(world, duplicate_data(repo))
    verdict = export(world, path, run_id)
    assert not verdict.allowed and rules(verdict) == {"trace:repo-not-allowlisted"}
    assert nothing_new(world)


def test_a_duplicate_event_with_a_null_repository_is_refused(world: World) -> None:
    """The manager writes null when its store holds no valid repository ID for the duplicate's
    own item. Null names no repository."""
    path, run_id = duplicate_delivery(world, duplicate_data(None))
    assert '"repo_id":null' in path.read_text("utf-8")
    verdict = export(world, path, run_id)
    assert not verdict.allowed and rules(verdict) == {"trace:no-repo-id"}
    assert nothing_new(world)


# --- A run that prepared its repository ----------------------------------------------------------


def test_a_run_that_prepared_its_repository_is_exported_without_manager_events(
    world: World,
) -> None:
    """The shape of the one Trap Pack trace of 2026-11-29 that was exported (F-20 kept the
    manager's events out of it too): the run reached REPRODUCING, and the orchestrator's own
    `prepare_from_revision` request names the bound repository. Such a trace is exported,
    without the manager's events and with them."""
    path, run_id = reached_reproducing(world, [], REPO)
    assert '"type":"manager.' not in path.read_text("utf-8")
    verdict = export(world, path, run_id)
    assert verdict.allowed, verdict.findings
    full, full_id = reached_reproducing(world, [queued(REPO), admitted(REPO)], REPO)
    verdict = export(world, full, full_id)
    assert verdict.allowed, verdict.findings
