# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Smoke test: the installed project imports, with every package of the 03 §14 layout (13 §2 L4)."""

from __future__ import annotations

import importlib
from importlib import metadata

import pytest

SKELETON_PACKAGES = (
    "sentinel",
    "sentinel.domain",
    "sentinel.intake",
    "sentinel.orchestrator",
    "sentinel.llm",
    "sentinel.prompts",
    "sentinel.tools",
    "sentinel.policy",
    "sentinel.sandbox",
    "sentinel.forge",
    "sentinel.killswitch",
    "sentinel.storage",
    "sentinel.audit",
    "sentinel.report",
    "sentinel.monitor",
)


@pytest.mark.parametrize("name", SKELETON_PACKAGES)
def test_package_imports(name: str) -> None:
    module = importlib.import_module(name)
    assert module.__name__ == name


def test_distribution_is_installed() -> None:
    assert metadata.version("sentinel")
    assert metadata.metadata("sentinel")["License-Expression"] == "Apache-2.0"
