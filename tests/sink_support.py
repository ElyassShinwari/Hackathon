# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Shared helpers for the P2-03 tests: a test-only redactor double, event builders, an
independent chain verifier (stdlib `hmac` and `json` only) and the multiprocess workers.

Keys and secret-shaped strings are generated at runtime; none is ever written as a literal
(CLAUDE.md rule 2). The redactor double lives here, never in `src/`.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import secrets
from collections import Counter
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sentinel.audit.chain import Chain
from sentinel.audit.writer import EventWriter
from sentinel.domain.common import Actor, new_ulid, utc_now
from sentinel.domain.events import (
    EventDraft,
    EventScope,
    EventType,
    EvidenceRecordedData,
    KillRequestedData,
    LedgerEventData,
)
from sentinel.domain.evidence import (
    Evidence,
    EvidenceKind,
    EvidenceStatus,
    LedgerAction,
    LedgerEntry,
    LedgerStatus,
)
from sentinel.domain.run import KillChannel, KillScope, RunState
from sentinel.storage.layout import StorageLayout

#: The secret scanner's generic-api-key rule flags a value only above this Shannon entropy.
GENERIC_RULE_ENTROPY = 3.5


def _entropy(text: str) -> float:
    counts = Counter(text)
    return -sum(n / len(text) * math.log2(n / len(text)) for n in counts.values())


def new_key() -> str:
    """A fresh audit key (64 hex characters).

    P5-06c: drawn again while its fingerprint's entropy is above the scanner's generic-rule
    threshold. The export gate now also scans a trace raw, and `run.created` carries the
    fingerprint as `key_fingerprint`, which the generic rule flags for about 3 in 100 random
    keys (such a key can export no trace; tests/unit/audit/test_p506c_publishable_traces.py
    covers it). A test key never does, so a test that exports a trace never fails at random."""
    while True:
        key = secrets.token_hex(32)
        if _entropy(Chain(key).fingerprint()) <= GENERIC_RULE_ENTROPY:
            return key


class FakeRedactor:
    """Test double for the P2-06c redactor: replaces every registered secret value."""

    def __init__(self, *secrets_: str) -> None:
        self.secrets = list(secrets_)

    def register(self, secret: str) -> None:
        self.secrets.append(secret)

    def __call__(self, text: str) -> str:
        for secret in self.secrets:
            text = text.replace(secret, "[REDACTED]")
        return text


def make_writer(
    data_dir: Path, key: str | None = None, redactor: Any = None, **kwargs: Any
) -> EventWriter:
    return EventWriter(
        layout=StorageLayout(data_dir),
        audit_key=key if key is not None else new_key(),
        redactor=redactor if redactor is not None else FakeRedactor(),
        **kwargs,
    )


def run_created(run_id: str, *, summary: str = "run created") -> EventDraft:
    return EventDraft(
        scope=EventScope.RUN,
        run_id=run_id,
        type=EventType.RUN_CREATED,
        state=RunState.QUEUED,
        actor=Actor.OPERATOR,
        summary=summary,
        data={
            "work_item_id": new_ulid(),
            "profile": "judge",
            "trigger_actor": "operator",
            "trigger_channel": "cli",
            "provenance": "live",
            "key_fingerprint": "placeholder-fingerprint",
        },
    )


def heartbeat(
    run_id: str, *, summary: str = "tick", data: dict[str, Any] | None = None
) -> EventDraft:
    return EventDraft(
        scope=EventScope.RUN,
        run_id=run_id,
        type=EventType.HEARTBEAT,
        state=RunState.REPRODUCING,
        actor=Actor.SYSTEM,
        summary=summary,
        data=data or {},
    )


def system_event(reason: str = "operator stop") -> EventDraft:
    payload = KillRequestedData(
        channel=KillChannel.CLI,
        scope=KillScope.GLOBAL,
        actor=Actor.OPERATOR,
        reason=reason,
        requested_at=utc_now(),
    )
    return EventDraft(
        scope=EventScope.SYSTEM,
        type=EventType.KILL_REQUESTED,
        actor=Actor.OPERATOR,
        summary="kill requested",
        data=payload.model_dump(mode="json"),
    )


_LEDGER_TYPES = {
    LedgerStatus.INTENT: EventType.LEDGER_INTENT,
    LedgerStatus.COMMITTED: EventType.LEDGER_COMMITTED,
    LedgerStatus.FAILED: EventType.LEDGER_FAILED,
    LedgerStatus.IN_DOUBT: EventType.LEDGER_IN_DOUBT,
    LedgerStatus.COMPENSATED: EventType.LEDGER_COMPENSATED,
}


def ledger_entry(
    run_id: str, key: str, status: LedgerStatus, *, when: datetime | None = None
) -> LedgerEntry:
    now = when or utc_now()
    return LedgerEntry(
        run_id=run_id,
        action=LedgerAction.PUSH_BRANCH,
        target="sentinel/branch",
        idempotency_key=key,
        status=status,
        created_at=now,
        updated_at=now,
    )


def ledger_event(entry: LedgerEntry, *, system: bool = False) -> EventDraft:
    data = LedgerEventData(entry=entry).model_dump(mode="json")
    if system:
        return EventDraft(
            scope=EventScope.SYSTEM,
            type=_LEDGER_TYPES[entry.status],
            actor=Actor.SYSTEM,
            summary=f"ledger {entry.status.value}",
            data=data,
        )
    return EventDraft(
        scope=EventScope.RUN,
        run_id=entry.run_id,
        type=_LEDGER_TYPES[entry.status],
        state=RunState.PROPOSING,
        actor=Actor.SYSTEM,
        summary=f"ledger {entry.status.value}",
        data=data,
    )


def evidence_event(run_id: str) -> EventDraft:
    evidence = Evidence(
        run_id=run_id,
        kind=EvidenceKind.LINT_PASSED,
        status=EvidenceStatus.PASSED,
        ts=utc_now(),
        exit_code=0,
    )
    return EventDraft(
        scope=EventScope.RUN,
        run_id=run_id,
        type=EventType.EVIDENCE_RECORDED,
        state=RunState.VERIFYING,
        actor=Actor.SYSTEM,
        summary="lint passed",
        data=EvidenceRecordedData(evidence=evidence).model_dump(mode="json"),
    )


# -- an independent verifier: stdlib only, no sentinel code -----------------------------------


def canonical(fields: dict[str, Any]) -> bytes:
    body = {k: v for k, v in fields.items() if k != "hash"}
    return json.dumps(
        body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def genesis(key: str, trace_id: str) -> str:
    message = b"sentinel/trace-genesis/v1\x00" + trace_id.encode()
    return hmac.new(key.encode(), message, hashlib.sha256).hexdigest()


def read_lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_bytes().splitlines() if line]


def check_chain(path: Path, key: str, trace_id: str) -> int:
    """Recompute every hash of a clean trace; return the number of events. Asserts on a defect."""
    prev = genesis(key, trace_id)
    count = 0
    for count, event in enumerate(read_lines(path), start=1):  # noqa: B007
        assert event["seq"] == count, "seq is gap-free"
        assert event["prev_hash"] == prev
        expected = hmac.new(
            key.encode(), prev.encode("ascii") + canonical(event), hashlib.sha256
        ).hexdigest()
        assert event["hash"] == expected
        prev = event["hash"]
    return count


def run_trace_path(data_dir: Path, run_id: str) -> Path:
    return StorageLayout(data_dir).run_trace_path(run_id)


# -- multiprocess workers (spawned; they import this module) -----------------------------------


def worker_write(data_dir: str, key: str, run_id: str, count: int, tag: str) -> list[int]:
    writer = make_writer(Path(data_dir), key)
    seqs = []
    for i in range(count):
        result = writer.write(heartbeat(run_id, summary=f"{tag}-{i}"))
        assert result.persisted, result
        seqs.append(result.seq)
    writer.close()
    return seqs


def worker_write_system(data_dir: str, key: str, count: int) -> list[int]:
    writer = make_writer(Path(data_dir), key)
    seqs = []
    for _ in range(count):
        result = writer.write(system_event())
        assert result.persisted, result
        seqs.append(result.seq)
    writer.close()
    return seqs


def worker_read_state(data_dir: str, day: str) -> dict[str, Any]:
    from datetime import date

    from sentinel.storage.db import Database
    from sentinel.storage.layout import StorageLayout as Layout
    from sentinel.storage.state import SqliteStateStore

    store = SqliteStateStore(Database(Layout(Path(data_dir)).db_path))
    kill = store.read_kill_switch()
    stop = store.read_budget_stop()
    return {
        "kill_engaged": None if kill is None else kill.engaged,
        "stop_engaged": None if stop is None else stop.engaged,
        "spend": str(store.read_day_spend(date.fromisoformat(day)).usd),
    }


def usd(value: str) -> Decimal:
    return Decimal(value)
