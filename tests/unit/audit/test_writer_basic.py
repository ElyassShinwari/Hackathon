# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The write path: valid events, validation, redaction, chain, closing, blobs, bus
(P2-03 acceptance (a), (f), (g), (h), (i), (l), (n), (o), (p), (q))."""

from __future__ import annotations

import os
import secrets
import sqlite3
import stat
from pathlib import Path

import pytest

from sentinel.audit.chain import ChainKeyError
from sentinel.audit.writer import EventWriter
from sentinel.domain.common import Actor, new_ulid
from sentinel.domain.events import EventDraft, EventScope, EventType, Outcome
from sentinel.domain.run import RunState
from sentinel.storage.layout import StorageLayout
from sink_support import (
    FakeRedactor,
    check_chain,
    genesis,
    heartbeat,
    make_writer,
    new_key,
    read_lines,
    run_created,
    run_trace_path,
    system_event,
)


@pytest.fixture
def key() -> str:
    return new_key()


@pytest.fixture
def writer(tmp_path: Path, key: str) -> EventWriter:
    w = make_writer(tmp_path / "data", key)
    yield w
    w.close()


def test_a_valid_event_is_one_line_one_index_row_and_seq_increments(
    writer: EventWriter, tmp_path: Path, key: str
) -> None:
    run_id = new_ulid()
    first = writer.write(run_created(run_id))
    second = writer.write(heartbeat(run_id))
    assert first.persisted and first.seq == 1 and first.hash
    assert second.persisted and second.seq == 2
    path = run_trace_path(tmp_path / "data", run_id)
    assert len(path.read_bytes().splitlines()) == 2
    rows = writer.database.connection().execute("SELECT seq FROM events ORDER BY seq").fetchall()
    assert [r["seq"] for r in rows] == [1, 2]
    assert check_chain(path, key, run_id) == 2
    assert writer.head(EventScope.RUN, run_id).seq == 2


def test_p_hashes_recompute_and_first_prev_hash_differs_between_traces(
    writer: EventWriter, tmp_path: Path, key: str
) -> None:
    a, b = new_ulid(), new_ulid()
    for run_id in (a, b):
        writer.write(run_created(run_id))
        writer.write(heartbeat(run_id))
    writer.write(system_event())
    lines_a = read_lines(run_trace_path(tmp_path / "data", a))
    lines_b = read_lines(run_trace_path(tmp_path / "data", b))
    assert lines_a[0]["prev_hash"] == genesis(key, a) != lines_b[0]["prev_hash"]
    check_chain(run_trace_path(tmp_path / "data", a), key, a)
    check_chain(run_trace_path(tmp_path / "data", b), key, b)
    check_chain(StorageLayout(tmp_path / "data").system_trace_path, key, "system")


def test_the_same_content_in_another_trace_gives_a_different_hash(
    writer: EventWriter, tmp_path: Path
) -> None:
    a, b = new_ulid(), new_ulid()
    ra = writer.write(run_created(a, summary="same"))
    rb = writer.write(run_created(b, summary="same"))
    assert ra.hash != rb.hash


def test_run_created_gets_the_key_fingerprint_from_the_writer(
    writer: EventWriter, tmp_path: Path
) -> None:
    run_id = new_ulid()
    writer.write(run_created(run_id))
    event = read_lines(run_trace_path(tmp_path / "data", run_id))[0]
    assert event["data"]["key_fingerprint"] != "placeholder-fingerprint"
    assert len(event["data"]["key_fingerprint"]) == 16


def test_h_system_events_go_to_the_system_trace_with_their_own_sequence(
    writer: EventWriter, tmp_path: Path
) -> None:
    run_id = new_ulid()
    writer.write(run_created(run_id))
    r1, r2 = writer.write(system_event()), writer.write(system_event("again"))
    assert (r1.seq, r2.seq) == (1, 2)
    lines = read_lines(StorageLayout(tmp_path / "data").system_trace_path)
    assert [line["scope"] for line in lines] == ["system", "system"]
    assert all(line["run_id"] is None for line in lines)
    assert writer.head(EventScope.SYSTEM).seq == 2
    assert writer.head(EventScope.RUN, run_id).seq == 1


@pytest.mark.filterwarnings("ignore::UserWarning")
def test_l_invalid_events_are_refused_and_nothing_is_written(
    writer: EventWriter, tmp_path: Path
) -> None:
    run_id = new_ulid()
    # The first event of a run trace must be run.created.
    result = writer.write(heartbeat(run_id))
    assert not result.persisted and result.error_class == "invalid_event"
    assert not run_trace_path(tmp_path / "data", run_id).exists()
    # Models built without validation: a missing required field, an unknown type.
    missing = EventDraft.model_construct(
        scope=EventScope.RUN,
        run_id=run_id,
        type=EventType.HEARTBEAT,
        state=None,
        actor=Actor.SYSTEM,
        summary="x",
        data={},
    )
    unknown = EventDraft.model_construct(
        scope=EventScope.RUN,
        run_id=run_id,
        type="not.a.type",
        state=RunState.QUEUED,
        actor=Actor.SYSTEM,
        summary="x",
        data={},
    )
    for bad in (missing, unknown, "not a draft", None):
        assert writer.write(bad).error_class == "invalid_event"  # type: ignore[arg-type]
    assert not run_trace_path(tmp_path / "data", run_id).exists()
    # A typed payload whose data was mutated after construction is caught too.
    writer.write(run_created(run_id))
    transition = EventDraft(
        scope=EventScope.RUN,
        run_id=run_id,
        type=EventType.STATE_TRANSITION,
        state=RunState.TRIAGING,
        actor=Actor.SYSTEM,
        summary="t",
        data={"from_state": "QUEUED", "to_state": "TRIAGING"},
    )
    transition.data["to_state"] = "NOT_A_STATE"
    assert writer.write(transition).error_class == "invalid_event"
    assert writer.head(EventScope.RUN, run_id).seq == 1


def test_trace_closed_cannot_be_written_directly(writer: EventWriter) -> None:
    run_id = new_ulid()
    writer.write(run_created(run_id))
    draft = EventDraft(
        scope=EventScope.RUN,
        run_id=run_id,
        type=EventType.TRACE_CLOSED,
        state=RunState.ENDED,
        actor=Actor.SYSTEM,
        summary="x",
        data={"final_seq": 1, "outcome": "FIXED"},
    )
    assert writer.write(draft).error_class == "use_close_run"


def test_i_a_closed_run_refuses_writes_and_the_anchor_is_final(
    writer: EventWriter, tmp_path: Path, key: str
) -> None:
    run_id = new_ulid()
    writer.write(run_created(run_id))
    writer.write(heartbeat(run_id))
    closed = writer.close_run(run_id, Outcome.FIXED)
    assert closed.persisted and closed.seq == 3
    last = read_lines(run_trace_path(tmp_path / "data", run_id))[-1]
    assert last["type"] == "trace.closed"
    assert last["data"] == {"final_seq": 2, "outcome": "FIXED"}
    again = writer.write(heartbeat(run_id))
    assert not again.persisted and again.error_class == "trace_closed"
    assert writer.close_run(run_id, Outcome.FIXED).error_class == "trace_closed"
    anchor = writer.index.anchor(EventScope.RUN, run_id)
    assert anchor and anchor.final and anchor.seq == 3 and anchor.hash == closed.hash
    assert writer.index.head(EventScope.RUN, run_id).final
    assert writer.head(EventScope.RUN, run_id).final
    assert check_chain(run_trace_path(tmp_path / "data", run_id), key, run_id) == 3


def test_close_run_for_an_unknown_run_fails(writer: EventWriter) -> None:
    assert writer.close_run(new_ulid(), Outcome.FIXED).error_class == "no_such_trace"
    assert writer.close_run("not-a-ulid", Outcome.FIXED).error_class == "invalid_event"


def test_q_the_sqlite_head_follows_every_event(writer: EventWriter) -> None:
    run_id = new_ulid()
    for draft in (run_created(run_id), heartbeat(run_id), heartbeat(run_id)):
        result = writer.write(draft)
        anchor = writer.index.anchor(EventScope.RUN, run_id)
        assert anchor and anchor.seq == result.seq and anchor.hash == result.hash
        assert not anchor.final and not anchor.rebuilt


def test_f_a_registered_secret_appears_nowhere_on_disk(tmp_path: Path, key: str) -> None:
    secret = "tok_" + secrets.token_hex(16)
    redactor = FakeRedactor()
    redactor.register(secret)
    w = make_writer(tmp_path / "data", key, redactor)
    run_id = new_ulid()
    w.write(run_created(run_id, summary=f"found {secret} here"))
    result = w.write(
        heartbeat(
            run_id,
            summary=f"s {secret}",
            data={"a": secret, "nested": {"b": [secret, 1, None]}, secret: "as a key"},
        )
    )
    assert result.persisted
    blob = w.put_blob(f"output with {secret} inside".encode())
    assert blob.status.value == "persisted"
    w.close()
    needle = secret.encode()
    hits = [p for p in (tmp_path / "data").rglob("*") if p.is_file() and needle in p.read_bytes()]
    assert hits == []
    stored = (tmp_path / "data" / "blobs" / blob.sha256[:2] / blob.sha256).read_bytes()
    assert stored == b"output with [REDACTED] inside"


def test_f_a_redactor_that_raises_means_not_persisted(tmp_path: Path, key: str) -> None:
    def broken(_: str) -> str:
        raise RuntimeError("redactor down")

    w = make_writer(tmp_path / "data", key, broken)
    run_id = new_ulid()
    result = w.write(run_created(run_id))
    assert not result.persisted and result.error_class == "redaction_failed"
    assert not run_trace_path(tmp_path / "data", run_id).exists()
    assert w.put_blob(b"data").error_class == "redaction_failed"
    assert [p for p in (tmp_path / "data" / "blobs").rglob("*") if p.is_file()] == []


def test_a_redactor_that_breaks_validation_means_not_persisted(tmp_path: Path, key: str) -> None:
    def add_newline(text: str) -> str:
        return text + "\n"

    w = make_writer(tmp_path / "data", key, add_newline)
    result = w.write(run_created(new_ulid()))
    assert result.error_class == "redaction_invalid"


def test_g_a_writer_without_a_redactor_does_not_construct(tmp_path: Path, key: str) -> None:
    layout = StorageLayout(tmp_path / "data")
    with pytest.raises(TypeError):
        EventWriter(layout=layout, audit_key=key, redactor=None)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        EventWriter(layout=layout, audit_key=key)  # type: ignore[call-arg]


@pytest.mark.parametrize("bad_key", [None, "", "x" * 31, b"y" * 31])
def test_o_no_key_or_a_short_key_means_no_writer(tmp_path: Path, bad_key: object) -> None:
    with pytest.raises(ChainKeyError):
        EventWriter(layout=StorageLayout(tmp_path / "data"), audit_key=bad_key, redactor=str)  # type: ignore[arg-type]
    assert not (tmp_path / "data" / "sentinel.db").exists()


def test_n_wal_foreign_keys_busy_timeout_and_schema_version(tmp_path: Path, key: str) -> None:
    w = make_writer(tmp_path / "data", key, busy_timeout_s=2.5)
    conn = w.database.connection()
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 2500
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {
        "traces",
        "events",
        "runs",
        "evidence",
        "ledger",
        "kill_switch",
        "budget_stop",
        "day_spend",
    } <= tables
    with pytest.raises(sqlite3.IntegrityError):  # foreign keys are enforced
        conn.execute(
            "INSERT INTO events VALUES ('missing', 1, 't', 'x', NULL, 'system', 'h', 0, 1)"
        )


def test_data_directory_is_owner_only(tmp_path: Path, key: str) -> None:
    data = tmp_path / "data"
    data.mkdir(mode=0o755)
    w = make_writer(data, key)
    run_id = new_ulid()
    w.write(run_created(run_id))
    layout = StorageLayout(data)
    for directory in (data, layout.traces_dir, layout.runs_dir, layout.blobs_dir):
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE(layout.db_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(run_trace_path(data, run_id).stat().st_mode) == 0o600


def test_an_event_over_the_size_cap_is_refused_and_not_written(tmp_path: Path, key: str) -> None:
    w = make_writer(tmp_path / "data", key, max_event_bytes=4096)
    run_id = new_ulid()
    assert w.write(run_created(run_id)).persisted
    size = run_trace_path(tmp_path / "data", run_id).stat().st_size
    big = w.write(heartbeat(run_id, data={"payload": "x" * 5000}))
    assert not big.persisted and big.error_class == "too_large"
    assert run_trace_path(tmp_path / "data", run_id).stat().st_size == size
    assert w.write(heartbeat(run_id)).seq == 2


def test_blobs_are_stored_by_hash_of_the_redacted_bytes(writer: EventWriter) -> None:
    first = writer.put_blob(b"hello")
    second = writer.put_blob(b"hello")
    assert first.sha256 == second.sha256
    assert first.sha256 == "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
    assert writer.put_blob(b"\xff\xfe").error_class == "blob_not_text"
    assert writer.put_blob("not bytes").error_class == "invalid_blob"  # type: ignore[arg-type]


def test_the_bus_delivers_after_commit_and_drops_a_slow_subscriber(writer: EventWriter) -> None:
    run_id = new_ulid()
    fast = writer.bus.subscribe(maxsize=100)
    slow = writer.bus.subscribe(maxsize=1)
    for draft in (run_created(run_id), heartbeat(run_id), heartbeat(run_id)):
        assert writer.write(draft).persisted  # the slow subscriber never blocks or fails a write
    assert [fast.get_nowait().seq for _ in range(3)] == [1, 2, 3]
    assert slow.dropped and writer.bus.dropped_count == 1
    assert slow.get_nowait().seq == 1


def test_head_of_an_empty_trace(writer: EventWriter) -> None:
    head = writer.head(EventScope.SYSTEM)
    assert head.seq == 0 and head.hash is None and not head.final
    with pytest.raises(ValueError):
        writer.head(EventScope.RUN, "not-a-ulid")


def test_per_event_time_is_recorded(
    writer: EventWriter, capsys: pytest.CaptureFixture[str]
) -> None:
    import time

    run_id = new_ulid()
    writer.write(run_created(run_id))
    start = time.perf_counter()
    count = 200
    for _ in range(count):
        assert writer.write(heartbeat(run_id)).persisted
    per_event_ms = (time.perf_counter() - start) / count * 1000
    # Local measurement on the test machine, not a benchmark claim (CL rule 3).
    with capsys.disabled():
        print(
            f"\n[local measurement] writer per-event time: {per_event_ms:.2f} ms ({count} events)"
        )
    assert per_event_ms < 100
    assert os.path.exists(run_trace_path(writer.layout.data_dir, run_id))
