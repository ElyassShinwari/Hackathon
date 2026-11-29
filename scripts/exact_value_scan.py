# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Exact-value secret scan (P6-04, decision L-L27): run by the lead only.

Reads the env file in this process (never printed, never written anywhere), then counts how often
each value occurs in the git history of every ref (`git log --all -p --text`) and in the tracked
working tree. Prints only `NAME: count` lines. A value shorter than MIN_LEN characters is not
searched (too short to be a credential, and a count would be noise); it prints `NAME: skipped
(short)`. The value itself, its length and any part of it never reach the output.

    uv run python scripts/exact_value_scan.py [ENV_FILE]   # default: .env in the checkout

Exit 0 when every searched count is 0, 1 when any count is above 0, 2 on a usage error.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values

MIN_LEN = 12
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ROOT = Path(__file__).resolve().parents[1]


def _history_bytes() -> bytes:
    return subprocess.run(
        ["git", "-C", str(ROOT), "log", "--all", "-p", "-m", "--text", "--no-color",
         "--no-textconv", "--no-ext-diff"],
        check=True, capture_output=True,
    ).stdout


def _tree_bytes() -> bytes:
    names = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z"], check=True, capture_output=True
    ).stdout.split(b"\0")
    chunks: list[bytes] = []
    for name in names:
        if not name:
            continue
        path = ROOT / name.decode("utf-8", "surrogateescape")
        if path.is_file() and not path.is_symlink():
            chunks.append(path.read_bytes())
    return b"\n".join(chunks)


def main(argv: list[str]) -> int:
    if len(argv) > 2:
        print(__doc__)
        return 2
    env_path = Path(argv[1]) if len(argv) == 2 else ROOT / ".env"
    if not env_path.is_file():
        print("no env file at the given path")
        return 2
    values = {k: v for k, v in dotenv_values(env_path, interpolate=False).items() if k}
    history, tree = _history_bytes(), _tree_bytes()
    found = 0
    for index, name in enumerate(sorted(values)):
        # A bare line without "=" parses as a name: print a name only if it looks like one.
        label = name if NAME_RE.match(name) else f"<entry {index} with an unusual name>"
        value = values[name] or ""
        if len(value) < MIN_LEN:
            print(f"{label}: skipped (short)")
            continue
        # The whole value, plus each line of a multi-line value (a PEM key): `git log -p`
        # prefixes every line with +, - or a space, so a multi-line value never matches whole.
        needles = {value.encode()} | {
            line.strip().encode() for line in value.splitlines() if len(line.strip()) >= MIN_LEN
        }
        count = sum(history.count(n) + tree.count(n) for n in needles)
        found += count
        print(f"{label}: {count}")
    del values, history, tree
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
