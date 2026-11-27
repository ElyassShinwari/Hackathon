# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Bounded capture of one output stream: head and tail, cut only at line breaks (P2-05a).

Sources: 03 §8 "Size and output caps"; REG T-19; 05 §4 row 11; 14 L128.

- Memory is bounded by `head_bytes + tail_bytes + one chunk`, whatever the stream size.
- When the stream fits in the head bound, it is kept whole. Otherwise the head keeps the
  longest prefix that ends with a line break and the tail keeps the longest suffix that starts
  right after one; a partial line at a cut is dropped, never kept as a fragment, so a cap never
  splits a token before redaction (L128). The end of the stream is not a cut.
- These are memory bounds, well above the gate's model-facing cap, which stays after redaction
  (13 §2 L20).
- Output that is not valid UTF-8 is decoded with replacement characters and marked; garbage
  never raises.
"""

from __future__ import annotations

import threading

from sentinel.domain.sandbox import CapturedStream

__all__ = ["StreamCapture"]

_NL = 0x0A


class StreamCapture:
    """Feed bytes as they arrive; `result()` returns the bounded `CapturedStream`.

    Thread-safe: one reader thread feeds, the supervisor reads the result after joining it.
    """

    def __init__(self, head_bytes: int, tail_bytes: int) -> None:
        if head_bytes < 1 or tail_bytes < 1:
            raise ValueError("capture bounds must be positive")
        self._head_limit = head_bytes
        self._tail_limit = tail_bytes
        self._head = bytearray()
        self._tail = bytearray()
        #: The byte just before the tail buffer, once bytes have been dropped from it.
        self._before_tail: int | None = None
        self._total = 0
        self._lock = threading.Lock()

    @property
    def total_bytes(self) -> int:
        return self._total

    def feed(self, chunk: bytes) -> None:
        if not chunk:
            return
        with self._lock:
            self._total += len(chunk)
            room = self._head_limit - len(self._head)
            if room > 0:
                self._head += chunk[:room]
                chunk = chunk[room:]
            if not chunk:
                return
            self._tail += chunk
            excess = len(self._tail) - self._tail_limit
            if excess > 0:
                self._before_tail = self._tail[excess - 1]
                del self._tail[:excess]

    def result(self) -> CapturedStream:
        with self._lock:
            head = bytes(self._head)
            tail = bytes(self._tail)
            before_tail = self._before_tail
            total = self._total
        if not tail:
            # Everything fitted into the head bound: kept whole, nothing cut.
            return _stream(head, b"", total, truncated=False)
        if before_tail is None:
            # No byte was dropped between head and tail: the stream is kept whole.
            return _stream(head + tail, b"", total, truncated=False)
        # Bytes were dropped between the head and the tail: cut both at line breaks.
        cut = head.rfind(b"\n")
        head_kept = head[: cut + 1] if cut >= 0 else b""
        if before_tail == _NL:
            tail_kept = tail
        else:
            start = tail.find(b"\n")
            tail_kept = tail[start + 1 :] if start >= 0 else b""
        return _stream(head_kept, tail_kept, total, truncated=True)


def _decode(data: bytes) -> tuple[str, bool]:
    try:
        return data.decode("utf-8"), False
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace"), True


def _stream(head: bytes, tail: bytes, total: int, *, truncated: bool) -> CapturedStream:
    head_text, head_bad = _decode(head)
    tail_text, tail_bad = _decode(tail)
    return CapturedStream(
        head=head_text,
        tail=tail_text,
        total_bytes=total,
        truncated=truncated,
        non_utf8=head_bad or tail_bad,
    )
