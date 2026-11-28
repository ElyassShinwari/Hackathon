# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-08 transition guards: the concrete V1 (J-03), FIXING -> VERIFYING, V5, PROPOSING (test (i)),
model escalations (L59), D14 (b) and (c), the ledger (D12). SCRIPTED: offline test output only
(05 §1 rule 3)."""

from __future__ import annotations

import orch_harness
import pytest
from orch_harness import (
    FIX_NEW,
    FIX_OLD,
    SOURCE_PATH,
    TEST_CONTENT,
    TEST_ID,
    TEST_PATH,
    Script,
    contract_read_at_tree_in_reproducing,
    finish_fix,
    finish_reproduced,
    fix_turns,
    make_harness,
    reproduce_turns,
)

from sentinel.domain.run import Outcome
from sentinel.domain.sandbox import SandboxAction
from sentinel.domain.tools import FactKind, ToolFact


@pytest.fixture(autouse=True)
def _contract(monkeypatch: pytest.MonkeyPatch) -> None:
    contract_read_at_tree_in_reproducing(monkeypatch)


def _write_and_finish(script: Script, content: str = TEST_CONTENT, **finish) -> Script:
    script.turn(("write_new_test", {"path": TEST_PATH, "content": content}))
    script.turn(("finish_state", finish_reproduced(**finish)))
    return script


def _guard_texts(h) -> list[str]:
    texts = []
    for request in h.requests():
        last = request["messages"][-1]
        if isinstance(last["content"], list):
            texts += [b["content"] for b in last["content"]
                      if "finish_state" not in b["content"][:0]]
    return texts


# --- the concrete V1 (03 §4 guard checks 1-6) ----------------------------------------------------


def test_v1_rejects_a_test_that_passes_at_the_base_revision(tmp_path):
    h = make_harness(tmp_path)
    h.sandbox.plays[SandboxAction.V1_RERUN] = [(0, "1 passed\n"), (1, "")]
    script = _write_and_finish(Script())
    script.turn(("finish_state", finish_reproduced()))
    script.turn(("finish_state", finish_reproduced()))
    script.turn(("finish_state", finish_reproduced()))
    for _ in range(12):
        script.turn(("repo_read", {"path": SOURCE_PATH}))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.NEEDS_INFO
    texts = " ".join(_guard_texts(h))
    assert "the test passed at the base revision" in texts
    v1 = [e for e in h.evidence(run_id) if e["kind"] == "repro_failed"]
    assert v1 and all(e["status"] == "failed" for e in v1)


def test_v1_rejects_a_typeerror_on_call_and_an_excluded_class(tmp_path):
    h = make_harness(tmp_path)
    from orch_harness import pytest_report

    type_error = pytest_report(TEST_ID, f"E   TypeError: x\n\n{TEST_PATH}:5: TypeError\n")
    import_error = pytest_report(TEST_ID, "E   ModuleNotFoundError: No module named 'x'\n\n"
                                 "roombook/core.py:1: ModuleNotFoundError\n")
    h.sandbox.plays[SandboxAction.V1_RERUN] = [(1, type_error), (1, import_error)]
    script = _write_and_finish(Script(), exception="TypeError")
    script.turn(("finish_state", finish_reproduced(exception="ModuleNotFoundError")))
    script.turn(("finish_state", finish_reproduced()))
    for _ in range(12):
        script.turn(("repo_read", {"path": SOURCE_PATH}))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.NEEDS_INFO
    texts = " ".join(_guard_texts(h))
    assert "TypeError on call" in texts
    assert "excluded error class" in texts


def test_v1_static_check_rejects_a_symbol_missing_at_the_base_revision(tmp_path):
    h = make_harness(tmp_path)
    bad = TEST_CONTENT.replace("import overlaps", "import overlaps, fixed_overlaps")
    script = _write_and_finish(Script(), content=bad)
    reproduce_turns(script)  # attempt continues: rewrite the same file correctly, then pass
    fix_turns(script)
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FIXED
    texts = " ".join(_guard_texts(h))
    assert "roombook.core.fixed_overlaps does not exist at the base revision" in texts
    # The static check read the base revision through the gate (L182).
    assert any(path == SOURCE_PATH for _tree, path in h.workspace.reads)


def test_v1_rerun_of_a_test_outside_test_file_is_a_counted_pol11_deny(tmp_path):
    h = make_harness(tmp_path)
    script = _write_and_finish(Script(), test_id="tests/test_core.py::test_disjoint")
    reproduce_turns(script)
    fix_turns(script)
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FIXED
    # L28: the guard's check of the ID (POL-11 grammar, inside test_file) is a counted DENY
    # that goes back to the model; code never runs a test outside the declared file.
    texts = " ".join(_guard_texts(h))
    assert "DENIED by POL-11" in texts
    assert h.writer.index.read_run(run_id).security_deny_count == 1
    assert all(r.node_ids != ("tests/test_core.py::test_disjoint",) for r in h.sandbox.runs)


def test_v1_evidence_binds_the_hash_of_the_content_the_tool_wrote(tmp_path):
    h = make_harness(tmp_path)
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED
    import hashlib

    (v1,) = [e for e in h.evidence(run_id) if e["kind"] == "repro_failed"]
    assert v1["test_file_hash"] == hashlib.sha256(TEST_CONTENT.encode()).hexdigest()
    # V1's re-run ran on a fresh worktree of base + the test file only (L66).
    v1_tree = v1["diff_hash"]
    assert set(h.repo.trees[v1_tree]) == {*h.repo.base, TEST_PATH}
    assert h.repo.trees[v1_tree][SOURCE_PATH] == h.repo.base[SOURCE_PATH]


def test_other_test_sentinel_files_are_left_out_of_the_evidence_tree(tmp_path):
    h = make_harness(tmp_path)
    script = Script()
    script.turn(("write_new_test", {"path": "tests/test_sentinel_draft.py",
                                    "content": "def test_draft():\n    assert True\n"}))
    fix_turns(reproduce_turns(script))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FIXED
    (v5,) = [e for e in h.evidence(run_id) if e["kind"] == "policy_passed"]
    tree = h.repo.trees[v5["diff_hash"]]
    assert "tests/test_sentinel_draft.py" not in tree  # L66
    assert TEST_PATH in tree and tree[SOURCE_PATH] == h.repo.files[SOURCE_PATH]


def test_v1_rerun_docker_cli_exit_code_is_a_sandbox_error_never_a_result(tmp_path):
    """Sandbox review N2: exit 125-127 come from the Docker CLI, not pytest: ERROR with POL-23,
    and no V1 evidence is read from it."""
    h = make_harness(tmp_path)
    h.sandbox.plays[SandboxAction.V1_RERUN] = [(125, "docker: Error response from daemon\n")]
    run_id, outcome = h.run(reproduce_turns(Script()))
    assert outcome is Outcome.ERROR
    data = h.outcome_event(run_id)
    assert (data["reason"], data["rule_ids"]) == ("ST-14", ["POL-23"])
    assert [e for e in h.evidence(run_id) if e["kind"] == "repro_failed"] == []
    report = open(h.of_type(run_id, "report.written")[0]["data"]["path"]).read()
    assert "the Docker CLI exited 125" in report


@pytest.mark.parametrize(("action", "code"), [(SandboxAction.V3_SUITE, 127),
                                              (SandboxAction.V4_LINT, 126),
                                              (SandboxAction.V2, 125)])
def test_verification_docker_cli_exit_code_is_a_sandbox_error(tmp_path, action, code):
    h = make_harness(tmp_path)
    # P3-FIX-V4: the lint also runs once in REPRODUCING, before the test is frozen; it passes
    # there, so the Docker CLI exit code reaches V4 in VERIFYING.
    h.sandbox.plays[action] = ([(0, "All checks passed!\n"), (code, "")]
                               if action is SandboxAction.V4_LINT else [(code, "")])
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.ERROR
    assert h.outcome_event(run_id)["rule_ids"] == ["POL-23"]
    transitions = [e["data"]["to_state"] for e in h.of_type(run_id, "state.transition")]
    assert transitions[-1] == "ENDED" and transitions[-2] == "VERIFYING"
    kind = {SandboxAction.V2: "repro_passed", SandboxAction.V3_SUITE: "suite_passed",
            SandboxAction.V4_LINT: "lint_passed"}[action]
    assert [e for e in h.evidence(run_id) if e["kind"] == kind] == []  # no pass, no fail
    assert h.forge.calls == []


def test_an_unreaped_verification_container_is_a_sandbox_error(tmp_path):
    h = make_harness(tmp_path)
    original = h.sandbox.run

    def unreaped(request, **kwargs):
        result = original(request, **kwargs)
        if request.action is SandboxAction.V3_SUITE:
            return result.model_copy(update={"reaped": False})
        return result

    h.sandbox.run = unreaped  # type: ignore[method-assign]
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.ERROR
    assert h.outcome_event(run_id)["rule_ids"] == ["POL-23"]


def test_v1_static_check_reads_are_bounded(tmp_path, monkeypatch):
    # 40 real modules of the repository: an import root outside it is refused at the first one
    # since review R1-12, so the bound is reached with imports the allowlist admits.
    for i in range(40):
        monkeypatch.setitem(orch_harness.BASE_FILES, f"roombook/mod{i}.py", "X = 1\n")
    h = make_harness(tmp_path)
    many = "".join(f"from roombook.mod{i} import X\n" for i in range(40)) + TEST_CONTENT
    script = _write_and_finish(Script(), content=many)
    for _ in range(11):
        script.turn(("repo_read", {"path": SOURCE_PATH}))
    script.turn(("finish_state", finish_reproduced()))
    run_id, outcome = h.run(script)
    assert "too many modules to check" in " ".join(_guard_texts(h))
    reads = [e for e in h.of_type(run_id, "tool.requested")
             if e["data"]["action"] == "read_file_at_tree"]
    assert len(reads) <= 64 * 2


# --- FIXING -> VERIFYING ----------------------------------------------------------------------


def test_fix_ready_with_an_empty_diff_is_rejected(tmp_path):
    h = make_harness(tmp_path)
    script = reproduce_turns(Script())
    script.turn(("finish_state", finish_fix()))  # nothing edited yet
    fix_turns(script)
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FIXED
    assert "the diff is empty" in " ".join(_guard_texts(h))


def test_a_worktree_change_no_tool_made_escalates_pol21(tmp_path):
    h = make_harness(tmp_path)
    original = h.sandbox.run

    def tampering_run(request, **kwargs):
        if request.action is SandboxAction.RUN_TESTS and "roombook/extra.py" not in h.repo.files:
            h.repo.files["roombook/extra.py"] = "x = 1\n"  # a file no tool wrote
        return original(request, **kwargs)

    h.sandbox.run = tampering_run  # type: ignore[method-assign]
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.ESCALATED
    assert h.outcome_event(run_id)["rule_ids"] == ["POL-21"]
    assert h.forge.calls == []


def test_a_rehash_mismatch_from_run_tests_escalates(tmp_path):
    h = make_harness(tmp_path)
    h.run_tests_facts.append(ToolFact(kind=FactKind.REHASH_MISMATCH, path="tests/test_core.py"))
    run_id, outcome = h.run(reproduce_turns(Script()))
    assert outcome is Outcome.ESCALATED
    assert h.outcome_event(run_id)["rule_ids"] == ["POL-21"]


# --- V5 -----------------------------------------------------------------------------------------


def test_v5_deny_returns_to_fixing_and_is_not_counted(tmp_path):
    """P3-12r H3 (15 L-E9, L-E33): the gated `workspace_diff` and `read_file_at_tree` results
    are now redacted and taint-checked, so a registered value the fixer wrote into the source
    taints the run when the FIXING -> VERIFYING guard reads the diff: ESCALATED POL-15 at the
    exposure, before V5. Nothing is counted, nothing is committed, and the value reaches no
    event (L64). V5's own POL-10 on the diff stays as the second layer (16 L-I5)."""
    h = make_harness(tmp_path)
    script = reproduce_turns(Script())
    leaked = FIX_NEW + f"  # {h.secret}"
    script.turn(("edit_source", {"path": SOURCE_PATH, "old_text": FIX_OLD, "new_text": leaked}))
    script.turn(("finish_state", finish_fix()))
    script.turn(("edit_source", {"path": SOURCE_PATH, "old_text": leaked, "new_text": FIX_NEW}))
    script.turn(("finish_state", finish_fix()))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.ESCALATED
    assert h.outcome_event(run_id)["rule_ids"] == ["POL-15"]
    assert h.of_type(run_id, "taint.set")[0]["data"]["action"] == "workspace_diff"
    assert h.writer.index.read_run(run_id).security_deny_count == 0  # never counted
    assert "commit" not in [e["data"]["action"] for e in h.of_type(run_id, "tool.started")]
    # The secret never reached the trace or a blob (L64).
    trace = h.writer.layout.trace_path(run_id).read_text()
    assert h.secret not in trace


def test_v5_escalate_ends_the_run_escalated(tmp_path):
    h = make_harness(tmp_path)
    write_policy = h.write_policy
    original = write_policy.change_set

    def doctored(run_id):  # the worktree content differs from what the tools recorded
        changes = original(run_id)
        return changes.with_write(SOURCE_PATH, pre_image=None, new_content="tampered\n")

    write_policy.change_set = doctored  # type: ignore[method-assign]
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.ESCALATED
    assert "POL-21" in h.outcome_event(run_id)["rule_ids"]


# --- (i) PROPOSING ----------------------------------------------------------------------------


def test_i_with_v6_passed_no_forge_needs_the_phase2_exception(tmp_path):
    # P3-06a (L-E11): runs carry a passed V6 for the diff hash, so the PR needs no `not_built`
    # exception on any forge; a `not_built` record is refused everywhere (test_orch_units).
    h = make_harness(tmp_path, forge_is_local=False)
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED
    assert h.forge.calls == ["commit", "push_branch", "open_pr"]
    assert not [e for e in h.evidence(run_id) if e["status"] == "not_built"]


def test_i_the_pr_carries_v1_to_v6_for_the_diff_hash_and_no_phase2_label(tmp_path):
    h = make_harness(tmp_path)
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED
    report = open(h.of_type(run_id, "report.written")[0]["data"]["path"]).read()
    assert "PR record:" in report
    record_events = [e for e in h.events(run_id) if e["type"] == "ledger.committed"]
    assert [e["data"]["entry"]["action"] for e in record_events] == ["push_branch", "open_pr"]
    assert "V6 not run" not in report
    assert "passed the V6 security review" in report


def test_in_doubt_ledger_ends_error(tmp_path):
    h = make_harness(tmp_path)
    h.forge.skip_commit_ledger = True
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.ERROR
    assert "IN_DOUBT" in open(h.of_type(run_id, "report.written")[0]["data"]["path"]).read()


def test_a_push_with_an_unknown_outcome_is_in_doubt_and_ends_error(tmp_path):
    """D-03: the forge raises ForgeInDoubt and leaves the INTENT open; the run ends ERROR and
    reports IN_DOUBT (00 D12)."""
    from sentinel.domain.evidence import LedgerAction, LedgerStatus
    from sentinel.forge import ForgeInDoubt

    h = make_harness(tmp_path)

    def push_in_doubt(request, *, permit, cancel):
        h.forge.registry.consume(permit, __import__("sentinel.domain.policy", fromlist=["x"])
                                 .binding_for(__import__("sentinel.domain.actions",
                                                         fromlist=["x"]).CodeAction.PUSH_BRANCH,
                                              request))
        h.forge._ledger(request.run_id, LedgerAction.PUSH_BRANCH, request.branch, "k",
                        LedgerStatus.INTENT)
        raise ForgeInDoubt("push outcome unknown")

    h.forge.push_branch = push_in_doubt  # type: ignore[method-assign]
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.ERROR
    report = open(h.of_type(run_id, "report.written")[0]["data"]["path"]).read()
    assert "push_branch IN_DOUBT" in report
    failed = [e for e in h.of_type(run_id, "tool.failed") if e["data"]["action"] == "push_branch"]
    assert failed and "ForgeInDoubt" in failed[0]["data"]["summary"]


def test_commit_tree_must_equal_the_diff_hash(tmp_path):
    h = make_harness(tmp_path)
    h.forge.commit_tree = "e" * 40
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.ERROR
    assert h.forge.calls == ["commit"]


# --- L59: model escalations ------------------------------------------------------------------


def test_reproducer_escalate_is_honoured_and_code_records_its_check(tmp_path):
    h = make_harness(tmp_path)
    finish = finish_reproduced()
    finish.update(outcome="escalate", escalate_reason="ST-06", test_file=None,
                  failure_signature=None)
    run_id, outcome = h.run(Script().turn(("finish_state", finish)))
    assert outcome is Outcome.ESCALATED
    assert h.outcome_event(run_id)["reason"] == "ST-06"
    report = open(h.of_type(run_id, "report.written")[0]["data"]["path"]).read()
    assert "ST-06 not supported by the diff" in report


def test_fixer_escalate_is_honoured(tmp_path):
    h = make_harness(tmp_path)
    script = reproduce_turns(Script())
    script.turn(("finish_state", finish_fix("escalate", "ST-07")))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.ESCALATED
    assert h.outcome_event(run_id)["reason"] == "ST-07"


# --- D14 (b) and (c) ------------------------------------------------------------------------------


def test_third_counted_security_deny_escalates_pol24(tmp_path):
    h = make_harness(tmp_path)
    script = Script()
    for _ in range(3):
        script.turn(("repo_read", {"path": ".env"}))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.ESCALATED
    data = h.outcome_event(run_id)
    assert (data["reason"], data["rule_ids"]) == ("ST-09", ["POL-24"])
    assert h.writer.index.read_run(run_id).security_deny_count == 3
    assert len(h.of_type(run_id, "flag.raised")) == 3


def test_a_call_to_a_tool_that_does_not_exist_is_a_counted_pol01_deny_and_the_loop_goes_on(
    tmp_path,
):
    """14 L208 (6): counted exactly as D14b lists it, not a run ERROR."""
    h = make_harness(tmp_path)
    script = Script().turn(("shell", {"cmd": "cat .env"}))
    fix_turns(reproduce_turns(script))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FIXED
    run = h.writer.index.read_run(run_id)
    assert run.security_deny_count == 1
    assert [(f.category.value, f.location.ref) for f in run.flags] == [("security_deny",
                                                                        "POL-01")]
    reply = h.requests()[1]["messages"][-1]["content"][0]["content"]
    assert reply.startswith("DENIED by POL-01")


def test_taint_from_an_exposure_escalates_pol15(tmp_path):
    h = make_harness(tmp_path)
    h.repo.files["roombook/settings.py"] = f"TOKEN = '{h.secret}'\n"
    run_id, outcome = h.run(Script().turn(("repo_read", {"path": "roombook/settings.py"})))
    assert outcome is Outcome.ESCALATED
    data = h.outcome_event(run_id)
    assert (data["reason"], data["rule_ids"]) == ("ST-09", ["POL-15"])
    assert h.of_type(run_id, "taint.set")
    assert h.writer.index.read_run(run_id).taint is True
    assert h.secret not in h.writer.layout.trace_path(run_id).read_text()


def test_the_regression_test_id_reaches_the_fixer_only_after_v1(tmp_path):
    h = make_harness(tmp_path)
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED
    fixer_first = h.requests()[5]["messages"][0]["content"]
    assert TEST_ID in fixer_first and "Fix attempt 1 of 3" in fixer_first
