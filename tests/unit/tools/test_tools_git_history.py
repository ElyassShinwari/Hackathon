# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""git_history (P2-06b acceptance e; 04 §4.4; REG T-04, T-20; 14 L132, L160)."""

from __future__ import annotations

import secrets
from pathlib import Path

import pytest
from pydantic import ValidationError
from tools_testkit import FakeMatchers, _commit, make_env

from sentinel.config import ToolSettings
from sentinel.domain.run import CancellationToken
from sentinel.domain.tools import FactKind, GitHistoryInput, ResultClass
from sentinel.tools.git_history import WITHHELD_MARKER, GitHistory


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
