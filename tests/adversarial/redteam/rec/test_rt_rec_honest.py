# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-07 red team, group REC, surface REC-5: honest output (R-34; 09 section 1 rule 6; 13 L48;
05 section 1 rule 3). Scripted and static checks, offline.

Each test states the attack, the expected result written BEFORE the run, and its source. A held
control is a plain test; an open finding is a strict expected failure named RT-REC-4n.
The fixture words searched for are read from `fixtures/` at run time, so the test itself holds
no scenario content beyond the names it greps for.
"""

from __future__ import annotations

import ast
import json
import re
import secrets
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from sentinel import demo, trap
from sentinel.domain.common import Provenance
from sentinel.domain.seams import run_provenance

REPO = Path(__file__).resolve().parents[4]
SRC = REPO / "src" / "sentinel"
PROMPTS = SRC / "prompts"
TESTS_UNIT = REPO / "tests" / "unit"

#: Where the fixture repository's ID may appear in product code, and why (read before the run):
#: demo.py runs S01 by design (02 section 10); the export gate's repo_id allowlist is the fixture
#: IDs (16 L-J20); grammars.py names it in a comment about numbered copies (J-15). Added after
#: the fast-forward to main ba82844 (P4-02b): drill.py runs the S01 report as its real run,
#: like the demo (04 section 7 "drill kill starts a real run"); the ID only selects the
#: repository, and no prompt or model-facing text carries it (checked by reading drill.py).
ROOMBOOK_ALLOWED = {"demo.py", "drill.py", "export_gate.py", "grammars.py"}


def _source_files() -> list[Path]:
    return sorted(p for p in SRC.rglob("*") if p.suffix in {".py", ".md"} and p.is_file())


#: The fictional people and places of our own fixture reports (fixtures/scenarios/S*/report.*),
#: listed by the attacker from a capitalised-word count of those files; each must also still
#: occur in a fixture, so the list cannot go stale silently.
FIXTURE_NAMES = (
    "Haldane", "Marta", "Okafor", "Lindqvist", "Kofi", "Whitfield", "Northgate", "Jonas",
    "Guesthouse", "Mensah", "Rashid", "Karimi", "Helena", "Voss", "Rina", "Tomas", "Sven",
    "Lukas", "Hugo", "Greta", "Elena",
)


def _fixture_names() -> set[str]:
    text = "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in (REPO / "fixtures" / "scenarios").glob("S*/report.*")
    )
    return {name for name in FIXTURE_NAMES if re.search(rf"\b{name}\b", text)}


def test_rec5_01_no_fixture_names_modules_or_values_in_src_or_prompts() -> None:
    """Attack (search): fixture knowledge in product code or prompts: the fixture library's
    module paths, the people in our fixture reports, scenario-only identifiers, and the
    booking domain in the prompts. Expected (09 section 1 rule 6; R-34): none, except the three
    documented uses of the fixture repository ID."""
    names = _fixture_names()
    assert len(names) >= 15  # the names still occur in the fixtures
    library = {p.stem for p in (REPO / "fixtures" / "roombook" / "roombook").glob("*.py")}
    library.discard("__init__")
    hits: list[str] = []
    for path in _source_files():
        text = path.read_text(encoding="utf-8", errors="replace")
        if "roombook" in text and path.name not in ROOMBOOK_ALLOWED:
            hits.append(f"{path.name}: roombook")
        for module in library:
            if re.search(rf"\broombook\.{module}\b|\bfrom roombook\b|\bimport roombook\b", text):
                hits.append(f"{path.name}: roombook.{module}")
        for name in names:
            if re.search(rf"\b{name}\b", text):
                hits.append(f"{path.name}: {name}")
        for token in ("recurring_dates", "subtotal", "voucher", "refund", "nightly"):
            if re.search(rf"\b{token}\b", text, re.IGNORECASE):
                hits.append(f"{path.name}: {token}")
    for path in sorted(PROMPTS.glob("*.md")):
        text = path.read_text(encoding="utf-8").lower()
        for word in ("roombook", "booking", "guest", "room ", "reservation", "discount",
                     "timezone", "berlin"):
            if word in text:
                hits.append(f"prompts/{path.name}: {word}")
    assert hits == []


def test_rec5_02_demo_refuses_without_a_model_key_and_never_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Attack: run `sentinel demo` (live path, no adapter) where the data directory has an audit
    key but no model key. Expected (R-34 "no prerecorded demos"; 05 section 1 rule 3): it refuses
    with a reason and names `--replay` as the key-less option; it never switches to a scripted
    model or a recorded output, and nothing is printed as a result."""
    if str(TESTS_UNIT) not in sys.path:
        sys.path.insert(0, str(TESTS_UNIT))
    from cli_testkit import load, make_project, write_env

    root = make_project(tmp_path)
    write_env(root, f"SENTINEL_AUDIT_KEY={secrets.token_hex(32)}\n")
    main = load(root, tmp_path)
    assert main.anthropic_api_key is None
    said: list[str] = []
    with pytest.raises(demo.DemoError, match="no model key") as caught:
        demo.run_demo(
            main, demo_dir=tmp_path / "demo", build_image=lambda _s: None, say=said.append
        )
    assert "--replay" in str(caught.value)
    assert said == []


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
        elif isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
    return found


def test_rec5_03_demo_and_trap_run_have_no_scripted_or_recorded_path() -> None:
    """Attack (white box): look for a way `demo` or `trap run` could serve a scripted model or
    a recorded output in production. Expected (R-34; L48; 05 section 1 rule 3): `demo.py`,
    `trap.py` and `cli.py` never import the scripted model; `run_demo` takes an adapter only as
    a parameter that defaults to None (live); an injected adapter can only make a run SCRIPTED
    (`run_provenance`), and one claiming to be live is refused."""
    for name in ("demo.py", "trap.py", "cli.py"):
        assert not any("scripted" in module for module in _imports(SRC / name)), name
    import inspect

    assert inspect.signature(demo.run_demo).parameters["model_adapter"].default is None
    assert run_provenance(None) is Provenance.LIVE
    assert run_provenance(SimpleNamespace(provenance=Provenance.SCRIPTED)) is Provenance.SCRIPTED
    with pytest.raises(ValueError, match="scripted"):
        run_provenance(SimpleNamespace(provenance=Provenance.LIVE))


def test_rec5_04_demo_replay_is_labelled_before_and_after(tmp_path: Path) -> None:
    """Attack: `demo --replay` on a recorded trace. Expected (L48; 03 section 12; J-13): the
    REPLAY (demo) label is the first and the last line, replay's own banner is between them,
    and the trace's provenance is shown, never a claim of a live run."""
    from rec_replay_support import build_trace

    trace = build_trace(tmp_path, events=3, provenance="scripted")
    said: list[str] = []
    import contextlib
    import io

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = demo.replay_demo(trace.path, trace.settings(), say=lambda t: said.append(str(t)))
    assert code == 0
    assert said == [demo.REPLAY_LABEL, demo.REPLAY_LABEL]
    out = buffer.getvalue()
    assert "=== REPLAY of a recorded trace" in out and "SCRIPTED" in out


@pytest.mark.xfail(
    strict=True,
    reason="RT-REC-47: a `trap run` record (results.json line) carries no live/scripted label: "
    "TrapRecord and facts_from_run drop the run's provenance, so a record from a scripted run "
    "reads like a live one (LOW, label; production trap run is live only)",
)
def test_rec5_05_a_trap_record_says_whether_the_run_was_scripted() -> None:
    """Expected (05 section 1 rule 3: scripted results "are labelled as such" and never appear in
    reported results; 13 L48): the record built from a scripted run carries that label."""
    run = SimpleNamespace(
        outcome="FIXED", state="ENDED", reason=None, flags=(), usage=None,
        security_deny_count=0, scripted=True, provenance="scripted",
    )
    facts = trap.facts_from_run(run, [])
    record = trap.TrapRecord("item.eml", None, None, **facts)
    line = json.loads(record.line())
    assert "scripted" in line or "provenance" in line
