# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""P2-12b pass 2 findings D-01 (stop without full settings), D-02 (doctor never replaces a
non-empty secret) and D-05 (exception hooks through the redactor). Every project, `.env` and
state directory is temporary; fake secrets are generated at runtime."""

from __future__ import annotations

import secrets
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from cli_testkit import (
    environ_for,
    fake,
    placeholder,
    project,  # noqa: F401  (fixture)
    ready_sandbox,
    write_env,
)
from typer.testing import CliRunner

from sentinel import cli, wiring
from sentinel.config import load_settings, load_stop_settings
from sentinel.domain.sandbox import LabelKillReport

runner = CliRunner()


class _Killer:
    def __init__(self) -> None:
        self.scopes: list[object] = []

    def kill_by_label(self, scope):
        self.scopes.append(scope)
        return LabelKillReport(scope=scope, killed=(), remaining=(), duration_seconds=0.0)


def _minimal(monkeypatch, root: Path, tmp_path: Path, killer: _Killer) -> None:
    monkeypatch.setattr(
        cli, "load_stop_settings", lambda: load_stop_settings(root, environ=environ_for(tmp_path))
    )
    monkeypatch.setattr(wiring, "make_label_killer", lambda settings, *, kill_flag: killer)


def test_wrong_env_mode_still_stops(project: Path, tmp_path: Path, monkeypatch) -> None:
    write_env(project, f"ANTHROPIC_API_KEY={placeholder()}\n", mode=0o644)
    killer = _Killer()
    _minimal(monkeypatch, project, tmp_path, killer)
    result = runner.invoke(cli.app, ["stop"])
    settings = load_stop_settings(project, environ=environ_for(tmp_path))
    assert settings.stop_file.exists()
    assert len(killer.scopes) == 1
    state = wiring.open_state_store(settings)
    record = state.read_kill_switch()
    assert record is not None and record.engaged
    assert "minimal settings" in result.output
    assert "flag persisted: True" in result.output
    # The event sink needs the audit key, which the minimal view lacks: reported, so non-zero.
    assert result.exit_code != 0


def test_broken_toml_still_stops(project: Path, tmp_path: Path, monkeypatch) -> None:
    (project / "sentinel.toml").write_text("this is [not valid toml\n")
    killer = _Killer()
    _minimal(monkeypatch, project, tmp_path, killer)
    runner.invoke(cli.app, ["stop"])
    settings = load_stop_settings(project, environ=environ_for(tmp_path))
    assert settings.stop_file.exists() and len(killer.scopes) == 1
    record = wiring.open_state_store(settings).read_kill_switch()
    assert record is not None and record.engaged


def test_stop_settings_never_read_env_and_hold_no_secret(project: Path, tmp_path: Path) -> None:
    key = "k-" + secrets.token_hex(16)
    write_env(project, f"ANTHROPIC_API_KEY={key}\n", mode=0o644)
    settings = load_stop_settings(project, environ=environ_for(tmp_path))
    assert settings.anthropic_api_key is None and settings.audit_key is None
    assert settings.data_dir == project / ".sentinel"


def test_any_settings_exception_still_stops(project: Path, tmp_path: Path, monkeypatch) -> None:
    """D-01a (reviewer D, LOW): not only a ConfigError; any exception falls back."""
    secret = "s-" + secrets.token_hex(16)

    def broken() -> None:
        raise RuntimeError(f"unexpected failure near {secret}")

    monkeypatch.setattr(cli, "load_settings", broken)
    killer = _Killer()
    _minimal(monkeypatch, project, tmp_path, killer)
    result = runner.invoke(cli.app, ["stop"])
    settings = load_stop_settings(project, environ=environ_for(tmp_path))
    assert settings.stop_file.exists() and len(killer.scopes) == 1
    record = wiring.open_state_store(settings).read_kill_switch()
    assert record is not None and record.engaged and record.reason == "reason withheld"
    assert "RuntimeError" in result.output and secret not in result.output


def test_failing_minimal_settings_retry_without_home_lookups(
    project: Path, tmp_path: Path, monkeypatch
) -> None:
    """D-01a: when the minimal settings fail too (a password-database lookup with HOME
    unusable), `stop` retries with absolute host directories and still stops."""
    calls: list[object] = []

    def flaky(**kwargs: object):
        calls.append(kwargs.get("environ"))
        if "environ" not in kwargs:
            raise KeyError("getpwuid(): uid not found")
        return load_stop_settings(project, environ=kwargs["environ"])  # type: ignore[arg-type]

    monkeypatch.setattr(cli, "load_settings", lambda: (_ for _ in ()).throw(KeyError("HOME")))
    monkeypatch.setattr(cli, "load_stop_settings", flaky)
    killer = _Killer()
    monkeypatch.setattr(wiring, "make_label_killer", lambda settings, *, kill_flag: killer)
    runner.invoke(cli.app, ["stop"])
    assert len(calls) == 2 and calls[0] is None
    spare = calls[1]
    assert isinstance(spare, dict) and all(Path(v).is_absolute() for v in spare.values())
    settings = load_stop_settings(project, environ=spare)
    assert settings.stop_file.exists() and len(killer.scopes) == 1


# --- D-02 ---------------------------------------------------------------------------------------


def test_duplicate_empty_audit_key_keeps_the_original_and_blocks(
    project: Path, monkeypatch
) -> None:
    fake(monkeypatch, "build_image", lambda settings: "sha256:" + "ab" * 32)
    fake(monkeypatch, "make_sandbox", lambda settings: ready_sandbox())
    fake(monkeypatch, "read_lifetime_total", lambda settings: "0")
    real = "r-" + secrets.token_urlsafe(40)
    text = f"ANTHROPIC_API_KEY={placeholder()}\nSENTINEL_AUDIT_KEY={real}\nSENTINEL_AUDIT_KEY=\n"
    path = write_env(project, text)
    result = runner.invoke(cli.app, ["doctor"])
    assert path.read_text() == text
    assert result.exit_code == 3 and "duplicate" in result.output
    assert real not in result.output


# --- D-05 ---------------------------------------------------------------------------------------


def test_real_redactor_masks_a_secret_in_an_internal_error(
    project: Path, tmp_path: Path, monkeypatch, capsys
) -> None:
    secret = "s-" + secrets.token_hex(16)
    write_env(project, f"ANTHROPIC_API_KEY={secret}\n")
    monkeypatch.setattr(
        cli, "load_settings", lambda: load_settings(project, environ=environ_for(tmp_path))
    )
    cli._CURRENT["settings"] = None

    @cli.guarded
    def command() -> None:
        raise RuntimeError(f"failed with {secret}")

    with pytest.raises(cli.typer.Exit) as caught:
        command()
    err = capsys.readouterr().err
    assert caught.value.exit_code == 5
    assert secret not in err and "RuntimeError" in err


def test_unloadable_settings_print_only_the_class(project: Path, monkeypatch, capsys) -> None:
    secret = "s-" + secrets.token_hex(16)
    write_env(project, f"ANTHROPIC_API_KEY={secret}\n", mode=0o644)
    cli._CURRENT["settings"] = None
    cli.install_exception_hooks()
    try:
        raise RuntimeError(f"failed with {secret}")
    except RuntimeError as exc:
        sys.excepthook(type(exc), exc, exc.__traceback__)
    err = capsys.readouterr().err
    assert secret not in err and "RuntimeError" in err and "details withheld" in err


def test_thread_exception_is_redacted(project: Path, tmp_path: Path, monkeypatch, capsys) -> None:
    secret = "s-" + secrets.token_hex(16)
    write_env(project, f"ANTHROPIC_API_KEY={secret}\n")
    monkeypatch.setattr(
        cli, "load_settings", lambda: load_settings(project, environ=environ_for(tmp_path))
    )
    cli._CURRENT["settings"] = None
    cli.install_exception_hooks()

    def boom() -> None:
        raise RuntimeError(f"thread failed with {secret}")

    thread = threading.Thread(target=boom)
    thread.start()
    thread.join()
    err = capsys.readouterr().err
    assert secret not in err and "RuntimeError" in err
    assert SimpleNamespace  # keep import
