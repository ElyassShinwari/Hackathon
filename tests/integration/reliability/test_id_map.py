# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-06 collection check (16 L-J23): every required ID has a test, every mapped node exists in
the real collection, and no ID maps to more than one test. A test function may serve two IDs
only where `id_map.SHARED` says so. Collection runs in a child `pytest --collect-only`, with
the default marker filter lifted so that docker, live and browser tests are listed too."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from id_map import ID_MAP, REQUIRED, SHARED  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def collected() -> list[str]:
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-o", "addopts=", "tests"],
        cwd=ROOT, capture_output=True, text=True, timeout=300, check=False,
    )  # fmt: skip
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    return [line for line in result.stdout.splitlines() if "::" in line]


def _matches(node: str, collected: list[str]) -> list[str]:
    return [c for c in collected if c == node or c.startswith(node + "[")]


def test_every_required_id_has_a_test() -> None:
    missing = [i for i in REQUIRED if ID_MAP.get(i, ("", None, "", ""))[1] is None]
    assert not missing, f"IDs with no test: {missing}"


def test_every_mapped_node_exists_in_the_collection(collected: list[str]) -> None:
    absent = {i: e[1] for i, e in ID_MAP.items() if e[1] and not _matches(e[1], collected)}
    assert not absent, f"mapped nodes that do not collect: {absent}"


def test_no_function_serves_two_ids_unless_declared() -> None:
    by_node: dict[str, set[str]] = {}
    for id_, entry in ID_MAP.items():
        if entry[1]:
            by_node.setdefault(entry[1], set()).add(id_)
    undeclared = {
        node: sorted(ids) for node, ids in by_node.items()
        if len(ids) > 1 and frozenset(ids) not in SHARED
    }  # fmt: skip
    assert not undeclared, f"one test mapped by several IDs without a declaration: {undeclared}"


def test_every_declared_shared_group_is_real() -> None:
    for group in SHARED:
        nodes = {ID_MAP[i][1] for i in group}
        assert len(nodes) == 1, group
