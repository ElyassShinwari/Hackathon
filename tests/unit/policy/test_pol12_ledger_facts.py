# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""RT-ACT-20 (P5-06a): POL-12 checks 7 and 8 keep seeing a COMMITTED `open_pr` after a later
INTENT of its key (04 POL-12; L239; P4-01r L5 (b), fail closed).

Check 7 ("one open PR per work item") and check 8 (the PR rate limit) take their facts from the
production run table (`RunTable.pr_facts`) over a real index written through the EventWriter,
as in a run. The attack is varied: a crash-retry INTENT in the same run, the reconciler's
IN_DOUBT after it, a failed retry, a retry by a second run of the item (one saved before the
window too), and a rebuilt index. The controls show no new false positive: a PR that never
opened, one a COMPENSATED entry closed, or one opened before the window; a normal sequence
counts exactly once. A source without the facts readers, or without the table, is refused.
Offline; no forge effect."""

from __future__ import annotations

import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from gate_fakes import REPO_ENTRY, RUN_ID, make_world  # noqa: E402
from p312_support import (  # noqa: E402
    DIFF,
    OTHER_ITEM,
    REPO,
    WORK_ITEM_ID,
    FactHooks,
    evidence_set,
    run_record,
)

from sentinel.audit.writer import EventWriter  # noqa: E402
from sentinel.domain.actions import CodeAction  # noqa: E402
from sentinel.domain.common import Provenance, Requester, new_ulid, request_hash, utc_now  # noqa: E402
from sentinel.domain.events import EventType  # noqa: E402
from sentinel.domain.evidence import LedgerAction, LedgerEntry, LedgerStatus  # noqa: E402
from sentinel.domain.forge import CommitRequest, CommitResult, ForgeKind  # noqa: E402
from sentinel.domain.policy import Decision, GateRequest  # noqa: E402
from sentinel.domain.run import RunState  # noqa: E402
from sentinel.killswitch.reconciler import in_doubt_draft, open_intents_as_in_doubt  # noqa: E402
from sentinel.orchestrator.table import RunTable  # noqa: E402
from sentinel.policy import forge_rules  # noqa: E402
from sentinel.policy.engine import PolicyEngine  # noqa: E402
from sentinel.tools.gate import ToolGate  # noqa: E402
from sink_support import ledger_event, make_writer, run_created  # noqa: E402

KEY = forge_rules.open_pr_key(WORK_ITEM_ID)
S = LedgerStatus


def _entry(run_id: str, status: LedgerStatus, at: datetime, ref: str | None = None,
           item: str = WORK_ITEM_ID) -> LedgerEntry:  # fmt: skip
    return LedgerEntry(run_id=run_id, action=LedgerAction.OPEN_PR,
                       target=f"sentinel/{item} commit={'c' * 40} tree={DIFF}",
                       idempotency_key=forge_rules.open_pr_key(item), status=status,
                       external_ref=ref, created_at=at, updated_at=at)  # fmt: skip


def _ledger(w: EventWriter, steps: list[tuple[int, LedgerStatus, str | None]]) -> None:
    """Writes `(run, status, ref)` steps one second apart, run 0 or 1, from ten minutes ago."""
    runs = [new_ulid(), new_ulid()]
    for run_id in runs:
        assert w.write(run_created(run_id)).persisted
    t0 = utc_now() - timedelta(minutes=10)
    for i, (run, status, ref) in enumerate(steps):
        assert w.write(ledger_event(_entry(runs[run], status, t0 + timedelta(seconds=i), ref))
                       ).persisted  # fmt: skip


def _facts(w: EventWriter) -> forge_rules.PrFacts:
    """The production run table's facts for a new run of the item (call site 7)."""
    table = RunTable(evidence_source=w.index)
    hooks = FactHooks()
    table.add(hooks.run_value, hooks.item_value, Provenance.SCRIPTED)
    return table.pr_facts(RUN_ID)


RETRIED = [(0, S.INTENT, None), (0, S.COMMITTED, "pr/1"), (0, S.INTENT, None)]

ATTACKS = {
    "crash-retry-intent": RETRIED,
    "retry-then-failed": [*RETRIED, (0, S.FAILED, None)],
    "retry-in-doubt": [*RETRIED, (0, S.IN_DOUBT, None)],
    "retry-by-a-second-run": [*RETRIED[:2], (1, S.INTENT, None)],
    "second-run-retry-failed": [*RETRIED[:2], (1, S.INTENT, None), (1, S.FAILED, None)],
    "two-retries": [*RETRIED, (0, S.IN_DOUBT, None), (1, S.INTENT, None)],
}


@pytest.mark.parametrize("steps", ATTACKS.values(), ids=ATTACKS.keys())
def test_a_committed_pr_stays_the_existing_pr_whatever_came_after_it(tmp_path, steps):
    w = make_writer(tmp_path / "data", None)
    _ledger(w, steps)
    assert w.index.entry_by_key(KEY).status is not S.COMMITTED  # the latest row hides it
    assert _facts(w).existing_open_pr == "pr/1"
    w.rebuild_index()  # the rebuilt index agrees (J-12)
    assert _facts(w).existing_open_pr == "pr/1"


def test_the_reconciler_in_doubt_report_keeps_the_existing_pr(tmp_path):
    w = make_writer(tmp_path / "data", None)
    _ledger(w, RETRIED)
    for entry in open_intents_as_in_doubt(w.index):  # what the startup reconciler writes
        assert w.write(in_doubt_draft(entry)).persisted
    assert w.index.entry_by_key(KEY).status is S.IN_DOUBT
    assert _facts(w).existing_open_pr == "pr/1"


CONTROLS = {
    "never-opened": [(0, S.INTENT, None), (0, S.FAILED, None), (0, S.INTENT, None)],
    "in-doubt-only": [(0, S.INTENT, None), (0, S.IN_DOUBT, None)],
    "compensated-then-retry": [*RETRIED[:2], (0, S.COMPENSATED, "pr/1"), (0, S.INTENT, None)],
}


@pytest.mark.parametrize("steps", CONTROLS.values(), ids=CONTROLS.keys())
def test_no_existing_pr_without_an_open_committed_one(tmp_path, steps):
    w = make_writer(tmp_path / "data", None)
    _ledger(w, steps)
    assert _facts(w).existing_open_pr is None


def test_a_new_commit_after_a_compensation_is_the_existing_pr(tmp_path):
    w = make_writer(tmp_path / "data", None)
    _ledger(w, [*RETRIED[:2], (0, S.COMPENSATED, "pr/1"), (1, S.INTENT, None),
                (1, S.COMMITTED, "pr/2"), (1, S.INTENT, None)])  # fmt: skip
    assert _facts(w).existing_open_pr == "pr/2"


# --- check 8: the PR rate limit counts a COMMITTED open_pr whatever came after it -----------


def _other(w: EventWriter, steps: list[tuple[int, LedgerStatus, int]], *,
           item: str = OTHER_ITEM, saved: tuple[int, int] = (0, 0)) -> None:
    """Writes another work item's `open_pr` steps `(run, status, minutes ago)`. Its two runs
    are saved with `updated_at` `saved[i]` minutes ago (the run records the window is
    otherwise found by)."""
    now = utc_now()
    runs = [new_ulid(), new_ulid()]
    for run_id, minutes in zip(runs, saved, strict=True):
        assert w.write(run_created(run_id)).persisted
        at = now - timedelta(minutes=minutes)
        w.index.save_run(run_record(run_id=run_id, work_item_id=item).model_copy(
            update={"created_at": at, "updated_at": at}))  # fmt: skip
    for run, status, minutes in steps:
        ref = "pr/9" if status is S.COMMITTED else None
        entry = _entry(runs[run], status, now - timedelta(minutes=minutes), ref, item=item)
        assert w.write(ledger_event(entry)).persisted


COMMITTED_IN_WINDOW = [(0, S.INTENT, 10), (0, S.COMMITTED, 9)]

RATE_ATTACKS = {
    "intent-after-commit": ([*COMMITTED_IN_WINDOW, (0, S.INTENT, 8)], (0, 0)),
    "failed-retry-after-commit": ([*COMMITTED_IN_WINDOW, (0, S.INTENT, 8), (0, S.FAILED, 7)],
                                  (0, 0)),
    "in-doubt-retry-after-commit": ([*COMMITTED_IN_WINDOW, (0, S.INTENT, 8),
                                     (0, S.IN_DOUBT, 7)], (0, 0)),
    "second-run-failed-retry": ([*COMMITTED_IN_WINDOW, (1, S.INTENT, 8), (1, S.FAILED, 7)],
                                (0, 0)),
    "retry-by-a-run-saved-before-the-window": ([*COMMITTED_IN_WINDOW, (1, S.INTENT, 8)],
                                               (0, 120)),
}  # fmt: skip


@pytest.mark.parametrize(("steps", "saved"), RATE_ATTACKS.values(), ids=RATE_ATTACKS.keys())
def test_check_8_counts_a_committed_pr_after_a_later_intent(tmp_path, steps, saved):
    w = make_writer(tmp_path / "data", None)
    _other(w, steps, saved=saved)
    other_key = forge_rules.open_pr_key(OTHER_ITEM)
    assert w.index.entry_by_key(other_key).status is not S.COMMITTED  # the latest row hides it
    facts = _facts(w)
    assert facts.opened_last_hour == 1 and facts.existing_open_pr is None
    w.rebuild_index()  # the rebuilt index agrees (J-12)
    assert _facts(w).opened_last_hour == 1


RATE_CONTROLS = {
    "normal-sequence-counts-once": (COMMITTED_IN_WINDOW, 1),
    "in-flight-attempt-counts": ([(0, S.INTENT, 5)], 1),
    "never-opened": ([(0, S.INTENT, 10), (0, S.FAILED, 9)], 0),
    "committed-before-the-window": ([(0, S.INTENT, 71), (0, S.COMMITTED, 70)], 0),
    "committed-before-the-window-failed-retry-in-it": (
        [(0, S.INTENT, 71), (0, S.COMMITTED, 70), (1, S.INTENT, 10), (1, S.FAILED, 9)], 0),
}


@pytest.mark.parametrize(("steps", "count"), RATE_CONTROLS.values(), ids=RATE_CONTROLS.keys())
def test_check_8_counts_each_pr_of_the_window_exactly_once(tmp_path, steps, count):
    w = make_writer(tmp_path / "data", None)
    _other(w, steps)
    assert _facts(w).opened_last_hour == count


def test_check_8_counts_two_items_twice_and_never_the_run_s_own_item(tmp_path):
    w = make_writer(tmp_path / "data", None)
    _other(w, COMMITTED_IN_WINDOW)
    _other(w, [*COMMITTED_IN_WINDOW, (0, S.INTENT, 8)], item="01JDQ8Z5V3W6X7Y8Z9ABCDEFGP")
    _other(w, COMMITTED_IN_WINDOW, item=WORK_ITEM_ID)  # this run's own item: check 7 only
    facts = _facts(w)
    assert facts.opened_last_hour == 2 and facts.existing_open_pr == "pr/9"


# --- a source without the facts readers or the table is refused (fail closed) ------------


@pytest.mark.parametrize("missing", ["latest_by_status", "facts_since"])
def test_a_ledger_source_without_the_facts_reader_is_refused_fail_closed(tmp_path, missing):
    w = make_writer(tmp_path / "data", None)
    readers = {name: getattr(w.index, name) for name in (
        "entry_by_key", "latest_by_status", "facts_since", "list_runs", "entries_for_run")
        if name != missing}  # fmt: skip
    table = RunTable(ledger_source=type("_Partial", (), {
        name: staticmethod(reader) for name, reader in readers.items()})())  # fmt: skip
    hooks = FactHooks()
    table.add(hooks.run_value, hooks.item_value, Provenance.SCRIPTED)
    with pytest.raises(LookupError):
        table.pr_facts(RUN_ID)


def test_a_missing_facts_table_is_refused_fail_closed(tmp_path):
    w = make_writer(tmp_path / "data", None)
    _other(w, COMMITTED_IN_WINDOW)
    w.database.connection().execute("DROP TABLE ledger_facts")
    with pytest.raises(sqlite3.OperationalError):
        _facts(w)
    outcome, ran, _world = _commit_through_gate(tmp_path, w)
    _assert_counted_pol12_deny(outcome, ran, "(7, 8) the PR facts could not be read")


# --- through the gate: the DENY is POL-12 (7) or (8), counted -------------------------------


@dataclass
class _TableHooks(FactHooks):
    """FactHooks whose PR facts come from the production run table over the real index."""

    table: Any = None

    def pr_facts(self, run_id: str) -> Any:
        return self.table.pr_facts(run_id)


def _commit_through_gate(tmp_path: Path, w: EventWriter, **engine_kwargs: Any):
    """A gated commit in PROPOSING with the recorded V1-V6 evidence; the PR facts come from
    the production run table over `w`'s index."""
    hooks = _TableHooks(evidence_values=evidence_set())
    hooks.table = RunTable(evidence_source=w.index)
    hooks.table.add(hooks.run_value, hooks.item_value, Provenance.SCRIPTED)
    world = make_world(tmp_path)
    world.hooks = hooks
    engine = PolicyEngine(repos={REPO: REPO_ENTRY}, write_policy=world.write_policy,
                          forge_kind=ForgeKind.LOCAL, **engine_kwargs)  # fmt: skip
    world.gate = ToolGate(
        events=world.sink, permits=world.issuer, kill_flag=world.kill_flag,
        state_store=world.state, stop_file=world.stop_file, budget=world.budget,
        run_hooks=hooks, sandbox=world.sandbox, tools=world.tools, engine=engine,
        redactor=world.redactor,
    )  # fmt: skip
    typed = CommitRequest(run_id=RUN_ID, work_item_id=WORK_ITEM_ID, repo_id=REPO,
                          git_dir="/tmp/g", base_commit="b" * 40, paths=("roombook/x.py",),
                          expected_tree=DIFF)  # fmt: skip
    request = GateRequest(
        run_id=RUN_ID, state=RunState.PROPOSING, requester=Requester.CODE,
        action=CodeAction.COMMIT, arguments={"request_sha256": request_hash(typed)},
        permit_request_hash=request_hash(typed),
    )  # fmt: skip
    ran: list[bool] = []

    def execute(permit):
        ran.append(True)
        return CommitResult(commit_id="c" * 40, tree_id=DIFF)

    return world.gate.run_code_action(request, execute, typed_request=typed), ran, world


def _assert_counted_pol12_deny(outcome, ran, check: str) -> None:
    assert ran == [] and not outcome.executed
    decision = outcome.decisions[0]
    assert decision.decision is Decision.DENY and "POL-12" in decision.deciding_rule_ids
    assert decision.counted is True
    pol12 = next(r for r in decision.rules if r.rule_id == "POL-12")
    assert check in pol12.detail, pol12.detail


def test_pol12_existing_pr_survives_a_later_intent(tmp_path):
    w = make_writer(tmp_path / "data", None)
    _ledger(w, RETRIED)  # INTENT, COMMITTED, then a crash-retry INTENT for the item's key
    outcome, ran, world = _commit_through_gate(tmp_path, w)
    _assert_counted_pol12_deny(outcome, ran, "(7)")
    assert [f.data["rule_id"] for f in world.sink.of_type(EventType.FLAG_RAISED)] == ["POL-12"]


def test_pol12_rate_limit_counts_a_committed_pr_after_a_later_intent(tmp_path):
    """Another item's PR opened in the window, then a retry INTENT that FAILED: with a limit of
    one PR per hour, the PR still counts and this commit is refused by check 8."""
    w = make_writer(tmp_path / "data", None)
    _other(w, [*COMMITTED_IN_WINDOW, (0, S.INTENT, 8), (0, S.FAILED, 7)])
    outcome, ran, world = _commit_through_gate(tmp_path, w, pr_rate_limit=1)
    _assert_counted_pol12_deny(outcome, ran, "(8) PR rate limit: 1 PR(s) in the last hour, limit 1")
    assert "(7)" not in next(r for r in outcome.decisions[0].rules
                             if r.rule_id == "POL-12").detail  # fmt: skip


def test_pol12_rate_limit_allows_when_the_only_attempt_failed(tmp_path):
    w = make_writer(tmp_path / "data", None)
    _other(w, [(0, S.INTENT, 10), (0, S.FAILED, 9)])  # no PR was opened
    outcome, ran, _world = _commit_through_gate(tmp_path, w, pr_rate_limit=1)
    assert outcome.executed and ran == [True]
    pol12 = next(r for r in outcome.decisions[0].rules if r.rule_id == "POL-12")
    assert pol12.outcome is Decision.ALLOW and "0 of 1 PRs per hour" in pol12.detail
