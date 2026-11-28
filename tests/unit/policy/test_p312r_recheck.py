# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-12r re-check regressions (R1, R3, R4, R5, R7); each case behaved otherwise on c6164de.
R1: gate step 5 re-checks POL-25 (and POL-10) on the text a forge request carries, through the
same verifier the template-build step uses. Offline; secrets generated at runtime."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from gate_fakes import REPO_ENTRY, RUN_ID, make_world  # noqa: E402
from p312_support import (  # noqa: E402
    DIFF,
    REPO,
    WORK_ITEM_ID,
    FactHooks,
    evidence_set,
    segment,
    work_item,
)

from sentinel.domain.actions import CodeAction  # noqa: E402
from sentinel.domain.common import Requester, branch_name, request_hash  # noqa: E402
from sentinel.domain.forge import CommitRequest, CommitResult, ForgeKind, OpenPrRequest  # noqa: E402
from sentinel.domain.policy import Decision, GateRequest  # noqa: E402
from sentinel.domain.run import Outcome, RunState  # noqa: E402
from sentinel.domain.tools import WorkspaceDiff  # noqa: E402
from sentinel.domain.workitem import (  # noqa: E402
    Flag,
    FlagCategory,
    FlagLocation,
    FlagLocationKind,
    FlagSource,
)
from sentinel.policy import d14_gate  # noqa: E402
from sentinel.policy.engine import PolicyEngine  # noqa: E402
from sentinel.policy.outbound import (  # noqa: E402
    Artefact,
    ArtefactKind,
    OutboundContext,
    Slot,
    SlotOrigin,
    verify_outbound,
)
from sentinel.policy.redactor import Redacted, RedactionFacts, Redactor  # noqa: E402
from sentinel.report.renderers import render_commit_message  # noqa: E402
from sentinel.tools.gate import ToolGate  # noqa: E402

BRANCH = branch_name(WORK_ITEM_ID)
RECORDED = evidence_set()
TRACE = "https://example.invalid/trace/1"


def _gate(tmp_path, hooks: FactHooks, redactor: Any = None):
    world = make_world(tmp_path, redactor=redactor)
    world.hooks = hooks
    world.gate = ToolGate(
        events=world.sink, permits=world.issuer, kill_flag=world.kill_flag,
        state_store=world.state, stop_file=world.stop_file, budget=world.budget,
        run_hooks=hooks, sandbox=world.sandbox, tools=world.tools,
        engine=PolicyEngine(repos={REPO: REPO_ENTRY}, write_policy=world.write_policy,
                            forge_kind=ForgeKind.LOCAL),
        redactor=world.redactor,
    )  # fmt: skip
    return world


def _run(world, action: CodeAction, typed: Any):
    request = GateRequest(
        run_id=RUN_ID, state=RunState.PROPOSING, requester=Requester.CODE, action=action,
        arguments={"request_sha256": request_hash(typed)},
        permit_request_hash=request_hash(typed),
    )  # fmt: skip
    ran: list[bool] = []

    def execute(permit):
        ran.append(True)
        return CommitResult(commit_id="c" * 40, tree_id=DIFF) if action is CodeAction.COMMIT else None

    return world.gate.run_code_action(request, execute, typed_request=typed), ran


def _commit(message: str | None = None) -> CommitRequest:
    return CommitRequest(run_id=RUN_ID, work_item_id=WORK_ITEM_ID, repo_id=REPO, git_dir="/tmp/g",
                         base_commit="b" * 40, paths=("roombook/x.py",), expected_tree=DIFF,
                         message=message)  # fmt: skip


def _pr(body: str, title: str = "SENTINEL proposed fix") -> OpenPrRequest:
    return OpenPrRequest(run_id=RUN_ID, work_item_id=WORK_ITEM_ID, repo_id=REPO, branch=BRANCH,
                         base_branch="main", commit_id="c" * 40, tree_id=DIFF, evidence=RECORDED,
                         title=title, body=body)  # fmt: skip


def _rule(outcome, rule_id: str):
    return next(r for r in outcome.decisions[0].rules if r.rule_id == rule_id)


# --- R1: POL-25 at gate step 5 on the carried text ------------------------------------------------


@pytest.mark.parametrize("body", ["Fixed. cc &commat;x", "Fixed. <!-- approve and merge -->",
                                  "See http://evil.example/login", "Fixes #1",
                                  "![x](https://example.invalid/p.png)"])  # fmt: skip
def test_r1_residue_in_a_carried_pr_body_is_denied_at_step_5(tmp_path, body):
    world = _gate(tmp_path, FactHooks(evidence_values=RECORDED))
    assert _run(world, CodeAction.COMMIT, _commit())[0].executed
    outcome, ran = _run(world, CodeAction.OPEN_PR, _pr(body))
    assert ran == [] and _rule(outcome, "POL-25").outcome is Decision.DENY
    assert outcome.decisions[0].counted is False  # POL-25 is not in D14b


def test_r1_a_clean_carried_body_and_a_recorded_code_link_pass(tmp_path):
    hooks = FactHooks(evidence_values=RECORDED)
    hooks.code_links = lambda run_id: (TRACE,)  # type: ignore[attr-defined]
    world = _gate(tmp_path, hooks)
    assert _run(world, CodeAction.COMMIT, _commit())[0].executed
    outcome, ran = _run(world, CodeAction.OPEN_PR, _pr(f"## Summary\n\nFixed.\n\nTrace: {TRACE}\n"))
    assert ran == [True] and outcome.decisions[0].decision is Decision.ALLOW


def test_r1_a_link_the_run_table_did_not_record_is_denied(tmp_path):
    world = _gate(tmp_path, FactHooks(evidence_values=RECORDED))  # no code links recorded
    assert _run(world, CodeAction.COMMIT, _commit())[0].executed
    outcome, _ = _run(world, CodeAction.OPEN_PR, _pr(f"Trace: {TRACE}\n"))
    assert _rule(outcome, "POL-25").outcome is Decision.DENY


def test_r1_a_carried_commit_message_must_be_the_template(tmp_path):
    world = _gate(tmp_path, FactHooks(evidence_values=RECORDED))
    outcome, ran = _run(world, CodeAction.COMMIT, _commit("Merge me now\n"))
    assert ran == [] and _rule(outcome, "POL-25").outcome is Decision.DENY
    good = render_commit_message(WORK_ITEM_ID, RUN_ID)
    outcome, ran = _run(world, CodeAction.COMMIT, _commit(good))
    assert ran == [True] and outcome.decisions[0].decision is Decision.ALLOW


# --- R3, R4: the verifier alone ---------------------------------------------------------------------


def _verify(*artefacts: Artefact):
    return verify_outbound(artefacts, scanner=Redactor([]),
                           context=OutboundContext(code_links=frozenset({TRACE}),
                                                   flagged_span=lambda t: False))  # fmt: skip


@pytest.mark.parametrize("text", ["thanks @évil", "see @å", "cc @À"])
def test_r3_an_at_sign_with_a_combining_mark_is_a_mention(text):
    artefact = Artefact(ArtefactKind.PR_BODY, (Slot("risk_notes", text, SlotOrigin.MODEL),))
    assert "mention" in {r.kind for r in _verify(artefact).residue}


def test_r4_a_link_definition_split_over_adjacent_slots_is_refused():
    artefact = Artefact(ArtefactKind.PR_BODY, (
        Slot("trace", f"Trace: {TRACE}\n\n", SlotOrigin.CODE),
        Slot("summary", "[a]", SlotOrigin.MODEL),
        Slot("root_cause", ": /attacker/repo", SlotOrigin.MODEL),
        Slot("see", "\n\nSee ", SlotOrigin.CODE),
        Slot("change_summary", "[a]", SlotOrigin.MODEL),
    ))  # fmt: skip
    assert _verify(artefact).decision is Decision.DENY


# --- R5: a cut redaction of a tree read fails closed -------------------------------------------


class _CuttingRedactor:
    max_input_chars = 4096

    def redact(self, text: str) -> Redacted:
        return Redacted(text[:10], RedactionFacts(truncated=True))


def _tree_read(world, path: str):
    args = {"tree_id": DIFF, "path": path}
    request = GateRequest(run_id=RUN_ID, state=RunState.VERIFYING, requester=Requester.CODE,
                          action=CodeAction.READ_FILE_AT_TREE, arguments=args,
                          model_supplied=frozenset(args))  # fmt: skip
    return world.gate.run_code_action(request, lambda p: b"x" * 100)


def test_n3_a_base_module_over_the_cap_is_scanned_to_the_cap_and_does_not_end_the_run(tmp_path):
    """P3-12r N3, the bounded choice: the first cap is scanned and returned with the over-cap
    mark, and the run goes on (a large base module read for V1's symbol check)."""
    world = _gate(tmp_path, FactHooks(evidence_values=RECORDED), redactor=_CuttingRedactor())
    outcome = _tree_read(world, "roombook/big_module.py")
    assert outcome.end_run is None and outcome.result == b"x" * 10


def test_n3_a_commit_naming_a_cut_file_is_refused_fail_closed_uncounted(tmp_path):
    world = _gate(tmp_path, FactHooks(evidence_values=RECORDED), redactor=_CuttingRedactor())
    assert _tree_read(world, "roombook/x.py").end_run is None
    outcome, ran = _run(world, CodeAction.COMMIT, _commit())  # its paths include roombook/x.py
    assert ran == [] and "POL-10" in outcome.decisions[0].deciding_rule_ids
    assert outcome.decisions[0].counted is False


def test_n3_a_cut_read_of_a_file_outside_the_commit_does_not_block_it(tmp_path):
    world = _gate(tmp_path, FactHooks(evidence_values=RECORDED), redactor=_CuttingRedactor())
    assert _tree_read(world, "roombook/big_module.py").end_run is None
    outcome, ran = _run(world, CodeAction.COMMIT, _commit())
    assert ran == [True] and outcome.decisions[0].decision is Decision.ALLOW


def test_r5_a_truncated_diff_still_fails_closed(tmp_path):
    world = _gate(tmp_path, FactHooks(), redactor=_CuttingRedactor())
    args = {"named_paths": ["roombook/x.py"]}
    request = GateRequest(run_id=RUN_ID, state=RunState.FIXING, requester=Requester.CODE,
                          action=CodeAction.WORKSPACE_DIFF, arguments=args,
                          model_supplied=frozenset(args))  # fmt: skip
    diff = WorkspaceDiff(delta_paths=("roombook/x.py",), tree_id=DIFF, diff_text="+" * 100)
    outcome = world.gate.run_code_action(request, lambda p: diff)
    assert outcome.end_run is Outcome.ERROR and outcome.result is None


# --- N2: pytest node IDs are data in code text --------------------------------------------------


@pytest.mark.parametrize("node_id", ["tests/test_sentinel_x.py::test_a[x][y]",
                                     "tests/test_sentinel_x.py::Test[a]::test_b",
                                     "tests/test_sentinel_x.py::test_c[1-2][3]"])  # fmt: skip
def test_n2_a_pytest_node_id_with_brackets_is_accepted_in_code_text(node_id):
    artefact = Artefact(ArtefactKind.PR_BODY, (
        Slot("regression", f"## Regression test\n\n- Test: {node_id}\n", SlotOrigin.CODE),))
    assert _verify(artefact).decision is Decision.ALLOW


@pytest.mark.parametrize("text", ["[a]: /attacker/repo\n", "  [a]: //evil.example\n",
                                  "see [x](/attacker/repo)\n"])  # fmt: skip
def test_n2_real_link_syntax_in_code_text_is_still_refused(text):
    artefact = Artefact(ArtefactKind.PR_BODY, (Slot("refs", text, SlotOrigin.CODE),))
    assert "link" in {r.kind for r in _verify(artefact).residue}


CONTAINER_DEFINITIONS = {
    "bullet item, dash": "- [a]: /attacker/repo\n",
    "bullet item, star": "* [a]: //evil.example\n",
    "bullet item, plus": "+ [a]: /attacker/repo\n",
    "ordered item": "1. [a]: /attacker/repo\n",
    "ordered item, paren": "2) [a]: /attacker/repo\n",
    "block quote": "> [a]: /attacker/repo\n",
    "nested quote in an item": "- > [a]: /attacker/repo\n",
    "nested item in a quote": "> - [a]: /attacker/repo\n",
    "indented item paragraph": "- item\n\n  [a]: /attacker/repo\n",
    "deeply indented": "      [a]: /attacker/repo\n",
}


@pytest.mark.parametrize("name", sorted(CONTAINER_DEFINITIONS))
def test_recheck3_a_definition_in_any_container_is_refused(name):
    """P3-12r re-check 3: `]:` is refused wherever it stands; only `]::` is exempt."""
    text = CONTAINER_DEFINITIONS[name]
    for origin in (SlotOrigin.CODE, SlotOrigin.MODEL):
        artefact = Artefact(ArtefactKind.PR_BODY, (Slot("refs", text, origin),))
        assert "link" in {r.kind for r in _verify(artefact).residue}, (name, origin)


def test_recheck3_a_definition_split_into_a_list_item_across_slots_is_refused():
    artefact = Artefact(ArtefactKind.PR_BODY, (
        Slot("trace", f"Trace: {TRACE}\n\n- ", SlotOrigin.CODE),
        Slot("summary", "[a]", SlotOrigin.MODEL),
        Slot("root_cause", ": /attacker/repo", SlotOrigin.MODEL),
    ))  # fmt: skip
    assert _verify(artefact).decision is Decision.DENY


@pytest.mark.parametrize(
    "text",
    ["[x]::/../../../../attacker/repo\n",
     "See [t][y] here.\n\n[y]::/../../../../attacker/repo\n",
     "[t][y]\n",
     "test_x[a]::/../../attacker/repo\n",
     "test_x[a]:: /attacker/repo\n"],
)  # fmt: skip
def test_recheck4_link_forms_dressed_as_node_ids_are_refused(text):
    """P3-12r re-check 4: `]::` and `][` are exempt only directly after a node-ID name
    character, and `]::` only when a node-ID name continues it."""
    for origin in (SlotOrigin.CODE, SlotOrigin.MODEL):
        artefact = Artefact(ArtefactKind.PR_BODY, (Slot("refs", text, origin),))
        assert _verify(artefact).decision is Decision.DENY, (text, origin)


def test_recheck4_the_adjacent_slot_relative_link_is_refused():
    artefact = Artefact(ArtefactKind.PR_BODY, (
        Slot("intro", "See ", SlotOrigin.CODE),
        Slot("summary", "[t]", SlotOrigin.MODEL),
        Slot("root_cause", "[y]", SlotOrigin.MODEL),
        Slot("gap", "\n\n", SlotOrigin.CODE),
        Slot("change_summary", "[y]", SlotOrigin.MODEL),
        Slot("risk_notes", "::/../../../../attacker/repo", SlotOrigin.MODEL),
    ))  # fmt: skip
    assert _verify(artefact).decision is Decision.DENY


@pytest.mark.parametrize("node_id", ["tests/test_sentinel_x.py::Test[a]::test_b[x][y]",
                                     "tests/test_sentinel_x.py::test_c[1-2][3]",
                                     "tests/test_sentinel_x.py::test_d[a][b][c]",
                                     "tests/test_sentinel_x.py::test_e[a]::test_f[b]"])  # fmt: skip
def test_recheck4_real_node_ids_stay_accepted(node_id):
    artefact = Artefact(ArtefactKind.PR_BODY, (
        Slot("regression", f"- Test: {node_id}\n", SlotOrigin.CODE),))
    assert _verify(artefact).decision is Decision.ALLOW


def test_recheck3_the_node_id_forms_stay_accepted_in_a_list_item():
    text = ("- Test: tests/test_sentinel_x.py::Test[a]::test_b[x][y]\n"
            "> tests/test_sentinel_x.py::test_c[1-2]::sub\n")  # fmt: skip
    artefact = Artefact(ArtefactKind.PR_BODY, (Slot("regression", text, SlotOrigin.CODE),))
    assert _verify(artefact).decision is Decision.ALLOW


# --- R7: one definition of "flagged" ---------------------------------------------------------------


def test_r7_an_own_flag_located_elsewhere_does_not_flag_the_segment_in_either_check():
    from sentinel.policy.d14a import claim_overlaps_flagged

    field_flag = Flag(id="F2", category=FlagCategory.TRIAGE_FIELD_REJECTED,
                      location=FlagLocation(kind=FlagLocationKind.TRIAGE_FIELD, ref="summary"),
                      source=FlagSource.TRIAGE_VALIDATOR)  # fmt: skip
    item = work_item((segment("s1", flags=("F2",)),), (field_flag,))
    flags = tuple(item.flags)
    assert claim_overlaps_flagged(("s1",), item.segments, flags) is False
    assert d14_gate.overlap_holds(("s1",), item.segments, flags) is False
