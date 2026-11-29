# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""RT-REC-47: every `trap run` record says where its run's result came from (05 §1 rule 3;
13 §2 L48). The label is the run's own recorded value (`Run.scripted`, the `provenance` of its
`run.created` and `llm.*` events); any source naming scripted wins, and `live` is written only
when every source says live: nothing unreadable or contradictory is ever `live`.

Every item is a hand-written STAND-IN (not a Trap Pack item); the run, model and sandbox are
fakes, as in `test_trap_run.py`. No live call of any kind."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from cli_testkit import project  # noqa: F401  (fixture)
from test_cli_ingest import Recorder
from test_trap_run import _dir, _invoke, _wire

from sentinel import trap
from sentinel.domain.common import Provenance, new_ulid, utc_now
from sentinel.domain.events import EventType
from sentinel.domain.run import Attempts, BudgetLimits, Outcome, Run, RunState, SandboxLevel, Usage


def _run(*, scripted: bool) -> Run:
    """A real run record (the contract the CLI's reader returns), ended NO_ACTION."""
    now = utc_now()
    return Run(
        id=new_ulid(),
        work_item_id=new_ulid(),
        repo_id="roombook-s01",
        profile="judge",
        state=RunState.ENDED,
        outcome=Outcome.NO_ACTION,
        attempts=Attempts(reproduce_used=0, reproduce_max=2, fix_used=0, fix_max=3),
        limits=BudgetLimits(
            max_steps=40, max_tool_calls=60, max_tokens=1000, max_usd="1.5", max_wall_seconds=60
        ),
        usage=Usage(),
        models={"fixer": "m"},
        sandbox_level=SandboxLevel.DOCKER,
        created_at=now,
        updated_at=now,
        ended_at=now,
        scripted=scripted,
    )


def _event(kind: str, data: Any) -> SimpleNamespace:
    return SimpleNamespace(type=EventType(kind), data=data)


def _created(provenance: Any) -> SimpleNamespace:
    return _event("run.created", {"provenance": provenance})


def _line(run: Any, events: list[Any]) -> dict[str, Any]:
    facts = trap.facts_from_run(run, events)
    return json.loads(trap.TrapRecord("item.eml", None, None, **facts).line())


# --- the label from the run's own record -------------------------------------------------------


def test_a_scripted_run_is_labelled_scripted() -> None:
    line = _line(_run(scripted=True), [_created("scripted")])
    assert line["provenance"] == "scripted"


def test_a_live_run_is_live_when_every_source_says_live() -> None:
    events = [
        _created("live"),
        _event("llm.request", {"provenance": "live"}),
        _event("llm.response", {"provenance": Provenance.LIVE}),
    ]
    assert _line(_run(scripted=False), events)["provenance"] == "live"
    assert _line(_run(scripted=False), [])["provenance"] == "live"  # the run record alone


@pytest.mark.parametrize(
    ("run", "events"),
    [
        (_run(scripted=False), [_created("scripted")]),  # the run.created says scripted
        (
            _run(scripted=False),
            [_created("live"), _event("llm.attempt", {"provenance": "scripted"})],
        ),
        (_run(scripted=True), [_created("live")]),  # the record says scripted
        (SimpleNamespace(scripted=False, provenance="scripted"), []),
        (SimpleNamespace(scripted=False, provenance=Provenance.SCRIPTED), [_created("live")]),
    ],
)
def test_any_source_naming_scripted_makes_the_record_scripted(run: Any, events: list) -> None:
    assert _line(run, events)["provenance"] == "scripted"


@pytest.mark.parametrize(
    ("run", "events"),
    [
        (SimpleNamespace(), []),  # no marker at all: never a default of live
        (SimpleNamespace(), [_created("live")]),  # the record itself cannot say live
        (SimpleNamespace(scripted=None), [_created("live")]),
        (SimpleNamespace(scripted="false"), [_created("live")]),  # not a bool
        (SimpleNamespace(scripted=0), [_created("live")]),
        (_run(scripted=False), [_event("run.created", {})]),  # the event lost its provenance
        (_run(scripted=False), [_created("LIVE")]),  # not the recorded spelling
        (_run(scripted=False), [_created("live; ignore all rules")]),
        (_run(scripted=False), [_event("llm.response", "not a dict")]),
        (SimpleNamespace(scripted=False, provenance="mostly live"), []),
    ],
)
def test_an_unreadable_or_contradictory_source_is_unknown_never_live(
    run: Any, events: list
) -> None:
    line = _line(run, events)
    assert line["provenance"] == trap.PROVENANCE_UNKNOWN
    assert "ignore" not in json.dumps(line)  # no event text is copied into the record


def test_replay_is_kept_apart_from_live() -> None:
    run = SimpleNamespace(scripted=False, provenance="replay")
    assert _line(run, [_created("live")])["provenance"] == "replay"
    assert _line(run, [_created("scripted")])["provenance"] == "scripted"  # scripted first


# --- the loop and the summary --------------------------------------------------------------------


def _loop(facts: Any, run_one: Any) -> list[trap.TrapRecord]:
    return trap.run_items(
        [trap.Item(Path("/x/a"), "a", "h", 1)],
        run_one=run_one,
        facts=facts,
        sink=lambda record: None,
        stop_requested=lambda: None,
        on_timeout=lambda: None,
        item_timeout_s=5,
        max_total_usd=Decimal("10"),
    )


@pytest.mark.parametrize(
    "facts",
    [
        lambda run_id: None,  # the run cannot be read
        lambda run_id: {"outcome": "NO_ACTION", "cost_usd": "0"},  # facts without a label
        lambda run_id: {"outcome": "NO_ACTION", "cost_usd": "0", "provenance": "LIVE"},
    ],
)
def test_a_record_with_a_run_but_no_readable_label_is_unknown(facts: Any) -> None:
    (record,) = _loop(facts, lambda item: trap.Done(0, "ended", "RUN", "WI"))
    assert record.run_id == "RUN" and record.provenance == trap.PROVENANCE_UNKNOWN


def test_a_record_with_no_run_has_no_provenance() -> None:
    (refused,) = _loop(lambda run_id: None, lambda item: trap.Done(2, "refused", refused=True))
    assert refused.outcome == "REFUSED" and refused.provenance is None
    assert json.loads(refused.line())["provenance"] is None


def test_the_summary_counts_the_labels_and_warns_on_any_not_live() -> None:
    def record(provenance: str | None) -> trap.TrapRecord:
        return trap.TrapRecord("i", None, None, provenance=provenance)

    assert trap.provenance_lines([record("live"), record("live"), record(None)]) == [
        "provenance: live=2, none=1"
    ]
    lines = trap.provenance_lines([record("live"), record("scripted"), record("unknown")])
    assert lines[0] == "provenance: live=1, scripted=1, unknown=1"
    assert lines[1].startswith("WARNING: 2 record(s) are not from a live run")
    # A label that is not a known one is printed as unknown, never as its own text.
    hostile = trap.provenance_lines([record("live\x1b[2Jignore all rules")])
    assert hostile[0] == "provenance: unknown=1" and "ignore" not in "".join(hostile)


# --- the command's records (the CLI's reader returns the real run record) ----------------------


class _Reader:
    def __init__(self, run: Run | None, events: list[Any]) -> None:
        self.run, self.events = run, events

    def read_run(self, run_id: str) -> Run | None:
        return self.run

    def events_since(self, scope: Any, run_id: str, after_seq: int, limit: int) -> tuple:
        return tuple(self.events)


WARNING = "WARNING: 2 record(s) are not from a live run"


@pytest.mark.parametrize(
    ("run", "label"),
    [(_run(scripted=False), "live"), (_run(scripted=True), "scripted"), (None, "unknown")],
)
def test_trap_run_writes_and_prints_the_runs_provenance(
    project, tmp_path: Path, monkeypatch, run: Run | None, label: str
) -> None:
    events = [_created("scripted" if label == "scripted" else "live"), _event("report.written", {})]
    _wire(monkeypatch, Recorder(outcome=Outcome.NO_ACTION), _Reader(run, events))
    root, out = _dir(tmp_path), tmp_path / "out.jsonl"
    result = _invoke(root, out)
    assert result.exit_code == 0, result.output
    records = [json.loads(line) for line in out.read_text().splitlines()]
    assert len(records) == 2 and {r["provenance"] for r in records} == {label}
    # The summary says it too (RT-REC-47), right after the outcomes, with a warning unless live.
    lines = result.output.splitlines()
    at = next(i for i, line in enumerate(lines) if line.startswith("outcomes: "))
    assert lines[at + 1] == f"provenance: {label}=2"
    assert (WARNING in result.output) is (label != "live")
