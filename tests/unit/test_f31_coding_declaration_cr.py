# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""F-31: a coding declaration behind a bare carriage return.

Found by the independent review of F-29 (2026-11-30). Python's compiler ends a line at a bare
carriage return as well as at a line feed; `tokenize.detect_encoding` only at a line feed. A file
that starts `\\r# coding: utf-7\\n` is therefore decoded as UTF-7 by Python, while the two checks
that refuse a non-UTF-8 declaration (POL-09's R2-10 and the V6 views' M4) found no declaration
and read the text as UTF-8: an import written in UTF-7 was hidden from both. Both now look for
the declaration with every line end as a line feed. No code is run here: sources are compiled
to a tree or parsed only."""

from __future__ import annotations

import ast

import pytest

from sentinel.domain.policy import Decision
from sentinel.orchestrator.v6_views import FileText, ViewUnavailable, build_views
from sentinel.policy.code_patterns import check_code_patterns

BASE = "def price(n):\n    return n * 2\n"
#: In UTF-7 `+ACI-` is a double quote: the string ends early and an import follows.
HIDDEN_UTF7 = 'x = "+ACI-; import subprocess; y = subprocess.run; z = +ACI-"\n'
#: Under `unicode_escape` the text `\\x0a` is a line feed: the comment ends and an import follows.
HIDDEN_ESCAPE = "# \\x0aimport socket\\x0a\n"

#: (label, the lines before the hidden line, the hidden line, the module it imports). Each
#: puts the declaration in the first two lines as the compiler counts them, behind a carriage
#: return. Three of the four were let through before the fix; the second row ("after a comment
#: and a carriage return") was refused before it as well and is kept as a neighbouring case.
HEADERS = [
    ("carriage return first", "\r# coding: utf-7\n", HIDDEN_UTF7, "subprocess"),
    ("after a comment and a carriage return", "#!/usr/bin/env python3\r# coding: utf-7\n",
     HIDDEN_UTF7, "subprocess"),
    ("carriage returns only", "\r# coding: utf-7\r", HIDDEN_UTF7, "subprocess"),
    ("another hiding codec", "\r# coding: unicode_escape\n", HIDDEN_ESCAPE, "socket"),
]  # fmt: skip
IDS = [h[0] for h in HEADERS]


def _imports(tree: ast.AST) -> set[str]:
    return {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
            for alias in node.names}  # fmt: skip


@pytest.mark.parametrize(("label", "header", "hidden", "module"), HEADERS, ids=IDS)
def test_python_honours_the_declaration_behind_a_carriage_return(label, header, hidden, module):
    """The fact the fix rests on: compiled from its bytes, the file holds the import; read as
    text, as both checks read it, it holds none."""
    source = header + hidden + BASE
    from_bytes = compile(source.encode("utf-8"), "pricing.py", "exec", flags=ast.PyCF_ONLY_AST)
    assert _imports(from_bytes) == {module}, label
    assert _imports(ast.parse(source)) == set(), label


@pytest.mark.parametrize(("label", "header", "hidden", "module"), HEADERS, ids=IDS)
def test_pol09_refuses_the_declaration(label, header, hidden, module):
    result = check_code_patterns("roombook/pricing.py", BASE, header + hidden + BASE)
    assert result.outcome is Decision.DENY, (label, result.detail)
    assert "coding declaration" in result.detail, (label, result.detail)


@pytest.mark.parametrize(("label", "header", "hidden", "module"), HEADERS, ids=IDS)
def test_the_v6_views_refuse_the_declaration(label, header, hidden, module):
    new = (header + hidden + BASE).encode("utf-8")
    with pytest.raises(ViewUnavailable) as refused:
        build_views([FileText("roombook/pricing.py", BASE.encode("utf-8"), new)])
    assert refused.value.reason == "non_utf8_coding_declaration", label


def test_the_same_files_without_the_carriage_return_were_refused_before():
    """The control: the declaration on a line of its own was always refused by both."""
    source = "# coding: utf-7\n" + HIDDEN_UTF7 + BASE
    assert check_code_patterns("roombook/pricing.py", BASE, source).outcome is Decision.DENY
    with pytest.raises(ViewUnavailable):
        build_views([FileText("roombook/pricing.py", BASE.encode("utf-8"), source.encode())])


@pytest.mark.parametrize("header", [
    "# coding: utf-8\r\n",  # a UTF-8 declaration with Windows line ends
    "\r# coding: utf-8\n",
    "x = 0\r\ny = 0\r\n# coding: utf-7\r\n",  # third line: no declaration for Python either
    "S = '# coding: utf-7'\r\n",  # the words inside a string
    # The compiler's third line. Before the fix both checks refused this one wrongly, because
    # `detect_encoding` read the three lines as two.
    "# c\r\r# coding: utf-7\n",
])  # fmt: skip
def test_what_python_reads_as_utf8_stays_allowed(header):
    source = header + BASE + "z = 1\n"
    compiled = compile(source.encode("utf-8"), "pricing.py", "exec", flags=ast.PyCF_ONLY_AST)
    assert ast.dump(compiled) == ast.dump(ast.parse(source))  # Python reads it as UTF-8
    assert check_code_patterns("roombook/pricing.py", BASE, source).outcome is Decision.ALLOW
    build_views([FileText("roombook/pricing.py", BASE.encode("utf-8"), source.encode("utf-8"))])
