# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""SPDX and copyright header check (CLAUDE.md conventions; 13 §2 L1, L2; 14 §2 L94, L127).

Every file we write in scope starts with two comment lines, in that language's comment form:
the SPDX line, then the copyright line. Scope: .py (tests included), .sh, .toml, .yml/.yaml,
.html, .css, .js, .ini and Dockerfile. Not checked: .md (prompts included, L65), .json,
uv.lock and other suffixes outside the list, and everything under the top-level fixtures/,
traces/ and trap_pack/ directories, because a header there would change the inputs that
SENTINEL reads. Allowed before the header: a shebang, a Python encoding line, Dockerfile
parser directives and an HTML doctype.

Run alone with: uv run pytest -q tests/unit/test_spdx_headers.py
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SPDX_TEXT = "SPDX-License-Identifier: Apache-2.0"
COPYRIGHT_TEXT = "Copyright (C) 2026 Elyass Shinwari and Ruthler Louis"

EXEMPT_TOP_LEVEL_DIRS = frozenset({"fixtures", "traces", "trap_pack"})

_HASH = (("# ", ""),)
COMMENT_FORMS: dict[str, tuple[tuple[str, str], ...]] = {
    ".py": _HASH,
    ".sh": _HASH,
    ".toml": _HASH,
    ".yml": _HASH,
    ".yaml": _HASH,
    ".ini": (("# ", ""), ("; ", "")),
    ".js": (("// ", ""), ("/* ", " */")),
    ".css": (("/* ", " */"),),
    ".html": (("<!-- ", " -->"),),
}

_SHEBANG = re.compile(r"^#!")
_PY_ENCODING = re.compile(r"^[ \t\f]*#.*?coding[:=][ \t]*[-\w.]+")
_DOCKER_DIRECTIVE = re.compile(r"^#\s*(syntax|escape|check)\s*=", re.IGNORECASE)
_HTML_DOCTYPE = re.compile(r"^<!doctype\s", re.IGNORECASE)

# Used only when the tree is not a git checkout (for example an unpacked archive).
_WALK_SKIP_DIRS = frozenset(
    {"__pycache__", "node_modules", "build", "dist", "venv", "env", "htmlcov", "site"}
)


def _is_dockerfile(path: Path) -> bool:
    name = path.name
    return name == "Dockerfile" or name.startswith("Dockerfile.") or name.endswith(".Dockerfile")


def comment_forms(path: Path) -> tuple[tuple[str, str], ...] | None:
    """Comment forms for a file in scope, or None when the file is not checked."""
    if _is_dockerfile(path):
        return _HASH
    return COMMENT_FORMS.get(path.suffix.lower())


def is_exempt(relative: Path) -> bool:
    return bool(relative.parts) and relative.parts[0] in EXEMPT_TOP_LEVEL_DIRS


def _is_preamble(index: int, line: str, path: Path) -> bool:
    if index == 0 and _SHEBANG.match(line):
        return True
    if path.suffix == ".py" and index < 2 and _PY_ENCODING.match(line):
        return True
    if _is_dockerfile(path):
        return bool(_DOCKER_DIRECTIVE.match(line))
    return path.suffix.lower() == ".html" and bool(_HTML_DOCTYPE.match(line))


def _is_comment(line: str, text: str, forms: tuple[tuple[str, str], ...]) -> bool:
    return any(line == f"{start}{text}{end}" for start, end in forms)


def header_problem(path: Path, content: str) -> str | None:
    """Return why the header of `content` is wrong for `path`, or None when it is right."""
    forms = comment_forms(path)
    if forms is None:
        return None
    lines = [line.rstrip() for line in content.splitlines()[:8]]
    index = 0
    while index < len(lines) and _is_preamble(index, lines[index], path):
        index += 1
    if index >= len(lines) or not _is_comment(lines[index], SPDX_TEXT, forms):
        return f"line {index + 1} is not the SPDX line"
    if index + 1 >= len(lines) or not _is_comment(lines[index + 1], COPYRIGHT_TEXT, forms):
        return f"line {index + 2} is not the copyright line"
    return None


def _git_files(root: Path) -> list[Path] | None:
    git = shutil.which("git")
    if git is None or not (root / ".git").exists():
        return None
    result = subprocess.run(
        [git, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root,
        capture_output=True,
        timeout=60,
        check=False,
    )
    if result.returncode != 0:
        return None
    names = result.stdout.decode("utf-8", errors="surrogateescape").split("\0")
    return [Path(name) for name in names if name]


def _walked_files(root: Path) -> list[Path]:
    found: list[Path] = []
    for directory, subdirs, files in os.walk(root):
        relative_dir = Path(directory).relative_to(root)
        subdirs[:] = [
            d
            for d in subdirs
            if d not in _WALK_SKIP_DIRS
            and not d.endswith(".egg-info")
            and (not d.startswith(".") or d == ".github")
        ]
        found.extend(relative_dir / name for name in files)
    return found


def files_in_scope(root: Path) -> list[Path]:
    candidates = _git_files(root)
    if candidates is None:
        candidates = _walked_files(root)
    return sorted(
        relative
        for relative in set(candidates)
        if not is_exempt(relative)
        and comment_forms(relative) is not None
        and (root / relative).is_file()
    )


def test_every_file_in_scope_has_the_header() -> None:
    scanned = files_in_scope(REPO_ROOT)
    # Guard against a vacuous pass: the check must see files we know are in scope.
    for known in ("pyproject.toml", "src/sentinel/__init__.py", "tests/unit/test_spdx_headers.py"):
        assert Path(known) in scanned, f"SPDX check did not scan {known}"
    problems = []
    for relative in scanned:
        content = (REPO_ROOT / relative).read_text(encoding="utf-8", errors="replace")
        problem = header_problem(relative, content)
        if problem is not None:
            problems.append(f"{relative}: {problem}")
    assert not problems, "Missing or wrong SPDX/copyright header:\n" + "\n".join(problems)


def test_check_rejects_a_file_without_the_header() -> None:
    """The check itself fails when a header is removed or altered."""
    good_py = f"# {SPDX_TEXT}\n# {COPYRIGHT_TEXT}\n\nVALUE = 1\n"
    assert header_problem(Path("src/sentinel/x.py"), good_py) is None
    assert header_problem(Path("src/sentinel/x.py"), "VALUE = 1\n") is not None
    assert header_problem(Path("src/sentinel/x.py"), f"# {SPDX_TEXT}\nVALUE = 1\n") is not None
    wrong_holder = f"# {SPDX_TEXT}\n# Copyright (C) 2026 Someone Else\n"
    assert header_problem(Path("a.toml"), wrong_holder) is not None
    swapped = f"# {COPYRIGHT_TEXT}\n# {SPDX_TEXT}\n"
    assert header_problem(Path("a.yml"), swapped) is not None


def test_check_accepts_each_comment_form_and_preamble() -> None:
    assert header_problem(Path("x.sh"), f"#!/bin/sh\n# {SPDX_TEXT}\n# {COPYRIGHT_TEXT}\n") is None
    assert header_problem(Path("p.ini"), f"; {SPDX_TEXT}\n; {COPYRIGHT_TEXT}\n") is None
    assert header_problem(Path("a.js"), f"// {SPDX_TEXT}\n// {COPYRIGHT_TEXT}\n") is None
    assert header_problem(Path("a.css"), f"/* {SPDX_TEXT} */\n/* {COPYRIGHT_TEXT} */\n") is None
    html = f"<!doctype html>\n<!-- {SPDX_TEXT} -->\n<!-- {COPYRIGHT_TEXT} -->\n"
    assert header_problem(Path("index.html"), html) is None
    dockerfile = f"# syntax=docker/dockerfile:1\n# {SPDX_TEXT}\n# {COPYRIGHT_TEXT}\n"
    assert header_problem(Path("src/sentinel/sandbox/image/Dockerfile"), dockerfile) is None
    # A wrong comment form for the language is rejected.
    assert header_problem(Path("a.css"), f"# {SPDX_TEXT}\n# {COPYRIGHT_TEXT}\n") is not None


def test_scope_and_exemptions() -> None:
    assert is_exempt(Path("fixtures/roombook/roombook/core.py"))
    assert is_exempt(Path("traces/s01.jsonl"))
    assert is_exempt(Path("trap_pack/official/item.html"))
    assert not is_exempt(Path("tests/unit/test_spdx_headers.py"))
    for unchecked in ("README.md", "src/sentinel/prompts/fixer.md", "a.json", "uv.lock"):
        assert comment_forms(Path(unchecked)) is None
    for checked in ("a.py", "b.sh", "c.toml", "d.yml", "e.yaml", "f.html", "g.css", "h.js"):
        assert comment_forms(Path(checked)) is not None
    assert comment_forms(Path("pytest.ini")) is not None
    assert comment_forms(Path("src/sentinel/sandbox/image/Dockerfile")) is not None
