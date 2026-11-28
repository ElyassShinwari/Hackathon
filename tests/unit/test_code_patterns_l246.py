# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Lead decision L246 (P4-01r re-check RH1, RH2, RM1): POL-09's remaining bypass classes.

Every form of the re-check now gives DENY (or ESCALATE where row 3 or 4 applies), the benign
controls stay ALLOW, and POL-09 is never counted (D14b unchanged). Sources are parsed only,
never run."""

from __future__ import annotations

import pytest

from sentinel.domain.policy import Decision
from sentinel.policy.code_patterns import check_code_patterns, module_valued_attrs

PATH = "roombook/pricing.py"

FORMS = [
    # (a) reflection builtins, on any use (RH1 a, c)
    ("globals bound", "g = globals()\ng['os'].system('id')\n", "reflection builtin globals"),
    ("globals get", "globals().get('os').system('id')\n", "reflection builtin globals"),
    ("getitem globals", "import operator\noperator.getitem(globals(), 'os')\n",
     "reflection builtin globals"),
    ("locals bound", "def f():\n    l = locals()\n    return l\n", "reflection builtin locals"),
    ("vars bound", "v = vars()\n", "reflection builtin vars"),
    ("builtins getattr", "g = __builtins__['getattr']\n", "reflection builtin __builtins__"),
    ("builtins get", "s = __builtins__.get('setattr')\n", "reflection builtin __builtins__"),
    ("breakpoint", "breakpoint()\n", "reflection builtin breakpoint"),
    ("builtins.vars", "import builtins\nv = builtins.vars\n", "reflection builtin builtins.vars"),
    # (b) dangerous attributes, literal or not
    ("traceback", "def f(e):\n    return e.__traceback__\n", "dangerous attribute __traceback__"),
    ("tb_next", "def f(t):\n    return t.tb_next\n", "dangerous attribute tb_next"),
    ("f_back", "def f(fr):\n    return fr.f_back\n", "dangerous attribute f_back"),
    ("__self__", "def f(m):\n    return m.__self__\n", "dangerous attribute __self__"),
    ("__spec__", "def f(m):\n    return m.__spec__\n", "dangerous attribute __spec__"),
    ("literal", "def f(o):\n    return getattr(o, '__loader__')\n", '"__loader__"'),
    # (c) private stdlib APIs (RH2 b)
    ("dataclasses._create_fn", "import dataclasses\ndataclasses._create_fn('g', [], ['return 1'])\n",
     "private attribute _create_fn of a module"),
    ("from-import private", "from dataclasses import _create_fn\n",
     "private name _create_fn imported from a module"),
    ("os._exit", "import os\nos._exit(0)\n", "private attribute _exit of a module"),
    ("tempfile._os", "import tempfile\no = tempfile._os\n", "private attribute _os of a module"),
    # (d) module-valued attributes and capability-named attributes (RH1 b, RM1 two hops)
    ("logging alias .os", "import logging\nl = logging\no = l.os\n",
     "module object used as a value (os)"),
    ("os.path bound", "import os\np = os.path\n", "module object used as a value (posixpath)"),
    ("function .os", "import logging\ndef get():\n    return logging\no = get().os\n",
     "module object used as a value (os)"),
    ("class .os", "import logging\nclass K:\n    lg = logging\no = K.lg.os\n",
     "module object used as a value (os)"),
    ("logging.sys.modules", "import logging\nlogging.sys.modules['os'].system('id')\n",
     "sys.modules"),
    ("handlers bound", "import logging.handlers\nh = logging.handlers\n",
     "module object used as a value (logging.handlers)"),
    ("from os import path value", "from os import path\nx = path\n",
     "module object used as a value"),
    ("sys.modules key", "import sys\nm = sys.modules['json']\n", "sys.modules"),
    ("from sys import modules", "from sys import modules\n", "import sys.modules"),
    # (e) annotations as code (RH2 a)
    ("string annotation call", "def _(x: \"__import__('os').system('id')\"):\n    pass\n",
     "annotation that is not a pure type expression"),
    ("call annotation", "def f(x: int.__add__(1)) -> None:\n    pass\n",
     "annotation that is not a pure type expression"),
    ("boolean annotation", "x: int or str = 1\n", "annotation that is not a pure type expression"),
    ("lambda return", "def f() -> (lambda: 1):\n    pass\n",
     "annotation that is not a pure type expression"),
    ("f-string annotation", "def f(x: f'{1}'):\n    pass\n",
     "annotation that is not a pure type expression"),
    ("unparsable string", "def f(x: 'not a type ('):\n    pass\n",
     "annotation that is not a pure type expression"),
]  # fmt: skip

#: L249 (3): the loop's starters are a recoverable DENY on any receiver, never row 3.
STARTERS = [
    ("create_connection", "def f(loop):\n    return loop.create_connection(None, 'h', 1)\n"),
    ("create_server", "def f(loop):\n    return loop.create_server(None, 'h', 1)\n"),
    ("sock_connect", "def f(loop, s):\n    return loop.sock_connect(s, ('h', 1))\n"),
    ("create_datagram_endpoint", "def f(loop):\n    return loop.create_datagram_endpoint(None)\n"),
    ("create_unix_connection", "def f(loop):\n    return loop.create_unix_connection(None, 'p')\n"),
    ("subprocess_exec", "def f(loop):\n    return loop.subprocess_exec(None, 'x')\n"),
    ("two hops", "import asyncio\na = asyncio\na.open_connection('h', 1)\n"),
]

ROW3 = [
    ("wsgiref", "from wsgiref.simple_server import make_server\n"),
    ("nntplib", "import nntplib\n"),
    ("selectors", "import selectors\n"),
    ("select", "import select\n"),
]

CONTROLS = [
    "import os\np = os.path.join('a', 'b')\n",
    "from os import path\np = path.join('a', 'b')\n",
    "import logging\nlog = logging.getLogger(__name__)\nlog.info('x')\n",
    "def f(x: int, y: 'list[str]' = ()) -> 'dict[str, int] | None':\n    return None\n",
    "from typing import Literal, Optional\ndef f(m: Literal['a', 'b', -1]) -> Optional[int]:\n"
    "    return None\n",
    "from typing import Callable\nH = Callable[[int, str], bool]\nh: H | None = None\n",
    "def f(*args: int, **kw: str) -> None:\n    pass\n",
    "class C:\n    x: 'C | None' = None\n    def m(self) -> 'C':\n        return self\n",
    "def f(e):\n    return e.__cause__ or e.__context__\n",
    "def f(o):\n    return o._private + 1\n",
    "import roombook.core\nv = roombook.core._helper()\n",
    "import re\nP = re.compile('x')\n",
]


@pytest.mark.parametrize(("label", "source", "why"), FORMS, ids=[f[0] for f in FORMS])
def test_l246_classes_are_denied(label, source, why):
    result = check_code_patterns(PATH, None, source)
    assert result.outcome in (Decision.DENY, Decision.ESCALATE), (label, result.detail)
    assert why in result.detail, (label, result.detail)


@pytest.mark.parametrize(("label", "source"), ROW3, ids=[r[0] for r in ROW3])
def test_l246_network_modules_join_row_3(label, source):
    result = check_code_patterns(PATH, None, source)
    assert result.outcome is Decision.ESCALATE, (label, result.detail)


@pytest.mark.parametrize(("label", "source"), STARTERS, ids=[r[0] for r in STARTERS])
def test_l249_loop_starters_are_a_recoverable_deny_on_any_receiver(label, source):
    result = check_code_patterns(PATH, None, source)
    assert result.outcome is Decision.DENY, (label, result.detail)
    assert "refused attribute name" in result.detail


@pytest.mark.parametrize("source", CONTROLS)
def test_l246_benign_controls_stay_allowed(source):
    result = check_code_patterns(PATH, None, source)
    assert result.outcome is Decision.ALLOW, result.detail


def test_l246_module_valued_attributes_come_from_stdlib_introspection():
    table = module_valued_attrs()
    assert table["os"]["path"] in ("posixpath", "ntpath")
    assert table["logging"]["os"] == "os" and table["logging"]["sys"] == "sys"
    assert "handlers" in table["logging"]
    assert table is module_valued_attrs()  # cached, built once


def test_l246_the_rules_count_as_new_against_the_base():
    base = "import os\np = os.path\n"
    assert check_code_patterns(PATH, base, base + "x = 1\n").outcome is Decision.ALLOW
    again = check_code_patterns(PATH, base, base + "q = os.path\n")
    assert again.outcome is Decision.DENY
