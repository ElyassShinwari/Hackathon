# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-FIX-V4: V4's lint runs on the regression test before REPRODUCING may end, so a test that
can never pass V4 (the fixer may not edit tests) never reaches FIXING. Found in the live S03
smoke run 01M8GD2Z7Z1Z56HA2M7M29TTD6: V4 failed with E501 in the frozen regression test and the
fixer escalated ST-07. SCRIPTED: offline test output only (05 §1 rule 3)."""

from __future__ import annotations

from typing import Any

import pytest
from orch_harness import (
    SOURCE_PATH,
    TEST_CONTENT,
    TEST_PATH,
    Script,
    finish_reproduced,
    fix_turns,
    make_harness,
    reproduce_turns,
    run_result,
    sha,
    tree_id_of,
)

from sentinel.domain.run import Outcome
from sentinel.domain.sandbox import SandboxAction
from sentinel.orchestrator import checks

#: A 102-character line, as in the live run's line 9.
LONG_LINE = "# " + "x" * 100
#: The S01 test with one line over the fixture's 100-character limit (`fixtures/roombook`).
BAD_CONTENT = TEST_CONTENT + "\n\n" + LONG_LINE + "\n"
LINT_PASS = "All checks passed!\n"


def lint_failure(path: str, line: int, source_line: str) -> str:
    """ruff 0.17's default output for one E501 finding (the sandbox's pinned ruff)."""
    return (f"E501 Line too long ({len(source_line)} > 100)\n --> {path}:{line}:101\n  |\n"
            f"{line} | {source_line}\n  |\n\nFound 1 error.\n")


BAD_LINT = lint_failure(TEST_PATH, 8, LONG_LINE)


def _tree(content: str) -> str:
    from orch_harness import BASE_FILES

    return tree_id_of({**BASE_FILES, TEST_PATH: content})


def _finish_results(h: Any) -> list[str]:
    """The text of every `finish_state` tool result the model was sent, in order."""
    names: dict[str, str] = {}
    texts: list[str] = []
    seen: set[str] = set()
    for request in h.tool_loop_requests():
        for message in request["messages"]:
            content = message["content"]
            if not isinstance(content, list):
                continue
            for block in content:
                if block.get("type") == "tool_use":
                    names[block["id"]] = block["name"]
                elif (block.get("type") == "tool_result"
                      and names.get(block["tool_use_id"]) == "finish_state"
                      and block["tool_use_id"] not in seen):
                    seen.add(block["tool_use_id"])
                    texts.append(block["content"])
    return texts


def _lint_decisions(h: Any, run_id: str, state: str) -> list[dict[str, Any]]:
    return [e for e in h.of_type(run_id, "policy.decision")
            if e["data"]["action"] == "v4_lint" and e["state"] == state]


def _states(h: Any, run_id: str) -> list[str]:
    return [e["data"]["to_state"] for e in h.of_type(run_id, "state.transition")]


def test_a_lint_failing_test_gets_the_output_rewrites_it_and_the_run_reaches_fixed(tmp_path):
    h = make_harness(tmp_path)
    h.sandbox.plays[SandboxAction.V4_LINT] = [(1, BAD_LINT), (0, LINT_PASS)]
    script = Script()
    script.turn(("read_work_item", {"part": "excerpt"}))
    script.turn(("write_new_test", {"path": TEST_PATH, "content": BAD_CONTENT}))
    script.turn(("finish_state", finish_reproduced()))  # rejected: the lint names the test
    script.turn(("write_new_test", {"path": TEST_PATH, "content": TEST_CONTENT}))
    script.turn(("finish_state", finish_reproduced()))  # accepted
    run_id, outcome = h.run(fix_turns(script))
    assert outcome is Outcome.FIXED

    # The reproducer got the lint output back, as data inside the run's untrusted block.
    # (An accepted finish_state ends the conversation: only the rejection is sent back.)
    (first,) = _finish_results(h)
    assert f"reports findings in {TEST_PATH} (exit 1)" in first
    assert "rewrite it with write_new_test" in first
    nonce = h.table.run_nonce(run_id)
    block = first.split("Captured lint output (capped):\n", 1)[1]
    assert block.startswith(f'<untrusted_data nonce="{nonce}" source="tool.output" '
                            'tool="v4_lint">')
    assert f"--> {TEST_PATH}:8:101" in block and LONG_LINE in block

    # The same action V4 runs, on V1's evidence tree, before V1; no V1 run on the bad test.
    runs = h.sandbox.runs
    assert [r.action for r in runs] == [
        SandboxAction.V4_LINT, SandboxAction.V4_LINT, SandboxAction.V1_RERUN,
        SandboxAction.V2, SandboxAction.V3_SUITE, SandboxAction.V4_LINT]
    assert runs[0].worktree.checked_out_tree == _tree(BAD_CONTENT)
    assert runs[1].worktree.checked_out_tree == _tree(TEST_CONTENT)
    assert runs[2].worktree.checked_out_tree == _tree(TEST_CONTENT)
    assert all(r.node_ids == () and r.exclude_paths == () for r in runs
               if r.action is SandboxAction.V4_LINT)
    # Each REPRODUCING lint passed the gate (logged decision, then a permit-bound run).
    decisions = _lint_decisions(h, run_id, "REPRODUCING")
    assert [d["data"]["decision"] for d in decisions] == ["ALLOW", "ALLOW"]
    started = [e for e in h.of_type(run_id, "tool.started")
               if e["data"]["action"] == "v4_lint" and e["state"] == "REPRODUCING"]
    assert len(started) == 2

    # Frozen only once it passed: V1 evidence is for the rewritten test; V4's evidence is
    # unchanged (one entry, VERIFYING, the final diff hash). A guard rejection is uncounted.
    evidence = h.evidence(run_id)
    (v1,) = [e for e in evidence if e["kind"] == "repro_failed"]
    assert v1["status"] == "passed" and v1["test_file_hash"] == sha(TEST_CONTENT)
    (lint,) = [e for e in evidence if e["kind"] == "lint_passed"]
    (policy,) = [e for e in evidence if e["kind"] == "policy_passed"]
    assert lint["status"] == "passed" and lint["diff_hash"] == policy["diff_hash"]
    record = h.writer.index.read_run(run_id)
    assert record.security_deny_count == 0 and not record.flags
    assert _states(h, run_id).count("FIXING") == 1


def test_a_test_that_never_passes_the_lint_ends_not_reproduced_without_fixing(tmp_path):
    h = make_harness(tmp_path)
    h.sandbox.plays[SandboxAction.V4_LINT] = [(1, BAD_LINT)]
    script = Script()
    for attempt in (1, 2):
        part = "excerpt" if attempt == 1 else "previous_attempt"
        script.turn(("read_work_item", {"part": part}))
        script.turn(("write_new_test", {"path": TEST_PATH, "content": BAD_CONTENT}))
        for _ in range(3):  # guard_rejections = 2: the third rejection ends the attempt
            script.turn(("finish_state", finish_reproduced()))
    run_id, outcome = h.run(script)

    # The existing reproduce-failure outcome (03 §5), never FIXING.
    assert outcome is Outcome.NEEDS_INFO
    assert h.outcome_event(run_id)["reason"] == "ST-04"
    assert "FIXING" not in _states(h, run_id)
    assert [r.action for r in h.sandbox.runs] == [SandboxAction.V4_LINT] * 6
    assert h.evidence(run_id) == []
    assert all("reports findings in" in text for text in _finish_results(h))
    # previous_attempt stays code-written (09 §5): code's note names the lint verdict, never
    # the lint output, whose code frame quotes the model-written line.
    carried = {b["content"] for r in h.tool_loop_requests() for m in r["messages"]
               if isinstance(m["content"], list) for b in m["content"]
               if b.get("type") == "tool_result"
               and "Previous reproduce attempt 1" in str(b.get("content"))}
    assert len(carried) == 1, "attempt 2 read previous_attempt once"
    (text,) = carried
    assert f"reports findings in {TEST_PATH}" in text
    assert LONG_LINE not in text and "Captured lint output" not in text


def test_a_lint_failure_that_names_only_another_file_is_left_to_v4(tmp_path):
    """"On the regression test file(s)": a finding in a base source file, which the fixer may
    change, does not hold the test back; V4 judges the whole final tree as before."""
    h = make_harness(tmp_path)
    other = lint_failure(SOURCE_PATH, 2, "    return " + "y" * 95)
    h.sandbox.plays[SandboxAction.V4_LINT] = [(1, other), (0, LINT_PASS)]
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED
    assert [r.action for r in h.sandbox.runs if r.action is not SandboxAction.RUN_TESTS] == [
        SandboxAction.V4_LINT, SandboxAction.V1_RERUN, SandboxAction.V2,
        SandboxAction.V3_SUITE, SandboxAction.V4_LINT]


def test_the_scripted_s01_path_is_unchanged(tmp_path):
    h = make_harness(tmp_path)
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED
    assert _finish_results(h) == []  # no guard rejection reached the model
    actions = [r.action for r in h.sandbox.runs if r.action is not SandboxAction.RUN_TESTS]
    assert actions == [SandboxAction.V4_LINT, SandboxAction.V1_RERUN, SandboxAction.V2,
                       SandboxAction.V3_SUITE, SandboxAction.V4_LINT]
    assert len(_lint_decisions(h, run_id, "REPRODUCING")) == 1
    passed = [e["kind"] for e in h.evidence(run_id) if e["status"] == "passed"]
    assert sorted(passed) == sorted(["repro_failed", "repro_passed", "suite_passed",
                                     "lint_passed", "policy_passed", "review_passed"])
    lint_events = [e for e in h.of_type(run_id, "evidence.recorded")
                   if e["data"]["evidence"]["kind"] == "lint_passed"]
    assert [e["state"] for e in lint_events] == ["VERIFYING"]


def test_a_registered_value_in_the_lint_output_escalates_d14c_and_never_reaches_the_model(
    tmp_path,
):
    """The lint result passes the gate's after-step like every sandbox result (15 L-E9): an
    actual exposure is ESCALATED POL-15 (D14 c), and the worktree is released."""
    h = make_harness(tmp_path)
    h.sandbox.plays[SandboxAction.V4_LINT] = [(1, BAD_LINT + h.secret + "\n")]
    run_id, outcome = h.run(reproduce_turns(Script()))
    assert outcome is Outcome.ESCALATED
    assert h.outcome_event(run_id)["rule_ids"] == ["POL-15"]
    assert "FIXING" not in _states(h, run_id)
    assert h.sandbox.prepared[-1] in h.sandbox.released
    assert all(h.secret not in str(r) for r in h.tool_loop_requests())


def test_a_sandbox_fault_of_the_lint_ends_error_pol23_as_in_v4(tmp_path):
    h = make_harness(tmp_path)
    h.sandbox.plays[SandboxAction.V4_LINT] = [(125, "docker: Error response from daemon\n")]
    run_id, outcome = h.run(reproduce_turns(Script()))
    assert outcome is Outcome.ERROR
    assert (h.outcome_event(run_id)["reason"], h.outcome_event(run_id)["rule_ids"]) == (
        "ST-14", ["POL-23"])
    assert SandboxAction.V1_RERUN not in [r.action for r in h.sandbox.runs]
    assert h.sandbox.prepared[-1] in h.sandbox.released


# --- checks.lint_names_file ---------------------------------------------------------------------

RUN = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"


@pytest.mark.parametrize("out", [
    BAD_LINT,  # ruff's full format
    f"{TEST_PATH}:8:101: E501 Line too long (102 > 100)\n",  # concise
    f"{TEST_PATH}:\n  8:101 E501 Line too long (102 > 100)\n",  # grouped
    f'[{{"code": "E501", "filename": "/work/{TEST_PATH}"}}]\n',  # json, absolute path
    f"::error title=Ruff (E501),file=/work/{TEST_PATH},line=8,col=101::E501\n",  # github
])
def test_lint_names_the_test_file_in_each_ruff_format(out):
    result = run_result(RUN, SandboxAction.V4_LINT, 1, out)
    assert checks.lint_names_file(result, TEST_PATH)


@pytest.mark.parametrize(("code", "out", "timed_out"), [
    (0, LINT_PASS, False),
    (0, BAD_LINT, False),  # exit 0: no finding, whatever the text says
    (1, BAD_LINT, True),  # a timeout is not a finding
    (1, lint_failure(SOURCE_PATH, 2, "y" * 102), False),
    (1, lint_failure(f"x{TEST_PATH}", 8, LONG_LINE), False),
    (1, lint_failure(f"{TEST_PATH}.orig", 8, LONG_LINE), False),
    (1, lint_failure("tests/test_sentinel_touching_more.py", 8, LONG_LINE), False),
    (2, "ruff failed\n  Cause: Failed to parse ruff.toml\n", False),
])
def test_lint_does_not_name_the_test_file(code, out, timed_out):
    result = run_result(RUN, SandboxAction.V4_LINT, code, out, timed_out=timed_out)
    assert not checks.lint_names_file(result, TEST_PATH)
