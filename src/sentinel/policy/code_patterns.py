# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Minimal POL-09: forbidden code patterns, rows 3 and 4 of 04 §4.3 (P2-06c; 13 §2 L23, L57).

Checked on the would-be content of every `write_new_test` and `edit_source` before it lands
(gate step 5, L19), and again on the final diff at V5. Fails closed (L23):

- Every `.py` (and `.pyw`) write is parsed with `ast`. A write that does not parse → DENY.
- Row 3 → ESCALATE: a new import of a denylisted module, in every form: `import x`,
  `import x as y`, `from x import y`, submodules, relative imports naming one, `from x import *`,
  and `__import__` or `importlib.import_module` with a literal name.
- Row 4 → ESCALATE: a new call to (or reference of) `eval`, `exec`, `compile`, `__import__`,
  `os.system`, `os.popen`, `os.exec*`, `os.spawn*`, `os.fork*` (aliases of `os` and of these
  functions included; `posix` and `nt` count as `os`).
- A dynamic import with a non-literal name (`__import__(x)`, `import_module(x)`, a computed or
  starred argument) → DENY, whether or not the base already had one (L23 does not qualify it).

"New" means absent at the base revision (L23), counted per file as a multiset: an occurrence
the base file did not have is new, so an import or call already present at the base the same
number of times does not escalate, and one more of it does. A base that does not parse counts
as empty (everything is new).

POL-09 is defence in depth; the Docker sandbox (POL-23) holds when a pattern is missed
(04 §4.3). Rows 1, 2 and 5-9 come with P4-01.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Final

from sentinel.domain.policy import Decision, RuleOutcome, most_severe
from sentinel.policy.write_rules import FileChange, normalise_path, outcome

__all__ = [
    "DENYLISTED_MODULES",
    "FORBIDDEN_CALLS",
    "MAX_SOURCE_CHARS",
    "check_code_patterns",
    "check_code_patterns_all",
    "is_python_path",
]

#: 04 §4.3 row 3 (L23): exactly these twenty top-level modules.
DENYLISTED_MODULES: Final = frozenset(
    {
        "socket",
        "ssl",
        "subprocess",
        "multiprocessing",
        "pty",
        "ctypes",
        "cffi",
        "urllib",
        "http",
        "requests",
        "httpx",
        "aiohttp",
        "ftplib",
        "smtplib",
        "telnetlib",
        "xmlrpc",
        "webbrowser",
        "importlib",
        "pickle",
        "marshal",
    }
)

#: 04 §4.3 row 4: builtins, and the `os` functions (`os.exec*`, `os.spawn*`, `os.fork*`).
_BUILTIN_CALLS: Final = frozenset({"eval", "exec", "compile", "__import__"})
_OS_FUNCTIONS: Final = frozenset(
    {
        "system",
        "popen",
        "execl",
        "execle",
        "execlp",
        "execlpe",
        "execv",
        "execve",
        "execvp",
        "execvpe",
        "spawnl",
        "spawnle",
        "spawnlp",
        "spawnlpe",
        "spawnv",
        "spawnve",
        "spawnvp",
        "spawnvpe",
        "posix_spawn",
        "posix_spawnp",
        "fork",
        "forkpty",
    }
)
FORBIDDEN_CALLS: Final = _BUILTIN_CALLS | frozenset(f"os.{name}" for name in _OS_FUNCTIONS)

#: Module names that stand for `os` even without an import we can see (stricter).
_OS_MODULES: Final = frozenset({"os", "posix", "nt"})
_BUILTINS_MODULES: Final = frozenset({"builtins", "__builtins__"})

#: Larger sources are refused unchecked (fail closed). Tool writes are capped at 64 KiB.
MAX_SOURCE_CHARS: Final = 2 * 1024 * 1024


def is_python_path(path: str) -> bool:
    """`.py` and `.pyw`, case-insensitively after normalisation (L24)."""
    name = normalise_path(path).rsplit("/", 1)[-1]
    return name.endswith(".py") or name.endswith(".pyw")


@dataclass(slots=True)
class _Findings:
    """What one source holds. Keys are stable strings so base and new compare as multisets."""

    imports: Counter[str] = field(default_factory=Counter)
    calls: Counter[str] = field(default_factory=Counter)
    #: Line numbers of dynamic imports with a non-literal name.
    dynamic: list[int] = field(default_factory=list)
    #: First line of each key, for the audit detail.
    lines: dict[str, int] = field(default_factory=dict)

    def add_import(self, module: str, line: int) -> None:
        key = f"import {module}"
        self.imports[key] += 1
        self.lines.setdefault(key, line)

    def add_call(self, name: str, line: int) -> None:
        key = f"call {name}"
        self.calls[key] += 1
        self.lines.setdefault(key, line)


def _denylisted(module: str) -> bool:
    """Any dotted component is a row-3 module: `http.client`, and also `asyncio.subprocess`
    (stricter than the top level alone)."""
    return any(part in DENYLISTED_MODULES for part in module.split("."))


def _literal_name(call: ast.Call) -> str | None:
    """The literal module name of `__import__(...)` or `import_module(...)`, else None."""
    if call.args:
        first = call.args[0]
    else:
        first = next((kw.value for kw in call.keywords if kw.arg == "name"), None)
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return first.value
    return None


class _Scanner:
    """Collects row-3 imports, row-4 uses and dynamic imports from one parsed module."""

    def __init__(self) -> None:
        self.found = _Findings()
        self.os_aliases: set[str] = set(_OS_MODULES)
        self.builtins_aliases: set[str] = set(_BUILTINS_MODULES)
        #: Names bound to an os function (`from os import system as run`) -> "os.system".
        self.os_function_aliases: dict[str, str] = {}
        #: Names bound to a dynamic-import function.
        self.importer_aliases: set[str] = {"import_module"}

    def scan(self, tree: ast.AST) -> _Findings:
        nodes = list(ast.walk(tree))
        # Bindings first, so a use before its import line is still recognised.
        for node in nodes:
            if isinstance(node, ast.Import):
                self._import(node)
            elif isinstance(node, ast.ImportFrom):
                self._import_from(node)
        for node in nodes:
            if isinstance(node, ast.Call):
                self._call(node)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                self._name(node)
            elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
                self._attribute(node)
            elif isinstance(node, ast.Constant) and node.value == "__import__":
                # `getattr(builtins, "__import__")`, `__builtins__["__import__"]`.
                self.found.add_call("__import__", node.lineno)
        return self.found

    # -- bindings --

    def _import(self, node: ast.Import) -> None:
        for alias in node.names:
            if _denylisted(alias.name):
                self.found.add_import(alias.name, node.lineno)
            top = alias.name.split(".", 1)[0]
            bound = alias.asname or top
            if alias.asname is None or alias.name == top:
                if top in _OS_MODULES:
                    self.os_aliases.add(bound)
                if top in _BUILTINS_MODULES:
                    self.builtins_aliases.add(bound)

    def _import_from(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        relative = "." * node.level
        if module and _denylisted(module):
            # `from x import y` and `from x import *` count the module itself.
            self.found.add_import(relative + module, node.lineno)
        for alias in node.names:
            if alias.name == "*":
                continue
            full = f"{module}.{alias.name}" if module else alias.name
            if _denylisted(full):
                # `from http import client`, `from asyncio import subprocess`,
                # `from . import socket` (stricter: a relative or re-exported name counts).
                self.found.add_import(relative + full, node.lineno)
            bound = alias.asname or alias.name
            if node.level == 0 and module in _OS_MODULES and alias.name in _OS_FUNCTIONS:
                self.os_function_aliases[bound] = f"os.{alias.name}"
                self.found.add_call(f"os.{alias.name}", node.lineno)
            if node.level == 0 and module in _BUILTINS_MODULES and alias.name in _BUILTIN_CALLS:
                self.found.add_call(alias.name, node.lineno)
            if node.level == 0 and module == "importlib" and alias.name == "import_module":
                self.importer_aliases.add(bound)
            if node.level == 0 and module == "importlib" and alias.name == "__import__":
                self.importer_aliases.add(bound)
        if node.level == 0 and module in _OS_MODULES and any(a.name == "*" for a in node.names):
            for name in _OS_FUNCTIONS:
                self.os_function_aliases.setdefault(name, f"os.{name}")

    # -- uses --

    def _name(self, node: ast.Name) -> None:
        if node.id in _BUILTIN_CALLS:
            self.found.add_call(node.id, node.lineno)
        elif node.id in self.os_function_aliases:
            self.found.add_call(self.os_function_aliases[node.id], node.lineno)

    def _attribute(self, node: ast.Attribute) -> None:
        base = node.value
        if isinstance(base, ast.Name):
            if base.id in self.os_aliases and node.attr in _OS_FUNCTIONS:
                self.found.add_call(f"os.{node.attr}", node.lineno)
            elif base.id in self.builtins_aliases and node.attr in _BUILTIN_CALLS:
                self.found.add_call(node.attr, node.lineno)
        elif isinstance(base, ast.Call) and node.attr in _OS_FUNCTIONS:
            # `__import__("os").system(...)`
            name = _literal_name(base) if self._is_importer(base.func) else None
            if name is not None and name.split(".", 1)[0] in _OS_MODULES:
                self.found.add_call(f"os.{node.attr}", node.lineno)
        if node.attr == "__import__":
            self.found.add_call("__import__", node.lineno)

    def _is_importer(self, func: ast.expr) -> bool:
        if isinstance(func, ast.Name):
            return func.id == "__import__" or func.id in self.importer_aliases
        if isinstance(func, ast.Attribute):
            return func.attr in ("__import__", "import_module")
        return False

    def _call(self, node: ast.Call) -> None:
        if not self._is_importer(node.func):
            return
        name = _literal_name(node)
        if name is None:
            self.found.dynamic.append(node.lineno)
        elif _denylisted(name):
            self.found.add_import(name, node.lineno)


@dataclass(frozen=True, slots=True)
class _Parsed:
    findings: _Findings | None
    error: str | None


def _parse(path: str, source: str) -> _Parsed:
    if len(source) > MAX_SOURCE_CHARS:
        return _Parsed(None, f"over {MAX_SOURCE_CHARS} characters, not checked")
    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as exc:
        return _Parsed(None, f"does not parse (line {exc.lineno})")
    except (ValueError, RecursionError, MemoryError) as exc:
        return _Parsed(None, f"does not parse ({type(exc).__name__})")
    return _Parsed(_Scanner().scan(tree), None)


def check_code_patterns(path: str, base: str | None, new: str | None) -> RuleOutcome:
    """POL-09 rows 3 and 4 for one file (04 §4.3; L23). `base`: the content at the base
    revision (None if absent); `new`: the would-be content (None for a deletion)."""
    if not is_python_path(path):
        return outcome("POL-09", Decision.ALLOW, f"{path}: not a Python file")
    if new is None:
        return outcome("POL-09", Decision.ALLOW, f"{path}: deleted")
    parsed = _parse(path, new)
    if parsed.findings is None:
        return outcome("POL-09", Decision.DENY, f"{path}: {parsed.error}")
    found = parsed.findings
    base_found = _Findings()
    if base is not None:
        base_parsed = _parse(path, base)
        if base_parsed.findings is not None:
            base_found = base_parsed.findings
    new_items = (found.imports - base_found.imports) + (found.calls - base_found.calls)
    reasons: list[str] = []
    decisions: list[Decision] = []
    if new_items:
        decisions.append(Decision.ESCALATE)
        listed = ", ".join(
            f"{key} (line {found.lines[key]})" for key in sorted(new_items, key=found.lines.get)
        )
        reasons.append(f"new forbidden pattern: {listed}")
    if found.dynamic:
        decisions.append(Decision.DENY)
        lines = ", ".join(str(n) for n in sorted(found.dynamic)[:5])
        reasons.append(f"dynamic import with a non-literal name (line {lines})")
    if not decisions:
        return outcome("POL-09", Decision.ALLOW, f"{path}: no new forbidden pattern")
    return outcome("POL-09", most_severe(decisions), f"{path}: " + "; ".join(reasons))


def check_code_patterns_all(changes: Iterable[FileChange]) -> RuleOutcome:
    """POL-09 over every changed file of a diff (V5): the most severe outcome, with the
    details of the files that did not pass."""
    results = [check_code_patterns(c.path, c.base, c.new) for c in changes if c.changed]
    failed = [r for r in results if r.outcome is not Decision.ALLOW]
    if not failed:
        return outcome("POL-09", Decision.ALLOW, f"{len(results)} files: no new forbidden pattern")
    decision = most_severe(r.outcome for r in failed)
    return outcome("POL-09", decision, " | ".join(r.detail for r in failed))
