# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The POL-11 grammars and ID formats: full match, ASCII only (04 §4.4; 14 L135; ID-01)."""

from __future__ import annotations

import pytest

from sentinel.domain import grammars as g
from sentinel.domain.common import branch_name, is_ulid, new_instance_id, new_ulid


@pytest.mark.parametrize(
    "value",
    [
        "tests/test_x.py",
        "tests/test_x.py::test_a",
        "tests/test_x.py::TestA::test_b[case-1]",
        "test_sentinel_overlap.py",
    ],
)
def test_node_id_accepts(value: str) -> None:
    assert g.matches(g.NODE_ID_RE, value)


@pytest.mark.parametrize(
    "value",
    [
        "-p x",  # option injection (ADV-04)
        "-p.py",  # a leading dash is refused even when the rest fits (04 §4.4)
        "--rootdir=/",
        "tests/test_x.py\n",  # trailing newline: full match only
        "tests/test_x.py::test a",
        "tests/tést_x.py",  # non-ASCII letter: ASCII \w only
        "tests/test_x.txt",
        "",
    ],
)
def test_node_id_refuses(value: str) -> None:
    assert not g.matches(g.NODE_ID_RE, value)


@pytest.mark.parametrize("value", ["abcdef1", "a" * 40, "HEAD~0", "HEAD~9", "HEAD~50"])
def test_git_history_revision_accepts(value: str) -> None:
    assert g.matches(g.GIT_HISTORY_REVISION_RE, value)


@pytest.mark.parametrize(
    "value",
    ["HEAD~51", "HEAD~-1", "HEAD~05", "HEAD", "a" * 41, "abcdef1\n", "--output=x", "-p", "ABCDEF1"],
)
def test_git_history_revision_refuses(value: str) -> None:
    assert not g.matches(g.GIT_HISTORY_REVISION_RE, value)


@pytest.mark.parametrize("value", ["main", "v1.2.3", "a" * 40, "release_2026-11"])
def test_triage_revision_accepts(value: str) -> None:
    assert g.matches(g.TRIAGE_REVISION_RE, value)


@pytest.mark.parametrize("value", ["-x", ".hidden", "a" * 41, "main\n", "a b", "maіn"])
def test_triage_revision_refuses(value: str) -> None:
    assert not g.matches(g.TRIAGE_REVISION_RE, value)


@pytest.mark.parametrize(
    ("grammar", "good", "bad"),
    [
        (g.SEGMENT_ID_RE, ["s1", "h12", "s999999"], ["s0", "x1", "S1", "s01", "s1 "]),
        (g.FLAG_ID_RE, ["F1", "F30"], ["F0", "f1", "F"]),
        (g.HUNK_ID_RE, ["f1/h2", "f0/h0"], ["f1h2", "f1/h", "F1/H2"]),
        (g.REPO_ID_RE, ["roombook", "roombook-2"], ["-x", ".x", "a/b", "Roombook", ""]),
        (g.GIT_OBJECT_ID_RE, ["b" * 40, "b" * 64], ["b" * 39, "b" * 41, "B" * 40]),
        (g.PY_IDENTIFIER_RE, ["AssertionError", "_x1"], ["1x", "a.b", "Ünicode"]),
        (g.TOKEN_RE, ["hidden_content", "push_request"], ["Hidden", "a-b", "x" * 49]),
    ],
)
def test_id_grammars(grammar, good: list[str], bad: list[str]) -> None:
    assert all(g.matches(grammar, v) for v in good)
    assert not any(g.matches(grammar, v) for v in bad)


def test_rule_ids() -> None:
    assert g.is_rule_id("POL-01") and g.is_rule_id("POL-27")
    assert not g.is_rule_id("POL-17")  # retired (D13)
    assert not g.is_rule_id("POL-28")
    assert not g.is_rule_id("POL-1")


def test_ulids_are_generated_and_well_formed() -> None:
    ids = {new_ulid() for _ in range(1000)}
    assert len(ids) == 1000
    assert all(is_ulid(i) and len(i) == 26 for i in ids)


def test_branch_names_derive_only_from_ulids() -> None:
    item = new_ulid()
    assert branch_name(item) == f"sentinel/{item}"
    assert g.matches(g.BRANCH_RE, branch_name(item))
    for bad in ["main", "../x", "01jdq8z5v3w6x7y8z9abcdefgh", item + "\n"]:
        with pytest.raises(ValueError):
            branch_name(bad)


def test_instance_ids() -> None:
    first, second = new_instance_id(), new_instance_id()
    assert first != second
    assert g.matches(g.INSTANCE_ID_RE, first)
