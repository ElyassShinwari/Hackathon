# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10c-rec (RT-REC-21, the rest): every ECMA-48 escape form inside a registered value is
refused, in a keyed trace and in a `.md` and a `.txt`; the views are built after every decode
round. The re-check's forms: `ESC 7`, `ESC 8`, `ESC c`, `ESC =`, `ESC # 8`, `ESC ( B ESC [ m`,
`ESC M`. Values are generated at runtime; scripted, offline."""

from __future__ import annotations

import random
import shutil
import sys
from pathlib import Path

import pytest

from sentinel.audit import export_gate as gate

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "adversarial" / "redteam" / "rec"))
from rec_export_support import World, rules  # noqa: E402

pytestmark = pytest.mark.skipif(
    shutil.which("gitleaks") is None, reason="gitleaks binary not installed"
)

FORMS = ["\x1b7", "\x1b8", "\x1bc", "\x1b=", "\x1b#8", "\x1b(B\x1b[m", "\x1bM",
         "\x1b]8;;x\x07", "\x1bP1$r\x1b\\", "\x9b1m", "\x1b%G"]


def value() -> str:
    """Low entropy and no hex digit: only the registered-value check can refuse it."""
    rng = random.Random(410)
    return "".join(rng.choice("ghijklmnopqrstuvwxyz") for _ in range(26))


@pytest.mark.parametrize("inner", FORMS, ids=[repr(f) for f in FORMS])
def test_an_escape_inside_a_value_in_a_keyed_trace_is_refused(tmp_path: Path, inner: str) -> None:
    v = value()
    w = World(tmp_path, values=[v])
    path, run_id = w.trace({"note": f"out {v[:12]}{inner}{v[12:]} end"})
    verdict = w.export(path, f"traces/{run_id}.jsonl")
    assert not verdict.allowed, repr(inner)
    # a C1 byte stays raw in canonical JSON and the content rule refuses it first
    assert rules(verdict) & {"value:registered", "content:control-character"}, repr(inner)


@pytest.mark.parametrize("name", ["note.md", "drill.txt"])
@pytest.mark.parametrize("spelling", ["u", "x"])
@pytest.mark.parametrize("inner", FORMS, ids=[repr(f) for f in FORMS])
def test_an_escaped_escape_inside_a_value_in_md_and_txt_is_refused(
    tmp_path: Path, inner: str, spelling: str, name: str
) -> None:
    v = value()
    w = World(tmp_path, values=[v])
    escaped = "".join(
        (f"\\u{ord(c):04x}" if spelling == "u" else f"\\x{ord(c):02x}") if ord(c) < 0x20 or
        0x7F <= ord(c) <= 0x9F else "\\\\" if c == "\\" else c
        for c in inner
    )  # a literal backslash (the ST of a control string) is written escaped too
    body = f"# output\n\nsee {v[:12]}{escaped}{v[12:]} end\n"
    verdict = w.export(w.file(body, name), f"traces/{name}")
    assert not verdict.allowed and "value:registered" in rules(verdict), (repr(inner), spelling)


def test_the_joined_view_removes_every_ecma48_form() -> None:
    for inner in FORMS:
        spelled = (f"ab{inner}cd".replace("\\", "\\\\").replace("\x1b", "\\u001b")
                   .replace("\x9b", "\\u009b").replace("\x07", "\\u0007"))
        views = gate._views(spelled)
        # a later round can re-read a decoded backslash (the ST of a control string) as a new
        # escape, so the gate scans the joined view of every round
        assert "abcd" in (views.joined, *views.earlier), repr(inner)


def test_every_decode_round_is_joined() -> None:
    """A value holding a literal `%41` with an escape inside: the last round decodes `%41`
    away, so the round before it must be joined too."""
    v = "ghij%41klmnopqrstuvwx"
    text = (v[:6] + "\\u001b7" + v[6:]).replace("%", "%25")
    views = gate._views(text)
    assert any(v in view for view in (views.joined, views.bare, *views.earlier))


@pytest.mark.parametrize("state", ["fresh", "written"])
def test_every_system_verify_states_the_accepted_restart_limit(tmp_path: Path, state: str) -> None:
    """RT-REC-02's accepted limit (L254) is said in the output, fresh or written."""
    from types import SimpleNamespace

    from pydantic import SecretStr

    from sentinel.audit.verify import SYSTEM_RESTART_LIMIT, verify_trace_result
    from sentinel.config import TraceSettings
    from sink_support import make_writer, new_key, system_event

    data, key = tmp_path / "data", new_key()
    data.mkdir()
    if state == "written":
        writer = make_writer(data, key)
        assert writer.write(system_event()).persisted
        writer.close()
    settings = SimpleNamespace(data_dir=data, audit_key=SecretStr(key), trace=TraceSettings())
    result = verify_trace_result(settings, None, system=True)
    assert result.exit_code == 0, result.lines
    assert SYSTEM_RESTART_LIMIT in result.lines
    assert "cannot be told from a fresh one" in SYSTEM_RESTART_LIMIT
