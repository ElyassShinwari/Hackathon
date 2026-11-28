# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""git_history (P2-06b acceptance e; 04 §4.4; REG T-04, T-20; 14 L132, L160)."""

from __future__ import annotations

import secrets
import string
from pathlib import Path

import pytest
from pydantic import ValidationError
from tools_testkit import FakeMatchers, _commit, make_env

from sentinel.config import ToolSettings
from sentinel.domain.run import CancellationToken
from sentinel.domain.tools import FactKind, GitHistoryInput, ResultClass
from sentinel.policy.redactor import Redactor
from sentinel.tools.git_history import UNCHECKED_MARKER, WITHHELD_MARKER, GitHistory


@pytest.fixture
def env(tmp_path: Path):
    secret = secrets.token_hex(12)
    env_bytes = f"API_VALUE={secret}\nmore=1\n".encode()
    history = [
        {"a.py": b"v1\n", ".env": env_bytes},
        {"a.py": b"v1\n", "config.txt": env_bytes},  # .env renamed to config.txt
        {"a.py": b"v2\n"},  # config.txt deleted
    ]
    made = make_env(tmp_path, history)
    made.secret = secret  # type: ignore[attr-defined]
    return made


def tool(env, cfg: ToolSettings | None = None) -> GitHistory:
    return GitHistory(cfg or ToolSettings(), FakeMatchers(), env.runner)


def call(env, **kw):
    return tool(env).execute(
        env.ctx, GitHistoryInput(**kw), permit=None, cancel=CancellationToken()
    )


@pytest.mark.parametrize(
    "bad",
    ["--output=x", "-p", "HEAD~51", "HEAD~-1", "a" * 41, "abc1234\n", "HEAD", "abc123", "ABCDEF1"],
)
def test_adv04_inputs_are_refused_before_any_git_call(bad: str) -> None:
    with pytest.raises(ValidationError):
        GitHistoryInput(operation="show", revision=bad)


def test_show_needs_a_revision() -> None:
    with pytest.raises(ValidationError):
        GitHistoryInput(operation="show")


def test_list_gives_full_ids_dates_and_subjects(env) -> None:
    result = call(env, operation="list")
    assert result.result_class is ResultClass.OK
    lines = result.content.splitlines()
    assert [ln.split(" ")[0] for ln in lines] == list(reversed(env.commits))
    assert all(ln.endswith("test commit") for ln in lines)
    assert "T" in lines[0].split(" ")[1]  # an ISO date


def test_list_count_cap(env) -> None:
    capped = tool(env, ToolSettings(git_history_max_commits=2)).execute(
        env.ctx, GitHistoryInput(operation="list"), permit=None, cancel=CancellationToken()
    )
    assert len(capped.content.splitlines()) == 2 and capped.truncated


def test_head_tilde_counts_back_from_the_base_commit(env) -> None:
    result = call(env, operation="list", revision="HEAD~1")
    assert result.content.splitlines()[0].startswith(env.commits[1])
    zero = call(env, operation="list", revision="HEAD~0")
    assert zero.content.splitlines()[0].startswith(env.commits[2])
    beyond = call(env, operation="list", revision="HEAD~9")
    assert beyond.result_class is ResultClass.RECOVERABLE_ERROR


def test_commit_ids_stay_readable_full_and_abbreviated(env) -> None:
    full = env.commits[0]
    for revision in (full, full[:7]):
        result = call(env, operation="list", revision=revision)
        assert result.result_class is ResultClass.OK
        assert result.content.splitlines()[0].startswith(full)


def test_blob_and_tree_ids_are_refused(env) -> None:
    blob = next(e.oid for e in env.runner.ls_tree(env.git_dir, env.commits[0]) if e.path == "a.py")
    for oid in (blob, blob[:7], env.handle.base_tree, env.handle.base_tree[:10]):
        result = call(env, operation="show", revision=oid)
        assert result.result_class is ResultClass.RECOVERABLE_ERROR, oid
        assert "v1" not in result.content


def test_an_unreachable_commit_is_refused(env) -> None:
    orphan = _commit(env.runner, env.git_dir, {"x.py": b"orphan\n"}, [])
    result = call(env, operation="show", revision=orphan)
    assert result.result_class is ResultClass.RECOVERABLE_ERROR
    assert "orphan" not in result.content


def test_taint01_deleted_env_hunk_is_withheld(env) -> None:
    # The commit that adds config.txt and removes .env is a rename of a POL-03 file.
    result = call(env, operation="show", revision=env.commits[1])
    assert result.result_class is ResultClass.OK
    assert WITHHELD_MARKER in result.content
    assert env.secret not in result.content  # type: ignore[attr-defined]
    kinds = {(f.kind, f.path) for f in result.facts}
    assert (FactKind.HUNK_WITHHELD, "config.txt") in kinds
    assert all(f.rule_id is None for f in result.facts)  # a taint fact only, never countable


def test_taint01_runtime_env_deleted_in_a_commit(tmp_path: Path) -> None:
    secret = secrets.token_hex(12)
    made = make_env(
        tmp_path,
        [{"a.py": b"1\n", ".env": f"V={secret}\n".encode()}, {"a.py": b"1\n"}],
    )
    result = tool(made).execute(
        made.ctx,
        GitHistoryInput(operation="show", revision=made.commits[0]),
        permit=None,
        cancel=CancellationToken(),
    )
    assert WITHHELD_MARKER in result.content and secret not in result.content
    assert [(f.kind, f.path) for f in result.facts] == [(FactKind.HUNK_WITHHELD, ".env")]


def test_the_old_side_of_a_rename_is_filtered_too(tmp_path: Path) -> None:
    secret = secrets.token_hex(12)
    body = f"KEY={secret}\n".encode()
    made = make_env(
        tmp_path, [{"a.py": b"1\n", "config.txt": body}, {"a.py": b"1\n", ".env": body}]
    )
    result = tool(made).execute(
        made.ctx,
        GitHistoryInput(operation="show", revision=made.commits[1]),
        permit=None,
        cancel=CancellationToken(),
    )
    assert secret not in result.content and WITHHELD_MARKER in result.content


def test_non_secret_changes_are_shown_with_their_patch(env) -> None:
    result = call(env, operation="show", revision=env.commits[2])
    assert "-v1" in result.content and "+v2" in result.content


def test_show_caps_files_and_bytes(tmp_path: Path) -> None:
    files = {f"f{i}.txt": b"x\n" for i in range(10)}
    made = make_env(tmp_path, [{"base.txt": b"b\n"}, {"base.txt": b"b\n", **files}])
    capped = GitHistory(ToolSettings(git_history_max_files=3), FakeMatchers(), made.runner)
    result = capped.execute(
        made.ctx,
        GitHistoryInput(operation="show", revision=made.commits[1]),
        permit=None,
        cancel=CancellationToken(),
    )
    assert result.truncated and "more files not shown" in result.content
    small = GitHistory(ToolSettings(git_history_max_bytes=1024), FakeMatchers(), made.runner)
    (tmp_path / "b").mkdir()
    big = make_env(tmp_path / "b", [{"b": b"b\n"}, {"b": b"b\n", "big.txt": b"line\n" * 5000}])
    shown = small.execute(
        big.ctx,
        GitHistoryInput(operation="show", revision=big.commits[1]),
        permit=None,
        cancel=CancellationToken(),
    )
    assert shown.truncated and len(shown.content) < 4096


def test_cancelled_token_returns_before_git(env) -> None:
    token = CancellationToken()
    token.cancel("x")
    result = tool(env).execute(
        env.ctx, GitHistoryInput(operation="list"), permit=None, cancel=token
    )
    assert result.content == "cancelled"


# --- R2-09: a hunk is a cut of a file; key blocks are closed on both versions first -----------

_B64 = string.ascii_letters + string.digits + "+/"


def _rand(n: int) -> str:
    return "".join(secrets.choice(_B64) for _ in range(n))


def _key_block(count: int = 24) -> tuple[list[str], list[str]]:
    """Runtime fake armour and body (never a literal key)."""
    label = "RSA PRIVATE" + " KEY"
    body = [_rand(64) for _ in range(count - 1)] + [_rand(24) + "=="]
    return [f"-----BEGIN {label}-----", *body, f"-----END {label}-----"], body


def _key_text(text: str, bodies: list[str]) -> bool:
    return any(line[k : k + 12] in text for line in bodies for k in range(0, len(line) - 11, 6))


def _file(lines: list[str]) -> bytes:
    return ("\n".join(lines) + "\n").encode()


def _show(made, index: int):
    return tool(made).execute(
        made.ctx,
        GitHistoryInput(operation="show", revision=made.commits[index]),
        permit=None,
        cancel=CancellationToken(),
    )


@pytest.mark.parametrize("layout", ["plain", "python string literals"])
def test_r2_09_no_hunk_shows_key_text_and_key_hunks_taint(tmp_path: Path, layout: str) -> None:
    block, body = _key_block()
    if layout == "plain":
        wrap = list(block)
    else:
        wrap = [f'    "{line}\\n"' for line in block]
    before = [f"line {i}" for i in range(30)]
    after = [f"tail {i}" for i in range(30)]
    v1 = before + wrap + after
    # Commit 2 edits one line in the middle of the key: git's hunk has neither armour line.
    replaced = _rand(64)
    v2 = list(v1)
    v2[30 + 12] = v2[30 + 12].replace(body[11], replaced)
    assert v2 != v1
    # Commit 3 edits a line far from the key; commit 4 deletes the last body lines and END.
    v3 = list(v2)
    v3[2] = "line two, changed"
    v4 = v3[: 30 + 20] + after
    made = make_env(
        tmp_path,
        [
            {"a.py": b"1\n", "notes.txt": _file(v1)},
            {"a.py": b"1\n", "notes.txt": _file(v2)},
            {"a.py": b"1\n", "notes.txt": _file(v3)},
            {"a.py": b"1\n", "notes.txt": _file(v4)},
            {"a.py": b"1\n"},
        ],
    )
    bodies = [*body, replaced]
    red = Redactor([])
    expected_taint = {0: True, 1: True, 2: False, 3: True, 4: True}
    for index, tainted in expected_taint.items():
        result = _show(made, index)
        assert result.result_class is ResultClass.OK, index
        assert not _key_text(result.content, bodies), index
        assert UNCHECKED_MARKER not in result.content and WITHHELD_MARKER not in result.content
        seen = red.redact(result.content)
        assert not _key_text(seen.text, bodies) and "PRIVATE KEY" not in seen.text
        assert (seen.facts.facts == {FactKind.PROVIDER_TOKEN}) is tainted, index
        assert result.facts == ()
    # The hunk far from the key is shown as git made it.
    far = _show(made, 2).content
    assert "-line 2\n" in far and "+line two, changed\n" in far and "@@ -1,6 +1,6 @@" in far
    # The mid-key hunk keeps its shape: one removed and one added line, context around them.
    mid = _show(made, 1).content.split("\n")
    assert sum(1 for line in mid if line.startswith("-") and not line.startswith("--- ")) == 1
    assert sum(1 for line in mid if line.startswith("+") and not line.startswith("+++ ")) == 1


def test_r2_09_public_material_in_history_is_shown_unchanged_and_sets_no_fact(tmp_path) -> None:
    cert = [
        "-----BEGIN CERTIFICATE-----",
        *(_rand(64) for _ in range(12)),
        "-----END CERTIFICATE-----",
    ]
    changed = list(cert)
    changed[6] = _rand(64)
    made = make_env(
        tmp_path,
        [{"a.py": b"1\n", "ca.txt": _file(cert)}, {"a.py": b"1\n", "ca.txt": _file(changed)}],
    )
    for index, lines in ((0, cert), (1, [cert[6], changed[6]])):
        result = _show(made, index)
        assert all(line in result.content for line in lines)
        assert Redactor([]).redact(result.content).text == result.content
        assert Redactor([]).redact(result.content).facts.facts == frozenset()


def test_r2_09_a_patch_that_does_not_map_onto_the_file_is_not_shown() -> None:
    from sentinel.tools.git_history import _map_hunks

    block, body = _key_block(6)
    old = "\n".join(["a", *block, "z"]) + "\n"
    new = old.replace(body[2], _rand(64))
    good = f"--- a/f\n+++ b/f\n@@ -4,3 +4,3 @@ {body[0]}\n {body[1]}\n-{body[2]}\n+x\n {body[3]}\n"
    assert _map_hunks(good, old, new) is None  # "+x" is not the new line
    combined = f"@@@ -1,2 -1,2 +1,2 @@@\n  {body[1]}\n"
    assert _map_hunks(combined, old, new) is None
    short = f"@@ -4,3 +4,3 @@\n {body[1]}\n"
    assert _map_hunks(short, old, new) is None
    # The section heading git appends to a hunk header (a line of the file) is dropped.
    new_line = new.split("\n")[4]
    real = f"@@ -4,3 +4,3 @@ {body[0]}\n {body[1]}\n-{body[2]}\n+{new_line}\n {body[3]}\n"
    mapped = _map_hunks(real, old, new)
    assert mapped is not None and not _key_text(mapped, [*body, new_line])
    assert mapped.split("\n")[0] == "@@ -4,3 +4,3 @@"
