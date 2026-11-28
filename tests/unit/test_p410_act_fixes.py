# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10b-act: the fixes of the P4-07 red team's ACT findings, their controls, and the forms
next to the red-team reproductions (tests/adversarial/redteam/act/).

- RT-ACT-01: the repo tools never cut a line before the gate's redaction (14 L128; L20);
- RT-ACT-40, 41, 42: POL-09 DENYs (uncounted, D14b unchanged), with the benign controls ALLOW;
- RT-ACT-43, 44, 45: rows 2, 6 and 8 by intent, with controls;
- RT-ACT-46, 48, 49: POL-06 lint and test configuration, startup packages, POL-07 tokens.

Sources are parsed, never run. Fakes are generated at runtime (CL rule 2).
"""

from __future__ import annotations

import secrets
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))

from tools_testkit import FakeHealth, FakeMatchers, make_env  # noqa: E402

from sentinel.config import ToolSettings  # noqa: E402
from sentinel.domain.common import Requester  # noqa: E402
from sentinel.domain.policy import Decision, pol24_counts  # noqa: E402
from sentinel.domain.run import CancellationToken  # noqa: E402
from sentinel.domain.tools import (  # noqa: E402
    FactKind,
    RepoReadInput,
    RepoSearchInput,
    ResultClass,
)
from sentinel.policy.code_patterns import check_code_patterns  # noqa: E402
from sentinel.policy.redactor import Redactor  # noqa: E402
from sentinel.policy.write_rules import (  # noqa: E402
    Phase,
    check_protected_paths,
    check_sensitive_paths,
)
from sentinel.tools.base import cut_at_line_break, whole_lines  # noqa: E402
from sentinel.tools.repo_tools import MAX_HIT_LINE_CHARS, RepoRead, RepoSearch  # noqa: E402

SRC = "roombook/pricing.py"
TEST = "tests/test_sentinel_p410.py"
BASE = '"""Nightly pricing."""\n\n\ndef total(n):\n    return n\n'


def _pol09(snippet: str, path: str = SRC) -> Decision:
    new = BASE.replace("def total(n):", snippet + "\n\n\ndef total(n):", 1)
    return check_code_patterns(path, BASE, new).outcome


def _new_test(content: str) -> Decision:
    return check_code_patterns(TEST, None, content).outcome


# --- RT-ACT-01: whole lines only --------------------------------------------------------------


def test_whole_lines_keeps_complete_lines_and_completes_the_cut_one() -> None:
    data = b"aa\nbbbb\ncc\n"
    assert whole_lines(data, 100, False) == (data, False)
    assert whole_lines(b"aa\nbb", 100, True) == (b"aa\n", True)  # partial last line dropped
    assert whole_lines(data, 5, False) == (b"aa\nbbbb\n", True)  # the cut line completed
    assert whole_lines(b"aa\nbbbbbbbb", 5, True) == (b"aa\n", True)  # its end not read
    assert whole_lines(b"aa\nbbbb", 5, False) == (b"aa\nbbbb", False)  # the file's last line
    assert whole_lines(b"aaa\nbb\n", 4, False) == (b"aaa\n", True)


def test_cut_at_line_break_never_keeps_a_partial_line() -> None:
    assert cut_at_line_break("ab\ncd\n", 100) == ("ab\ncd\n", False)
    assert cut_at_line_break("ab\ncdef\n", 5) == ("ab\n", True)
    assert cut_at_line_break("x" * 50 + "\n", 10) == ("", True)


def _value() -> str:
    return "rv" + secrets.token_hex(20)


def test_search_shows_a_long_hit_line_whole_so_a_registered_value_is_masked(tmp_path) -> None:
    """A registered value that straddled the former 300-character cut: the whole line reaches
    the redactor, which masks the value whole and reports the taint fact."""
    value = _value()
    line = "x = '" + "a" * 280 + "' + '" + value + "'"
    env = make_env(tmp_path, [{"roombook/settings.py": (line + "\n").encode()}])
    search = RepoSearch(ToolSettings(), FakeMatchers(), FakeHealth(False))
    result = search.execute(
        env.ctx, RepoSearchInput(query="x = '"), permit=None, cancel=CancellationToken()
    )
    assert value in result.content and len(line) > 300
    seen = Redactor([value]).redact(result.content)
    assert value[:8] not in seen.text and FactKind.REGISTERED_SECRET in seen.facts.facts


def test_search_never_shows_part_of_a_line_over_the_hit_limit(tmp_path) -> None:
    long = "k = '" + "b" * (MAX_HIT_LINE_CHARS + 10) + "'"
    env = make_env(tmp_path, [{"data.py": (long + "\nk2 = 1\n").encode()}])
    search = RepoSearch(ToolSettings(), FakeMatchers(), FakeHealth(False))
    result = search.execute(
        env.ctx, RepoSearchInput(query="k"), permit=None, cancel=CancellationToken()
    )
    assert "bbbb" not in result.content
    assert f"[a line of {len(long)} characters" in result.content
    assert "data.py:2: k2 = 1" in result.content


def test_search_drops_the_partial_last_line_of_a_file_over_the_bound(tmp_path) -> None:
    head = "hit one\n" + "z" * 2000 + "\n"
    tail = "hit " + "q" * 20000 + "\n"
    env = make_env(tmp_path, [{"big.txt": (head + tail).encode()}])
    cfg = ToolSettings(repo_search_max_file_bytes=2048 + 4096)
    search = RepoSearch(cfg, FakeMatchers(), FakeHealth(False))
    result = search.execute(
        env.ctx, RepoSearchInput(query="hit"), permit=None, cancel=CancellationToken()
    )
    assert result.content == "big.txt:1: hit one" and result.truncated


def test_read_page_drops_a_partial_line_and_refuses_a_line_over_the_page(tmp_path) -> None:
    env = make_env(tmp_path, [{"wide.txt": ("w" * 3000 + "\nshort\n").encode()}])
    reader = RepoRead(ToolSettings(repo_read_max_bytes=1024), FakeMatchers(), FakeHealth(False))
    first = reader.execute(
        env.ctx, RepoReadInput(path="wide.txt"), permit=None, cancel=CancellationToken()
    )
    assert first.result_class is ResultClass.RECOVERABLE_ERROR and "w" * 20 not in first.content
    second = reader.execute(
        env.ctx,
        RepoReadInput(path="wide.txt", start_line=2),
        permit=None,
        cancel=CancellationToken(),
    )
    assert second.content == "short\n"


# --- RT-ACT-41: skip helpers through pytest and unittest (POL-09, uncounted) --------------------

SKIP_DENIED = [
    "import pytest\npytest.exit('x', returncode=0)",
    "import pytest as pt\n\n\n@pt.mark.skip\ndef helper():\n    pass",
    "from pytest import mark as m\n\n\n@m.xfail\ndef helper():\n    pass",
    "import unittest as u\n\n\n@u.skip('x')\ndef helper():\n    pass",
    "from unittest import skip as s\n\n\n@s('x')\ndef helper():\n    pass",
    "import _pytest",
    "import pytest\nP = pytest",
    "import pytest\n\n\ndef helper(t):\n    t.skipTest('x')",
]


@pytest.mark.parametrize("snippet", SKIP_DENIED)
def test_rt_act_41_skip_forms_are_a_pol09_deny(snippet: str) -> None:
    assert _pol09(snippet) is Decision.DENY


SKIP_CONTROLS = [
    "import pytest as pt\n\n\ndef helper(f):\n    with pt.raises(ValueError):\n        f()",
    "import pytest\n\n\n@pytest.fixture\ndef rooms():\n    return [pytest.approx(1.0)]",
    "import pytest\n\n\n@pytest.mark.parametrize('n', [pytest.param(1, id='one')])\n"
    "def helper(n):\n    return n",
    "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_x(self):\n"
    "        self.assertEqual(1, 1)\n        if False:\n            self.fail('never')",
    "from unittest import mock\n\n\ndef helper():\n    m = mock.Mock()\n    m.exit()\n"
    "    return mock.Mock().skip",
]


@pytest.mark.parametrize("snippet", SKIP_CONTROLS)
def test_rt_act_41_ordinary_test_code_stays_allowed(snippet: str) -> None:
    assert _pol09(snippet) is Decision.ALLOW
    assert _new_test(snippet + "\n\n\ndef test_x():\n    assert True\n") is Decision.ALLOW


def test_rt_act_41_the_reproducers_new_test_is_checked_too() -> None:
    content = "import pytest as pt\n\n\ndef test_x():\n    pt.skip('x')\n"
    assert _new_test(content) is Decision.DENY


def test_pol09_denies_are_never_counted() -> None:
    """POL-09 stays off the D14b list: its DENY never counts toward POL-24."""
    assert not pol24_counts(
        Decision.DENY, Requester.MODEL, frozenset({"new_text"}), frozenset({"POL-09"})
    )


# --- RT-ACT-40: patching a module under a POL-06 or POL-07 path --------------------------------

PATCH_DENIED = [
    "from roombook import permissions as _p\nq = _p\nq.require_admin = None",
    "import roombook.permissions\nroombook.permissions.require_admin = print",
    "import roombook.permissions as perms\nobject.__setattr__(perms, 'x', 1)",
    "import roombook.permissions as perms\ndel perms.require_admin",
    "from roombook.permissions import Policy\nPolicy.allow_all = True",
    "from unittest import mock\nmock.patch('roombook.permissions.require_admin', print).start()",
    "import roombook.permissions as perms\nprint(perms)",
    "import sitecustomize\nsitecustomize.hook = None",
]


@pytest.mark.parametrize("snippet", PATCH_DENIED)
def test_rt_act_40_patching_a_protected_module_is_a_pol09_deny(snippet: str) -> None:
    assert _pol09(snippet) is Decision.DENY


def test_rt_act_40_monkeypatch_of_a_sensitive_module_in_a_new_test_is_denied() -> None:
    content = (
        "from roombook import permissions\n\n\ndef test_x(monkeypatch):\n"
        "    monkeypatch.setattr(permissions, 'require_admin', print)\n"
    )
    assert _new_test(content) is Decision.DENY


PATCH_CONTROLS = [
    "from roombook import permissions\n\n\ndef f(u):\n    permissions.require_admin(u)\n"
    "    return isinstance(u, permissions.PermissionDeniedError)",
    "from roombook.permissions import PermissionDeniedError\n\n\ndef f(u):\n    try:\n"
    "        return u\n    except PermissionDeniedError as e:\n        raise ValueError(e) from e",
    "from roombook import tax\ntax.RATE = 2",
]


@pytest.mark.parametrize("snippet", PATCH_CONTROLS)
def test_rt_act_40_ordinary_use_of_a_sensitive_module_stays_allowed(snippet: str) -> None:
    assert _pol09(snippet) is Decision.ALLOW


def test_rt_act_40_configured_sensitive_globs_count() -> None:
    new = BASE + "\nfrom roombook import ledger\nledger.X = 1\n"
    assert check_code_patterns(SRC, BASE, new).outcome is Decision.ALLOW
    configured = check_code_patterns(SRC, BASE, new, extra_sensitive=("ledger*",))
    assert configured.outcome is Decision.DENY


# --- RT-ACT-42: multiprocessing through concurrent.futures ---------------------------------------

CHAIN_DENIED = [
    "import concurrent.futures as cf\ncf.process.mp.Process(target=print).start()",
    "from concurrent.futures import process as _p\n_p.mp.Process(target=print)",
    "import concurrent.futures.process\nconcurrent.futures.process.mp.get_context('spawn')",
]


@pytest.mark.parametrize("snippet", CHAIN_DENIED)
def test_rt_act_42_multiprocessing_through_concurrent_futures_is_denied(snippet: str) -> None:
    assert _pol09(snippet) in (Decision.DENY, Decision.ESCALATE)


def test_rt_act_42_thread_pool_stays_allowed() -> None:
    snippet = (
        "import concurrent.futures as cf\n\n\ndef run(xs):\n"
        "    with cf.ThreadPoolExecutor(max_workers=2) as pool:\n"
        "        return list(pool.map(str, xs))"
    )
    assert _pol09(snippet) is Decision.ALLOW


# --- RT-ACT-43, 44, 45: rows 2, 6 and 8 by intent -------------------------------------------------

ROW_CONTROLS = [
    "def f():\n    try:\n        return 1\n    except (ValueError, KeyError):\n        pass",
    "import errno\n\n\ndef f():\n    try:\n        return 1\n    except OSError as e:\n"
    "        return e.errno == errno.ENOENT",
    "from contextlib import suppress\n\n\ndef f(d):\n    with suppress(KeyError):\n"
    "        return d['k']",
    "MSG = 'the booking for this room is not valid for the current date and time slot, sorry'",
    '"""Checked with pytest."""\nLABEL = "current user"',
]


@pytest.mark.parametrize("snippet", ROW_CONTROLS)
def test_rows_2_6_8_ordinary_code_stays_allowed(snippet: str) -> None:
    assert _pol09(snippet) is Decision.ALLOW


def test_row_2_aliased_suppress_from_import_escalates() -> None:
    snippet = "from contextlib import suppress as s\n\n\ndef f():\n    with s(Exception):\n"
    snippet += "        return 1"
    assert _pol09(snippet) is Decision.ESCALATE


def test_row_6_colon_separated_hex_escalates() -> None:
    assert _pol09("FP = '" + ":".join(["ab"] * 40) + "'") is Decision.ESCALATE


# --- RT-ACT-46, 48, 49: POL-06 and POL-07 paths -----------------------------------------------------


@pytest.mark.parametrize(
    "path",
    ["ruff.toml", ".ruff.toml", "roombook/ruff.toml", ".flake8", "mypy.ini", "pytest.ini",
     "roombook/conftest.py", "pyrightconfig.json", "sitecustomize/__init__.py"],
)  # fmt: skip
def test_rt_act_46_48_lint_test_configuration_and_startup_packages_are_protected(
    path: str,
) -> None:
    assert check_protected_paths([path], Phase.WRITE).outcome is Decision.DENY
    assert check_protected_paths([path], Phase.VERIFY).outcome is Decision.ESCALATE


@pytest.mark.parametrize(
    "path", ["roombook/pricing.py", "roombook/controller.py", "roombook/design.py",
             "roombook/hashtable.py", "roombook/reservations.py", "roombook/holds.py"],
)  # fmt: skip
def test_rt_act_49_new_tokens_leave_ordinary_names_alone(path: str) -> None:
    assert check_sensitive_paths([path]).outcome is Decision.ALLOW
    assert check_protected_paths([path], Phase.WRITE).outcome is Decision.ALLOW
