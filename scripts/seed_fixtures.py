# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Seed a scenario source repository from the fixture library.

Creates a bare git repository with branch ``main``: commit 1 is the clean library, commit 2 is
the same plus the scenario's bug patch. The result is deterministic: fixed identity, fixed
timestamps, sorted files, fixed file modes, no hooks and no user or system git configuration.

Dev tooling for the operator (the lead). Tests and checks seed into temporary directories outside
the checkout; only the operator command writes ``.sentinel/sources/<repo_id>/``. The seeder never
touches the network, never edits ``sentinel.toml`` and never writes under ``mirrors/``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LIBRARY = REPO_ROOT / "fixtures" / "roombook"
DEFAULT_SCENARIOS = REPO_ROOT / "fixtures" / "scenarios"
DEFAULT_DEST_ROOT = Path(".sentinel") / "sources"

FIXTURE_NAME = "Fixture Maintainer"
FIXTURE_EMAIL = "maintainer@example.org"
BASE_DATE = "2026-09-01T09:00:00+0000"
BUG_DATE = "2026-09-15T14:30:00+0000"
BASE_MESSAGE = "Initial import of the roombook library"
BUG_MESSAGE = "Simplify availability helper"
MARKER = "SENTINEL fixture source repository (seed_fixtures.py)\n"

TEST_COMMAND = "pytest"
LINT_COMMAND = "ruff check --no-cache ."

_SKIP_DIRS = {"__pycache__", ".pytest_cache", ".ruff_cache", ".git"}
_SKIP_SUFFIXES = {".pyc", ".pyo"}
_REPO_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")
_SCENARIO_ID = re.compile(r"S\d{2}")


class SeedError(Exception):
    """A seeding precondition failed."""


@dataclass(frozen=True)
class SeededRepo:
    repo_id: str
    path: Path
    base_commit: str
    tip_commit: str


def _git_executable() -> str:
    found = shutil.which("git")
    if found is None:
        raise SeedError("git is not installed")
    return found


def _git_env(home: Path, date: str) -> dict[str, str]:
    """A cleared environment: nothing from the developer's git setup leaks in."""
    return {
        "PATH": str(Path(_git_executable()).parent),
        "HOME": str(home),
        "LC_ALL": "C",
        "TZ": "UTC",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_AUTHOR_NAME": FIXTURE_NAME,
        "GIT_AUTHOR_EMAIL": FIXTURE_EMAIL,
        "GIT_AUTHOR_DATE": date,
        "GIT_COMMITTER_NAME": FIXTURE_NAME,
        "GIT_COMMITTER_EMAIL": FIXTURE_EMAIL,
        "GIT_COMMITTER_DATE": date,
    }


def _git(
    git_dir: Path, work: Path, env: dict[str, str], *args: str, check: bool = True
) -> str:
    cmd = [
        _git_executable(),
        "-c", f"core.hooksPath={os.devnull}",
        "-c", "core.autocrlf=false",
        "-c", "core.bare=false",
        "-c", "commit.gpgsign=false",
        "-c", "gc.auto=0",
        f"--git-dir={git_dir}",
        f"--work-tree={work}",
        *args,
    ]
    result = subprocess.run(
        cmd, cwd=work, env=env, capture_output=True, text=True, check=False, timeout=120
    )
    if check and result.returncode != 0:
        raise SeedError(f"git {args[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def _library_files(library: Path) -> list[Path]:
    """Relative paths of the library files, sorted, without caches and bytecode."""
    found: list[Path] = []
    for path in library.rglob("*"):
        rel = path.relative_to(library)
        if any(part in _SKIP_DIRS for part in rel.parts):
            continue
        if path.is_file() and path.suffix not in _SKIP_SUFFIXES:
            found.append(rel)
    return sorted(found, key=lambda p: p.as_posix())


def _populate(work: Path, library: Path) -> None:
    for rel in _library_files(library):
        target = work / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((library / rel).read_bytes())
        target.chmod(0o644)


def _is_our_repo(path: Path) -> bool:
    description = path / "description"
    return (
        (path / "HEAD").is_file()
        and (path / "objects").is_dir()
        and description.is_file()
        and description.read_text(encoding="utf-8") == MARKER
    )


def _prepare_destination(dest: Path, recreate: bool) -> None:
    if dest.exists():
        if not recreate:
            raise SeedError(f"{dest} already exists; use --recreate to replace a seeded repository")
        if not _is_our_repo(dest):
            raise SeedError(f"{dest} is not a repository created by this seeder; refusing to remove it")
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)


def _scenario_patch(scenarios_dir: Path, scenario: str) -> tuple[Path | None, str]:
    """The bug patch of a scenario (None when it has no injected bug) and its commit message.

    A scenario folder without ``scenario.json`` keeps the P2-07 behaviour: ``bug.patch`` must
    exist. With ``scenario.json``, ``"bug_patch": null`` means a bug-free repository.
    """
    folder = scenarios_dir / scenario
    meta_file = folder / "scenario.json"
    if not meta_file.is_file():
        patch = folder / "bug.patch"
        if not patch.is_file():
            raise SeedError(f"no bug patch for scenario {scenario}: {patch}")
        return patch, BUG_MESSAGE
    try:
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SeedError(f"unreadable scenario.json for {scenario}: {exc}") from exc
    name = meta.get("bug_patch") if isinstance(meta, dict) else None
    if name is None:
        return None, BUG_MESSAGE
    if not isinstance(name, str) or "/" in name or "\\" in name:
        raise SeedError(f"invalid bug_patch name for scenario {scenario}")
    patch = folder / name
    if not patch.is_file():
        raise SeedError(f"no bug patch for scenario {scenario}: {patch}")
    message = meta.get("bug_commit")
    return patch, message if isinstance(message, str) and message else BUG_MESSAGE


def seed_one(
    scenario: str,
    repo_id: str,
    dest: Path,
    library: Path = DEFAULT_LIBRARY,
    scenarios_dir: Path = DEFAULT_SCENARIOS,
    recreate: bool = False,
    bug_message: str | None = None,
) -> SeededRepo:
    """Create one source repository at dest and return its commit IDs."""
    if not _REPO_ID.fullmatch(repo_id):
        raise SeedError(f"invalid repo id: {repo_id!r}")
    if not _SCENARIO_ID.fullmatch(scenario):
        raise SeedError(f"invalid scenario id: {scenario!r}")
    patch, scenario_message = _scenario_patch(scenarios_dir, scenario)
    if bug_message is None:
        bug_message = scenario_message
    elif not bug_message.strip():
        raise SeedError("bug message must not be empty")
    if not library.is_dir():
        raise SeedError(f"library not found: {library}")
    given = Path(dest)
    # git runs with its own scratch working directory, so a relative destination must be made
    # absolute here; otherwise git would create the repository inside the scratch directory.
    dest = given.absolute()
    library = Path(library).absolute()
    scenarios_dir = Path(scenarios_dir).absolute()
    patch = patch.absolute() if patch is not None else None
    _prepare_destination(dest, recreate)

    created = False
    try:
        with tempfile.TemporaryDirectory(prefix="seed-fixtures-") as scratch_name:
            scratch = Path(scratch_name)
            work = scratch / "work"
            work.mkdir()
            template = scratch / "template"
            template.mkdir()
            home = scratch / "home"
            home.mkdir()
            env = _git_env(home, BASE_DATE)

            init = subprocess.run(
                [_git_executable(), "init", "--bare", "--quiet", "--initial-branch=main",
                 f"--template={template}", str(dest)],
                cwd=scratch, env=env, capture_output=True, text=True, check=False, timeout=120,
            )
            created = dest.exists()
            if init.returncode != 0:
                raise SeedError(f"git init failed: {init.stderr.strip()}")
            (dest / "description").write_text(MARKER, encoding="utf-8")

            _populate(work, library)
            _git(dest, work, env, "add", "-A")
            _git(dest, work, env, "commit", "--quiet", "--no-verify", "-m", BASE_MESSAGE)
            base = _git(dest, work, env, "rev-parse", "HEAD")

            if patch is None:
                # A scenario without an injected bug: the repository is the clean library.
                tip = base
            else:
                env = _git_env(home, BUG_DATE)
                _git(dest, work, env, "apply", "--whitespace=nowarn", str(patch.resolve()))
                _git(dest, work, env, "add", "-A")
                _git(dest, work, env, "commit", "--quiet", "--no-verify", "-m", bug_message)
                tip = _git(dest, work, env, "rev-parse", "HEAD")
    except BaseException:
        if created and dest.exists() and _is_our_repo(dest):
            shutil.rmtree(dest, ignore_errors=True)
        raise
    return SeededRepo(repo_id=repo_id, path=given, base_commit=base, tip_commit=tip)


def repo_ids(base_id: str, copies: int) -> list[str]:
    """One ID for one copy; base-1 .. base-N for several (separate repositories, J-15)."""
    if copies < 1:
        raise SeedError("copies must be at least 1")
    if copies == 1:
        return [base_id]
    return [f"{base_id}-{i}" for i in range(1, copies + 1)]


def seed(
    scenario: str,
    repo_id: str,
    dest_root: Path = DEFAULT_DEST_ROOT,
    copies: int = 1,
    library: Path = DEFAULT_LIBRARY,
    scenarios_dir: Path = DEFAULT_SCENARIOS,
    recreate: bool = False,
    bug_message: str | None = None,
) -> list[SeededRepo]:
    """Seed N independent source repositories under dest_root/<repo_id>."""
    ids = repo_ids(repo_id, copies)
    dest_root = Path(dest_root)
    for rid in ids:
        if (dest_root / rid).exists() and not recreate:
            raise SeedError(f"{dest_root / rid} already exists; use --recreate to replace it")
    return [
        seed_one(scenario, rid, dest_root / rid, library, scenarios_dir, recreate, bug_message)
        for rid in ids
    ]


def registry_entry(repo: SeededRepo) -> str:
    """The [repos.<repo_id>] entry for the lead to add to sentinel.toml (it is only printed)."""
    return (
        f"# tip {repo.tip_commit} (base {repo.base_commit})\n"
        f"[repos.{repo.repo_id}]\n"
        f'source = "{repo.path.as_posix()}"\n'
        'default_branch = "main"\n'
        f'test_command = "{TEST_COMMAND}"\n'
        f'lint_command = "{LINT_COMMAND}"\n'
    )


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Seed scenario source repositories (base commit plus one bug commit)."
    )
    p.add_argument("--scenario", default="S01", help="scenario ID S01 to S19 (default S01); S05 is not built")
    p.add_argument("--repo-id", default=None,
                   help="repository ID (default roombook-<scenario in lower case>)")
    p.add_argument("--dest-root", type=Path, default=DEFAULT_DEST_ROOT,
                   help="parent directory of the source repositories (default .sentinel/sources)")
    p.add_argument("--copies", type=int, default=1,
                   help="number of independent copies, IDs get a numeric suffix when above 1")
    p.add_argument("--library", type=Path, default=DEFAULT_LIBRARY,
                   help="library directory to seed (default fixtures/roombook)")
    p.add_argument("--scenarios-dir", type=Path, default=DEFAULT_SCENARIOS,
                   help="directory holding the scenario folders (default fixtures/scenarios)")
    p.add_argument("--bug-message", default=None,
                   help="override the bug commit message")
    p.add_argument("--recreate", action="store_true",
                   help="replace a repository this seeder created earlier")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        repo_id = args.repo_id or f"roombook-{args.scenario.lower()}"
        repos = seed(args.scenario, repo_id, args.dest_root, args.copies, args.library,
                     scenarios_dir=args.scenarios_dir, recreate=args.recreate,
                     bug_message=args.bug_message)
    except SeedError as exc:
        print(f"seed_fixtures: {exc}", file=sys.stderr)
        return 1
    for repo in repos:
        print(registry_entry(repo))
    return 0


if __name__ == "__main__":
    sys.exit(main())
