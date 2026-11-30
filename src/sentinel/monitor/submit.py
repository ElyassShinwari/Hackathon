# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Handing a report typed into the event page to the watched inbox (decision L288).

When `serve --inbox DIR --repo ID` starts the page, the page shows a "New run" box. What its
Run button does is exactly what an operator does by saving a text file into `DIR`: this module
writes the typed text as one new `.txt` file there, and the inbox watcher, which this module
knows nothing about, reads it like any other file (untrusted report text, every intake check,
the queue caps and the budget caps unchanged). Nothing else is written, no setting, no key, and
the page still starts no run itself.

Bounds: the text is at most `REPORT_TEXT_MAX` bytes of UTF-8 with no NUL, and at most
`MAX_PENDING` files written here may wait in the inbox at a time. The file appears whole (it is
written under another name and renamed), with mode 0600, and never through a symbolic link.
Standard library only: the page's process loads no part of the runtime for it (MON-04).
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Final

#: The report text, in bytes of UTF-8, and the request body (JSON) that carries it. JSON may
#: write one byte of text as six (`\\u000a`), so the body limit is six times the text limit
#: plus the wrapper; the text limit is the one that counts.
REPORT_TEXT_MAX: Final = 48 * 1024
REPORT_BODY_MAX: Final = 6 * REPORT_TEXT_MAX + 1024
#: Files written by the page that may wait in the inbox at the same time.
MAX_PENDING: Final = 5
PREFIX: Final = "web-"


#: One hand-over at a time: the count of waiting files and the new file are one step, so that
#: requests arriving together cannot each see room for one more.
_WRITE_LOCK: Final = threading.Lock()


class InboxFull(Exception):
    """`MAX_PENDING` reports from the page are waiting already."""


def parse_report_body(body: bytes) -> str | None:
    """The report text of a `{"text": "..."}` body, or None when the body is anything else."""
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or set(data) != {"text"} or not isinstance(data["text"], str):
        return None
    text = data["text"]
    if not text.strip() or "\x00" in text:
        return None
    try:
        raw = text.encode("utf-8")
    except UnicodeEncodeError:  # a lone surrogate
        return None
    return text if len(raw) <= REPORT_TEXT_MAX else None


def write_report(inbox: Path, text: str) -> str:
    """Write `text` as one new `web-<time>-<random>.txt` in `inbox` and return its name.
    Raises `InboxFull`, or OSError when the folder cannot be written."""
    with _WRITE_LOCK:
        return _write_report(inbox, text)


def _write_report(inbox: Path, text: str) -> str:
    folder = os.open(inbox, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if sum(1 for name in os.listdir(folder) if name.startswith(PREFIX)) >= MAX_PENDING:
            raise InboxFull
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        name = f"{PREFIX}{stamp}-{secrets.token_hex(4)}.txt"
        partial = f".{name}.part"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
        fd = os.open(partial, flags, 0o600, dir_fd=folder)
        try:
            # Written and renamed at once, with no wait in between: the inbox watcher reads
            # every name in the folder that stays unchanged across two polls, and the
            # temporary name must not live that long.
            with os.fdopen(fd, "wb") as handle:
                handle.write(text.encode("utf-8"))
            os.rename(partial, name, src_dir_fd=folder, dst_dir_fd=folder)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(partial, dir_fd=folder)
            raise
        return name
    finally:
        os.close(folder)
