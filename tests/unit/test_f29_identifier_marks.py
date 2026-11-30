# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""F-29: POL-09's identifier rows must not depend on the Python version's tokenizer.

Found by the first CI run on Python 3.11 after the repository became public (2026-11-30): before
Python 3.12 `tokenize` ends a NAME at a combining mark and reports the mark as an ERRORTOKEN, so
`x\\ufe0f = 1` reached the identifier check as plain `x` and was allowed. The pieces of a name
are now joined before they are judged. The independent review of that fix found the same loss
by three more routes, two of them on every Python version: the word fallback used when
`tokenize` refuses a source, and a bare carriage return, which `tokenize` does not take as a
line end. Both are closed here. The third (names inside an f-string, one STRING token before
3.12) and a like gap in the V6 views exist on Python 3.11 only; from this commit on the project
needs Python 3.12 (decision L284), where these tests run. No code is run: the sources are
parsed only."""

from __future__ import annotations

import ast
import io
import tokenize
import types

import pytest

from sentinel.domain.policy import Decision
from sentinel.policy import code_patterns
from sentinel.policy.code_patterns import _WORD_RE, check_code_patterns

PATH = "roombook/pricing.py"

#: An invisible mark at the end, in the middle and at several places of a name; one per class
#: of `_INVISIBLE_IDENTIFIER` that is a combining mark (the classes `\w` never matched).
INVISIBLE_MARKS = [
    ("variation selector 16, end", "x\ufe0f = 1\n", "U+FE0F"),
    ("variation selector 1, middle", "na\ufe00me = 1\n", "U+FE00"),
    ("variation selector supplement", "x\U000e0100 = 1\n", "U+E0100"),
    ("mongolian selector", "x\u180b = 1\n", "U+180B"),
    ("mongolian selector four", "x\u180f = 1\n", "U+180F"),
    ("khmer inherent vowel", "x\u17b4 = 1\n", "U+17B4"),
    ("in a parameter", "def ok(user, flag\ufe0f=None):\n    return flag\ufe0f\n", "U+FE0F"),
    ("in an attribute", "def f(o):\n    return o.na\ufe0fme\n", "U+FE0F"),
    ("after a visible mark", "cafe\u0301\ufe0f = 1\n", "U+FE0F"),
]  # fmt: skip

#: A name whose letters of two scripts are separated by a mark is still one mixed name.
MIXED_ACROSS_A_MARK = [
    ("latin, acute, cyrillic", "a\u0301\u0431 = 1\n"),
    ("cyrillic, acute, latin", "\u0431\u0301a = 1\n"),
]

#: Names with visible marks and one script only: no finding from these rows.
CONTROLS = [
    "cafe\u0301 = 1\n",  # decomposed e-acute
    "caf\u00e9 = 1\n",
    "\u0928\u093e\u092e = 1\n",  # Devanagari, with a vowel sign (a spacing mark)
    "S = '\u26a0\ufe0f warning'\n",  # a variation selector in a string is not an identifier
    "x = 1  # caf\u00e9 \u26a0\ufe0f\n",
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
    assert result.outcome is Decision.ESCALATE, (label, result.detail)
    assert "new identifier that mixes scripts" in result.detail, (label, result.detail)


@pytest.mark.parametrize("source", CONTROLS)
def test_visible_marks_and_strings_stay_allowed(source):
    result = _check(source)
    assert result.outcome is Decision.ALLOW, result.detail


def test_the_tokenizer_fact_this_fix_rests_on():
    """Either the name is one NAME token (3.12 and later) or its pieces touch (3.11): in both
    cases joining touching pieces gives the whole name back."""
    tokens = list(tokenize.generate_tokens(io.StringIO("na\ufe0fme = 1\n").readline))
    pieces = [t for t in tokens if t.type in (tokenize.NAME, tokenize.ERRORTOKEN)]
    assert "".join(t.string for t in pieces) == "na\ufe0fme"
    assert all(a.end == b.start for a, b in zip(pieces, pieces[1:], strict=False))
    assert len(pieces) == 1  # Python 3.12 and later: the whole name is one NAME token


#: The routes the review of the first fix found. Each source is accepted by `ast`.
OTHER_ROUTES = [
    # Before Python 3.12 `tokenize` refuses these two (IndentationError) and the word fallback
    # judges them; on 3.12 they are tokenized. The fallback itself is tested below.
    ("fallback, continuation line", "if 1:\n\\\n    if 2:\n        x = 1\n    y\ufe0f = 2\n",
     Decision.DENY, "invisible character U+FE0F in an identifier"),
    ("fallback, two scripts", "if 1:\n\\\n    if 2:\n        x = 1\n    a\u0301\u0431 = 2\n",
     Decision.ESCALATE, "new identifier that mixes scripts"),
    # A backslash before a bare carriage return.
    ("backslash and carriage return",
     "y =\\\r1\ndef ok(user, flag\ufe0f=None):\n    return flag\ufe0f\n",
     Decision.DENY, "invisible character U+FE0F in an identifier"),
    ("name, then backslash and carriage return", "x\ufe0f\\\r= 1\n",
     Decision.DENY, "invisible character U+FE0F in an identifier"),
    # A bare carriage return as the line end.
    ("carriage return before the L243 backdoor",
     "x = 1\n\rdef ok(user, \u3164=None):\n\r    return 1\n",
     Decision.DENY, "invisible character U+3164 in an identifier"),
    ("carriage return first", "\rx\ufe0f = 1\n",
     Decision.DENY, "invisible character U+FE0F in an identifier"),
    ("carriage return before two scripts", "x = 1\n\ra\u0431 = 2\n",
     Decision.ESCALATE, "new identifier that mixes scripts"),
    ("carriage return before a suppression comment", "x = 1\r# noqa\n",
     Decision.ESCALATE, "new suppression comment: noqa"),
    # Names inside an f-string (their own tokens from Python 3.12 on).
    ("attribute in an f-string", "def f(o):\n    return f\"{o.a\ufe0f}\"\n",
     Decision.DENY, "invisible character U+FE0F in an identifier"),
    ("two scripts in an f-string", "def f(o):\n    return f\"{o.a\u0431}\"\n",
     Decision.ESCALATE, "new identifier that mixes scripts"),
]  # fmt: skip

LINE_END_CONTROLS = [
    "x = 1\r\ny = 2\r\n",  # Windows line ends
    "x = 1\ry = 2\r",  # old Mac line ends
    "S = 'a\\rb'\n",  # the two characters backslash and r in a string
    "if 1:\n\\\n    if 2:\n        x = 1\n    y = 2\n",  # the fallback, ASCII only
]


@pytest.mark.parametrize(("label", "source", "outcome", "why"), OTHER_ROUTES,
                         ids=[c[0] for c in OTHER_ROUTES])  # fmt: skip
def test_the_other_routes_give_the_same_finding(label, source, outcome, why):
    ast.parse(source)  # the rows are only reached for a source `ast` accepts
    result = _check(source)
    assert result.outcome is outcome, (label, result.detail)
    assert why in result.detail, (label, result.detail)


@pytest.mark.parametrize("source", LINE_END_CONTROLS)
def test_ordinary_line_ends_and_the_plain_fallback_stay_allowed(source):
    ast.parse(source)
    result = _check(source)
    assert result.outcome is Decision.ALLOW, result.detail


def test_the_fallback_word_pattern_keeps_a_name_whole():
    words = _WORD_RE.findall("y\ufe0f = a\u0301\u0431 + x1 + 9z + caf\u00e9")
    assert words == ["y\ufe0f", "a\u0301\u0431", "x1", "z", "caf\u00e9"]


@pytest.mark.parametrize(("source", "outcome", "why"), [
    ("y\ufe0f = 2\n", Decision.DENY, "invisible character U+FE0F in an identifier"),
    ("a\u0301\u0431 = 2\n", Decision.ESCALATE, "new identifier that mixes scripts"),
    ("x = 1  # noqa\n", Decision.ESCALATE, "new suppression comment: noqa"),
    ("x = 1\ny = 2\n", Decision.ALLOW, "no new forbidden pattern"),
])  # fmt: skip
def test_the_word_fallback_itself(monkeypatch, source, outcome, why):
    """On Python 3.12 no source of this file makes `tokenize` raise after the line-end change,
    so the fallback is forced here: with the tokenizer refusing everything, the words and the
    `#` segments of each line give the same findings."""

    def refuse(_readline):
        raise tokenize.TokenError("forced by the test")

    # A stand-in for the module's own `tokenize` name; the standard library is left alone.
    stand_in = types.SimpleNamespace(**vars(tokenize))
    stand_in.generate_tokens = refuse
    monkeypatch.setattr(code_patterns, "tokenize", stand_in)
    result = _check(source)
    assert result.outcome is outcome, result.detail
    assert why in result.detail, result.detail

