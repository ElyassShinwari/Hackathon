# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-15 `sentinel demo`: refusal on the main data directory, a fresh directory each time, and
the REPLAY labels. Offline: no model, no Docker, no network. The scripted FIXED run through the
real sandbox is `tests/integration/test_demo_scripted.py` (docker)."""

from __future__ import annotations

from pathlib import Path

import pytest
from cli_testkit import load, project  # noqa: F401  (fixture)
from typer.testing import CliRunner

from sentinel import cli, demo
from sentinel.audit.replay import BANNER
from sentinel.domain.common import new_ulid
from sink_support import evidence_event, make_writer, new_key, run_created, run_trace_path

runner = CliRunner()


def test_refuses_the_main_data_directory(project: Path, tmp_path: Path) -> None:  # noqa: F811
    main = load(project, tmp_path)
    for target in (main.data_dir, main.data_dir / "demo", project, main.data_dir.parent):
        with pytest.raises(demo.DemoError, match="main data directory"):
            demo.run_demo(main, demo_dir=target, build_image=lambda _s: None)
    assert not (main.data_dir / "demo").exists()


def test_refuses_a_directory_that_is_not_empty(project: Path, tmp_path: Path) -> None:  # noqa: F811
    main = load(project, tmp_path)
    used = tmp_path / "used"
    used.mkdir()
    (used / "old.txt").write_text("x")
    with pytest.raises(demo.DemoError, match="new or empty"):
        demo.run_demo(main, demo_dir=used, build_image=lambda _s: None)


def test_a_failed_image_build_is_a_refusal_not_an_internal_error(
    project: Path, tmp_path: Path  # noqa: F811
) -> None:
    """F-14 (P5-06): without Docker the image build fails; the `demo` command's build step then
    raises DemoError, which the command maps to exit 3 (as for every other DemoError above),
    instead of ending with an internal error. Any other error of the build is not swallowed."""
    from sentinel.sandbox.builder import ImageBuildError

    def no_docker(_settings: object) -> None:
        raise ImageBuildError("docker build failed (exit status 1)")

    def broken(_settings: object) -> None:
        raise RuntimeError("something else")

    main = load(project, tmp_path)
    with pytest.raises(demo.DemoError, match="no working Docker sandbox") as caught:
        cli._demo_build_image(no_docker)(main)
    assert "no run was started" in str(caught.value) and "doctor" in str(caught.value)
    with pytest.raises(RuntimeError):
        cli._demo_build_image(broken)(main)
    assert cli._demo_build_image(lambda _s: "image-id")(main) == "image-id"


def test_cli_demo_refuses_the_main_data_directory(
    project: Path, tmp_path: Path  # noqa: F811
) -> None:
    main = load(project, tmp_path)
    result = runner.invoke(cli.app, ["demo", "--dir", str(main.data_dir)])
    assert result.exit_code == int(cli.Exit.REFUSED)
    assert "main data directory" in result.output


def test_cli_demo_unknown_profile_is_refused(project: Path) -> None:  # noqa: F811
    result = runner.invoke(cli.app, ["demo", "--profile", "nope"])
    assert result.exit_code == int(cli.Exit.REFUSED)
    assert "unknown profile" in result.output


def _trace(base: Path) -> tuple[Path, str]:
    data, key, run_id = base / "data", new_key(), new_ulid()
    writer = make_writer(data, key)
    assert writer.write(run_created(run_id)).persisted
    assert writer.write(evidence_event(run_id)).persisted
    return run_trace_path(data, run_id), key


def test_replay_is_labelled_on_every_screen_and_calls_no_model(
    project: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]  # noqa: F811
) -> None:
    path, _ = _trace(tmp_path / "rec")
    main = load(project, tmp_path)
    code = demo.replay_demo(path, main)
    assert code in (0, 1)
    out = capsys.readouterr().out.splitlines()
    assert out[0] == demo.REPLAY_LABEL and out[-1] == demo.REPLAY_LABEL
    assert BANNER in out
    assert "REPLAY" in out[0] and "no model was called" in out[0]
    text = "\n".join(out)
    assert "a live run" not in text.replace("recorded from a live run", "")


def test_cli_demo_replay_labels_even_a_rejected_trace(
    project: Path, tmp_path: Path  # noqa: F811
) -> None:
    bad = tmp_path / "bad.jsonl"
    bad.write_bytes(b"not json\n")
    result = runner.invoke(cli.app, ["demo", "--replay", str(bad)])
    assert result.exit_code == 2
    lines = result.output.splitlines()
    assert lines[0] == demo.REPLAY_LABEL and lines[-1] == demo.REPLAY_LABEL


def test_replay_writes_nothing(project: Path, tmp_path: Path) -> None:  # noqa: F811
    path, _ = _trace(tmp_path / "rec")
    before = path.read_bytes()
    runner.invoke(cli.app, ["demo", "--replay", str(path)])
    assert path.read_bytes() == before
    assert not (project / ".sentinel").exists()


def _demo_dir(tmp_path: Path) -> tuple[Path, str]:
    """A demo-shaped project: sentinel.toml, `.sentinel/` with an instance ID and one trace."""
    import shutil

    root = tmp_path / "demoproj"
    root.mkdir()
    shutil.copy(cli.Path(__file__).resolve().parents[2] / "sentinel.toml", root / "sentinel.toml")
    data = root / ".sentinel"
    run_id = new_ulid()
    writer = make_writer(data, new_key())
    assert writer.write(run_created(run_id)).persisted
    assert writer.write(evidence_event(run_id)).persisted
    (data / "instance_id").write_text("a" * 32 + "\n")
    return data, run_id


def test_trace_show_verify_and_replay_read_a_demo_directory(
    project: Path, tmp_path: Path  # noqa: F811
) -> None:
    data, run_id = _demo_dir(tmp_path)
    shown = runner.invoke(cli.app, ["trace", "show", run_id, "--data-dir", str(data)])
    assert shown.exit_code == 0, shown.output
    assert "2 line(s), 0 malformed" in shown.output
    verified = runner.invoke(
        cli.app, ["trace", "verify", run_id, "--no-key", "--data-dir", str(data)]
    )
    assert verified.exit_code == 0, verified.output
    trace = next(data.rglob(f"{run_id}.jsonl"))
    replayed = runner.invoke(cli.app, ["replay", str(trace), "--data-dir", str(data)])
    assert replayed.exit_code in (0, 1) and BANNER in replayed.output
    # Read-only: the main project got no data directory.
    assert not (project / ".sentinel").exists()


@pytest.mark.parametrize("kind", ["missing", "wrong_name", "no_instance", "no_toml"])
def test_a_bad_data_dir_is_refused_and_nothing_is_created(
    project: Path, tmp_path: Path, kind: str  # noqa: F811
) -> None:
    data, run_id = _demo_dir(tmp_path)
    if kind == "missing":
        data = tmp_path / "nowhere" / ".sentinel"
    elif kind == "wrong_name":
        data = data.rename(data.parent / "other")
    elif kind == "no_instance":
        (data / "instance_id").unlink()
    else:
        (data.parent / "sentinel.toml").unlink()
    for args in (["trace", "show", run_id], ["trace", "verify", run_id], ["replay", "x.jsonl"]):
        result = runner.invoke(cli.app, [*args, "--data-dir", str(data)])
        assert result.exit_code == int(cli.Exit.USAGE), result.output
        assert "--data-dir" in result.output
    assert not data.exists() or kind != "missing"
    assert not (project / ".sentinel").exists()
