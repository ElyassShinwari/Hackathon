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
        {"unreadable"},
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
    "local_action": (BASE.format(sha=GOOD_SHA) + "      - uses: ./.github/act\n", {"uses_not_sha"}),
    "docker_action": (
        BASE.format(sha=GOOD_SHA) + "      - uses: docker://alpine:3\n",
        {"uses_not_sha"},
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


def test_local_and_docker_actions_with_a_pin_are_still_findings():
    for uses in (f"./act@{GOOD_SHA}", f"docker://alpine@{GOOD_SHA}", f"/abs/path@{GOOD_SHA}"):
        text = BASE.format(sha=GOOD_SHA) + f"      - uses: {uses}\n"
        assert "uses_local" in codes(text), uses


# --- the P3-09r bypass files: every one must fail (H1, H2) -------------------------------------

STEP = "      - run: echo hi\n"
JOB = "jobs:\n  tests:\n    runs-on: ubuntu-latest\n    steps:\n"
HEAD = "name: ci\non:\n  push:\npermissions:\n  contents: read\n"


def wf(body: str, head: str = HEAD) -> str:
    return head + body


REVIEWER_BYPASSES = {
    "quoted_uses_key_unpinned": wf(JOB + '      - "uses": someone/tool@main\n'),
    "quoted_uses_checkout_persist": wf(JOB + "      - 'uses': actions/checkout@v4\n"),
    "flow_step_unpinned": wf(
        "jobs:\n  tests:\n    runs-on: ubuntu-latest\n    steps: [{uses: someone/tool@main}]\n"
    ),
    "flow_job_write_custom_runner": wf(
        "jobs:\n  tests: {runs-on: my-own-box, permissions: {contents: write}, steps: []}\n"
    ),
    "multiline_flow_job_permissions": wf(
        "jobs:\n  tests:\n    permissions: {\n      contents: write }\n    runs-on: ubuntu-latest\n"
        "    steps:\n" + STEP
    ),
    "escaped_job_permissions_key": wf(
        'jobs:\n  tests:\n    "permissi\\x6fns": {contents: write}\n    runs-on: ubuntu-latest\n'
        "    steps:\n" + STEP
    ),
    "persist_credentials_under_env": wf(
        JOB
        + f"      - uses: actions/checkout@{GOOD_SHA}\n        env:\n          persist-credentials: false\n"
    ),
    "checkout_trailing_slash": wf(JOB + f"      - uses: actions/checkout/@{GOOD_SHA}\n"),
    "checkout_subpath": wf(JOB + f"      - uses: actions/checkout/sub@{GOOD_SHA}\n"),
    "checkout_mixed_case": wf(JOB + f"      - uses: Actions/Checkout@{GOOD_SHA}\n"),
    "escaped_pull_request_target": HEAD.replace("  push:", '  push:\n  "pull_request_t\\x61rget":')
    + JOB
    + STEP,
    "escaped_workflow_run": HEAD.replace("  push:", '  push:\n  "workflow_run":') + JOB + STEP,
    "pull_request_target_second_key_unreadable": HEAD.replace(
        "  push:", "  push:\n  pull_request_target: {}"
    )
    + JOB
    + STEP,
    "secrets_after_hash_in_block_scalar": wf(
        JOB
        + "      - run: |\n          cat <<EOF\n          a # ${{ secrets.TOKEN }}\n          EOF\n"
    ),
    "secrets_after_escaped_quote": wf(JOB + '      - run: "echo \\" # ${{ secrets.TOKEN }}"\n'),
    "secrets_line_continuation": wf(
        JOB + '      - run: "echo ${{ secr\\\n          ets.TOKEN }}"\n'
    ),
    "secrets_inherit_escaped": wf(
        'jobs:\n  tests:\n    "secr\\x65ts": inherit\n    runs-on: ubuntu-latest\n    steps:\n'
        + STEP
    ),
    "secrets_upper_case": wf(JOB + "      - run: echo ${{ SECRETS.TOKEN }}\n"),
    "secrets_tojson": wf(JOB + "      - run: echo ${{ toJSON(Secrets) }}\n"),
    "secrets_in_with_value": wf(
        JOB + f"      - uses: actions/checkout@{GOOD_SHA}\n        with:\n"
        "          persist-credentials: false\n          token: ${{ secrets.PAT }}\n"
    ),
    "secrets_in_env": wf(
        JOB.replace("    steps:", "    env:\n      T: ${{ secrets.T }}\n    steps:") + STEP
    ),
    "secrets_in_top_env": wf(JOB + STEP, head=HEAD + "env:\n  T: ${{ secrets.T }}\n"),
    "yaml11_on_capital": HEAD.replace("on:", "On:") + JOB + STEP,
    "yaml11_on_true": HEAD.replace("on:", "true:") + JOB + STEP,
    "yaml11_on_yes": HEAD.replace("on:", "yes:") + JOB + STEP,
    "alias": wf(JOB + "      - run: *x\n"),
    "anchor_on_step": wf(JOB + "      - &s\n        run: echo\n"),
    "tag": wf(JOB + "      - run: !!str hi\n"),
    "merge_key": wf(JOB + "      - <<: {run: x}\n"),
    "duplicate_permissions_key": HEAD + "permissions:\n  contents: write\n" + JOB + STEP,
    "duplicate_nested_key": wf(JOB + "      - run: a\n        run: b\n"),
    "second_document": wf(JOB + STEP + "---\nname: other\n"),
    "unknown_job_key_container": wf(
        JOB.replace("    steps:", "    container: evil/image\n    steps:") + STEP
    ),
    "unknown_job_key_uses_reusable": wf(
        "jobs:\n  call:\n    uses: org/repo/.github/workflows/w.yml@main\n"
    ),
    "unknown_top_key": wf(JOB + STEP, head=HEAD + "x-evil: 1\n"),
    "unknown_step_key": wf(JOB + "      - run: echo\n        evil: 1\n"),
    "runner_list": wf("jobs:\n  tests:\n    runs-on:\n      - self-hosted\n    steps:\n" + STEP),
    "permissions_read_all": wf(
        JOB + STEP, head=HEAD.replace("permissions:\n  contents: read\n", "permissions: read-all\n")
    ),
    "job_permissions_write_only_at_job": wf(
        JOB.replace("    steps:", "    permissions:\n      id-token: write\n    steps:") + STEP
    ),
    "multiline_plain_scalar": wf(JOB + "      - run: echo\n          continued\n"),
    "complex_key": wf(JOB + "      - ? run\n        : x\n"),
    "non_utf8_control_char": wf(JOB + STEP + "\x01\n"),
    "next_line_flow_on": HEAD.replace("on:\n  push:", "on: {push: {}, workflow_run: {}}")
    + JOB
    + STEP,
}


@pytest.mark.parametrize("name", sorted(REVIEWER_BYPASSES))
def test_reviewer_bypass_files_all_fail(name):
    assert lint_workflow(REVIEWER_BYPASSES[name]), f"{name} passed the linter"


def test_a_clean_workflow_in_the_accepted_shapes_passes():
    text = (
        "---\nname: ci\n'on':\n  pull_request:\n    branches:\n      - main\n  push:\n"
        "permissions:\n  contents: read\n  pull-requests: none\n"
        "jobs:\n  tests:\n    permissions:\n      contents: read\n    runs-on: ubuntu-24.04\n"
        "    steps:\n"
        f"    - uses: actions/checkout@{GOOD_SHA}  # pinned\n"
        "      with:\n        persist-credentials: false\n"
        "    - name: run\n      run: |\n        python -m pytest -q  # a comment in a script\n"
        "        echo 'no secrets here, only the word'\n"
    )
    assert lint_workflow(text) == []


def test_the_word_secrets_outside_an_expression_is_not_an_expression():
    text = BASE.format(sha=GOOD_SHA).replace(
        "- run: python -m pytest -q", "- name: no secrets used\n        run: pytest"
    )
    assert lint_workflow(text) == []


def test_a_job_without_permissions_inherits_the_validated_top_level():
    assert lint_workflow(BASE.format(sha=GOOD_SHA)) == []  # the job has no permissions key


def test_date_must_be_a_real_calendar_date():
    line = next(i.key for i in CHECKLIST_ITEMS)
    state = parse_checklist(f"[{line}] attested-by: A | date: 2026-99-99 | evidence: x")
    assert state[line] == "not attested"
