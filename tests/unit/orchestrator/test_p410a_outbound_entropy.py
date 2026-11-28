# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10a item 4 (P4-INTr M2): `mask_entropy_in_derived_slots` runs on the model-derived
outbound slots before `verify_outbound`: the PR title and body, the reply drafts and the stop
documents' free text. An entropy-only string in a model slot is masked and that slot gets an
`entropy_secret` "template slot" flag; the outcome stays (never a DENY, L-I5, L-I6). Code-built
text is untouched; registered values still DENY through the verifier (L-I29). All fake values
are generated at runtime. SCRIPTED: offline test output only (05 §1 rule 3)."""

from __future__ import annotations

import secrets
import string

import pytest
from orch_harness import (
    FIX_NEW,
    FIX_OLD,
    SOURCE_PATH,
    Script,
    contract_read_at_tree_in_reproducing,
    finish_fix,
    fix_turns,
    make_harness,
    reproduce_turns,
)

from sentinel.domain.run import Outcome
from sentinel.orchestrator.report import mask_derived, shipped_text
from sentinel.policy.entropy import is_entropy_hit
from sentinel.policy.outbound import Artefact, ArtefactKind, Slot, SlotOrigin
from sentinel.policy.redactor import Redactor


@pytest.fixture(autouse=True)
def _contract(monkeypatch: pytest.MonkeyPatch) -> None:
    contract_read_at_tree_in_reproducing(monkeypatch)


def _token() -> str:
    alnum = string.ascii_letters + string.digits
    while True:
        token = "".join(secrets.choice(alnum) for _ in range(32))
        if is_entropy_hit(token):
            return token


def _record(h, monkeypatch):  # type: ignore[no-untyped-def]
    seen: dict[str, object] = {}
    for name in ("commit", "push_branch", "open_pr"):
        original = getattr(h.forge, name)

        def wrapper(request, *, permit, cancel, _o=original, _n=name):  # type: ignore[no-untyped-def]
            seen[_n] = request
            return _o(request, permit=permit, cancel=cancel)

        monkeypatch.setattr(h.forge, name, wrapper)
    return seen


def test_an_entropy_string_in_a_fixer_slot_is_masked_in_the_pr_and_flagged(tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    h = make_harness(tmp_path)
    h.orch._draft_permits = h.issuer.registry  # noqa: SLF001 - the reply draft is written too
    seen = _record(h, monkeypatch)
    token = _token()
    script = reproduce_turns(Script())
    script.turn(("read_work_item", {"part": "repro_evidence"}))
    script.turn(("edit_source", {"path": SOURCE_PATH, "old_text": FIX_OLD, "new_text": FIX_NEW}))
    script.turn(("finish_state", {**finish_fix(), "root_cause": f"the salt {token} was reused"}))
    run_id, outcome = h.run(script)
    assert outcome is Outcome.FIXED  # flag only: the outcome stays (L-I6)
    body = seen["open_pr"].body  # type: ignore[attr-defined]
    assert token not in body and "[REDACTED:entropy]" in body
    assert token not in seen["open_pr"].title  # type: ignore[attr-defined]
    assert token not in seen["commit"].message  # type: ignore[attr-defined]
    flags = [e["data"]["flag"] for e in h.of_type(run_id, "flag.raised")
             if e["data"]["flag"]["category"] == "entropy_secret"
             and e["data"]["flag"]["location"]["kind"] == "template_slot"]
    assert {"kind": "template_slot", "ref": "root_cause"} in [f["location"] for f in flags]
    # The stop documents (maintainer summary, reply draft) never carry it either.
    reports = h.settings.data_dir / "reports"
    texts = [p.read_text() for p in reports.glob(f"{run_id}.*.md")]
    assert texts and all(token not in t for t in texts)


def test_mask_derived_masks_only_model_slots_and_leaves_registered_values_to_the_verifier():  # type: ignore[no-untyped-def]
    registered = "registered-" + secrets.token_hex(16)
    scanner = Redactor([registered], entropy=True)
    token = _token()
    artefact = Artefact(ArtefactKind.PR_BODY, (
        Slot("intro", f"code text {token}\n", SlotOrigin.CODE),
        Slot("root_cause", f"model text {token} and {registered}\n", SlotOrigin.MODEL),
    ))
    (out,), masked = mask_derived([artefact], scanner)
    text = shipped_text(out)
    assert masked == ("root_cause",)
    assert text.startswith(f"code text {token}")  # code-built text is never touched (04 §6)
    model_slot = out.slots[1].text
    assert token not in model_slot and "[REDACTED:entropy]" in model_slot
    assert registered in model_slot  # left for verify_outbound's POL-10 DENY (L-I29)


def test_stop_documents_mask_derived_slots_and_name_them_for_an_entropy_flag(tmp_path):  # type: ignore[no-untyped-def]
    import dataclasses

    from sentinel.orchestrator.report import ENTROPY_SLOT_SUFFIX, render_stop_documents

    h = make_harness(tmp_path)
    token = _token()
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())))
    assert outcome is Outcome.FIXED
    facts = h.orch._stop_facts(run_id, None)  # noqa: SLF001
    # An ESCALATED stop lists the model's approaches (a model-derived slot) in its documents.
    facts = dataclasses.replace(
        facts, outcome=Outcome.ESCALATED,
        slots=dataclasses.replace(facts.slots, approaches_tried=(f"tried {token}",)))
    documents, _findings, failing, refused = render_stop_documents(
        facts, scanner=h.orch._redactor, checks=h.orch._report_checks(run_id),  # noqa: SLF001
        flagged_span=h.orch._flagged_span(run_id))  # noqa: SLF001
    assert "maintainer_summary" in documents, refused
    assert all(token not in text for text in documents.values())
    assert "[REDACTED:entropy]" in documents["maintainer_summary"]
    assert f"approach_1{ENTROPY_SLOT_SUFFIX}" in failing
