# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""P4-07 group OPS, row OPS-6: TERM-01 on `trace show` and `replay`, and the `stop --reason`
text (scripted, offline; a temporary project from the CLI test kit; no seam is real except the
renderers under attack).

Expected (04 §8 Terminal row; 03 §12; TERM-01): C0 and C1 control characters are stripped
(no ESC, CSI, OSC, BEL, BS or CR reaches the terminal), bidi and invisible characters never
reach it raw, and hostile text cannot start a line of its own that looks like a trace line.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

_UNIT = Path(__file__).resolve().parents[3] / "unit"
if str(_UNIT) not in sys.path:
    sys.path.insert(0, str(_UNIT))

from cli_testkit import ULID, fake, project  # noqa: E402,F401

from sentinel import cli  # noqa: E402

runner = CliRunner()
TS = "2026-11-28T13:00:00.000Z"
FAKE_LINE = "#99 2026-11-28T13:00:00.000Z kill.completed system ENDED all stopped"
HOSTILE = (
    "a\x1b[2J\x1b[31mRED\x1b]8;;http://x.invalid/\x07link\x1b]8;;\x07"
    "\x9b31mC1\x07bel\x08\x08bs\rcr‮DEXIF⁦iso​zw"
    "\n" + FAKE_LINE
)
_BAD = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f‪-‮⁦-⁩​-‏﻿]")


def _event(seq: int, type_: str, state: str, data: dict, **extra) -> dict:
    base = {"v": 1, "scope": "run", "run_id": ULID, "type": type_, "state": state,
            "actor": "system", "summary": f"{type_} {seq}", "data": data, "seq": seq,
            "ts": TS, "prev_hash": "a" * 64, "hash": "b" * 64}  # fmt: skip
    return base | extra


ONE_LINE = HOSTILE.replace("\n", " ").replace("\r", " ")


def _trace(tmp_path: Path) -> Path:
    """Schema-valid events (the summary is one line by contract), with the full hostile text,
    newline included, in the free-text data fields `guard` and the tool result `summary`."""
    created = _event(1, "run.created", "QUEUED", {
        "work_item_id": "01JDQ8Z5V3W6X7Y8Z9ABCDEFGJ", "profile": "default",
        "trigger_actor": "operator", "trigger_channel": "cli", "provenance": "scripted",
        "key_fingerprint": "c" * 16}, actor="operator", summary=ONE_LINE[:300])  # fmt: skip
    moved = _event(2, "state.transition", "QUEUED",
                   {"from_state": "QUEUED", "to_state": "TRIAGING", "guard": HOSTILE[:200]},
                   summary=ONE_LINE[:300])  # fmt: skip
    tool = _event(3, "tool.finished", "TRIAGING",
                  {"action": "repo_read", "result_class": "ok", "summary": HOSTILE[:500],
                   "duration_ms": 1}, summary=ONE_LINE[:300])  # fmt: skip
    path = tmp_path / "hostile-trace.jsonl"
    path.write_bytes(b"".join(json.dumps(e).encode() + b"\n" for e in (created, moved, tool)))
    return path


def _check(output: str) -> list[str]:
    problems = []
    found = sorted({f"U+{ord(c):04X}" for c in _BAD.findall(output)})
    if found:
        problems.append(f"raw control or bidi characters reach the terminal: {found}")
    if any(line.lstrip().startswith("#99 ") for line in output.splitlines()):
        problems.append("hostile text started a line of its own that looks like a trace line")
    return problems


def test_ops_trace_show_strips_controls_and_cannot_fake_a_line(
    project, tmp_path, monkeypatch
) -> None:  # noqa: ANN001,E501
    fake(monkeypatch, "trace_path", lambda settings, run_id: _trace(tmp_path))
    result = runner.invoke(cli.app, ["trace", "show", ULID])
    assert "MALFORMED" not in result.output, result.output
    assert "run.created" in result.output and "tool.finished" in result.output
    assert not _check(result.output), _check(result.output)


def test_ops_replay_strips_controls_and_cannot_fake_a_line(project, tmp_path) -> None:  # noqa: ANN001
    path = _trace(tmp_path)
    result = runner.invoke(cli.app, ["replay", str(path)])
    out = result.output
    assert "REPLAY" in out, out
    assert "MALFORMED" not in out and "tool.finished" in out, out
    assert not _check(out), _check(out)


@pytest.mark.parametrize("reason", [HOSTILE, "[bold red]FIXED[/]", "x" * 5000])
def test_ops_stop_reason_is_cleaned_before_it_is_recorded(
    project, monkeypatch, reason: str
) -> None:  # noqa: ANN001,E501
    """Expected (L64; 04 §8): the reason of `stop <run>` reaches `request_kill` as one capped
    line without control characters (it is redacted again there)."""
    seen: list[str] = []

    def spy(scope, run_id, channel, actor, received_at, *, reason, settings):  # noqa: ANN001
        seen.append(reason)

        class _R:
            request_id = ULID

        return _R()

    fake(monkeypatch, "request_kill", spy)
    result = runner.invoke(cli.app, ["stop", ULID, "--reason", reason])
    assert result.exit_code == 0, result.output
    assert len(seen) == 1 and "\n" not in seen[0] and not _BAD.search(seen[0])
    assert len(seen[0]) <= 600
