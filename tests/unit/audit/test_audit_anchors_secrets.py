# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""AUD-05 (the stored copy holds no registered secret, the in-memory messages are untouched),
AUD-07 extended to the run-report anchor, and acceptance (h): a chain head passes POL-10 and the
sanitiser unchanged (P4-04)."""

from __future__ import annotations

import copy
import json
import secrets
import sqlite3
from pathlib import Path

import pytest
from test_verify import Env

from sentinel.orchestrator.report import report_secret_free
from sentinel.policy.redactor import Redactor
from sentinel.report.sanitiser import sanitise
from sentinel.storage.layout import StorageLayout
from sink_support import FakeRedactor, make_writer, read_lines


def test_aud05_stored_copy_is_redacted_and_the_messages_are_not_touched(tmp_path: Path) -> None:
    secret = "tok_" + secrets.token_hex(16)
    redactor = FakeRedactor()
    redactor.register(secret)
    writer = make_writer(tmp_path / "data", None, redactor)
    messages = [
        {"role": "user", "content": [{"type": "text", "text": "fix it"}]},
        {
            "role": "assistant",
            "content": [{"type": "thinking", "thinking": "plan", "signature": "sig-abc"}],
        },
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "t1", "content": f"has {secret}"}],
        },
    ]
    before = copy.deepcopy(messages)
    body = json.dumps({"messages": messages}, sort_keys=True).encode()
    result = writer.put_blob(body)
    assert result.status.value == "persisted"
    assert messages == before  # byte-identical: thinking blocks and tool results untouched
    assert json.dumps({"messages": messages}, sort_keys=True).encode() == body
    stored = StorageLayout(tmp_path / "data").blob_path(result.sha256).read_bytes()
    assert secret.encode() not in stored and b"[REDACTED]" in stored
    assert b"sig-abc" in stored  # only the registered secret is masked, nothing else


def anchored_report(env: Env, line: str) -> None:
    folder = env.data / "reports"
    folder.mkdir(exist_ok=True)
    (folder / f"{env.run_id}.md").write_text(f"# Run report\n\n{line}\n", encoding="utf-8")


def test_aud07_cut_tail_and_rewritten_host_anchors_fail_with_the_run_report_too(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path)
    events = read_lines(env.path)
    last = events[-1]
    anchored_report(env, f"- Chain head: seq {last['seq']}, hash {last['hash']}")
    assert env.verify() == 0 and "Run report anchor" in capsys.readouterr().out
    # An attacker cuts the tail, and rewrites the SQLite row and the report to the cut head
    # without the key: the row's seal no longer verifies, and the report names a head that is
    # no longer on the chain.
    kept = env.path.read_bytes().split(b"\n")[:-3]
    env.path.write_bytes(b"\n".join(kept) + b"\n")
    cut = read_lines(env.path)[-1]
    db = sqlite3.connect(StorageLayout(env.data).db_path)
    db.execute(
        "UPDATE traces SET seq = ?, hash = ? WHERE trace_id = ?",
        (cut["seq"], cut["hash"], env.run_id),
    )
    db.commit()
    db.close()
    assert env.verify() == 1
    out = capsys.readouterr().out
    assert "SQLite anchor: MISMATCH" in out and "Run report anchor" in out
    assert "MISMATCH" in out.split("Run report anchor", 1)[1].splitlines()[0]
    anchored_report(env, f"- Chain head: seq {cut['seq']}, hash {cut['hash']}")
    assert env.verify() == 1  # the report now matches the cut chain, the sealed row does not


def test_h_a_chain_head_passes_pol10_and_the_sanitiser_unchanged(tmp_path: Path) -> None:
    env = Env(tmp_path)
    head = read_lines(env.path)[-1]["hash"]
    text = f"Chain head: seq 5, hash {head}"
    cleaned = sanitise(text, slot="chain_head", cap=500)
    assert cleaned.text == text and cleaned.findings == ()
    scanner = Redactor([secrets.token_hex(16)])  # a registered value that is not the head
    assert report_secret_free(f"- Chain head: seq 5, hash {head}", scanner) is True


def test_low_two_head_lines_in_one_report_is_a_mismatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path)
    last = read_lines(env.path)[-1]
    line = f"- Chain head: seq {last['seq']}, hash {last['hash']}"
    anchored_report(env, f"{line}\n{line}")
    assert env.verify() == 1
    assert "more than one chain head line" in capsys.readouterr().out


def test_low_a_symlinked_blob_store_root_is_refused(tmp_path: Path) -> None:
    from sentinel.audit.blobs import BlobRefused, read_blob, write_blob

    real = tmp_path / "real"
    layout = StorageLayout(real)
    sha = write_blob(layout, b"content")
    moved = tmp_path / "other"
    layout2 = StorageLayout(moved)
    layout2.data_dir.mkdir()
    layout2.blobs_dir.symlink_to(layout.blobs_dir)
    with pytest.raises(BlobRefused):
        read_blob(layout2, sha)
