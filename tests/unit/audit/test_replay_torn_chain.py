# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""RT-REC-40: a torn trace's chain is still checked by replay. The writer's own torn line and
keyed marker read VERIFIED (with the events after it checked, not shown); a key-less forged
marker, or a cut behind a sealed anchor, reads FAILED, never "a crash left it"."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_replay import Env, out_lines

from sink_support import heartbeat, make_writer


def chain_line(lines: list[str]) -> str:
    return next(line for line in lines if line.startswith("chain: "))


def test_the_writers_torn_line_and_keyed_marker_verify_with_the_rest_checked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path)
    env.path.write_bytes(env.path.read_bytes() + b'{"seq": 5, "ty')
    writer = make_writer(env.data, env.key)
    assert writer.write(heartbeat(env.run_id)).persisted  # marker seq 5, heartbeat seq 6
    writer.close()
    assert env.replay() == 1  # the torn line is still a defect
    out = out_lines(capsys)
    line = chain_line(out)
    assert line.startswith("chain: VERIFIED (4 events, 2 after the torn line checked")
    assert any("TORN LINE" in x and "a crash left it" in x for x in out)


def test_a_crash_tail_with_the_anchor_at_the_last_event_verifies(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path)
    env.path.write_bytes(env.path.read_bytes() + b'{"seq": 5, "ty')  # the index stays at seq 4
    assert env.replay() == 1
    out = out_lines(capsys)
    assert chain_line(out).startswith("chain: VERIFIED (4 events)")


def test_a_cut_after_the_writers_marker_is_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The legitimate torn line and its keyed marker stay, but the events after the marker are
    cut away (key-less): the sealed anchor is beyond the file's end, so the chain FAILED."""
    env = Env(tmp_path)
    env.path.write_bytes(env.path.read_bytes() + b'{"seq": 5, "ty')
    writer = make_writer(env.data, env.key)
    for _ in range(3):
        assert writer.write(heartbeat(env.run_id)).persisted
    writer.close()
    lines = env.path.read_bytes().split(b"\n")
    env.path.write_bytes(b"\n".join(lines[:6]) + b"\n")  # 4 events, torn line, marker
    assert env.replay() == 1
    out = out_lines(capsys)
    line = chain_line(out)
    assert line.startswith("chain: FAILED") and "the tail was cut" in line
    assert not any("a crash left it" in x for x in out)


def test_a_marker_forged_without_the_key_is_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path, events=6)
    lines = env.path.read_bytes().split(b"\n")[:-1]
    template = json.loads(lines[2])
    # linked correctly (seq and prev_hash follow seq 3): only the missing key gives it away
    template.update(seq=4, prev_hash=template["hash"], type="trace.torn_tail",
                    summary="torn line marker", data={"torn_line_number": 4, "torn_bytes": 1})
    forged = [*lines[:3], b'{"junk"', json.dumps(template).encode()]
    env.path.write_bytes(b"\n".join(forged) + b"\n")
    assert env.replay() == 1
    line = chain_line(out_lines(capsys))
    assert line.startswith("chain: FAILED") and "HMAC does not recompute" in line
