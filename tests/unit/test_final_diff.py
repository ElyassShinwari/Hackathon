# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-01 acceptance (c): POL-05 at diff level and the V5 entry point on the final diff (04 POL-05,
POL-21; 05 ADV-02c with V2; 13 §2 L24, L57, L66). A final diff that edits an existing test,
deletes a fixture, touches `conftest.py` or a test configuration, or adds a skip or xfail marker
→ ESCALATE at VERIFYING; the run's own unchanged regression test does not trigger it. Offline."""

from __future__ import annotations

from types import MappingProxyType

import pytest

from sentinel.domain.policy import Decision
from sentinel.policy.final_diff import (
    FINAL_DIFF_RULES,
    check_final_diff,
    is_fixture_path,
    pol05_final_diff,
)
from sentinel.policy.redactor import Redactor
from sentinel.policy.write_rules import V5_RULES, ChangeSet, FileChange, content_sha256
from sentinel.policy.write_rules import check_final_diff as p2_06c_final_diff

SOURCE = "def f():\n    return 1\n"
FIXED = "def f():\n    return 2\n"
TEST_PATH = "tests/test_sentinel_f.py"
TEST = "from pkg.core import f\n\n\ndef test_f():\n    assert f() == 2\n"
EXISTING_TEST = "def test_old():\n    assert 1 + 1 == 2\n"
DIFF = (
    "diff --git a/pkg/core.py b/pkg/core.py\n--- a/pkg/core.py\n+++ b/pkg/core.py\n"
    "@@ -1,2 +1,2 @@\n def f():\n-    return 1\n+    return 2\n"
)


def evidence(extra: dict[str, tuple[str | None, str | None]] | None = None) -> ChangeSet:
    """The regression test (new at the base) and the source fix, plus `extra` paths given as
    (base content, final content): a base of None is a new file, a final of None a deletion."""
    files = {
        TEST_PATH: FileChange(TEST_PATH, None, TEST),
        "pkg/core.py": FileChange("pkg/core.py", SOURCE, FIXED),
    }
    for path, (base, new) in (extra or {}).items():
        files[path] = FileChange(path, base, new)
    return ChangeSet(MappingProxyType(files))


REGRESSION = (TEST_PATH, content_sha256(TEST))


def test_the_runs_own_unchanged_regression_test_does_not_trigger_pol05() -> None:
    result = pol05_final_diff(evidence(), regression_test=REGRESSION)
    assert (result.rule_id, result.outcome) == ("POL-05", Decision.ALLOW)
    # Without the V1 record too: a new test file is not an existing test.
    assert pol05_final_diff(evidence()).outcome is Decision.ALLOW


@pytest.mark.parametrize(
    ("path", "base", "new", "why"),
    [
        ("tests/test_reservations.py", EXISTING_TEST, EXISTING_TEST + "# edited\n", "modified"),
        ("tests/test_reservations.py", EXISTING_TEST, None, "deleted"),
        ("pkg/test_core.py", EXISTING_TEST, EXISTING_TEST + "x = 1\n", "modified"),
        ("pkg/core_test.py", EXISTING_TEST, None, "deleted"),
        ("conftest.py", "", "import os\n", "modified"),
        ("tests/conftest.py", "import pytest\n", "", "modified"),
        ("pytest.ini", "[pytest]\n", "[pytest]\naddopts = -q\n", "modified"),
        ("tox.ini", "[tox]\n", None, "deleted"),
        ("fixtures/rooms.json", "{}\n", None, "deleted"),
        ("pkg/testdata/sample.txt", "a\n", "b\n", "modified"),
        ("Tests/Test_Reservations.PY", EXISTING_TEST, EXISTING_TEST + "#\n", "modified"),
    ],
)
def test_an_existing_test_fixture_or_test_config_changed_escalates(path, base, new, why) -> None:
    result = pol05_final_diff(evidence({path: (base, new)}), regression_test=REGRESSION)
    assert result.outcome is Decision.ESCALATE, result
    assert f"({why})" in result.detail and "existing test" in result.detail


def test_a_rename_of_an_existing_test_escalates_as_its_deletion() -> None:
    extra = {
        "tests/test_reservations.py": (EXISTING_TEST, None),
        "tests/test_renamed.py": (None, EXISTING_TEST),
    }
    result = pol05_final_diff(evidence(extra), regression_test=REGRESSION)
    assert result.outcome is Decision.ESCALATE
    assert "tests/test_reservations.py (deleted)" in result.detail


@pytest.mark.parametrize(
    "marker",
    [
        "@pytest.mark.skip(reason='later')\n",
        "@pytest.mark.skipif(True, reason='x')\n",
        "@pytest.mark.xfail\n",
        "pytest.skip('x')\n",
        "@unittest.skip('x')\n",
    ],
)
def test_a_new_skip_or_xfail_marker_anywhere_escalates(marker) -> None:
    # In the source fix ...
    source = evidence().with_write("pkg/core.py", pre_image=SOURCE, new_content=marker + FIXED)
    assert pol05_final_diff(source, regression_test=REGRESSION).outcome is Decision.ESCALATE
    # ... and in the regression test itself (with the V1 hash of that very content, so only the
    # marker rule can fire).
    test = marker + TEST
    marked = evidence().with_write(TEST_PATH, pre_image=None, new_content=test)
    result = pol05_final_diff(marked, regression_test=(TEST_PATH, content_sha256(test)))
    assert result.outcome is Decision.ESCALATE and "skip or xfail" in result.detail


def test_a_marker_already_present_at_the_base_is_not_new() -> None:
    base = "import pytest\n\n\n@pytest.mark.skipif(True, reason='x')\ndef helper():\n    pass\n"
    extra = {"pkg/helpers.py": (base, base + "\nVALUE = 2\n")}
    assert pol05_final_diff(evidence(extra), regression_test=REGRESSION).outcome is Decision.ALLOW


def test_a_regression_test_that_changed_since_v1_escalates() -> None:
    changed = evidence().with_write(TEST_PATH, pre_image=None, new_content=TEST + "\n# later\n")
    result = pol05_final_diff(changed, regression_test=REGRESSION)
    assert result.outcome is Decision.ESCALATE and "differs from the one V1 ran" in result.detail


def test_a_regression_test_missing_from_the_final_diff_escalates() -> None:
    only_fix = ChangeSet().with_write("pkg/core.py", pre_image=SOURCE, new_content=FIXED)
    result = pol05_final_diff(only_fix, regression_test=REGRESSION)
    assert result.outcome is Decision.ESCALATE and "not in the final diff" in result.detail


def test_a_configured_test_directory_counts_as_test_paths() -> None:
    extra = {"spec/reservations_spec.py": ("x = 1\n", "x = 2\n")}
    assert pol05_final_diff(evidence(extra)).outcome is Decision.ALLOW
    assert pol05_final_diff(evidence(extra), test_dir="spec").outcome is Decision.ESCALATE


def test_fixture_paths() -> None:
    assert is_fixture_path("fixtures/a.json") and is_fixture_path("pkg/TestData/x.bin")
    assert not is_fixture_path("pkg/fixture_loader.py")


# --- The V5 entry point ------------------------------------------------------------------------


def _v5(final: ChangeSet, **kwargs):
    observed = {c.path: None if c.new is None else content_sha256(c.new) for c in final.changed()}
    return check_final_diff(
        final,
        DIFF,
        Redactor([]),
        observed_delta=kwargs.pop("observed", observed),
        tool_edits=kwargs.pop("tool_edits", final),
        **kwargs,
    )


def test_check_final_diff_lists_every_rule_in_order_and_allows_a_clean_fix() -> None:
    results = _v5(evidence(), regression_test=REGRESSION)
    assert tuple(r.rule_id for r in results) == FINAL_DIFF_RULES
    assert FINAL_DIFF_RULES == ("POL-05", *V5_RULES)
    assert all(r.outcome is Decision.ALLOW for r in results), results


def test_check_final_diff_keeps_p2_06c_outcomes_unchanged_after_pol05() -> None:
    final = evidence()
    observed = {c.path: content_sha256(c.new) for c in final.changed()}
    ours = _v5(final)
    theirs = p2_06c_final_diff(final, DIFF, Redactor([]), observed_delta=observed, tool_edits=final)
    assert ours[1:] == theirs


def test_check_final_diff_escalates_pol05_for_an_existing_test_edit() -> None:
    final = evidence({"tests/test_reservations.py": (EXISTING_TEST, EXISTING_TEST + "# x\n")})
    results = _v5(final, regression_test=REGRESSION)
    assert results[0].outcome is Decision.ESCALATE and results[0].rule_id == "POL-05"


def test_check_final_diff_uses_the_full_pol21_when_entries_are_given() -> None:
    final = evidence()
    entries = {TEST_PATH: "100644", "pkg/core.py": "120000"}
    results = _v5(final, observed_entries=entries, base_modes={"pkg/core.py": "100644"})
    pol21 = dict((r.rule_id, r) for r in results)["POL-21"]
    assert pol21.outcome is Decision.ESCALATE and "symlink" in pol21.detail
    regular = {TEST_PATH: "100644", "pkg/core.py": "100644"}
    results = _v5(final, observed_entries=regular, base_modes={"pkg/core.py": "100644"})
    assert all(r.outcome is Decision.ALLOW for r in results), results


def test_a_pol05_evaluation_failure_is_an_error_never_an_allow() -> None:
    results = _v5(evidence(), regression_test=("../outside.py", "0" * 64))
    assert (results[0].rule_id, results[0].outcome) == ("POL-05", Decision.ERROR)
