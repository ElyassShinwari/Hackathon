# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Log decoding and the archive parse child (P3-09; 04 §4.7; REG T-06; ADV-06 style).

Standard library only, so the parent can run this file as a script in a child process
(`python -I _log_child.py`, bytes on stdin, one JSON object on stdout) and can import the pure
helpers. The child sets its own resource limits first thing, before it reads anything (no
`preexec_fn` in a threaded parent). A CI log or a log archive is untrusted input: this code never
writes a file, never opens a network connection and never uses a member name. An archive is read
by streaming, with a cap on the number of members and on the decompressed bytes, whatever size
the archive declares.

The child does NOT cut lines and does NOT redact. It strips escape sequences and control
characters and bounds the text at `MAX_TEXT_CHARS`, cutting at line boundaries. The parent then
redacts the whole bounded text and only afterwards cuts lines and the total (R2-09: redact before
any cut, so no part of a secret is ever stored).
"""

from __future__ import annotations

import io
import json
import lzma
import re
import sys
import zipfile
import zlib
from typing import Final

MAX_MEMBERS: Final = 100
MAX_DECOMPRESSED_BYTES: Final = 4 * 1024 * 1024
#: Below the redactor's input cap (1 MiB of characters), so redaction sees the whole text.
MAX_TEXT_CHARS: Final = 1_000_000
_CUT_SEARCH: Final = 8192
_CHUNK: Final = 64 * 1024
_ZIP_MAGIC: Final = b"PK\x03\x04"
_MARKER: Final = "\n[intake: log truncated]\n"

_ANSI_RE: Final = re.compile(
    r"\x1b\[[0-9;?]*[ -/]*[@-~]"  # CSI
    r"|\x1b\](?P<osc>[^\x07\x1b\n]{0,1024})(?P<term>\x07|\x1b\\)?"  # OSC, bounded, one line
    r"|\x1b[@-Z\\-_]"  # two-character escapes
    r"|\x1b"  # a lone escape
)
_CONTROL_RE: Final = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_DECOMPRESS_ERRORS: Final = (
    RuntimeError,
    NotImplementedError,
    zipfile.BadZipFile,
    EOFError,
    OSError,
    ValueError,
    zlib.error,
    lzma.LZMAError,
    MemoryError,
)


def strip_escapes(text: str) -> tuple[str, tuple[str, ...]]:
    """ANSI/OSC escapes, control characters and CR line ends out. No cut of any kind."""
    warnings: list[str] = []
    unterminated = False

    def drop(match: re.Match[str]) -> str:
        nonlocal unterminated
        if match.group("osc") is not None and not match.group("term"):
            unterminated = True
        return ""

    stripped = _ANSI_RE.sub(drop, text)
    if stripped != text:
        warnings.append("ansi_removed")
    if unterminated:
        warnings.append("escape_unterminated")
    text = stripped.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _CONTROL_RE.sub("", text)
    if cleaned != text:
        warnings.append("control_chars_removed")
    return cleaned, tuple(warnings)


def bound_text(text: str) -> tuple[str, bool]:
    """Bound the text at `MAX_TEXT_CHARS`: head and tail, each cut back to a line boundary so a
    one-line secret is never split. Returns the text and whether it was cut."""
    if len(text) <= MAX_TEXT_CHARS:
        return text, False
    half = MAX_TEXT_CHARS // 2
    head = text[:half]
    newline = head.rfind("\n", max(0, half - _CUT_SEARCH))
    head = head[: newline + 1] if newline >= 0 else head[: max(0, half - _CUT_SEARCH)]
    tail = text[-half:]
    newline = tail.find("\n", 0, _CUT_SEARCH)
    tail = tail[newline + 1 :] if newline >= 0 else tail[_CUT_SEARCH:]
    return head + _MARKER + tail, True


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
            except _DECOMPRESS_ERRORS:
                warnings.append("archive_member_unreadable")
                parts.append(b"[intake: member unreadable]")
    return b"".join(parts), warnings


_TRUNCATING: Final = frozenset(
    {
        "log_truncated",
        "archive_members_capped",
        "archive_size_capped",
        "archive_unreadable",
        "archive_member_unreadable",
        "escape_unterminated",
    }
)


def parse_log_bytes(data: bytes) -> dict[str, object]:
    """A plain log or a zip archive of logs: decoded, escapes stripped, bounded. No cut of
    lines and no redaction here (the parent redacts first)."""
    warnings: list[str] = []
    if data.startswith(_ZIP_MAGIC):
        try:
            data, extra = _read_zip(data)
        except _DECOMPRESS_ERRORS:
            return {"text": "", "truncated": True, "warnings": ["archive_unreadable"]}
        warnings.extend(extra)
    elif len(data) > MAX_DECOMPRESSED_BYTES:
        data = data[:MAX_DECOMPRESSED_BYTES]
        warnings.append("log_truncated")
    text, more = strip_escapes(data.decode("utf-8", errors="replace"))
    warnings.extend(more)
    text, cut = bound_text(text)
    if cut:
        warnings.append("log_truncated")
    unique = list(dict.fromkeys(warnings))
    return {"text": text, "truncated": any(w in _TRUNCATING for w in unique), "warnings": unique}


def _limit() -> None:
    import resource  # noqa: PLC0415 (child only)

    for which, value in (
        (resource.RLIMIT_AS, 1024 * 1024 * 1024),
        (resource.RLIMIT_CPU, 10),
        (resource.RLIMIT_NOFILE, 16),
        (resource.RLIMIT_CORE, 0),
    ):
        resource.setrlimit(which, (value, value))


def _main() -> int:
    _limit()
    data = sys.stdin.buffer.read()
    # ensure_ascii=False: a non-ASCII log stays within 4 bytes per character (at most ~4 MB).
    sys.stdout.buffer.write(json.dumps(parse_log_bytes(data), ensure_ascii=False).encode("utf-8"))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
