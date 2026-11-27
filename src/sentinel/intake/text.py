# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The Phase 2 plain-text and Markdown adapter for `ingest` (14 L80; 03 §3; 13 §2 L60, L68;
15 L-G1, L-G12, L-G33). P3-01 extends it.

`ingest_text(path, channel, *, repo_id, settings)` returns a `WorkItem`. The input text never
chooses the ID, the repository or the profile (ID-01). Markdown is not rendered or parsed for
links, HTML or images, so there is nothing hidden to split out (that is P3-01).

The file is opened without following a symlink, must be a regular file with a single hard link,
and must fit the configured cap (T-06 minimal). The raw bytes are stored under their content
hash with mode 0600, next to the canonical normalised text (raw-store status, never a blob, an
event or an export; L-G33). Ranges index the canonical text.
"""

from __future__ import annotations

import errno
import hashlib
import os
import re
import stat
import unicodedata
from pathlib import Path
from typing import Any

from sentinel.domain.common import new_ulid, utc_now
from sentinel.domain.workitem import (
    CanonicalTextRef,
    Channel,
    CharRange,
    DetectorStatus,
    ParseWarning,
    Segment,
    SegmentKind,
    WorkItem,
)

__all__ = ["IngestRefused", "channel_for", "ingest_text", "normalise_text", "split_segments"]

#: Extensions accepted per channel in Phase 2 (case-insensitive).
_EXTENSIONS = {
    Channel.TEXT: frozenset({".txt", ".text"}),
    Channel.MARKDOWN: frozenset({".md", ".markdown"}),
}
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_LOCATION = "body"


class IngestRefused(Exception):
    """The input is refused. The message is safe to print (it holds no input text)."""


def channel_for(path: Path) -> Channel:
    """The channel for a file name, or `IngestRefused` for any other format."""
    suffix = path.suffix.lower()
    for channel, suffixes in _EXTENSIONS.items():
        if suffix in suffixes:
            return channel
    raise IngestRefused(
        "only text (.txt) and Markdown (.md) files are accepted in Phase 2; "
        "other formats arrive in Phase 3"
    )


def _read_raw(path: Path, max_bytes: int) -> bytes:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.EMLINK):
            raise IngestRefused("the input is a symbolic link; refused") from None
        raise IngestRefused(f"the input cannot be opened ({exc.strerror})") from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise IngestRefused("the input is not a regular file; refused")
        if info.st_nlink != 1:
            raise IngestRefused("the input has more than one hard link; refused")
        if info.st_size > max_bytes:
            raise IngestRefused(f"the input is larger than the {max_bytes}-byte cap; refused")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            data = handle.read(max_bytes + 1)
    finally:
        os.close(fd)
    if len(data) > max_bytes:
        raise IngestRefused(f"the input is larger than the {max_bytes}-byte cap; refused")
    if not data.strip():
        raise IngestRefused("the input is empty; refused")
    return data


def normalise_text(raw: bytes) -> tuple[str, tuple[ParseWarning, ...]]:
    """The one canonical normalised text, built in a fixed order (15 L-G12): decode as UTF-8
    (invalid bytes become U+FFFD, with a warning), NFC, line endings to LF, control characters
    other than newline and tab removed (with a warning)."""
    warnings: list[ParseWarning] = []
    text = raw.decode("utf-8", errors="replace")
    if "�" in text:
        warnings.append(ParseWarning(code="invalid_utf8", location=_LOCATION))
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    kept = "".join(
        ch for ch in text if ch in "\n\t" or unicodedata.category(ch) not in ("Cc", "Cs")
    )
    if kept != text:
        warnings.append(ParseWarning(code="control_chars_removed", location=_LOCATION))
    return kept, tuple(warnings)


def _strip_span(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _fit(text: str, start: int, end: int, cap: int) -> list[tuple[int, int]]:
    start, end = _strip_span(text, start, end)
    if start == end:
        return []
    if end - start <= cap:
        return [(start, end)]
    return [(i, min(i + cap, end)) for i in range(start, end, cap)]


def split_segments(text: str, *, max_segment_chars: int) -> list[tuple[int, int]]:
    """Spans (half-open, into `text`) of one line each; a line over the cap is split into
    sentences, and a sentence over the cap into cap-sized pieces. Blank lines make no segment."""
    spans: list[tuple[int, int]] = []
    pos = 0
    for line in text.split("\n"):
        line_start, line_end = _strip_span(text, pos, pos + len(line))
        pos += len(line) + 1
        if line_start == line_end:
            continue
        if line_end - line_start <= max_segment_chars:
            spans.append((line_start, line_end))
            continue
        cursor = line_start
        for match in _SENTENCE_END.finditer(text, line_start, line_end):
            spans.extend(_fit(text, cursor, match.start(), max_segment_chars))
            cursor = match.end()
        spans.extend(_fit(text, cursor, line_end, max_segment_chars))
    return spans


def _read_back(path: Path) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as handle:
        return handle.read()


def _store(directory: Path, name: str, data: bytes) -> Path:
    """Write `data` under `name` with mode 0600; an existing file with identical bytes means
    "already stored" (15 L-G33); different bytes are refused."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = directory / name
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        if _read_back(target) == data:
            return target
        raise IngestRefused("a stored file with this name holds different bytes; refused") from None
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    return target


def ingest_text(path: Path, channel: Channel, *, repo_id: str, settings: Any) -> WorkItem:
    """Build the WorkItem for a text or Markdown file (the `IngestText` seam)."""
    if channel not in _EXTENSIONS:
        raise IngestRefused(f"channel {channel.value} is not handled by the text adapter")
    if path.suffix.lower() not in _EXTENSIONS[channel]:
        raise IngestRefused("the file name does not match the channel")
    caps = settings.intake
    raw = _read_raw(path, caps.max_raw_bytes)
    canonical, warnings = normalise_text(raw)
    if len(canonical) > caps.max_text_chars:
        raise IngestRefused(f"the text is longer than {caps.max_text_chars} characters; refused")
    spans = split_segments(canonical, max_segment_chars=caps.max_segment_chars)
    if not spans:
        raise IngestRefused("the input holds no text; refused")
    if len(spans) > caps.max_segments:
        raise IngestRefused(f"the input has more than {caps.max_segments} segments; refused")

    content_hash = hashlib.sha256(raw).hexdigest()
    idempotency_key = hashlib.sha256(raw + b"\x00" + channel.value.encode()).hexdigest()
    canonical_bytes = canonical.encode("utf-8")
    canonical_hash = hashlib.sha256(canonical_bytes).hexdigest()

    raw_dir = settings.data_dir / "raw"
    raw_file = _store(raw_dir, content_hash, raw)
    canonical_file = _store(raw_dir, f"{content_hash}.canonical.txt", canonical_bytes)

    segments = tuple(
        Segment(
            id=f"s{index}",
            kind=SegmentKind.VISIBLE,
            location=_LOCATION,
            range=CharRange(start=start, end=end),
            text=canonical[start:end],
        )
        for index, (start, end) in enumerate(spans, start=1)
    )
    return WorkItem(
        id=new_ulid(),
        channel=channel,
        source_ref=path.name[:255] or "input",
        received_at=utc_now(),
        content_hash=content_hash,
        idempotency_key=idempotency_key,
        canonical_text=CanonicalTextRef(
            path=str(canonical_file), sha256=canonical_hash, length_chars=len(canonical)
        ),
        segments=segments,
        parse_warnings=warnings,
        detectors=DetectorStatus.NOT_BUILT,
        repo_id=repo_id,
        raw_path=str(raw_file),
    )
