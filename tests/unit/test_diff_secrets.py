# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-06c minimal POL-10 on the diff (13 §2 L20, L57). Fake secrets are generated at runtime
(05 §1 rules 5 and 7)."""

from __future__ import annotations

import secrets
import string

from sentinel.domain.policy import Decision
from sentinel.policy.diff_secrets import added_lines, check_diff_secrets
from sentinel.policy.redactor import Redactor

ALNUM = string.ascii_letters + string.digits


def rand(n: int) -> str:
    return "".join(secrets.choice(ALNUM) for _ in range(n))


def diff_with(line: str, prefix: str = "+") -> str:
    return (
        "diff --git a/pkg/core.py b/pkg/core.py\n"
        "--- a/pkg/core.py\n"
        "+++ b/pkg/core.py\n"
        "@@ -10,2 +10,3 @@ def f():\n"
        "     x = 1\n"
        f"{prefix}{line}\n"
        "+    y = 2\n"
    )


def test_provider_token_in_an_added_line_is_denied() -> None:
    token = "gh" + "p_" + rand(36)
    result = check_diff_secrets(diff_with(f"    TOKEN = '{token}'"), Redactor([]))
    assert result.outcome is Decision.DENY
    assert result.rule_id == "POL-10"
    assert token not in result.detail
    assert "pkg/core.py:11" in result.detail and "github_token" in result.detail


def test_registered_value_in_an_added_line_is_denied() -> None:
    value = rand(40)
    result = check_diff_secrets(diff_with(f"    KEY = '{value}'"), Redactor([value]))
    assert result.outcome is Decision.DENY
    assert value not in result.detail


def test_context_and_removed_lines_are_not_published_content() -> None:
    token = "gh" + "p_" + rand(36)
    for prefix in (" ", "-"):
        result = check_diff_secrets(diff_with(f"    T = '{token}'", prefix=prefix), Redactor([]))
        assert result.outcome is Decision.ALLOW


def test_clean_diff_allowed() -> None:
    result = check_diff_secrets(diff_with("    z = 3"), Redactor([]))
    assert result.outcome is Decision.ALLOW
    # The `+++` header and the two `+` lines.
    assert result.detail.startswith("3 added lines")


def test_unscannable_diff_is_denied() -> None:
    red = Redactor([], max_input_chars=4096)
    result = check_diff_secrets(diff_with("x" * 5000), red)
    assert result.outcome is Decision.DENY
    assert "not checked" in result.detail


def test_registered_value_spanning_two_added_lines_is_denied() -> None:
    value = rand(20) + "\n" + rand(20)
    first, second = value.split("\n")
    diff = diff_with(first).replace("+    y = 2\n", f"+{second}\n")
    result = check_diff_secrets(diff, Redactor([value]))
    assert result.outcome is Decision.DENY
    assert first not in result.detail and second not in result.detail


def test_many_added_lines_are_bounded() -> None:
    import time

    # About 690,000 characters of added text: under the cap, in 100,000 lines.
    body = "".join(f"+x{i}\n" for i in range(100_000))
    diff = "+++ b/pkg/big.py\n@@ -0,0 +1,100000 @@\n" + body
    start = time.perf_counter()
    assert check_diff_secrets(diff, Redactor([rand(30)])).outcome is Decision.ALLOW
    assert time.perf_counter() - start < 5.0


def test_r2_09_diff_starting_mid_key_is_denied() -> None:
    """A hunk that adds key body lines and the END line, without the BEGIN line (R2-09)."""
    b64 = string.ascii_letters + string.digits + "+/"
    body = []
    while len(body) < 6:
        line = "".join(secrets.choice(b64) for _ in range(64))
        if line.lower() != line and line.upper() != line:
            body.append(line)
    end = "-----END " + "RSA PRIVATE" + " KEY-----"
    diff = "+++ b/pkg/keys.py\n@@ -0,0 +1,7 @@\n" + "".join(f"+{b}\n" for b in body) + f"+{end}\n"
    result = check_diff_secrets(diff, Redactor([]))
    assert result.outcome is Decision.DENY
    assert "private_key" in result.detail
    assert not any(b in result.detail for b in body)
    body_only = "+++ b/pkg/keys.py\n@@ -3,3 +3,3 @@\n" + "".join(f"+{b}\n" for b in body[1:4])
    # N-01: base64 lines without private-key armour are not a key (a certificate or an asset
    # looks the same). Recorded limit until P4-01's entropy detector.
    assert check_diff_secrets(body_only, Redactor([])).outcome is Decision.ALLOW


def test_added_lines_numbers() -> None:
    lines = added_lines(diff_with("    z = 3"))
    assert lines[0] == ("pkg/core.py", 0, "b/pkg/core.py")
    assert lines[1] == ("pkg/core.py", 11, "    z = 3")
    assert lines[2] == ("pkg/core.py", 12, "    y = 2")
