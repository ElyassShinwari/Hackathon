# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Storing a GitHub token typed into the event page (decision L289).

The page gets one field for the GitHub token. What its Save button does is what an operator
does by writing the line `GITHUB_TOKEN=<value>` into `.env`: this module appends that line to
the settings' own `.env` file and does nothing else. The rules:

- **Once only.** A token that is already there is never replaced, shown, compared or removed:
  the route then refuses, and the operator edits `.env` by hand.
- **Never back out.** No route returns the token or any part of it; the page can only ask
  whether one is stored. Nothing here logs the value.
- **Only into the file that already holds this page's own login token.** The file must exist,
  be a regular file owned by this user with mode 0600 (what `doctor` made), and is never
  reached through a symbolic link. It is written whole under another name (0600, `O_EXCL`) and
  renamed over the old one.
- **Not in force until a restart.** The running process loaded its settings at start, so it
  neither uses the new token nor has it in its redactor; `serve` must be started again.

The value must look like a GitHub token: 20 to 255 letters, digits, `_` and `-`, so that the
line reads back exactly as typed and holds nothing a shell would act on.
Standard library only: the page's process loads no part of the runtime for it (MON-04).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import stat
import threading
from pathlib import Path
from typing import Final

TOKEN_NAME: Final = "GITHUB_TOKEN"
#: L290: the model API key, under the same rules. It is written as `AI_API_KEY`; a key that is
#: there under that name or under the older `ANTHROPIC_API_KEY` counts as stored.
KEY_NAME: Final = "AI_API_KEY"
KEY_NAMES: Final = ("AI_API_KEY", "ANTHROPIC_API_KEY")
#: The request body (JSON), in bytes.
TOKEN_BODY_MAX: Final = 4 * 1024
#: The file itself: `.env` holds a handful of short lines.
ENV_FILE_MAX: Final = 64 * 1024
_TOKEN_RE: Final = re.compile(r"[A-Za-z0-9_-]{20,255}")
#: The model key, as `sentinel setup` accepts it: 8 to 512 of the same characters.
_MODEL_KEY_RE: Final = re.compile(r"[!$-&(-\[\]-_a-~]{8,512}")
# The name may be written in single quotes, which the settings loader accepts too.
_KEY_LINE: Final = re.compile(rf"^\s*(?:export\s+)?'?{TOKEN_NAME}'?\s*=")


def _line_of(name: str) -> re.Pattern[str]:
    return re.compile(rf"^\s*(?:export\s+)?'?{re.escape(name)}'?\s*=")
_WRITE_LOCK: Final = threading.Lock()


class TokenPresent(Exception):
    """A GitHub token is already stored: it is never replaced from the page."""


class EnvFileUnsafe(Exception):
    """The `.env` file is missing, is not a private regular file of this user, or is too large."""


def parse_token_body(body: bytes) -> str | None:
    """The token of a `{"token": "..."}` body, or None when the body is anything else."""
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or set(data) != {"token"} or not isinstance(data["token"], str):
        return None
    token = data["token"]
    return token if _TOKEN_RE.fullmatch(token) else None


def _line_value(line: str) -> str:
    value = line.partition("=")[2].strip()
    if value[:1] in ("'", '"'):
        return value[1:].split(value[0], 1)[0].strip()
    return value.split(" #", 1)[0].strip()


def _read_private(path: Path) -> str:
    try:
        # O_NONBLOCK: a named pipe put in the file's place must not hold a worker for ever.
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        raise EnvFileUnsafe from None
    try:
        handle = os.fdopen(fd, "rb")
    except OSError:  # a directory, for example
        os.close(fd)
        raise EnvFileUnsafe from None
    with handle:
        info = os.fstat(handle.fileno())
        private = (
            stat.S_ISREG(info.st_mode)
            and stat.S_IMODE(info.st_mode) == 0o600
            and info.st_uid == os.getuid()
            and info.st_size <= ENV_FILE_MAX
        )
        if not private:
            raise EnvFileUnsafe
        try:
            return handle.read(ENV_FILE_MAX + 1).decode("utf-8")
        except UnicodeDecodeError:
            raise EnvFileUnsafe from None


def token_stored(env_file: Path) -> bool:
    """Whether `.env` holds a non-empty `GITHUB_TOKEN` line. Says nothing about its value."""
    try:
        lines = _read_private(env_file).splitlines()
    except EnvFileUnsafe:
        return False
    return any(_KEY_LINE.match(line) and _line_value(line) for line in lines)


def store_token(env_file: Path, token: str) -> None:
    """Append `GITHUB_TOKEN=<token>` to `env_file`. Raises `TokenPresent`, `EnvFileUnsafe`,
    ValueError for a value that is not token-shaped, or OSError; no message holds the value."""
    if not _TOKEN_RE.fullmatch(token):
        raise ValueError("not a token-shaped value")
    with _WRITE_LOCK:
        lines = _read_private(env_file).splitlines()
        if any(_KEY_LINE.match(line) and _line_value(line) for line in lines):
            raise TokenPresent
        kept = [line for line in lines if not _KEY_LINE.match(line)]
        kept.append(f"{TOKEN_NAME}={token}")
        _replace_private(env_file, kept)


def _replace_private(env_file: Path, lines: list[str]) -> None:
    """Write `lines` as the whole file under another name (0600, `O_EXCL`) and rename it."""
    tmp = env_file.with_name(f"{env_file.name}.tmp.{secrets.token_hex(8)}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open(tmp, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(("\n".join(lines) + "\n").encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, env_file)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


# --- The model API key (decision L290): the same rules under another name ------------------------


def parse_key_body(body: bytes) -> str | None:
    """The key of a `{"key": "..."}` body, or None when the body is anything else."""
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or set(data) != {"key"} or not isinstance(data["key"], str):
        return None
    key = data["key"]
    return key if _MODEL_KEY_RE.fullmatch(key) else None


def _has_value(lines: list[str], names: tuple[str, ...]) -> bool:
    patterns = [_line_of(name) for name in names]
    return any(p.match(line) and _line_value(line) for line in lines for p in patterns)


def key_stored(env_file: Path) -> bool:
    """Whether `.env` holds a non-empty model key line under either name. Never its value."""
    try:
        lines = _read_private(env_file).splitlines()
    except EnvFileUnsafe:
        return False
    return _has_value(lines, KEY_NAMES)


def store_key(env_file: Path, key: str) -> None:
    """Append `AI_API_KEY=<key>` to `env_file`, under the rules of `store_token`: once (a key
    under either name is never replaced), only into a private `.env` that exists, written
    whole and renamed; no message holds the value."""
    if not _MODEL_KEY_RE.fullmatch(key):
        raise ValueError("not a key-shaped value")
    with _WRITE_LOCK:
        lines = _read_private(env_file).splitlines()
        if _has_value(lines, KEY_NAMES):
            raise TokenPresent
        own = _line_of(KEY_NAME)
        kept = [line for line in lines if not own.match(line)]
        kept.append(f"{KEY_NAME}={key}")
        _replace_private(env_file, kept)

