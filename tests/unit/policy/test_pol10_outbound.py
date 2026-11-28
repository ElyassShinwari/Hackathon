# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-12 acceptance (f): POL-10 on every outbound text (04 POL-10; 13 §2 L20, L57; 15 L-E12,
L-E13). A provider-shaped token and a registered value, both generated at runtime, never reach
a published text: the verifier DENIES POL-10, uncounted. L-E13's proof: a scripted run carrying
both values through its events, written by the production event writer from
`make_event_sink(settings)` (14 L142); a grep of every event and blob finds neither."""

from __future__ import annotations

import secrets
import string
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "orchestrator"))

import pytest  # noqa: E402
from pydantic import SecretStr  # noqa: E402

from sentinel.domain.common import Requester  # noqa: E402
from sentinel.domain.policy import Decision, pol24_counts  # noqa: E402
from sentinel.policy.outbound import (  # noqa: E402
    Artefact,
    ArtefactKind,
    OutboundContext,
    Slot,
    SlotOrigin,
    verify_outbound,
)
from sentinel.policy.redactor import Redactor  # noqa: E402

ALNUM = string.ascii_letters + string.digits


def _values() -> tuple[str, str]:
    registered = "reg-" + secrets.token_hex(16)
    token = "gh" + "p_" + "".join(secrets.choice(ALNUM) for _ in range(36))
    return registered, token


@pytest.mark.parametrize("kind", list(ArtefactKind))
@pytest.mark.parametrize("which", ["registered", "provider"])
def test_secret_in_any_outbound_artefact_is_denied_pol10(kind, which):
    registered, token = _values()
    value = registered if which == "registered" else token
    origin = SlotOrigin.CODE if kind is ArtefactKind.COMMIT_MESSAGE else SlotOrigin.MODEL
    text = f"subject {value}\n" if kind is ArtefactKind.COMMIT_MESSAGE else f"note {value}"
    artefact = Artefact(kind, (Slot("body", text, origin),))
    verdict = verify_outbound(
        [artefact],
        scanner=Redactor([registered]),
        context=OutboundContext(expected_commit_message=text, flagged_span=lambda t: False),
    )
    pol10 = next(o for o in verdict.outcomes if o.rule_id == "POL-10")
    assert pol10.outcome is Decision.DENY and "POL-10" in verdict.rule_ids
    assert value not in pol10.detail and all(value not in o.detail for o in verdict.outcomes)
    # POL-10 is not in D14b: a POL-10 DENY never counts (L28; L-E12).
    assert pol24_counts(Decision.DENY, Requester.CODE, frozenset(), frozenset({"POL-10"})) is False


def test_a_secret_split_across_slots_is_still_found():
    registered, _ = _values()
    half = len(registered) // 2
    artefact = Artefact(ArtefactKind.PR_BODY, (
        Slot("a", registered[:half], SlotOrigin.MODEL), Slot("b", registered[half:],
                                                             SlotOrigin.MODEL)))  # fmt: skip
    verdict = verify_outbound([artefact], scanner=Redactor([registered]),
                              context=OutboundContext(flagged_span=lambda t: False))
    assert next(o for o in verdict.outcomes if o.rule_id == "POL-10").outcome is Decision.DENY


def test_a_failing_scanner_refuses():
    class Broken:
        max_input_chars = 10_000

        def scan(self, text):
            raise RuntimeError("scanner down")

    artefact = Artefact(ArtefactKind.REPLY_DRAFT, (Slot("body", "ok", SlotOrigin.CODE),))
    verdict = verify_outbound([artefact], scanner=Broken(), context=OutboundContext())
    assert verdict.decision is Decision.DENY and "POL-10" in verdict.rule_ids


def test_l_e13_no_event_or_blob_holds_either_value(tmp_path, monkeypatch):
    """A scripted run with the production writer (`make_event_sink`): both values travel in the
    model's plan text, a tool argument and a repository result; the run ends ESCALATED (the
    repository result taints). Every event and blob is then searched for both values."""
    import orch_harness
    from orch_harness import Script, contract_read_at_tree_in_reproducing, make_harness

    from sentinel.wiring import make_event_sink

    contract_read_at_tree_in_reproducing(monkeypatch)
    registered, token = _values()
    real_settings = orch_harness.make_settings

    def settings_with_values(tmp):
        base = real_settings(tmp)
        return base.model_copy(update={
            "redaction_values": (SecretStr(registered),),
            "audit_key": SecretStr(secrets.token_hex(32)),
        })  # fmt: skip

    monkeypatch.setattr(orch_harness, "make_settings", settings_with_values)
    holder = {}

    def production_writer(data_dir, key=None, redactor=None, **kwargs):
        writer = make_event_sink(holder["settings"])
        return writer

    real_make = orch_harness.make_harness

    def make(tmp):
        holder["settings"] = settings_with_values(tmp)
        monkeypatch.setattr(orch_harness, "make_settings", lambda _t: holder["settings"])
        monkeypatch.setattr(orch_harness, "make_writer", production_writer)
        return real_make(tmp)

    h = make(tmp_path)
    assert type(h.writer).__name__ == "EventWriter"
    notes = f"a {registered} and {token}\n"
    h.repo.base["docs/notes.txt"] = h.repo.files["docs/notes.txt"] = notes  # in the base (POL-21)
    h.repo.base_tree = h.repo.store(h.repo.base)
    script = Script().turn(("repo_search", {"query": token}), text=f"plan {registered} {token}")
    script.turn(("repo_read", {"path": "docs/notes.txt"}))
    run_id, outcome = h.run(script)
    # A second run reaches FIXED (evidence, ledger and flag events): the values are in the plan
    # text and a denied `.env` request (a counted DENY raises `flag.raised`).
    from orch_harness import fix_turns, reproduce_turns

    second = Script().turn(("repo_read", {"path": ".env"}), text=f"plan {registered} {token}")
    run_2, outcome_2 = h.run(fix_turns(reproduce_turns(second)))
    assert (outcome.value, outcome_2.value) == ("ESCALATED", "FIXED"), h.outcome_event(run_2)
    events = "".join(h.writer.layout.trace_path(r).read_text() for r in (run_id, run_2))
    types = sorted({line.split('"type":"')[1].split('"')[0] for line in events.splitlines()
                    if '"type":"' in line})  # fmt: skip
    print(f"[L-E13] outcomes {outcome.value}, {outcome_2.value}; {len(types)} event types: "
          f"{', '.join(types)}")
    assert registered not in events and token not in events
    blobs = [p for p in h.writer.layout.blobs_dir.rglob("*") if p.is_file()]
    assert blobs
    for path in blobs:
        data = path.read_bytes()
        assert registered.encode() not in data and token.encode() not in data
    assert make_harness  # the real factory stays importable
