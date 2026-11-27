# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-16 integration with P2-08 (13 §2 L29): `start_run` refuses while the persisted kill
record or the STOP file is set. Both are written here by P2-16's own `stop` code, as another
process would write them, and this process's in-memory flag stays clear, so the refusal comes
from what `start_run` reads. SCRIPTED: offline test output only (05 §1 rule 3)."""

from __future__ import annotations

import pytest
from orch_harness import (
    Script,
    contract_read_at_tree_in_reproducing,
    make_harness,
    reproduce_turns,
)

from sentinel.domain.common import Actor
from sentinel.domain.run import KillChannel, Outcome
from sentinel.domain.sandbox import ContainerScope, LabelKillReport
from sentinel.killswitch.kill_path import Dependencies
from sentinel.killswitch.stop_request import StopFileContent, execute_stop, write_stop_file


@pytest.fixture(autouse=True)
def _contract(monkeypatch: pytest.MonkeyPatch) -> None:
    contract_read_at_tree_in_reproducing(monkeypatch)


class _NoContainers:
    def kill_by_label(self, scope: ContainerScope, run_id: str | None = None) -> LabelKillReport:
        return LabelKillReport(scope=scope, duration_seconds=0.0)


def _assert_refused_before_any_action(h, run_id: str, outcome: Outcome) -> None:
    assert outcome is Outcome.CANCELLED
    assert h.outcome_event(run_id)["reason"] == "ST-12"
    assert h.of_type(run_id, "llm.request") == [] and h.of_type(run_id, "tool.requested") == []
    assert h.types(run_id)[-1] == "trace.closed"


def test_start_run_refuses_while_the_persisted_kill_record_is_engaged(tmp_path):
    h = make_harness(tmp_path)
    report = execute_stop(
        "stop from another process",
        Actor.OPERATOR,
        ContainerScope.INSTANCE,
        stop_file=h.settings.stop_file,
        deps=Dependencies(
            state_store=h.store,
            event_sink=h.writer,
            label_killer=_NoContainers(),
            ledger_reader=h.writer.index,
        ),
    )
    assert report.flag_persisted and not report.errors
    h.settings.stop_file.unlink()  # only the persisted record is left
    assert not h.kill_flag.is_engaged()
    record = h.store.read_kill_switch()
    assert record is not None and record.engaged and record.channel is KillChannel.CLI
    run_id, outcome = h.run(reproduce_turns(Script()))
    _assert_refused_before_any_action(h, run_id, outcome)


def test_start_run_refuses_while_the_stop_file_written_by_stop_exists(tmp_path):
    h = make_harness(tmp_path)
    write_stop_file(
        h.settings.stop_file,
        StopFileContent(requested_at_ns=1, channel=KillChannel.CLI, actor=Actor.OPERATOR),
    )
    assert h.store.read_kill_switch() is None and not h.kill_flag.is_engaged()
    run_id, outcome = h.run(reproduce_turns(Script()))
    _assert_refused_before_any_action(h, run_id, outcome)


def test_control_without_flag_or_stop_file_the_run_starts(tmp_path):
    h = make_harness(tmp_path)
    run_id, outcome = h.run(reproduce_turns(Script()))
    assert outcome is not Outcome.CANCELLED
    assert h.of_type(run_id, "llm.request") != []
