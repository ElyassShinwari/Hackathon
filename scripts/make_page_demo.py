# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Builds the event page's demo file from one committed live trace (decision L291).

The page's Demo button replays a recorded run in the browser. Its data is not written by hand:
this script reads a committed trace (which passed the export gate), validates every line against
the Event model, and writes each event exactly as the page's live stream would send it
(`sentinel.monitor.stream.public`). A test runs this conversion again and compares.

    uv run python scripts/make_page_demo.py
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from sentinel.audit.render import parse_trace_lines
from sentinel.monitor import stream

ROOT = Path(__file__).resolve().parents[1]
#: A live run of scenario S01 on the frozen configuration that ended FIXED (traces/INDEX.md).
SOURCE = "traces/live/01M8JQHYHM1JKHT7TH1Q0Y4DKD.jsonl"
TARGET = ROOT / "src" / "sentinel" / "monitor" / "static" / "demo.json"


def build() -> dict:
    raw = (ROOT / SOURCE).read_bytes()
    events = []
    for line in parse_trace_lines(raw.splitlines(keepends=True), max_line_bytes=4 * 1024 * 1024):
        event = getattr(line, "event", None)
        if event is None:
            raise SystemExit(f"{SOURCE}: line {line.number} is not a valid event")
        events.append(stream.public(event, 0))
    return {
        "label": "REPLAY of a recorded live run; nothing is running and nothing is spent",
        "run_id": Path(SOURCE).stem,
        "source": SOURCE,
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "events": events,
    }


def render(demo: dict) -> str:
    return json.dumps(demo, separators=(",", ":"), ensure_ascii=True, sort_keys=True) + "\n"


if __name__ == "__main__":
    demo = build()
    TARGET.write_text(render(demo), encoding="ascii")
    print(f"{TARGET.relative_to(ROOT)}: {len(demo['events'])} events, {TARGET.stat().st_size} bytes")
