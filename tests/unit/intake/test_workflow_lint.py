# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The workflow linter and the settings checklist (P3-09 (d), (f); REG T-05; 15 L-H26).

The bad workflow files are hand-written test inputs, built here as text."""

from __future__ import annotations

from pathlib import Path

import pytest

from sentinel.intake.ci import S05_STATUS
from sentinel.intake.workflow_lint import (
    CHECKLIST_ITEMS,
    lint_workflow,
    lint_workflow_file,
    parse_checklist,
    render_checklist,
)

TEMPLATE = Path(__file__).resolve().parents[3] / "fixtures" / "ci_workflow" / "ci.yml.template"
ZEROS = "0" * 40
GOOD_SHA = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"


def codes(text: str) -> set[str]:
    return {f.code for f in lint_workflow(text)}


def template_with(sha: str) -> str:
    text = TEMPLATE.read_text(encoding="utf-8")
    assert ZEROS in text
    return text.replace(ZEROS, sha)


def test_template_as_shipped_fails_on_the_placeholder():
    findings = lint_workflow_file(TEMPLATE)
    assert {f.code for f in findings} == {"placeholder"}


def test_template_with_a_wellformed_sha_passes():
    assert lint_workflow(template_with(GOOD_SHA)) == []


@pytest.mark.parametrize(
    "pin",
    [
        "a1b2c3d4e5f60718293a4b5c6d7e8f901234567",  # 39
        "a1b2c3d4e5f60718293a4b5c6d7e8f90123456789",  # 41
        "v4",
        "main",
        "A1B2C3D4E5F60718293A4B5C6D7E8F9012345678",  # upper case
        "g1b2c3d4e5f60718293a4b5c6d7e8f9012345678",  # not hex
        "",
    ],
)
def test_any_pin_that_is_not_exactly_40_hex_fails(pin):
    assert "uses_not_sha" in codes(template_with(pin))


def test_a_comment_cannot_hide_a_bad_pin_or_fake_a_good_one():
    text = template_with(GOOD_SHA).replace(GOOD_SHA, "v4  # " + GOOD_SHA)
    assert "uses_not_sha" in codes(text)


BASE = """name: ci
on:
  pull_request:
  push:
permissions:
  contents: read
jobs:
  tests:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@{sha}
        with:
          persist-credentials: false
      - run: python -m pytest -q
"""


def base(**changes: str) -> str:
    text = BASE.format(sha=GOOD_SHA)
    for old, new in changes.items():
        text = text.replace(old.replace("__", " "), new)
    return text


def test_base_is_clean():
    assert lint_workflow(base()) == []


BAD = {
    "write_permission": (
        BASE.format(sha=GOOD_SHA).replace("contents: read", "contents: write"),
        {"permissions_not_read", "permissions_contents"},
    ),
    "write_all": (
        BASE.format(sha=GOOD_SHA).replace(
            "permissions:\n  contents: read", "permissions: write-all"
        ),
        {"write_all", "permissions_scalar", "permissions_contents"},
    ),
    "read_all_scalar": (
        BASE.format(sha=GOOD_SHA).replace(
            "permissions:\n  contents: read", "permissions: read-all"
        ),
        {"permissions_scalar", "permissions_contents"},
    ),
    "job_level_write": (
        BASE.format(sha=GOOD_SHA).replace(
            "    runs-on: ubuntu-latest",
            "    permissions:\n      pull-requests: write\n    runs-on: ubuntu-latest",
        ),
        {"permissions_not_read"},
    ),
    "no_permissions": (
        BASE.format(sha=GOOD_SHA).replace("permissions:\n  contents: read\n", ""),
        {"permissions_missing"},
    ),
    "secrets": (
        BASE.format(sha=GOOD_SHA) + "      - run: echo ${{ secrets.TOKEN }}\n",
        {"secrets"},
    ),
    "secrets_inherit": (BASE.format(sha=GOOD_SHA) + "    secrets: inherit\n", {"secrets"}),
    "pull_request_target": (
        BASE.format(sha=GOOD_SHA).replace("  pull_request:\n", "  pull_request_target:\n"),
        {"pull_request_target", "triggers"},
    ),
    "workflow_run": (
        BASE.format(sha=GOOD_SHA).replace("  push:\n", "  workflow_run:\n"),
        {"workflow_run", "triggers"},
    ),
    "flow_triggers": (
        BASE.format(sha=GOOD_SHA).replace(
            "on:\n  pull_request:\n  push:\n", "on: [push, schedule]\n"
        ),
        {"triggers"},
    ),
    "self_hosted": (
        BASE.format(sha=GOOD_SHA).replace("ubuntu-latest", "self-hosted"),
        {"self_hosted", "runner"},
    ),
    "custom_runner_label": (
        BASE.format(sha=GOOD_SHA).replace("ubuntu-latest", "my-box"),
        {"runner"},
    ),
    "unpinned_action": (
        BASE.format(sha=GOOD_SHA).replace("@" + GOOD_SHA, "@v4"),
        {"uses_not_sha"},
    ),
    "third_party_unpinned": (
        BASE.format(sha=GOOD_SHA) + "      - uses: someone/tool@main\n",
        {"uses_not_sha"},
    ),
    "local_action": (BASE.format(sha=GOOD_SHA) + "      - uses: ./.github/act\n", {"uses_local"}),
    "docker_action": (
        BASE.format(sha=GOOD_SHA) + "      - uses: docker://alpine:3\n",
        {"uses_local"},
    ),
    "checkout_persists": (
        BASE.format(sha=GOOD_SHA).replace(
            "persist-credentials: false", "persist-credentials: true"
        ),
        {"checkout_credentials"},
    ),
    "checkout_without_with": (
        BASE.format(sha=GOOD_SHA).replace(
            "        with:\n          persist-credentials: false\n", ""
        ),
        {"checkout_credentials"},
    ),
    "anchor": (BASE.format(sha=GOOD_SHA) + "x: &a 1\n", {"unreadable"}),
    "tab": (BASE.format(sha=GOOD_SHA).replace("  contents", "\tcontents"), {"unreadable"}),
}


@pytest.mark.parametrize("name", sorted(BAD))
def test_bad_workflow_files_fail(name):
    text, expected = BAD[name]
    found = codes(text)
    assert found, f"{name} passed the linter"
    assert expected <= found, (name, found)


def test_only_the_checkout_of_a_step_counts_for_persist_credentials():
    # A second step's `persist-credentials: false` must not satisfy the checkout step.
    text = (
        BASE.format(sha=GOOD_SHA).replace(
            "        with:\n          persist-credentials: false\n", ""
        )
        + "      - uses: actions/checkout@"
        + GOOD_SHA
        + "\n        with:\n          persist-credentials: false\n"
    )
    findings = [f for f in lint_workflow(text) if f.code == "checkout_credentials"]
    assert len(findings) == 1


# --- the settings checklist -----------------------------------------------------------------


def test_checklist_starts_unattested_and_never_says_verified():
    text = render_checklist()
    state = parse_checklist(text)
    assert set(state) == {i.key for i in CHECKLIST_ITEMS}
    assert set(state.values()) == {"not attested"}
    assert "verified" not in text.lower().replace("verifies none", "")
    assert "date:" in text


def test_checklist_attests_only_with_name_date_and_evidence():
    lines = render_checklist().splitlines()
    first, second, third = (i.key for i in CHECKLIST_ITEMS[:3])
    out = []
    for line in lines:
        if line.startswith(f"[{first}]"):
            line = f"[{first}] attested-by: A Human | date: 2026-11-30 | evidence: dump.json"
        elif line.startswith(f"[{second}]"):
            line = f"[{second}] attested-by: A Human | date: soon | evidence: dump.json"
        elif line.startswith(f"[{third}]"):
            line = f"[{third}] attested-by:  | date: 2026-11-30 | evidence: x"
        out.append(line)
    state = parse_checklist("\n".join(out))
    assert state[first] == "attested"
    assert state[second] == "not attested"
    assert state[third] == "not attested"
    assert set(state.values()) <= {"attested", "not attested"}


def test_s05_is_reported_not_run():
    assert S05_STATUS == "not run"
