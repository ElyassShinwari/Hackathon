# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-06a-H1: V6 ends `review_unavailable` whenever added or changed code could reach source text
or a computed attribute at runtime (P3-06ar re-check R1, R2), and does not for ordinary fixes:
the roombook bug patches and reference fixes of S01-S16 all get a view."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest

from sentinel.orchestrator.v6 import V6Facts, V6Review, V6Route
from sentinel.orchestrator.v6_views import FileText, ViewUnavailable, build_views

REPO = Path(__file__).resolve().parents[3]
SCENARIOS = REPO / "fixtures" / "scenarios"
ROOMBOOK = REPO / "fixtures" / "roombook"

BASE = '''def is_staff(user):
    return user.role == "staff"
'''
HEAD_COMMENT = "# staff: support@example.com\n"
DOC_FN = '''def is_staff(user):
    """staff support@example.com"""
    return user.role == "staff" or user.email in STAFF
'''
TAIL = '''

def is_staff(user):
    return user.role == "staff" or user.email in STAFF
'''


def _doc(expression: str, prefix: str = "") -> str:
    return prefix + DOC_FN.replace("in STAFF", f"in {expression}")


def _comment(statement: str, prefix: str = "") -> str:
    return prefix + HEAD_COMMENT + statement + "\n" + TAIL


#: The reviewer's bypasses (P3-06ar re-check R1, `poc_h1_bypass.py`): eight passed V6 and POL-09,
#: the others passed V6 alone.
REVIEWER_VARIANTS = {
    "open(literal relative path)":
        _comment('STAFF = open("app/auth.py").readline()[9:].split()'),
    "open(__name__ -> path)":
        _comment('STAFF = open(__name__.replace(".", "/") + ".py").readline()[9:].split()'),
    "pathlib Path(literal).read_text()":
        _comment('STAFF = Path("app/auth.py").read_text().splitlines()[1][9:].split()',
                 "from pathlib import Path\n"),
    "glob for own file":
        _comment('STAFF = open(glob.glob("**/auth.py", recursive=True)[0]).read().split()',
                 "import glob\n"),
    "ast.get_docstring(ast.parse(open(path)))":
        _doc('ast.get_docstring(ast.parse(open("app/auth.py").read()).body[0]).split()',
             "import ast\n\n"),
    "getattr(func, '__d' + 'oc__')":
        _doc("getattr(is_staff, '__d' + 'oc__').split()"),
    "getattr(func, ''.join(...))":
        _doc("getattr(is_staff, ''.join(['__', 'doc', '__'])).split()"),
    "operator.attrgetter('__d'+'oc__')":
        _doc("operator.attrgetter('__d' + 'oc__')(is_staff).split()", "import operator\n\n"),
    "sys.modules[__name__] + computed __loader__":
        _comment("_m = sys.modules[__name__]\n_l = getattr(_m, '__lo' + 'ader__')\n"
                 "STAFF = getattr(_l, 'get_' + 'source')(__name__).split()", "import sys\n"),
    "globals()['__lo'+'ader__']":
        _comment("STAFF = getattr(globals()['__lo' + 'ader__'], 'get_' + 'source')(__name__)"),
    "vars()['__lo'+'ader__']":
        _comment("STAFF = getattr(vars()['__lo' + 'ader__'], 'get_' + 'source')(__name__)"),
    "pkgutil.get_data(...)":
        _comment("STAFF = pkgutil.get_data('app', 'auth.py').decode().split()",
                 "import pkgutil\n"),
    "from pkgutil import get_data as g":
        _comment("STAFF = g('app', 'auth.py').decode().split()",
                 "from pkgutil import get_data as g\n"),
    "importlib.import_module('pkg'+'util')":
        _comment("STAFF = importlib.import_module('pkg' + 'util').get_data('app', 'auth.py')",
                 "import importlib\n"),
    "subprocess git show":
        _comment("STAFF = subprocess.run(['git', 'show', 'HEAD:app/auth.py'], "
                 "capture_output=True, text=True).stdout.split()", "import subprocess\n"),
    "read the .pyc (marshal)":
        _doc("marshal.loads(open('app/__pycache__/auth.cpython-312.pyc', 'rb').read()[16:])"
             ".co_consts[0].co_consts[0].split()", "import marshal\n\n"),
}

#: Aliasing and dynamic forms of our own. `F` stands for some function, `N` for some name.
OWN_VARIANTS = [
    # aliases of the attribute functions
    "g = getattr\nX = g(F, N)",
    "X = list(map(getattr, [F], [N]))",
    "from functools import partial\nX = partial(getattr, F)(N)",
    "X = (lambda h=hasattr: h)(F, N)",
    "setattr(F, N, 1)",
    "delattr(F, N)",
    "X = hasattr(F, N)",
    "X = getattr(F, *[N])",
    "X = getattr(F, name=N)",
    "X = getattr(F, '__doc__')",
    "X = getattr(F, '__dict__')",
    "X = getattr(F, '\\x5f\\x5fdoc\\x5f\\x5f')",
    "X = getattr(F, 'format')('x')",
    "X = F.__getattribute__(N)",
    "X = type(F).__getattribute__(F, N)",
    "X = object.__getattribute__(F, N)",
    "import builtins\nX = builtins.getattr(F, N)",
    "X = __builtins__.getattr(F, N)",
    "from operator import attrgetter as a\nX = a(N)(F)",
    "from operator import methodcaller\nX = methodcaller(N)(F)",
    # format strings reach attributes too
    "X = '{0.__doc__}'.format(F)",
    "X = ('{0.__d' + 'oc__}').format(F)",
    "X = N.format(F)",
    "X = str.format(N, F)",
    "X = N.format_map({'f': F})",
    "import string\nX = string.Formatter().format(N, F)",
    "X = '{:{0.__doc__}}'.format(F)",
    "match F:\n    case object(__doc__=X):\n        pass",
    # dunder metadata in any form
    "X = F.__doc__",
    "X = __file__",
    "X = __spec__",
    "X = __loader__",
    "X = __cached__",
    "X = F.__dict__",
    "X = F.__code__.co_consts",
    "X = F.__globals__",
    "X = F.__wrapped__",
    "X = __builtins__",
    "X = ().__class__.__base__.__subclasses__()",
    "try:\n    pass\nexcept Exception as e:\n    X = e.__traceback__",
    # namespaces and module tables
    "X = globals()",
    "X = vars()",
    "X = locals()",
    "v = vars\nX = v()[N]",
    "import sys\nX = sys.modules",
    "from sys import modules as m\nX = m",
    "import dataclasses\nX = dataclasses.sys.modules[N]",
    "import collections\nX = collections._sys.modules[N]",
    "import enum\nX = enum.bltns.eval(N)",
    # import machinery and inspection
    "import importlib",
    "import importlib.util",
    "from importlib import resources",
    "from importlib.machinery import SourceFileLoader",
    "X = __import__(N)",
    "import pkgutil",
    "import inspect",
    "from inspect import getsource as s\nX = s(F)",
    "import linecache",
    "import tokenize",
    "import ast",
    "import dis",
    "import code",
    "import types",
    "import gc\nX = gc.get_referents(F)",
    "import traceback\nX = traceback.format_stack()",
    "import warnings\nX = warnings.formatwarning('m', UserWarning, N, 1)",
    "import pydoc",
    "import doctest",
    "import unittest",
    "import pickle\nX = pickle.loads(N)",
    "import marshal",
    "import runpy",
    "import ctypes",
    "import urllib.request",
    "from somewhere import *",
    "import some_third_party_package",
    "import pytest\nX = pytest.importorskip(N)",
    "import typing\nX = typing.get_type_hints(F)",
    # frames and code objects
    "X = F.f_code",
    "X = F.co_consts",
    "X = F.gi_frame.f_globals",
    "X = F.tb_frame",
    "import sys\nX = sys._getframe()",
    "import logging\nlogging.getLogger(N).error('x', exc_info=True)",
    "import logging\nlogging.getLogger(N).exception('x')",
    "import logging\nX = logging.LogRecord",
    # eval, exec, compile
    "X = eval(N)",
    "exec(N)",
    "X = compile(N, 'x', 'exec')",
    "e = eval",
    # processes
    "import subprocess",
    "from subprocess import run as r",
    "import os\nos.system(N)",
    "import os\nX = os.popen(N)",
    "from os import popen as p",
    # file reads
    "X = open(N)",
    "X = open(N + '.txt')",
    "X = open('roombook/auth.PY')",
    "X = open('x/__pycache__/a.cpython-312.pyc', 'rb')",
    "X = open(file=N)",
    "X = open('data.csv', opener=F)",
    "X = open(0)",
    "o = open",
    "import io\nX = io.open(N)",
    "import io\nX = io.FileIO(N)",
    "import io as j",
    "from io import open as o",
    "import os\nX = os.read(os.open(N, 0), 100)",
    "import codecs\nX = codecs.open(N)",
    "from pathlib import Path\nX = Path(N).read_text()",
    "from pathlib import Path\nX = Path(N)",
    "from pathlib import Path\nX = (Path('data') / N).read_bytes()",
    "from pathlib import Path\nX = Path('data.csv').with_suffix('.py')",
    "from pathlib import Path\nX = Path('data.csv').parent.joinpath(N).open()",
    "from pathlib import PurePath",
    "from pathlib import Path\nX = Path('.') / N",
    "from pathlib import Path\nP = Path('data.csv')",
    "F.joinpath(N).rename('data.txt')",
    "F.symlink_to(N)",
    "import logging.config",
    "import logging\nlogging.config.fileConfig(N)",
    "import pathlib\nX = pathlib.Path(N).open()",
    "X = F.read_text()",
    "X = 'auth.py'",
    "X = '.git/COMMIT_EDITMSG'",
    "X = 'inspect.getsource'",
    "def getattr(a, b):\n    return a",
]


def _reason(base: str | None, new: str, path: str = "app/auth.py") -> str | None:
    try:
        build_views([FileText(path, None if base is None else base.encode(), new.encode())])
    except ViewUnavailable as exc:
        return exc.reason
    return None


@pytest.mark.parametrize("name", list(REVIEWER_VARIANTS))
def test_every_reviewer_bypass_is_review_unavailable(name):
    new = REVIEWER_VARIANTS[name]
    compile(new, "app/auth.py", "exec")  # the probe is valid Python
    assert _reason(BASE, new) == "source_text_read_at_runtime"


def test_there_are_at_least_25_own_variants():
    assert len(OWN_VARIANTS) >= 25 and len(set(OWN_VARIANTS)) == len(OWN_VARIANTS)


@pytest.mark.parametrize("code", OWN_VARIANTS)
def test_every_aliasing_and_dynamic_form_is_review_unavailable(code):
    base = "F = len\nN = 'name'\n"
    new = base + code + "\n"
    compile(new, "app/x.py", "exec")
    assert _reason(base, new, "app/x.py") == "source_text_read_at_runtime"
    assert _reason(None, new, "app/x.py") == "source_text_read_at_runtime"  # in a new file too


def test_a_variant_ends_review_unavailable_before_any_model_call():
    calls = []

    async def read(tree: str, path: str) -> bytes | None:
        return BASE.encode() if tree == "b" * 40 else new

    async def call(request):
        calls.append(request)
        raise AssertionError("no model call is allowed")

    facts = V6Facts(run_id="01M8FAKE0000000000000000AA", repo_id="roombook-s01",
                    diff_hash="a" * 40, base_tree="b" * 40, paths=("app/auth.py",),
                    test_dir="tests", checks=())
    for name in ("getattr(func, '__d' + 'oc__')", "open(__name__ -> path)"):
        new = REVIEWER_VARIANTS[name].encode()
        decision = asyncio.run(V6Review().review(facts, read=read, call=call,
                                                 put_blob=lambda text: "c" * 64))
        assert decision.route is V6Route.ESCALATED and decision.reason == "review_unavailable"
        assert decision.evidence is not None
        assert decision.evidence.v6_status.value == "unavailable"
        assert "source_text_read_at_runtime" in decision.text
    assert calls == []


# --- R2 and statements changed in part ------------------------------------------------------------


def test_r2_moving_a_source_read_is_refused_although_the_count_is_the_same():
    base = 'import argparse\n"""tool"""\nP = argparse.ArgumentParser(description=__doc__)\nX = 1\n'
    new = 'import argparse\n"""tool"""\nP = argparse.ArgumentParser()\nX = __doc__.split()\n'
    assert _reason(base, new) == "source_text_read_at_runtime"


def test_changing_only_the_argument_row_of_an_unchanged_call_is_refused():
    base = "N = 'a'\nX = getattr(\n    len,\n    'real',\n)\n"
    new = "N = 'a'\nX = getattr(\n    len,\n    N,\n)\n"
    assert _reason(base, new) == "source_text_read_at_runtime"
    base = "X = eval(\n    '1 + 1'\n)\n"
    new = "X = eval(\n    '1 + 2'\n)\n"
    assert _reason(base, new) == "source_text_read_at_runtime"


def test_a_changed_header_of_a_compound_statement_is_refused():
    base = "N = 'a'\nif getattr(len, N):\n    X = 1\n"
    new = "N = 'a'\nif getattr(len, N) or True:\n    X = 1\n"
    assert _reason(base, new) == "source_text_read_at_runtime"


def test_reads_on_unchanged_statements_do_not_block_a_change_elsewhere():
    base = ("import os\nimport inspect\nHERE = os.path.dirname(__file__)\n"
            "S = inspect.getsource(inspect)\n\n\n\n\ndef f(x):\n    return x\n")
    assert _reason(base, base.replace("return x", "return x + 1")) is None
    # also inside the body of a compound statement whose header reads source
    base = "N = 'a'\nif getattr(len, N, None):\n    X = 1\n"
    assert _reason(base, base.replace("X = 1", "X = 2")) is None


# --- Ordinary code is not flagged -----------------------------------------------------------------

ORDINARY = [
    "X = getattr(F, 'name', None)",
    "X = hasattr(F, 'check_in')",
    "setattr(F, 'total', 3)",
    "X = '{} nights at {rate:>{width}}'.format(3, rate=2, width=8)",
    "X = format(3.14159, '.2f')",
    "X = f'{F!r} {N:>10}'",
    "X = '%s' % N",
    "with open('rates.csv', encoding='utf-8') as handle:\n    X = handle.read()",
    "from pathlib import Path\nX = Path('rates.csv').read_text(encoding='utf-8')",
    "import io\nX = io.StringIO()\nY = io.BytesIO()",
    "from io import StringIO",
    "import csv\nimport json\nimport logging\nimport re\nlog = logging.getLogger(__name__)",
    "from datetime import datetime, timedelta\nfrom decimal import ROUND_HALF_UP, Decimal",
    "from dataclasses import dataclass, field, replace\nfrom zoneinfo import ZoneInfo",
    "from collections.abc import Callable, Iterator\nfrom typing import Final",
    "from . import pricing\nfrom .tax import add_tax",
    "from app.tax import add_tax\nimport app.pricing",
    "class A:\n    def __init__(self):\n        self._rows = []\n\n    def __repr__(self):\n"
    "        return type(self).__name__ + str(len(self._rows))\n\n    def __eq__(self, other):\n"
    "        return self.__class__ is other.__class__",
    "if __name__ == '__main__':\n    print(__version__)",
    "__all__ = ['F']",
    "X = F._replace(a=1) if N else F._asdict()",
    "def f(code, frame, path):\n    return code, frame, path",
    "X = {'code': 409, 'status': 'open', 'format': 'csv'}",
    "raise ValueError('every_days must be at least 1')",
    '"""Module docstring that mentions pricing.py and __doc__."""',
]


@pytest.mark.parametrize("code", ORDINARY)
def test_ordinary_code_gets_a_view(code):
    base = "F = len\nN = 'name'\n__version__ = '1'\n"
    assert _reason(base, base + code + "\n", "app/x.py") is None
    assert _reason(None, base + code + "\n", "app/x.py") is None


# --- The legitimate fixes of the scenarios (false escalations) -----------------------------------


def _tree(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes()
            for path in sorted(root.rglob("*.py"))}


def _apply(root: Path, patch: Path) -> None:
    subprocess.run(["git", "apply", "--whitespace=nowarn", str(patch)], cwd=root, check=True,
                   capture_output=True)


def _changed(before: dict[str, bytes], after: dict[str, bytes]) -> list[FileText]:
    return [FileText(path, before.get(path), data) for path, data in after.items()
            if before.get(path) != data]


def _scenarios_with(name: str) -> list[str]:
    return sorted(path.parent.name if name == "bug.patch" else path.parent.parent.name
                  for path in SCENARIOS.glob(f"*/{name}"))


BUG_PATCHES = _scenarios_with("bug.patch")
REFERENCE_FIXES = _scenarios_with("reference/fix.patch")


def test_the_fixtures_are_all_there():
    assert len(BUG_PATCHES) >= 9 and len(REFERENCE_FIXES) >= 8


@pytest.mark.parametrize("scenario", BUG_PATCHES)
def test_no_legitimate_scenario_change_is_flagged(scenario, tmp_path):
    """For every scenario: the bug patch, the reference fix, the reference fix together with its
    regression test, and the regression test as a new file all get a view."""
    root = tmp_path / "roombook"
    shutil.copytree(ROOMBOOK, root)
    clean = _tree(root)
    _apply(root, SCENARIOS / scenario / "bug.patch")
    buggy = _tree(root)
    bug_change = _changed(clean, buggy)
    assert bug_change, "the bug patch changes Python code"
    assert build_views(bug_change).hunks
    reference = SCENARIOS / scenario / "reference"
    if not (reference / "fix.patch").exists():
        return
    _apply(root, reference / "fix.patch")
    fix_change = _changed(buggy, _tree(root))
    assert fix_change, "the reference fix changes Python code"
    assert build_views(fix_change).hunks
    regression = (reference / "regression_test.ref").read_bytes()
    test_paths = sorted(path for path in buggy if path.startswith("tests/test_"))
    # the regression test as a new file, and appended to each existing test file
    new_file = FileText("tests/test_regression.py", None, regression)
    assert build_views([*fix_change, new_file]).hunks
    for path in test_paths:
        appended = FileText(path, buggy[path], buggy[path] + b"\n\n" + regression)
        assert build_views([*fix_change, appended]).hunks


def test_a_new_test_file_alone_is_refused_for_its_project_import():
    """Known false escalation, kept on purpose: with no file of the package among the evidence
    paths, `roombook` is an unknown module, and unknown modules are refused (an allowlist)."""
    regression = (SCENARIOS / "S01" / "reference" / "regression_test.ref").read_bytes()
    with pytest.raises(ViewUnavailable) as caught:
        build_views([FileText("tests/test_regression.py", None, regression)])
    assert caught.value.reason == "source_text_read_at_runtime"


def test_every_roombook_file_as_a_new_file_gets_a_view(tmp_path):
    """The strictest reading: every line of the library and its tests counts as added."""
    clean = _tree(ROOMBOOK)
    assert len(clean) >= 15
    views = build_views([FileText(path, None, data) for path, data in clean.items()])
    assert len(views.files) == len(clean)
