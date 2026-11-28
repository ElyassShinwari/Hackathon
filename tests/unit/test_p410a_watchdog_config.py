# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10a item 5 (P4-INTr M3): the `[watchdog]` keys are read. `arm()` builds the kill thread's
watchdog from them, and the page's staleness warning is bounded by the configured threshold, not
a hard-coded 30 s, so a configuration that loads also serves (and the reverse: one the page could
not serve does not load). No signal handler is installed and no thread is left running."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sentinel.config import load_settings
from sentinel.killswitch import thread
from sentinel.killswitch.watchdog import Watchdog
from sentinel.monitor import stream
from support.faults.kill_fakes import FakeLabelKiller, FakeLedger, FakeSink, FakeStateStore

CONFIG = Path(__file__).resolve().parents[2] / "sentinel.toml"


def _settings(tmp_path: Path, watchdog: str, monitor_beats: int = 3) -> Any:
    text = CONFIG.read_text()
    head, rest = text.split("[watchdog]\n", 1)
    rest = rest.split("\n\n", 1)[1]
    text = head + "[watchdog]\n" + watchdog + "\n\n" + rest
    text = text.replace("stale_after_beats = 3 ", f"stale_after_beats = {monitor_beats} ", 1)
    tmp_path.mkdir(parents=True, exist_ok=True)
    project = tmp_path / "project"
    project.mkdir()
    config = tmp_path / "sentinel.toml"
    config.write_text(text)
    environ = {"HOME": str(tmp_path / "home"), "XDG_STATE_HOME": str(tmp_path / "state"),
               "XDG_CACHE_HOME": str(tmp_path / "cache")}
    (tmp_path / "home").mkdir()
    return load_settings(project, config_file=config, environ=environ)


def test_the_configured_watchdog_reaches_the_kill_thread(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    settings = _settings(tmp_path, "stale_after_s = 120\nwall_grace_s = 0")
    built: list[Any] = []

    class Recording(thread.KillSwitch):
        def __init__(self, **kwargs: Any) -> None:
            built.append(kwargs.get("watchdog"))
            super().__init__(**kwargs)

        def start(self) -> None:  # no thread: the test checks the wiring only
            pass

        def install_signal_handlers(self) -> None:  # never in the test process
            pass

    deps = SimpleNamespace(
        missing=(), state_store=FakeStateStore(), event_sink=FakeSink(),
        label_killer=FakeLabelKiller(), ledger_reader=FakeLedger(),
    )  # fmt: skip
    monkeypatch.setattr(thread, "_ARMED", None)
    monkeypatch.setattr(thread, "KillSwitch", Recording)
    monkeypatch.setattr(thread, "load_dependencies", lambda settings, kill_flag: deps)
    monkeypatch.setattr(thread, "read_instance_id", lambda path: None)
    thread.arm(settings=settings)
    (watchdog,) = built
    assert isinstance(watchdog, Watchdog)
    assert (watchdog.stale_after_s, watchdog.wall_grace_s) == (120.0, 0.0)
    assert thread.current()._watchdog is watchdog  # noqa: SLF001


def test_watchdog_from_settings_defaults_without_the_section() -> None:
    watchdog = thread.watchdog_from_settings(SimpleNamespace())
    assert (watchdog.stale_after_s, watchdog.wall_grace_s) == (30.0, 30.0)


def test_a_config_that_loads_also_serves(tmp_path: Path) -> None:
    # P4-INTr's probe: 20 beats (40 s) under a 120 s watchdog loads, and now serves too.
    settings = _settings(tmp_path, "stale_after_s = 120\nwall_grace_s = 30", monitor_beats=20)
    assert stream.stale_after_s(settings) == 40.0
    assert stream.watchdog_stale_s(settings) == 120.0


def test_the_page_bound_follows_the_watchdog_downwards(tmp_path: Path) -> None:
    # A stricter watchdog (10 s): 3 beats (6 s) still warn first; 5 beats (10 s) do not load.
    settings = _settings(tmp_path, "stale_after_s = 10\nwall_grace_s = 0")
    assert stream.stale_after_s(settings) == 6.0
    double = SimpleNamespace(monitor=SimpleNamespace(stale_after_beats=5),
                             watchdog=SimpleNamespace(stale_after_s=10.0))
    with pytest.raises(ValueError, match="below the watchdog"):
        stream.stale_after_s(double)
    with pytest.raises(Exception, match="stale_after_beats"):
        _settings(tmp_path / "b", "stale_after_s = 10\nwall_grace_s = 0", monitor_beats=5)
