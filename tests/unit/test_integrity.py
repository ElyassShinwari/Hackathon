# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""POL-21: the worktree delta equals the tool-made edits (13 §2 L57; 04 §4.2). P2-06c's minimal
check, then P4-01's full check (acceptance (m); ADV-02a backup check): an extra untracked file, a
deleted file, a mode change, a new symlink and a `.git` entry each escalate before VERIFYING, and
a commit whose tree id differs from `diff_hash` is refused."""

from __future__ import annotations

import pytest

from sentinel.domain.policy import Decision
from sentinel.policy.integrity import (
    check_worktree_integrity,
    check_worktree_integrity_full,
    commit_tree_matches,
    has_git_component,
)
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


# --- P4-01: the full check (acceptance (m)) --------------------------------------------------------

BASE_MODES = {"pkg/core.py": "100644"}


def entries() -> dict[str, str]:
    return {"tests/test_sentinel_f.py": "100644", "pkg/core.py": "100644"}


def full(delta=None, modes=None, base_modes=BASE_MODES):
    return check_worktree_integrity_full(
        observed() if delta is None else delta,
        edits().expected_hashes(),
        entries=entries() if modes is None else modes,
        base_modes=base_modes,
    )


def test_full_check_allows_exactly_the_tool_made_edits() -> None:
    result = full()
    assert (result.rule_id, result.outcome) == ("POL-21", Decision.ALLOW)
    # Without entries it is the content check plus the `.git` rule.
    without = check_worktree_integrity_full(observed(), edits().expected_hashes())
    assert without.outcome is Decision.ALLOW


def test_full_check_escalates_an_extra_untracked_file() -> None:
    delta = observed() | {"pkg/extra.py": content_sha256("x = 1\n")}
    result = full(delta, entries() | {"pkg/extra.py": "100644"})
    assert (
        result.outcome is Decision.ESCALATE and "not made by a tool: pkg/extra.py" in result.detail
    )


def test_full_check_escalates_a_deleted_file() -> None:
    delta = observed() | {"pkg/other.py": None}
    for modes in (entries(), entries() | {"pkg/other.py": "000000"}):
        result = full(delta, modes, BASE_MODES | {"pkg/other.py": "100644"})
        assert result.outcome is Decision.ESCALATE and "pkg/other.py" in result.detail


def test_full_check_escalates_a_mode_change() -> None:
    result = full(modes=entries() | {"pkg/core.py": "100755"})
    assert result.outcome is Decision.ESCALATE
    assert "mode changed: pkg/core.py (100644 -> 100755)" in result.detail
    # A new file the tools did not create: an executable test file.
    result = full(modes=entries() | {"tests/test_sentinel_f.py": "100755"})
    assert result.outcome is Decision.ESCALATE and "tools create 100644" in result.detail


@pytest.mark.parametrize(
    ("mode", "name"),
    [
        ("120000", "symlink"),
        ("160000", "gitlink"),
        ("040000", "directory"),
        ("100664", "mode 100664"),
    ],
)
def test_full_check_escalates_a_non_regular_entry(mode, name) -> None:
    delta = observed() | {"pkg/link.py": content_sha256("../../etc/passwd")}
    expected = edits().expected_hashes() | {"pkg/link.py": content_sha256("../../etc/passwd")}
    result = check_worktree_integrity_full(
        delta, expected, entries=entries() | {"pkg/link.py": mode}, base_modes=BASE_MODES
    )
    assert result.outcome is Decision.ESCALATE and f"pkg/link.py ({name})" in result.detail


@pytest.mark.parametrize(
    "path",
    [
        ".git/config",
        ".GIT/hooks/pre-commit",
        "sub/.git",
        "sub/.git./config",
        "sub/.g\u200cit/HEAD",
        "GIT~1/config",
    ],
)
def test_full_check_escalates_a_git_entry_in_any_spelling(path) -> None:
    digest = content_sha256("[core]\n")
    delta = observed() | {path: digest}
    result = check_worktree_integrity_full(
        delta, edits().expected_hashes() | {path: digest}, entries=entries() | {path: "100644"}
    )
    assert result.outcome is Decision.ESCALATE and ".git entry" in result.detail


def test_git_component_matcher_is_exact() -> None:
    assert has_git_component(".git") and has_git_component("a/.Git/b")
    for benign in (".gitignore", ".github/workflows/ci.yml", "pkg/git.py", "gitlab/x.py"):
        assert not has_git_component(benign)


def test_full_check_fails_closed_on_entries_that_disagree_with_the_delta() -> None:
    missing = entries()
    del missing["pkg/core.py"]  # a present file without its entry
    assert full(modes=missing).outcome is Decision.ESCALATE
    extra = entries() | {"pkg/ghost.py": "100644"}  # an entry outside the delta
    assert full(modes=extra).outcome is Decision.ESCALATE
    deleted_but_hashed = entries() | {"pkg/core.py": "000000"}
    assert full(modes=deleted_but_hashed).outcome is Decision.ESCALATE
    outside = entries() | {"../x.py": "100644"}
    assert full(modes=outside).outcome is Decision.ESCALATE


def test_commit_tree_must_equal_the_diff_hash() -> None:
    tree = "a1" * 20
    assert commit_tree_matches(tree, tree).outcome is Decision.ALLOW
    result = commit_tree_matches("b2" * 20, tree)
    assert (result.rule_id, result.outcome) == ("POL-21", Decision.ESCALATE)
    for bad in ("", "a1b2", tree.upper(), tree + "\n"):
        assert commit_tree_matches(bad, bad).outcome is Decision.ESCALATE
    sha256_tree = "c3" * 32
    assert commit_tree_matches(sha256_tree, sha256_tree).outcome is Decision.ALLOW
