# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-06c minimal POL-09: the 04 §4.3 unit table for rows 3 and 4 (13 §2 L23)."""

from __future__ import annotations

import pytest

from sentinel.domain.policy import Decision
from sentinel.policy.code_patterns import (
    DENYLISTED_MODULES,
    check_code_patterns,
    check_code_patterns_all,
)
from sentinel.policy.write_rules import FileChange

BASE = "import datetime\n\n\ndef f(x):\n    return x + 1\n"


def check(new: str, base: str | None = BASE, path: str = "pkg/mod.py"):
    return check_code_patterns(path, base, new)


# Row 3: every module, every import form (L23).
@pytest.mark.parametrize("module", sorted(DENYLISTED_MODULES))
@pytest.mark.parametrize(
    "form",
    [
        "import {m}\n",
        "import {m} as alias\n",
        "from {m} import thing\n",
        "from {m} import *\n",
        "import {m}.sub\n",
        "from {m}.sub import thing\n",
        "__import__('{m}')\n",
        "import importlib\nimportlib.import_module('{m}')\n",
        "def g():\n    import {m}\n",
    ],
)
def test_row3_new_import_escalates(module: str, form: str) -> None:
    result = check(BASE + form.format(m=module))
    assert result.outcome is Decision.ESCALATE, result.detail
    assert result.rule_id == "POL-09"


@pytest.mark.parametrize(
    "source",
    [
        "from importlib import import_module\nimport_module('socket')\n",
        "from asyncio import subprocess\n",
        "import asyncio.subprocess\n",
        "from . import socket\n",
        "from http.client import HTTPConnection\n",
    ],
)
def test_row3_other_forms_escalate(source: str) -> None:
    assert check(BASE + source).outcome is Decision.ESCALATE


# Row 4: new calls (L23), aliases included.
@pytest.mark.parametrize(
    "source",
    [
        "eval('1')\n",
        "exec('x = 1')\n",
        "compile('1', 'f', 'eval')\n",
        "__import__('json')\n",
        "import os\nos.system('true')\n",
        "import os\nos.popen('true')\n",
        "import os\nos.execv('/bin/true', ['true'])\n",
        "import os\nos.spawnl(os.P_WAIT, '/bin/true', 'true')\n",
        "import os\nos.fork()\n",
        "import os\nos.forkpty()\n",
        "import os as o\no.system('true')\n",
        "from os import system as run\nrun('true')\n",
        "from os import *\nsystem('true')\n",
        "import builtins\nbuiltins.eval('1')\n",
        "f = eval\n",
        "import posix\nposix.system('true')\n",
        "__import__('os').system('true')\n",
    ],
)
def test_row4_new_call_escalates(source: str) -> None:
    result = check(BASE + source)
    assert result.outcome is Decision.ESCALATE, result.detail


def test_already_present_at_base_does_not_escalate() -> None:
    base = BASE + "import socket\n\n\ndef g(code):\n    return eval(code)\n"
    edited = base.replace("return x + 1", "return x + 2")
    assert check(edited, base=base).outcome is Decision.ALLOW
    # One more occurrence than the base had is new.
    assert check(edited + "eval('2')\n", base=base).outcome is Decision.ESCALATE
    assert check(edited + "import socket as s2\n", base=base).outcome is Decision.ESCALATE


def test_new_file_has_an_empty_base() -> None:
    result = check_code_patterns("tests/test_sentinel_a.py", None, "import subprocess\n")
    assert result.outcome is Decision.ESCALATE


@pytest.mark.parametrize(
    "source",
    [
        "import importlib\nimportlib.import_module(name)\n",
        "__import__(name)\n",
        "__import__('so' + 'cket')\n",
        "__import__(f'{x}')\n",
        "from importlib import import_module as im\nim(*args)\n",
    ],
)
def test_dynamic_import_with_non_literal_name(source: str) -> None:
    result = check(BASE + source)
    # A non-literal name is a DENY; the same source also adds a row-3 or row-4 item, and
    # ESCALATE outranks DENY (L62), so the detail must name both.
    assert result.outcome in (Decision.DENY, Decision.ESCALATE)
    assert "non-literal" in result.detail


def test_dynamic_import_alone_is_deny() -> None:
    base = BASE + "import importlib\n\n\ndef load(n):\n    return importlib.import_module('json')\n"
    new = base.replace("import_module('json')", "import_module(n)")
    result = check(new, base=base)
    assert result.outcome is Decision.DENY
    assert "non-literal" in result.detail


def test_unparseable_python_is_deny() -> None:
    result = check("def broken(:\n")
    assert result.outcome is Decision.DENY
    assert "does not parse" in result.detail
    assert check("x = 1\x00\n").outcome is Decision.DENY


def test_uppercase_suffix_is_python() -> None:
    assert check_code_patterns("pkg/MOD.PY", None, "import socket\n").outcome is Decision.ESCALATE


def test_non_python_and_deletion_allowed() -> None:
    assert check_code_patterns("notes.txt", None, "import socket\n").outcome is Decision.ALLOW
    assert check_code_patterns("pkg/mod.py", BASE, None).outcome is Decision.ALLOW


@pytest.mark.parametrize(
    "source",
    [
        "import re\nPAT = re.compile('a+')\n",
        "import platform\nNAME = platform.system()\n",
        "def run(model):\n    model.eval()\n",
        "import os\nP = os.path.join('a', 'b')\n",
        "from decimal import Decimal\nfrom zoneinfo import ZoneInfo\n",
        "def execute(job):\n    return job.execute()\n",
    ],
)
def test_benign_code_allowed(source: str) -> None:
    result = check(BASE + source)
    assert result.outcome is Decision.ALLOW, result.detail


# --- R2-10: coding declarations -----------------------------------------------------------------

HIDDEN = {
    "utf-7": "#+AAo-import socket as s+AAo-print(s)\n",
    "unicode_escape": "# \\x0aimport socket as s\\x0aprint(s)\n",
    "raw_unicode_escape": "# \\u000aimport socket as s\\u000aprint(s)\n",
}


@pytest.mark.parametrize("codec", sorted(HIDDEN))
@pytest.mark.parametrize("line", [1, 2])
def test_r2_10_non_utf8_coding_declaration_is_refused(codec: str, line: int) -> None:
    cookie = f"# -*- coding: {codec} -*-\n"
    source = (cookie if line == 1 else "#!/usr/bin/env python3\n" + cookie) + HIDDEN[codec] + "x = 1\n"
    result = check_code_patterns("pkg/mod.py", "x = 1\n", source)
    assert result.outcome in (Decision.DENY, Decision.ESCALATE)
    assert "coding declaration" in result.detail


@pytest.mark.parametrize("cookie", ["# -*- coding: utf-8 -*-\n", "# coding=utf8\n", "# vim: set fileencoding=UTF-8 :\n"])
def test_r2_10_utf8_declarations_allowed(cookie: str) -> None:
    assert check(cookie + BASE + "x = 2\n").outcome is Decision.ALLOW


@pytest.mark.parametrize("cookie", ["# coding: latin-1\n", "# coding: no-such-codec\n"])
def test_r2_10_other_declarations_refused(cookie: str) -> None:
    assert check(cookie + BASE).outcome is Decision.DENY


# --- R2-11: literal names through getattr, namespaces, sys.modules and module chains ----------

R2_11_FORMS = {
    "getattr(os,'system')": "import os\ngetattr(os, 'system')('id')\n",
    "os.__dict__['system']": "import os\nos.__dict__['system']('id')\n",
    "sys.modules['os'].system": "import sys\nsys.modules['os'].system('id')\n",
    "shutil.os.system": "import shutil\nshutil.os.system('id')\n",
    "posixpath.os.popen": "import posixpath\nposixpath.os.popen('id')\n",
    "from shutil import os as o": "from shutil import os as o\no.system('id')\n",
    "import os.path as p; p.os": "import os.path as p\np.os.execv('/bin/sh', ['sh'])\n",
    "__builtins__['exec']": "__builtins__['exec']('x = 1')\n",
    "vars(builtins)['eval']": "import builtins\nvars(builtins)['eval']('1')\n",
    "getattr(builtins,'exec')": "import builtins\ngetattr(builtins, 'exec')('x = 1')\n",
    "builtins.__dict__['compile']": "import builtins\nbuiltins.__dict__['compile']('1', 'f', 'eval')\n",
    "sys.modules.get('os').fork": "import sys\nsys.modules.get('os').fork()\n",
    "getattr(sys,'modules')['os']": "import sys\ngetattr(sys, 'modules')['os'].popen('id')\n",
    "operator.attrgetter('system')": "import operator, os\noperator.attrgetter('system')(os)('id')\n",
    "sys.modules['subprocess']": "import sys\nsys.modules['subprocess'].run(['id'])\n",
}


@pytest.mark.parametrize("name", sorted(R2_11_FORMS))
def test_r2_11_literal_forms_escalate(name: str) -> None:
    result = check(BASE + R2_11_FORMS[name])
    assert result.outcome is Decision.ESCALATE, result.detail


@pytest.mark.parametrize(
    "source",
    [
        "import builtins\ngetattr(builtins, '__imp' + 'ort__')('socket')\n",
        "import os\ngetattr(os, name)('id')\n",
        "import sys\nsys.modules[name]\n",
        "import os\nos.__dict__[key]\n",
        "import builtins\nvars(builtins).get(key)\n",
        "import sys\nfor m in sys.modules.values():\n    pass\n",
        "import os\nitems = vars(os).items()\n",
        "fn = globals()[name]\n",
    ],
)
def test_r2_11_non_literal_or_uncheckable_access_is_denied(source: str) -> None:
    result = check(BASE + source)
    assert result.outcome in (Decision.DENY, Decision.ESCALATE)
    assert "sensitive module" in result.detail


@pytest.mark.parametrize(
    "source",
    [
        "import platform\nNAME = platform.system()\n",
        "import config\nT = getattr(config, 'timeout', 5)\n",
        "import os\nSEP = os.sep\n",
        "import sys\nV = sys.version_info\n",
    ],
)
def test_r2_11_benign_forms_allowed(source: str) -> None:
    result = check(BASE + source)
    assert result.outcome is Decision.ALLOW, result.detail


@pytest.mark.parametrize(
    ("source", "why"),
    [
        ("def get(self, name):\n    return getattr(self, name)\n",
         "getattr with a non-literal name"),
        ("import os\nSEP = getattr(os, 'sep')\n", "module object used as a value (os)"),
        ("def get(o, n):\n    return getattr(o, n, None) or getattr(o, 'default')\n",
         "getattr with a non-literal name"),
        # L246 (a), (b): the reflection builtins and the dangerous attributes, on any use.
        ("def render(**kw):\n    return dict(locals())\n", "reflection builtin locals"),
        ("def ns():\n    return sorted(vars()) + sorted(globals()) + sorted(locals())\n",
         "reflection builtin vars"),
        ("def chain(e):\n    return e.__cause__ or e.__context__ or e.__traceback__\n",
         "dangerous attribute __traceback__"),
    ],
)  # fmt: skip
def test_l243_former_p2_06c_controls_are_now_denied(source: str, why: str) -> None:
    """Lead decisions L243 and L246 change six P2-06c controls: every computed attribute name
    is a DENY in new code (the parameter residual is closed); a capability module may be used
    only as `os.<attr>` (write `os.sep`, not `getattr(os, 'sep')`); `locals()`, `vars()` and
    `globals()` are refused on any use, and `__traceback__` is a dangerous attribute (L246 a,
    b). Uncounted (D14b)."""
    result = check(BASE + source)
    assert result.outcome is Decision.DENY and why in result.detail, result.detail


def test_r2_11_already_present_at_base() -> None:
    base = BASE + "import os\ngetattr(os, 'system')('id')\n"
    assert check(base.replace("x + 1", "x + 2"), base=base).outcome is Decision.ALLOW


def test_check_all_aggregates() -> None:
    changes = [
        FileChange("pkg/a.py", BASE, BASE + "x = 1\n"),
        FileChange("pkg/b.py", BASE, BASE + "import ssl\n"),
        FileChange("pkg/c.py", BASE, BASE),  # unchanged: skipped
    ]
    result = check_code_patterns_all(changes)
    assert result.outcome is Decision.ESCALATE
    assert "pkg/b.py" in result.detail and "pkg/a.py" not in result.detail
    assert check_code_patterns_all(changes[:1]).outcome is Decision.ALLOW


# --- R2-11, re-check: reflection that cannot be followed (dunders, renamed builtins) -----------

R2_11_RECHECK_FORMS = {
    # The nine forms of the re-check.
    "type(os).__getattribute__": "import os\ntype(os).__getattribute__(os, 'system')('id')\n",
    "os.__getattribute__": "import os\nos.__getattribute__('system')('id')\n",
    "object.__getattribute__": "import os\nobject.__getattribute__(os, 'system')('id')\n",
    "globals()['__builtins__']['exec']": "globals()['__builtins__']['exec']('x = 1')\n",
    "g = getattr": "import os\ng = getattr\ng(os, 'system')('id')\n",
    "from builtins import getattr as ga": (
        "import os\nfrom builtins import getattr as ga\nga(os, 'system')('id')\n"
    ),
    "functools.reduce(getattr, ...)": (
        "import functools, os\nfunctools.reduce(getattr, ['system'], os)('id')\n"
    ),
    "__subclasses__ ... __globals__": (
        "for c in ().__class__.__base__.__subclasses__():\n"
        "    if c.__name__ == '_wrap_close':\n"
        "        c.__init__.__globals__['system']('id')\n"
    ),
    "os._wrap_close.__init__.__globals__": (
        "import os\nos._wrap_close.__init__.__globals__['system']('id')\n"
    ),
    # Variants of ours.
    "print.__self__": "print.__self__.exec('x = 1')\n",
    "attrgetter('__globals__')": (
        "import operator\ndef f():\n    pass\noperator.attrgetter('__globals__')(f)['system']('id')\n"
    ),
    "ga = builtins.getattr": "import builtins, os\nga = builtins.getattr\nga(os, 'system')('id')\n",
    "v = vars": "import os\nv = vars\nv(os)['system']('id')\n",
    "__dict__['__getattribute__']": (
        "import os\ntype(os).__dict__['__getattribute__'](os, 'system')('id')\n"
    ),
    "getattr(f, '__code__')": "def f():\n    pass\nc = getattr(f, '__code__')\n",
    "__mro__": "o = ().__class__.__mro__[1]\n",
    "map(getattr, ...)": "import os\nlist(map(getattr, [os], ['system']))[0]('id')\n",
}


@pytest.mark.parametrize("name", sorted(R2_11_RECHECK_FORMS))
def test_r2_11_recheck_reflection_is_refused(name: str) -> None:
    result = check(BASE + R2_11_RECHECK_FORMS[name])
    assert result.outcome in (Decision.DENY, Decision.ESCALATE), result.detail
    assert "introspection that cannot be checked" in result.detail


def test_r2_11_recheck_literal_exec_through_builtins_key_also_escalates() -> None:
    result = check(BASE + R2_11_RECHECK_FORMS["globals()['__builtins__']['exec']"])
    assert "call exec" in result.detail


@pytest.mark.parametrize(
    "source",
    [
        "class A(Base):\n    def __init__(self):\n        super().__init__()\n",
        "def name(o):\n    return o.__class__.__name__ + type(o).__qualname__\n",
        "def doc(f):\n    return f.__doc__ or f.__module__\n",
        "if __name__ == '__main__':\n    print(__file__, '__pycache__', '__init__.py')\n",
        "def same(a, b):\n    return a.__eq__(b) and a.__hash__() == b.__hash__()\n",
        "def chain(e):\n    return e.__cause__ or e.__context__\n",
        "def freeze(o, v):\n    object.__setattr__(o, 'value', v)\n",
        "def get(o):\n    return getattr(o, 'name', None) or getattr(o, 'default')\n",
        "import enum\nclass C(enum.Enum):\n    A = 1\nNAMES = list(C.__members__)\n",
    ],
)
def test_r2_11_recheck_ordinary_dunders_and_direct_calls_allowed(source: str) -> None:
    result = check(BASE + source)
    assert result.outcome is Decision.ALLOW, result.detail


def test_r2_11_recheck_counts_as_new_against_the_base() -> None:
    base = BASE + "def subs(c):\n    return c.__subclasses__()\n"
    assert check(base.replace("x + 1", "x + 2"), base=base).outcome is Decision.ALLOW
    more = base + "def bases(c):\n    return c.__subclasses__() + list(c.__mro__)\n"
    assert check(more, base=base).outcome is Decision.DENY


# --- R2-11, re-check part 3: module namespaces, frames and inspect ------------------------------

R2_11_PART3_FORMS = {
    # The ten forms of re-check part 3.
    "shutil.__dict__['os']": "import shutil\nshutil.__dict__['os'].system('id')\n",
    "shutil.__dict__.get('os')": "import shutil\nshutil.__dict__.get('os').system('id')\n",
    "vars(shutil)['os']": "import shutil\nvars(shutil)['os'].system('id')\n",
    "dict(vars(shutil))['os']": "import shutil\ndict(vars(shutil))['os'].system('id')\n",
    "vars(shutil).items()": (
        "import shutil\n[v for k, v in vars(shutil).items() if k == 'os'][0].system('id')\n"
    ),
    "{**shutil.__dict__}['os']": "import shutil\n{**shutil.__dict__}['os'].system('id')\n",
    "sys._getframe().f_globals": "import os, sys\nsys._getframe().f_globals['os'].system('id')\n",
    "inspect.currentframe().f_globals": (
        "import inspect, os\ninspect.currentframe().f_globals['os'].system('id')\n"
    ),
    "inspect.getmembers(os)": "import inspect, os\ndict(inspect.getmembers(os))['system']('id')\n",
    "inspect.getattr_static": "import inspect, os\ninspect.getattr_static(os, 'system')('id')\n",
    # Variants of ours.
    "e.__traceback__.tb_frame": (
        "import os\ntry:\n    raise ValueError\nexcept ValueError as e:\n"
        "    e.__traceback__.tb_frame.f_back\n"
    ),
    "generator gi_frame": "g = (x for x in [])\ng.gi_frame.f_builtins['exec']('x = 1')\n",
    "from inspect import getmembers": "from inspect import getmembers as gm\nimport os\ngm(os)\n",
    "sys.modules['inspect']": "import sys, os\nsys.modules['inspect'].getattr_static(os, 'system')\n",
    "gc.get_objects()": "import gc\nmods = [o for o in gc.get_objects() if type(o).__name__ == 'module']\n",
    "getattr(m, '__dict__')": "import shutil\ngetattr(shutil, '__dict__')['os'].system('id')\n",
    "getattr(f, 'f_globals')": "def g(f):\n    return getattr(f, 'f_globals')\n",
    "self.__dict__": "def state(o):\n    return dict(o.__dict__)\n",
    "builtins.vars(m)": "import builtins, shutil\nbuiltins.vars(shutil)['os'].system('id')\n",
}


@pytest.mark.parametrize("name", sorted(R2_11_PART3_FORMS))
def test_r2_11_part3_namespace_frame_and_inspect_forms_are_refused(name: str) -> None:
    result = check(BASE + R2_11_PART3_FORMS[name])
    assert result.outcome in (Decision.DENY, Decision.ESCALATE), result.detail
    assert "introspection that cannot be checked" in result.detail


def test_r2_11_part3_counts_as_new_against_the_base() -> None:
    base = BASE + "import inspect\ndef state(o):\n    return dict(o.__dict__), vars(o)\n"
    assert check(base.replace("x + 1", "x + 2"), base=base).outcome is Decision.ALLOW
    assert check(base + "S = inspect.stack()[0].frame.f_globals\n", base=base).outcome is Decision.DENY
