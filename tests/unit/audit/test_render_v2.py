# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Renderer v2 (P4-04; acceptance (f), (g)): filters, the four questions, `--blobs`, a torn line,
TERM-01 on blob content, and REPLAY-01 (no tool, sandbox, forge or model module is imported)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

from sentinel.audit.blobs import write_blob
from sentinel.audit.render import parse_trace_lines, render_timeline
from sentinel.storage.layout import StorageLayout

RUN = "01M8GKAGWM209DKDPYMT3NDK6T"
H = "0" * 64


def line(seq: int, kind: str, state: str = "TRIAGING", data: dict | None = None) -> bytes:
    payload = {
        "run.created": {
            "work_item_id": "01JDQ8Z5V3W6X7Y8Z9ABCDEFGJ",
            "profile": "default",
            "trigger_actor": "operator",
            "trigger_channel": "cli",
            "provenance": "scripted",
            "key_fingerprint": "c" * 16,
        },
        "heartbeat": {},
        "trace.torn_tail": {"torn_line_number": 3, "torn_bytes": 5},
        "intake.received": {},
        "llm.request": {
            "role": "triage",
            "model": "scripted",
            "attempt": 1,
            "prompt_id": "p",
            "prompt_sha256": "a" * 64,
            "reservation_usd": "0.01",
            "provenance": "scripted",
        },
        "llm.response": {
            "role": "triage",
            "model": "scripted",
            "attempt": 1,
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 1, "output_tokens": 1},
            "usd": "0.001",
            "provenance": "scripted",
        },
    }[kind]
    doc = {
        "v": 1,
        "seq": seq,
        "ts": "2026-11-28T09:00:00.000Z",
        "scope": "run",
        "run_id": RUN,
        "type": kind,
        "state": state,
        "actor": "operator" if kind == "run.created" else "system",
        "summary": f"{kind} summary",
        "data": payload | (data or {}),
        "prev_hash": H,
        "hash": H,
    }
    return json.dumps(doc).encode() + b"\n"


def parsed(raws: list[bytes]) -> list:
    return list(parse_trace_lines(raws, max_line_bytes=1 << 20))


def sample_lines(sha_in: str, sha_out: str) -> list[bytes]:
    return [
        line(1, "run.created", "QUEUED"),
        line(2, "heartbeat", "TRIAGING"),
        line(3, "llm.request", "TRIAGING", {"input_blob": sha_in}),
        line(4, "llm.response", "TRIAGING", {"output_blob": sha_out}),
    ]


def test_filters_questions_and_blobs(tmp_path: Path) -> None:
    layout = StorageLayout(tmp_path)
    sha_in = write_blob(layout, b"system prompt\nSECOND LINE")
    sha_out = write_blob(layout, b"answer \x1b[31mred\x1b[0m [bold]x[/bold]")
    lines = parsed(sample_lines(sha_in, sha_out))
    text = render_timeline(lines, layout=layout, questions=True)
    assert "<called>" in text and "<got back>" in text
    assert "SECOND LINE" in text and "answer " in text
    assert "\x1b" not in text and "[bold]x[/bold]" in text  # TERM-01: controls stripped, literal
    only = render_timeline(lines, event_types=["llm."])
    assert "heartbeat" not in only and "-- filtered: 2 event(s) shown" in only
    by_state = render_timeline(lines, states=["QUEUED"])
    assert "run.created" in by_state and "llm.request" not in by_state
    plain = render_timeline(lines)
    assert "SECOND LINE" not in plain  # blobs are shown only when asked


def test_missing_and_symlinked_blob_references_are_shown_as_defects(tmp_path: Path) -> None:
    layout = StorageLayout(tmp_path)
    outside = tmp_path / "secret.txt"
    outside.write_text("outside the store")
    linked = hashlib.sha256(b"outside the store").hexdigest()
    layout.blob_path(linked).parent.mkdir(parents=True)
    layout.blob_path(linked).symlink_to(outside)
    for ref in ("c" * 64, linked):  # missing; a symlink out of the store
        text = render_timeline(
            parsed(
                [line(1, "run.created", "QUEUED"), line(2, "llm.request", data={"input_blob": ref})]
            ),
            layout=layout,
        )
        assert "BLOB NOT SHOWN" in text and "outside the store" not in text
    # references that are not 64 lowercase hex never reach the reader: the event model refuses them
    bad = line(2, "llm.request", data={"input_blob": "../secret.txt"})
    assert "MALFORMED" in render_timeline(parsed([bad]), layout=layout)


def test_torn_line_stops_the_timeline_with_its_offset() -> None:
    good = [line(1, "run.created", "QUEUED"), line(2, "heartbeat")]
    size = sum(len(x) for x in good)
    raws = [*good, b'{"seq": 3, "ty']
    text = render_timeline(parsed(raws))
    assert f"TORN LINE at byte {size}" in text and "heartbeat summary" in text
    marker = line(3, "trace.torn_tail", data={"torn_line_number": 3, "torn_bytes": 5})
    after = line(4, "heartbeat")
    text = render_timeline(parsed([*good, b'{"seq": 3, "ty\n', marker, after]))
    assert f"TORN LINE at byte {size}" in text
    assert "#4 " not in text  # nothing past the torn line
    middle = render_timeline(parsed([good[0], b"{oops\n", good[1]]))
    assert (
        "line 2: MALFORMED" in middle and "#2 " in middle
    )  # an unmarked middle line is flagged, not torn


def test_importing_the_renderer_loads_no_tool_sandbox_forge_or_model_module() -> None:
    code = (
        "import sys; import sentinel.audit.render as r; "
        "bad = [m for m in sys.modules if m.split('.')[:2] in "
        "(['sentinel','tools'],['sentinel','sandbox'],['sentinel','forge'],['sentinel','llm'],"
        "['sentinel','orchestrator'])]; "
        "print(bad); sys.exit(1 if bad else 0)"
    )
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
