# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Marker policy (13 §2 L49; 16 L-J12, L-J16; 05 §1a).

`live` (paid API calls) and `browser` (a browser download) must never run by default;
`docker` runs by default and skips only with the printed reason.
"""

from __future__ import annotations

import pytest


def _registered(config: pytest.Config) -> dict[str, str]:
    markers = {}
    for line in config.getini("markers"):
        name, _, description = line.partition(":")
        markers[name.strip()] = description.strip()
    return markers


def test_markers_are_registered(pytestconfig: pytest.Config) -> None:
    assert {"live", "browser", "docker"} <= set(_registered(pytestconfig))


def test_live_and_browser_are_deselected_by_default(pytestconfig: pytest.Config) -> None:
    addopts = list(pytestconfig.getini("addopts"))
    assert "--strict-markers" in addopts
    assert "-m" in addopts
    expression = addopts[addopts.index("-m") + 1]
    assert expression == "not live and not browser"
    assert "docker" not in expression


def test_docker_skip_reason_is_documented(pytestconfig: pytest.Config) -> None:
    assert "Docker daemon not available" in _registered(pytestconfig)["docker"]
