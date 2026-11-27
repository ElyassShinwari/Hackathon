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


def test_make_event_sink_builds_the_real_writer_with_the_real_redactor(tmp_path: Path) -> None:
    import os
    import secrets

    from sentinel.audit.writer import EventWriter

    root = tmp_path / "project"
    root.mkdir()
    (root / "sentinel.toml").write_text(REPO_TOML.read_text(encoding="utf-8"), encoding="utf-8")
    env = root / ".env"
    # A fake audit key generated at runtime (05 §1 rule 7); never a literal.
    env.write_text(f"SENTINEL_AUDIT_KEY={secrets.token_hex(32)}\n", encoding="utf-8")
    os.chmod(env, 0o600)
    settings = load_settings(root, environ={"HOME": str(tmp_path / "home")})
    sink = wiring.make_event_sink(settings)
    assert isinstance(sink, EventWriter)
    assert (root / ".sentinel").stat().st_mode & 0o777 == 0o700


def test_make_event_sink_refuses_without_an_audit_key(tmp_path: Path) -> None:
    from sentinel.audit.chain import ChainKeyError

    root = tmp_path / "project"
    root.mkdir()
    (root / "sentinel.toml").write_text(REPO_TOML.read_text(encoding="utf-8"), encoding="utf-8")
    settings = load_settings(root, environ={"HOME": str(tmp_path / "home")})
    with pytest.raises(ChainKeyError):
        wiring.make_event_sink(settings)


def test_seam_path_resolves_to_the_factory() -> None:
    module_name, attribute = SEAM_PATHS["make_event_sink"].split(":")
    assert getattr(importlib.import_module(module_name), attribute) is wiring.make_event_sink


def _settings(tmp_path: Path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "sentinel.toml").write_text(REPO_TOML.read_text(encoding="utf-8"), encoding="utf-8")
    return root, load_settings(root, environ={"HOME": str(tmp_path / "home")})


def test_read_side_factories_open_a_fresh_owner_only_data_dir(tmp_path: Path) -> None:
    root, settings = _settings(tmp_path)
    store = wiring.open_state_store(settings)
    assert store.read_kill_switch() is None
    assert store.read_budget_stop() is None
    assert (root / ".sentinel").stat().st_mode & 0o777 == 0o700
    reader = wiring.open_trace_reader(settings)
    assert reader.list_runs() == ()


def test_trace_path_names_the_system_trace_or_a_run_trace(tmp_path: Path) -> None:
    root, settings = _settings(tmp_path)
    system = wiring.trace_path(settings, None)
    assert system.is_relative_to(root / ".sentinel")
    run_id = "01JDQ7M8Y0000000000000000A"
    assert wiring.trace_path(settings, run_id).name.startswith(run_id)
    with pytest.raises(ValueError):
        wiring.trace_path(settings, "../outside")


def test_make_label_killer_refuses_every_action_and_shares_the_flag(tmp_path: Path) -> None:
    from sentinel.domain.policy import PermitRefused, RefuseAllPermitRegistry
    from sentinel.domain.run import KillFlag

    root, settings = _settings(tmp_path)
    flag = KillFlag()
    killer = wiring.make_label_killer(settings, kill_flag=flag)
    assert hasattr(killer, "kill_by_label")
    registry = killer._permits  # the refuse-all registry (L191)
    assert isinstance(registry, RefuseAllPermitRegistry)
    with pytest.raises(PermitRefused):
        registry.consume(None, None)  # type: ignore[arg-type]

