# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The PR record of the local forge: JSON (authoritative) and Markdown, per work item.

Phase 2 text (14 L85): a minimal fixed template from code-derived facts only (IDs, hashes,
evidence summaries, flag categories and locations, counts). No model text, and never the
verbatim text of a flagged segment (04 §4.5; 09 §8). P3-06b replaces it.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
from collections.abc import Iterator
from pathlib import Path

from sentinel.domain.forge import PrRecord
from sentinel.domain.workitem import Flag


def render_markdown(record: PrRecord, flags: tuple[Flag, ...]) -> str:
    lines = [
        f"# SENTINEL proposed fix for work item {record.work_item_id}",
        "",
        f"- Run: {record.run_id}",
        f"- Repository: {record.repo_id}",
        f"- Branch: {record.branch}",
        f"- Base branch: {record.base_branch}",
        f"- Commit: {record.commit_id}",
        f"- Tree: {record.tree_id}",
        f"- Trace head: seq {record.chain_head.seq}, hash {record.chain_head.hash}",
        f"- Created: {record.created_at.isoformat()}",
        "",
        "## Evidence",
        "",
    ]
    for item in record.evidence_summary:
        extra = "" if item.exit_code is None else f", exit {item.exit_code}"
        tree = "" if item.diff_hash is None else f", tree {item.diff_hash}"
        lines.append(f"- {item.kind.value}: {item.status.value}{extra}{tree}")
    if record.v6_label is not None:
        lines += ["", f"**{record.v6_label}**"]
    lines += ["", "## Flags (category and location only)", ""]
    if flags:
        lines.append(f"{len(flags)} flag(s):")
        lines += [
            f"- {f.category.value} at {f.location.kind.value}:{f.location.ref}" for f in flags
        ]
    else:
        lines.append("none")
    return "\n".join(lines) + "\n"


def atomic_write(path: Path, text: str) -> None:
    """Temp file in the same directory, fsync, rename."""
    tmp = path.with_name(f".{path.name}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


@contextlib.contextmanager
def file_lock(path: Path) -> Iterator[None]:
    """An OS-level exclusive lock, so two calls (or processes) cannot both create a record."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)
