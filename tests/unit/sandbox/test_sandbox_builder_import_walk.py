# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The import walk over all of `src/sentinel` (P2-05b acceptance (h); 14 §2 L118, L165, L187,
L189 N8; CLAUDE.md "never add a bypass").

* The builder is imported by `sentinel.cli` at most (so never by `orchestrator/`, `tools/`,
  `forge/` or `llm/`, L118).
* The worktree manager is imported by the Sandbox class module only: at most one module, inside
  `sentinel/sandbox/`, defining the class with the seven Sandbox methods (P2-05a's module; its
  name is P2-05a's choice, so the rule is structural).
* The Docker CLI runner is imported by nothing outside `sentinel/sandbox/`.
* The materialiser is imported by the worktree manager only.

An import is any `import` or `from ... import` (relative ones resolved), a string naming the
module (as `importlib.import_module` or a seam path would), or a `SEAM_PATHS["build_image"]`
lookup. `domain/seams.py` only declares where the seam lives, so its string is not an import.
"""

from __future__ import annotations

import ast
import re
import shutil
from pathlib import Path

from sentinel.domain.sandbox import SANDBOX_ACTION_METHODS, SANDBOX_PERMIT_EXEMPT_METHODS

SRC = Path(__file__).resolve().parents[3] / "src" / "sentinel"
BUILDER = "sentinel.sandbox.builder"
MANAGER = "sentinel.sandbox.worktree"
RUNNER = "sentinel.sandbox.dockercli"
MATERIALISER = "sentinel.sandbox.materialise"
WATCHED = (BUILDER, MANAGER, RUNNER, MATERIALISER)
SEAM_DECLARATION = "sentinel.domain.seams"
SANDBOX_METHODS = SANDBOX_ACTION_METHODS | SANDBOX_PERMIT_EXEMPT_METHODS


def _module_name(path: Path, root: Path) -> str:
    parts = list(path.relative_to(root.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _docstrings(tree: ast.Module) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def imports_of(path: Path, root: Path) -> set[str]:
    """Every watched module that `path` imports, in any of the forms the docstring lists."""
    module = _module_name(path, root)
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip = _docstrings(tree)
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                anchor = package.split(".")[: len(package.split(".")) - (node.level - 1)]
                base = ".".join([*anchor, *([node.module] if node.module else [])])
            else:
                base = node.module or ""
            names.add(base)
            names.update(f"{base}.{alias.name}" for alias in node.names)
        elif (
            isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip
        ):
            if module != SEAM_DECLARATION:
                names.add(re.split(r"[:\s]", node.value.strip(), maxsplit=1)[0])
        elif (
            isinstance(node, ast.Subscript)
            and isinstance(node.slice, ast.Constant)
            and node.slice.value == "build_image"
        ):
            names.add(BUILDER)
    found = set()
    for target in WATCHED:
        if target != module and any(n == target or n.startswith(target + ".") for n in names):
            found.add(target)
    return found


def walk(root: Path) -> dict[str, set[str]]:
    """{watched module: the modules that import it} over every .py file below `root`."""
    importers: dict[str, set[str]] = {target: set() for target in WATCHED}
    for path in sorted(root.rglob("*.py")):
        for target in imports_of(path, root):
            importers[target].add(_module_name(path, root))
    return importers


def _defines_the_sandbox_class(module: str, root: Path) -> bool:
    relative = Path(*module.split(".")[1:])
    path = root / relative.with_suffix(".py")
    if not path.exists():
        path = root / relative / "__init__.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            methods = {item.name for item in node.body if isinstance(item, ast.FunctionDef)}
            if SANDBOX_METHODS <= methods:
                return True
    return False


def violations(root: Path) -> list[str]:
    importers = walk(root)
    problems: list[str] = []
    extra = importers[BUILDER] - {"sentinel.cli"}
    if extra:
        problems.append(f"builder imported by {sorted(extra)} (only sentinel.cli may, L118)")
    managers = importers[MANAGER]
    if len(managers) > 1:
        problems.append(f"worktree manager imported by {sorted(managers)} (one module only)")
    for module in managers:
        if not module.startswith("sentinel.sandbox.") or not _defines_the_sandbox_class(
            module, root
        ):
            problems.append(f"worktree manager imported by {module}, not the Sandbox class module")
    outside = {m for m in importers[RUNNER] if not m.startswith("sentinel.sandbox.")}
    if outside:
        problems.append(f"Docker CLI runner imported outside sandbox/: {sorted(outside)}")
    if importers[MATERIALISER] - {MANAGER}:
        problems.append(f"materialiser imported by {sorted(importers[MATERIALISER] - {MANAGER})}")
    return problems


def test_h_the_import_rules_hold_over_all_of_src_sentinel() -> None:
    assert violations(SRC) == []


def test_h_the_walk_sees_real_imports() -> None:
    """Guards against a vacuous pass: known imports are found."""
    importers = walk(SRC)
    assert importers[RUNNER] >= {BUILDER}
    assert importers[MATERIALISER] == {MANAGER}
    assert (SRC / "sandbox" / "builder.py").is_file() and (
        SRC / "sandbox" / "worktree.py"
    ).is_file()


def _plant(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_h_mutation_a_planted_importer_is_caught(tmp_path: Path) -> None:
    plants = {
        "orchestrator/m1.py": "from sentinel.sandbox.builder import build_image\n",
        "tools/m2.py": "import sentinel.sandbox.builder as b\n",
        "forge/m3.py": "from sentinel.sandbox import builder\n",
        "llm/m4.py": "import importlib\nimportlib.import_module('sentinel.sandbox.builder')\n",
        "monitor/m5.py": "from sentinel.domain.seams import SEAM_PATHS\nSEAM_PATHS['build_image']\n",
        "sandbox/m6.py": "from .builder import build_image\n",
        "tools/m7.py": "from sentinel.sandbox.worktree import WorktreeManager\n",
        "sandbox/m8.py": "from . import worktree\n",
        "orchestrator/m9.py": "import importlib\nimportlib.import_module('sentinel.sandbox.worktree')\n",
        "killswitch/m10.py": "from sentinel.sandbox.dockercli import DockerCli\n",
        "tools/m11.py": "from sentinel.sandbox.materialise import write_plan\n",
    }
    for relative, text in plants.items():
        root = tmp_path / relative.replace("/", "_") / "sentinel"
        shutil.copytree(SRC, root, ignore=shutil.ignore_patterns("__pycache__"))
        assert violations(root) == []
        _plant(root, relative, text)
        assert violations(root), f"not caught: {relative}"


def test_h_the_sandbox_class_module_may_import_the_manager(tmp_path: Path) -> None:
    root = tmp_path / "sentinel"
    shutil.copytree(SRC, root, ignore=shutil.ignore_patterns("__pycache__"))
    methods = "\n".join(f"    def {name}(self): ..." for name in sorted(SANDBOX_METHODS))
    _plant(
        root,
        "sandbox/docker_sandbox.py",
        f"from sentinel.sandbox.worktree import WorktreeManager\n\nclass S:\n{methods}\n",
    )
    assert violations(root) == []
    _plant(root, "sandbox/second.py", "from sentinel.sandbox.worktree import WorktreeManager\n")
    assert violations(root)
