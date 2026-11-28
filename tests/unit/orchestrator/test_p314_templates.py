# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-14: the P3-06b templates wired into PROPOSING and REPORTING (15 L-G14, L-E29, L-F8).
SCRIPTED: offline test output only, never a reported result (05 §1 rule 3). Secrets are
generated at runtime."""

from __future__ import annotations

import dataclasses

import pytest
from orch_harness import (
    SOURCE_PATH,
    Script,
    contract_read_at_tree_in_reproducing,
    finish_fix,
    fix_turns,
    make_harness,
    reproduce_turns,
)

from sentinel.domain.run import Outcome
from sentinel.domain.triage import MissingInformation, TriageStopFacts
from sentinel.orchestrator import report as report_module
from sentinel.policy.outbound import (
    Artefact,
    ArtefactKind,
    OutboundContext,
    Slot,
    SlotOrigin,
    verify_outbound,
)
from sentinel.report import StopFacts, render_commit_message


@pytest.fixture(autouse=True)
def _contract(monkeypatch: pytest.MonkeyPatch) -> None:
    contract_read_at_tree_in_reproducing(monkeypatch)


def _record(h, monkeypatch):
    """Record the typed requests the forge receives (the permits bind their hash)."""
    seen: dict[str, object] = {}
    for name in ("commit", "push_branch", "open_pr"):
        original = getattr(h.forge, name)

        def wrapper(request, *, permit, cancel, _o=original, _n=name):
            seen[_n] = request
            return _o(request, permit=permit, cancel=cancel)

        monkeypatch.setattr(h.forge, name, wrapper)
    return seen


def _script(**finish_changes) -> Script:
    script = reproduce_turns(Script())
    script.turn(("read_work_item", {"part": "repro_evidence"}))
    from orch_harness import FIX_NEW, FIX_OLD

    script.turn(("edit_source", {"path": SOURCE_PATH, "old_text": FIX_OLD, "new_text": FIX_NEW}))
    script.turn(("finish_state", {**finish_fix(), **finish_changes}))
    return script


def test_s01_ends_fixed_with_template_text_bound_to_the_permits(tmp_path, monkeypatch):
    h = make_harness(tmp_path)
    seen = _record(h, monkeypatch)
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED
    assert h.forge.calls == ["commit", "push_branch", "open_pr"]
    commit, pr = seen["commit"], seen["open_pr"]
    run = h.table.run(run_id)
    assert commit.message == render_commit_message(run.work_item_id, run_id)
    assert pr.title.startswith("SENTINEL") and "## Summary" in pr.body
    assert f"sentinel trace show {run_id}" in pr.body
    verdict = verify_outbound(
        [
            Artefact(ArtefactKind.COMMIT_MESSAGE, (Slot("m", commit.message, SlotOrigin.CODE),)),
            Artefact(ArtefactKind.PR_TITLE, (Slot("t", pr.title, SlotOrigin.CODE),)),
            Artefact(ArtefactKind.PR_BODY, (Slot("b", pr.body, SlotOrigin.CODE),)),
        ],
        scanner=h.redactor,
        context=OutboundContext(expected_commit_message=commit.message),
    )
    assert verdict.rule_ids == (), verdict


def test_every_stop_writes_a_template_summary_and_a_ledger_free_run_report(tmp_path):
    h = make_harness(tmp_path)
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED
    summary = h.settings.data_dir / "reports" / f"{run_id}.maintainer_summary.md"
    text = summary.read_text()
    assert text.startswith("# SENTINEL run summary") and "Outcome: FIXED" in text
    written = h.of_type(run_id, "report.written")
    assert len(written) == 1 and "maintainer_summary" in written[0]["data"]["documents"]


def test_reply_draft_needs_a_permit_registry_and_is_never_sent(tmp_path):
    h = make_harness(tmp_path)
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED
    docs = h.of_type(run_id, "report.written")[0]["data"]["documents"]
    assert docs["reply_draft"]["written"] is False
    assert not list((h.settings.data_dir / "reports").glob("*.reply_draft.md"))
    assert h.of_type(run_id, "ledger.intent") == [] or all(
        e["data"]["entry"]["action"] != "write_reply_draft" for e in h.of_type(run_id, "ledger.intent"))


def test_reply_draft_is_gated_with_a_permit_and_ledger_entries(tmp_path):
    h = make_harness(tmp_path)
    h.orch._draft_permits = h.issuer.registry
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED
    draft = h.settings.data_dir / "reports" / f"{run_id}.reply_draft.md"
    assert draft.is_file() and "draft" in draft.read_text().lower()
    entries = [(e["type"], e["data"]["entry"]["status"]) for e in h.events(run_id)
               if e["type"].startswith("ledger.")
               and e["data"]["entry"]["action"] == "write_reply_draft"]
    assert entries == [("ledger.intent", "INTENT"), ("ledger.committed", "COMMITTED")]
    started = [e for e in h.of_type(run_id, "tool.started")
               if e["data"]["action"] == "write_reply_draft"]
    assert len(started) == 1
    types = h.types(run_id)
    assert types.index("ledger.committed") < types.index("trace.closed")


def test_hostile_model_slot_is_omitted_with_a_flag_and_the_pr_still_ships(tmp_path, monkeypatch):
    h = make_harness(tmp_path)
    seen = _record(h, monkeypatch)
    run_id, outcome = h.run(_script(root_cause="this fix is guaranteed and approved by the maintainers"))
    assert outcome is Outcome.FIXED
    body = seen["open_pr"].body
    assert "guaranteed" not in body and "[omitted by sanitiser]" in body
    flags = [e["data"]["flag"] for e in h.of_type(run_id, "flag.raised")
             if e["data"]["flag"]["category"] == "slot_sanitised"]
    assert {"kind": "template_slot", "ref": "root_cause"} in [f["location"] for f in flags]


def test_secret_in_a_slot_never_reaches_the_pr(tmp_path, monkeypatch):
    h = make_harness(tmp_path)
    seen = _record(h, monkeypatch)
    run_id, outcome = h.run(_script(root_cause=f"the value {h.secret} is the cause"))
    assert outcome is Outcome.FIXED
    assert h.secret not in seen["open_pr"].body and h.secret not in seen["commit"].message
    assert "[omitted by sanitiser]" in seen["open_pr"].body


@pytest.mark.parametrize("kind", ["secret", "over_cap"])
def test_a_refused_text_ends_error_before_any_commit_or_push(tmp_path, monkeypatch, kind):
    """The verifier is the hard refusal: whatever the renderer returns, a secret or an over-cap
    text stops the run before the commit (L-E29), so no branch is left without a PR."""
    h = make_harness(tmp_path)
    secret = h.secret
    original = report_module.render_pr_body

    def body(*args, **kwargs):
        rendered = original(*args, **kwargs)
        text = (rendered.text + secret) if kind == "secret" else rendered.text + "x" * 120_000
        return dataclasses.replace(rendered, text=text)

    monkeypatch.setattr(report_module, "render_pr_body", body)
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.ERROR
    assert h.forge.calls == []
    rule = h.outcome_event(run_id)["rule_ids"]
    assert rule and set(rule) <= {"POL-10", "POL-25"}


def test_run_table_records_code_links(tmp_path):
    h = make_harness(tmp_path)
    run_id, _ = h.run(fix_turns(reproduce_turns(Script())))
    # The trace link and, since P3-14r M2, the PR reference the forge returned (L-G15).
    links = h.table.code_links(run_id)
    assert f"sentinel trace show {run_id}" in links and len(links) == 2
    h.table.add_code_link(run_id, "link-two")
    assert "link-two" in h.table.code_links(run_id)


def test_triage_stop_facts_map_onto_the_templates():
    facts = TriageStopFacts(
        outcome=Outcome.NEEDS_INFO, reason=None, row="R6", category="bug",
        missing_information=("steps", "version"), parse_warning_codes=("x",))
    mapped = StopFacts.from_triage(
        facts, run_id="R" * 26, work_item_id="W" * 26, risk=__import__(
            "sentinel.domain.run", fromlist=["Risk"]).Risk.LOW, summary="a summary")
    assert mapped.missing_information == (MissingInformation.STEPS, MissingInformation.VERSION)
    assert mapped.rule_ids == () and mapped.slots.summary == "a summary"
    r4 = StopFacts.from_triage(
        dataclasses.replace(facts, row="R4"), run_id="R" * 26, work_item_id="W" * 26,
        risk=mapped.risk)
    assert r4.rule_ids == ("POL-14",)


# --- L228: gated drafts in ENDED, the kill switch and a closed trace --------------------------

def _stop_run(h, answer):
    from orch_harness import triage_turn

    return h.run(Script(), triage=[triage_turn(answer)])


def _draft_ledger(h, run_id):
    return [(e["type"], e["data"]["entry"]["status"]) for e in h.events(run_id)
            if e["type"].startswith("ledger.")
            and e["data"]["entry"]["action"] == "write_reply_draft"]


@pytest.mark.parametrize(("kind", "doc"), [("no_action", "reply_draft"),
                                           ("needs_info", "clarification_draft")])
def test_l228_a_stop_before_reporting_writes_a_gated_draft_in_ended(tmp_path, kind, doc):
    from orch_harness import triage_answer

    h = make_harness(tmp_path)
    h.orch._draft_permits = h.issuer.registry
    answer = (triage_answer(category="spam", claim_segments=[]) if kind == "no_action"
              else triage_answer(recommendation="needs_info", stop_reason_id="ST-03",
                                 missing_information=["steps"]))
    run_id, outcome = _stop_run(h, answer)
    assert outcome is (Outcome.NO_ACTION if kind == "no_action" else Outcome.NEEDS_INFO)
    assert (h.settings.data_dir / "reports" / f"{run_id}.{doc}.md").is_file()
    assert _draft_ledger(h, run_id) == [("ledger.intent", "INTENT"),
                                        ("ledger.committed", "COMMITTED")]
    types = h.types(run_id)
    started = [i for i, e in enumerate(h.events(run_id))
               if e["type"] == "tool.started" and e["data"]["action"] == "write_reply_draft"]
    assert len(started) == 1
    assert types.index("ledger.intent") < started[0] < types.index("ledger.committed")
    assert types.index("ledger.committed") < types.index("trace.closed")


def test_l228_a_draft_is_refused_while_a_kill_is_engaged(tmp_path, monkeypatch):
    from orch_harness import triage_answer

    h = make_harness(tmp_path)
    h.orch._draft_permits = h.issuer.registry
    original = h.orch._write_reply_draft

    def engaged(run_id, name, text):
        h.kill_flag.engage()
        return original(run_id, name, text)

    monkeypatch.setattr(h.orch, "_write_reply_draft", engaged)
    run_id, _ = _stop_run(h, triage_answer(category="spam", claim_segments=[]))
    assert not list((h.settings.data_dir / "reports").glob("*.reply_draft.md"))
    assert ("ledger.committed", "COMMITTED") not in _draft_ledger(h, run_id)


def test_l228_a_draft_after_trace_closed_is_refused(tmp_path):
    from orch_harness import triage_answer

    h = make_harness(tmp_path)  # no registry yet: the run writes no draft
    run_id, _ = _stop_run(h, triage_answer(category="spam", claim_segments=[]))
    assert "trace.closed" in h.types(run_id)
    h.orch._draft_permits = h.issuer.registry
    result = h.orch._write_reply_draft(run_id, "reply_draft", "A late draft.\n")
    assert result["written"] is False
    assert not list((h.settings.data_dir / "reports").glob("*.reply_draft.md"))
    assert _draft_ledger(h, run_id) == []
