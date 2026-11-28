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

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from sentinel.domain.policy import Decision, RuleOutcome
from sentinel.policy.entropy import entropy_spans
from sentinel.policy.write_rules import outcome

if TYPE_CHECKING:
    from sentinel.policy.redactor import RedactionFacts, Redactor

__all__ = ["DiffEntropyHit", "added_lines", "check_diff_secrets", "diff_entropy_hits"]

#: At most this many entropy-only locations are reported for one diff (flags and PR lines).
MAX_ENTROPY_LOCATIONS: Final = 20


@dataclass(frozen=True, slots=True)
class DiffEntropyHit:
    """An entropy-only string on an added line of the diff (16 L-I6): a flag only, never a
    DENY and never masked, so the diff stays exactly what was verified (L66). `hunk_ref` is
    the location of its flag (`f<file>/h<hunk>`, both counted from 1 in diff order)."""

    path: str
    line: int
    hunk_ref: str


def diff_entropy_hits(diff_text: str, redactor: Redactor | None = None) -> tuple[DiffEntropyHit, ...]:
    """Entropy-only strings on the added lines of a unified git diff, by file, line and hunk,
    for the run-level flags and the PR-body lines "by category and location" (16 L-I6). A run
    that the redactor's exact values or provider patterns also cover is POL-10's DENY, not an
    entropy-only hit, so it is left out when `redactor` is given. Linear in the diff."""
    hits: list[DiffEntropyHit] = []
    file_index = 0
    hunk_index = 0
    current = "?"
    line_no = 0
    old_left = new_left = 0  # lines still due in the current hunk (P4-01r L2)
    for raw in diff_text.split("\n"):
        in_hunk = old_left > 0 or new_left > 0
        if not in_hunk and raw.startswith(_HEADER_PREFIX):
            target = raw[len(_HEADER_PREFIX) :]
            current = target[2:] if target.startswith("b/") else target
            file_index += 1
            hunk_index = 0
            continue
        if not in_hunk and raw.startswith("@@"):
            hunk_index += 1
            line_no = _hunk_start(raw)
            old_left, new_left = _hunk_sizes(raw)
            continue
        if raw.startswith("+") and (new_left > 0 or not in_hunk):
            new_left = max(new_left - 1, 0)
            text = raw[1:]
            for start, end in entropy_spans(text):
                if redactor is not None and redactor.scan(text[start:end]).secret_found:
                    continue
                ref = f"f{max(file_index, 1)}/h{max(hunk_index, 1)}"
                hits.append(DiffEntropyHit(current, line_no, ref))
                if len(hits) >= MAX_ENTROPY_LOCATIONS:
                    return tuple(hits)
            line_no += 1
        elif raw.startswith("-") and old_left > 0:
            old_left -= 1
        elif raw.startswith(" "):
            old_left = max(old_left - 1, 0)
            new_left = max(new_left - 1, 0)
            line_no += 1
    return tuple(hits)


def _hunk_sizes(header: str) -> tuple[int, int]:
    """(old lines, new lines) of "@@ -a,b +c,d @@"; a missing count is 1; malformed: (0, 0)."""
    try:
        old, new = header.split(" ")[1:3]
        sizes = []
        for part in (old, new):
            _, _, count = part[1:].partition(",")
            sizes.append(int(count) if count else 1)
        return sizes[0], sizes[1]
    except (ValueError, IndexError):
        return 0, 0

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
