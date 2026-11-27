# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Minimal POL-21: worktree integrity (P2-06c; 13 §2 L57, L66; 04 §4.2, §4.6; 03 §4).

Before VERIFYING (the FIXING → VERIFYING guard) and again before the commit, the worktree's
file-hash delta against the base must equal the tool-made edits exactly. Any other difference
→ ESCALATE: an extra file (untracked included, `.git` included), a missing edit, or a file
whose content is not what the tool wrote. With the read-only sandbox mount (REG §7a M1) this is
a backup check.

Inputs (both keyed by worktree-relative POSIX path, compared exactly: no case folding, since
`a.py` and `A.py` are two files here):
- `observed`: every path whose content differs from the base, with the SHA-256 of its current
  bytes, or None when the path existed at the base and is now gone. P2-08 builds it from the
  Workspace diff (`WorkspaceDiff.delta_paths`, untracked files included) by hashing each file.
- `expected`: the tool-made edits, `ChangeSet.expected_hashes()`: the SHA-256 of what the tools
  last wrote to each changed path (`write_rules.content_sha256`).
"""

from __future__ import annotations

from collections.abc import Mapping

from sentinel.domain.policy import Decision, RuleOutcome
from sentinel.policy.write_rules import canonical_path, outcome

__all__ = ["check_worktree_integrity"]


def _canonical(delta: Mapping[str, str | None]) -> dict[str, str | None] | None:
    result: dict[str, str | None] = {}
    for path, digest in delta.items():
        try:
            key = canonical_path(path)
        except ValueError:
            return None
        if key in result:
            return None
        result[key] = digest
    return result


def check_worktree_integrity(
    observed: Mapping[str, str | None], expected: Mapping[str, str | None]
) -> RuleOutcome:
    """POL-21: the observed delta equals the tool-made edits, else ESCALATE (04 §4.2)."""
    seen = _canonical(observed)
    wanted = _canonical(expected)
    if seen is None or wanted is None:
        return outcome(
            "POL-21", Decision.ESCALATE, "delta holds a path outside the worktree or twice"
        )
    extra = sorted(set(seen) - set(wanted))
    missing = sorted(set(wanted) - set(seen))
    changed = sorted(p for p in set(seen) & set(wanted) if seen[p] != wanted[p])
    if not (extra or missing or changed):
        return outcome("POL-21", Decision.ALLOW, f"delta equals the {len(wanted)} tool-made edits")
    parts = []
    for label, paths in (("not made by a tool", extra), ("missing", missing), ("altered", changed)):
        if paths:
            parts.append(f"{label}: {', '.join(paths[:5])}")
    return outcome("POL-21", Decision.ESCALATE, "worktree delta differs: " + "; ".join(parts))
