# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Lead decision L249 (P4-01r re-check round 3): receiver-independent refused attribute names,
run-time annotations, the loop starters as a recoverable DENY, and `venv`/`ensurepip` in row 3.

Every round-3 form gives DENY (never ESCALATE through the name rule), the proven-safe receivers
`re.compile` and `platform.system` stay ALLOW, and so do the other benign controls. POL-09 is
never counted (D14b). Sources are parsed only, never run."""

from __future__ import annotations

import pytest

from sentinel.domain.policy import Decision
from sentinel.policy.code_patterns import check_code_patterns

PATH = "roombook/pricing.py"

ROUND3 = [
    # classes 2 and 5: builtins under another name
    ("enum.bltns.getattr", "import enum\nenum.bltns.getattr(x, 'a' + 'b')\n"),
    ("enum.bltns.exec", "import enum\nenum.bltns.exec('1')\n"),
    ("enum.bltns.globals", "import enum\nenum.bltns.globals()\n"),
    ("b = enum.bltns", "import enum\nb = enum.bltns\n"),
    # class 3: resolvers and string runners
    ("BaseConfigurator", "import logging.config\nlogging.config.BaseConfigurator({}).resolve('x')\n"),
    ("DictConfigurator", "import logging.config\nlogging.config.DictConfigurator({}).configure()\n"),
    ("bdb", "import bdb\nbdb.Bdb().run('1')\n"),
    # class 7: private names without attribute syntax, and a bound module
    ("getattr literal private", "import dataclasses\nf = getattr(dataclasses, '_create_fn')\n"),
    ("attrgetter private", "import operator, dataclasses\nf = operator.attrgetter('_create_fn')(dataclasses)\n"),
    ("match private", "import dataclasses\nmatch dataclasses:\n    case object(_create_fn=fn):\n        pass\n"),
    ("bound then private", "import dataclasses\nd = dataclasses\nd._create_fn('g', [], ['return 1'])\n"),
    ("function then private", "def m(mod):\n    return mod._create_fn\n"),
    # class 8: two hops through an unknown name
    ("l.handlers.SocketHandler", "import logging\nl = logging\nl.handlers.SocketHandler('h', 1)\n"),
    ("l.handlers.socket", "def f(l):\n    return l.handlers.socket.socket()\n"),
    # class 9: run-time annotations
    ("annotations store", "def g(x):\n    pass\ng.__annotations__ = {'x': 'int'}\n"),
    ("annotations item", "def g(x):\n    pass\ng.__annotations__['x'] = 'int'\n"),
    ("annotations read", "def g(x):\n    return g.__annotations__\n"),
    ("annotate", "def g(x):\n    return g.__annotate__\n"),
    ("make_dataclass", "import dataclasses\nC = dataclasses.make_dataclass('C', [('x', \"__import__('os')\")])\n"),
    # class 10: the rest of the loop's sockets
    ("sock_sendto", "def f(loop, s):\n    return loop.sock_sendto(s, b'', ('h', 1))\n"),
    ("sock_recvfrom", "def f(loop, s):\n    return loop.sock_recvfrom(s, 1)\n"),
    ("connect_accepted_socket", "def f(loop, s):\n    return loop.connect_accepted_socket(None, s)\n"),
    # item 1: the listed names on any receiver, literal getattr, attrgetter, match keyword
    ("x.system", "def f(x):\n    return x.system('id')\n"),
    ("x.popen", "def f(x):\n    return x.popen('id')\n"),
    ("x.Popen", "def f(x):\n    return x.Popen(['id'])\n"),
    ("x.spawnv", "def f(x):\n    return x.spawnv(0, 'p', [])\n"),
    ("x.execvp", "def f(x):\n    return x.execvp('p', [])\n"),
    ("x.posix_spawnp", "def f(x):\n    return x.posix_spawnp('p', [], {})\n"),
    ("x.fork", "def f(x):\n    return x.fork()\n"),
    ("x.CDLL", "def f(x):\n    return x.CDLL('libc.so.6')\n"),
    ("x.pickle", "def f(x):\n    return x.pickle.loads(b'')\n"),
    ("x.import_module", "def f(x):\n    return x.import_module('os')\n"),
    ("x.locate", "def f(x):\n    return x.locate('os')\n"),
    ("x.run_path", "def f(x):\n    return x.run_path('p')\n"),
    ("x.urlopen", "def f(x):\n    return x.urlopen('http://h.invalid')\n"),
    ("x.load_extension", "def f(c):\n    c.enable_load_extension(True)\n    c.load_extension('e')\n"),
    ("hasattr literal", "def f(x):\n    return hasattr(x, 'popen')\n"),
    ("getattr literal private", "def f(x):\n    return getattr(x, '_create_fn')\n"),
    ("getattr private of a module", "import tempfile\no = getattr(tempfile, '_os')\n"),
    ("attrgetter literal", "import operator\nf = operator.attrgetter('CDLL')\n"),
    ("match keyword", "def f(m):\n    match m:\n        case object(popen=p):\n            pass\n"),
    ("from-import refused name", "from asyncio import open_connection\n"),
    # item 3: the MEDIUM
    ("self.create_connection", "class Pool:\n    def get(self):\n        return self.create_connection()\n"),
    ("db.sock_recv", "def f(db):\n    return db.sock_recv(1)\n"),
]  # fmt: skip

CONTROLS = [
    "import re\nP = re.compile('a+')\n",
    "import re as regex_mod\nP = regex_mod.compile('a+')\n",
    "import platform\nNAME = platform.system()\n",
    "def run(model):\n    model.eval()\n",
    "def f(cursor):\n    cursor.execute('SELECT 1')\n    return cursor.executemany\n",
    "def f(p):\n    return p.resolve().exists()\n",
    "def f(o):\n    return o.connect() and o.closed\n",
    "from dataclasses import dataclass, field\n@dataclass\nclass C:\n    x: int = field(default=0)\n",
    "import dataclasses\nC = dataclasses.make_dataclass('C', [('x', int), ('y', 'list[int]')])\n",
    "def f(o):\n    return getattr(o, '_cache', None)\n",
]


@pytest.mark.parametrize(("label", "source"), ROUND3, ids=[r[0] for r in ROUND3])
def test_l249_forms_are_a_recoverable_deny(label, source):
    result = check_code_patterns(PATH, None, source)
    assert result.outcome is Decision.DENY, (label, result.detail)


@pytest.mark.parametrize("source", CONTROLS)
def test_l249_controls_stay_allowed(source):
    result = check_code_patterns(PATH, None, source)
    assert result.outcome is Decision.ALLOW, result.detail


#: A literal row-4 name through getattr, attrgetter or methodcaller already escalated as row 4
#: before L249 (R2-11, P2-12); the name rule adds its DENY and the safer row-4 ESCALATE stays.
ROW4_LITERALS = [
    ("getattr literal row 4", "def f(x):\n    return getattr(x, 'system')\n"),
    ("attrgetter literal row 4", "import operator\nf = operator.attrgetter('system')\n"),
    ("methodcaller literal row 4", "import operator\nf = operator.methodcaller('system', 'id')\n"),
]


@pytest.mark.parametrize(("label", "source"), ROW4_LITERALS, ids=[r[0] for r in ROW4_LITERALS])
def test_l249_literal_row_4_names_keep_their_row_4_escalation(label, source):
    result = check_code_patterns(PATH, None, source)
    assert result.outcome is Decision.ESCALATE, (label, result.detail)
    assert "refused attribute name system" in result.detail


@pytest.mark.parametrize(
    "source",
    [
        "import logging.config\nlogging.config.dictConfigClass({}).configure()\n",
        "def f(c):\n    return c.dictConfigClass\n",
        "import logging.config\nd = logging.config.ConvertingDict({'x': 'ext://os.system'})\n",
        "from logging.config import dictConfigClass\n",
    ],
)
def test_round4_dict_config_class_and_converting_containers_are_denied(source):
    """`logging.config.dictConfigClass` is DictConfigurator (re-check round 4), and the
    Converting* containers resolve `ext://` names through a configurator: refused names."""
    result = check_code_patterns(PATH, None, source)
    assert result.outcome is Decision.DENY, result.detail
    assert "refused" in result.detail


@pytest.mark.parametrize("module", ["venv", "ensurepip"])
def test_l249_venv_and_ensurepip_join_row_3(module):
    result = check_code_patterns(PATH, None, f"import {module}\n")
    assert result.outcome is Decision.ESCALATE and f"import {module}" in result.detail


def test_l249_a_proven_os_system_still_escalates_as_row_4():
    result = check_code_patterns(PATH, None, "import os\nos.system('id')\n")
    assert result.outcome is Decision.ESCALATE and "os.system" in result.detail


def test_l249_rules_count_as_new_against_the_base():
    base = "def f(x):\n    return x.system('a')\n"
    assert check_code_patterns(PATH, base, base + "y = 1\n").outcome is Decision.ALLOW
    assert check_code_patterns(PATH, base, base + "z = x.system\n").outcome is Decision.DENY
