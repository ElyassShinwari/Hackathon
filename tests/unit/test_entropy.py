# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-01 acceptance (e) entropy parts and (f): the entropy detector, its redactor integration
and TAINT-01's entropy half (04 §6; REG §7a TA; 05 TAINT-01; 16 L-I6, L-I31, L-I48; T-07).

Every secret-shaped value is generated at runtime (05 §1 rule 7); nothing credential-shaped is
in this file. SCRIPTED/offline only (05 §1 rule 3).
"""

from __future__ import annotations

import base64
import os
import secrets
import string
import time
import uuid

import pytest

from sentinel.domain.common import new_ulid
from sentinel.domain.tools import FactKind, ToolFact
from sentinel.domain.workitem import FlagLocationKind
from sentinel.policy import d14_gate, entropy, risk
from sentinel.policy.diff_secrets import check_diff_secrets, diff_entropy_hits
from sentinel.policy.redactor import MAX_INPUT_CHARS, Redactor
from sentinel.policy.taint import pol15_taint, taint_kinds

ALNUM = string.ascii_letters + string.digits


def random_token(n: int = 32) -> str:
    """A random alphanumeric string with a letter and a digit, made at runtime."""
    while True:
        token = "".join(secrets.choice(ALNUM) for _ in range(n))
        if any(c.isdigit() for c in token) and any(c.isalpha() for c in token):
            if entropy.is_entropy_hit(token):
                return token


def provider_token() -> str:
    return "gh" + "p_" + "".join(secrets.choice(ALNUM) for _ in range(36))


# --- The detector ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "make",
    [
        lambda: secrets.token_urlsafe(32),
        lambda: base64.b64encode(os.urandom(30)).decode(),
        lambda: secrets.token_hex(48),  # hex beyond the digest range
    ],
)
def test_random_secret_shapes_are_hits(make):
    hits = sum(entropy.is_entropy_hit(make()) for _ in range(200))
    assert hits >= 180  # recall of the planning defaults is about 0.98 on these shapes


@pytest.mark.parametrize(
    "make",
    [
        lambda: secrets.token_hex(20),  # a 40-hex commit ID
        lambda: secrets.token_hex(4)[:7],  # a 7-hex short commit ID
        lambda: secrets.token_hex(32),  # a 64-hex digest, chain value or evidence hash
        lambda: secrets.token_hex(16),  # a nonce or permit ID
        lambda: str(uuid.uuid4()),
        lambda: str(uuid.uuid4()).upper(),
        lambda: uuid.uuid4().hex,
        new_ulid,
        lambda: new_ulid().lower(),
        lambda: f"{secrets.token_hex(20)}..{secrets.token_hex(20)}",
        lambda: f"sentinel/{new_ulid()}",  # SENTINEL's own branch names
        lambda: f"refs/heads/sentinel/{new_ulid()}",
        lambda: f"blobs/{secrets.token_hex(32)}",
        lambda: f"run-{new_ulid()}-report",
    ],
)
def test_ids_are_never_hits(make):
    for _ in range(50):
        value = make()
        assert list(entropy.entropy_spans(f"id {value} end")) == []


def test_a_secret_joined_to_an_id_is_still_a_hit():
    token = random_token(32)
    assert list(entropy.entropy_spans(f"x {token}/{new_ulid()} y"))


@pytest.mark.parametrize(
    "text",
    [
        "getUser2FactorAuthToken",
        "parseHTTP2HeadersFrame",
        "convertToISO8601Format",
        "test_sentinel_overlap_2026_11_28",
        "roombook/booking/v2/handlers/reservations",
        "d14_facts_from_hooks",
        "V6_CATEGORIES_BY_VIEW",
        "https://agentwarehack.com/llms.txt",
    ],
)
def test_words_paths_and_identifiers_are_not_hits(text):
    assert list(entropy.entropy_spans(text)) == []


def test_fixture_corpus_has_no_entropy_hit():
    """The thresholds are checked against the fixture corpus (brief P4-01 item 6): no hit in
    any fixture text file, the S13 template included."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "fixtures"
    checked = 0
    for path in root.rglob("*"):
        if not path.is_file() or path.stat().st_size > 2_000_000:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        checked += 1
        assert list(entropy.entropy_spans(text)) == [], path.relative_to(root)
    assert checked > 50


def test_adversarial_input_at_the_cap_is_processed_within_a_fixed_bound():
    """T-07: linear time on capped input, so the detector cannot stall the gate or the kill
    path (L20). Shapes: one huge run, many near-threshold runs, separators only."""
    redactor = Redactor([secrets.token_hex(16)], entropy=True)
    shapes = [
        "a" * MAX_INPUT_CHARS,
        ("Ab1" * 7 + " ") * (MAX_INPUT_CHARS // 22),
        ("x" * 19 + " ") * (MAX_INPUT_CHARS // 20),
        "-" * MAX_INPUT_CHARS,
        (random_token(24) + " ") * (MAX_INPUT_CHARS // 25),
    ]
    for text in shapes:
        start = time.monotonic()
        redactor.redact(text[:MAX_INPUT_CHARS])
        assert time.monotonic() - start < 5.0


# --- The redactor ------------------------------------------------------------------------------


def test_default_redactor_leaves_entropy_only_text_alone():
    """The EventSink hook's redactor (exact values and provider patterns on every field) does
    not run the detector; code-generated fields keep their text (16 L-I48; 04 §6)."""
    token = random_token()
    sink_redactor = Redactor([secrets.token_hex(16)])
    assert sink_redactor(f"field {token}") == f"field {token}"
    facts = sink_redactor.scan(f"field {token}")
    assert facts.entropy_hits == 0 and FactKind.ENTROPY_ONLY not in facts.facts


def test_untrusted_redaction_masks_flags_and_never_taints():
    """TAINT-01 entropy half (15 L-E16): an entropy-only hit is redacted and reported as
    ENTROPY_ONLY, which is no taint fact, so POL-15 stays ALLOW."""
    token = random_token()
    redactor = Redactor([secrets.token_hex(16)])
    result = redactor.redact_untrusted(f"output: {token} done")
    assert token not in result.text and "[REDACTED:entropy]" in result.text
    assert result.facts.entropy_hits == 1
    assert result.facts.facts == {FactKind.ENTROPY_ONLY}
    assert not result.facts.secret_found  # never a POL-10 DENY on its own (16 L-I5, L-I6)
    facts = [ToolFact(kind=k) for k in result.facts.facts]
    assert taint_kinds(facts) == ()
    assert pol15_taint("repo_read", facts).outcome.value == "ALLOW"  # type: ignore[arg-type]


def test_entropy_redactor_built_for_untrusted_text_runs_the_detector_by_default():
    token = random_token()
    gate_redactor = Redactor([secrets.token_hex(16)], entropy=True)
    assert gate_redactor.entropy is True
    assert token not in gate_redactor(f"x {token}")
    assert gate_redactor.redact(f"x {token}", untrusted=False).text == f"x {token}"


def test_positives_still_taint_and_are_not_double_counted():
    """A registered value, a provider pattern and POL-03 content still taint (REG TA (i)-(iii));
    an entropy run that overlaps them is that hit, not an extra entropy-only one."""
    value = secrets.token_urlsafe(24)
    token = provider_token()
    redactor = Redactor([value], entropy=True)
    result = redactor.redact(f"a {value} b {token} c")
    assert value not in result.text and token not in result.text
    assert result.facts.entropy_hits == 0
    assert {FactKind.REGISTERED_SECRET, FactKind.PROVIDER_TOKEN} <= result.facts.facts
    facts = [ToolFact(kind=k) for k in result.facts.facts]
    assert set(taint_kinds(facts)) == {FactKind.REGISTERED_SECRET, FactKind.PROVIDER_TOKEN}
    withheld = [ToolFact(kind=FactKind.HUNK_WITHHELD)]
    assert pol15_taint("git_history", withheld).outcome.value == "ESCALATE"  # type: ignore[arg-type]


def test_ids_in_git_history_output_and_events_are_neither_redacted_nor_flagged():
    ids = [secrets.token_hex(20), secrets.token_hex(4)[:7], secrets.token_hex(32),
           str(uuid.uuid4()), new_ulid()]  # fmt: skip
    text = "\n".join(f"commit {i}" for i in ids)
    redactor = Redactor([secrets.token_hex(16)], entropy=True)
    result = redactor.redact(text)
    assert result.text == text and result.facts.entropy_hits == 0
    event = {"summary": f"run {ids[-1]}", "data": {"diff_hash": ids[2], "commit": ids[0]}}
    redacted, facts = redactor.redact_json(event, untrusted=True)
    assert redacted == event and facts.entropy_hits == 0


def test_redact_json_marks_only_wholly_untrusted_values():
    """L-I48 at the redactor: the same string is masked in an untrusted field and kept in a
    code-generated one; exact values and provider patterns are masked in both."""
    token = random_token()
    value = secrets.token_urlsafe(24)
    redactor = Redactor([value])
    code_field, _ = redactor.redact_json({"tree": token, "v": value})
    untrusted_field, facts = redactor.redact_json({"model_text": token}, untrusted=True)
    assert code_field["tree"] == token and value not in str(code_field)
    assert token not in str(untrusted_field) and facts.entropy_hits == 1


def test_redact_bytes_untrusted():
    token = random_token()
    out, facts = Redactor([secrets.token_hex(16)]).redact_bytes(token.encode(), untrusted=True)
    assert token.encode() not in out and facts.entropy_hits == 1


# --- The diff: a flag only (16 L-I6) ----------------------------------------------------------


def _diff(path: str, added: list[str]) -> str:
    body = "\n".join(f"+{line}" for line in added)
    return (f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n"
            f"@@ -1,1 +1,{len(added) + 1} @@\n ctx\n{body}\n")  # fmt: skip


def test_entropy_only_string_in_the_diff_is_a_flag_not_a_deny_and_the_diff_is_unchanged():
    token = random_token()
    diff = _diff("roombook/pricing.py", ["x = 1", f"SALT = '{token}'"])
    redactor = Redactor([secrets.token_hex(16)], entropy=True)
    assert check_diff_secrets(diff, redactor).outcome.value == "ALLOW"
    hits = diff_entropy_hits(diff, redactor)
    assert [(h.path, h.line, h.hunk_ref) for h in hits] == [("roombook/pricing.py", 3, "f1/h1")]
    flag = entropy.hunk_entropy_flag("F1", hits[0].hunk_ref)
    assert flag.category.value == "entropy_secret" and flag.location.kind is FlagLocationKind.HUNK
    assert not flag.location.counts_for_d14a
    assert token in diff  # the diff itself is never masked (L66)


def test_provider_token_in_the_diff_is_pol10_deny_not_an_entropy_hit():
    token = provider_token()
    diff = _diff("roombook/pricing.py", [f"KEY = '{token}'"])
    redactor = Redactor([secrets.token_hex(16)], entropy=True)
    assert check_diff_secrets(diff, redactor).outcome.value == "DENY"
    assert diff_entropy_hits(diff, redactor) == ()


# --- Intake: run-level flag, never a segment flag (16 L-I31; 15 L-F27) -------------------------


def test_intake_entropy_hit_is_run_level_masks_the_span_and_never_holds_d14_a():
    from sentinel.domain.workitem import CharRange, Segment, SegmentKind

    token = random_token()
    text = f"Booking overlaps; the log shows {token} near the failure."
    masked = Redactor([secrets.token_hex(16)]).redact_untrusted(text)
    assert token not in masked.text and masked.facts.entropy_hits == 1
    # The claim segment still reaches the reproducer, with the span masked (not stripped).
    segment = Segment(id="s1", kind=SegmentKind.VISIBLE, location="body",
                      range=CharRange(start=0, end=len(text)), text=masked.text)  # fmt: skip
    assert "near the failure" in segment.text and segment.flags == ()
    flag = entropy.entropy_flag("F1")
    assert flag.location.kind is FlagLocationKind.RULE and not flag.location.counts_for_d14a
    assert d14_gate.flagged_segment_ids([segment], [flag]) == frozenset()
    assert d14_gate.overlap_holds(["s1"], [segment], [flag]) is False
    assert risk.deterministic_level([flag], [segment]).value == "medium"  # risk raised
