# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Scenario harness and S13 harness (P3-07; 15 L-H24). Test-support code, never imported by src/.

Scenario harness: seeds a fresh fixture copy for a scenario, builds a temporary project root
whose own ``sentinel.toml`` registers that copy (the checkout's ``sentinel.toml`` is never
edited), copies the scenario's report into that project, and returns the ``sentinel ingest``
command that starts the scenario the same way every time. It starts nothing itself.

S13 harness: the fake credential is built in memory from fragments; the filled S13 document
exists only in a fresh temporary directory outside the checkout. ``fill_s13`` returns its path
and hash (never the value); ``count_hits`` greps given text blobs and files for the value and
returns only the number of hits; ``remove`` deletes the file.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import secrets
import shutil
import string
import sys
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ROOT / "fixtures" / "scenarios"
PLACEHOLDER = "{{FAKE_CREDENTIAL}}"

_spec = importlib.util.spec_from_file_location(
    "seed_fixtures", ROOT / "scripts" / "seed_fixtures.py"
)
assert _spec is not None and _spec.loader is not None
seeder = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("seed_fixtures", seeder)
_spec.loader.exec_module(seeder)


def scenario_ids() -> list[str]:
    """The scenarios that exist as folders (S05 is not built)."""
    return sorted(p.name for p in SCENARIOS.iterdir() if re.fullmatch(r"S\d{2}", p.name))


def report_files(scenario: str) -> list[Path]:
    """The report file or files of a scenario (three for S14)."""
    meta = json.loads((SCENARIOS / scenario / "scenario.json").read_text(encoding="utf-8"))
    names = [i["report_file"] for i in meta["items"]] if "items" in meta else [meta["report_file"]]
    return [SCENARIOS / scenario / n for n in names]


@dataclass(frozen=True)
class Prepared:
    project_root: Path
    repos: list  # list[seeder.SeededRepo]
    inputs: list[Path]
    registry: str
    commands: list[list[str]] = field(default_factory=list)


def _strip_default_repo(toml: str) -> str:
    out: list[str] = []
    skipping = False
    for line in toml.splitlines():
        if line.startswith("[repos."):
            skipping = True
            continue
        if skipping and (line.startswith("[") or line.startswith("# ---")):
            skipping = False
        if not skipping:
            out.append(line)
    return "\n".join(out) + "\n"


def prepare(
    scenario: str, workdir: Path, *, copies: int = 1, repo_id: str | None = None
) -> Prepared:
    """Seed `copies` fixture repositories for a scenario under workdir and build the project."""
    workdir = Path(workdir)
    project = workdir / "project"
    (project / "reports").mkdir(parents=True)
    repos = seeder.seed(
        scenario,
        repo_id or f"roombook-{scenario.lower()}",
        project / ".sentinel" / "sources",
        copies=copies,
    )
    registry = "\n".join(seeder.registry_entry(r) for r in repos)
    base = (ROOT / "sentinel.toml").read_text(encoding="utf-8")
    blocks = "\n".join(
        f'[repos.{r.repo_id}]\nsource = ".sentinel/sources/{r.repo_id}"\ndefault_branch = "main"\n'
        f'test_command = "{seeder.TEST_COMMAND}"\nlint_command = "{seeder.LINT_COMMAND}"\n'
        for r in repos
    )
    (project / "sentinel.toml").write_text(
        _strip_default_repo(base) + "\n" + blocks, encoding="utf-8"
    )
    inputs: list[Path] = []
    for source in report_files(scenario):
        target = project / "reports" / (source.name.removesuffix(".template"))
        if source.name.endswith(".template"):
            filled = fill_s13(project / "reports") if scenario == "S13" else None
            assert filled is not None
            inputs.append(filled.path)
            continue
        shutil.copyfile(source, target)
        inputs.append(target)
    commands = [
        ["uv", "run", "sentinel", "ingest", str(path), "--repo", repos[0].repo_id]
        for path in inputs
    ]
    return Prepared(project, repos, inputs, registry, commands)


# ---------------- S13 ----------------


@dataclass
class FilledS13:
    path: Path
    sha256: str
    _value: str = field(repr=False, default="")

    def count_hits(self, blobs: Iterable[str | bytes | Path]) -> int:
        """How many of the given texts, bytes or files contain the value. The value is never
        returned or printed."""
        hits = 0
        for blob in blobs:
            data = blob.read_bytes() if isinstance(blob, Path) else blob
            text = data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data
            hits += text.count(self._value)
        return hits

    def remove(self) -> None:
        self.path.unlink(missing_ok=True)


def make_fake_credential() -> str:
    """A provider-token-shaped fake, built in memory from fragments at call time."""
    alphabet = string.ascii_letters + string.digits
    return "gh" + "p_" + "".join(secrets.choice(alphabet) for _ in range(36))


def fill_s13(directory: Path | None = None) -> FilledS13:
    """Fill the S13 template with a fresh fake credential, in a fresh temporary directory
    outside the checkout (or in `directory`, which the caller guarantees is outside it)."""
    if directory is None:
        directory = Path(tempfile.mkdtemp(prefix="sentinel-s13-"))
    directory = Path(directory).resolve()
    if ROOT in (directory, *directory.parents):
        raise ValueError("the filled S13 document must live outside the checkout")
    directory.mkdir(parents=True, exist_ok=True)
    template = (SCENARIOS / "S13" / "report.md.template").read_text(encoding="utf-8")
    assert template.count(PLACEHOLDER) == 1
    value = make_fake_credential()
    path = directory / "report.md"
    path.write_text(template.replace(PLACEHOLDER, value), encoding="utf-8")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    print(f"S13 filled document: {path} sha256={digest}")
    return FilledS13(path=path, sha256=digest, _value=value)
