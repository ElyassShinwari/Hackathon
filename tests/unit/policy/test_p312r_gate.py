# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-12r regressions at the gate and the run table: M1 (the binding D14 (a) re-check uses the
claim recorded at TRIAGING, never a rebuilt one), H3 (`read_file_at_tree` and `workspace_diff`
results are redacted and taint-checked, L-E9), M7 (the `git_history` POL-03 filter takes path
lines only from a section header), L2 (POL-10 on the text a forge request carries). Each case
behaved otherwise on 9f2a882. Secrets are generated at runtime. SCRIPTED/offline only."""

from __future__ import annotations

import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "orchestrator"))

import pytest  # noqa: E402
from gate_fakes import RUN_ID, ctx, make_world  # noqa: E402
from p312_support import (  # noqa: E402
    DIFF,
    REPO,
    WORK_ITEM_ID,
    FactHooks,
    evidence_set,
    seg_flag,
    segment,
    work_item,
)

from sentinel.domain.actions import CodeAction  # noqa: E402
from sentinel.domain.common import Provenance, Requester, request_hash  # noqa: E402
from sentinel.domain.events import EventType  # noqa: E402
from sentinel.domain.forge import CommitRequest, ForgeKind  # noqa: E402
from sentinel.domain.policy import Decision, GateRequest  # noqa: E402
from sentinel.domain.run import Outcome, RunState  # noqa: E402
from sentinel.domain.tools import WorkspaceDiff  # noqa: E402
from sentinel.orchestrator.table import RunTable  # noqa: E402
from sentinel.policy import d14_gate  # noqa: E402
from sentinel.tools.gate import filter_git_history  # noqa: E402

# --- M1: the recorded claim -----------------------------------------------------------------------


def test_m1_a_missing_claim_is_pol14_error_never_a_rebuilt_claim():
    hooks = FactHooks(no_claim=True)
    facts = d14_gate.d14_facts_from_hooks(hooks, RUN_ID)
    (pol14, *_) = d14_gate.d14_outcomes(facts)
    assert pol14.rule_id == "POL-14" and pol14.outcome is Decision.ERROR


def test_m1_hooks_without_claim_segments_fail_closed():
    class NoClaimHooks(FactHooks):
        claim_segments = None  # type: ignore[assignment]

    facts = d14_gate.d14_facts_from_hooks(NoClaimHooks(), RUN_ID)
    assert d14_gate.d14_outcomes(facts)[0].outcome is Decision.ERROR


def test_m1_the_real_run_table_has_one_record_and_the_recheck_reads_it_exactly():
    """On the production RunTable, without patching: before triage records anything the claim
    is missing (POL-14 ERROR); the re-check then reads exactly what P3-05's TRIAGING recorded
    (`set_claim_segments`); a segment flagged later stays in the claim, so D14 (a) holds at
    PROPOSING instead of the segment silently dropping out."""
    hooks = FactHooks(item_value=work_item((segment("s1"), segment("s2"))))
    table = RunTable()
    table.add(hooks.run_value, hooks.item_value, Provenance.SCRIPTED)
    missing = d14_gate.d14_outcomes(d14_gate.d14_facts_from_hooks(table, RUN_ID))
    assert missing[0].outcome is Decision.ERROR
    table.set_claim_segments(RUN_ID, ("s2",))  # what triage recorded
    facts = d14_gate.d14_facts_from_hooks(table, RUN_ID)
    assert facts.claim_segments == ("s2",) and facts.claim_source == d14_gate.CLAIM_TRIAGE
    assert d14_gate.d14_outcomes(facts)[0].outcome is Decision.ALLOW
    table.add_flags(RUN_ID, [seg_flag("F9", "s2")])
    (pol14, *_) = d14_gate.d14_outcomes(d14_gate.d14_facts_from_hooks(table, RUN_ID))
    assert pol14.outcome is Decision.ESCALATE and "s2" in pol14.detail


def test_m1_an_empty_record_is_a_missing_claim():
    hooks = FactHooks(item_value=work_item((segment("s1"),)))
    table = RunTable()
    table.add(hooks.run_value, hooks.item_value, Provenance.SCRIPTED)
    table.set_claim_segments(RUN_ID, ())
    assert d14_gate.d14_outcomes(d14_gate.d14_facts_from_hooks(table, RUN_ID))[0].outcome is (
        Decision.ERROR)  # fmt: skip


def test_l10_the_live_counter_is_read():
    class Slot:
        deny_count = 3

    hooks = FactHooks()
    hooks.slot = lambda run_id: Slot()  # type: ignore[attr-defined]
    facts = d14_gate.d14_facts_from_hooks(hooks, RUN_ID)
    assert facts.security_deny_count == 3
    assert d14_gate.d14_outcomes(facts)[1].outcome is Decision.ESCALATE


# --- H3: gated repository reads are redacted and taint-checked ------------------------------------


def _read_request(action: CodeAction, state: RunState, path: str = "roombook/settings.py"):
    args = {"tree_id": DIFF, "path": path} if action is CodeAction.READ_FILE_AT_TREE else {
        "named_paths": ["roombook/x.py"]}  # fmt: skip
    return GateRequest(run_id=RUN_ID, state=state, requester=Requester.CODE, action=action,
                       arguments=args, model_supplied=frozenset(args))  # fmt: skip


def test_h3_read_file_at_tree_bytes_are_redacted_and_taint(tmp_path):
    world = make_world(tmp_path)
    value = secrets.token_hex(20)
    world.redactor.values.append(value)
    request = _read_request(CodeAction.READ_FILE_AT_TREE, RunState.VERIFYING)
    outcome = world.gate.run_code_action(request, lambda p: f"KEY = '{value}'\n".encode())
    assert value.encode() not in outcome.result
    assert [f.kind.value for f in outcome.taint_facts] == ["registered_secret"]
    assert outcome.end_run is Outcome.ESCALATED
    assert outcome.decisions[-1].deciding_rule_ids == {"POL-15"}
    assert outcome.decisions[-1].stage.value == "after_step"


def test_h3_workspace_diff_text_is_redacted_and_taints(tmp_path):
    world = make_world(tmp_path)
    value = secrets.token_hex(20)
    world.redactor.values.append(value)
    diff = WorkspaceDiff(delta_paths=("roombook/x.py",), tree_id=DIFF,
                         diff_text=f"+KEY = '{value}'\n")  # fmt: skip
    request = _read_request(CodeAction.WORKSPACE_DIFF, RunState.FIXING)
    outcome = world.gate.run_code_action(request, lambda p: diff)
    assert value not in outcome.result.diff_text and outcome.result.tree_id == DIFF
    assert outcome.end_run is Outcome.ESCALATED
    assert len(world.sink.of_type(EventType.TAINT_SET)) == 1


def test_h3_read_file_at_tree_of_a_secret_path_is_a_counted_pol03_deny(tmp_path):
    world = make_world(tmp_path)
    request = _read_request(CodeAction.READ_FILE_AT_TREE, RunState.VERIFYING, path=".env")
    ran = []
    outcome = world.gate.run_code_action(request, lambda p: ran.append(1) or b"")
    assert ran == [] and outcome.decisions[0].decision is Decision.DENY
    assert outcome.decisions[0].deciding_rule_ids == {"POL-03"}
    assert outcome.decisions[0].counted is True  # the path is model-supplied (L28)


def test_h3_clean_reads_pass_unchanged(tmp_path):
    world = make_world(tmp_path)
    request = _read_request(CodeAction.READ_FILE_AT_TREE, RunState.VERIFYING)
    outcome = world.gate.run_code_action(request, lambda p: b"def f():\n    return 1\n")
    assert outcome.result == b"def f():\n    return 1\n" and outcome.end_run is None


# --- M7: the git_history filter reads paths only from section headers ---------------------------


def test_m7_a_removed_sql_comment_in_a_hunk_is_content_not_a_path():
    output = ("commit " + "a" * 40 + "\n"
              "diff --git a/db/schema.sql b/db/schema.sql\n"
              "--- a/db/schema.sql\n+++ b/db/schema.sql\n"
              "@@ -1,3 +1,2 @@\n"
              "--- credentials are rotated monthly\n"
              "--- id_user references users\n"
              " CREATE TABLE users (id int);\n")  # fmt: skip
    text, withheld = filter_git_history(output)
    assert withheld == 0 and "credentials are rotated" in text


def test_m7_a_name_with_spaces_is_parsed_whole():
    output = ("diff --git a/docs/how to use .env files.md b/docs/how to use .env files.md\n"
              "--- a/docs/how to use .env files.md\n+++ b/docs/how to use .env files.md\n"
              "@@ -1 +1 @@\n-old\n+new\n")  # fmt: skip
    assert filter_git_history(output)[1] == 0


@pytest.mark.parametrize(
    "header",
    ["diff --git a/.env b/.env\n", 'diff --git "a/sec ret/.env" "b/sec ret/.env"\n',
     "diff --git a/config/x.py b/.env\n"],
)  # fmt: skip
def test_m7_secret_sections_are_still_withheld(header):
    output = header + "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-API=1\n+API=2\n"
    assert filter_git_history(output)[1] == 1


def test_m7_a_rename_to_a_secret_path_in_the_header_is_withheld():
    output = ("diff --git a/notes.txt b/notes.txt\n"
              "rename from notes.txt\nrename to .env\n@@ -1 +1 @@\n-x\n+y\n")  # fmt: skip
    assert filter_git_history(output)[1] == 1


# --- L2: POL-10 on the text a forge request carries (P3-LC) ---------------------------------------


def test_l2_a_secret_in_the_carried_commit_message_is_denied(tmp_path):
    from p312_support import run_record

    from sentinel.policy.engine import PolicyEngine
    from sentinel.tools.gate import ToolGate

    world = make_world(tmp_path)
    value = secrets.token_hex(20)
    world.redactor.values.append(value)
    hooks = FactHooks(run_value=run_record(), evidence_values=evidence_set())
    from gate_fakes import REPO_ENTRY

    gate = ToolGate(
        events=world.sink, permits=world.issuer, kill_flag=world.kill_flag,
        state_store=world.state, stop_file=world.stop_file, budget=world.budget,
        run_hooks=hooks, sandbox=world.sandbox, tools=world.tools,
        engine=PolicyEngine(repos={REPO: REPO_ENTRY}, write_policy=world.write_policy,
                            forge_kind=ForgeKind.LOCAL),
        redactor=world.redactor,
    )  # fmt: skip
    typed = CommitRequest(
        run_id=RUN_ID, work_item_id=WORK_ITEM_ID, repo_id=REPO, git_dir="/tmp/g",
        base_commit="b" * 40, paths=("roombook/x.py",), expected_tree=DIFF,
        message=f"SENTINEL fix {value}\n",
    )  # fmt: skip
    request = GateRequest(run_id=RUN_ID, state=RunState.PROPOSING, requester=Requester.CODE,
                          action=CodeAction.COMMIT, arguments={"paths": ["roombook/x.py"]},
                          model_supplied=frozenset({"paths"}),
                          permit_request_hash=request_hash(typed))  # fmt: skip
    ran = []
    outcome = gate.run_code_action(request, lambda p: ran.append(1), typed_request=typed)
    assert ran == [] and "POL-10" in outcome.decisions[0].deciding_rule_ids
    assert outcome.decisions[0].counted is False or "POL-12" in outcome.decisions[0].deciding_rule_ids


def test_l2_contract_forge_requests_carry_only_known_free_text_fields():
    """P3-12r L2: a new free-text field on a forge request type must be added to the gate's
    POL-10 check (`CARRIED_TEXT_FIELDS`) before it can carry text."""
    from sentinel.domain.forge import OpenPrRequest, PushRequest
    from sentinel.tools.gate import CARRIED_TEXT_FIELDS

    #: IDs, hashes, refs and a path: structured, grammar-checked fields, not free text.
    structured = {"run_id", "work_item_id", "repo_id", "git_dir", "base_commit", "expected_tree",
                  "commit_id", "branch", "base_branch", "tree_id"}  # fmt: skip
    for model in (CommitRequest, PushRequest, OpenPrRequest):
        text_fields = {
            name for name, info in model.model_fields.items()
            if info.annotation in (str, str | None) and name not in structured
        }  # fmt: skip
        assert text_fields <= set(CARRIED_TEXT_FIELDS), (model.__name__, text_fields)


def test_ctx_helper_is_importable():
    assert ctx().run_id == RUN_ID
