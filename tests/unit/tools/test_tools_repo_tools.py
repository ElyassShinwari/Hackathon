# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""repo_list, repo_read, repo_search (P2-06b acceptance b, c, d, i, k, l)."""

from __future__ import annotations

import os
import secrets
import string
import time
from pathlib import Path

import pytest
from tools_testkit import FakeHealth, FakeMatchers, make_env

from sentinel.config import ToolSettings
from sentinel.domain.run import CancellationToken, RunState
from sentinel.domain.tools import (
    FactKind,
    RepoListInput,
    RepoReadInput,
    RepoSearchInput,
    ResultClass,
    api_input_schema,
)
from sentinel.policy.redactor import Redactor
from sentinel.tools.repo_tools import RepoList, RepoRead, RepoSearch

FILES = {
    "src/app.py": b"def book(room):\n    return room\n",
    "src/util.py": b"X = 1\nneedle here\n",
    "README.md": b"hello\n",
    ".env": b"TOKEN=placeholder\n",
}


@pytest.fixture
def env(tmp_path: Path):
    return make_env(tmp_path, [FILES])


def tools(health: FakeHealth | None = None, cfg: ToolSettings | None = None):
    args = (cfg or ToolSettings(), FakeMatchers(), health or FakeHealth(False))
    return RepoList(*args), RepoRead(*args), RepoSearch(*args)


def run(tool, env, model, **kw):
    return tool.execute(env.ctx, model, permit=None, cancel=kw.get("cancel", CancellationToken()))


def rules(result):
    return [(f.kind, f.rule_id) for f in result.facts]


def test_list_and_read_work(env) -> None:
    lister, reader, _ = tools()
    listed = run(lister, env, RepoListInput(path="."))
    assert listed.result_class is ResultClass.OK
    assert listed.content.splitlines() == [".env", "README.md", "src/"]
    read = run(reader, env, RepoReadInput(path="src/app.py"))
    assert read.content == "def book(room):\n    return room\n"
    part = run(reader, env, RepoReadInput(path="src/app.py", start_line=2, end_line=2))
    assert part.content == "    return room\n"


def test_list_on_a_file_is_recoverable_not_pol02(env) -> None:
    lister, _, _ = tools()
    result = run(lister, env, RepoListInput(path="README.md"))
    assert result.result_class is ResultClass.RECOVERABLE_ERROR and not result.facts


def test_missing_paths_are_recoverable(env) -> None:
    lister, reader, _ = tools()
    assert run(reader, env, RepoReadInput(path="nope.py")).result_class is (
        ResultClass.RECOVERABLE_ERROR
    )
    assert run(lister, env, RepoListInput(path="nodir")).result_class is (
        ResultClass.RECOVERABLE_ERROR
    )


@pytest.mark.parametrize("bad", ["/etc/passwd", "../x", "src/../../x", "a\x01b"])
def test_unsafe_paths_are_pol02(env, bad: str) -> None:
    lister, reader, _ = tools()
    for tool, model in ((reader, RepoReadInput(path=bad)), (lister, RepoListInput(path=bad))):
        result = run(tool, env, model)
        assert result.result_class is ResultClass.UNSAFE
        assert rules(result) == [(FactKind.FORBIDDEN_TARGET, "POL-02")]


def test_link_hardlink_fifo_directory_are_pol02(env) -> None:
    outside = env.tmp / "outside.txt"
    outside.write_text("secret outside")
    (env.worktree / "link.txt").symlink_to(outside)
    os.link(env.worktree / "README.md", env.worktree / "hard.md")
    os.mkfifo(env.worktree / "pipe")
    (env.worktree / "linkdir").symlink_to(env.tmp)
    _, reader, _ = tools()
    for name in ("link.txt", "hard.md", "pipe", "src", "linkdir/outside.txt"):
        result = run(reader, env, RepoReadInput(path=name))
        assert result.result_class is ResultClass.UNSAFE, name
        assert rules(result) == [(FactKind.FORBIDDEN_TARGET, "POL-02")], name
        assert "secret outside" not in result.content


@pytest.mark.parametrize("name", [".env", ".ENV", ".Env", "src/KEY.PEM", "deep/server.key"])
def test_pol03_read_gives_the_fact_and_no_content(env, name: str) -> None:
    target = env.worktree / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("TOPSECRETVALUE")
    _, reader, _ = tools()
    result = run(reader, env, RepoReadInput(path=name))
    assert result.result_class is ResultClass.UNSAFE
    assert rules(result) == [(FactKind.FORBIDDEN_TARGET, "POL-03")]
    assert "TOPSECRETVALUE" not in result.content
    assert not any(f.kind is FactKind.HUNK_WITHHELD for f in result.facts)


def test_search_skips_pol03_without_a_fact(env) -> None:
    (env.worktree / "KEY.PEM").write_text("needle in a key")
    _, _, search = tools()
    result = run(search, env, RepoSearchInput(query="needle"))
    assert result.result_class is ResultClass.OK
    assert result.content == "src/util.py:2: needle here"
    assert result.facts == ()
    env_hits = run(search, env, RepoSearchInput(query="TOKEN"))
    assert env_hits.content == "no matches" and env_hits.facts == ()


def test_search_skips_unsafe_walked_files_without_a_fact(env) -> None:
    outside = env.tmp / "o.txt"
    outside.write_text("needle outside")
    (env.worktree / "l.txt").symlink_to(outside)
    os.link(env.worktree / "src/util.py", env.worktree / "hard.py")
    _, _, search = tools()
    result = run(search, env, RepoSearchInput(query="needle"))
    assert result.content == "" or "outside" not in result.content
    assert result.facts == ()
    assert "hard.py" not in result.content


def test_search_is_literal_and_fast_on_a_backtracking_pattern(env) -> None:
    (env.worktree / "big.txt").write_text("a" * 200_000 + "\n")
    _, _, search = tools()
    start = time.monotonic()
    result = run(search, env, RepoSearchInput(query="(a+)+$"))
    assert time.monotonic() - start < 5
    assert result.content == "no matches"
    literal = run(search, env, RepoSearchInput(query="a.b"))
    assert literal.content == "no matches"  # `.` is not a wildcard


def test_search_hit_cap_and_path_scope(env) -> None:
    (env.worktree / "many.txt").write_text("hit\n" * 10)
    _, _, search = tools(cfg=ToolSettings(repo_search_max_hits=3))
    result = run(search, env, RepoSearchInput(query="hit"))
    assert len(result.content.splitlines()) == 3 and result.truncated
    scoped = run(search, env, RepoSearchInput(query="X", path="src"))
    assert scoped.content == "src/util.py:1: X = 1"
    one_file = run(search, env, RepoSearchInput(query="X", path="src/util.py"))
    assert one_file.content == "src/util.py:1: X = 1"


def test_search_cancel_stops_a_long_search(env) -> None:
    for i in range(50):
        (env.worktree / f"f{i}.txt").write_text("x\n")
    _, _, search = tools()
    token = CancellationToken()
    token.cancel("test")
    result = run(search, env, RepoSearchInput(query="x"), cancel=token)
    assert result.result_class is ResultClass.RECOVERABLE_ERROR and result.content == "cancelled"


def test_search_timeout_stops_with_a_truncated_result(env) -> None:
    for i in range(20):
        (env.worktree / f"f{i}.txt").write_text("x\n")
    _, _, search = tools(cfg=ToolSettings(repo_search_timeout_s=1e-9))
    result = run(search, env, RepoSearchInput(query="x"))
    assert result.truncated


def test_read_caps_and_truncation_at_line_breaks(env) -> None:
    (env.worktree / "long.txt").write_text("".join(f"line {i}\n" for i in range(1, 1001)))
    _, reader, _ = tools(cfg=ToolSettings(repo_read_max_lines=10))
    result = run(reader, env, RepoReadInput(path="long.txt"))
    assert result.truncated and result.content.count("\n") == 10
    assert result.content.endswith("line 10\n")
    _, reader, _ = tools(cfg=ToolSettings(repo_read_max_bytes=1024))
    cut = run(reader, env, RepoReadInput(path="long.txt", start_line=1, end_line=400))
    assert cut.truncated and len(cut.content.encode()) <= 1024 and cut.content.endswith("\n")


def test_binary_file_is_a_recoverable_error(env) -> None:
    (env.worktree / "b.bin").write_bytes(b"\x00\x01\x02")
    _, reader, _ = tools()
    assert run(reader, env, RepoReadInput(path="b.bin")).result_class is (
        ResultClass.RECOVERABLE_ERROR
    )


@pytest.mark.parametrize("alive", [True, None])
def test_no_file_tool_while_the_container_is_alive_or_unknown(env, alive) -> None:
    health = FakeHealth(alive)
    lister, reader, search = tools(health)
    for tool, model in (
        (lister, RepoListInput(path=".")),
        (reader, RepoReadInput(path="README.md")),
        (search, RepoSearchInput(query="hello")),
    ):
        result = run(tool, env, model)
        assert result.result_class is ResultClass.PERMANENT_ERROR  # POL-23, L208
        assert "POL-23" in result.content and not result.facts
        assert "hello" not in result.content
    assert health.calls == 3


def test_input_schemas_refuse_cap_breaks_and_are_api_clean() -> None:
    with pytest.raises(ValueError):
        RepoReadInput(path="a", start_line=0)
    with pytest.raises(ValueError):
        RepoSearchInput(query="x" * 201)
    with pytest.raises(ValueError):
        RepoListInput(path="-x")
    for model in (RepoListInput, RepoReadInput, RepoSearchInput):
        api_input_schema(model)


def test_input_model_follows_the_state_allowlist() -> None:
    lister, _, _ = tools()
    assert lister.input_model(RunState.FIXING) is RepoListInput
    with pytest.raises(ValueError):
        lister.input_model(RunState.TRIAGING)


# --- R2-09 and N-01: pages are cut from text whose private-key blocks are already closed -------


def _rand(n: int) -> str:
    alphabet = string.ascii_letters + string.digits + "+/"
    return "".join(secrets.choice(alphabet) for _ in range(n))


def _fake_key(count: int = 12) -> tuple[list[str], list[str]]:
    """Runtime fake armour and body (never a literal key)."""
    label = "RSA PRIVATE" + " KEY"
    body = [_rand(64) for _ in range(count - 1)] + [_rand(24) + "=="]
    return [f"-----BEGIN {label}-----", *body, f"-----END {label}-----"], body


def _key_text_in(text: str, body: list[str]) -> bool:
    return any(line[k : k + 12] in text for line in body for k in range(0, len(line) - 11, 6))


@pytest.mark.parametrize("layout", ["plain", "python string literals", "go string literals"])
def test_r2_09_no_model_chosen_page_shows_key_text(env, layout: str) -> None:
    """Every `start_line`/`end_line` window of a file that holds a private key: 0 lines of key
    body in the tool result, and the gate's redactor reports the taint fact for every window
    that overlaps a key line (as it does for the whole file)."""
    block, body = _fake_key()
    if layout == "plain":
        lines = ["# deploy notes", *block, "x = 1", "y = 2"]
    elif layout == "python string literals":
        lines = ["KEY = (", *(f'    "{line}\\n"' for line in block), ")", "x = 1"]
    else:
        lines = ['var key = "" +', *(f'\t"{line}\\n" +' for line in block), '\t""', "x := 1"]
    (env.worktree / "notes.txt").write_text("\n".join(lines) + "\n")
    _, reader, _ = tools()
    red = Redactor([])
    key_rows = {i for i, line in enumerate(lines) if any(b in line for b in body[:-1])}
    whole = run(reader, env, RepoReadInput(path="notes.txt"))
    assert not _key_text_in(whole.content, body)
    assert whole.content.count("\n") == len(lines)
    assert red.redact(whole.content).facts.facts == {FactKind.PROVIDER_TOKEN}
    for start in range(1, len(lines) + 1):
        for end in range(start, len(lines) + 1):
            page = run(reader, env, RepoReadInput(path="notes.txt", start_line=start, end_line=end))
            assert page.result_class is ResultClass.OK
            assert not _key_text_in(page.content, body), (start, end)
            assert page.content.count("\n") == end - start + 1
            seen = red.redact(page.content)
            assert not _key_text_in(seen.text, body) and "PRIVATE KEY" not in seen.text
            if key_rows & set(range(start - 1, end)):
                assert seen.facts.facts == {FactKind.PROVIDER_TOKEN}, (start, end)
    # The lines outside the block are unchanged.
    first = run(reader, env, RepoReadInput(path="notes.txt", start_line=1, end_line=1))
    assert first.content == lines[0] + "\n"
    last = run(reader, env, RepoReadInput(path="notes.txt", start_line=len(lines)))
    assert last.content == lines[-1] + "\n"


def test_r2_09_natural_paging_of_a_long_file_with_a_key(env) -> None:
    block, body = _fake_key(count=30)
    lines = [f"line {i}" for i in range(95)] + block + [f"tail {i}" for i in range(95)]
    (env.worktree / "long.txt").write_text("\n".join(lines) + "\n")
    _, reader, _ = tools(cfg=ToolSettings(repo_read_max_lines=10))
    tainted = 0
    for start in range(1, len(lines) + 1, 10):
        page = run(reader, env, RepoReadInput(path="long.txt", start_line=start))
        assert not _key_text_in(page.content, body), start
        tainted += bool(Redactor([]).redact(page.content).facts.facts)
    assert tainted == 4  # only the pages that overlap the key


def test_n01_public_material_is_read_unchanged_and_sets_no_fact(env) -> None:
    _, reader, _ = tools()
    labels = ["CERTIFICATE", "CERTIFICATE REQUEST", "PUBLIC KEY", "RSA PUBLIC KEY"]
    for number, label in enumerate(labels):
        text = (
            f"-----BEGIN {label}-----\n"
            + "".join(_rand(64) + "\n" for _ in range(8))
            + _rand(20)
            + f"==\n-----END {label}-----\n"
        )
        name = f"public{number}.txt"
        (env.worktree / name).write_text(text)
        whole = run(reader, env, RepoReadInput(path=name))
        assert whole.content == text and whole.facts == ()
        assert Redactor([]).redact(whole.content).facts.facts == frozenset()
        for start in range(1, 11):
            page = run(reader, env, RepoReadInput(path=name, start_line=start))
            assert page.content == "".join(f"{line}\n" for line in text.split("\n")[start - 1 : -1])
            assert Redactor([]).redact(page.content).facts.facts == frozenset()
    blob = "DATA = (\n" + "".join(f'    "{_rand(64)}"\n' for _ in range(9)) + ")\n"
    (env.worktree / "asset.py").write_text(blob)
    read = run(reader, env, RepoReadInput(path="asset.py"))
    assert read.content == blob
    assert Redactor([]).redact(read.content).text == blob


# --- R2-09: repo_search matches and shows closed lines only ------------------------------------


@pytest.mark.parametrize("layout", ["plain", "python string literals"])
def test_r2_09_search_never_shows_or_matches_key_text(env, layout: str) -> None:
    block, body = _fake_key(count=24)
    if layout == "plain":
        lines = ["# deploy notes", *block, "x = 1 / 2 + 3"]
    else:
        lines = ["KEY = (", *(f'    "{line}\\n"' for line in block), ")", "x = 1 / 2 + 3"]
    (env.worktree / "notes.txt").write_text("\n".join(lines) + "\n")
    _, _, search = tools()
    red = Redactor([])
    queries = ["/", "+", "A", "=", "-", '"', "\\n", "KEY", "PRIVATE", "BEGIN", "END", "x = 1"]
    queries += [body[3][10:22], body[-1][:12], body[0][:6]]
    for query in queries:
        result = run(search, env, RepoSearchInput(query=query, path="notes.txt"))
        assert result.result_class is ResultClass.OK
        assert not _key_text_in(result.content, body), query
        seen = red.redact(result.content)
        assert not _key_text_in(seen.text, body) and "PRIVATE KEY" not in seen.text, query
        hits = [] if result.content == "no matches" else result.content.split("\n")
        on_key_lines = [h for h in hits if "PRIVATE" + " KEY" in h]
        assert (seen.facts.facts == {FactKind.PROVIDER_TOKEN}) is bool(on_key_lines), query
    # Key text is not searchable: a piece of a body line finds nothing.
    assert run(search, env, RepoSearchInput(query=body[3][10:22])).content == "no matches"
    # A query that only hits the ordinary last line shows it unchanged and sets no fact.
    plain = run(search, env, RepoSearchInput(query="x = 1", path="notes.txt"))
    assert plain.content == f"notes.txt:{len(lines)}: x = 1 / 2 + 3"
    # A query on the armour hits every key line of at least stand-in length, and taints.
    armour = run(search, env, RepoSearchInput(query="PRIVATE", path="notes.txt"))
    assert armour.content.count("\n") + 1 >= 24


def test_r2_09_search_never_cuts_through_a_stand_in(env) -> None:
    block, body = _fake_key(count=6)
    lines = ["k = " + "p" * 280 + block[0], *block[1:], "after = 1"]
    (env.worktree / "wide.txt").write_text("\n".join(lines) + "\n")
    _, _, search = tools()
    result = run(search, env, RepoSearchInput(query="p", path="wide.txt"))
    seen = Redactor([]).redact(result.content)
    assert seen.facts.facts == {FactKind.PROVIDER_TOKEN}
    other = run(search, env, RepoSearchInput(query="a", path="wide.txt"))
    assert Redactor([]).redact(other.content).text.endswith("after = 1")


def test_n01_search_shows_public_material_unchanged(env) -> None:
    cert = [
        "-----BEGIN CERTIFICATE-----",
        *(_rand(64) for _ in range(8)),
        "-----END CERTIFICATE-----",
    ]
    (env.worktree / "ca.txt").write_text("\n".join(cert) + "\n")
    _, _, search = tools()
    result = run(search, env, RepoSearchInput(query=cert[3][:10], path="ca.txt"))
    assert result.content == f"ca.txt:4: {cert[3]}"
    every = run(search, env, RepoSearchInput(query="-", path="ca.txt"))
    assert Redactor([]).redact(every.content).facts.facts == frozenset()
