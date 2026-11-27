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
