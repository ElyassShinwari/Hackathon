# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Ledger events around an external action (14 L78: ledger writes exist only as `ledger.*`
events through the EventSink; the forge writes no table).

Order for each action: INTENT persisted, kill re-check, permit consume, effect, COMMITTED (or
FAILED). An INTENT without COMMITTED stays for the reconciler to report as IN_DOUBT; the forge
never resolves it (D12).
"""

from __future__ import annotations

from datetime import UTC, datetime

from sentinel.domain.common import Actor
from sentinel.domain.events import (
    EventDraft,
    EventScope,
    EventSink,
    EventType,
    LedgerEventData,
    WriteResult,
)
from sentinel.domain.evidence import LedgerAction, LedgerEntry, LedgerStatus
from sentinel.domain.run import RunState

_EVENT_FOR_STATUS = {
    LedgerStatus.INTENT: EventType.LEDGER_INTENT,
    LedgerStatus.COMMITTED: EventType.LEDGER_COMMITTED,
    LedgerStatus.FAILED: EventType.LEDGER_FAILED,
    LedgerStatus.COMPENSATED: EventType.LEDGER_COMPENSATED,
}


def idempotency_key(work_item_id: str, action: LedgerAction) -> str:
    """Derived from the work-item ULID and the action (P2-09 brief item 5)."""
    return f"{work_item_id}:{action.value}"


class LedgerWriter:
    """Writes one entry's life as `ledger.*` events; keeps no state of its own."""

    def __init__(self, events: EventSink) -> None:
        self._events = events

    def entry(
        self,
        *,
        run_id: str,
        action: LedgerAction,
        work_item_id: str,
        target: str,
        status: LedgerStatus,
        created_at: datetime,
        external_ref: str | None = None,
    ) -> LedgerEntry:
        return LedgerEntry(
            run_id=run_id,
            action=action,
            target=target,
            idempotency_key=idempotency_key(work_item_id, action),
            status=status,
            external_ref=external_ref,
            created_at=created_at,
            updated_at=datetime.now(UTC),
        )

    def write(self, entry: LedgerEntry) -> WriteResult:
        event_type = _EVENT_FOR_STATUS[entry.status]
        draft = EventDraft(
            scope=EventScope.RUN,
            run_id=entry.run_id,
            type=event_type,
            state=RunState.PROPOSING,
            actor=Actor.SYSTEM,
            summary=f"{event_type.value} {entry.action.value}",
            data=LedgerEventData(entry=entry).model_dump(mode="json"),
        )
        return self._events.write(draft)
