# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The blob store: redacted bytes, named by the SHA-256 of what is stored (04 §9; 14 L186).

A blob is written before the event that references it. Content addressing makes a repeated blob
a no-op. Each write goes to a temporary file in the same directory, is fsynced, then renamed, so
a reader never sees half a blob.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import secrets
from pathlib import Path

from sentinel.storage.layout import StorageLayout


def write_blob(layout: StorageLayout, redacted: bytes) -> str:
    """Store already-redacted bytes and return their SHA-256. Raises OSError on I/O failure."""
    sha = hashlib.sha256(redacted).hexdigest()
    final = layout.blob_path(sha)
    if final.exists():
        return sha
    final.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = final.parent / f".tmp-{secrets.token_hex(8)}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
    try:
        view = memoryview(redacted)
        while view:
            written = os.write(fd, view)
            view = view[written:]
        os.fsync(fd)
    except BaseException:
        os.close(fd)
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    os.close(fd)
    try:
        os.replace(tmp, final)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    _fsync_dir(final.parent)
    return sha


def read_blob(layout: StorageLayout, sha256: str) -> bytes:
    """Read a blob back and check its hash (a mismatch means the file was altered)."""
    data = layout.blob_path(sha256).read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError("blob content does not match its hash")
    return data


def _fsync_dir(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
