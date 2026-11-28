# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10a round 2, RT-ACT-60 (MEDIUM, D14 widened): the gate's POL-03 filter on `git_history`
output splits lines on "\\n" only, as git writes them. A line separator inside repository text
("\\r", U+2028, U+2029, U+0085 and the other `str.splitlines` breaks) can no longer start a
forged `diff --git` header naming a POL-03 path, so it raises no `hunk_withheld` taint. A real
header on its own line still withholds its section (the control)."""

from __future__ import annotations

import pytest

from sentinel.tools.gate import filter_git_history

#: The separators `str.splitlines` breaks on besides "\n" (built with chr, kept out of the source).
SEPARATORS = [chr(c) for c in (0x0D, 0x2028, 0x2029, 0x85, 0x0B, 0x0C, 0x1C, 0x1D, 0x1E)]


def _history(content_line: str) -> str:
    return (
        "commit " + "a" * 40 + "\n"
        "diff --git a/roombook/core.py b/roombook/core.py\n"
        "--- a/roombook/core.py\n"
        "+++ b/roombook/core.py\n"
        "@@ -1,1 +1,2 @@\n"
        " x = 1\n"
        f"+{content_line}\n"
    )


@pytest.mark.parametrize("sep", SEPARATORS, ids=[f"U+{ord(s[0]):04X}" for s in SEPARATORS])
def test_a_separator_in_content_forges_no_header_and_no_taint(sep: str) -> None:
    text = _history(f"note = 'x'{sep}diff --git a/.env b/.env")
    filtered, withheld = filter_git_history(text)
    assert withheld == 0, "a forged header in repository text raised a hunk_withheld taint"
    assert filtered == text  # the content line is kept whole


def test_a_real_header_line_still_withholds_its_section() -> None:
    text = _history("y = 2") + (
        "diff --git a/.env b/.env\n--- a/.env\n+++ b/.env\n@@ -1 +1 @@\n-A=1\n+A=2\n"
    )
    filtered, withheld = filter_git_history(text)
    assert withheld == 1 and "A=2" not in filtered
    assert "[hunk withheld by SENTINEL: POL-03 path]" in filtered


def test_line_ends_are_kept_exactly() -> None:
    text = _history("z = 3").rstrip("\n")  # no final newline
    filtered, withheld = filter_git_history(text)
    assert withheld == 0 and filtered == text
