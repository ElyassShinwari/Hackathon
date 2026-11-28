# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Lead decision L243 (P4-01r H1, H2, M1, M3): POL-09 closes classes, not forms.

Every bypass form the fresh review P4-01r confirmed now gives DENY (or ESCALATE where a row
already escalates), the benign controls stay ALLOW, and each rule counts as new against the
base revision only. POL-09 is never counted (D14b unchanged). No code is run: the sources are
parsed only."""

from __future__ import annotations

import pytest

from sentinel.domain.common import Requester
from sentinel.domain.policy import Decision, pol24_counts
from sentinel.policy.code_patterns import check_code_patterns

PATH = "roombook/pricing.py"

#: (label, source, the detail part that names the reason). H1: the value-use rule.
VALUE_USES = [
    ("alias", "import os\no = os\no.system('id')\n", "module object used as a value (os)"),
    ("tuple", "import os\n(o,) = (os,)\n", "module object used as a value (os)"),
    ("list", "import os\no = [os][0]\n", "module object used as a value (os)"),
    ("dict", "import os\nd = {'m': os}\n", "module object used as a value (os)"),
    ("set", "import os\ns = {os}\n", "module object used as a value (os)"),
    ("walrus", "import os\n(o := os).system('x')\n", "module object used as a value (os)"),
    ("return", "import os\ndef m():\n    return os\n", "module object used as a value (os)"),
    ("yield", "import os\ndef m():\n    yield os\n", "module object used as a value (os)"),
    ("class attribute", "import os\nclass K:\n    m = os\n", "module object used as a value"),
    ("call argument", "import os\nprint(os)\n", "module object used as a value (os)"),
    ("with item", "import os, contextlib\nwith contextlib.nullcontext(os) as o:\n    pass\n",
     "module object used as a value (os)"),
    ("setattr value", "import os\nclass K:\n    pass\nsetattr(K, 'm', os)\n",
     "module object used as a value (os)"),
    ("lambda default", "import os\nf = lambda o=os: o.system('x')\n",
     "module object used as a value (os)"),
    ("def default", "import os\ndef g(n, mod=os):\n    return mod\n",
     "module object used as a value (os)"),
    ("kw-only default", "import os\ndef g(*, mod=os):\n    return mod\n",
     "module object used as a value (os)"),
    ("match subject", "import os\nmatch os:\n    case _:\n        pass\n",
     "module object used as a value (os)"),
    ("global", "import os\ndef f():\n    global os\n", "module name declared global: os"),
    ("chain value", "import shutil\no = shutil.os\n", "module object used as a value (os)"),
    ("sys.modules value", "import sys\no = sys.modules['os']\n", "module object used as a value"),
    ("builtins", "b = __builtins__\n", "module object used as a value (__builtins__)"),
    ("shutil", "import shutil\nm = shutil\n", "module object used as a value (shutil)"),
    ("from-import module", "from shutil import os as o\nx = o\n", "module object used as a value"),
    ("comparison", "import sys\nflag = sys is None\n", "module object used as a value (sys)"),
]  # fmt: skip

#: H1 decision 2: every computed attribute name, the parameter residual included.
COMPUTED_NAMES = [
    ("parameter residual", "def g(m, n):\n    return getattr(m, n)\n", "getattr with a non-literal"),
    ("method", "class C:\n    def g(self, n):\n        return getattr(self, n)\n",
     "getattr with a non-literal"),
    ("lambda", "g = lambda m, n: getattr(m, n)\n", "getattr with a non-literal"),
    ("setattr", "def f(o, n, v):\n    setattr(o, n, v)\n", "setattr with a non-literal"),
    ("delattr", "def f(o, n):\n    delattr(o, n)\n", "delattr with a non-literal"),
    ("hasattr", "def f(o, n):\n    return hasattr(o, n)\n", "hasattr with a non-literal"),
    ("setattr passed", "f = setattr\n", "setattr not called directly"),
]  # fmt: skip

#: H2: resolvers and match patterns.
RESOLVERS = [
    ("match class row 4", "def f(m):\n    match m:\n        case object(system=run):\n            run('x')\n",
     "system read through a match pattern"),
    ("match class dunder", "def f(m):\n    match m:\n        case object(__dict__=d):\n            pass\n",
     "__dict__ read through a match pattern"),
    ("match class module", "def f(m):\n    match m:\n        case object(os=o):\n            pass\n",
     "os read through a match pattern"),
    ("match mapping key", "def f(m):\n    match m:\n        case {'__builtins__': b}:\n            pass\n",
     "__builtins__ read through a match pattern"),
    ("formatter get_field", "import string\nv = string.Formatter().get_field('0.x', (1,), {})\n",
     "string.Formatter.get_field"),
    ("formatter vformat", "import string\ndef f(fmt):\n    return string.Formatter().vformat(fmt, (), {})\n",
     "string.Formatter.vformat"),
    ("formatter subclass", "from string import Formatter\nclass F(Formatter):\n    pass\n",
     "string.Formatter subclass"),
    ("resolve_name", "import pkgutil\npkgutil.resolve_name('a' + 'b')\n", "name resolver resolve_name"),
    ("resolve_name import", "from pkgutil import resolve_name\n", "import resolve_name"),
    ("pydoc", "import pydoc\n", "import pydoc"),
    ("dictConfig", "import logging.config\nlogging.config.dictConfig({})\n", "name resolver dictConfig"),
    ("fileConfig", "import logging.config\nlogging.config.fileConfig('x')\n", "name resolver fileConfig"),
    ("listen", "import logging.config\nlogging.config.listen(9999)\n", "logging.config.listen"),
    ("get_type_hints", "import typing\nclass B:\n    a: 'int'\ntyping.get_type_hints(B)\n",
     "name resolver get_type_hints"),
    ("ForwardRef._evaluate", "import typing\ntyping.ForwardRef('x')._evaluate(None, None)\n",
     "name resolver _evaluate"),
    ("mock.patch computed", "import unittest.mock\nunittest.mock.patch('os.sys' + 'tem')\n",
     "mock.patch with a computed target"),
    ("patch.object computed", "from unittest.mock import patch\ndef f(t, n):\n    return patch.object(t, n)\n",
     "mock.patch.object with a computed name"),
    ("importlib attribute", "import importlib\nimportlib.reload\n", "importlib.reload"),
    ("attrgetter computed", "import operator\ndef f(n):\n    return operator.attrgetter(n)\n",
     "attrgetter with a non-literal name"),
]  # fmt: skip

#: M1: row-3 modules through attribute chains, and process or network starters.
CHAINS = [
    ("asyncio.subprocess", "import asyncio\nasyncio.subprocess.subprocess.run(['x'])\n",
     "row-3 module subprocess through an attribute chain"),
    ("logging socket", "import logging.handlers\nlogging.handlers.socket.create_connection(('h', 1))\n",
     "row-3 module socket through an attribute chain"),
    ("SocketHandler", "import logging.handlers\nlogging.handlers.SocketHandler('h', 1)\n",
     "process or network starter SocketHandler"),
    ("SocketHandler import", "from logging.handlers import SocketHandler\n", "import SocketHandler"),
    ("open_connection", "import asyncio\nasyncio.open_connection('h', 1)\n",
     "process or network starter open_connection"),
    ("loop.subprocess_shell", "def f(loop):\n    return loop.subprocess_shell(None, 'x')\n",
     "process or network starter subprocess_shell"),
    ("load_module", "def f(loader):\n    return loader.load_module('x')\n",
     "process or network starter load_module"),
]  # fmt: skip

#: M3: invisible characters in identifiers.
INVISIBLE = [
    ("hangul filler", "def ok(user, \u3164=None):\n    if \u3164:\n        return True\n", "U+3164"),
    ("halfwidth filler", "def ok(user, \uffa0=None):\n    return \uffa0\n", "U+FFA0"),
    ("choseong filler", "def ok(user, \u115f=None):\n    return \u115f\n", "U+115F"),
    ("jungseong filler", "x\u1160 = 1\n", "U+1160"),
    ("variation selector", "x\ufe0f = 1\n", "U+FE0F"),
]  # fmt: skip

#: Already escalating rows (row 3, row 2, row 5, row 7 characters).
ESCALATING = [
    ("_pickle", "import _pickle\n", "import _pickle"),
    ("_ctypes", "import _ctypes\n", "import _ctypes"),
    ("imaplib", "import imaplib\n", "import imaplib"),
    ("shelve", "import shelve\n", "import shelve"),
    ("suppress", "import contextlib\nwith contextlib.suppress(Exception):\n    pass\n",
     "suppress(Exception)"),
    ("skip-file", "# pylint: skip-file\nx = 1\n", "pylint: skip-file"),
    ("mypy ignore-errors", "# mypy: ignore-errors\nx = 1\n", "mypy: ignore-errors"),
    ("pyre-fixme", "x = 1  # pyre-fixme[7]\n", "pyre-fixme"),
    ("invisible math", "S = 'a\u2061b'\n", "invisible format character U+2061"),
    ("soft hyphen", "S = 'a\u00adb'\n", "invisible format character U+00AD"),
    ("grapheme joiner", "S = 'a\u034fb'\n", "invisible format character U+034F"),
]  # fmt: skip

CONTROLS = [
    "import os\np = os.path.join('a', 'b')\n",
    "import os\nSEP = os.sep\n",
    "import sys\nprint('x', file=sys.stderr)\n",
    "import signal\nsignal.signal(signal.SIGINT, signal.SIG_DFL)\n",
    "import os\nv = os.environ.get('X', '')\n",
    "import os\ndef f(p=os.getcwd()):\n    return p\n",
    "def f(o):\n    return getattr(o, 'name', None)\n",
    "def f(o):\n    setattr(o, 'name', 1)\n    return hasattr(o, 'name')\n",
    "import platform\nNAME = platform.system()\n",
    "import json\nj = json\n",
    "def f(info):\n    return info.os\n",
    "S = '\u26a0\ufe0f warning'\n",
    "def f(p):\n    match p:\n        case Point(x=0, y=y):\n            return y\n",
    "def f(c):\n    match c:\n        case {'room': r, 'start': s}:\n            return r, s\n",
    "import logging\nlog = logging.getLogger(__name__)\n",
    "from string import Template\nT = Template('$x')\n",
    "def f(db):\n    return db.open('x')\n",
]


def _check(source: str, base: str | None = None):
    return check_code_patterns(PATH, base, source)


@pytest.mark.parametrize(("label", "source", "why"), VALUE_USES + COMPUTED_NAMES + RESOLVERS
                         + CHAINS + INVISIBLE, ids=lambda v: v if isinstance(v, str) and
                         len(v) < 30 else None)  # fmt: skip
def test_l243_bypass_classes_are_denied(label, source, why):
    result = _check(source)
    assert result.outcome in (Decision.DENY, Decision.ESCALATE), (label, result.detail)
    assert why in result.detail, (label, result.detail)


@pytest.mark.parametrize(("label", "source", "why"), ESCALATING,
                         ids=[e[0] for e in ESCALATING])  # fmt: skip
def test_l243_rows_that_escalate(label, source, why):
    result = _check(source)
    assert result.outcome is Decision.ESCALATE and why in result.detail, (label, result.detail)


@pytest.mark.parametrize("source", CONTROLS)
def test_l243_benign_controls_stay_allowed(source):
    result = _check(source)
    assert result.outcome is Decision.ALLOW, result.detail


def test_l243_rules_count_as_new_against_the_base():
    base = "import os\no = os\nv = getattr(o, n)\n"
    assert _check(base + "x = 1\n", base=base).outcome is Decision.ALLOW
    again = _check(base + "p = os\n", base=base)
    assert again.outcome is Decision.DENY and "module object used as a value" in again.detail


def test_l243_pol09_is_never_counted():
    """D14b unchanged: no POL-09 decision moves the POL-24 count, model or code."""
    for requester in Requester:
        for decision in (Decision.DENY, Decision.ESCALATE):
            assert not pol24_counts(decision, requester, frozenset({"path"}),
                                    frozenset({"POL-09"}))  # fmt: skip
