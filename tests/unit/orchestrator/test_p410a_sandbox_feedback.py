# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10a item 3 (P4-INTr M1): output of code-started sandbox runs that goes to a model as data
(the V2-V4 failure feedback to the fixer, the V4 lint before freeze to the reproducer) gets the
same untrusted redaction, entropy detector included, as a model tool result, plus the one
run-level entropy flag. The evidence blob keeps the stream the check read. All fake values are
generated at runtime. SCRIPTED: offline test output only (05 §1 rule 3)."""

from __future__ import annotations

import json
import secrets
import string

from orch_harness import (
    SUITE_PASS_OUTPUT,
    TEST_CONTENT,
    TEST_PATH,
    Script,
    finish_fix,
    finish_reproduced,
    fix_turns,
    make_harness,
    reproduce_turns,
)

from sentinel.domain.run import Outcome, RunState
from sentinel.domain.sandbox import SandboxAction
from sentinel.policy.entropy import is_entropy_hit
from sentinel.policy.redactor import Redactor


def _token() -> str:
    alnum = string.ascii_letters + string.digits
    while True:
        token = "".join(secrets.choice(alnum) for _ in range(32))
        if is_entropy_hit(token):
            return token


def _entropy_harness(tmp_path):  # type: ignore[no-untyped-def]
    h = make_harness(tmp_path)
    # As in production (`Redactor.from_settings(..., entropy=True)` for the gate).
    h.gate._redactor = Redactor([h.secret], entropy=True)  # noqa: SLF001
    return h


def _run_flags(h, run_id: str) -> list[dict]:  # type: ignore[no-untyped-def]
    return [e["data"]["flag"] for e in h.of_type(run_id, "flag.raised")
            if e["data"]["flag"]["category"] == "entropy_secret"
            and e["data"]["flag"]["location"]["kind"] == "run"]


def test_v3_output_reaches_the_fixer_masked_and_the_run_gets_one_flag(tmp_path):  # type: ignore[no-untyped-def]
    h = _entropy_harness(tmp_path)
    token = _token()
    h.sandbox.plays[SandboxAction.V3_SUITE] = [
        (1, f"FAILED tests/test_core.py::test_x\nE   assert fixture_value == '{token}'\n"),
        (1, f"FAILED tests/test_core.py::test_x\nE   again '{token}'\n"),
        (0, SUITE_PASS_OUTPUT),
    ]
    script = fix_turns(reproduce_turns(Script()))
    script.turn(("finish_state", finish_fix()))
    script.turn(("finish_state", finish_fix()))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FIXED
    results = [m["content"][-1]["content"] for r in h.tool_loop_requests()
               for m in r["messages"][-1:] if isinstance(m["content"], list)]
    feedback = [t for t in results if "Verification failed at V3" in t]
    assert feedback, "the fixer got the V3 failure back"
    assert all("FAILED tests/test_core.py::test_x" in t for t in feedback)
    assert all("[REDACTED:entropy]" in t for t in feedback)
    assert token not in json.dumps(h.tool_loop_requests()), "the token reached a model"
    assert len(_run_flags(h, run_id)) == 1  # one run-level flag, not one per attempt
    flag = _run_flags(h, run_id)[0]
    assert flag["location"]["ref"] == "POL-10"
    # P4-10ar M1: the flag is on the run too (table and saved record), not only in the trace.
    on_run = [f for f in h.table.flags(run_id) if f.category.value == "entropy_secret"
              and f.location.kind.value == "run"]
    assert [f.id for f in on_run] == [flag["id"]]
    record = h.writer.index.read_run(run_id)
    assert flag["id"] in {f.id for f in record.flags}


def test_the_v4_lint_before_freeze_reaches_the_reproducer_masked(tmp_path):  # type: ignore[no-untyped-def]
    h = _entropy_harness(tmp_path)
    token = _token()
    lint = (f"E501 Line too long (102 > 100)\n --> {TEST_PATH}:8:101\n  |\n"
            f"8 | # {token}\n  |\n\nFound 1 error.\n")
    h.sandbox.plays[SandboxAction.V4_LINT] = [(1, lint), (0, "All checks passed!\n")]
    script = Script()
    script.turn(("read_work_item", {"part": "excerpt"}))
    script.turn(("write_new_test", {"path": TEST_PATH, "content": TEST_CONTENT + "\n# x\n"}))
    script.turn(("finish_state", finish_reproduced()))  # rejected: the lint names the test
    script.turn(("write_new_test", {"path": TEST_PATH, "content": TEST_CONTENT}))
    script.turn(("finish_state", finish_reproduced()))
    run_id, outcome = h.run(fix_turns(script))
    assert outcome is Outcome.FIXED
    sent = json.dumps(h.tool_loop_requests())
    assert "Captured lint output (capped)" in sent
    assert token not in sent and "[REDACTED:entropy]" in sent
    assert len(_run_flags(h, run_id)) == 1


def test_redact_for_model_fails_closed_when_the_flag_cannot_be_written(tmp_path):  # type: ignore[no-untyped-def]
    h = _entropy_harness(tmp_path)
    handle = h.orch.create_run(h.work_item(), "judge", model_adapter=None)
    token = _token()
    result = h.gate.redact_for_model(handle.run_id, RunState.VERIFYING, f"x {token}", "v3_suite")
    assert result is not None
    masked, flags = result
    assert token not in masked
    assert [(f.category.value, f.location.kind.value) for f in flags] == [("entropy_secret", "run")]
    # A second hit: no second flag (once per run), and nothing to add.
    again = h.gate.redact_for_model(handle.run_id, RunState.VERIFYING, token, "v2")
    assert again is not None and again[1] == ()
    assert len(_run_flags(h, handle.run_id)) == 1
    # A gate whose flag write fails returns None: the orchestrator then ends the run ERROR.
    (tmp_path / "second").mkdir()
    h2 = _entropy_harness(tmp_path / "second")
    handle2 = h2.orch.create_run(h2.work_item(), "judge", model_adapter=None)
    h2.gate._write = lambda *a, **k: False  # noqa: SLF001
    assert h2.gate.redact_for_model(handle2.run_id, RunState.VERIFYING, token, "v3") is None
    # No entropy hit: nothing to flag, the text passes (exact values are still masked).
    assert h2.gate.redact_for_model(handle2.run_id, RunState.VERIFYING, "plain", "v3") == (
        "plain", ())
