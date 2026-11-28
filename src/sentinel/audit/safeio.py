# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Reading untrusted files from the data directory: one opener and one strict JSON parser for
`trace verify` (P2-17) and `replay` (P2-18) (14 L186, L203; P2-12b pass 2, C-04 and C-05).

- `open_regular` opens with `O_NOFOLLOW | O_NONBLOCK`, so a symlink is refused (never followed)
  and a FIFO or a device cannot block the open; the opened descriptor must be a regular file
  within the size cap.
- `strict_loads` parses one JSON document with bounds: duplicate keys, `NaN`, `Infinity`,
  non-finite floats (`1e999`), integers of more than `MAX_INT_DIGITS` digits, numbers of more
  than `MAX_NUMBER_CHARS` characters and nesting deeper than the given depth all raise
  `StrictJSONError`, a `ValueError`. Nothing here recurses on the input.

Standard library only; it imports nothing that can act (REPLAY-01).
"""

from __future__ import annotations

import json
import math
import os
import stat
from pathlib import Path
from typing import Any, Final

__all__ = [
    "MAX_INT_DIGITS",
    "MAX_NUMBER_CHARS",
    "StrictJSONError",
    "UnsafeFile",
    "depth_ok",
    "open_regular",
    "strict_loads",
]

#: An event's integers are counts, sizes, sequence numbers and times: 64 digits is far above any
#: of them and far below Python's own conversion limit (4300 digits).
MAX_INT_DIGITS: Final = 64
#: A float literal the writer emits is at most about 25 characters (`repr`).
MAX_NUMBER_CHARS: Final = 64


class UnsafeFile(Exception):
    """The path is not a readable regular file within the cap; the message says why."""


class StrictJSONError(ValueError):
    """The JSON text breaks one of the strict rules; the message names the rule."""


def open_regular(path: Path, max_bytes: int) -> int:
    """Open `path` read-only without following a symlink and without blocking on a FIFO.

    Returns the descriptor of a regular file of at most `max_bytes` bytes; the caller closes
    it. Raises `FileNotFoundError` for a missing file and `UnsafeFile` for everything else.
    `lstat` comes first, so a FIFO, a device, a symlink or a directory is refused without being
    opened at all (P4-04r R-MED-2); the opened descriptor is checked again (a swap in between).
    """
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise UnsafeFile(f"the file cannot be examined ({exc.strerror})") from None
    if stat.S_ISLNK(info.st_mode):
        raise UnsafeFile("the path is a symlink (never followed)")
    if not stat.S_ISREG(info.st_mode):
        raise UnsafeFile("not a regular file")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        raise
    except OSError as exc:
        # ELOOP is a symlink: refused, never followed.
        raise UnsafeFile(f"the file cannot be opened ({exc.strerror})") from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise UnsafeFile("not a regular file")
        if info.st_size > max_bytes:
            raise UnsafeFile(f"the file is {info.st_size} bytes, over the {max_bytes} cap")
    except BaseException:
        os.close(fd)
        raise
    return fd


def depth_ok(text: str, max_depth: int) -> bool:
    """Bracket depth outside strings stays within `max_depth` (no recursion needed)."""
    depth = 0
    in_string = False
    escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
            if depth > max_depth:
                return False
        elif ch in "]}":
            depth -= 1
    return True


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise StrictJSONError("duplicate key")
        out[key] = value
    return out


def _refuse_constant(name: str) -> Any:
    raise StrictJSONError(f"non-finite number ({name[:16]})")


def _parse_int(text: str) -> int:
    if len(text) > MAX_INT_DIGITS + 1 or len(text.lstrip("-")) > MAX_INT_DIGITS:
        raise StrictJSONError(f"integer longer than {MAX_INT_DIGITS} digits")
    return int(text)


def _parse_float(text: str) -> float:
    if len(text) > MAX_NUMBER_CHARS:
        raise StrictJSONError(f"number longer than {MAX_NUMBER_CHARS} characters")
    value = float(text)
    if not math.isfinite(value):
        raise StrictJSONError("non-finite number (out of range)")
    return value


def strict_loads(text: str | bytes, *, max_depth: int) -> Any:
    """Parse one JSON document under the strict rules (module docstring).

    Raises `StrictJSONError` for a broken rule, `json.JSONDecodeError` (also a `ValueError`) for
    text that is not JSON, and `UnicodeDecodeError` (a `ValueError`) for invalid UTF-8.
    """
    if isinstance(text, bytes | bytearray):
        text = bytes(text).decode("utf-8", errors="strict")
    if not depth_ok(text, max_depth):
        raise StrictJSONError(f"JSON nested deeper than {max_depth}")
    try:
        return json.loads(
            text,
            object_pairs_hook=_no_duplicates,
            parse_constant=_refuse_constant,
            parse_int=_parse_int,
            parse_float=_parse_float,
        )
    except RecursionError:
        raise StrictJSONError("JSON nested too deeply") from None
