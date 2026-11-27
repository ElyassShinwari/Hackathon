# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The sandbox image builder, `build_image(settings)` (P2-05b).

Sources: 03 §8 (Container, Dependencies); 04 §4.6 Image, TH-18; brief A, P2-05 shared section
(c) and P2-05b item 6; 14 §2 L95, L118, L127, L155, L156, L188, L193.

* It builds the image from `sandbox/image/` through the Docker CLI runner, returns the image ID
  and writes it atomically to `.sentinel/sandbox/image_id`, which the health check reads.
* The build context is the image directory only, never a worktree. Its three files (the
  Dockerfile, the lead's hash-pinned `requirements.txt` and the fixed `pytest.ini`) must be
  plain files; anything else in the directory is never read by the Dockerfile.
* pytest and ruff are installed only from that export, with pip's hash checking and wheels
  only (the Dockerfile); a hash mismatch fails the build (L156).
* The build is the one networked step. It runs no repository or model code, and it is not a
  Sandbox method: only `cli.py` imports this module (`doctor`, wired by P2-10b), so L18's three
  exempt methods stay three (L118). A run only inspects the image and runs it by ID with
  `--pull=never`; it never builds, pulls or installs.
* The image carries `sentinel.*` labels and a `sentinel-sandbox:<context digest>` tag (L193).
  The legacy builder's intermediate containers cannot carry labels; `--force-rm` removes them
  after every build, failed or not.
* A failed build leaves an existing image ID file unchanged.

Test seam: tests pass a fake runner, or a scratch copy of the image directory, by argument
only, never through configuration or the environment (brief A P2-05b item 4).
"""

from __future__ import annotations

import hashlib
import os
import stat
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Final

from sentinel.sandbox.dockercli import DockerCli, DockerCliError
from sentinel.sandbox.image_id import IMAGE_ID_RE, write_image_id

if TYPE_CHECKING:
    from sentinel.config import Settings

__all__ = [
    "BUILD_TIMEOUT_S",
    "IMAGE_DIR",
    "IMAGE_FILES",
    "IMAGE_REPOSITORY",
    "ImageBuildError",
    "build_args",
    "build_image",
    "context_digest",
]

#: The image directory: the whole build context.
IMAGE_DIR: Final = Path(__file__).resolve().parent / "image"
#: The files the Dockerfile uses; each must be a plain file in the image directory.
IMAGE_FILES: Final = ("Dockerfile", "requirements.txt", "pytest.ini")
#: Local tag of the built image; the tag names the context digest.
IMAGE_REPOSITORY: Final = "sentinel-sandbox"
LABEL_IMAGE: Final = "sentinel.image"
LABEL_CONTEXT: Final = "sentinel.context"
#: The build downloads pytest and ruff; no plan figure exists, so this is a proposal.
BUILD_TIMEOUT_S: Final = 900.0
#: Bytes of build output kept, head and tail each.
_BUILD_OUTPUT_BYTES: Final = 256 * 1024
#: Tail of the build output kept on the error for the caller.
_ERROR_TAIL_BYTES: Final = 16 * 1024


class ImageBuildError(Exception):
    """The image was not built or not found under its ID. The message names the step only;
    `output_tail` holds the end of Docker's output, for `doctor` to show."""

    def __init__(self, message: str, *, output_tail: bytes = b"") -> None:
        super().__init__(message)
        self.output_tail = output_tail


def context_digest(image_dir: Path) -> str:
    """SHA-256 over the image files' names and contents. Refuses a missing file, a symlink or
    any other non-regular file, so the context is exactly what was checked."""
    digest = hashlib.sha256()
    for name in IMAGE_FILES:
        path = image_dir / name
        try:
            info = os.lstat(path)
        except OSError:
            raise ImageBuildError(f"image file {name} is missing") from None
        if not stat.S_ISREG(info.st_mode):
            raise ImageBuildError(f"image file {name} is not a plain file")
        data = path.read_bytes()
        digest.update(name.encode("ascii") + b"\0" + str(len(data)).encode("ascii") + b"\0")
        digest.update(data)
    return digest.hexdigest()


def build_args(image_dir: Path, iid_file: Path, digest: str) -> list[str]:
    """The fixed `docker build` argv (after the binary). Nothing in it comes from a run."""
    return [
        "build",
        "--force-rm",
        "--rm",
        "--iidfile",
        str(iid_file),
        "--label",
        f"{LABEL_IMAGE}=sandbox",
        "--label",
        f"{LABEL_CONTEXT}={digest}",
        "--tag",
        f"{IMAGE_REPOSITORY}:{digest[:16]}",
        "--file",
        str(image_dir / "Dockerfile"),
        "--",
        str(image_dir),
    ]


def _private_dir(path: Path) -> Path:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise ImageBuildError("the sandbox data directory is not a plain directory of this user")
    return path


def _read_iid(path: Path) -> str:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
    except OSError:
        raise ImageBuildError("docker build wrote no image ID") from None
    try:
        raw = os.read(fd, 256)
    finally:
        os.close(fd)
    text = raw.decode("ascii", "replace").strip()
    if IMAGE_ID_RE.fullmatch(text) is None:
        raise ImageBuildError("docker build wrote a malformed image ID")
    return text


def build_image(
    settings: Settings,
    *,
    runner: DockerCli | None = None,
    image_dir: Path | None = None,
) -> str:
    """Build the sandbox image, write its ID to `.sentinel/sandbox/image_id` and return it.

    Only `doctor` calls it (14 L118, L155). Raises `ImageBuildError` when the build fails, the
    output holds no valid image ID, or the image is not found under that ID; the image ID file
    is then left as it was.
    """
    directory = IMAGE_DIR if image_dir is None else Path(image_dir)
    if not directory.is_absolute():
        raise ImageBuildError("the image directory must be an absolute path")
    digest = context_digest(directory)
    docker = DockerCli() if runner is None else runner
    target = settings.sandbox_image_id_file
    work = _private_dir(target.parent)
    with tempfile.TemporaryDirectory(dir=work, prefix=".build-") as scratch:
        iid_file = Path(scratch) / "iid"
        try:
            result = docker.call(
                build_args(directory, iid_file, digest),
                timeout_s=BUILD_TIMEOUT_S,
                max_output_bytes=_BUILD_OUTPUT_BYTES,
            )
        except DockerCliError as exc:
            raise ImageBuildError(f"docker build did not complete: {exc}") from None
        if result.returncode != 0:
            tail = (result.stdout + b"\n" + result.stderr)[-_ERROR_TAIL_BYTES:]
            raise ImageBuildError(
                f"docker build failed (exit status {result.returncode})", output_tail=tail
            )
        built = _read_iid(iid_file)
    try:
        inspected = docker.call(
            ["image", "inspect", "--format", "{{.Id}}", "--", built],
            timeout_s=settings.sandbox.docker_call_timeout_s,
        )
    except DockerCliError as exc:
        raise ImageBuildError(f"docker image inspect did not complete: {exc}") from None
    image_id = inspected.stdout.decode("ascii", "replace").strip()
    if (
        inspected.returncode != 0
        or inspected.stdout_truncated
        or IMAGE_ID_RE.fullmatch(image_id) is None
    ):
        raise ImageBuildError("the built image was not found under its ID")
    write_image_id(target, image_id)
    return image_id
