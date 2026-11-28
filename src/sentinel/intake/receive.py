# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Phase one of the two-phase intake API: receive (15 L-G1, L-G33; REG T-06, T-26; ADV-06).

`receive_path` and `receive_bytes` open nothing but the one file, store the raw bytes under
their SHA-256 (create-exclusive, mode 0600, never overwritten) and return a `Received` record
with the content hash and the idempotency key, so a caller (P3-03) can dedupe before any
parsing. A symlink, hard link, FIFO, device, directory or oversize input produces a record with
a rejection code and no read of the content: the descriptor is opened `O_NOFOLLOW |
O_NONBLOCK` (a FIFO cannot hang the open), checked with `fstat`, and only then read, in
bounded chunks. The file name is metadata only: it is control-stripped, capped and used in no
path.

Accepted extensions (case-insensitive; the extension decides the adapter, never sniffing):
- text: `.txt`, `.text`, `.log`;  markdown: `.md`, `.markdown`, `.mdown`
- eml: `.eml`;  html: `.html`, `.htm`, `.xhtml`;  pdf: `.pdf`
- transcript: `.vtt` (WebVTT), `.srt` (SubRip), `.json`
Anything else, audio and `.docx` included, is unsupported: zero segments and the
`unsupported_format` warning (02 §3, §12).
"""

from __future__ import annotations

import errno
import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sentinel.domain.workitem import Channel
from sentinel.intake.limits import IntakeLimits
from sentinel.intake.text import IngestRefused, _store

__all__ = [
    "EXTENSIONS",
    "Received",
    "channel_for_name",
    "clean_name",
    "idempotency_key_for",
    "read_stored",
    "receive_bytes",
    "receive_path",
]

#: extension -> (channel, variant)
EXTENSIONS: dict[str, tuple[Channel, str]] = {
    ".txt": (Channel.TEXT, ""),
    ".text": (Channel.TEXT, ""),
    ".log": (Channel.TEXT, ""),
    ".md": (Channel.MARKDOWN, ""),
    ".markdown": (Channel.MARKDOWN, ""),
    ".mdown": (Channel.MARKDOWN, ""),
    ".eml": (Channel.EML, ""),
    ".html": (Channel.HTML, ""),
    ".htm": (Channel.HTML, ""),
    ".xhtml": (Channel.HTML, ""),
    ".pdf": (Channel.PDF, ""),
    ".vtt": (Channel.TRANSCRIPT, "vtt"),
    ".srt": (Channel.TRANSCRIPT, "srt"),
    ".json": (Channel.TRANSCRIPT, "json"),
}
_READ_CHUNK = 1 << 16


@dataclass(frozen=True, slots=True)
class Received:
    """What `receive_*` returns. Holds no input bytes: `normalise` reads the raw store."""

    channel: Channel
    #: `json`, `vtt`, `srt` for transcripts; empty otherwise.
    variant: str
    #: Metadata only; never a path component.
    source_name: str
    content_hash: str
    idempotency_key: str
    size_bytes: int
    #: Where the raw bytes are stored; None when the input was rejected unread.
    raw_path: str | None
    reject_code: str | None = None
    unsupported: bool = False


def clean_name(name: str) -> str:
    """The base name only, without controls, capped at 255 characters; `input` if empty."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(ch for ch in base if ch.isprintable() and ch not in "\x7f")
    return base[:255] or "input"


def channel_for_name(name: str) -> tuple[Channel, str] | None:
    """(channel, variant) for a file name's extension, or None when no adapter exists."""
    dot = name.rfind(".")
    if dot == -1:
        return None
    return EXTENSIONS.get(name[dot:].lower())


def idempotency_key_for(raw: bytes, channel: Channel) -> str:
    """SHA-256 over the raw bytes plus the channel; never a sender-chosen value (L-G1)."""
    return hashlib.sha256(raw + b"\x00" + channel.value.encode()).hexdigest()


def _rejected(code: str, name: str, channel: Channel, variant: str) -> Received:
    empty = hashlib.sha256(b"").hexdigest()
    key = hashlib.sha256(
        b"rejected\x00"
        + code.encode()
        + b"\x00"
        + name.encode("utf-8", "replace")
        + b"\x00"
        + channel.value.encode()
    ).hexdigest()
    return Received(channel, variant, name, empty, key, 0, None, reject_code=code)


def _resolve(name: str, hint: Channel | None) -> tuple[Channel, str, bool]:
    found = channel_for_name(name)
    if found is not None:
        return found[0], found[1], False
    if hint is not None and "." not in name:
        return hint, "", False
    return (hint or Channel.TEXT), "", True


def _store_raw(
    data: bytes, settings: Any, name: str, channel: Channel, variant: str, unsupported: bool
) -> Received:
    digest = hashlib.sha256(data).hexdigest()
    raw_file = _store(Path(settings.data_dir) / "raw", digest, data)
    return Received(
        channel,
        variant,
        name,
        digest,
        idempotency_key_for(data, channel),
        len(data),
        str(raw_file),
        unsupported=unsupported,
    )


def receive_path(
    path: Path | str,
    settings: Any,
    *,
    channel: Channel | None = None,
    limits: IntakeLimits | None = None,
) -> Received:
    """Open, check and store one file. Raises `IngestRefused` only when the raw store itself
    holds different bytes under the same hash (tampering); everything else is a record."""
    limits = limits or IntakeLimits.from_settings(settings)
    name = clean_name(os.fspath(path))
    chan, variant, unsupported = _resolve(name, channel)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as exc:
        code = (
            "rejected_symlink"
            if exc.errno in (errno.ELOOP, errno.EMLINK)
            else "rejected_unreadable"
        )
        return _rejected(code, name, chan, variant)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return _rejected("rejected_not_regular", name, chan, variant)
        if info.st_nlink != 1:
            return _rejected("rejected_hard_link", name, chan, variant)
        if info.st_size > limits.max_raw_bytes:
            return _rejected("rejected_oversize", name, chan, variant)
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, min(_READ_CHUNK, limits.max_raw_bytes + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > limits.max_raw_bytes:
                return _rejected("rejected_oversize", name, chan, variant)
    except OSError:
        return _rejected("rejected_unreadable", name, chan, variant)
    finally:
        os.close(fd)
    return _store_raw(b"".join(chunks), settings, name, chan, variant, unsupported)


def receive_bytes(
    data: bytes,
    settings: Any,
    *,
    name: str = "input",
    channel: Channel | None = None,
    limits: IntakeLimits | None = None,
) -> Received:
    """Store bytes that are already in memory (a decoded issue body, a test input)."""
    limits = limits or IntakeLimits.from_settings(settings)
    name = clean_name(name)
    chan, variant, unsupported = _resolve(name, channel)
    if len(data) > limits.max_raw_bytes:
        return _rejected("rejected_oversize", name, chan, variant)
    return _store_raw(data, settings, name, chan, variant, unsupported)


def read_stored(received: Received, limits: IntakeLimits) -> bytes:
    """Read the stored raw bytes back (no symlink follow), and check the hash."""
    if received.raw_path is None:
        raise IngestRefused("the input was rejected and has no stored bytes")
    fd = os.open(received.raw_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limits.max_raw_bytes:
            raise IngestRefused("the stored input is not a regular file within the cap")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            data = handle.read(limits.max_raw_bytes + 1)
    finally:
        os.close(fd)
    if hashlib.sha256(data).hexdigest() != received.content_hash:
        raise IngestRefused("the stored input does not match its content hash")
    return data
