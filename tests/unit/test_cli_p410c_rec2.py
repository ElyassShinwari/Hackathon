# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""P4-10c-rec2, the CLI side: RT-REC-24 (`trap run` paths inside the checkout), the Trap marker
`_trap_isolated_dir` writes (P4-10b-rec M3) and the REBUILT exit code through `cli.Exit`. The
model, the sandbox, the run and the kill switch are fakes (the `test_trap_run` rig); every item
is a hand-written stand-in, never a Trap Pack item. No live call of any kind."""

from __future__ import annotations

import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest
from cli_testkit import fake, project  # noqa: F401  (fixture)
from test_cli_ingest import Recorder
from test_trap_run import Reader, _dir, _invoke, _wire
from typer.testing import CliRunner

from sentinel import cli
from sentinel.audit import export_gate

runner = CliRunner()


def _settings(tmp_path: Path) -> SimpleNamespace:
    root = tmp_path / "checkout"
    (root / ".sentinel").mkdir(parents=True)
    return SimpleNamespace(project_root=root, data_dir=root / ".sentinel")


def _refused(settings: SimpleNamespace, chosen: Path | None) -> bool:
    try:
        cli._trap_isolated_dir(settings, chosen)
    except Exception:  # noqa: BLE001 - typer.Exit is the refusal
        return True
    return False


def test_rt_rec_24_isolated_dirs_inside_the_checkout_are_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    root = settings.project_root
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "into").symlink_to(root / "traces", target_is_directory=False)
    (root / "traces").mkdir()
    for chosen in (
        root / "traces" / "trap-run",
        root / "tests" / "trap_pack",
        root / "docs" / ".sentinel" / "x",  # only the checkout's own top-level .sentinel/
        root / ".sentinel" / ".." / "traces" / "y",
        outside / "into" / "z",  # a symlinked parent that leads into the checkout
        root,
    ):
        assert _refused(settings, chosen), chosen
        assert not os.path.lexists(chosen) or chosen in (root, root / "traces")


def test_rt_rec_24_allowed_places_still_work_and_get_the_marker(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    for chosen in (None, settings.data_dir / "trap_runs" / "mine", tmp_path / "outside-run"):
        made = cli._trap_isolated_dir(settings, chosen)
        marker = made / export_gate.TRAP_MARKER_NAME
        assert marker.read_text("utf-8") == export_gate.TRAP_MARKER_TEXT
        assert stat.S_IMODE(marker.stat().st_mode) == 0o600
        assert export_gate._is_trap_source(made, settings) is True
        # the directory is no longer empty: it cannot be chosen again
        assert _refused(settings, made)


def test_rt_rec_24_trap_run_output_inside_the_checkout_is_refused(
    project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec, Reader())
    root = _dir(tmp_path)
    (project / "tests" / "trap_pack").mkdir(parents=True)
    linked = tmp_path / "linked"
    linked.symlink_to(project / "tests" / "trap_pack", target_is_directory=True)
    for output in (
        project / "tests" / "trap_pack" / "results.json",
        project / "traces" / "results.jsonl",
        linked / "results.json",
    ):
        result = _invoke(root, output)
        assert result.exit_code == int(cli.Exit.USAGE), result.output
        assert "outside the checkout" in result.output
        assert not os.path.lexists(output)
    assert rec.calls == []  # refused before anything ran
    # under the checkout's ignored .sentinel/, and outside the checkout, it runs
    inside_ignored = project / ".sentinel" / "results.jsonl"
    result = _invoke(root, inside_ignored)
    assert result.exit_code == 0, result.output
    assert inside_ignored.exists()


def test_rt_rec_24_trap_run_data_dir_inside_the_checkout_is_refused(
    project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec, Reader())
    root = _dir(tmp_path)
    inside = project / "traces" / "trap-run"
    result = _invoke(root, tmp_path / "out.jsonl", "--data-dir", str(inside))
    assert result.exit_code == int(cli.Exit.USAGE), result.output
    assert not inside.exists() and rec.calls == []


def test_rebuilt_trace_verify_exits_9_through_cli_exit(
    project, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sentinel.audit.verify import EXIT_REBUILT

    fake(monkeypatch, "verify_trace", lambda settings, run, *, system, no_key: EXIT_REBUILT)
    result = runner.invoke(cli.app, ["trace", "verify", "--system"])
    assert result.exit_code == int(cli.Exit.REBUILT) == 9
    assert cli.Exit(result.exit_code) is cli.Exit.REBUILT
