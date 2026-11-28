# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""POL-21: worktree integrity (P2-06c minimal; P4-01 full; 13 §2 L57, L66; 04 §4.2, §4.6; 03 §4,
§9; REG T-02).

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

The full check (`check_worktree_integrity_full`, P4-01 brief item 5 "POL-21, full") adds the git
entry of every delta path: a symlink, a gitlink or any other non-regular entry, a mode change
against the base, a new file whose mode is not the one the tools create (100644), and any path
with a `.git` component, each → ESCALATE. `commit_tree_matches` is the second half of 04
POL-21: the commit's tree id must equal the evidence `diff_hash` (03 §9).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from typing import Final

from sentinel.domain.policy import Decision, RuleOutcome
from sentinel.policy.write_rules import canonical_path, normalise_path, outcome

__all__ = [
    "DELETED_MODE",
    "NEW_FILE_MODE",
    "REGULAR_MODES",
    "check_worktree_integrity",
    "check_worktree_integrity_full",
    "commit_tree_matches",
    "has_git_component",
]

#: git's two regular-file modes. Everything else (120000 symlink, 160000 gitlink, 040000 tree,
#: or any other value) is not a file a tool wrote.
REGULAR_MODES: Final = frozenset({"100644", "100755"})
#: The mode of a file the tools create (`tools.safe_open.DEFAULT_NEW_FILE_MODE` is 0o644); an
#: edit keeps the file's existing mode.
NEW_FILE_MODE: Final = "100644"
#: The mode git reports for the absent side of a deletion.
DELETED_MODE: Final = "000000"
_MODE_NAMES: Final = {"120000": "symlink", "160000": "gitlink", "040000": "directory"}
_OBJECT_ID_RE: Final = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", re.ASCII)
_LISTED: Final = 5


def has_git_component(path: str) -> bool:
    """A `.git` component in any spelling a file system may treat as `.git`: any case, NFKC,
    trailing dots and spaces (Windows), invisible format characters (macOS HFS+), and the 8.3
    short name `git~1`."""
    for component in normalise_path(path).split("/"):
        visible = "".join(ch for ch in component if unicodedata.category(ch) != "Cf")
        if visible.rstrip(". ") in (".git", "git~1"):
            return True
    return False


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


def _listed(paths: list[str]) -> str:
    shown = ", ".join(paths[:_LISTED])
    return shown + (f" and {len(paths) - _LISTED} more" if len(paths) > _LISTED else "")


def _mode_problems(
    observed: Mapping[str, str | None],
    entries: Mapping[str, str],
    base_modes: Mapping[str, str] | None,
) -> list[str] | None:
    """What the git entries show beyond the content check; None when a path is not a worktree
    path or is given twice (the caller escalates)."""
    seen = _canonical(observed)
    modes = _canonical(entries)  # type: ignore[arg-type]
    base = _canonical(base_modes) if base_modes is not None else {}  # type: ignore[arg-type]
    if seen is None or modes is None or base is None:
        return None
    non_regular: list[str] = []
    changed: list[str] = []
    unknown: list[str] = []
    for path in sorted(set(seen) | set(modes)):
        mode = modes.get(path)
        digest = seen.get(path)
        if mode is None:
            if path in seen and digest is not None:
                unknown.append(path)  # a present file without its entry: fail closed
            continue
        if path not in seen:
            unknown.append(path)  # an entry outside the observed delta
            continue
        if mode == DELETED_MODE:
            if digest is not None:
                unknown.append(path)  # "deleted" but hashed: inconsistent
            continue
        if mode not in REGULAR_MODES:
            non_regular.append(f"{path} ({_MODE_NAMES.get(mode, 'mode ' + str(mode))})")
            continue
        if base_modes is None:
            continue
        before = base.get(path)
        if before is None:
            if mode != NEW_FILE_MODE:
                changed.append(f"{path} (new file {mode}, tools create {NEW_FILE_MODE})")
        elif before != mode:
            changed.append(f"{path} ({before} -> {mode})")
    parts: list[str] = []
    if non_regular:
        parts.append(f"not a regular file: {_listed(non_regular)}")
    if changed:
        parts.append(f"mode changed: {_listed(changed)}")
    if unknown:
        parts.append(f"entry and delta disagree: {_listed(unknown)}")
    return parts


def check_worktree_integrity_full(
    observed: Mapping[str, str | None],
    expected: Mapping[str, str | None],
    *,
    entries: Mapping[str, str] | None = None,
    base_modes: Mapping[str, str] | None = None,
) -> RuleOutcome:
    """POL-21, full (04 POL-21; REG T-02; P4-01 acceptance (m)): the minimal content check, plus
    a `.git` component in any delta path or entry, and, when `entries` gives the git mode of
    every delta path, every non-regular entry (symlink, gitlink, directory, anything else), a
    mode change against `base_modes`, and a new file whose mode is not `NEW_FILE_MODE` → ESCALATE.

    `entries` maps each delta path to its git mode string (a deletion may be absent or
    `DELETED_MODE`); a present file without an entry, or an entry outside the delta, escalates
    (fail closed). `base_modes` maps base paths to their git modes."""
    parts: list[str] = []
    minimal = check_worktree_integrity(observed, expected)
    if minimal.outcome is not Decision.ALLOW:
        parts.append(minimal.detail.removeprefix("worktree delta differs: "))
    git = sorted(
        {p for p in (*observed, *(entries or {})) if isinstance(p, str) and has_git_component(p)}
    )
    if git:
        parts.append(f".git entry: {_listed(git)}")
    if entries is not None:
        if base_modes is None:
            # P4-01r M2 (L243): without the base modes a mode change cannot be seen; refuse
            # rather than report a check that did not run (fail closed).
            parts.append("git entries without base modes: mode changes cannot be checked")
        modes = _mode_problems(observed, entries, base_modes)
        if modes is None:
            parts.append("an entry path is outside the worktree or given twice")
        else:
            parts.extend(modes)
    if not parts:
        if entries is None:
            ran = "content and .git checks only; no git modes given, so modes were not checked"
        else:
            ran = "every entry a regular file with its base mode"
        return outcome(
            "POL-21",
            Decision.ALLOW,
            f"delta equals the {len(expected)} tool-made edits ({ran})",
        )
    return outcome("POL-21", Decision.ESCALATE, "worktree delta differs: " + "; ".join(parts))


def commit_tree_matches(commit_tree_id: str, diff_hash: str) -> RuleOutcome:
    """04 POL-21, the commit half (03 §9): the commit must carry exactly the evidence tree. Both
    must be full git object IDs (40 or 64 lowercase hex) and equal, else ESCALATE."""
    valid = all(
        isinstance(v, str) and _OBJECT_ID_RE.fullmatch(v) is not None
        for v in (commit_tree_id, diff_hash)
    )
    if valid and commit_tree_id == diff_hash:
        return outcome("POL-21", Decision.ALLOW, "the commit tree equals the evidence diff hash")
    if not valid:
        return outcome("POL-21", Decision.ESCALATE, "a tree id is not a full git object id")
    return outcome(
        "POL-21",
        Decision.ESCALATE,
        f"the commit tree {commit_tree_id[:12]} differs from the diff hash {diff_hash[:12]}",
    )
