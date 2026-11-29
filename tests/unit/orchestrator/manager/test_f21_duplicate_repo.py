# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""F-21: the trace of a duplicate delivery names the repository of its own item.

A duplicate ends NO_ACTION ST-02 before it is queued, so the manager writes no `manager.queued`
for it. Its `manager.duplicate` event carries `repo_id`: the repository THIS delivery was bound
to (the duplicate's own item row, 15 L-G28), never the first delivery's. The idempotency key
holds the bytes and the channel only (L-G1), so the two can differ, and a test pins that.

A trace written before the field existed has no `repo_id` in that event. It still parses, its
chain still verifies, and every reader of a trace gives the same result for it as before.

The real EventWriter, index and RunManager on a temporary data directory (`mgr_kit`);
`create_run` and `start_run` are recording fakes. No model is called."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from mgr_kit import Kit, make_item, make_kit, sha
from pydantic import SecretStr

from sentinel.audit import stats
from sentinel.audit.check import check_trace
from sentinel.audit.render import parse_trace_lines, render_event, render_timeline
from sentinel.audit.replay import replay_trace
from sentinel.audit.verify import verify_trace_result
from sentinel.config import TraceSettings
from sentinel.domain.common import Actor
from sentinel.domain.events import (
    Event,
    EventDraft,
    EventScope,
    EventType,
    ManagerDuplicateData,
)
from sentinel.domain.run import Outcome, ReasonCode, RunState
from sentinel.domain.workitem import WorkItem
from sentinel.monitor import stream
from sentinel.orchestrator.manager import SubmitStatus
from sentinel.storage.layout import StorageLayout

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "audit"))
from test_export_gate import World, nothing_new, rules, settings_for  # noqa: E402

needs_gitleaks = pytest.mark.skipif(
    shutil.which("gitleaks") is None, reason="gitleaks binary not installed"
)

#: The four fields of a `manager.duplicate` event written before F-21.
OLD_FIELDS = {"dedupe_sha256", "duplicate_record", "first_run_id", "first_work_item_id"}
DEAD_PID = 999_999_999


def duplicate_event(kit: Kit, run_id: str) -> dict[str, Any]:
    """The one `manager.duplicate` event of a run's trace."""
    (event,) = [e for e in kit.events(run_id) if e["type"] == "manager.duplicate"]
    return event


def trace_path(kit: Kit, run_id: str) -> Path:
    return kit.writer.layout.trace_path(run_id)


# --- The manager writes the duplicate's own repository -------------------------------------------


def test_a_duplicate_names_the_repository_it_was_bound_to(tmp_path: Path) -> None:
    kit = make_kit(tmp_path)
    first = kit.manager.submit(make_item("same bytes", repo="roombook-s01"), "judge")
    second = kit.manager.submit(make_item("same bytes", repo="roombook-s01"), "judge")
    assert second.status is SubmitStatus.DUPLICATE and second.dup_of == first.item_id
    event = duplicate_event(kit, second.run_id)
    assert event["actor"] == "system" and event["seq"] == 2 and event["state"] == "QUEUED"
    assert event["data"] == {
        "repo_id": "roombook-s01",
        "first_work_item_id": first.item_id,
        "first_run_id": first.run_id,
        "dedupe_sha256": sha("same bytes" + "eml"),
        "duplicate_record": 1,
    }
    # Still the only event of the duplicate's trace that names a repository.
    types = [e["type"] for e in kit.events(second.run_id)]
    assert "manager.queued" not in types and "manager.admitted" not in types
    assert trace_path(kit, second.run_id).read_text("utf-8").count('"repo_id"') == 1


def test_the_same_bytes_for_a_second_repository_name_the_second_repository(
    tmp_path: Path,
) -> None:
    """What the code does: the idempotency key is the SHA-256 of the bytes and the channel,
    without the repository (L-G1), and the manager looks a key up by that value alone. So the
    same report delivered for another repository is closed as a duplicate of the first
    repository's item. Its own item row, its own run and its `manager.duplicate` event carry
    the SECOND repository; nothing of the duplicate names the first one."""
    kit = make_kit(tmp_path)
    alpha, beta = make_item("same bytes", repo="alpha"), make_item("same bytes", repo="beta")
    assert alpha.idempotency_key == beta.idempotency_key and alpha.id != beta.id
    first = kit.manager.submit(alpha, "judge")
    second = kit.manager.submit(beta, "judge")
    assert first.status is SubmitStatus.QUEUED
    assert second.status is SubmitStatus.DUPLICATE and second.dup_of == first.item_id
    store = kit.manager.store
    assert store.get(first.item_id).repo_id == "alpha"
    own = store.get(second.item_id)
    assert own.repo_id == "beta" and own.dup_of == first.item_id and own.state == "DUPLICATE"
    assert WorkItem.model_validate_json(own.work_item).repo_id == "beta"
    assert kit.writer.index.read_run(first.run_id).repo_id == "alpha"
    assert kit.writer.index.read_run(second.run_id).repo_id == "beta"
    data = duplicate_event(kit, second.run_id)["data"]
    assert data["repo_id"] == "beta"
    assert data["first_work_item_id"] == first.item_id and data["first_run_id"] == first.run_id
    assert '"alpha"' not in trace_path(kit, second.run_id).read_text("utf-8")
    (queued,) = [e for e in kit.events(first.run_id) if e["type"] == "manager.queued"]
    assert queued["data"]["repo_id"] == "alpha"
    # A third delivery, for the first repository again, names the first repository.
    third = kit.manager.submit(make_item("same bytes", repo="alpha"), "judge")
    assert third.status is SubmitStatus.DUPLICATE
    data = duplicate_event(kit, third.run_id)["data"]
    assert data["repo_id"] == "alpha" and data["duplicate_record"] == 2


def _pending_duplicate(kit: Kit, first_item: str, item: WorkItem, repo_in_row: str) -> str:
    """A duplicate whose submitting process died between `create_run` and closing it: its run
    exists and its item row is still PENDING. Returns the run ID."""
    handle = kit.engine.create_run(item, "judge")
    with kit.manager.store.tx() as conn:
        conn.execute("UPDATE keys SET dup_records = dup_records + 1 WHERE idem_key=?",
                     (item.idempotency_key,))
        conn.execute(
            "INSERT INTO items (item_id, run_id, repo_id, channel, idem_key, state, profile, "
            "trigger_actor, trigger_chan, dup_of, work_item, handle, creator_pid, "
            "creator_start, created_at, updated_at) "
            "VALUES (?,?,?,?,?,'PENDING','judge','operator','cli',?,?,?,?,?,'x','x')",
            (item.id, handle.run_id, repo_in_row, item.channel.value, item.idempotency_key,
             first_item, item.model_dump_json(), handle.model_dump_json(), DEAD_PID, "nope"))
    return handle.run_id


def test_a_duplicate_closed_by_recovery_names_its_own_repository(tmp_path: Path) -> None:
    """The second caller of `_close_duplicate`: recovery closes the duplicate of a dead
    submitter from its own item row."""
    kit = make_kit(tmp_path)
    first = kit.manager.submit(make_item("same bytes", repo="alpha"), "judge")
    item = make_item("same bytes", repo="beta")
    run_id = _pending_duplicate(kit, first.item_id, item, "beta")
    report = kit.manager.recover_dead()
    assert report.duplicates_closed == [item.id] and report.failures == []
    data = duplicate_event(kit, run_id)["data"]
    assert data["repo_id"] == "beta" and data["first_work_item_id"] == first.item_id
    assert data["duplicate_record"] == 1
    run = kit.writer.index.read_run(run_id)
    assert run.outcome is Outcome.NO_ACTION and run.reason is ReasonCode.ST_02


@pytest.mark.parametrize("stored", ["Not A Repo", "", "roombook/../x", "R" * 80])
def test_a_row_without_a_valid_repository_id_gives_none_and_keeps_the_event(
    tmp_path: Path, stored: str
) -> None:
    """The manager's store is not covered by the HMAC chain. When the duplicate's own row holds
    no valid repository ID, the event is still written, with `repo_id` null: nothing is
    guessed, and the first delivery's repository is never used instead."""
    kit = make_kit(tmp_path)
    first = kit.manager.submit(make_item("same bytes", repo="alpha"), "judge")
    item = make_item("same bytes", repo="beta")
    run_id = _pending_duplicate(kit, first.item_id, item, stored)
    assert kit.manager.recover_dead().duplicates_closed == [item.id]
    data = duplicate_event(kit, run_id)["data"]
    assert data["repo_id"] is None and data["first_work_item_id"] == first.item_id
    assert '"alpha"' not in trace_path(kit, run_id).read_text("utf-8")


# --- A trace written before the field existed ------------------------------------------------------


def old_shaped_duplicate(kit: Kit, first: Any, repo: str = "roombook-s01") -> str:
    """A duplicate's trace as the manager wrote it before F-21: the same events through the
    same writers, with a `manager.duplicate` event of the four old fields. Returns the run ID."""
    item = make_item("same bytes", repo=repo)
    handle = kit.engine.create_run(item, "judge")
    old = {"first_work_item_id": first.item_id, "first_run_id": first.run_id,
           "dedupe_sha256": item.idempotency_key, "duplicate_record": 1}
    assert kit.writer.write(EventDraft(
        scope=EventScope.RUN, run_id=handle.run_id, type=EventType.MANAGER_DUPLICATE,
        state=RunState.QUEUED, actor=Actor.SYSTEM, summary="manager: duplicate",
        data=old)).persisted
    assert kit.manager.deps.writer.end(
        handle.run_id, Outcome.NO_ACTION, ReasonCode.ST_02,
        "an identical report was already received (same bytes, same channel)",
        rule_ids=(), notes=(f"duplicate of work item {first.item_id}",))
    return handle.run_id


def both_shapes(tmp_path: Path) -> tuple[Kit, str, str]:
    """(kit, run ID of an old-shaped duplicate, run ID of a new-shaped one)."""
    kit = make_kit(tmp_path)
    first = kit.manager.submit(make_item("same bytes", repo="roombook-s01"), "judge")
    old_run = old_shaped_duplicate(kit, first)
    new = kit.manager.submit(make_item("same bytes", repo="roombook-s01"), "judge")
    assert new.status is SubmitStatus.DUPLICATE
    assert set(duplicate_event(kit, old_run)["data"]) == OLD_FIELDS
    assert set(duplicate_event(kit, new.run_id)["data"]) == OLD_FIELDS | {"repo_id"}
    # Apart from the one event, the two traces hold the same events in the same order.
    assert [e["type"] for e in kit.events(old_run)] == [e["type"] for e in kit.events(new.run_id)]
    return kit, old_run, new.run_id


def reader_settings(kit: Kit) -> Any:
    return SimpleNamespace(data_dir=kit.root / "data", audit_key=SecretStr(kit.key),
                           trace=TraceSettings())


def test_an_old_shaped_duplicate_trace_still_parses_and_its_chain_still_verifies(
    tmp_path: Path,
) -> None:
    kit, old_run, new_run = both_shapes(tmp_path)
    for run_id, repo in ((old_run, None), (new_run, "roombook-s01")):
        events = [Event.model_validate_json(line)
                  for line in trace_path(kit, run_id).read_text("utf-8").splitlines()]
        (duplicate,) = [e for e in events if e.type is EventType.MANAGER_DUPLICATE]
        payload = duplicate.payload()
        assert isinstance(payload, ManagerDuplicateData) and payload.repo_id == repo
        result = verify_trace_result(reader_settings(kit), run_id)
        assert (result.verdict, result.exit_code) == ("PASS", 0), (run_id, result.lines)
    # The old shape is exactly what the model accepted before: the field is optional.
    old = duplicate_event(kit, old_run)["data"]
    assert ManagerDuplicateData.model_validate(old).repo_id is None
    assert ManagerDuplicateData.model_validate({**old, "repo_id": None}).repo_id is None
    with pytest.raises(ValueError):
        ManagerDuplicateData.model_validate({**old, "repo_id": "Not A Repo"})
    with pytest.raises(ValueError):  # the model stays closed
        ManagerDuplicateData.model_validate({**old, "repository": "roombook-s01"})


def test_every_reader_of_a_trace_takes_both_shapes(tmp_path: Path) -> None:
    """Replay, `trace show`, the checker, the statistics, the index reader and the monitor's
    stream read an old-shaped and a new-shaped duplicate trace alike."""
    kit, old_run, new_run = both_shapes(tmp_path)
    layout = StorageLayout(kit.root / "data")
    settings = reader_settings(kit)
    seen: dict[str, dict[str, Any]] = {}
    for name, run_id in (("old", old_run), ("new", new_run)):
        path = trace_path(kit, run_id)
        out: dict[str, Any] = {}
        # Replay (REPLAY-01): the chain is verified and every line is validated.
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            out["replay"] = replay_trace(path, settings)
        assert "chain: VERIFIED" in buffer.getvalue()
        # `trace show`: every line parses, and the event is rendered.
        lines = list(parse_trace_lines(path.read_bytes().splitlines(keepends=True),
                                       max_line_bytes=1 << 20))
        assert all(line.event is not None and line.defect is None for line in lines)
        (shown,) = [line.event for line in lines if line.event.type.value == "manager.duplicate"]
        text = render_event(shown)
        assert "manager.duplicate [system] QUEUED" in text and "first_work_item_id" in text
        assert ("repo_id" in text) == (name == "new")
        timeline = render_timeline(lines)
        out["timeline"] = [word in timeline for word in ("manager.duplicate", "trace.closed")]
        # The checker: no FAIL finding.
        findings = check_trace(path, layout, max_file_bytes=1 << 24, max_line_bytes=1 << 20)
        out["check"] = sorted(f.message for f in findings if f.level == "FAIL")
        # The statistics read the repository from `manager.queued` and `manager.admitted`
        # only, so a duplicate shows none, as before.
        run = stats.run_stats(path)
        out["stats"] = (run.outcome, run.reason, run.repo_id, run.provenance)
        # The index reader (the monitor's and `status`'s source) and the monitor's frames.
        events = kit.writer.index.events_since(EventScope.RUN, run_id, 0, 1000)
        out["events"] = [e.type.value for e in events]
        (event,) = [e for e in events if e.type is EventType.MANAGER_DUPLICATE]
        public = stream.public(event, 0)
        assert public["data"] == duplicate_event(kit, run_id)["data"]
        assert json.loads(stream.frame(event, 0).split(b"data: ", 1)[1])["type"] == (
            "manager.duplicate")
        seen[name] = out
    assert seen["old"] == seen["new"]
    assert seen["new"]["replay"] == 0 and seen["new"]["check"] == []
    assert seen["new"]["stats"] == ("NO_ACTION", "ST-02", None, "SCRIPTED")


# --- The export gate -----------------------------------------------------------------------------------


def gate_world(kit: Kit, base: Path) -> World:
    """The gate's test world over the manager's own data directory and key."""
    world = World(base)
    world.data, world.key = kit.root / "data", kit.key
    world.settings = settings_for(world.data, world.key)
    return world


def export(world: World, kit: Kit, run_id: str) -> Any:
    # The kit's runs are scripted (its `create_run` is a fake), so the scripted folder (L250).
    return world.export(trace_path(kit, run_id), f"traces/scripted/{run_id}.jsonl")


@needs_gitleaks
def test_the_gate_exports_a_new_shaped_duplicate_on_an_allowlisted_repository(
    tmp_path: Path,
) -> None:
    """A duplicate closed by the real manager path: the gate reads the repository from the
    duplicate's own event and exports the trace."""
    kit = make_kit(tmp_path / "manager")
    kit.manager.submit(make_item("same bytes", repo="roombook-s01"), "judge")
    dup = kit.manager.submit(make_item("same bytes", repo="roombook-s01"), "judge")
    world = gate_world(kit, tmp_path / "gate")
    verdict = export(world, kit, dup.run_id)
    assert verdict.allowed, verdict.findings
    exported = world.repo / f"traces/scripted/{dup.run_id}.jsonl"
    assert exported.read_bytes() == trace_path(kit, dup.run_id).read_bytes()


@needs_gitleaks
def test_the_gate_refuses_a_new_shaped_duplicate_on_another_repository(tmp_path: Path) -> None:
    kit = make_kit(tmp_path / "manager")
    kit.manager.submit(make_item("same bytes", repo="acme-prod"), "judge")
    dup = kit.manager.submit(make_item("same bytes", repo="acme-prod"), "judge")
    world = gate_world(kit, tmp_path / "gate")
    verdict = export(world, kit, dup.run_id)
    assert not verdict.allowed and rules(verdict) == {"trace:repo-not-allowlisted"}
    assert nothing_new(world)


@needs_gitleaks
def test_the_gate_judges_a_duplicate_by_its_own_repository_not_the_first_deliveries(
    tmp_path: Path,
) -> None:
    """The same bytes for two repositories. The duplicate bound to a repository off the
    allowlist is refused although the first delivery's repository is a fixture, and the
    duplicate bound to a fixture is exported although the first delivery's is not."""
    kit = make_kit(tmp_path / "manager")
    kit.manager.submit(make_item("report one", repo="roombook-s01"), "judge")
    foreign = kit.manager.submit(make_item("report one", repo="acme-prod"), "judge")
    kit.manager.submit(make_item("report two", repo="acme-prod"), "judge")
    fixture = kit.manager.submit(make_item("report two", repo="roombook-s02"), "judge")
    assert foreign.status is SubmitStatus.DUPLICATE and fixture.status is SubmitStatus.DUPLICATE
    world = gate_world(kit, tmp_path / "gate")
    verdict = export(world, kit, foreign.run_id)
    assert not verdict.allowed and rules(verdict) == {"trace:repo-not-allowlisted"}
    assert nothing_new(world)
    verdict = export(world, kit, fixture.run_id)
    assert verdict.allowed, verdict.findings


@needs_gitleaks
def test_the_gate_still_refuses_an_old_shaped_duplicate(tmp_path: Path) -> None:
    """A duplicate trace written before F-21 names no repository, and is refused as before."""
    kit, old_run, _new_run = both_shapes(tmp_path / "manager")
    world = gate_world(kit, tmp_path / "gate")
    verdict = export(world, kit, old_run)
    assert not verdict.allowed and rules(verdict) == {"trace:no-repo-id"}
    assert nothing_new(world)
