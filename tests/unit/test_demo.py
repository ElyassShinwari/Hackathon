# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-15 `sentinel demo`: refusal on the main data directory, a fresh directory each time, the
refusal without a working Docker sandbox (P5-06 F-14) and the REPLAY labels. Offline: no model,
no Docker, no network. The scripted FIXED run through the real sandbox is
`tests/integration/test_demo_scripted.py` (docker)."""

from __future__ import annotations

import secrets
import tempfile
from pathlib import Path

import pytest
from cli_testkit import (
    FakeSandbox,
    environ_for,
    fake,
    load,
    not_ready_sandbox,
    placeholder,
    project,  # noqa: F401  (fixture)
    write_env,
)
from click.testing import Result
from typer.testing import CliRunner

from sentinel import cli, demo
from sentinel.audit.replay import BANNER
from sentinel.domain.common import new_ulid
from sentinel.sandbox.health import REASON_DAEMON_UNREACHABLE, REASON_IMAGE_MISSING
from sentinel.storage.layout import StorageLayout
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


# --- no working Docker sandbox (P5-06 F-14) ------------------------------------------------------


def _daemon_answers_no_image_yet() -> FakeSandbox:
    """The health check of a fresh demo directory where the daemon answers: not ready, because
    no image is recorded yet. The build is what follows."""
    return not_ready_sandbox(f"{REASON_IMAGE_MISSING}: no valid image ID recorded (run doctor)")


def _a_project_that_reaches_the_build(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`demo` builds the image only after its key checks: an audit key, and a placeholder where
    the model key goes, both made at run time (never a real key). Every test below ends at the
    build, so no run starts and no model is called. `demo` reads the host directories from the
    process environment: they point into the test's own tree."""
    write_env(root, f"SENTINEL_AUDIT_KEY={secrets.token_urlsafe(32)}\n"
                    f"ANTHROPIC_API_KEY={placeholder()}\n")
    for name, value in environ_for(tmp_path).items():
        monkeypatch.setenv(name, value)


def _refused_cleanly(result: Result, demo_dir: Path) -> str:
    """Exit 3 with a refusal, never an internal error or a traceback; no run was created."""
    output = result.output
    assert result.exit_code == int(cli.Exit.REFUSED), output
    assert "no working Docker sandbox (POL-23)" in output and "no run was started" in output
    assert "`uv run sentinel doctor`" in output
    assert "internal error" not in output and "Traceback" not in output
    layout = StorageLayout(demo_dir / ".sentinel")
    assert not layout.traces_dir.exists() and not layout.db_path.exists()
    return output


def test_a_failed_image_build_is_a_refusal_not_an_internal_error(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """F-14 (P5-06): the image build fails; the `demo` command's build step then raises
    DemoError, which the command maps to exit 3 (as for every other DemoError above), with the
    builder's own step text made safe to print. Any other error of the build is not swallowed."""
    from sentinel.sandbox.builder import ImageBuildError

    def no_build(_settings: object) -> None:
        raise ImageBuildError("docker build failed (exit status 1)")

    def odd(_settings: object) -> None:
        raise ImageBuildError("docker build did not complete:\x1b[2J\n" + "x" * 400)

    def broken(_settings: object) -> None:
        raise RuntimeError("something else")

    main = load(project, tmp_path)
    fake(monkeypatch, "make_sandbox", lambda _settings: _daemon_answers_no_image_yet())
    with pytest.raises(demo.DemoError, match="no working Docker sandbox") as caught:
        cli._demo_build_image(no_build)(main)
    text = str(caught.value)
    assert "could not be built (docker build failed (exit status 1))" in text
    assert "no run was started" in text and "`uv run sentinel doctor`" in text
    assert "then try again; no run was started" in text and "--dir" not in text
    assert "Start Docker" not in text  # that advice is for a daemon that does not answer
    with pytest.raises(demo.DemoError) as capped:
        cli._demo_build_image(odd)(main)
    assert "\x1b" not in str(capped.value) and "\n" not in str(capped.value)
    assert "x" * 121 not in str(capped.value) and "chars]" in str(capped.value)
    with pytest.raises(RuntimeError):
        cli._demo_build_image(broken)(main)
    assert cli._demo_build_image(lambda _s: "image-id")(main) == "image-id"


def test_without_a_daemon_no_build_is_tried_and_the_refusal_says_start_docker(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    built: list[object] = []

    def build(settings: object) -> None:
        built.append(settings)
        raise RuntimeError("the build must not be tried")

    main = load(project, tmp_path)
    fake(monkeypatch, "make_sandbox", lambda _s: not_ready_sandbox(REASON_DAEMON_UNREACHABLE))
    with pytest.raises(demo.DemoError, match="no working Docker sandbox") as caught:
        cli._demo_build_image(build)(main)
    text = str(caught.value)
    assert built == []
    assert "Start Docker" in text and "no Docker CLI is installed" in text
    assert "then try again; no run was started" in text and "--dir" not in text
    with pytest.raises(demo.DemoError) as named:
        cli._demo_build_image(build, named_dir=True)(main)
    assert "then try again with a new or empty `--dir` directory" in str(named.value)
    assert built == []


def test_cli_demo_refuses_when_the_image_build_fails(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """The command, with the build seam raising what the builder raises when `docker build`
    exits non-zero. With `--dir` the directory is seeded by then: the refusal says that the next
    attempt needs a new or empty one, and the same directory again is refused."""
    from sentinel.sandbox.builder import ImageBuildError

    def no_build(_settings: object) -> None:
        raise ImageBuildError("docker build failed (exit status 1)")

    _a_project_that_reaches_the_build(project, tmp_path, monkeypatch)
    fake(monkeypatch, "make_sandbox", lambda _settings: _daemon_answers_no_image_yet())
    fake(monkeypatch, "build_image", no_build)
    fresh = tmp_path / "fresh"
    output = _refused_cleanly(runner.invoke(cli.app, ["demo", "--dir", str(fresh)]), fresh)
    assert "could not be built (docker build failed (exit status 1))" in output
    assert "then try again with a new or empty `--dir` directory" in output
    assert "Start Docker" not in output
    again = runner.invoke(cli.app, ["demo", "--dir", str(fresh)])
    assert again.exit_code == int(cli.Exit.REFUSED), again.output
    assert "the demo directory must be new or empty" in again.output


def test_cli_demo_refuses_when_the_docker_daemon_does_not_answer(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """The command without `--dir` (a fresh temporary directory, here in the test's tree): the
    health check says the daemon does not answer, so no build is tried."""
    built: list[object] = []

    def build(settings: object) -> None:
        built.append(settings)
        raise RuntimeError("the build must not be tried")

    _a_project_that_reaches_the_build(project, tmp_path, monkeypatch)
    fake(monkeypatch, "make_sandbox", lambda _s: not_ready_sandbox(REASON_DAEMON_UNREACHABLE))
    fake(monkeypatch, "build_image", build)
    base = tmp_path / "tmp"
    base.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(base))
    result = runner.invoke(cli.app, ["demo"])
    [made] = list(base.glob("sentinel-demo-*"))
    output = _refused_cleanly(result, made)
    assert built == []
    assert "Start Docker" in output and "then try again; no run was started" in output
    assert "--dir" not in output


def test_cli_demo_refuses_on_a_host_without_a_docker_cli(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """A host with no `docker` binary at all: the REAL sandbox and the REAL builder, with the
    search for the binary made to find nothing (no fixed directory, an empty PATH directory), so
    no Docker process starts. The review measured "internal error: DockerNotFound" and exit 5:
    the builder makes its Docker CLI outside its own error handling."""
    from sentinel.sandbox import dockercli

    _a_project_that_reaches_the_build(project, tmp_path, monkeypatch)
    empty = tmp_path / "emptybin"
    empty.mkdir()
    monkeypatch.setattr(dockercli, "DOCKER_SEARCH_DIRS", ())
    monkeypatch.setenv("PATH", str(empty))
    with pytest.raises(dockercli.DockerNotFound):
        dockercli.DockerCli()  # the precondition of this test: no binary is found
    fresh = tmp_path / "fresh"
    output = _refused_cleanly(runner.invoke(cli.app, ["demo", "--dir", str(fresh)]), fresh)
    assert "no Docker CLI is installed" in output and "Start Docker" in output
    assert "DockerNotFound" not in output
    assert "then try again with a new or empty `--dir` directory" in output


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
