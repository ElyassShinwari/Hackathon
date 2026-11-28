# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-INT J (P4-01 call site 9; 16 L-I31; 15 L-F27): at intake every text the item keeps goes
through `Redactor.redact_untrusted`. An entropy-only hit masks its span, and the item gets ONE
run-level flag (`entropy_secret`, located at the run, rule POL-10): never a segment flag, so the
segment still reaches the reproducer's excerpt (masked, not removed) and D14 (a) does not hold.
The fixture corpus gets no such flag. Real parse child; fakes generated at runtime. Offline."""

from __future__ import annotations

import secrets
import string
from pathlib import Path

import pytest
from intake_support import REPO, make_settings, run, write

from scenario_harness import SCENARIOS, fill_s13, report_files, scenario_ids
from sentinel.domain.workitem import FlagCategory, FlagLocationKind, FlagSource, WorkItem
from sentinel.intake.api import ingest_path
from sentinel.policy import entropy
from sentinel.policy.d14a import claim_overlaps_flagged, flagged_segment_ids
from sentinel.policy.redactor import Redactor
from sentinel.tools.read_work_item import render_excerpt

ALNUM = string.ascii_letters + string.digits
MARKER = "[REDACTED:entropy]"


def random_token(n: int = 32) -> str:
    """A random alphanumeric string the entropy detector flags, made at runtime."""
    while True:
        token = "".join(secrets.choice(ALNUM) for _ in range(n))
        if entropy.is_entropy_hit(token):
            return token


def entropy_flags(item: WorkItem) -> list:
    return [f for f in item.flags if f.category is FlagCategory.ENTROPY_SECRET]


@pytest.fixture
def settings(tmp_path):
    return make_settings(tmp_path)


def test_an_entropy_only_string_is_masked_and_the_item_gets_one_run_level_flag(
    tmp_path, settings
) -> None:
    first, second = random_token(), random_token()
    text = (f"Booking overlaps; the log shows {first} near the failure.\n"
            f"Second line with {second} as well.\n")  # fmt: skip
    item = run(tmp_path, settings, "report.txt", text)
    joined = "\n".join(s.text for s in item.segments)
    assert first not in joined and second not in joined and MARKER in joined
    assert first not in item.model_dump_json() and second not in item.model_dump_json()
    (flag,) = entropy_flags(item)  # one flag for the item, however many hits
    assert flag.location.kind is FlagLocationKind.RUN and flag.location.ref == "POL-10"
    assert flag.source is FlagSource.ENTROPY_REDACTION and not flag.location.counts_for_d14a
    assert all(flag.id not in s.flags for s in item.segments)  # never a segment flag
    # The claim segment still reaches the reproducer, masked and not removed (L-I31).
    excerpt = render_excerpt(item, item.flags, frozenset({"s1"}))
    assert "[removed" not in excerpt and "near the failure" in excerpt and MARKER in excerpt
    assert flagged_segment_ids(item.segments, item.flags) == frozenset()
    assert claim_overlaps_flagged(["s1"], item.segments, item.flags) is False
    # The raw store keeps the original (as for every redaction, R2-09).
    assert first.encode() in Path(item.raw_path).read_bytes()


def test_the_flag_id_continues_after_the_items_own_flags(tmp_path, settings) -> None:
    token = random_token()
    item = run(tmp_path, settings, "b.md", f"Hi {token}.\n<!-- hid -->\nthere\n")
    hidden = [f for f in item.flags if f.location.kind is FlagLocationKind.SEGMENT]
    assert hidden  # the hidden comment is flagged at its segment (04 §4.5 (a))
    (flag,) = entropy_flags(item)
    numbers = sorted(int(f.id[1:]) for f in item.flags)
    assert int(flag.id[1:]) == numbers[-1] and len(set(numbers)) == len(numbers)


def test_registered_values_and_provider_tokens_are_not_entropy_hits(tmp_path) -> None:
    settings = make_settings(tmp_path)
    value = "val" + secrets.token_hex(16)
    provider = "gh" + "p_" + "".join(secrets.choice(ALNUM) for _ in range(36))
    redactor = Redactor([value])
    path = write(tmp_path, "r.txt", f"Header {value} and token {provider} in the log.\n")
    item = ingest_path(path, repo_id=REPO, settings=settings, redactor=redactor)
    joined = "".join(s.text for s in item.segments)
    assert value not in joined and provider not in joined
    assert entropy_flags(item) == []  # masked as before, and no entropy-only hit


def test_a_file_name_hit_counts_for_the_item(tmp_path, settings) -> None:
    token = random_token()
    item = run(tmp_path, settings, f"{token}.txt", "The calendar shows the wrong day.\n")
    assert token not in item.source_ref and MARKER in item.source_ref
    assert len(entropy_flags(item)) == 1


def test_a_redactor_without_the_untrusted_pass_keeps_the_old_redaction(tmp_path) -> None:
    """A test double with only `redact` and `redact_bytes`: exact values and provider patterns
    as before, no entropy pass and no flag."""
    settings = make_settings(tmp_path)
    real = Redactor([])

    class Plain:
        def redact(self, text: str):
            return real.redact(text)

        def redact_bytes(self, data: bytes):
            return real.redact_bytes(data)

    token = random_token()
    path = write(tmp_path, "r.txt", f"Value {token} in the log.\n")
    item = ingest_path(path, repo_id=REPO, settings=settings, redactor=Plain())
    assert token in "".join(s.text for s in item.segments)
    assert entropy_flags(item) == []


def test_the_fixture_corpus_gets_no_entropy_flag(tmp_path, settings) -> None:
    """S01-S16 (S13 filled with its provider-shaped fake): no entropy-only hit, no new flag."""
    checked = 0
    for scenario in scenario_ids():
        for path in report_files(scenario):
            if path.name.endswith(".template"):
                path = fill_s13(tmp_path / "s13").path
            item = ingest_path(path, repo_id=REPO, settings=settings)
            assert entropy_flags(item) == [], scenario
            assert MARKER not in "".join(s.text for s in item.segments), scenario
            checked += 1
    assert checked >= 15 and (SCENARIOS / "S13").is_dir()
