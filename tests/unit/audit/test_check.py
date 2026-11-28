# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`trace check` completeness findings and the strict blob reader (P4-04; AUD-04, AUD-06)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest
from test_verify import outcome_event

from sentinel.audit.blobs import BlobRefused, read_blob, write_blob
from sentinel.audit.check import check_trace
from sentinel.domain.common import Actor, Provenance, new_ulid
from sentinel.domain.events import EventDraft, EventScope, EventType, LlmRequestData
from sentinel.domain.evidence import LedgerStatus
from sentinel.domain.run import Outcome, RunState
from sentinel.storage.layout import StorageLayout
from sink_support import (
    ledger_entry,
    ledger_event,
    make_writer,
    new_key,
    run_created,
    run_trace_path,
)


def fails(findings: list) -> list[str]:
    return [f.message for f in findings if f.level == "FAIL"]


def trace(tmp_path: Path, *, close: bool = True, outcomes: int = 1):
    data = tmp_path / "data"
    writer = make_writer(data, new_key())
    run_id = new_ulid()
    assert writer.write(run_created(run_id)).persisted
    for _ in range(outcomes):
        assert writer.write(outcome_event(run_id, Outcome.NO_ACTION)).persisted
    if close:
        assert writer.close_run(run_id, Outcome.NO_ACTION).persisted
    return data, run_id


def run_check(data: Path, run_id: str) -> list:
    return check_trace(
        run_trace_path(data, run_id),
        StorageLayout(data),
        max_file_bytes=1 << 24,
        max_line_bytes=1 << 20,
    )


def test_complete_trace_has_no_fail(tmp_path: Path) -> None:
    data, run_id = trace(tmp_path)
    assert fails(run_check(data, run_id)) == []


def test_missing_closing_and_two_outcomes(tmp_path: Path) -> None:
    data, run_id = trace(tmp_path, close=False)
    assert any("no trace.closed" in m for m in fails(run_check(data, run_id)))
    data2, run2 = trace(tmp_path / "b", outcomes=2)
    assert any("2 run.outcome" in m for m in fails(run_check(data2, run2)))


def test_orphan_intent_fails_and_missing_blob_names_the_event(tmp_path: Path) -> None:
    data = tmp_path / "data"
    writer = make_writer(data, new_key())
    run_id = new_ulid()
    assert writer.write(run_created(run_id)).persisted
    entry = ledger_entry(run_id, "k1", LedgerStatus.INTENT)
    assert writer.write(ledger_event(entry)).persisted
    request = LlmRequestData(
        role="triage",
        model="scripted",
        attempt=1,
        prompt_id="p",
        prompt_sha256="a" * 64,
        reservation_usd="0.01",
        input_blob="b" * 64,
        provenance=Provenance.SCRIPTED,
    )
    draft = EventDraft(
        scope=EventScope.RUN,
        run_id=run_id,
        type=EventType.LLM_REQUEST,
        state=RunState.QUEUED,
        actor=Actor.SYSTEM,
        summary="llm request",
        data=request.model_dump(mode="json"),
    )
    assert writer.write(draft).persisted
    messages = fails(run_check(data, run_id))
    assert any("ledger entry still INTENT" in m for m in messages)
    assert any("input_blob" in m and "missing" in m for m in messages)
    assert any("llm.request with no response" in m for m in messages)


def test_torn_tail_is_a_fail_with_its_offset(tmp_path: Path) -> None:
    data, run_id = trace(tmp_path)
    path = run_trace_path(data, run_id)
    size = path.stat().st_size
    with path.open("ab") as handle:
        handle.write(b'{"seq": 99, "ty')
    messages = fails(run_check(data, run_id))
    assert any(f"torn last line at byte offset {size}" in m for m in messages)


def test_blob_reader_is_strict(tmp_path: Path) -> None:
    layout = StorageLayout(tmp_path / "data")
    sha = write_blob(layout, b"model input")
    assert read_blob(layout, sha) == b"model input"
    for bad in ("../" + sha, sha.upper(), sha[:-1], sha + "0", "/etc/passwd", ""):
        with pytest.raises(BlobRefused):
            read_blob(layout, bad)
    layout.blob_path(sha).write_bytes(b"altered")
    with pytest.raises(BlobRefused, match="does not match"):
        read_blob(layout, sha)
    link_sha = hashlib.sha256(b"target").hexdigest()
    target = tmp_path / "target"
    target.write_bytes(b"target")
    layout.blob_path(link_sha).parent.mkdir(parents=True, exist_ok=True)
    os.symlink(target, layout.blob_path(link_sha))
    with pytest.raises(BlobRefused, match="symlink"):
        read_blob(layout, link_sha)
