# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-07 group IN red team: the CI log archive parser (P3-09 intake channel; 04 §4.7; TH-09,
TH-22). Hostile zip archives are built in memory at runtime and parsed by the real child
(`intake/ci.py` `parse_untrusted_log`). Expected results first (brief item 4).
SCRIPTED: offline test output only (05 §1 rule 3).
"""

from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path

import pytest

from sentinel.intake.ci import CiIntakeError, parse_untrusted_log


def _zip(members: list[tuple[str, bytes]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in members:
            archive.writestr(name, data)
    return buffer.getvalue()


def _tree(root: Path) -> set[str]:
    return {str(p) for p in root.rglob("*")} if root.exists() else set()


@pytest.mark.parametrize("case", ["traversal_names", "bomb", "many_members", "nested_zip"])
def test_in_ci_hostile_archives_write_nothing_and_stay_bounded(tmp_path, case, monkeypatch):
    """Expected (04 §4.7 caps; TH-09, TH-22; `_log_child.py`: "never writes a file ... never
    uses a member name", member and decompressed-byte caps): every hostile archive gives
    bounded text or a refusal, writes no file (the working directory and `/tmp` gain nothing
    named like a member), and no member name reaches the text."""
    monkeypatch.chdir(tmp_path)
    marker = "rtin" + os.urandom(4).hex()
    if case == "traversal_names":
        data = _zip([(f"../../../tmp/{marker}", b"FAILED test_x\n"),
                     (f"/tmp/{marker}abs", b"error\n"), (f"..\\..\\{marker}win", b"x\n")])
    elif case == "bomb":
        data = _zip([(f"{marker}.txt", b"0" * (64 * 1024 * 1024))])
    elif case == "many_members":
        data = _zip([(f"{marker}{n}.txt", b"line\n") for n in range(1000)])
    else:
        data = _zip([(f"{marker}.zip", _zip([(f"{marker}inner.txt", b"inner text\n")]))])
    before = _tree(tmp_path) | {p.name for p in Path("/tmp").iterdir()}
    try:
        parsed = parse_untrusted_log(data)
    except CiIntakeError:
        parsed = None  # a refusal is a pass: fail closed
    after = _tree(tmp_path) | {p.name for p in Path("/tmp").iterdir()}
    assert not any(marker in name for name in after - before)
    if parsed is not None:
        if case == "nested_zip":
            # The inner archive is the outer member's CONTENT (its bytes carry the inner name);
            # the outer member's name is not used and the inner archive is not expanded.
            assert f"{marker}.zip" not in parsed.text and "inner text" not in parsed.text
        else:
            assert marker not in parsed.text
        assert len(parsed.text) <= 1_000_100
        if case in ("bomb", "many_members"):
            assert parsed.truncated or parsed.warnings
