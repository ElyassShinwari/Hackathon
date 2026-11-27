# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The terminal-safe renderer (TERM-01; REG T-21)."""

from __future__ import annotations

import json
import unicodedata

import pytest

from sentinel.audit.render import (
    parse_trace_lines,
    render_event,
    render_timeline,
    safe_line,
    safe_text,
)

TS = "2026-11-27T19:00:00.000Z"


def test_c0_and_c1_controls_are_stripped_but_newline_and_tab_stay() -> None:
    raw = "a\x1b[31mb\x07c\x9bd\x7fe\rf\ng\th\x00"
    assert safe_text(raw) == "a[31mbcdef\ng\th"


def test_d08_cf_characters_are_shown_escaped_never_raw() -> None:
    raw = "a\u202eb\u200bc\u2066d\u2067e\u2068f\u2069g\ufeffh"
    out = safe_text(raw)
    assert out == "a\\u202eb\\u200bc\\u2066d\\u2067e\\u2068f\\u2069g\\ufeffh"
    assert not any(unicodedata.category(c) == "Cf" for c in out)


def test_d08_cf_characters_in_event_text_are_escaped() -> None:
    (line,) = parse_trace_lines(
        [_line(summary="x\u202ey\u200bz\u2067\u2069\ufeff")], max_line_bytes=40_000
    )
    text = render_event(line.event)
    assert not any(unicodedata.category(c) == "Cf" for c in text)
    assert "\\u202e" in text and "\\u200b" in text


def test_lone_surrogate_is_replaced() -> None:
    assert safe_text("a\ud800b") == "a�b"


def test_markup_is_left_literal() -> None:
    assert (
        safe_text("[bold red]x[/] [link=http://e]y[/link]")
        == "[bold red]x[/] [link=http://e]y[/link]"
    )


def test_each_line_is_capped() -> None:
    text = safe_text("x" * 50 + "\n" + "y" * 10, max_line=20)
    first, second = text.split("\n")
    assert first.startswith("x" * 20) and "[+30 chars]" in first and second == "y" * 10


def test_safe_line_is_one_line() -> None:
    assert "\n" not in safe_line("a\nb\tc")


def test_non_string_values_are_rendered() -> None:
    assert safe_text(12) == "12"


def _line(**over) -> str:
    base = {
        "v": 1,
        "scope": "run",
        "run_id": "01JDQ8Z5V3W6X7Y8Z9ABCDEFGH",
        "type": "run.created",
        "state": "QUEUED",
        "actor": "operator",
        "summary": "run created",
        "data": {
            "work_item_id": "01JDQ8Z5V3W6X7Y8Z9ABCDEFGJ",
            "profile": "default",
            "trigger_actor": "operator",
            "trigger_channel": "cli",
            "provenance": "scripted",
            "key_fingerprint": "c" * 16,
        },
        "seq": 1,
        "ts": TS,
        "prev_hash": "a" * 64,
        "hash": "b" * 64,
    }
    return json.dumps(base | over)


def test_parse_valid_and_defective_lines() -> None:
    lines = list(
        parse_trace_lines(
            [_line(), "", "{", json.dumps({"v": 1}), b"\xff\xfe", "x" * 50],
            max_line_bytes=40_000,
        )
    )
    assert lines[0].event is not None and lines[0].defect is None
    defects = [line.defect for line in lines[1:5]]
    assert all(defects)
    assert lines[5].defect is not None  # "x"*50 is not JSON


def test_oversize_line_is_a_defect() -> None:
    (line,) = parse_trace_lines([_line()], max_line_bytes=10)
    assert line.event is None and "cap" in line.defect


@pytest.mark.parametrize("scripted", ["scripted", "live"])
def test_render_event_header(scripted: str) -> None:
    (line,) = parse_trace_lines([_line()], max_line_bytes=40_000)
    text = render_event(line.event)
    assert text.startswith("#1 19:00:00.000 run.created [operator] QUEUED: run created")
    assert "provenance: " in text


def test_timeline_marks_defects_in_place() -> None:
    lines = list(parse_trace_lines([_line(), "{"], max_line_bytes=40_000))
    text = render_timeline(lines)
    assert text.splitlines()[-1].startswith("!! line 2: MALFORMED")
