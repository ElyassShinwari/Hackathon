# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-06c minimal POL-06, POL-07, POL-08, the change set and the two entry points
(13 §2 L19, L24, L32, L57; 04 §4.2; REG §7a P1)."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from sentinel.domain.policy import Decision
from sentinel.policy.redactor import Redactor
from sentinel.policy.write_rules import (
    V5_RULES,
    WRITE_RULES,
    ChangeSet,
    DiffLimits,
    Phase,
    check_diff_limits,
    check_final_diff,
    check_protected_paths,
    check_sensitive_paths,
    check_write,
    content_sha256,
    count_changed_lines,
    normalise_path,
    protected_class,
)

# One example per POL-06 class (04 §4.2).
PROTECTED = {
    "ci_workflow": [".github/workflows/ci.yml", ".gitlab-ci.yml", "tox.ini", ".circleci/config.yml"],
    "build_deploy": ["Makefile", "Dockerfile", "docker-compose.yml", "deploy.sh", "ci/x.mk"],
    "dependency_manifest": [
        "pyproject.toml",
        "setup.py",
        "requirements-dev.txt",
        "requirements/base.txt",
        "poetry.lock",
        "uv.lock",
    ],
    "packaging_config": ["MANIFEST.in", ".pypirc"],
    "python_startup": ["sitecustomize.py", "lib/usercustomize.py", "site-packages/evil.pth"],
    "git_metadata": [".gitattributes", ".gitmodules", ".git/hooks/pre-commit"],
}

# Case and normalisation tricks (L24).
TRICKS = [
    ".GITHUB/Workflows/x.YML",
    "./src/../.github/workflows/x.yml",
    "SETUP.PY",
    "pkg\\..\\setup.py",
    "SiteCustomize.py",
    "x/EVIL.PTH",
    "setup.py.",
    "ｓｅｔｕｐ.py",  # fullwidth letters, NFKC
    "src//./pyproject.toml",
]


@pytest.mark.parametrize(
    ("cls", "path"), [(cls, path) for cls, paths in PROTECTED.items() for path in paths]
)
def test_pol06_each_class(cls: str, path: str) -> None:
    assert protected_class(path) == cls
    assert check_protected_paths([path], Phase.WRITE).outcome is Decision.DENY
    assert check_protected_paths([path], Phase.VERIFY).outcome is Decision.ESCALATE


@pytest.mark.parametrize("path", TRICKS)
def test_pol06_case_and_normalisation(path: str) -> None:
    assert protected_class(path) is not None, normalise_path(path)


@pytest.mark.parametrize(
    "path", ["roombook/pricing.py", "tests/test_sentinel_overlap.py", "README.md", "docs/setup.md"]
)
def test_pol06_ordinary_paths_allowed(path: str) -> None:
    result = check_protected_paths([path], Phase.WRITE)
    assert result.outcome is Decision.ALLOW
    assert result.rule_id == "POL-06"


@pytest.mark.parametrize(
    "path",
    [
        "roombook/auth.py",
        "roombook/permissions.py",
        "app/security/checks.py",
        "lib/crypto_utils.py",
        "billing/payments.py",
        "db/migrations/0001_init.py",
        "roombook/OAuth.py",
        "Roombook/Permissions.PY",
    ],
)
def test_pol07_globs(path: str) -> None:
    assert check_sensitive_paths([path]).outcome is Decision.ESCALATE


@pytest.mark.parametrize(
    "path", ["roombook/pricing.py", "roombook/reservations.py", "tests/test_sentinel_tax.py"]
)
def test_pol07_ordinary_paths_allowed(path: str) -> None:
    assert check_sensitive_paths([path]).outcome is Decision.ALLOW


@pytest.mark.parametrize(
    "path",
    [
        "dev-requirements.txt",
        "test-requirements.txt",
        "requirements.lock",
        "requirements-dev.lock",
        "pixi.lock",
        "mylib.gemspec",
        "uv.toml",
        "poetry.toml",
        "pdm.toml",
        ".condarc",
        "cloudbuild.yaml",
        "buildspec.yml",
        "bitrise.yml",
        "Jenkinsfile.release",
        "configure.ac",
    ],
)
def test_r2_12_more_protected_paths(path: str) -> None:
    assert check_protected_paths([path], Phase.WRITE).outcome is Decision.DENY
    assert check_protected_paths([path], Phase.VERIFY).outcome is Decision.ESCALATE


@pytest.mark.parametrize(
    "path",
    ["db/migrate/001.py", "alembic/versions/a1.py", "billing/invoice.py", "pay.py", "perms.py", "acl.py"],
)
def test_r2_14_more_sensitive_paths(path: str) -> None:
    assert check_sensitive_paths([path]).outcome is Decision.ESCALATE


@pytest.mark.parametrize("path", ["roombook/payload.py", "db/oracle.py", "ui/display.py"])
def test_r2_14_stems_are_not_substrings(path: str) -> None:
    assert check_sensitive_paths([path]).outcome is Decision.ALLOW


def _lines(count: int, tag: str) -> str:
    return "".join(f"{tag} line {i}\n" for i in range(count))


def test_count_changed_lines() -> None:
    base = _lines(10, "a")
    one_replaced = base.replace("a line 4\n", "b line 4\n")
    assert count_changed_lines(base, one_replaced, 120) == 2
    assert count_changed_lines(base, base + "x\n", 120) == 1
    assert count_changed_lines(None, _lines(7, "n"), 120) == 7
    assert count_changed_lines(_lines(7, "n"), None, 120) == 7
    assert count_changed_lines("a\nb", "a\nb\n", 120) == 2  # missing final newline
    assert count_changed_lines(None, _lines(500, "n"), 120) == 121


def test_pol08_files_boundary() -> None:
    changes = ChangeSet()
    for i in range(5):
        changes = changes.with_write(f"pkg/m{i}.py", pre_image="x = 1\n", new_content="x = 2\n")
    assert check_diff_limits(changes).outcome is Decision.ALLOW
    six = changes.with_write("pkg/m5.py", pre_image="x = 1\n", new_content="x = 2\n")
    assert check_diff_limits(six).outcome is Decision.ESCALATE


def test_pol08_lines_boundary_counts_the_test_file() -> None:
    # 60 lines of source change (30 replaced lines) plus a new test file.
    base = _lines(100, "a")
    new = base
    for i in range(30):
        new = new.replace(f"a line {i}\n", f"b line {i}\n")
    changes = ChangeSet().with_write("pkg/core.py", pre_image=base, new_content=new)
    at_limit = changes.with_write("tests/test_sentinel_x.py", pre_image=None, new_content=_lines(60, "t"))
    assert check_diff_limits(at_limit).outcome is Decision.ALLOW
    over = changes.with_write("tests/test_sentinel_x.py", pre_image=None, new_content=_lines(61, "t"))
    result = check_diff_limits(over)
    assert result.outcome is Decision.ESCALATE
    assert "more than 120" in result.detail


def test_pol08_limits_only_stricter() -> None:
    with pytest.raises(ValueError):
        DiffLimits(max_files=6)
    with pytest.raises(ValueError):
        DiffLimits(max_changed_lines=121)
    strict = DiffLimits(max_files=1, max_changed_lines=3)
    two = (
        ChangeSet()
        .with_write("a.py", pre_image="x\n", new_content="y\n")
        .with_write("b.py", pre_image="x\n", new_content="y\n")
    )
    assert check_diff_limits(two, strict).outcome is Decision.ESCALATE
    settings = SimpleNamespace(policy=SimpleNamespace(diff_max_files=4, diff_max_changed_lines=80))
    assert DiffLimits.from_settings(settings) == DiffLimits(4, 80)


def test_pol08_hostile_content_is_bounded() -> None:
    # Alternating lines defeat prefix and suffix stripping; the count must stay fast.
    base = "".join("x\n" if i % 2 else f"{i}\n" for i in range(30_000))
    new = "".join("x\n" if i % 2 else f"{i + 1}\n" for i in range(30_000))
    start = time.perf_counter()
    assert count_changed_lines(base, new, 120) == 121
    assert time.perf_counter() - start < 5.0


def test_change_set_keeps_the_first_base_and_drops_reverted_files() -> None:
    changes = ChangeSet().with_write("a.py", pre_image="v1\n", new_content="v2\n")
    changes = changes.with_write("a.py", pre_image="v2\n", new_content="v3\n")
    assert changes.files["a.py"].base == "v1\n"
    reverted = changes.with_write("./a.py", pre_image="v3\n", new_content="v1\n")
    assert reverted.changed() == ()
    assert reverted.expected_hashes() == {}
    assert changes.expected_hashes() == {"a.py": content_sha256("v3\n")}
    with pytest.raises(ValueError):
        ChangeSet().with_write("/etc/passwd", pre_image=None, new_content="x")
    with pytest.raises(ValueError):
        ChangeSet().with_write("../x.py", pre_image=None, new_content="x")


def test_check_write_order_and_decisions() -> None:
    candidate = ChangeSet().with_write(
        "tests/test_sentinel_a.py", pre_image=None, new_content="def test_a():\n    assert 1\n"
    )
    results = check_write(candidate, "tests/test_sentinel_a.py")
    assert tuple(r.rule_id for r in results) == WRITE_RULES
    assert all(r.outcome is Decision.ALLOW for r in results)
    workflow = ChangeSet().with_write(".github/workflows/x.yml", pre_image=None, new_content="on: push\n")
    results = check_write(workflow, ".github/workflows/x.yml")
    assert results[0].outcome is Decision.DENY
    with pytest.raises(ValueError):
        check_write(ChangeSet(), "missing.py")


def test_check_write_diff_paths_scope_pol08_only() -> None:
    changes = ChangeSet()
    for i in range(5):  # abandoned reproducer experiments
        changes = changes.with_write(
            f"tests/test_sentinel_try{i}.py", pre_image=None, new_content="x = 1\n"
        )
    candidate = changes.with_write("pkg/core.py", pre_image="a\n", new_content="b\n")
    assert check_write(candidate, "pkg/core.py")[2].outcome is Decision.ESCALATE  # 6 files
    scoped = check_write(candidate, "pkg/core.py", diff_paths=["tests/test_sentinel_try0.py"])
    assert scoped[2].outcome is Decision.ALLOW  # 2 files
    # POL-21 still sees every tool-made edit.
    assert len(candidate.expected_hashes()) == 6


def test_check_final_diff_lists_every_v5_rule() -> None:
    base = "def f():\n    return 1\n"
    new = "def f():\n    return 2\n"
    final = ChangeSet().with_write("pkg/core.py", pre_image=base, new_content=new)
    diff = (
        "diff --git a/pkg/core.py b/pkg/core.py\n--- a/pkg/core.py\n+++ b/pkg/core.py\n"
        "@@ -1,2 +1,2 @@\n def f():\n-    return 1\n+    return 2\n"
    )
    results = check_final_diff(
        final,
        diff,
        Redactor([]),
        observed_delta={"pkg/core.py": content_sha256(new)},
        tool_edits=final,
    )
    assert tuple(r.rule_id for r in results) == V5_RULES
    assert all(r.outcome is Decision.ALLOW for r in results), results


# --- P4-01: a configuration can only add (13 §2 L24; acceptance (d)) ---------------------------


def test_p4_01_extra_protected_paths_and_sensitive_globs_only_add() -> None:
    from sentinel.policy.engine import ChangeSetWritePolicy
    from sentinel.policy.write_rules import extra_patterns, protected_class, sensitive_token

    extra = extra_patterns(["deploy/*.conf", "*.service"])
    assert protected_class("Deploy/App.CONF", extra) == "configured"
    assert protected_class("ops/sentinel.SERVICE", extra) == "configured"
    assert protected_class(".github/workflows/x.yml", extra) == "ci_workflow"  # defaults stay
    assert protected_class("roombook/core.py", extra) is None
    globs = extra_patterns(["*tenant*"])
    assert sensitive_token("roombook/Tenants/views.py", globs) == "*tenant*"
    assert sensitive_token("roombook/auth.py", globs) == "auth"  # defaults stay
    write = check_protected_paths(["deploy/app.conf"], Phase.WRITE, extra)
    verify = check_protected_paths(["deploy/app.conf"], Phase.VERIFY, extra)
    assert (write.outcome, verify.outcome) == (Decision.DENY, Decision.ESCALATE)
    assert check_sensitive_paths(["a/tenant_db.py"], globs).outcome is Decision.ESCALATE
    policy = ChangeSetWritePolicy(extra_protected=["deploy/*.conf"], extra_sensitive=["*tenant*"])
    assert policy.extra_protected == ("deploy/*.conf",) and policy.extra_sensitive == ("*tenant*",)


@pytest.mark.parametrize(
    "bad",
    [["!.github/*"], [""], ["   "], [None], "deploy/*", ["a\x00b"], ["x" * 201],
     [f"p{i}" for i in range(65)]],
    ids=["negation", "empty", "blank", "none", "bare-string", "nul", "long", "too-many"],
)  # fmt: skip
def test_p4_01_a_configuration_that_could_remove_or_hide_a_default_fails_to_load(bad) -> None:
    from sentinel.policy.engine import ChangeSetWritePolicy
    from sentinel.policy.write_rules import extra_patterns

    with pytest.raises(ValueError):
        extra_patterns(bad)
    with pytest.raises(ValueError):
        ChangeSetWritePolicy(extra_protected=bad)


def test_p4_01_case_and_normalisation_tricks_are_caught_at_write_and_verify() -> None:
    for path in (".GITHUB/Workflows/x.YML", ".github\\workflows\\x.yml",
                 "./.github//workflows/x.yml", ".github./workflows/x.yml",
                 "ＭＡＫＥＦＩＬＥ", "pkg/SiteCustomize.PY"):  # fmt: skip
        assert check_protected_paths([path], Phase.WRITE).outcome is Decision.DENY, path
        assert check_protected_paths([path], Phase.VERIFY).outcome is Decision.ESCALATE, path
