# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The sandbox image's pinned requirements match uv.lock (14 §2 L127, L156).

The image installs pytest and ruff only from the committed, hash-pinned export
src/sentinel/sandbox/image/requirements.txt. That file must equal the output of
`uv export --frozen --only-group sandbox`. The comparison covers every requirement line
(name, version, marker, hashes); comment and blank lines, such as uv's header and
"# via" notes, are not compared, so a newer uv that only re-words comments cannot fail.

Regenerate after a re-lock with:
    uv export --frozen --only-group sandbox > src/sentinel/sandbox/image/requirements.txt
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
REQUIREMENTS = REPO_ROOT / "src" / "sentinel" / "sandbox" / "image" / "requirements.txt"
EXPORT_ARGS = ("export", "--frozen", "--only-group", "sandbox")


def requirement_entries(text: str) -> list[tuple[str, tuple[str, ...]]]:
    """Parse a requirements file into sorted (requirement, sorted hashes) entries."""
    logical: list[str] = []
    pending = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not pending and (not line or line.startswith("#")):
            continue
        if line.endswith("\\"):
            pending += line[:-1] + " "
            continue
        logical.append(pending + line)
        pending = ""
    if pending:
        logical.append(pending)
    entries = []
    for line in logical:
        tokens = line.split()
        hashes = tuple(sorted(t for t in tokens if t.startswith("--hash=")))
        requirement = " ".join(t for t in tokens if not t.startswith("--hash="))
        entries.append((requirement, hashes))
    return sorted(entries)


def _uv() -> str:
    uv = os.environ.get("UV") or shutil.which("uv")
    if not uv:
        pytest.fail("uv not found on PATH; it is required to check the pinned sandbox export")
    return uv


def test_committed_export_equals_uv_export() -> None:
    result = subprocess.run(
        [_uv(), *EXPORT_ARGS],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    committed = requirement_entries(REQUIREMENTS.read_text(encoding="utf-8"))
    exported = requirement_entries(result.stdout)
    assert committed == exported, (
        "src/sentinel/sandbox/image/requirements.txt is out of date; regenerate it with "
        "`uv export --frozen --only-group sandbox > src/sentinel/sandbox/image/requirements.txt`"
    )


def test_every_requirement_is_pinned_with_hashes() -> None:
    entries = requirement_entries(REQUIREMENTS.read_text(encoding="utf-8"))
    names = {requirement.split("==", 1)[0] for requirement, _ in entries}
    assert {"pytest", "ruff"} <= names
    for requirement, hashes in entries:
        assert "==" in requirement.split(";", 1)[0], f"not pinned: {requirement}"
        assert hashes, f"no hash: {requirement}"
        assert all(h.startswith("--hash=sha256:") for h in hashes), requirement


def test_parser_reads_continuations_and_ignores_comments() -> None:
    text = (
        "# header\n"
        "a==1.0 ; sys_platform == 'win32' \\\n"
        "    --hash=sha256:bb \\\n"
        "    --hash=sha256:aa\n"
        "    # via b\n"
        "b==2.0 \\\n"
        "    --hash=sha256:cc\n"
    )
    assert requirement_entries(text) == [
        ("a==1.0 ; sys_platform == 'win32'", ("--hash=sha256:aa", "--hash=sha256:bb")),
        ("b==2.0", ("--hash=sha256:cc",)),
    ]
