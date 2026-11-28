# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Log sanitising and the archive parse child (P3-09; 04 §4.7; REG T-06; ADV-06 style).

Standard library only, so the parent can run this file as a script in a child process
(`python -I _log_child.py`, bytes on stdin, one JSON object on stdout) under rlimits and a
timeout, and so the parent can import `sanitise_log_text` for local runs. A CI log or a log
archive is untrusted input: this code never writes a file, never opens a network connection and
never uses a member name. An archive is read by streaming, with a cap on the number of members
and on the decompressed bytes, whatever size the archive declares.
"""

from __future__ import annotations

import io
import json
import re
import sys
import zipfile
from typing import Final

MAX_MEMBERS: Final = 100
MAX_DECOMPRESSED_BYTES: Final = 4 * 1024 * 1024
MAX_LINE_CHARS: Final = 2000
MAX_TEXT_CHARS: Final = 200_000
_CHUNK: Final = 64 * 1024
_ZIP_MAGIC: Final = b"PK\x03\x04"

_ANSI_RE: Final = re.compile(
    r"\x1b\[[0-9;?]*[ -/]*[@-~]"  # CSI
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?"  # OSC
    r"|\x1b[@-Z\\-_]"  # two-character escapes
    r"|\x1b"  # a lone escape
)
_CONTROL_RE: Final = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def sanitise_log_text(text: str) -> tuple[str, tuple[str, ...]]:
    """ANSI escapes and control characters out, long lines cut, total length capped.
    Returns the text and the parse-warning codes that say what was done."""
    warnings: list[str] = []
    stripped = _ANSI_RE.sub("", text)
    if stripped != text:
        warnings.append("ansi_removed")
    text = stripped.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _CONTROL_RE.sub("", text)
    if cleaned != text:
        warnings.append("control_chars_removed")
    lines = cleaned.split("\n")
    cut = False
    for index, line in enumerate(lines):
        if len(line) > MAX_LINE_CHARS:
            lines[index] = line[:MAX_LINE_CHARS] + " [intake: line cut]"
            cut = True
    if cut:
        warnings.append("long_line_cut")
    out = "\n".join(lines)
    if len(out) > MAX_TEXT_CHARS:
        half = MAX_TEXT_CHARS // 2
        out = out[:half] + "\n[intake: log truncated]\n" + out[-half:]
        warnings.append("log_truncated")
    return out, tuple(warnings)


def _read_zip(data: bytes) -> tuple[bytes, list[str]]:
    warnings: list[str] = []
    parts: list[bytes] = []
    budget = MAX_DECOMPRESSED_BYTES
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        members = [m for m in archive.infolist() if not m.is_dir()]
        if len(members) > MAX_MEMBERS:
            members = members[:MAX_MEMBERS]
            warnings.append("archive_members_capped")
        for number, member in enumerate(members, start=1):
            if budget <= 0:
                warnings.append("archive_size_capped")
                break
            parts.append(f"\n=== log file {number} ===\n".encode())
            try:
                with archive.open(member) as handle:
                    while budget > 0:
                        chunk = handle.read(min(_CHUNK, budget))
                        if not chunk:
                            break
                        budget -= len(chunk)
                        parts.append(chunk)
                    else:
                        if handle.read(1):
                            warnings.append("archive_size_capped")
            except (RuntimeError, NotImplementedError, zipfile.BadZipFile, EOFError, OSError):
                warnings.append("archive_member_unreadable")
                parts.append(b"[intake: member unreadable]")
    return b"".join(parts), warnings


def parse_log_bytes(data: bytes) -> dict[str, object]:
    """A plain log or a zip archive of logs, sanitised and capped (the child's whole job)."""
    warnings: list[str] = []
    if data.startswith(_ZIP_MAGIC):
        try:
            data, extra = _read_zip(data)
        except (zipfile.BadZipFile, OSError, ValueError, EOFError):
            return {"text": "", "truncated": True, "warnings": ["archive_unreadable"]}
        warnings.extend(extra)
    elif len(data) > MAX_DECOMPRESSED_BYTES:
        data = data[:MAX_DECOMPRESSED_BYTES]
        warnings.append("log_truncated")
    text, more = sanitise_log_text(data.decode("utf-8", errors="replace"))
    warnings.extend(more)
    unique = list(dict.fromkeys(warnings))
    truncated = any(
        w in unique
        for w in (
            "log_truncated",
            "archive_members_capped",
            "archive_size_capped",
            "archive_unreadable",
            "long_line_cut",
        )
    )
    return {"text": text, "truncated": truncated, "warnings": unique}


def _main() -> int:
    data = sys.stdin.buffer.read()
    sys.stdout.write(json.dumps(parse_log_bytes(data)))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
