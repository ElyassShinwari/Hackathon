# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P5-06c (L-L29): no event records a host path. Every report path in an event is relative to
the data directory (`reports/<run_id>.md`); the reply draft's ledger entry names it the same
way; a released worktree is named by its directory name. A committed trace then carries no
machine path and no home directory. `trace verify` finds reports by globbing
`<data_dir>/reports/` (audit/verify.py), never through these fields.

SCRIPTED: offline test output only, never a reported result (05 §1 rule 3)."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import pytest
from orch_harness import (
    REPO,
    Script,
    contract_read_at_tree_in_reproducing,
    data_path,
    fix_turns,
    make_harness,
    reproduce_turns,
)

from sentinel import wiring
from sentinel.domain.events import EventType
from sentinel.domain.run import Outcome, RunState
from sentinel.llm.scripted import ScriptedModel
from sentinel.orchestrator.manager import TerminalWriter
from sentinel.orchestrator.report import report_ref

#: An absolute POSIX path inside a string: at its start, or after a separator character.
_ABSOLUTE_IN_TEXT = re.compile(r"(?:^|[\s\"'=:(,\[{])/[A-Za-z0-9._-]+/")


@pytest.fixture(autouse=True)
def _contract(monkeypatch: pytest.MonkeyPatch) -> None:
    contract_read_at_tree_in_reproducing(monkeypatch)


def strings(value: Any, where: tuple[Any, ...] = ()) -> list[tuple[tuple[Any, ...], str]]:
    """Every string of an event, its keys included, with where it is."""
    found: list[tuple[tuple[Any, ...], str]] = []
    if isinstance(value, dict):
        for key, sub in value.items():
            found.append(((*where, "<key>"), str(key)))
            found += strings(sub, (*where, key))
    elif isinstance(value, list):
        for position, sub in enumerate(value):
            found += strings(sub, (*where, position))
    elif isinstance(value, str):
        found.append((where, value))
    return found


def host_paths(events: list[dict[str, Any]], *roots: Path) -> list[str]:
    """`seq type where` of every string that is or holds an absolute path, `/home/`, or one of
    `roots` (the test's own directories); never the value itself."""
    bad = []
    needles = [str(r) for r in roots] + [str(Path.home()), "/home/"]
    for event in events:
        for where, text in strings(event):
            if (os.path.isabs(text) or _ABSOLUTE_IN_TEXT.search(text)
                    or any(n in text for n in needles)):
                bad.append(f"{event['seq']} {event['type']} {where}")
    return bad


def test_no_event_of_a_scripted_fixed_run_records_a_host_path(tmp_path):
    h = make_harness(tmp_path)
    h.orch._draft_permits = h.issuer.registry  # noqa: SLF001 - the reply draft is written too
    # The fake forge names its PR record as the real local forge does (`prs/<repo>/<item>.json`).
    h.forge.tmp = Path("prs") / REPO
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED, h.outcome_event(run_id)
    events = h.events(run_id)
    assert host_paths(events, tmp_path, h.settings.data_dir) == []
    raw = h.writer.layout.trace_path(run_id).read_text("utf-8")
    assert str(tmp_path) not in raw and str(Path.home()) not in raw and "/home/" not in raw
    # The report, the stop documents and the draft resolve under the data directory.
    (written,) = h.of_type(run_id, "report.written")
    assert written["data"]["path"] == f"reports/{run_id}.md"
    assert h.report_file(run_id) == h.settings.data_dir / "reports" / f"{run_id}.md"
    assert h.report_file(run_id).read_text("utf-8").startswith("> SCRIPTED RUN")
    documents = {name: doc for name, doc in written["data"]["documents"].items() if "path" in doc}
    assert {"maintainer_summary", "reply_draft"} <= set(documents)
    for name, doc in documents.items():
        assert doc["path"] == f"reports/{run_id}.{name}.md", name
        assert data_path(h.settings.data_dir, doc["path"]).is_file(), name
    drafts = [e["data"]["entry"] for e in events if e["type"].startswith("ledger.")
              and e["data"]["entry"]["action"] == "write_reply_draft"]
    assert [d["status"] for d in drafts] == ["INTENT", "COMMITTED"]
    assert {d["target"] for d in drafts} == {f"reports/{run_id}.reply_draft.md"}
    assert drafts[-1]["external_ref"] == f"reports/{run_id}.reply_draft.md"
    # The worktree releases name the worktree, never its host path.
    releases = [e for e in events if e["type"] == "tool.requested"
                and e["data"]["action"] == "release"]
    assert releases and all(set(e["data"]["arguments"]) == {"worktree", "failed"}
                            and "/" not in e["data"]["arguments"]["worktree"]
                            for e in releases)


def test_the_check_is_not_vacuous(tmp_path):
    """The same check flags the host paths the events carried before P5-06c."""
    events = [
        {"seq": 1, "type": "report.written", "data": {"path": str(tmp_path / "reports/x.md")}},
        {"seq": 2, "type": "ledger.committed",
         "data": {"entry": {"external_ref": "/var/lib/sentinel/reports/x.reply_draft.md"}}},
        {"seq": 3, "type": "tool.requested", "data": {"arguments": {"path": "/tmp/wt-1"}}},
        {"seq": 4, "type": "x", "summary": "worktree kept at /srv/wt (L130)", "data": {}},
        {"seq": 5, "type": "y", "data": {"documents": {"a": {"path": "reports/x.a.md"}}}},
    ]
    assert [line.split(" ", 1)[0] for line in host_paths(events, tmp_path)] == ["1", "2", "3",
                                                                                 "4"]


def test_report_ref_is_the_data_directory_relative_form(tmp_path):
    assert report_ref(tmp_path / ".sentinel" / "reports" / "01X.md") == "reports/01X.md"
    assert report_ref(Path("/a/b/reports/01X.reply_draft.md")) == "reports/01X.reply_draft.md"


class _Recording:
    """The real event sink, with every draft it is handed kept for the test."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.drafts: list[Any] = []

    def write(self, draft: Any) -> Any:
        self.drafts.append(draft)
        return self.inner.write(draft)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


def test_the_run_managers_own_records_name_the_report_relative_to_the_data_dir(tmp_path):
    """`TerminalWriter.end` (INTERRUPTED, ERROR, ST-02) and its repair of a missing report."""
    h = make_harness(tmp_path)
    events = _Recording(h.writer)
    writer = TerminalWriter(events=events, index=h.writer.index,
                            report_dir=h.settings.data_dir / "reports")
    handle = h.orch.create_run(h.work_item(), "judge", model_adapter=ScriptedModel([]))
    h.orch._memory.pop(handle.run_id)  # noqa: SLF001 - a run whose process is gone
    assert writer.end(handle.run_id, Outcome.INTERRUPTED, None, "the process is gone")
    assert h.report_file(handle.run_id).is_file()
    (written,) = h.of_type(handle.run_id, "report.written")
    assert written["data"]["path"] == f"reports/{handle.run_id}.md"
    # A retry after a crash that lost the report: it is written again, the event names it the
    # same way (best effort on a closed trace, so the draft handed to the sink is checked).
    h.report_file(handle.run_id).unlink()
    assert writer.end(handle.run_id, Outcome.INTERRUPTED, None, "the process is gone")
    repaired = [d for d in events.drafts if d.type is EventType.REPORT_WRITTEN]
    assert [d.data["path"] for d in repaired] == [f"reports/{handle.run_id}.md"] * 2
    assert (h.settings.data_dir / "reports" / f"{handle.run_id}.md").is_file()
    assert host_paths(h.events(handle.run_id), tmp_path) == []


def test_the_kill_hand_off_closer_names_the_report_relative_to_the_data_dir(tmp_path):
    """`wiring.CancelledRunCloser`: a QUEUED run whose creating process is gone."""
    h = make_harness(tmp_path)
    handle = h.orch.create_run(h.work_item(), "judge", model_adapter=ScriptedModel([]))
    closer = wiring.CancelledRunCloser(events=h.writer, index=h.writer.index,
                                       report_dir=h.settings.data_dir / "reports")
    closer((handle.run_id,))
    run = h.writer.index.read_run(handle.run_id)
    assert run is not None and run.state is RunState.ENDED and run.outcome is Outcome.CANCELLED
    (written,) = h.of_type(handle.run_id, "report.written")
    assert written["data"]["path"] == f"reports/{handle.run_id}.md"
    assert h.report_file(handle.run_id).is_file()
    assert host_paths(h.events(handle.run_id), tmp_path) == []
