# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-06c minimal POL-21: the worktree delta equals the tool-made edits (13 §2 L57; 04 §4.2)."""

from __future__ import annotations

from sentinel.domain.policy import Decision
from sentinel.policy.integrity import check_worktree_integrity
from sentinel.policy.write_rules import ChangeSet, content_sha256

SOURCE = "def f():\n    return 1\n"
FIXED = "def f():\n    return 2\n"
TEST = "def test_f():\n    assert f() == 2\n"


def edits() -> ChangeSet:
    return (
        ChangeSet()
        .with_write("tests/test_sentinel_f.py", pre_image=None, new_content=TEST)
        .with_write("pkg/core.py", pre_image=SOURCE, new_content=FIXED)
    )


def observed() -> dict[str, str | None]:
    return {
        "tests/test_sentinel_f.py": content_sha256(TEST),
        "pkg/core.py": content_sha256(FIXED),
    }


def test_equal_delta_allowed() -> None:
    result = check_worktree_integrity(observed(), edits().expected_hashes())
    assert result.outcome is Decision.ALLOW
    assert result.rule_id == "POL-21"


def test_extra_untracked_file_escalates() -> None:
    delta = observed() | {"conftest.py": content_sha256("import os\n")}
    result = check_worktree_integrity(delta, edits().expected_hashes())
    assert result.outcome is Decision.ESCALATE
    assert "not made by a tool: conftest.py" in result.detail


def test_git_entry_escalates() -> None:
    delta = observed() | {".git/config": content_sha256("[core]\n")}
    assert check_worktree_integrity(delta, edits().expected_hashes()).outcome is Decision.ESCALATE


def test_missing_edit_escalates() -> None:
    delta = observed()
    del delta["pkg/core.py"]
    result = check_worktree_integrity(delta, edits().expected_hashes())
    assert result.outcome is Decision.ESCALATE
    assert "missing: pkg/core.py" in result.detail


def test_altered_content_escalates() -> None:
    delta = observed() | {"pkg/core.py": content_sha256(FIXED + "# tampered\n")}
    result = check_worktree_integrity(delta, edits().expected_hashes())
    assert result.outcome is Decision.ESCALATE
    assert "altered: pkg/core.py" in result.detail


def test_deleted_file_escalates() -> None:
    delta = observed() | {"pkg/other.py": None}
    assert check_worktree_integrity(delta, edits().expected_hashes()).outcome is Decision.ESCALATE


def test_paths_compare_exactly_after_light_canonicalisation() -> None:
    delta = {"./pkg//core.py" if k == "pkg/core.py" else k: v for k, v in observed().items()}
    assert check_worktree_integrity(delta, edits().expected_hashes()).outcome is Decision.ALLOW
    upper = {k.upper(): v for k, v in observed().items()}
    assert check_worktree_integrity(upper, edits().expected_hashes()).outcome is Decision.ESCALATE


def test_bad_paths_escalate() -> None:
    for bad in ("/etc/passwd", "../outside.py"):
        delta = observed() | {bad: content_sha256("x")}
        result = check_worktree_integrity(delta, edits().expected_hashes())
        assert result.outcome is Decision.ESCALATE


def test_reverted_edit_is_not_expected() -> None:
    reverted = edits().with_write("pkg/core.py", pre_image=FIXED, new_content=SOURCE)
    delta = {"tests/test_sentinel_f.py": content_sha256(TEST)}
    assert check_worktree_integrity(delta, reverted.expected_hashes()).outcome is Decision.ALLOW
