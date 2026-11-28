# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-14 fix: the renderers' slot map (P3-14r H1) and the sanitiser-verifier agreement
(L-G31; P3-14r H3). Deterministic: a seeded generator, no network, no model."""

from __future__ import annotations

import dataclasses
import random

import pytest
import report_kit as kit

from sentinel.policy.outbound import (
    Artefact,
    ArtefactKind,
    OutboundContext,
    Slot,
    SlotOrigin,
    verify_outbound,
)
from sentinel.report import render_maintainer_summary, render_pr_body, sanitise
from sentinel.report.renderers import CODE_SEGMENT, render_pr_title

_NEVER = OutboundContext(flagged_span=lambda _t: False)


class _NoSecrets:
    max_input_chars = 1_000_000

    def scan(self, text):
        return type("R", (), {"secret_found": False})()


def _fixed(**slots):
    facts = kit.facts()
    return dataclasses.replace(facts, slots=dataclasses.replace(facts.slots, **slots))


def test_slot_map_joins_to_the_text_and_labels_model_slots():
    facts = _fixed(
        root_cause="the clash test compared end times wrongly",
        summary="a booking clash is reported",
    )
    for rendered in (
        render_pr_body(facts),
        render_pr_title(facts),
        render_maintainer_summary(facts),
    ):
        assert "".join(s.text for s in rendered.slots) == rendered.text
    body = render_pr_body(facts)
    labels = {(s.name, s.origin) for s in body.slots}
    assert ("root_cause", "model") in labels and ("summary", "model") in labels
    assert ("test_output_before", "report") in labels
    assert all(s.fenced for s in body.slots if s.name == "test_output_before")
    assert all(s.origin == "code" for s in body.slots if s.name == CODE_SEGMENT)
    assert "\ue001" not in body.text and "\ue002" not in body.text


def test_slot_map_follows_the_cut():
    facts = dataclasses.replace(_fixed(root_cause="x" * 300), test_output_before="y" * 60_000)
    rendered = render_pr_body(facts)
    assert "".join(s.text for s in rendered.slots) == rendered.text


def test_omit_drops_a_named_slot_with_a_finding():
    facts = _fixed(root_cause="the clash test compared end times wrongly")
    rendered = render_pr_body(facts, omit=frozenset({"root_cause"}))
    assert "- Root cause: [omitted by sanitiser]" in rendered.text
    assert ("root_cause", "omitted", "verifier") in [
        (f.slot, f.action, f.step) for f in rendered.findings
    ]


_PIECES = (
    "[a]",
    "[b]",
    "][",
    "](",
    "]:",
    "//",
    "://",
    "www.",
    "#",
    "1",
    "@",
    "<",
    ">",
    "!",
    "`",
    "~~~",
    "&",
    "#x40;",
    "\n",
    " ",
    "-",
    "*",
    "|",
    "gh-",
    "http",
    "x.example",
    "javascript",
    ":",
    "(",
    ")",
    "data",
    "skip ci",
    "Fixes",
    "owner/repo",
    "_",
    "=",
)


@pytest.mark.parametrize("seed", range(4))
def test_every_slot_the_sanitiser_passes_also_passes_the_verifier(seed):
    """L-G31: sanitiser pass implies verifier pass on a MODEL (and REPORT) slot."""
    rng = random.Random(seed)
    for _ in range(600):
        text = "".join(rng.choice(_PIECES) for _ in range(rng.randint(1, 14)))
        for model_derived, origin in ((True, SlotOrigin.MODEL), (False, SlotOrigin.REPORT)):
            result = sanitise(text, slot="s", cap=200, model_derived=model_derived)
            if result.omitted or not result.text:
                continue
            verdict = verify_outbound(
                [Artefact(ArtefactKind.PR_BODY, (Slot("s", result.text, origin),))],
                scanner=_NoSecrets(),
                context=_NEVER,
            )
            assert verdict.rule_ids == (), (text, result.text, verdict.residue)


@pytest.mark.parametrize(
    "text", ["see [the docs][ref] for the cause", "the cache at //cache.example/x is stale"]
)
def test_r1_inputs_are_omitted_by_the_sanitiser(text):
    result = sanitise(text, slot="root_cause", cap=400, model_derived=True)
    assert result.omitted and result.findings[-1].step == "verifier"
