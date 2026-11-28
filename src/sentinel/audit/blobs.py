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
import re
import secrets
import stat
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


#: Every key under which the code writes a blob reference. `text_blob` is `plan.updated`'s
#: (machine.py); without it, verify skipped that blob and samples of real traces failed closed.
BLOB_KEYS = ("input_blob", "output_blob", "answer_blob", "output_ref", "text_blob")
BLOB_REF_RE = re.compile(r"[0-9a-f]{64}")


class BlobRefused(ValueError):
    """A blob reference or file that is not acceptable (14 L186); the message is safe to print."""


def read_blob(layout: StorageLayout, sha256: str, *, max_bytes: int = 64 * 1024 * 1024) -> bytes:
    """Read a blob back and check its hash. The reference must fully match 64 lowercase hex
    characters; the file is opened inside the blob store with O_NOFOLLOW (no symlink, regular
    file only, exactly one hard link), and a mismatch of hash means the file was altered (14
    L186; AUD-04; RT-REC-44)."""
    if not isinstance(sha256, str) or BLOB_REF_RE.fullmatch(sha256) is None:
        raise BlobRefused("a blob reference is not 64 lowercase hex characters")
    path = layout.blob_path(sha256)
    if (
        path.parent.parent != layout.blobs_dir
        or path.parent.is_symlink()
        or layout.blobs_dir.is_symlink()
    ):
        raise BlobRefused("the blob path leaves the blob store")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except OSError as exc:
        raise BlobRefused("the blob is missing, or is a symlink") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > max_bytes:
            raise BlobRefused("the blob is not a regular file, or is over the size cap")
        if info.st_nlink != 1:
            # A hard link may point at a file outside the store (TH-08 / 04 section 4.7 rule;
            # RT-REC-44). `write_blob` renames into place, so its blobs have exactly one link.
            raise BlobRefused("the blob has more than one hard link (it may lie outside the store)")
        digest = hashlib.sha256()
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise BlobRefused("the blob is over the size cap")
            digest.update(chunk)
            chunks.append(chunk)
    except OSError as exc:
        raise BlobRefused("the blob cannot be read") from exc
    finally:
        os.close(fd)
    if digest.hexdigest() != sha256:
        raise BlobRefused("blob content does not match its hash")
    return b"".join(chunks)


def blob_refs(value: object, depth: int = 0) -> list[tuple[str, object]]:
    """Every (key, value) of a blob-reference key in a nested event payload (bounded depth)."""
    found: list[tuple[str, object]] = []
    if depth > 6:
        return found
    if isinstance(value, dict):
        for key, item in value.items():
            if key in BLOB_KEYS:
                found.append((key, item))
            else:
                found.extend(blob_refs(item, depth + 1))
    elif isinstance(value, list | tuple):
        for item in value[:200]:
            found.extend(blob_refs(item, depth + 1))
    return found


def _fsync_dir(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
