# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The real sandbox image build, `docker` (P2-05b acceptance (i); 14 §2 L155, L156, L193).

`build_image(settings)` builds the image from the image directory, records its ID under the
test's own data directory, and the image exists under exactly that ID. A scratch copy of the
image directory whose pins for one package were changed fails on pip's hash check. The build is
the one networked step (it downloads pytest and ruff); no container is run here.

Images carry `sentinel.*` labels; nothing else on the host is touched (L193). The hash values
written into the scratch copy are random, generated at runtime, so the failed build's one cache
layer (the legacy builder's `COPY requirements.txt` step, which cannot carry a label) is unique
to this run; the test removes exactly that layer, by the ID the build itself printed.
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
from pathlib import Path

import pytest

from sentinel.config import load_settings
from sentinel.sandbox import layout
from sentinel.sandbox.builder import IMAGE_DIR, ImageBuildError, build_image, context_digest
from sentinel.sandbox.dockercli import DockerCli
from sentinel.sandbox.image_id import read_image_id

pytestmark = pytest.mark.docker


def _settings(tmp_path: Path):  # type: ignore[no-untyped-def]
    project = tmp_path / "project"
    project.mkdir()
    (project / "sentinel.toml").write_text(
        f'data_dir = ".sentinel"\n\n[sandbox]\nworktree_root = "{tmp_path / "worktrees"}"\n',
        encoding="utf-8",
    )
    return load_settings(project, environ={"HOME": str(tmp_path / "home")})


class SpyRunner(DockerCli):
    """The real runner, recording each argv."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[list[str]] = []
        self.outputs: list[bytes] = []

    def call(self, args, *, timeout_s, max_output_bytes=None):  # type: ignore[no-untyped-def]
        self.calls.append(list(args))
        result = super().call(args, timeout_s=timeout_s, max_output_bytes=max_output_bytes)
        self.outputs.append(result.stdout)
        return result


def test_i_build_image_records_an_id_that_exists_under_exactly_that_id(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    spy = SpyRunner()
    image_id = build_image(settings, runner=spy)
    print(f"\nsandbox image built: {image_id}")
    assert settings.sandbox_image_id_file == settings.data_dir / "sandbox" / "image_id"
    assert read_image_id(settings.sandbox_image_id_file) == image_id
    # The build context was the image directory only.
    assert spy.calls[0][0] == "build" and spy.calls[0][-1] == str(IMAGE_DIR)
    inspected = DockerCli().call(
        ["image", "inspect", "--format", "{{json .}}", "--", image_id], timeout_s=30
    )
    assert inspected.returncode == 0 and not inspected.stdout_truncated
    info = json.loads(inspected.stdout)
    assert info["Id"] == image_id
    labels = info["Config"]["Labels"]
    assert labels["sentinel.image"] == "sandbox"
    assert labels["sentinel.context"] == context_digest(IMAGE_DIR)
    assert info["Config"]["User"] == layout.CONTAINER_USER
    assert info["Config"]["WorkingDir"] == layout.WORKTREE_MOUNT
    assert "PYTHONDONTWRITEBYTECODE=1" in info["Config"]["Env"]
    assert f"sentinel-sandbox:{context_digest(IMAGE_DIR)[:16]}" in info["RepoTags"]


def _change_hashes(text: str, package: str) -> str:
    """Replace every hash of one requirement with a runtime-generated wrong value, so that no
    file pip downloads for it can match (pip accepts any one of a requirement's hashes)."""
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    inside = False
    changed = 0
    for line in lines:
        if re.match(rf"{re.escape(package)}==", line):
            inside = True
        elif line and not line[0].isspace():
            inside = False
        if inside and "--hash=sha256:" in line:
            wrong = secrets.token_hex(32)
            line = re.sub(r"--hash=sha256:[0-9a-f]{64}", f"--hash=sha256:{wrong}", line)
            changed += 1
        out.append(line)
    assert changed >= 1
    return "".join(out)


def test_i_a_scratch_copy_with_a_changed_hash_fails_to_build(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    scratch = tmp_path / "image"
    shutil.copytree(IMAGE_DIR, scratch, ignore=shutil.ignore_patterns("__pycache__"))
    requirements = scratch / "requirements.txt"
    requirements.write_text(_change_hashes(requirements.read_text(), "iniconfig"))
    spy = SpyRunner()
    try:
        with pytest.raises(ImageBuildError) as caught:
            build_image(settings, runner=spy, image_dir=scratch)
        assert b"DO NOT MATCH THE HASHES" in caught.value.output_tail
        assert read_image_id(settings.sandbox_image_id_file) is None
        assert len(spy.calls) == 1  # no inspect after a failed build
    finally:
        _remove_own_cache_layers(spy)


def _remove_own_cache_layers(spy: SpyRunner) -> None:
    """Remove the untagged cache layer a legacy-builder COPY step of this build created. A
    BuildKit build prints no such line and leaves no intermediate image."""
    output = b"".join(spy.outputs).decode("utf-8", "replace")
    created = re.findall(r"Step \d+/\d+ : COPY [^\n]*\n ---> ([0-9a-f]{12})\n", output)
    docker = DockerCli()
    for short in created:
        tags = docker.call(
            ["image", "inspect", "--format", "{{json .RepoTags}}", "--", short], timeout_s=30
        )
        if tags.returncode == 0 and tags.stdout.strip() == b"[]":
            docker.call(["image", "rm", "--", short], timeout_s=60)
