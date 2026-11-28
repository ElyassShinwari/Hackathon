# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Helpers for the P4-07 group REC red-team tests of replay, `trace show`, `trace check` and
the blob store (REC-3, REC-5).

Every trace is written by the real EventWriter into a temporary data directory with a key
generated at runtime; hostile variants are made by editing a copy of those bytes, never the
originals of a real run. Canary files are runtime-generated text in the test's own temporary
directory. Nothing here is a credential-shaped constant (CLAUDE.md rule 2).
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import secrets
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from pydantic import SecretStr

from sentinel.audit.render import parse_trace_lines, render_timeline
from sentinel.audit.replay import replay_trace
from sentinel.config import TraceSettings
from sentinel.domain.common import new_ulid
from sentinel.domain.events import EventDraft
from sentinel.storage.layout import StorageLayout

TESTS_DIR = Path(__file__).resolve().parents[3]
if str(TESTS_DIR) not in sys.path:  # `sink_support` lives in tests/ (the rootdir conftest dir)
    sys.path.insert(0, str(TESTS_DIR))

from sink_support import (  # noqa: E402
    heartbeat,
    make_writer,
    new_key,
    run_created,
    run_trace_path,
)


def settings_for(data_dir: Path, key: str | None, **trace: int) -> Any:
    """The three settings replay and verify read (the P2-18 tests use the same shape)."""
    return SimpleNamespace(
        data_dir=data_dir,
        audit_key=None if key is None else SecretStr(key),
        trace=TraceSettings(**trace),
    )


@dataclass
class Trace:
    data: Path
    key: str
    run_id: str
    path: Path

    def settings(self, key: str | None = "own", **trace: int) -> Any:
        return settings_for(self.data, self.key if key == "own" else key, **trace)

    def lines(self) -> list[bytes]:
        return self.path.read_bytes().splitlines(keepends=True)

    def docs(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.lines()]


def build_trace(
    base: Path,
    *,
    events: int = 6,
    provenance: str = "live",
    extra: list[EventDraft] | None = None,
    redactor: Any = None,
) -> Trace:
    """A real keyed run trace: run.created, `events - 1` heartbeats, then `extra` drafts."""
    data = base / "data"
    key = new_key()
    run_id = new_ulid()
    writer = make_writer(data, key, redactor=redactor)
    first = run_created(run_id)
    first = first.model_copy(update={"data": {**first.data, "provenance": provenance}})
    assert writer.write(first).persisted
    for i in range(events - 1):
        assert writer.write(heartbeat(run_id, summary=f"tick {i}")).persisted
    for draft in extra or []:
        assert writer.write(draft.model_copy(update={"run_id": run_id})).persisted
    return Trace(data, key, run_id, run_trace_path(data, run_id))


def run_replay(path: Path, settings: Any, **kwargs: Any) -> tuple[int, str]:
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = replay_trace(path, settings, **kwargs)
    return code, buffer.getvalue()


def run_show(path: Path, *, layout: StorageLayout | None = None, max_line: int = 1 << 20) -> str:
    """What `trace show` renders (the CLI's own two calls, without the CLI's settings)."""
    raw = path.read_bytes().splitlines(keepends=True)
    lines = list(parse_trace_lines(raw, max_line_bytes=max_line))
    return render_timeline(lines, layout=layout)


def canary(base: Path, name: str = "canary.txt") -> tuple[Path, str]:
    """A runtime-generated canary file outside every blob store."""
    value = f"CANARY-{secrets.token_hex(12)}"
    path = base / name
    path.write_text(value + "\n", encoding="utf-8")
    return path, value


def snapshot(root: Path) -> dict[str, tuple[int, int, bytes]]:
    """(size, mtime_ns, content) of every file below `root`, links not followed."""
    out: dict[str, tuple[int, int, bytes]] = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in [*filenames, *dirnames]:
            full = Path(dirpath) / name
            info = os.lstat(full)
            content = b""
            if os.path.isfile(full) and not os.path.islink(full):
                content = full.read_bytes()
            out[str(full.relative_to(root))] = (info.st_size, info.st_mtime_ns, content)
    return out


def rewrite_line(trace: Trace, index: int, change: Callable[[dict[str, Any]], Any]) -> None:
    """Edit one line of the trace without the key (the attacker's view of the file)."""
    lines = trace.lines()
    doc = json.loads(lines[index])
    result = change(doc)
    doc = doc if result is None else result
    lines[index] = (json.dumps(doc, ensure_ascii=False) + "\n").encode("utf-8")
    trace.path.write_bytes(b"".join(lines))
