# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Minimal POL-10: the secret scan on the diff (P2-06c; 13 §2 L20, L57; 04 §4.2; 16 L-I5).

The diff only: the commit message, PR text and drafts follow with P3-12, which reuses this
scanner unchanged. It uses the redactor's own detection (the L20 set: exact registered values
and provider token patterns), never a copy of its patterns.

What is scanned: every line the diff adds (`+` lines, the `+++` header included), so content
the base already held (context and removed lines) never fails V5. A hit → DENY publishing; at
V5 that fails the check and returns the run to FIXING, never counted (16 L-I5; L28). A diff
whose added text exceeds the redactor's cap cannot be fully scanned → DENY (fail closed). The
detail names the kinds, files and lines only, never a value.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from sentinel.domain.policy import Decision, RuleOutcome
from sentinel.policy.write_rules import outcome

if TYPE_CHECKING:
    from sentinel.policy.redactor import RedactionFacts, Redactor

__all__ = ["added_lines", "check_diff_secrets"]

_HEADER_PREFIX: Final = "+++ "
#: At most this many added lines are re-scanned one by one to locate hits for the detail.
_LOCATE_LINES: Final = 2000


def added_lines(diff_text: str) -> list[tuple[str, int, str]]:
    """(file, new-side line number, text) for every added line of a unified git diff. The file
    is taken from the `+++ b/<path>` header; the `+++` header itself is listed with line 0."""
    found: list[tuple[str, int, str]] = []
    current = "?"
    line_no = 0
    for raw in diff_text.split("\n"):
        if raw.startswith(_HEADER_PREFIX):
            target = raw[len(_HEADER_PREFIX) :]
            current = target[2:] if target.startswith("b/") else target
            found.append((current, 0, target))
        elif raw.startswith("@@"):
            line_no = _hunk_start(raw)
        elif raw.startswith("+"):
            found.append((current, line_no, raw[1:]))
            line_no += 1
        elif raw.startswith(" "):
            line_no += 1
    return found


def _hunk_start(header: str) -> int:
    # "@@ -a,b +c,d @@ ..." -> c; a malformed header gives 0 (only the detail uses it).
    try:
        plus = header.split(" ")[2]
        return int(plus[1:].split(",")[0])
    except (IndexError, ValueError):
        return 0


def _kinds(facts: RedactionFacts) -> str:
    return ", ".join(sorted(facts.provider_kinds | ({"registered"} if facts.registered_hits else set())))


def check_diff_secrets(diff_text: str, redactor: Redactor) -> RuleOutcome:
    """POL-10 on the diff: a registered value or provider token in the added text → DENY.

    The decision comes from one scan of all added lines joined, so a registered value that
    spans lines is found, in time bounded by the redactor's cap. Per-line scans only locate up
    to `_LOCATE_LINES` lines for the audit detail."""
    lines = added_lines(diff_text)
    joined = "\n".join(text for _, _, text in lines)
    if len(joined) > redactor.max_input_chars:
        return outcome(
            "POL-10",
            Decision.DENY,
            f"added text of {len(joined)} characters exceeds the scan cap; not checked",
        )
    facts = redactor.scan(joined)
    if not facts.secret_found:
        return outcome("POL-10", Decision.ALLOW, f"{len(lines)} added lines: no secret")
    where: list[str] = []
    for path, line_no, text in lines[:_LOCATE_LINES]:
        line_facts = redactor.scan(text)
        if line_facts.secret_found:
            where.append(f"{path}:{line_no} ({_kinds(line_facts)})")
            if len(where) == 5:
                break
    located = "; ".join(where) if where else "spans several lines"
    return outcome("POL-10", Decision.DENY, f"secret in the diff ({_kinds(facts)}): {located}")
