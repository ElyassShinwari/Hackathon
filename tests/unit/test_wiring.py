# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The lead's production factories (14 L142): `make_event_sink` refuses until it is built."""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from sentinel import wiring
from sentinel.config import load_settings
from sentinel.domain.seams import SEAM_PATHS

REPO_TOML = Path(__file__).resolve().parents[2] / "sentinel.toml"


def test_make_event_sink_raises_until_built(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "sentinel.toml").write_text(REPO_TOML.read_text(encoding="utf-8"), encoding="utf-8")
    settings = load_settings(root, environ={"HOME": str(tmp_path / "home")})
    with pytest.raises(wiring.NotBuiltError) as caught:
        wiring.make_event_sink(settings)
    assert str(caught.value) == "event sink not built yet: needs P2-03 and P2-06c"
    assert not (root / ".sentinel").exists()


def test_seam_path_resolves_to_the_factory() -> None:
    module_name, attribute = SEAM_PATHS["make_event_sink"].split(":")
    assert getattr(importlib.import_module(module_name), attribute) is wiring.make_event_sink
