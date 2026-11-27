# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The image builder with a fake Docker CLI runner, passed by argument (P2-05b items 4 and 6;
14 §2 L118, L155, L156; brief A shared section (c)).

The real build is the `docker` test in tests/integration/sandbox/.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest
from sandbox_worktree_support import make_settings

from sentinel.sandbox.builder import (
    IMAGE_DIR,
    IMAGE_FILES,
    ImageBuildError,
    build_args,
    build_image,
    context_digest,
)
from sentinel.sandbox.dockercli import DockerResult, DockerTimeout
from sentinel.sandbox.image_id import read_image_id, write_image_id

FORBIDDEN_BUILD_FLAGS = (
    "--build-arg",
    "--secret",
    "--ssh",
    "--add-host",
    "--network",
    "--build-context",
    "--allow",
    "--push",
    "--output",
    "-o",
)


def _image_id(seed: str) -> str:
    return "sha256:" + hashlib.sha256(seed.encode()).hexdigest()


def _result(argv: list[str], code: int = 0, out: bytes = b"", err: bytes = b"") -> DockerResult:
    return DockerResult(tuple(argv), code, out, err, len(out), len(err), False, False, 0.01)


class FakeRunner:
    """Records calls; `build` writes the image ID file the way the Docker CLI does."""

    def __init__(
        self, *, build_code: int = 0, iid: str | None = None, inspected: str | None = None
    ) -> None:
        self.calls: list[list[str]] = []
        self.build_code = build_code
        self.iid = _image_id("built") if iid is None else iid
        self.inspected = self.iid if inspected is None else inspected

    def call(self, args, *, timeout_s, max_output_bytes=None):  # type: ignore[no-untyped-def]
        args = list(args)
        self.calls.append(args)
        if args[0] == "build":
            if self.build_code == 0:
                Path(args[args.index("--iidfile") + 1]).write_text(self.iid)
            return _result(args, self.build_code, b"Step 1/9\n", b"pip: hash mismatch\n")
        if args[:2] == ["image", "inspect"]:
            return _result(args, 0 if self.inspected else 1, f"{self.inspected}\n".encode())
        raise AssertionError(f"unexpected docker call {args}")


@pytest.fixture
def settings(tmp_path: Path):  # type: ignore[no-untyped-def]
    return make_settings(tmp_path, None)


def test_build_writes_the_inspected_id_atomically_as_one_line(settings) -> None:  # type: ignore[no-untyped-def]
    runner = FakeRunner()
    image_id = build_image(settings, runner=runner)  # type: ignore[arg-type]
    assert image_id == runner.iid
    target = settings.sandbox_image_id_file
    assert target == settings.data_dir / "sandbox" / "image_id"
    assert target.read_bytes() == f"{image_id}\n".encode()
    assert read_image_id(target) == image_id
    assert [p.name for p in target.parent.iterdir()] == ["image_id"]  # no temporary left


def test_the_argv_is_fixed_and_the_context_is_the_image_directory_only(settings) -> None:  # type: ignore[no-untyped-def]
    runner = FakeRunner()
    build_image(settings, runner=runner)  # type: ignore[arg-type]
    build = runner.calls[0]
    assert build[0] == "build"
    assert build[-1] == str(IMAGE_DIR) and build[-2] == "--"
    assert build[build.index("--file") + 1] == str(IMAGE_DIR / "Dockerfile")
    assert "--force-rm" in build
    digest = context_digest(IMAGE_DIR)
    assert f"sentinel.context={digest}" in build and "sentinel.image=sandbox" in build
    assert build[build.index("--tag") + 1] == f"sentinel-sandbox:{digest[:16]}"
    for flag in FORBIDDEN_BUILD_FLAGS:
        assert not any(arg == flag or arg.startswith(flag + "=") for arg in build), flag
    assert runner.calls[1] == ["image", "inspect", "--format", "{{.Id}}", "--", runner.iid]
    assert build == build_args(IMAGE_DIR, Path(build[build.index("--iidfile") + 1]), digest)


def test_a_canonical_id_from_inspect_is_what_is_recorded(settings) -> None:  # type: ignore[no-untyped-def]
    runner = FakeRunner(inspected=_image_id("canonical"))
    assert build_image(settings, runner=runner) == _image_id("canonical")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "runner",
    [
        FakeRunner(build_code=1),
        FakeRunner(iid="not-an-id"),
        FakeRunner(iid="sha256:" + "A" * 64),
        FakeRunner(inspected=""),
        FakeRunner(inspected="sha256:short"),
    ],
)
def test_a_failed_build_raises_and_keeps_the_previous_id_file(settings, runner) -> None:  # type: ignore[no-untyped-def]
    previous = _image_id("previous")
    write_image_id(settings.sandbox_image_id_file, previous)
    with pytest.raises(ImageBuildError) as caught:
        build_image(settings, runner=runner)
    assert read_image_id(settings.sandbox_image_id_file) == previous
    assert str(settings.data_dir) not in str(caught.value)
    if runner.build_code:
        assert b"hash mismatch" in caught.value.output_tail


def test_a_runner_timeout_becomes_a_build_error(settings) -> None:  # type: ignore[no-untyped-def]
    class Hung(FakeRunner):
        def call(self, args, *, timeout_s, max_output_bytes=None):  # type: ignore[no-untyped-def]
            raise DockerTimeout("docker build timed out")

    with pytest.raises(ImageBuildError):
        build_image(settings, runner=Hung())  # type: ignore[arg-type]
    assert not settings.sandbox_image_id_file.exists()


def test_a_missing_or_linked_image_file_is_refused_before_any_docker_call(
    settings, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    for name in IMAGE_FILES:
        scratch = tmp_path / f"image-{name}"
        shutil.copytree(IMAGE_DIR, scratch)
        (scratch / name).unlink()
        runner = FakeRunner()
        with pytest.raises(ImageBuildError):
            build_image(settings, runner=runner, image_dir=scratch)  # type: ignore[arg-type]
        (scratch / name).symlink_to(IMAGE_DIR / name)
        with pytest.raises(ImageBuildError):
            build_image(settings, runner=runner, image_dir=scratch)  # type: ignore[arg-type]
        assert runner.calls == []
    with pytest.raises(ImageBuildError):
        build_image(settings, runner=FakeRunner(), image_dir=Path("relative/image"))  # type: ignore[arg-type]


def test_image_id_reader_refuses_anything_but_one_id_line(tmp_path: Path) -> None:
    path = tmp_path / "image_id"
    good = _image_id("x")
    assert read_image_id(path) is None  # missing
    for content in (good, f"{good}\n\n", f" {good}\n", "sha256:abc\n", f"{good}\n{good}\n", ""):
        path.write_text(content)
        assert read_image_id(path) is None, content
    path.write_text(f"{good}\n")
    assert read_image_id(path) == good
    link = tmp_path / "link"
    link.symlink_to(path)
    assert read_image_id(link) is None  # never follows a link at the file itself
    with pytest.raises(ValueError):
        write_image_id(path, "sha256:nothex")
