# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The V5 entry point on the final diff, with POL-05 at diff level (P4-01; 04 POL-05, POL-21;
02 §6; 03 §4; 13 §2 L24, L57, L66; 16 L-I2).

`check_final_diff` runs, in `FINAL_DIFF_RULES` order: POL-05 at diff level, then exactly P2-06c's
`write_rules.check_final_diff` (POL-06 ESCALATE, POL-07, POL-08 on the whole evidence diff with
the regression test, POL-09 on every changed file, POL-10 on the diff text, POL-21), with its
POL-21 replaced by the full check (`integrity.check_worktree_integrity_full`) when the caller
passes the git entries of the delta. P2-06c's function stays unchanged until the lead switches
the V5 call site to this one (16 L-I1).

POL-05 at diff level (04 POL-05: "ESCALATE at VERIFYING if any existing test changed"; P4-01
brief item 5). The final evidence diff (the tree behind `diff_hash`, L66) may not:
- modify, delete or rename a test file, a fixture, `conftest.py` or a test configuration that
  exists at the base revision. Contents are compared against the base (`ChangeSet.changed`, the
  same comparison as their hashes); a rename shows as the deletion of an existing path;
- add a skip or xfail marker of the L24 list anywhere, in any changed file, the run's own
  regression test included;
- carry a regression test whose content differs from the one V1 ran (its SHA-256).

The run's own regression test, new at the base and unchanged since V1, is not an existing test.
An ESCALATE is never counted (REG §7a D14b); the edit-level POL-05 DENY of P2-06a is unchanged
and still counted.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Final

from sentinel.domain.policy import Decision, RuleOutcome
from sentinel.policy import rules
from sentinel.policy.integrity import check_worktree_integrity_full
from sentinel.policy.write_rules import (
    DEFAULT_LIMITS,
    ChangeSet,
    DiffLimits,
    canonical_path,
    content_sha256,
    normalise_path,
    outcome,
)
from sentinel.policy.write_rules import check_final_diff as _p2_06c_final_diff

if TYPE_CHECKING:
    from sentinel.policy.redactor import Redactor

__all__ = [
    "FINAL_DIFF_RULES",
    "FIXTURE_DIR_NAMES",
    "check_final_diff",
    "is_fixture_path",
    "pol05_final_diff",
]

#: The rules `check_final_diff` evaluates, in order (V5 lists every rule it checked, L57).
FINAL_DIFF_RULES: Final = ("POL-05", "POL-06", "POL-07", "POL-08", "POL-09", "POL-10", "POL-21")
#: Directory names that hold test fixtures (04 POL-05 "fixtures"), matched case-insensitively on
#: every normalised component (L24).
FIXTURE_DIR_NAMES: Final = frozenset({"fixtures", "testdata"})
_LISTED: Final = 5
#: P4-01r L4: skip forms beside L24's list, matched at V5 only on the case-folded text with all
#: whitespace removed (`pytest.skip (`, `@mark.skip` after `from pytest import mark`,
#: `from pytest import skip`, `importorskip`, `__test__ = False`). The edit-level POL-05 list
#: (counted, D14b) stays L24's; these only make V5's uncounted ESCALATE stricter.
DIFF_SKIP_MARKERS: Final = (
    "pytest.skip(",
    "mark.skip",
    "mark.xfail",
    "importorskip(",
    "frompytestimportskip",
    "frompytestimportxfail",
    "__test__=false",
)


def squeezed_skip_markers(new: str, base: str | None) -> tuple[str, ...]:
    """`DIFF_SKIP_MARKERS` (V5 only, P4-01r L4) whose count grows from the base to the new text."""
    squeezed_new = "".join(new.casefold().split())
    squeezed_old = "".join((base or "").casefold().split())
    return tuple(m for m in DIFF_SKIP_MARKERS if squeezed_new.count(m) > squeezed_old.count(m))


def diff_skip_markers(new: str, base: str | None, path: str | None = None) -> tuple[str, ...]:
    """L24's markers, `DIFF_SKIP_MARKERS` and, with `path`, the AST forms of
    `code_patterns.skip_marker_forms` (RT-ACT-41: aliases and receivers) whose count grows."""
    found = list(rules.new_skip_markers(new, base))
    found += [m for m in squeezed_skip_markers(new, base) if m not in found]
    if path is not None:
        from sentinel.policy.code_patterns import skip_marker_forms

        found += [f for f in skip_marker_forms(path, base, new) if f not in found]
    return tuple(found)


def is_fixture_path(path: str) -> bool:
    """A path with a fixture component (`fixtures`, `testdata`), any case, after the L24
    normalisation: a file under such a directory, or one named so."""
    return any(c in FIXTURE_DIR_NAMES for c in normalise_path(path).split("/"))


def _listed(items: list[str]) -> str:
    shown = ", ".join(items[:_LISTED])
    return shown + (f" and {len(items) - _LISTED} more" if len(items) > _LISTED else "")


def pol05_final_diff(
    final: ChangeSet,
    *,
    test_dir: str = "tests",
    regression_test: tuple[str, str] | None = None,
) -> RuleOutcome:
    """POL-05 at diff level (see the module docstring) → ESCALATE, else ALLOW.

    `final` holds base versus evidence tree for every path of the evidence diff (L66).
    `regression_test` is (path, SHA-256 of the content V1 ran), from the run's record; with it,
    the test must be in the diff with exactly that content. A regression-test path that is not
    a worktree path raises ValueError (a caller defect; `check_final_diff` fails closed)."""
    regression_key = None if regression_test is None else canonical_path(regression_test[0])
    existing: list[str] = []
    markers: list[str] = []
    for change in final.changed():
        protected = rules.is_test_path(change.path, test_dir) or is_fixture_path(change.path)
        if change.base is not None and protected:
            what = "deleted" if change.new is None else "modified"
            existing.append(f"{change.path} ({what})")
        found = diff_skip_markers(change.new or "", change.base, change.path)
        if found:
            markers.append(f"{change.path} ({', '.join(found)})")
    parts: list[str] = []
    if existing:
        parts.append(
            f"an existing test, fixture or test configuration changed: {_listed(existing)}"
        )
    if markers:
        parts.append(f"new skip or xfail marker: {_listed(markers)}")
    if regression_test is not None:
        change = final.files.get(regression_key)  # type: ignore[arg-type]
        if change is None or change.new is None:
            parts.append(f"the regression test {regression_key} is not in the final diff")
        elif content_sha256(change.new) != regression_test[1].lower():
            parts.append(f"the regression test {regression_key} differs from the one V1 ran")
    if parts:
        return outcome("POL-05", Decision.ESCALATE, "; ".join(parts))
    count = len(final.changed())
    return outcome(
        "POL-05",
        Decision.ALLOW,
        f"{count} changed file(s): no existing test, fixture or test configuration changed, "
        "no new skip or xfail marker",
    )


def check_final_diff(
    final: ChangeSet,
    diff_text: str,
    redactor: Redactor,
    *,
    observed_delta: Mapping[str, str | None],
    tool_edits: ChangeSet,
    limits: DiffLimits = DEFAULT_LIMITS,
    test_dir: str = "tests",
    regression_test: tuple[str, str] | None = None,
    observed_entries: Mapping[str, str] | None = None,
    base_modes: Mapping[str, str] | None = None,
    extra_protected: Iterable[str] = (),
    extra_sensitive: Iterable[str] = (),
    repo_root: str | None = None,
) -> tuple[RuleOutcome, ...]:
    """V5 on the final diff, in `FINAL_DIFF_RULES` order (02 §6; 03 §4).

    - `final`, `diff_text`, `observed_delta`, `tool_edits`, `limits`: as P2-06c's
      `write_rules.check_final_diff`, whose outcomes follow POL-05 unchanged;
    - `test_dir`: the repository's configured test directory (03 §11), for POL-05;
    - `regression_test`: (path, V1 SHA-256) of the run's regression test, for POL-05;
    - `observed_entries` (and `base_modes`): the git mode of every delta path (and of the base
      paths); given, POL-21 is the full check of `integrity.check_worktree_integrity_full`;
    - `repo_root`: the run's worktree, whose top-level packages are the target repository's own
      for POL-09's RT-ACT-40 words (L260; `code_patterns.own_top_packages`). None, or a worktree
      that cannot be listed, counts every top-level name as the repository's own.

    A POL-05 evaluation that raises is an ERROR for POL-05, never an ALLOW (03 §1 principle
    7)."""
    from sentinel.policy.code_patterns import own_top_packages

    try:
        pol05 = pol05_final_diff(final, test_dir=test_dir, regression_test=regression_test)
    except Exception as exc:  # fail closed on any evaluation failure
        pol05 = outcome("POL-05", Decision.ERROR, f"POL-05 not evaluated: {type(exc).__name__}")
    outcomes = list(
        _p2_06c_final_diff(
            final,
            diff_text,
            redactor,
            observed_delta=observed_delta,
            tool_edits=tool_edits,
            limits=limits,
            extra_protected=extra_protected,
            extra_sensitive=extra_sensitive,
            own_packages=own_top_packages(repo_root),
        )
    )
    if observed_entries is not None:
        full = check_worktree_integrity_full(
            observed_delta,
            tool_edits.expected_hashes(),
            entries=observed_entries,
            base_modes=base_modes,
        )
        outcomes = [full if o.rule_id == "POL-21" else o for o in outcomes]
    return (pol05, *outcomes)
