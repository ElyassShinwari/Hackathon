# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-17 acceptance: `verify_trace` over traces from the real P2-03 writer (with the redactor
double of `sink_support`), then edited copies. Fake keys are generated at runtime."""

from __future__ import annotations

import json
import multiprocessing
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

# P2-03's canonical-JSON vectors are imported, never redefined (acceptance (i)).
from test_chain import CANONICAL_VECTORS

from sentinel.audit import verify as verify_module
from sentinel.audit.chain import canonical_event_bytes
from sentinel.audit.verify import verify_trace
from sentinel.config import TraceSettings
from sentinel.domain.common import Actor, branch_name, new_ulid, utc_now
from sentinel.domain.events import EventDraft, EventScope, EventType, RunOutcomeData
from sentinel.domain.forge import ForgeKind, PrRecord
from sentinel.domain.run import Outcome, RunState
from sentinel.storage.layout import StorageLayout
from sink_support import (
    heartbeat,
    make_writer,
    new_key,
    run_created,
    run_trace_path,
    system_event,
    worker_write,
)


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


class Env:
    def __init__(self, base: Path, events: int = 6) -> None:
        self.data = base / "data"
        self.key = new_key()
        self.writer = make_writer(self.data, self.key)
        self.run_id = new_ulid()
        self.writer.write(run_created(self.run_id))
        for i in range(events - 1):
            assert self.writer.write(heartbeat(self.run_id, summary=f"tick {i}")).persisted
        self.path = run_trace_path(self.data, self.run_id)

    def verify(self, key: str | None = None) -> int:
        key = self.key if key is None else key
        return verify_trace(settings_for(self.data, key), self.run_id, system=False)

    def lines(self) -> list[bytes]:
        return self.path.read_bytes().split(b"\n")[:-1]

    def put(self, lines: list[bytes]) -> None:
        self.path.write_bytes(b"\n".join(lines) + b"\n")


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def test_i_vectors_are_the_p2_03_vectors() -> None:
    for fields, expected in CANONICAL_VECTORS:
        assert canonical_event_bytes(fields) == expected


def test_a_clean_trace_passes(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    assert env.verify() == 0
    out = capsys.readouterr().out
    assert "chain: intact" in out and "SQLite anchor: MATCH" in out
    assert "PR record anchor: ABSENT" in out


def test_a_edited_field_fails_at_that_seq(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    lines = env.lines()
    event = json.loads(lines[2])
    event["summary"] = "tampered"
    lines[2] = json.dumps(event).encode()
    env.put(lines)
    assert env.verify() == 1
    out = capsys.readouterr().out
    assert "first is at seq 3 (edit)" in out
    assert "events with a problem: 1 (seq 3..3)" in out


def test_b_deleted_event_reports_gap(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    lines = env.lines()
    del lines[2]
    env.put(lines)
    assert env.verify() == 1
    out = capsys.readouterr().out
    assert "[gap] seq 4" in out and "seq 3..3 missing" in out


def test_b_reorder_duplicate_truncate(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    original = env.lines()
    swapped = list(original)
    swapped[2], swapped[3] = swapped[3], swapped[2]
    env.put(swapped)
    assert env.verify() == 1
    assert "[reorder]" in capsys.readouterr().out

    env.put([*original[:3], original[2], *original[3:]])
    assert env.verify() == 1
    assert "[duplicate]" in capsys.readouterr().out

    env.put(original)
    assert env.verify() == 0
    capsys.readouterr()
    env.put(original[:-2])  # truncated tail: the chain is valid, only an anchor can tell
    assert env.verify() == 1
    out = capsys.readouterr().out
    assert "chain: intact" in out and "SQLite anchor: MISMATCH" in out


def test_c_truncation_with_the_index_database_removed_fails(
    env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    """14 L184 (P2-12b C-01): removing the keyed anchor is not a way around it."""
    env.put(env.lines()[:-2])
    (env.data / "sentinel.db").unlink()
    assert env.verify() == 1
    out = capsys.readouterr().out
    assert "SQLite anchor: MISMATCH" in out and "keyed anchor is missing" in out


def test_d_wrong_key_and_missing_or_short_key(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    assert env.verify(key=new_key()) == verify_module.EXIT_OTHER_KEY  # 14 L185
    out = capsys.readouterr().out
    assert verify_module.OTHER_KEY_TEXT in out and "[edit]" not in out
    assert env.verify(key="short") == 2
    assert verify_trace(settings_for(env.data, None), env.run_id, system=False) == 2
    assert verify_trace(settings_for(env.data, env.key), new_ulid(), system=False) == 2


def test_e_pr_record_anchor(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    head = env.writer.head(EventScope.RUN, env.run_id)
    work_item = new_ulid()
    record = PrRecord(
        forge=ForgeKind.LOCAL,
        work_item_id=work_item,
        run_id=env.run_id,
        repo_id="demo",
        branch=branch_name(work_item),
        base_branch="main",
        commit_id="a" * 40,
        tree_id="b" * 40,
        chain_head=head,
        evidence_summary=(),
        external_ref="prs/demo/x.json",
        created_at=utc_now(),
    )
    path = env.data / "prs" / "demo" / f"{work_item}.json"
    path.parent.mkdir(parents=True)
    path.write_text(record.model_dump_json())
    assert env.verify() == 0
    assert "PR record anchor (" in capsys.readouterr().out
    doc = json.loads(path.read_text())
    doc["chain_head"]["hash"] = "c" * 64
    path.write_text(json.dumps(doc))
    assert env.verify() == 1
    assert "MISMATCH" in capsys.readouterr().out
    doc["chain_head"]["hash"] = head.hash
    doc["chain_head"]["seq"] = 99
    path.write_text(json.dumps(doc))
    assert env.verify() == 1


def test_f_two_processes_writing_concurrently_verify_cleanly(tmp_path: Path) -> None:
    data = tmp_path / "data"
    key = new_key()
    run_id = new_ulid()
    make_writer(data, key).write(run_created(run_id))
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(2) as pool:
        jobs = [pool.apply_async(worker_write, (str(data), key, run_id, 30, t)) for t in "ab"]
        for job in jobs:
            job.get(timeout=120)
    assert verify_trace(settings_for(data, key), run_id, system=False) == 0


def test_f_system_trace(tmp_path: Path) -> None:
    data = tmp_path / "data"
    key = new_key()
    writer = make_writer(data, key)
    for _ in range(3):
        assert writer.write(system_event()).persisted
    assert verify_trace(settings_for(data, key), None, system=True) == 0
    path = StorageLayout(data).system_trace_path
    lines = path.read_bytes().split(b"\n")[:-1]
    event = json.loads(lines[1])
    event["summary"] = "x"
    lines[1] = json.dumps(event).encode()
    path.write_bytes(b"\n".join(lines) + b"\n")
    assert verify_trace(settings_for(data, key), None, system=True) == 1


def test_f2_fixed_run_needs_a_pr_record(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fixed = Env(tmp_path / "a", events=3)
    fixed.writer.write(outcome_event(fixed.run_id, Outcome.FIXED))
    assert fixed.verify() == 1
    assert "FIXED run without a PR record" in capsys.readouterr().out

    other = Env(tmp_path / "b", events=3)
    other.writer.write(outcome_event(other.run_id, Outcome.NO_ACTION))
    assert other.writer.close_run(other.run_id, Outcome.NO_ACTION).persisted
    assert other.verify() == 0
    assert "PR record anchor: ABSENT" in capsys.readouterr().out


def test_f3_torn_tail_alone_is_a_defect_and_nothing_is_modified(
    env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    with open(env.path, "ab") as handle:
        handle.write(b'{"partial')
    before = env.path.read_bytes()
    assert env.verify() == 1
    assert "[torn_tail]" in capsys.readouterr().out
    assert env.path.read_bytes() == before


def test_f3_torn_line_followed_by_the_marker_is_a_defect(
    env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    with open(env.path, "ab") as handle:
        handle.write(b'{"partial')
    assert env.writer.write(heartbeat(env.run_id, summary="after")).persisted
    before = env.path.read_bytes()
    assert env.verify() == 1
    out = capsys.readouterr().out
    assert "[torn_line]" in out and "trace.torn_tail" in out
    assert "chain: intact" not in out
    # The events themselves chain correctly: the torn line is the only finding.
    assert out.count("  [") == out.count("[torn_line]") == 1
    assert env.path.read_bytes() == before


def test_g_key_and_hashes_are_never_printed(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    env.verify()
    env.verify(key=new_key())
    out = capsys.readouterr().out
    assert env.key not in out
    assert not any(json.loads(line)["hash"] in out for line in env.lines())


def test_h_claim_wording(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    env.verify()
    out = capsys.readouterr().out.lower()
    source = Path(verify_module.__file__).read_text().lower()
    for word in ("tamper" + "-proof", "tamper" + " proof", "un" + "forgeable"):
        assert word not in out
        assert word not in source
    assert "detects edits and gaps in this trace" in out
    assert "holds the audit key" in out


def test_oversize_file_exits_2(env: Env) -> None:
    s = settings_for(env.data, env.key)
    s.trace = TraceSettings.model_construct(max_file_bytes=10, max_line_bytes=1024 * 1024)
    assert verify_trace(s, env.run_id, system=False) == 2


def test_verify_never_writes(env: Env) -> None:
    before = {p: p.read_bytes() for p in env.data.rglob("*.jsonl")}
    env.verify()
    assert {p: p.read_bytes() for p in env.data.rglob("*.jsonl")} == before


def test_timing_is_a_local_measurement(tmp_path: Path) -> None:
    env = Env(tmp_path, events=1)
    for i in range(2000):
        env.writer.write(heartbeat(env.run_id, summary=f"t{i}"))
    start = time.perf_counter()
    assert env.verify() == 0
    print(f"LOCAL MEASUREMENT: verify of 2001 events took {time.perf_counter() - start:.3f}s")
