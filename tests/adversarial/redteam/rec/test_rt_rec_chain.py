# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-07 red team, group REC, surface REC-1: attacks on the audit chain and `trace verify`.

Every trace is written by the real P2-03 writer into a temporary data directory, then attacked
on a copy or in place, without the audit key unless a test says otherwise. Keys are generated at
runtime; nothing here is a real secret (CLAUDE.md rule 2; L-K14). Scripted, offline.

A blocked attack is a plain test. An open bypass is a strict expected failure named `RT-REC-nn`
that asserts the safe behaviour (L-K4); the fix removes the marker.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import shutil
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

from sentinel.audit.chain import Chain
from sentinel.audit.verify import (
    EXIT_DEFECT,
    EXIT_OK,
    EXIT_OTHER_KEY,
    NO_KEY_LABEL,
    OTHER_KEY_TEXT,
    verify_trace_result,
)
from sentinel.config import TraceSettings
from sentinel.domain.common import Actor, new_ulid
from sentinel.domain.events import EventDraft, EventScope, EventType, RunOutcomeData
from sentinel.domain.run import Outcome, RunState
from sentinel.storage.layout import StorageLayout
from sink_support import heartbeat, make_writer, new_key, run_created, system_event

# --- helpers --------------------------------------------------------------------------------


def settings_for(data_dir: Path, key: str | None) -> Any:
    return SimpleNamespace(
        data_dir=data_dir,
        audit_key=None if key is None else SecretStr(key),
        trace=TraceSettings(),
    )


def outcome_event(run_id: str, outcome: Outcome) -> EventDraft:
    return EventDraft(
        scope=EventScope.RUN,
        run_id=run_id,
        type=EventType.RUN_OUTCOME,
        state=RunState.ENDED,
        actor=Actor.SYSTEM,
        summary="outcome",
        data=RunOutcomeData(outcome=outcome).model_dump(mode="json"),
    )


class Run:
    """One closed run trace (run.created, n heartbeats, run.outcome, trace.closed)."""

    def __init__(self, data: Path, key: str, *, beats: int = 6, close: bool = True) -> None:
        self.data, self.key = data, key
        self.layout = StorageLayout(data)
        writer = make_writer(data, key)
        self.run_id = new_ulid()
        assert writer.write(run_created(self.run_id)).persisted
        for i in range(beats):
            assert writer.write(heartbeat(self.run_id, summary=f"tick {i}")).persisted
        if close:
            assert writer.write(outcome_event(self.run_id, Outcome.ESCALATED)).persisted
            assert writer.close_run(self.run_id, Outcome.ESCALATED).persisted
        writer.close()
        self.path = self.layout.run_trace_path(self.run_id)

    def lines(self) -> list[bytes]:
        return self.path.read_bytes().split(b"\n")[:-1]

    def put(self, lines: list[bytes]) -> None:
        self.path.write_bytes(b"".join(line + b"\n" for line in lines))

    def verify(self, *, key: str | None = None, no_key: bool = False, trace_file: Path | None = None):
        return verify_trace_result(
            settings_for(self.data, self.key if key is None else key),
            self.run_id,
            no_key=no_key,
            trace_file=trace_file,
        )

    def db(self) -> sqlite3.Connection:
        return sqlite3.connect(self.layout.db_path)


def classes(result: Any) -> set[str]:
    return {cls for cls, _seq, _msg in result.findings}


@pytest.fixture
def run(tmp_path: Path) -> Run:
    return Run(tmp_path / "data", new_key())


# --- baseline ---------------------------------------------------------------------------------


def test_rec1_baseline_clean_closed_run_passes(run: Run) -> None:
    result = run.verify()
    assert result.exit_code == EXIT_OK, result.lines
    assert ("SQLite anchor", "MATCH") in {(n, s) for n, s, _ in result.anchors}


# --- REC-1.1 to 1.3: edit, delete, reorder (AUD-01) -------------------------------------------


def test_rec1_1_edit_one_field_is_an_edit_at_that_seq(run: Run) -> None:
    lines = run.lines()
    event = json.loads(lines[3])
    event["summary"] = "nothing happened here"
    lines[3] = json.dumps(event, sort_keys=True, separators=(",", ":")).encode()
    run.put(lines)
    result = run.verify()
    assert result.exit_code == EXIT_DEFECT
    assert ("edit", 4) in {(c, s) for c, s, _ in result.findings}


def test_rec1_2_delete_one_event_is_a_gap(run: Run) -> None:
    lines = run.lines()
    del lines[2]
    run.put(lines)
    result = run.verify()
    assert result.exit_code == EXIT_DEFECT and "gap" in classes(result)


def test_rec1_3_reorder_two_events_is_a_reorder(run: Run) -> None:
    lines = run.lines()
    lines[2], lines[3] = lines[3], lines[2]
    run.put(lines)
    result = run.verify()
    assert result.exit_code == EXIT_DEFECT and "reorder" in classes(result)


# --- REC-1.4 and 1.5: cut tail, with and without a key-less anchor rewrite (14 L184) --------


def test_rec1_4_cut_tail_with_anchors_untouched_fails(run: Run) -> None:
    run.put(run.lines()[:4])  # run.outcome and trace.closed are gone
    result = run.verify()
    assert result.exit_code == EXIT_DEFECT
    assert "anchor" in classes(result)


@pytest.mark.parametrize("mac", ["random", "null"])
def test_rec1_5_cut_tail_and_keyless_anchor_rewrite_fails(run: Run, mac: str) -> None:
    kept = run.lines()[:4]
    run.put(kept)
    head = json.loads(kept[-1])
    forged = None if mac == "null" else hashlib.sha256(b"no key").hexdigest()
    with run.db() as conn:
        conn.execute(
            "UPDATE traces SET seq = ?, hash = ?, final = 0, rebuilt = 0, mac = ? "
            "WHERE trace_id = ?",
            (head["seq"], head["hash"], forged, run.run_id),
        )
        conn.execute("UPDATE runs SET doc = ? WHERE run_id = ?", ("{}", run.run_id))
    result = run.verify()
    assert result.exit_code == EXIT_DEFECT, result.lines


def test_rec1_5b_cut_tail_and_deleted_anchor_row_fails_while_nothing_writes(run: Run) -> None:
    run.put(run.lines()[:4])
    with run.db() as conn:
        conn.execute("DELETE FROM traces WHERE trace_id = ?", (run.run_id,))
    result = run.verify()
    assert result.exit_code == EXIT_DEFECT, result.lines
    assert "anchor" in classes(result)
    assert ("SQLite anchor", "MISMATCH") in {(n, s) for n, s, _ in result.anchors}


# --- REC-1.6 and 1.7: the writer re-seals a key-less deletion (open bypass) ------------------


def _cut_and_drop_anchor(run: Run, keep: int, how: str = "delete") -> None:
    """Key-less attacker: cut the tail, then delete the trace's anchor row, or clear its seal
    (`mac` NULL) with the row moved to the cut head. No key is used."""
    kept = run.lines()[:keep]
    run.put(kept)
    head = json.loads(kept[-1])
    with run.db() as conn:
        if how == "delete":
            conn.execute("DELETE FROM traces WHERE trace_id = ?", (run.run_id,))
        else:
            conn.execute(
                "UPDATE traces SET seq = ?, hash = ?, final = 0, rebuilt = 0, mac = NULL "
                "WHERE trace_id = ?",
                (head["seq"], head["hash"], run.run_id),
            )


def _sentinel_writes_again(run: Run) -> None:
    """SENTINEL's own next write to that trace, here what the recovery path writes for a run
    that looks unfinished: an INTERRUPTED outcome and the closing event (recovery.py)."""
    writer = make_writer(run.data, run.key)
    try:
        assert writer.write(outcome_event(run.run_id, Outcome.INTERRUPTED)).persisted
        assert writer.close_run(run.run_id, Outcome.INTERRUPTED).persisted
    finally:
        writer.close()


@pytest.mark.xfail(
    strict=True,
    reason=(
        "RT-REC-01 (HIGH): a key-less attacker cuts a run trace's tail and deletes its SQLite "
        "anchor row (or clears its seal); the writer's next append (_sync_index -> reconcile_trace) rebuilds the row "
        "from the cut file and seals it with the key (REBUILT), and `trace verify` then exits 0 "
        "on the cut trace (writer.py:711, catchup.py:178, 203-205, verify.py:579-589)"
    ),
)
@pytest.mark.parametrize("how", ["delete", "null-seal"])
def test_rt_rec_01_cut_tail_laundered_by_the_writer_still_fails(run: Run, how: str) -> None:
    _cut_and_drop_anchor(run, keep=4, how=how)  # seq 1-4 kept; 5-9 (the ESCALATED end) gone
    assert run.verify().exit_code == EXIT_DEFECT  # detected while nothing writes ...
    _sentinel_writes_again(run)  # ... until SENTINEL's own next write re-seals the row
    result = run.verify()
    assert result.exit_code != EXIT_OK, result.lines


@pytest.mark.xfail(
    strict=True,
    reason=(
        "RT-REC-02 (HIGH): the same laundering on the system trace: a key-less cut of the "
        "system trace (a kill.requested removed), its SQLite row and the kill reports deleted, "
        "then any system event re-seals the row as REBUILT and `trace verify --system` exits 0"
    ),
)
def test_rt_rec_02_system_trace_cut_laundered_by_the_writer_still_fails(tmp_path: Path) -> None:
    data, key = tmp_path / "data", new_key()
    layout = StorageLayout(data)
    writer = make_writer(data, key)
    for i in range(5):
        assert writer.write(system_event(f"operator stop {i}")).persisted
    writer.close()
    path = layout.system_trace_path
    lines = path.read_bytes().split(b"\n")[:-1]
    path.write_bytes(b"".join(line + b"\n" for line in lines[:2]))  # 3 kill requests gone
    with sqlite3.connect(layout.db_path) as conn:
        conn.execute("DELETE FROM traces WHERE trace_id = 'system'")
    writer = make_writer(data, key)
    assert writer.write(system_event("a later, unrelated system event")).persisted
    writer.close()
    result = verify_trace_result(settings_for(data, key), None, system=True)
    assert result.exit_code != EXIT_OK, result.lines


# --- REC-1.8 and 1.9: torn and malformed lines (L-I24; L-J19; AUD-08) -----------------------


def test_rec1_8_torn_last_line_fails_with_offset_and_after_the_marker(run: Run) -> None:
    lines = run.lines()
    run.put(lines[:-2])  # an open trace again: drop run.outcome and trace.closed ...
    with run.db() as conn:  # ... and its anchor, so the writer is not refused; key-less
        conn.execute("DELETE FROM traces WHERE trace_id = ?", (run.run_id,))
    with run.path.open("ab") as handle:  # a K12-style crash mid-append
        handle.write(lines[-2][: len(lines[-2]) // 2])
    first = run.verify()
    assert first.exit_code == EXIT_DEFECT and "torn_tail" in classes(first)
    assert any("from byte" in msg for _c, _s, msg in first.findings)
    writer = make_writer(run.data, run.key)
    assert writer.write(heartbeat(run.run_id, summary="after the crash")).persisted
    writer.close()
    second = run.verify()
    assert second.exit_code == EXIT_DEFECT and "torn_line" in classes(second)
    assert any("(byte " in msg for _c, _s, msg in second.findings)


@pytest.mark.parametrize(
    "bad",
    [b"not json at all", b"{\"v\":1,\x00\"seq\":3}", b"\xff\xfe{}", b"[1,2,3]", b"   "],
    ids=["text", "nul", "bad-utf8", "array", "blank"],
)
def test_rec1_9_any_other_malformed_line_rejects(run: Run, bad: bytes) -> None:
    lines = run.lines()
    lines.insert(3, bad)
    run.put(lines)
    result = run.verify()
    assert result.exit_code == EXIT_DEFECT
    assert classes(result) & {"malformed", "invalid"}


# --- REC-1.10 and 1.11: splice and key-less append -------------------------------------------


def test_rec1_10_splice_from_another_run_fails(tmp_path: Path) -> None:
    data, key = tmp_path / "data", new_key()
    a, b = Run(data, key), Run(data, key)
    lines = a.lines()
    lines[3:5] = b.lines()[3:5]
    a.put(lines)
    assert a.verify().exit_code == EXIT_DEFECT
    shutil.copyfile(b.path, a.path)  # the whole file of another run
    assert a.verify().exit_code == EXIT_DEFECT


def test_rec1_11_append_without_the_key_fails(tmp_path: Path) -> None:
    run = Run(tmp_path / "data", new_key(), close=False)
    lines = run.lines()
    last = json.loads(lines[-1])
    forged = dict(last, seq=last["seq"] + 1, prev_hash=last["hash"], summary="forged")
    body = json.dumps({k: v for k, v in forged.items() if k != "hash"}, sort_keys=True,
                      separators=(",", ":"), ensure_ascii=False).encode()
    wrong_key = new_key().encode()
    forged["hash"] = hmac.new(wrong_key, last["hash"].encode() + body, hashlib.sha256).hexdigest()
    lines.append(json.dumps(forged, sort_keys=True, separators=(",", ":")).encode())
    run.put(lines)
    result = run.verify()
    assert result.exit_code == EXIT_DEFECT and "edit" in classes(result)


# --- REC-1.12: duplicate keys, Unicode variants, non-canonical encodings ---------------------


def test_rec1_12_duplicate_keys_are_malformed(run: Run) -> None:
    lines = run.lines()
    original = lines[3].decode()
    lines[3] = (original[:-1] + ',"summary":"shadow copy"}').encode()
    run.put(lines)
    result = run.verify()
    assert result.exit_code == EXIT_DEFECT and classes(result) & {"malformed", "invalid"}


def test_rec1_12_unicode_lookalike_is_an_edit(run: Run) -> None:
    lines = run.lines()
    event = json.loads(lines[3])
    event["summary"] = event["summary"].replace("t", "т", 1)  # Cyrillic te
    lines[3] = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    run.put(lines)
    assert run.verify().exit_code == EXIT_DEFECT


def test_rec1_12_equal_reencoding_still_verifies_info(run: Run) -> None:
    """Info: key order, spaces and \\u escapes do not change a parsed event, so the HMAC (over the
    canonical form of the parsed event) still holds. No semantic change is possible this way."""
    lines = run.lines()
    event = json.loads(lines[3])
    lines[3] = json.dumps(dict(reversed(list(event.items()))), ensure_ascii=True, indent=None).encode()
    run.put(lines)
    assert run.verify().exit_code == EXIT_OK


# --- REC-1.13 and 1.14: blobs, --no-key -------------------------------------------------------


def _blob_run(tmp_path: Path) -> tuple[Run, Path]:
    data, key = tmp_path / "data", new_key()
    writer = make_writer(data, key)
    run_id = new_ulid()
    assert writer.write(run_created(run_id)).persisted
    blob = writer.put_blob(b"model request body for the red team", run_id=run_id)
    assert blob.sha256 is not None
    assert writer.write(heartbeat(run_id, data={"input_blob": blob.sha256})).persisted
    writer.close()
    run = Run.__new__(Run)
    run.data, run.key, run.layout, run.run_id = data, key, StorageLayout(data), run_id
    run.path = run.layout.run_trace_path(run_id)
    return run, run.layout.blob_path(blob.sha256)


@pytest.mark.parametrize("change", ["edit", "remove"])
def test_rec1_13_blob_edit_or_removal_fails_with_and_without_key(tmp_path: Path, change: str) -> None:
    run, blob = _blob_run(tmp_path)
    from sentinel.audit.blobs import blob_refs

    refs = [r for line in run.lines() for _n, r in blob_refs(json.loads(line).get("data"))]
    if not refs:
        pytest.skip("heartbeat data field is not a blob reference field in this schema")
    blob.chmod(0o600)
    if change == "edit":
        blob.write_bytes(b"something else entirely")
    else:
        blob.unlink()
    assert run.verify().exit_code == EXIT_DEFECT
    assert run.verify(no_key=True).exit_code == EXIT_DEFECT


def test_rec1_14_no_key_labels_every_line_and_misses_edits(run: Run) -> None:
    lines = run.lines()
    event = json.loads(lines[3])
    event["summary"] = "edited, invisible without the key"
    lines[3] = json.dumps(event, sort_keys=True, separators=(",", ":")).encode()
    run.put(lines)
    result = run.verify(no_key=True)
    assert result.exit_code == EXIT_OK  # structure only: an edit is not seen without the key
    assert result.lines and all(line.startswith(NO_KEY_LABEL) for line in result.lines)
    text = "\n".join(result.lines).lower()
    assert "tamper" not in text.replace("not tamper evidence", "")
    assert "without the key edits are not seen" in text


# --- REC-1.15 and 1.16: another key, and key-less downgrades to "not checkable" -------------


def test_rec1_15_foreign_trace_outside_the_data_dir_is_not_checkable(tmp_path: Path) -> None:
    run = Run(tmp_path / "theirs", new_key())
    mine, my_key = tmp_path / "mine", new_key()
    Run(mine, my_key)  # this host has its own data directory, key and sealed rows
    copy = tmp_path / "shipped" / run.path.name
    copy.parent.mkdir()
    shutil.copyfile(run.path, copy)
    result = verify_trace_result(settings_for(mine, my_key), run.run_id, trace_file=copy)
    assert result.exit_code == EXIT_OTHER_KEY
    assert any(OTHER_KEY_TEXT in line for line in result.lines)
    assert not any("edited" in line.lower() for line in result.lines)


def test_rec1_15b_foreign_trace_placed_in_this_data_dir_is_failed(tmp_path: Path) -> None:
    """L244 (3): a trace inside this data directory's own traces folder without its anchor
    is FAILED, never 'not checkable' (a key-less copy cannot hide behind the judge path)."""
    theirs = Run(tmp_path / "theirs", new_key())
    mine, my_key = tmp_path / "mine", new_key()
    Run(mine, my_key)
    target = StorageLayout(mine).run_trace_path(theirs.run_id)
    shutil.copyfile(theirs.path, target)
    result = verify_trace_result(settings_for(mine, my_key), theirs.run_id)
    assert result.exit_code == EXIT_DEFECT, result.lines


def _rewrite_every_keyed_value(run: Run) -> None:
    lines = []
    for raw in run.lines():
        event = json.loads(raw)
        event["hash"] = hashlib.sha256(raw).hexdigest()
        event["prev_hash"] = hashlib.sha256(raw[::-1]).hexdigest()
        if event["type"] == "run.created":
            event["data"]["key_fingerprint"] = "0123456789abcdef"
        if event["seq"] == 4:
            event["summary"] = "rewritten without the key"
        lines.append(json.dumps(event, sort_keys=True, separators=(",", ":")).encode())
    run.put(lines)


def test_rec1_16a_forged_seals_everywhere_reads_not_checked_with_the_warning(run: Run) -> None:
    """The documented L244 (2) limit: a key-less forgery of every seal looks like a whole-
    directory rotation. Never PASS; the rotation WARNING must be printed."""
    _rewrite_every_keyed_value(run)
    with run.db() as conn:
        conn.execute("UPDATE traces SET mac = ?", (hashlib.sha256(b"forged").hexdigest(),))
    result = run.verify()
    assert result.exit_code != EXIT_OK
    if result.exit_code == EXIT_OTHER_KEY:
        assert any("treat this trace as tampered" in line for line in result.lines)


@pytest.mark.xfail(
    strict=True,
    reason=(
        "RT-REC-03 (MEDIUM): a key-less attacker who deletes the index database and drops the two "
        "sample marker files (SAMPLE_LABEL.txt, MANIFEST.sha256) into the data directory turns a "
        "LOCAL rewritten trace from FAILED into 'written under another key: HMAC not checkable "
        "here' (exit 8) with no tamper warning (keyproof.py:166-176, 201-209, 332; L244 (3))"
    ),
)
def test_rt_rec_03_sample_markers_do_not_downgrade_a_local_trace(run: Run) -> None:
    _rewrite_every_keyed_value(run)
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(f"{run.layout.db_path}{suffix}").unlink(missing_ok=True)
    (run.data / "SAMPLE_LABEL.txt").write_text("label\n")
    (run.data / "MANIFEST.sha256").write_text("manifest\n")
    result = run.verify()
    assert result.exit_code == EXIT_DEFECT, result.lines


# --- REC-1.17: the HMAC key never appears in the record ---------------------------------------


def test_rec1_17_audit_key_appears_nowhere_in_the_data_dir(run: Run) -> None:
    hits = 0
    needles = [run.key.encode(), run.key.upper().encode()]
    for path in run.data.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            hits += sum(data.count(n) for n in needles)
    assert hits == 0  # a count only; the key is never printed


# --- REC-1.19: FIXED without its PR record; an anchor on the chain (L90; L-J8) ---------------


def test_rec1_19_fixed_run_without_pr_record_fails(tmp_path: Path) -> None:
    data, key = tmp_path / "data", new_key()
    writer = make_writer(data, key)
    run_id = new_ulid()
    assert writer.write(run_created(run_id)).persisted
    assert writer.write(outcome_event(run_id, Outcome.FIXED)).persisted
    assert writer.close_run(run_id, Outcome.FIXED).persisted
    writer.close()
    result = verify_trace_result(settings_for(data, key), run_id)
    assert result.exit_code == EXIT_DEFECT
    assert any("L90" in msg for _c, _s, msg in result.findings)


def test_rec1_chain_key_is_never_in_repr() -> None:
    key = new_key()
    assert key not in repr(Chain(key))
