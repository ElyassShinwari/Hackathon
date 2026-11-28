# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""replay renders up to a torn line and marks it (P4-04r M5; 16 L-I24; L-J19). Any other
malformed line still rejects the trace."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_replay import Env, out_lines

from sink_support import heartbeat, make_writer


def test_unterminated_tail_renders_up_to_it_with_a_banner(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path)
    size = env.path.stat().st_size
    env.path.write_bytes(env.path.read_bytes() + b'{"seq": 5, "ty')
    assert env.replay() == 1
    out = out_lines(capsys)
    assert any(f"TORN LINE at byte {size}" in line for line in out)
    assert any(line.startswith("#4 ") for line in out)  # the four good events are shown


def test_torn_line_followed_by_its_marker_is_rendered_up_to(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path)
    size = env.path.stat().st_size
    env.path.write_bytes(env.path.read_bytes() + b'{"seq": 5, "ty')
    assert make_writer(env.data, env.key).write(heartbeat(env.run_id)).persisted
    assert env.replay() == 1
    out = out_lines(capsys)
    assert any(f"TORN LINE at byte {size}" in line for line in out)
    assert not any(line.startswith("#5 ") for line in out)  # nothing past the torn line


def test_a_malformed_middle_line_without_a_marker_still_rejects(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = Env(tmp_path)
    lines = env.path.read_bytes().split(b"\n")
    lines.insert(2, b"{oops")
    env.path.write_bytes(b"\n".join(lines))
    assert env.replay() == 2
    assert "REJECTED" in "\n".join(out_lines(capsys))
