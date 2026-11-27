# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The image ID file `.sentinel/sandbox/image_id`: one line, written atomically (P2-05b).

Sources: brief A, P2-05 shared section (c); 14 §2 L118, L155; `sandbox/layout.py`
`IMAGE_ID_FILE`; `Settings.sandbox_image_id_file`.

`build_image(settings)` writes it; the read-only health check (P2-05a) reads it and checks that
the image exists under exactly that ID. A missing, unreadable or malformed file reads as None,
which the health check reports as "sandbox image missing". Runs use the ID with `--pull=never`.
"""

from __future__ import annotations

import contextlib
import os
import re
import secrets
import stat
from pathlib import Path
from typing import Final

__all__ = ["IMAGE_ID_RE", "read_image_id", "write_image_id"]

#: A Docker image ID as `docker image inspect --format '{{.Id}}'` prints it.
IMAGE_ID_RE: Final = re.compile(r"sha256:[0-9a-f]{64}", re.ASCII)
#: The file is one line of 72 bytes; anything larger is malformed.
_MAX_BYTES: Final = 128


def read_image_id(path: Path) -> str | None:
    """The recorded image ID, or None when the file is missing, not a regular file, or not
    exactly one line holding one image ID. Never follows a symlink at the file itself."""
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        raw = os.read(fd, _MAX_BYTES + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    if len(raw) > _MAX_BYTES or not raw.endswith(b"\n"):
        return None
    text = raw[:-1].decode("ascii", "replace")
    return text if IMAGE_ID_RE.fullmatch(text) else None


def write_image_id(path: Path, image_id: str) -> None:
    """Write `image_id` as one line, atomically: a new owner-only file in the same directory,
    synced, then renamed over `path`; the directory is synced too."""
    if not isinstance(image_id, str) or IMAGE_ID_RE.fullmatch(image_id) is None:
        raise ValueError("not a Docker image ID")
    directory = path.parent
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = os.lstat(directory)
    if not stat.S_ISDIR(info.st_mode):
        raise OSError("the image ID directory is not a plain directory")
    temporary = directory / f".{path.name}.{secrets.token_hex(8)}.tmp"
    fd = os.open(
        temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600
    )
    try:
        try:
            data = f"{image_id}\n".encode("ascii")
            written = 0
            while written < len(data):
                written += os.write(fd, data[written:])
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise
    dir_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)
