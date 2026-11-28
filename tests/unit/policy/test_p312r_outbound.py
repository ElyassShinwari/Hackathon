# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-12r regressions for the outbound verifier: H2 (character references), M3 (split, folded
and encoded secrets), M4 (link reference definitions, protocol-relative links), M5 (residue
formed across slot boundaries). Each case was ALLOWed on 9f2a882. Secret-shaped values are
generated at runtime (05 §1 rule 7)."""

from __future__ import annotations

import secrets
import string

import pytest

from sentinel.domain.policy import Decision
from sentinel.policy.outbound import (
    Artefact,
    ArtefactKind,
    OutboundContext,
    Slot,
    SlotOrigin,
    verify_outbound,
)
from sentinel.policy.redactor import Redactor

TRACE = "http://127.0.0.1:8765/runs/01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"
ALNUM = string.ascii_letters + string.digits


def _context(**update) -> OutboundContext:
    data = dict(code_links=frozenset({TRACE}), repository="sentinel-test/roombook",
                flagged_span=lambda text: False)  # fmt: skip
    data.update(update)
    return OutboundContext(**data)


def _verify(*artefacts: Artefact, registered: str | None = None):
    scanner = Redactor([registered] if registered else [])
    return verify_outbound(artefacts, scanner=scanner, context=_context())


def _one(slot: str, text: str, origin: SlotOrigin = SlotOrigin.MODEL) -> Artefact:
    return Artefact(ArtefactKind.PR_BODY, (Slot("heading", "## Notes\n", SlotOrigin.CODE),
                                           Slot(slot, text, origin)))  # fmt: skip


# --- H2: character references decoded to a fixpoint before the matchers -------------------------

ENTITY_PAYLOADS = [
    ("mention &commat;", "cc &commat;octocat"),
    ("mention &#x40;", "cc &#x40;octocat"),
    ("closing ref &num;", "fixes &num;1"),
    ("closing ref &#x23;", "fixes &#x23;1"),
    ("cross-repo ref &num;", "see torvalds/linux&num;1"),
    ("cross-repo ref &#x23;", "see owner/repo&#x23;1"),
    ("GH-N with &#72;", "see G&#72;-1"),
    ("double-encoded mention", "cc &amp;commat;octocat"),
]


@pytest.mark.parametrize(("name", "payload"), ENTITY_PAYLOADS)
def test_h2_character_references_are_decoded_before_the_matchers(name, payload):
    verdict = _verify(_one("root_cause", payload))
    kinds = {r.kind for r in verdict.residue}
    assert verdict.decision is Decision.DENY
    assert kinds & {"mention", "reference", "cross_repo_reference", "closing_reference"}


@pytest.mark.parametrize(("name", "payload"), ENTITY_PAYLOADS)
def test_h2_a_code_slot_rendering_a_reference_is_refused_too(name, payload):
    verdict = _verify(_one("evidence", payload + "\n", SlotOrigin.CODE))
    assert verdict.decision is Decision.DENY


def test_h2_no_fixpoint_within_the_bound_is_refused():
    deep = "&commat;"
    for _ in range(8):
        deep = deep.replace("&", "&amp;", 1)
    verdict = _verify(_one("root_cause", deep + "octocat"))
    assert verdict.decision is Decision.DENY
    assert "no_fixpoint" in {r.kind for r in verdict.residue}


# --- M4: link reference definitions and protocol-relative links -------------------------------


@pytest.mark.parametrize(
    "payload",
    ["[a]: //evil.example/x", "[a]: /attacker/repo", "see [text][a] here", "go to //evil.example"],
)
def test_m4_link_reference_definitions_and_protocol_relative_links(payload):
    verdict = _verify(_one("risk_notes", payload))
    assert verdict.decision is Decision.DENY
    assert {r.kind for r in verdict.residue} & {"link", "structure"}


# --- M5: residue formed across slot boundaries ---------------------------------------------------


@pytest.mark.parametrize(
    ("first", "second", "second_origin"),
    [("a <", "!-- hidden -->", SlotOrigin.MODEL),
     ("see <", "img src=x onerror=y>", SlotOrigin.MODEL),
     ("note [skip", " ci] done", SlotOrigin.MODEL),
     ("ask @", "s14 flagged", SlotOrigin.CODE)],
)  # fmt: skip
def test_m5_residue_formed_across_slot_boundaries_is_refused(first, second, second_origin):
    artefact = Artefact(ArtefactKind.PR_BODY, (Slot("risk_notes", first, SlotOrigin.MODEL),
                                               Slot("tail", second, second_origin)))  # fmt: skip
    verdict = _verify(artefact)
    assert verdict.decision is Decision.DENY
    assert any(r.slot == "*" for r in verdict.residue)


def test_m5_a_code_link_extended_by_a_derived_slot_is_refused():
    artefact = Artefact(ArtefactKind.PR_BODY, (Slot("trace", f"Trace: {TRACE}", SlotOrigin.CODE),
                                               Slot("summary", "x", SlotOrigin.MODEL)))  # fmt: skip
    verdict = _verify(artefact)
    assert ("*", "link") in {(r.slot, r.kind) for r in verdict.residue}


def test_m5_clean_code_and_model_slots_still_pass():
    artefact = Artefact(ArtefactKind.PR_BODY, (
        Slot("heading", "## Summary\n", SlotOrigin.CODE),
        Slot("summary", "Touching ranges are reported as overlapping.", SlotOrigin.MODEL),
        Slot("trace", f"\n\nTrace: {TRACE}\nRelated issue: #12\n", SlotOrigin.CODE)))  # fmt: skip
    assert _verify(artefact).decision is Decision.ALLOW


# --- M3: invisible characters and hidden, folded or encoded secrets ---------------------------


@pytest.mark.parametrize("char", ["­", "͏", "️", "᠎", "ㅤ", "\U000e0101"])
def test_m3_default_ignorable_characters_are_residue(char):
    verdict = _verify(_one("summary", f"plain{char}text"))
    assert "invisible_character" in {r.kind for r in verdict.residue}


def _values() -> tuple[str, str]:
    registered = "reg-" + secrets.token_hex(16)
    token = "gh" + "p_" + "".join(secrets.choice(ALNUM) for _ in range(36))
    return registered, token


def _split(value: str, sep: str) -> str:
    return value[:6] + sep + value[6:]


def _fullwidth(value: str) -> str:
    return "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else c for c in value)


def _hex_entity(value: str) -> str:
    return value[:5] + f"&#x{ord(value[5]):x};" + value[6:]


FORMS = {
    "soft-hyphen": lambda v: _split(v, "­"),
    "cgj": lambda v: _split(v, "͏"),
    "vs16": lambda v: _split(v, "️"),
    "fullwidth": _fullwidth,
    "hex-entity": _hex_entity,
    "named-entity": lambda v: _split(v, "&shy;"),
    "space": lambda v: _split(v, " "),
}


@pytest.mark.parametrize("form", sorted(FORMS))
@pytest.mark.parametrize("which", ["registered", "provider"])
def test_m3_secret_in_a_hidden_or_encoded_form_is_denied(form, which):
    registered, token = _values()
    value = registered if which == "registered" else token
    verdict = _verify(_one("summary", f"see {FORMS[form](value)}"), registered=registered)
    pol10 = next(o for o in verdict.outcomes if o.rule_id == "POL-10")
    assert pol10.outcome is Decision.DENY
    assert value not in pol10.detail
