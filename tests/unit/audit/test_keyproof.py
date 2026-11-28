# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-04r HIGH-1 and MEDIUM-1: a rewritten trace under the host's own key is FAILED, never
"another key"; the same file on a judge's machine (no sealed anchor) is not checkable."""

from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path

import pytest
from test_verify import Env, settings_for

from sentinel.audit.replay import replay_trace
from sentinel.audit.verify import verify_trace
from sentinel.domain.common import new_ulid
from sentinel.storage.layout import StorageLayout
from sink_support import run_created


def rewrite_everything(env: Env) -> None:
    docs = [json.loads(x) for x in env.path.read_bytes().split(b"\n") if x]
    for doc in docs:
        doc["summary"] = "rewritten by someone without the key"
        if doc["type"] == "run.created":
            doc["data"]["key_fingerprint"] = "f" * 16
    docs[0]["prev_hash"] = "a" * 64
    env.path.write_bytes(b"".join(json.dumps(d).encode() + b"\n" for d in docs))


def judge_copy(env: Env, tmp_path: Path) -> Path:
    judge = tmp_path / "judge"
    target = StorageLayout(judge).run_trace_path(env.run_id)
    target.parent.mkdir(parents=True)
    shutil.copy(env.path, target)
    return judge


def test_rewritten_trace_with_the_anchor_present_is_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path / "h")
    rewrite_everything(env)
    settings = settings_for(env.data, env.key)
    assert replay_trace(env.path, settings) == 1
    out = capsys.readouterr().out
    assert "chain: FAILED (HMAC does not recompute" in out and "NOT CHECKED" not in out
    assert verify_trace(settings, env.run_id, system=False) == 1
    out = capsys.readouterr().out
    assert "HMAC does not recompute" in out and "SQLite anchor" in out
    assert "another key" not in out


def test_the_judge_path_stays_not_checkable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path / "h")
    rewrite_everything(env)  # any foreign key looks like this to the judge's key
    judge = judge_copy(env, tmp_path)
    settings = settings_for(judge, env.key)
    path = StorageLayout(judge).run_trace_path(env.run_id)
    assert replay_trace(path, settings) == 0
    assert "CHAIN NOT CHECKED" in capsys.readouterr().out
    assert verify_trace(settings, env.run_id, system=False) == 8


def test_rewritten_trace_with_its_anchor_row_deleted_but_other_rows_sealed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path / "h")
    # a second sealed trace in the same database
    assert env.writer.write(run_created(new_ulid())).persisted
    rewrite_everything(env)
    db = sqlite3.connect(StorageLayout(env.data).db_path)
    db.execute("DELETE FROM traces WHERE trace_id = ?", (env.run_id,))
    db.commit()
    db.close()
    settings = settings_for(env.data, env.key)
    assert replay_trace(env.path, settings) == 1
    assert "chain: FAILED" in capsys.readouterr().out
    assert verify_trace(settings, env.run_id, system=False) == 1
