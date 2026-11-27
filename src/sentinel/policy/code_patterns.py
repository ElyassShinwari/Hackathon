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
- New introspection that cannot be followed → DENY (R2-11): a dunder attribute outside the small
  safe set (`__getattribute__`, `__globals__`, `__subclasses__`, ...), such a name as a string,
  or a reflective builtin (`getattr`, `vars`, `globals`, `locals`) bound to another name.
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
import codecs
import io
import tokenize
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
    #: Line numbers of uncheckable access to a sensitive module or namespace (R2-11).
    dynamic_access: list[int] = field(default_factory=list)
    #: Introspection that cannot be followed (R2-11): unsafe dunders, renamed reflective builtins.
    reflection: Counter[str] = field(default_factory=Counter)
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

    def add_reflection(self, what: str, line: int) -> None:
        key = f"reflection {what}"
        self.reflection[key] += 1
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


def _literal_str(node: ast.expr | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _module_class(name: str) -> str:
    """"os", "builtins" or "sys" for those modules (and their aliases), else the module name."""
    top = name.split(".", 1)[0]
    if top in _OS_MODULES:
        return "os"
    if top in _BUILTINS_MODULES:
        return "builtins"
    return top if top == "sys" else name


#: Attributes that hand out a module object: `shutil.os`, `posixpath.os`, `x._os` (R2-11).
_OS_ATTRS: Final = frozenset({"os", "_os", "posix", "nt"})
_BUILTINS_ATTRS: Final = frozenset({"builtins", "__builtins__", "_builtins"})
#: Mapping methods that read one key, treated like a subscript (`sys.modules.get('os')`).
_KEY_READERS: Final = frozenset({"get", "pop", "setdefault", "__getitem__"})
#: Row-4 names reachable by a literal attribute name or key (`getattr(os, 'system')`).
_ROW4_NAMES: Final = _OS_FUNCTIONS | _BUILTIN_CALLS

# --- Reflection (R2-11, re-check) -----------------------------------------------------------
# A row-4 function can be reached without naming it where this scanner looks, through Python's
# introspection attributes (`os.__getattribute__('system')`, `f.__globals__['system']`,
# `().__class__.__base__.__subclasses__()`, `print.__self__`) or through a renamed reflective
# builtin (`g = getattr`). These cannot be followed statically, so they are refused (L23: "what
# cannot be checked is refused"), allowlist style:
# - reading a dunder attribute (`x.__name__`-shaped) that is not in `_SAFE_DUNDERS` → DENY;
# - a string constant equal to a name in `_REFLECTION_NAMES` (`getattr(f, '__globals__')`,
#   `type(os).__dict__['__getattribute__']`) → DENY. Strings use a fixed list, not the
#   allowlist: `"__main__"` and `"__pycache__"` are ordinary text;
# - any use of `getattr`, `vars`, `globals` or `locals` other than calling it directly (binding
#   it to another name, passing it on, importing it from `builtins`) → DENY. The row-4 builtins
#   themselves already count as row 4 on any reference (ESCALATE);
# - `vars(x)` with an argument → DENY: `x` may be a module, and `vars(shutil)['os']` is `os`.
#   `vars()` without one is the local namespace, as before;
# - a frame attribute (`_FRAME_ATTRS`: `f_globals`, `tb_frame`, `sys._getframe`, ...) or an import
#   of an introspection module (`_REFLECTION_MODULES`: `inspect`, `gc`) → DENY.
# Like rows 3 and 4 these count as "new" against the base revision, per file as a multiset: a
# use the base file already had does not block an unrelated edit of that file.

#: Dunder attributes that may be read: plain data about the object, or special methods called
#: directly. None of them hands out another module's namespace, a function's globals, the class
#: hierarchy or a bound module: from `__class__` or `__init__` the next step towards one
#: (`__base__`, `__mro__`, `__subclasses__`, `__globals__`, `__getattribute__`, `__self__`,
#: `__dict__`) is itself refused. `__dict__` is not safe (re-check part 3): the scanner cannot
#: tell an object from a module, and `shutil.__dict__['os']` is the `os` module.
_SAFE_DUNDERS: Final = frozenset(
    {
        # data
        "__name__", "__qualname__", "__doc__", "__module__", "__class__",
        "__file__", "__version__", "__all__", "__slots__", "__annotations__",
        "__members__", "__dataclass_fields__", "__traceback__", "__cause__", "__context__",
        "__notes__", "__suppress_context__",
        # special methods, as in `super().__init__()`
        "__init__", "__new__", "__post_init__", "__init_subclass__", "__set_name__",
        "__enter__", "__exit__", "__aenter__", "__aexit__", "__call__",
        "__repr__", "__str__", "__format__", "__bytes__", "__hash__", "__bool__",
        "__eq__", "__ne__", "__lt__", "__le__", "__gt__", "__ge__",
        "__len__", "__iter__", "__next__", "__aiter__", "__anext__", "__reversed__",
        "__contains__", "__getitem__", "__setitem__", "__delitem__", "__missing__",
        "__setattr__", "__delattr__", "__get__", "__set__", "__delete__",
        "__add__", "__sub__", "__mul__", "__truediv__", "__floordiv__", "__mod__", "__pow__",
        "__neg__", "__pos__", "__abs__", "__int__", "__float__", "__index__", "__round__",
        "__and__", "__or__", "__xor__", "__invert__", "__radd__", "__iadd__",
        "__copy__", "__deepcopy__", "__sizeof__", "__fspath__",
        "__import__",  # counted as row 4 instead
    }
)  # fmt: skip
#: Introspection names refused as string constants too.
_REFLECTION_NAMES: Final = frozenset(
    {
        "__getattribute__", "__getattr__", "__globals__", "__builtins__", "__subclasses__",
        "__subclasshook__", "__bases__", "__base__", "__mro__", "__code__", "__closure__",
        "__self__", "__func__", "__wrapped__", "__loader__", "__spec__", "__reduce__",
        "__reduce_ex__", "__getstate__", "__setstate__", "__dict__",
    }
)  # fmt: skip
#: Frame, traceback and generator attributes that hand out a frame or its namespaces
#: (`sys._getframe().f_globals['os']`, `e.__traceback__.tb_frame`); refused as attributes and
#: as string constants (re-check part 3).
_FRAME_ATTRS: Final = frozenset(
    {
        "f_globals", "f_locals", "f_builtins", "f_back", "tb_frame", "gi_frame", "cr_frame",
        "ag_frame", "_getframe", "_current_frames",
    }
)  # fmt: skip
#: Modules whose purpose is introspection (`inspect.getmembers(os)`, `inspect.currentframe()`,
#: `inspect.getattr_static(os, 'system')`; `gc.get_objects()` hands out every live object):
#: any new import is refused.
_REFLECTION_MODULES: Final = frozenset({"inspect", "gc"})
#: Builtins that read an attribute or a namespace by name; only a direct call can be checked.
_REFLECTIVE_BUILTINS: Final = frozenset({"getattr", "vars", "globals", "locals"})


def _is_dunder(name: str) -> bool:
    return len(name) > 4 and name.startswith("__") and name.endswith("__")


class _Scanner:
    """Collects row-3 imports, row-4 uses and dynamic imports from one parsed module.

    Receivers (R2-11): an expression is resolved to the module it evaluates to when that is
    statically known: an alias of `os`, `builtins` or `sys`; an attribute named like those
    modules (`shutil.os`); `sys.modules['x']`, `__import__('x')`, `import_module('x')`;
    `getattr(x, 'os')`. Namespaces: `sys.modules`, `<module>.__dict__`, `vars(<module>)`,
    `__builtins__`, and `globals()`, `locals()`, `vars()`.
    - A literal row-4 name through any of them → the row-4 use (ESCALATE), as is
      `getattr(<anything>, '<row-4 name>')`.
    - A non-literal name or key on a sensitive receiver or namespace (`getattr(os, n)`,
      `sys.modules[n]`, `vars(builtins)[n]`, `globals()[n]`) → DENY, like a non-literal import.
    - Any other use of `sys.modules` or of a module's namespace (iteration, `.items()`, passing
      it on) → DENY: what cannot be checked is refused (L23).
    - Reflection (see `_SAFE_DUNDERS`): a new read of any other dunder attribute, a reflection
      name as a string, or `getattr`, `vars`, `globals` or `locals` used other than by a direct
      call → DENY.
    """

    def __init__(self) -> None:
        self.found = _Findings()
        self.os_aliases: set[str] = set(_OS_MODULES)
        self.builtins_aliases: set[str] = set(_BUILTINS_MODULES)
        self.sys_aliases: set[str] = {"sys"}
        #: Names bound to `sys.modules` (`from sys import modules as m`).
        self.modules_aliases: set[str] = set()
        #: Names bound to an os function (`from os import system as run`) -> "os.system".
        self.os_function_aliases: dict[str, str] = {}
        #: Names bound to a dynamic-import function.
        self.importer_aliases: set[str] = {"import_module"}
        self._parents: dict[int, ast.AST] = {}
        self._module_cache: dict[int, str | None] = {}
        self._mapping_cache: dict[int, str | None] = {}

    def scan(self, tree: ast.AST) -> _Findings:
        nodes = list(ast.walk(tree))
        for node in nodes:
            for child in ast.iter_child_nodes(node):
                self._parents[id(child)] = node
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
            elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
                self._subscript(node)
            elif isinstance(node, ast.Constant) and node.value == "__import__":
                # `getattr(builtins, "__import__")`, `__builtins__["__import__"]`.
                self.found.add_call("__import__", node.lineno)
            elif (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and (node.value in _REFLECTION_NAMES or node.value in _FRAME_ATTRS)
            ):
                # `getattr(f, "__globals__")`, `type(os).__dict__["__getattribute__"]`.
                self.found.add_reflection(f'"{node.value}"', node.lineno)
            if isinstance(node, (ast.Name, ast.Attribute, ast.Call)):
                self._namespace_use(node)
        return self.found

    # -- receivers and namespaces (R2-11) --

    def _module_of(self, expr: ast.AST) -> str | None:
        key = id(expr)
        if key not in self._module_cache:
            self._module_cache[key] = self._resolve_module(expr)
        return self._module_cache[key]

    def _resolve_module(self, expr: ast.AST) -> str | None:
        if isinstance(expr, ast.Name):
            if expr.id in self.os_aliases:
                return "os"
            if expr.id in self.builtins_aliases:
                return "builtins"
            return "sys" if expr.id in self.sys_aliases else None
        if isinstance(expr, ast.Attribute):
            if expr.attr in _OS_ATTRS:
                return "os"
            return "builtins" if expr.attr in _BUILTINS_ATTRS else None
        if isinstance(expr, ast.Subscript):
            mapping = self._mapping_of(expr.value)
            key = _literal_str(expr.slice)
            if mapping is None or key is None:
                return None
            if mapping == "modules":
                return _module_class(key)
            if key in _OS_ATTRS:
                return "os"
            if key in _BUILTINS_ATTRS:
                return "builtins"
            return "sys" if key in self.sys_aliases else None
        if isinstance(expr, ast.Call):
            if self._is_importer(expr.func):
                name = _literal_name(expr)
                return None if name is None else _module_class(name)
            if self._is_getattr(expr.func) and len(expr.args) >= 2:
                name = _literal_str(expr.args[1])
                if name in _OS_ATTRS:
                    return "os"
                if name in _BUILTINS_ATTRS:
                    return "builtins"
            if isinstance(expr.func, ast.Attribute) and expr.func.attr in _KEY_READERS:
                if self._mapping_of(expr.func.value) == "modules" and expr.args:
                    name = _literal_str(expr.args[0])
                    return None if name is None else _module_class(name)
        return None

    def _mapping_of(self, expr: ast.AST) -> str | None:
        key = id(expr)
        if key not in self._mapping_cache:
            self._mapping_cache[key] = self._resolve_mapping(expr)
        return self._mapping_cache[key]

    def _resolve_mapping(self, expr: ast.AST) -> str | None:
        """"modules" for sys.modules; "ns:<module>" for a module namespace; "ns:globals"."""
        if isinstance(expr, ast.Name):
            if expr.id in self.modules_aliases:
                return "modules"
            return "ns:builtins" if expr.id == "__builtins__" else None
        if isinstance(expr, ast.Attribute):
            if expr.attr == "modules" and self._module_of(expr.value) == "sys":
                return "modules"
            if expr.attr == "__dict__":
                module = self._module_of(expr.value)
                return None if module is None else f"ns:{module}"
            return None
        if isinstance(expr, ast.Subscript):
            if self._mapping_of(expr.value) == "ns:sys" and _literal_str(expr.slice) == "modules":
                return "modules"
            # `globals()['__builtins__']`, `vars(m)['__builtins__']`: the builtins namespace.
            if (
                _literal_str(expr.slice) == "__builtins__"
                and self._mapping_of(expr.value) is not None
            ):
                return "ns:builtins"
            return None
        if isinstance(expr, ast.Call):
            func = expr.func
            if isinstance(func, ast.Name) and func.id == "vars":
                if not expr.args:
                    return "ns:globals"
                module = self._module_of(expr.args[0])
                return None if module is None else f"ns:{module}"
            if isinstance(func, ast.Name) and func.id in ("globals", "locals") and not expr.args:
                return "ns:globals"
            if self._is_getattr(func) and len(expr.args) >= 2:
                name = _literal_str(expr.args[1])
                if name == "modules" and self._module_of(expr.args[0]) == "sys":
                    return "modules"
                if name == "__dict__":
                    module = self._module_of(expr.args[0])
                    return None if module is None else f"ns:{module}"
        return None

    def _sensitive(self, expr: ast.AST) -> bool:
        return self._module_of(expr) is not None or self._mapping_of(expr) is not None

    def _is_getattr(self, func: ast.expr) -> bool:
        if isinstance(func, ast.Name):
            return func.id == "getattr"
        return (
            isinstance(func, ast.Attribute)
            and func.attr == "getattr"
            and self._module_of(func.value) == "builtins"
        )

    def _called_directly(self, node: ast.AST) -> bool:
        parent = self._parents.get(id(node))
        return isinstance(parent, ast.Call) and parent.func is node

    def _key_read(self, mapping: str, key: str | None, line: int) -> None:
        if key is None:
            self.found.dynamic_access.append(line)
            return
        if mapping == "modules":
            if _denylisted(key):
                self.found.add_import(key, line)
            self._reflection_module(key, line)
            return
        space = mapping.removeprefix("ns:")
        if space == "os" and key in _OS_FUNCTIONS:
            self.found.add_call(f"os.{key}", line)
        elif space in ("builtins", "globals") and key in _BUILTIN_CALLS:
            self.found.add_call(key, line)
        elif space == "globals" and key in self.os_function_aliases:
            self.found.add_call(self.os_function_aliases[key], line)

    def _namespace_use(self, node: ast.AST) -> None:
        """Any use of `sys.modules` or a module namespace other than a key read → DENY."""
        mapping = self._mapping_of(node)
        if mapping is None or mapping == "ns:globals":
            return
        parent = self._parents.get(id(node))
        if isinstance(parent, ast.Subscript) and parent.value is node:
            return
        if (
            isinstance(parent, ast.Attribute)
            and parent.value is node
            and parent.attr in _KEY_READERS
            and isinstance(call := self._parents.get(id(parent)), ast.Call)
            and call.func is parent
        ):
            return
        self.found.dynamic_access.append(getattr(node, "lineno", 0))

    # -- bindings --

    def _reflection_module(self, name: str, line: int) -> None:
        if name.split(".", 1)[0] in _REFLECTION_MODULES:
            self.found.add_reflection(f"import {name}", line)

    def _import(self, node: ast.Import) -> None:
        for alias in node.names:
            if _denylisted(alias.name):
                self.found.add_import(alias.name, node.lineno)
            self._reflection_module(alias.name, node.lineno)
            top = alias.name.split(".", 1)[0]
            bound = alias.asname or top
            if alias.asname is None or alias.name == top:
                if top in _OS_MODULES:
                    self.os_aliases.add(bound)
                if top in _BUILTINS_MODULES:
                    self.builtins_aliases.add(bound)
                if top == "sys":
                    self.sys_aliases.add(bound)

    def _import_from(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        relative = "." * node.level
        if module and _denylisted(module):
            # `from x import y` and `from x import *` count the module itself.
            self.found.add_import(relative + module, node.lineno)
        if module and node.level == 0:
            self._reflection_module(module, node.lineno)
        for alias in node.names:
            if alias.name == "*":
                continue
            if alias.name in _REFLECTION_MODULES or alias.name in _FRAME_ATTRS:
                # `from x import inspect`, `from sys import _getframe`.
                self.found.add_reflection(f"import {alias.name}", node.lineno)
            full = f"{module}.{alias.name}" if module else alias.name
            if _denylisted(full):
                # `from http import client`, `from asyncio import subprocess`,
                # `from . import socket` (stricter: a relative or re-exported name counts).
                self.found.add_import(relative + full, node.lineno)
            bound = alias.asname or alias.name
            # `from shutil import os as o`, `from x import builtins`, `from sys import modules`
            # (R2-11): the bound name is that module, whatever module re-exports it.
            if alias.name in _OS_MODULES:
                self.os_aliases.add(bound)
            elif alias.name in _BUILTINS_MODULES:
                self.builtins_aliases.add(bound)
            elif alias.name == "sys":
                self.sys_aliases.add(bound)
            elif module == "sys" and node.level == 0 and alias.name == "modules":
                self.modules_aliases.add(bound)
            if node.level == 0 and module in _OS_MODULES and alias.name in _OS_FUNCTIONS:
                self.os_function_aliases[bound] = f"os.{alias.name}"
                self.found.add_call(f"os.{alias.name}", node.lineno)
            if node.level == 0 and module in _BUILTINS_MODULES and alias.name in _BUILTIN_CALLS:
                self.found.add_call(alias.name, node.lineno)
            if (
                node.level == 0
                and module in _BUILTINS_MODULES
                and alias.name in _REFLECTIVE_BUILTINS
            ):
                # `from builtins import getattr as ga` (R2-11): the new name is not followed.
                self.found.add_reflection(f"{alias.name} imported from builtins", node.lineno)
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
        elif node.id in _REFLECTIVE_BUILTINS and not self._called_directly(node):
            # `g = getattr`, `functools.reduce(getattr, ['system'], os)` (R2-11).
            self.found.add_reflection(f"{node.id} not called directly", node.lineno)

    def _attribute(self, node: ast.Attribute) -> None:
        # `os.system`, `o.system`, `shutil.os.system`, `sys.modules['os'].system`,
        # `__import__("os").system`, `builtins.eval`, `__builtins__.exec` (R2-11).
        module = self._module_of(node.value)
        if module == "os" and node.attr in _OS_FUNCTIONS:
            self.found.add_call(f"os.{node.attr}", node.lineno)
        elif module == "builtins" and node.attr in _BUILTIN_CALLS:
            self.found.add_call(node.attr, node.lineno)
        if node.attr == "__import__":
            self.found.add_call("__import__", node.lineno)
        elif (_is_dunder(node.attr) and node.attr not in _SAFE_DUNDERS) or (
            node.attr in _FRAME_ATTRS
        ):
            # `os.__getattribute__`, `f.__globals__`, `C.__subclasses__`, `print.__self__`,
            # `shutil.__dict__`, `sys._getframe().f_globals`, `e.__traceback__.tb_frame`.
            self.found.add_reflection(node.attr, node.lineno)
        elif (
            node.attr in _REFLECTIVE_BUILTINS
            and module == "builtins"
            and not self._called_directly(node)
        ):
            self.found.add_reflection(f"{node.attr} not called directly", node.lineno)

    def _subscript(self, node: ast.Subscript) -> None:
        # `os.__dict__['system']`, `__builtins__['exec']`, `vars(builtins)['eval']`,
        # `sys.modules['socket']`, `globals()[name]` (R2-11).
        mapping = self._mapping_of(node.value)
        if mapping is not None:
            self._key_read(mapping, _literal_str(node.slice), node.lineno)

    def _is_importer(self, func: ast.expr) -> bool:
        if isinstance(func, ast.Name):
            return func.id == "__import__" or func.id in self.importer_aliases
        if isinstance(func, ast.Attribute):
            return func.attr in ("__import__", "import_module")
        return False

    def _call(self, node: ast.Call) -> None:
        func = node.func
        if (
            (isinstance(func, ast.Name) and func.id == "vars")
            or (
                isinstance(func, ast.Attribute)
                and func.attr == "vars"
                and self._module_of(func.value) == "builtins"
            )
        ) and (node.args or node.keywords):
            # `vars(shutil)['os']`, `dict(vars(m))`: the argument may be a module.
            self.found.add_reflection("vars() of an object", node.lineno)
        if self._is_getattr(func) and len(node.args) >= 2:
            name = _literal_str(node.args[1])
            if name is None:
                if self._sensitive(node.args[0]):
                    # `getattr(builtins, '__imp' + 'ort__')`, `getattr(os, name)`.
                    self.found.dynamic_access.append(node.lineno)
            elif name in _OS_FUNCTIONS:
                self.found.add_call(f"os.{name}", node.lineno)
            elif name in _BUILTIN_CALLS:
                self.found.add_call(name, node.lineno)
            return
        if isinstance(func, ast.Attribute) and func.attr in _KEY_READERS:
            mapping = self._mapping_of(func.value)
            if mapping is not None:
                key = _literal_str(node.args[0]) if node.args else None
                self._key_read(mapping, key, node.lineno)
            return
        if isinstance(func, (ast.Name, ast.Attribute)):
            called = func.id if isinstance(func, ast.Name) else func.attr
            if called in ("attrgetter", "methodcaller") and node.args:
                name = _literal_str(node.args[0])
                if name is not None and name.rsplit(".", 1)[-1] in _ROW4_NAMES:
                    self.found.add_call(name.rsplit(".", 1)[-1], node.lineno)
        if not self._is_importer(func):
            return
        name = _literal_name(node)
        if name is None:
            self.found.dynamic.append(node.lineno)
        else:
            if _denylisted(name):
                self.found.add_import(name, node.lineno)
            self._reflection_module(name, node.lineno)


@dataclass(frozen=True, slots=True)
class _Parsed:
    findings: _Findings | None
    error: str | None


def _encoding_refusal(source: str) -> str | None:
    """R2-10: the importer decodes the UTF-8 bytes the tools write by the file's coding
    declaration, while `ast.parse(str)` ignores it, so `# coding: utf-7` (or unicode_escape)
    can hide an import. Refuse any declaration that is not UTF-8 or one of its aliases."""
    try:
        data = source.encode("utf-8")
    except UnicodeEncodeError:
        return "not encodable as UTF-8"
    try:
        declared, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
        name = codecs.lookup(declared).name
    except (SyntaxError, LookupError):
        return "an unknown or conflicting coding declaration"
    if name not in ("utf-8", "utf-8-sig"):
        return f"a non-UTF-8 coding declaration ({name})"
    return None


def _parse(path: str, source: str) -> _Parsed:
    if len(source) > MAX_SOURCE_CHARS:
        return _Parsed(None, f"over {MAX_SOURCE_CHARS} characters, not checked")
    refusal = _encoding_refusal(source)
    if refusal is not None:
        return _Parsed(None, f"refused: {refusal}")
    try:
        tree = ast.parse(source, filename=path)
        return _Parsed(_Scanner().scan(tree), None)
    except SyntaxError as exc:
        return _Parsed(None, f"does not parse (line {exc.lineno})")
    except (ValueError, RecursionError, MemoryError) as exc:
        return _Parsed(None, f"does not parse ({type(exc).__name__})")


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
    if found.dynamic_access:
        # R2-11: like a non-literal import, unchecked access to a sensitive module is refused.
        decisions.append(Decision.DENY)
        lines = ", ".join(str(n) for n in sorted(set(found.dynamic_access))[:5])
        reasons.append(f"non-literal or uncheckable access to a sensitive module (line {lines})")
    new_reflection = found.reflection - base_found.reflection
    if new_reflection:
        # R2-11: introspection that cannot be followed to what it reaches is refused.
        decisions.append(Decision.DENY)
        listed = ", ".join(
            f"{key.removeprefix('reflection ')} (line {found.lines[key]})"
            for key in sorted(new_reflection, key=found.lines.get)[:5]
        )
        reasons.append(f"new introspection that cannot be checked: {listed}")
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
