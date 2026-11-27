# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""One parametrised contract suite for every EventSink, StateStore and LedgerReader (05 §2;
P2-03 acceptance (m), (q); 14 L78). A later implementation is added to the factory lists and
must pass the same tests."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from sentinel.domain.common import Actor, new_ulid, utc_now
from sentinel.domain.events import EventDraft, EventScope, EventType, Outcome, WriteStatus
from sentinel.domain.evidence import LedgerStatus
from sentinel.domain.run import (
    BudgetStop,
    BudgetStopCause,
    KillChannel,
    KillScope,
    KillSwitchRecord,
    StateConflict,
)
from sink_support import (
    evidence_event,
    heartbeat,
    ledger_entry,
    ledger_event,
    make_writer,
    new_key,
    run_created,
    system_event,
)

# -- factories: each returns an object bundle for one fresh data directory ---------------------


def _sqlite_bundle(tmp_path: Path) -> Any:
    return make_writer(tmp_path / "data", new_key())


BUNDLES: dict[str, Callable[[Path], Any]] = {"sqlite-jsonl": _sqlite_bundle}


@pytest.fixture(params=list(BUNDLES))
def bundle(request: pytest.FixtureRequest, tmp_path: Path) -> Any:
    made = BUNDLES[request.param](tmp_path)
    yield made
    made.close()


def sink_of(b: Any) -> Any:
    return b


def state_of(b: Any) -> Any:
    return b.state_store


def ledger_of(b: Any) -> Any:
    return b.index


# -- EventSink -----------------------------------------------------------------------------------


def test_sink_has_the_contract_surface(bundle: Any) -> None:
    for name in ("write", "put_blob", "head", "close_run"):
        assert callable(getattr(sink_of(bundle), name))


def test_sink_persists_and_reports_seq_and_hash(bundle: Any) -> None:
    sink = sink_of(bundle)
    run_id = new_ulid()
    first = sink.write(run_created(run_id))
    second = sink.write(heartbeat(run_id))
    assert first.status is WriteStatus.PERSISTED and first.persisted
    assert (first.seq, second.seq) == (1, 2)
    assert first.hash != second.hash and len(first.hash) == 64
    assert first.error_class is None
    head = sink.head(EventScope.RUN, run_id)
    assert (head.seq, head.hash, head.final) == (2, second.hash, False)


def test_sink_never_raises_for_a_failed_write(bundle: Any) -> None:
    sink = sink_of(bundle)
    result = sink.write(heartbeat(new_ulid()))  # not preceded by run.created
    assert result.status is WriteStatus.FAILED and not result.persisted
    assert result.seq is None and result.hash is None and result.error_class


def test_sink_system_events_use_their_own_sequence(bundle: Any) -> None:
    sink = sink_of(bundle)
    run_id = new_ulid()
    sink.write(run_created(run_id))
    assert sink.write(system_event()).seq == 1
    assert sink.head(EventScope.SYSTEM).seq == 1
    assert sink.head(EventScope.RUN, run_id).seq == 1


def test_sink_close_run_marks_final_and_refuses_later_writes(bundle: Any) -> None:
    sink = sink_of(bundle)
    run_id = new_ulid()
    sink.write(run_created(run_id))
    closed = sink.close_run(run_id, Outcome.NO_ACTION)
    assert closed.persisted
    assert sink.head(EventScope.RUN, run_id).final
    assert not sink.write(heartbeat(run_id)).persisted


def test_sink_blobs_are_stored_by_hash_of_the_redacted_bytes(bundle: Any) -> None:
    sink = sink_of(bundle)
    one, two = sink.put_blob(b"payload"), sink.put_blob(b"payload")
    assert one.status is WriteStatus.PERSISTED and one.sha256 == two.sha256
    assert sink.put_blob(b"other").sha256 != one.sha256


@pytest.mark.filterwarnings("ignore::UserWarning")
def test_sink_refuses_a_draft_with_an_unknown_type(bundle: Any) -> None:
    bad = EventDraft.model_construct(
        scope=EventScope.SYSTEM,
        run_id=None,
        type="nope",
        state=None,
        actor=Actor.SYSTEM,
        summary="x",
        data={},
    )
    assert not sink_of(bundle).write(bad).persisted


# -- StateStore (14 L78) ---------------------------------------------------------------------


def _kill(at: Any = None) -> KillSwitchRecord:
    return KillSwitchRecord(
        scope=KillScope.GLOBAL,
        engaged=True,
        reason="stop",
        actor=Actor.OPERATOR,
        channel=KillChannel.CLI,
        engaged_at=at or utc_now(),
    )


def test_state_kill_record_round_trip_and_cas(bundle: Any) -> None:
    store = state_of(bundle)
    assert store.read_kill_switch() is None
    first = _kill()
    store.engage_kill(first)
    assert store.read_kill_switch() == first
    store.engage_kill(_kill(first.engaged_at + timedelta(seconds=1)))
    with pytest.raises(StateConflict):
        store.rearm_kill(first.engaged_at, utc_now())
    current = store.read_kill_switch()
    cleared = store.rearm_kill(current.engaged_at, utc_now())
    assert not cleared.engaged and store.read_kill_switch() == cleared


def test_state_budget_stop_round_trip_and_cas(bundle: Any) -> None:
    store = state_of(bundle)
    assert store.read_budget_stop() is None
    stop = BudgetStop(engaged=True, cause=BudgetStopCause.LIFETIME_CAP, engaged_at=utc_now())
    store.engage_budget_stop(stop)
    assert store.read_budget_stop() == stop
    with pytest.raises(StateConflict):
        store.clear_budget_stop(stop.engaged_at + timedelta(seconds=1), utc_now())
    assert not store.clear_budget_stop(stop.engaged_at, utc_now()).engaged


def test_state_day_spend_adds_and_returns_the_new_total(bundle: Any) -> None:
    store = state_of(bundle)
    day = date(2026, 11, 27)
    assert store.read_day_spend(day).usd == Decimal("0")
    assert store.add_day_spend(day, Decimal("0.10")).usd == Decimal("0.10")
    assert store.add_day_spend(day, Decimal("0.05")).usd == Decimal("0.15")
    assert store.read_day_spend(day + timedelta(days=1)).usd == Decimal("0")


# -- LedgerReader (14 L78) -------------------------------------------------------------------


def test_ledger_is_a_projection_of_ledger_events(bundle: Any) -> None:
    sink, ledger = sink_of(bundle), ledger_of(bundle)
    run_id = new_ulid()
    sink.write(run_created(run_id))
    assert ledger.entries_for_run(run_id) == ()
    assert ledger.entry_by_key("k") is None
    assert ledger.open_intents() == ()
    intent = ledger_entry(run_id, "k", LedgerStatus.INTENT)
    assert sink.write(ledger_event(intent)).persisted
    assert ledger.entry_by_key("k") == intent
    assert ledger.open_intents() == (intent,)
    committed = ledger_entry(run_id, "k", LedgerStatus.COMMITTED)
    sink.write(ledger_event(committed))
    assert ledger.entry_by_key("k").status is LedgerStatus.COMMITTED
    assert ledger.open_intents() == ()
    assert [e.idempotency_key for e in ledger.entries_for_run(run_id)] == ["k"]


def test_evidence_is_a_projection_of_evidence_events(bundle: Any) -> None:
    sink = sink_of(bundle)
    run_id = new_ulid()
    sink.write(run_created(run_id))
    sink.write(evidence_event(run_id))
    assert len(bundle.index.evidence_for_run(run_id)) == 1
    assert EventType.EVIDENCE_RECORDED.value == "evidence.recorded"
