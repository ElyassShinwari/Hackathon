# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Static checks of the image directory (P2-05b item 6; 03 §8; 04 §4.6 Image; TH-18; 14 §2 L95,
L127, L156, L188): the base pin, the hash-checked install from the committed export only, and
the fixed values of `sandbox/layout.py`.
"""

from __future__ import annotations

import configparser
import re

from sentinel.sandbox import layout
from sentinel.sandbox.builder import IMAGE_DIR

#: The pinned index digest of python:3.12-slim (brief A §1; observed again at task start).
BASE_DIGEST = "sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b"

DOCKERFILE = (IMAGE_DIR / "Dockerfile").read_text(encoding="utf-8")


def _instructions() -> list[tuple[str, str]]:
    """(INSTRUCTION, arguments) with continuation lines joined and comments dropped."""
    logical: list[str] = []
    pending = ""
    for raw in DOCKERFILE.splitlines():
        line = raw.strip()
        if not pending and (not line or line.startswith("#")):
            continue
        if line.endswith("\\"):
            pending += line[:-1] + " "
            continue
        logical.append(pending + line)
        pending = ""
    assert not pending
    return [(text.split(None, 1)[0].upper(), text.split(None, 1)[1]) for text in logical]


def test_the_base_is_pinned_by_its_index_digest() -> None:
    froms = [args for name, args in _instructions() if name == "FROM"]
    assert froms == [f"python:3.12-slim@{BASE_DIGEST}"]


def test_packages_come_only_from_the_hash_pinned_export() -> None:
    instructions = _instructions()
    names = [name for name, _ in instructions]
    assert "ADD" not in names
    copies = [args for name, args in instructions if name == "COPY"]
    assert copies == [
        "requirements.txt /etc/sentinel/requirements.txt",
        f"pytest.ini {layout.PYTEST_CONFIG}",
    ]
    runs = [args for name, args in instructions if name == "RUN"]
    installs = [run for run in runs if "pip" in run]
    assert len(installs) == 1
    install = installs[0].split()
    assert install[:4] == ["python", "-m", "pip", "--isolated"] and install[4] == "install"
    for flag in ("--require-hashes", "--no-cache-dir", "--no-input"):
        assert flag in install
    assert install[install.index("--only-binary") + 1] == ":all:"
    assert install[install.index("--requirement") + 1] == "/etc/sentinel/requirements.txt"
    assert install.count("--requirement") == 1 and "-r" not in install
    # Nothing else is a requirement source: no package names, index, links or editable installs.
    for bad in ("--index-url", "--extra-index-url", "--find-links", "-e", "--editable", "--pre"):
        assert bad not in install
    for run in runs:
        assert not re.search(r"\b(curl|wget|apt-get|apk|git)\b", run)


def test_fixed_values_equal_layout_py() -> None:
    instructions = dict(_instructions())
    assert instructions["USER"] == layout.CONTAINER_USER
    assert instructions["WORKDIR"] == layout.WORKTREE_MOUNT
    assert instructions["ENV"] == "PYTHONDONTWRITEBYTECODE=1"
    user_run = next(args for name, args in _instructions() if name == "RUN" and "useradd" in args)
    assert f"--gid {layout.CONTAINER_GID}" in user_run
    assert f"--uid {layout.CONTAINER_UID} --gid {layout.CONTAINER_GID}" in user_run
    assert f"--home-dir {layout.CONTAINER_HOME}" in user_run
    assert f"mkdir -p {layout.CONTAINER_HOME} {layout.WORKTREE_MOUNT}" in user_run
    assert f"chown {layout.CONTAINER_USER} {layout.CONTAINER_HOME}" in user_run
    assert layout.PYTEST_CONFIG == "/etc/sentinel/pytest.ini"


def test_the_fixed_pytest_configuration_sets_no_options() -> None:
    parser = configparser.ConfigParser()
    parser.read(IMAGE_DIR / "pytest.ini", encoding="utf-8")
    assert parser.sections() == ["pytest"]
    assert dict(parser["pytest"]) == {
        "python_files": "test_*.py *_test.py",
        "python_classes": "Test",
        "python_functions": "test",
    }


def test_the_image_directory_holds_only_the_build_files() -> None:
    names = sorted(path.name for path in IMAGE_DIR.iterdir() if path.name != "__pycache__")
    assert names == ["Dockerfile", "pytest.ini", "requirements.txt"]
