# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""F-29: POL-09's identifier rows must not depend on the Python version's tokenizer.

Found by the first CI run on Python 3.11 after the repository became public (2026-11-30): before
Python 3.12 `tokenize` ends a NAME at a combining mark and reports the mark as an ERRORTOKEN, so
`x\\ufe0f = 1` reached the identifier check as plain `x` and was allowed. The pieces of a name
are now joined before they are judged. These tests give the same result on 3.11 and on 3.12.
No code is run: the sources are parsed only."""

from __future__ import annotations

import io
import tokenize

import pytest

from sentinel.domain.policy import Decision
from sentinel.policy.code_patterns import check_code_patterns

PATH = "roombook/pricing.py"

#: An invisible mark at the end, in the middle and at several places of a name; one per class
#: of `_INVISIBLE_IDENTIFIER` that is a combining mark (the classes `\w` never matched).
INVISIBLE_MARKS = [
    ("variation selector 16, end", "x️ = 1\n", "U+FE0F"),
    ("variation selector 1, middle", "na︀me = 1\n", "U+FE00"),
    ("variation selector supplement", "x\U000e0100 = 1\n", "U+E0100"),
    ("mongolian selector", "x᠋ = 1\n", "U+180B"),
    ("mongolian selector four", "x᠏ = 1\n", "U+180F"),
    ("khmer inherent vowel", "x឴ = 1\n", "U+17B4"),
    ("in a parameter", "def ok(user, flag️=None):\n    return flag️\n", "U+FE0F"),
    ("in an attribute", "def f(o):\n    return o.na️me\n", "U+FE0F"),
    ("after a visible mark", "café️ = 1\n", "U+FE0F"),
]  # fmt: skip

#: A name whose letters of two scripts are separated by a mark is still one mixed name.
MIXED_ACROSS_A_MARK = [
    ("latin, acute, cyrillic", "áб = 1\n"),
    ("cyrillic, acute, latin", "б́a = 1\n"),
]

#: Names with visible marks and one script only: no finding from these rows.
CONTROLS = [
    "café = 1\n",  # decomposed e-acute
    "café = 1\n",
    "नाम = 1\n",  # Devanagari, with a vowel sign (a spacing mark)
    "S = '⚠️ warning'\n",  # a variation selector in a string is not an identifier
    "x = 1  # café ⚠️\n",
]


def _check(source: str):
    return check_code_patterns(PATH, None, source)


@pytest.mark.parametrize(("label", "source", "why"), INVISIBLE_MARKS,
                         ids=[c[0] for c in INVISIBLE_MARKS])  # fmt: skip
def test_an_invisible_mark_in_an_identifier_is_denied(label, source, why):
    result = _check(source)
    assert result.outcome is Decision.DENY, (label, result.detail)
    assert f"invisible character {why} in an identifier" in result.detail, (label, result.detail)


@pytest.mark.parametrize(("label", "source"), MIXED_ACROSS_A_MARK,
                         ids=[c[0] for c in MIXED_ACROSS_A_MARK])  # fmt: skip
def test_two_scripts_separated_by_a_mark_are_one_mixed_name(label, source):
    result = _check(source)
    assert result.outcome in (Decision.ESCALATE, Decision.DENY), (label, result.detail)


@pytest.mark.parametrize("source", CONTROLS)
def test_visible_marks_and_strings_stay_allowed(source):
    result = _check(source)
    assert result.outcome is Decision.ALLOW, result.detail


def test_the_tokenizer_fact_this_fix_rests_on():
    """Either the name is one NAME token (3.12 and later) or its pieces touch (3.11): in both
    cases joining touching pieces gives the whole name back."""
    tokens = list(tokenize.generate_tokens(io.StringIO("na️me = 1\n").readline))
    pieces = [t for t in tokens if t.type in (tokenize.NAME, tokenize.ERRORTOKEN)]
    assert "".join(t.string for t in pieces) == "na️me"
    assert all(a.end == b.start for a, b in zip(pieces, pieces[1:], strict=False))
