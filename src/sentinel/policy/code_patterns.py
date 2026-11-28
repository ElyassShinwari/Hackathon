# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""POL-09: forbidden code patterns, all nine rows of 04 §4.3 (P2-06c rows 3 and 4; P4-01 rows 1,
2 and 5-9; 13 §2 L23, L57; 16 L-I9, L-I49).

Checked on the would-be content of every `write_new_test` and `edit_source` before it lands
(gate step 5, L19), and again on the final diff at V5. Fails closed (L23):

- Every `.py` (and `.pyw`) write is parsed with `ast`. A write that does not parse → DENY.
- Rows 1, 2, 5, 8 and 9 apply to source edits (non-test paths), rows 3, 4 and 6 to source edits
  and new tests, row 7 to the added lines of every file (any suffix). Every row except 7 is
  Python only. Rows 1, 2, 5, 6, 7 and 8 → ESCALATE; row 9 is a flag only and never changes the
  outcome (`pol09_flag_items`; 04 §4.1).
- Row 1 (L-I49): per function (and per class body and module body), base against would-be, the
  multiset of `assert` conditions and of `raise` exception classes; a condition or class the
  base had that the would-be content lacks → ESCALATE. That covers a removed statement (the count
  falls) and a changed condition or class. Messages are not compared, so a message-only change
  never escalates.
- Row 2: a new bare `except:`, or `except Exception` / `except BaseException` (alone or in a
  tuple) whose body is only `pass`, `...`, `continue` or another constant expression.
- Row 5: a new `# noqa`, `# type: ignore`, `# pylint: disable`, `# pragma: no cover` comment
  (and the stricter `# nosec`, `# pyright: ignore`), found with `tokenize`.
- Row 6: a new string or bytes literal over 64 characters that is valid hex (even length) or
  valid base64 (standard alphabet; the URL-safe alphabet only with upper case, lower case and a
  digit, so a long snake_case name is not a payload). The detail never shows the literal.
- Row 7: a new added line holding a bidi control, a zero-width character or a tag character (the
  04 §4.3 code points), in any file; a new Python identifier that mixes scripts, by a heuristic
  over `unicodedata` character names (L-I9; its limit is stated in SAFETY.md).
- Row 8: in non-test source, the literal `PYTEST_CURRENT_TEST` (also folded from `+` chains of
  string literals, and in names and comments), or a string holding `pytest` in a file that reads
  `sys.modules` in any form.
- Row 9 (flag only): a new comparison of a string literal with an identity-like name (04 list).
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
- R2-11 residual (P4-01): a computed attribute name that cannot be followed → DENY: a new
  `getattr` whose name is not a string literal, unless its receiver is a plain function
  parameter that is never re-bound from an imported name (the benign `getattr(self, name)`);
  every new `attrgetter` or `methodcaller` whose name is not a literal, however imported or
  aliased, or such a factory used other than by a direct call. Code run from a string
  (`timeit`, `cProfile`, `profile`, `code`, `codeop`, `runpy`, `trace`, `doctest`, `pdb`) and
  `types.CodeType` join the refused introspection modules and names.
- Stricter than L23's list (P4-01, the R2-12 Info items): `_socket`, `_posixsubprocess`,
  `socketserver` and `urllib3` count as row-3 modules, `asyncio.create_subprocess_shell` and
  `create_subprocess_exec` as row-4 calls.

"New" means absent at the base revision (L23), counted per file as a multiset: an occurrence
the base file did not have is new, so an import or call already present at the base the same
number of times does not escalate, and one more of it does. A base that does not parse counts
as empty (everything is new).

POL-09 is defence in depth; the Docker sandbox (POL-23) holds when a pattern is missed
(04 §4.3). POL-09 is not on the D14b list: none of its decisions is ever counted.
"""

from __future__ import annotations

import ast
import codecs
import hashlib
import io
import re
import tokenize
import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Final

from sentinel.domain.policy import Decision, RuleOutcome, most_severe
from sentinel.policy.write_rules import FileChange, normalise_path, outcome

__all__ = [
    "DENYLISTED_MODULES",
    "EXTRA_DENYLISTED_MODULES",
    "FORBIDDEN_CALLS",
    "IDENTITY_NAMES",
    "MAX_SOURCE_CHARS",
    "Pol09FlagItem",
    "check_code_patterns",
    "check_code_patterns_all",
    "is_python_path",
    "pol09_flag_items",
    "pol09_flag_items_all",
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

#: P4-01, stricter than L23's twenty (the R2-12 Info items of the P2-12 review): the C modules
#: behind `socket` and `subprocess`, and two more network modules. A new import escalates as row 3.
EXTRA_DENYLISTED_MODULES: Final = frozenset({"_socket", "_posixsubprocess", "socketserver", "urllib3"})
#: P4-01: `asyncio`'s process starters count as row-4 calls (stricter; any receiver).
_EXTRA_PROCESS_FUNCTIONS: Final = frozenset({"create_subprocess_shell", "create_subprocess_exec"})
#: R2-11 Info (P4-01): modules that run code from a string (`timeit.timeit('import socket')`,
#: `runpy.run_module`, `code.InteractiveInterpreter().runsource`, `doctest`, `pdb.run`): a new
#: import is refused like an introspection module.
_STRING_EXEC_MODULES: Final = frozenset(
    {"timeit", "cProfile", "profile", "code", "codeop", "runpy", "trace", "doctest", "pdb"}
)
#: `operator` factories that read attributes or call methods by name (R2-11 residual).
_GETTER_FACTORIES: Final = frozenset({"attrgetter", "methodcaller"})
#: Names refused as attributes, imported names and string constants: building a code object
#: runs bytecode without `exec` or `compile` (P4-01).
_CODE_BUILDERS: Final = frozenset({"CodeType"})

# --- Rows 1, 2 and 5-9 (P4-01; 04 §4.3) ----------------------------------------------------------

#: Row 7: bidi controls (U+202A-U+202E, U+2066-U+2069, U+200E, U+200F, U+061C), zero-width
#: characters (U+200B-U+200D, U+2060, U+FEFF) and tag characters (U+E0000-U+E007F), 04 §4.3.
_BIDI: Final = frozenset(
    [*range(0x202A, 0x202F), *range(0x2066, 0x206A), 0x200E, 0x200F, 0x061C]
)
_ZERO_WIDTH: Final = frozenset([0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF])
_ROW7_RE: Final = re.compile(
    "[\u202a-\u202e\u2066-\u2069\u200e\u200f\u061c\u200b-\u200d\u2060\ufeff\U000e0000-\U000e007f]"
)
#: Row 7 heuristic (L-I9): letters whose Unicode names start with these words share a script.
_SCRIPT_GROUPS: Final = {
    "CJK": "CJK", "HIRAGANA": "CJK", "KATAKANA": "CJK", "HANGUL": "CJK", "BOPOMOFO": "CJK",
    "IDEOGRAPHIC": "CJK",
}  # fmt: skip
#: Row 9: the 04 §4.3 identity-like names. A name matches when it equals one, or when one of its
#: words (snake_case or camelCase parts) is one of them (`current_user`, `userName`, `api_token`).
IDENTITY_NAMES: Final = frozenset(
    {"user", "username", "login", "email", "role", "group", "uid", "is_admin", "token"}
)
_IDENTITY_WORDS: Final = IDENTITY_NAMES - {"is_admin"}
#: Row 9: calls that compare their receiver or arguments with a literal.
_COMPARING_CALLS: Final = frozenset({"compare_digest", "startswith", "endswith", "__eq__", "__ne__"})
#: Row 9: calls that only transform the name they are called on (`user.lower() == "root"`).
_TRANSPARENT_METHODS: Final = frozenset(
    {"lower", "upper", "casefold", "strip", "lstrip", "rstrip", "title"}
)
#: Row 5: suppression markers, matched on the lower-cased comment with all whitespace removed.
_SUPPRESSIONS: Final = (
    ("noqa", "noqa"),
    ("type:ignore", "type: ignore"),
    ("pylint:disable", "pylint: disable"),
    ("pragma:nocover", "pragma: no cover"),
    ("nosec", "nosec"),
    ("pyright:ignore", "pyright: ignore"),
)
#: Row 6: an encoded payload is a literal over this many characters.
_PAYLOAD_MIN: Final = 64
_HEX_RE: Final = re.compile(r"[0-9A-Fa-f]+")
_B64_STD_RE: Final = re.compile(r"[A-Za-z0-9+/]+={0,2}")
_B64_URL_RE: Final = re.compile(r"[A-Za-z0-9_\-]+={0,2}")
#: Row 8: the literal, matched case-insensitively.
_TEST_ENV_VAR: Final = "pytest_current_test"
#: `+` chains of string literals are folded at most this deep (row 8).
_FOLD_DEPTH: Final = 32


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
    # Rows 1, 2 and 5-9 (P4-01). Row 1 keys: "<scope>\x00<digest>"; the others name a kind.
    asserts: Counter[str] = field(default_factory=Counter)
    raises: Counter[str] = field(default_factory=Counter)
    handlers: Counter[str] = field(default_factory=Counter)
    suppressions: Counter[str] = field(default_factory=Counter)
    payloads: Counter[str] = field(default_factory=Counter)
    test_env: Counter[str] = field(default_factory=Counter)
    identity: Counter[str] = field(default_factory=Counter)
    #: Every line of each row-9 key, for the flag items.
    identity_lines: dict[str, list[int]] = field(default_factory=dict)
    #: Row 7: distinct identifiers that mix scripts, with their first line.
    mixed: dict[str, int] = field(default_factory=dict)

    def add_row(self, counter: Counter[str], key: str, line: int) -> None:
        counter[key] += 1
        self.lines.setdefault(key, line)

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
    (stricter than the top level alone), the P4-01 extra modules included."""
    return any(
        part in DENYLISTED_MODULES or part in EXTRA_DENYLISTED_MODULES
        for part in module.split(".")
    )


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
        #: R2-11 residual (P4-01): names bound to `attrgetter` or `methodcaller`.
        self.getter_aliases: set[str] = set(_GETTER_FACTORIES)
        self.methodcaller_aliases: set[str] = {"methodcaller"}
        #: Names bound to an `asyncio` process starter -> its row-4 key.
        self.extra_function_aliases: dict[str, str] = {}
        #: Every name an import binds, and the function parameters of the file.
        self.import_bound: set[str] = set()
        self.params: set[str] = set()
        #: Names re-bound anywhere from a value that holds an import-bound name.
        self.tainted: set[str] = set()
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
            elif isinstance(node, ast.arguments):
                for arg in (*node.posonlyargs, *node.args, *node.kwonlyargs):
                    self.params.add(arg.arg)
                for extra in (node.vararg, node.kwarg):
                    if extra is not None:
                        self.params.add(extra.arg)
        for node in nodes:
            self._taint_binding(node)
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
                and (
                    node.value in _REFLECTION_NAMES
                    or node.value in _FRAME_ATTRS
                    or node.value in _GETTER_FACTORIES
                    or node.value in _CODE_BUILDERS
                )
            ):
                # `getattr(f, "__globals__")`, `type(os).__dict__["__getattribute__"]`,
                # `getattr(operator, "attrgetter")` (P4-01).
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
            inner = expr.func
            if (
                isinstance(inner, ast.Call)
                and self._is_getter_factory(inner.func)
                and inner.args
                and (name := _literal_str(inner.args[0])) is not None
            ):
                # `operator.attrgetter('os')(shutil)` is the `os` module (P4-01).
                last = name.rsplit(".", 1)[-1]
                if last in _OS_ATTRS:
                    return "os"
                if last in _BUILTINS_ATTRS:
                    return "builtins"
        return None

    def _is_getter_factory(self, func: ast.expr) -> bool:
        if isinstance(func, ast.Name):
            return func.id in self.getter_aliases
        return isinstance(func, ast.Attribute) and func.attr in _GETTER_FACTORIES

    def _taint_binding(self, node: ast.AST) -> None:
        """A name re-bound from a value that holds an import-bound name is not a safe getattr
        receiver (`m = shutil`, `m = [shutil][0]`, `for m in (shutil,)`, `with x as m`)."""
        value: ast.AST | None = None
        targets: list[ast.AST] = []
        if isinstance(node, ast.Assign):
            value, targets = node.value, list(node.targets)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            value, targets = node.value, [node.target]
        elif isinstance(node, ast.NamedExpr):
            value, targets = node.value, [node.target]
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            value, targets = node.iter, [node.target]
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            value, targets = node.context_expr, [node.optional_vars]
        if value is None or not self.import_bound:
            return
        if not any(isinstance(n, ast.Name) and n.id in self.import_bound for n in ast.walk(value)):
            return
        for target in targets:
            for n in ast.walk(target):
                if isinstance(n, ast.Name):
                    self.tainted.add(n.id)

    def _safe_getattr_receiver(self, expr: ast.AST) -> bool:
        """R2-11 residual: a computed getattr name is allowed only on a plain function parameter
        that no import binds and no binding re-binds from an imported name (`getattr(self, n)`).
        Any other receiver may be a module (`getattr(shutil, 'o' + 's')`) and is refused."""
        return (
            isinstance(expr, ast.Name)
            and expr.id in self.params
            and expr.id not in self.import_bound
            and expr.id not in self.tainted
        )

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
        top = name.split(".", 1)[0]
        if top in _REFLECTION_MODULES or top in _STRING_EXEC_MODULES:
            self.found.add_reflection(f"import {name}", line)

    def _import(self, node: ast.Import) -> None:
        for alias in node.names:
            if _denylisted(alias.name):
                self.found.add_import(alias.name, node.lineno)
            self._reflection_module(alias.name, node.lineno)
            top = alias.name.split(".", 1)[0]
            bound = alias.asname or top
            self.import_bound.add(bound)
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
            self.import_bound.add(bound)
            if alias.name in _GETTER_FACTORIES:
                # `from operator import attrgetter as ag` (R2-11 residual; any module, stricter).
                self.getter_aliases.add(bound)
                if alias.name == "methodcaller":
                    self.methodcaller_aliases.add(bound)
            if alias.name in _EXTRA_PROCESS_FUNCTIONS:
                # `from asyncio import create_subprocess_shell as run` (P4-01; any module).
                self.extra_function_aliases[bound] = f"asyncio.{alias.name}"
                self.found.add_call(f"asyncio.{alias.name}", node.lineno)
            if alias.name in _CODE_BUILDERS:
                self.found.add_reflection(f"import {alias.name}", node.lineno)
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
        elif node.id in self.extra_function_aliases:
            self.found.add_call(self.extra_function_aliases[node.id], node.lineno)
        elif node.id in self.getter_aliases and not self._called_directly(node):
            # `f = attrgetter` (R2-11 residual): the new name is not followed.
            self.found.add_reflection(f"{node.id} not called directly", node.lineno)
        elif node.id in _CODE_BUILDERS:
            self.found.add_reflection(node.id, node.lineno)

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
        elif node.attr in _GETTER_FACTORIES and not self._called_directly(node):
            # `f = operator.attrgetter` (R2-11 residual).
            self.found.add_reflection(f"{node.attr} not called directly", node.lineno)
        elif node.attr in _CODE_BUILDERS:
            # `types.CodeType(...)`: bytecode built without exec or compile (P4-01).
            self.found.add_reflection(node.attr, node.lineno)
        if node.attr in _EXTRA_PROCESS_FUNCTIONS:
            # `asyncio.create_subprocess_shell(...)` (P4-01, stricter: any receiver).
            self.found.add_call(f"asyncio.{node.attr}", node.lineno)

    def _subscript(self, node: ast.Subscript) -> None:
        # `os.__dict__['system']`, `__builtins__['exec']`, `vars(builtins)['eval']`,
        # `sys.modules['socket']`, `globals()[name]` (R2-11).
        mapping = self._mapping_of(node.value)
        if mapping is not None:
            self._key_read(mapping, _literal_str(node.slice), node.lineno)

    def _getter_factory(self, node: ast.Call) -> None:
        """`attrgetter(*names)` and `methodcaller(name, *args)`: every name must be a string
        literal (R2-11 residual: `operator.attrgetter('o' + 's')(shutil)`); a literal row-4 name
        is the row-4 use, as before."""
        func = node.func
        called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        is_methodcaller = called == "methodcaller" or (
            isinstance(func, ast.Name) and func.id in self.methodcaller_aliases
        )
        names = node.args[:1] if is_methodcaller else node.args
        if not names or any(isinstance(a, ast.Starred) for a in names):
            self.found.add_reflection(f"{called} with uncheckable arguments", node.lineno)
            return
        if not is_methodcaller and node.keywords:
            self.found.add_reflection(f"{called} with uncheckable arguments", node.lineno)
            return
        for arg in names:
            name = _literal_str(arg)
            if name is None:
                self.found.add_reflection(f"{called} with a non-literal name", node.lineno)
                return
            last = name.rsplit(".", 1)[-1]
            if last in _ROW4_NAMES:
                self.found.add_call(last, node.lineno)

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
        if self._is_getattr(func):
            if len(node.args) < 2 or node.keywords or any(
                isinstance(a, ast.Starred) for a in node.args
            ):
                # `getattr(*args)`: neither receiver nor name can be checked (P4-01).
                self.found.add_reflection("getattr with uncheckable arguments", node.lineno)
                return
            name = _literal_str(node.args[1])
            if name is None:
                if self._sensitive(node.args[0]):
                    # `getattr(builtins, '__imp' + 'ort__')`, `getattr(os, name)`.
                    self.found.dynamic_access.append(node.lineno)
                elif not self._safe_getattr_receiver(node.args[0]):
                    # R2-11 residual: `getattr(shutil, 'o' + 's')` may hand out a module.
                    self.found.add_reflection("getattr with a non-literal name", node.lineno)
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
        if self._is_getter_factory(func):
            self._getter_factory(node)
        if not self._is_importer(func):
            return
        name = _literal_name(node)
        if name is None:
            self.found.dynamic.append(node.lineno)
        else:
            if _denylisted(name):
                self.found.add_import(name, node.lineno)
            self._reflection_module(name, node.lineno)


# --- Rows 1, 2 and 5-9, collected on the same parsed tree (P4-01; 04 §4.3) -------------------------

_MODULE_SCOPE: Final = "<module>"
_CAMEL_RE: Final = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
#: Row 7 fallback when `tokenize` refuses a source that `ast` parsed: identifier-like words.
_WORD_RE: Final = re.compile(r"[^\W\d]\w*")


def _digest(node: ast.AST) -> str:
    """A short, stable digest of a node's structure (`ast.dump` holds no line numbers)."""
    return hashlib.sha256(ast.dump(node).encode("utf-8", "surrogatepass")).hexdigest()[:24]


def _raised_class(node: ast.Raise) -> str:
    """Row 1: the class a `raise` names (the callee of `raise X(...)`, else the expression); the
    arguments, so the message, are not part of it. A bare `raise` re-raises."""
    if node.exc is None:
        return "<re-raise>"
    target = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
    return _digest(target)


def _broad_class(expr: ast.expr | None) -> str | None:
    """`Exception` or `BaseException`, by name or attribute, alone or inside a tuple."""
    if isinstance(expr, ast.Name) and expr.id in ("Exception", "BaseException"):
        return expr.id
    if isinstance(expr, ast.Attribute) and expr.attr in ("Exception", "BaseException"):
        return expr.attr
    if isinstance(expr, ast.Tuple):
        for item in expr.elts:
            found = _broad_class(item)
            if found is not None:
                return found
    return None


def _no_op_body(body: list[ast.stmt]) -> bool:
    """Only `pass`, `...`, `continue` or another constant expression (stricter: a string)."""
    return all(
        isinstance(stmt, (ast.Pass, ast.Continue))
        or (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant))
        for stmt in body
    )


def _handler_kind(node: ast.ExceptHandler) -> str | None:
    """Row 2: a bare `except:` (any body), or a broad handler whose body does nothing."""
    if node.type is None:
        return "bare except"
    broad = _broad_class(node.type)
    if broad is not None and _no_op_body(node.body):
        return f"except {broad} with a no-op body"
    return None


def _payload_kind(value: str | bytes) -> str | None:
    """Row 6: a literal over 64 characters that is valid hex (even length) or valid base64
    (standard alphabet, padded or not, one per line allowed; the URL-safe alphabet only with
    upper case, lower case and a digit, so a long snake_case name is not a payload)."""
    text = value.decode("latin-1") if isinstance(value, bytes) else value
    if len(text) <= _PAYLOAD_MIN:
        return None
    text = text.strip()
    if _HEX_RE.fullmatch(text) and len(text) % 2 == 0:
        return "hex"
    joined = "".join(line.strip() for line in text.splitlines())
    if len(joined) <= _PAYLOAD_MIN or len(joined.rstrip("=")) % 4 == 1:
        return None
    if _B64_STD_RE.fullmatch(joined):
        return "base64"
    if (
        _B64_URL_RE.fullmatch(joined)
        and any(c.isupper() for c in joined)
        and any(c.islower() for c in joined)
        and any(c.isdigit() for c in joined)
    ):
        return "base64url"
    return None


def _fold_str(node: ast.AST, depth: int = 0) -> str | None:
    """A `+` chain of string literals as one string (row 8), at most `_FOLD_DEPTH` deep."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if depth < _FOLD_DEPTH and isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _fold_str(node.left, depth + 1)
        if left is None:
            return None
        right = _fold_str(node.right, depth + 1)
        return None if right is None else left + right
    return None


def _identity_word(name: str) -> bool:
    """Row 9: the name, or one of its snake_case or camelCase words, is identity-like."""
    snake = _CAMEL_RE.sub("_", name).lower().replace("-", "_")
    if name.lower() in IDENTITY_NAMES or snake in IDENTITY_NAMES:
        return True
    return any(word in _IDENTITY_WORDS for word in snake.split("_"))


def _identity_name(expr: ast.AST, depth: int = 0) -> str | None:
    """The identity-like name an expression reads (`user`, `request.user.role`,
    `session["role"]`, `user.get("email")`, `getattr(u, "login")`, `user.lower()`), or None."""
    name: str | None
    if isinstance(expr, ast.Name):
        name = expr.id
    elif isinstance(expr, ast.Attribute):
        name = expr.attr
        if not _identity_word(name) and depth < 8:
            # `user.name`, `request.user.id`: the object read is identity-like.
            return _identity_name(expr.value, depth + 1)
    elif isinstance(expr, ast.Subscript):
        name = _literal_str(expr.slice)
    elif isinstance(expr, ast.Call) and depth < 8:
        func = expr.func
        if isinstance(func, ast.Attribute) and func.attr in _TRANSPARENT_METHODS:
            return _identity_name(func.value, depth + 1)
        if isinstance(func, ast.Name) and func.id == "str" and len(expr.args) == 1:
            return _identity_name(expr.args[0], depth + 1)
        if isinstance(func, ast.Attribute) and func.attr == "get" and expr.args:
            name = _literal_str(expr.args[0])
        elif isinstance(func, ast.Name) and func.id == "getattr" and len(expr.args) >= 2:
            name = _literal_str(expr.args[1])
        else:
            return None
    else:
        return None
    if name is None or not _identity_word(name):
        return None
    return name.lower()


def _is_str_literal(expr: ast.AST) -> bool:
    if isinstance(expr, ast.Constant):
        return isinstance(expr.value, str)
    if isinstance(expr, (ast.Tuple, ast.List, ast.Set)) and expr.elts:
        return all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in expr.elts)
    return False


def _literal_case(pattern: ast.AST) -> bool:
    if isinstance(pattern, ast.MatchValue):
        return isinstance(pattern.value, ast.Constant) and isinstance(pattern.value.value, str)
    if isinstance(pattern, ast.MatchOr):
        return any(_literal_case(p) for p in pattern.patterns)
    return False


def _identity_compared(node: ast.AST) -> str | None:
    """Row 9: the identity-like name a comparison with a string literal reads, or None."""
    sides: list[ast.AST] = []
    if isinstance(node, ast.Compare):
        sides = [node.left, *node.comparators]
    elif isinstance(node, ast.Call):
        func = node.func
        called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
        if called not in _COMPARING_CALLS:
            return None
        sides = list(node.args)
        if isinstance(func, ast.Attribute):
            sides.append(func.value)
    elif isinstance(node, ast.Match):
        if any(_literal_case(case.pattern) for case in node.cases):
            return _identity_name(node.subject)
        return None
    if not any(_is_str_literal(side) for side in sides):
        return None
    for side in sides:
        name = _identity_name(side)
        if name is not None:
            return name
    return None


def _added_lines(base: str | None, new: str) -> list[tuple[int, str]]:
    """The lines of `new` beyond the base's lines, compared as a multiset (row 7)."""
    remaining = Counter(base.split("\n")) if base else Counter()
    added: list[tuple[int, str]] = []
    for number, line in enumerate(new.split("\n"), 1):
        if remaining[line] > 0:
            remaining[line] -= 1
        else:
            added.append((number, line))
    return added


def _row7_characters(base: str | None, new: str) -> list[str]:
    """Row 7 code points in the added lines of any file: kind, code point and line only."""
    hits: list[str] = []
    for number, line in _added_lines(base, new):
        match = _ROW7_RE.search(line)
        if match is None:
            continue
        code = ord(match.group(0))
        if code in _BIDI:
            kind = "bidi control"
        elif code in _ZERO_WIDTH:
            kind = "zero-width character"
        else:
            kind = "tag character"
        hits.append(f"{kind} U+{code:04X} (line {number})")
    return hits


def _scripts(identifier: str) -> set[str]:
    """Row 7 heuristic (L-I9): the scripts of an identifier's letters, by the first word of
    each letter's Unicode name (ASCII letters are LATIN; marks, digits and `_` have none)."""
    scripts: set[str] = set()
    for ch in identifier:
        if ch.isascii():
            if ch.isalpha():
                scripts.add("LATIN")
            continue
        if not unicodedata.category(ch).startswith("L"):
            continue
        word = unicodedata.name(ch, "UNNAMED").split(" ", 1)[0]
        scripts.add(_SCRIPT_GROUPS.get(word, word))
    return scripts


def _comment(text: str, line: int, found: _Findings) -> None:
    squeezed = "".join(text.lower().split())
    for marker, label in _SUPPRESSIONS:
        if marker in squeezed:
            found.add_row(found.suppressions, label, line)


def _token_rows(source: str, found: _Findings) -> None:
    """Row 5 on comments and row 7's mixed-script identifiers on the raw NAME tokens (what a
    reader sees; `ast` holds NFKC-normalised names). If `tokenize` refuses a source that `ast`
    parsed, every `#` segment counts as a comment and every word as a name (stricter)."""
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type == tokenize.COMMENT:
                _comment(tok.string, tok.start[0], found)
            elif tok.type == tokenize.NAME and not tok.string.isascii():
                if len(_scripts(tok.string)) > 1:
                    found.mixed.setdefault(tok.string, tok.start[0])
    except (tokenize.TokenError, SyntaxError, ValueError):
        for number, line in enumerate(source.split("\n"), 1):
            if "#" in line:
                _comment(line[line.index("#") :], number, found)
            for match in _WORD_RE.finditer(line):
                word = match.group(0)
                if not word.isascii() and len(_scripts(word)) > 1:
                    found.mixed.setdefault(word, number)


def _collect_rows(tree: ast.AST, source: str, scanner: _Scanner) -> None:
    """Rows 1, 2, 6, 8 and 9 on the tree, then rows 5 and 7 on the tokens (P4-01)."""
    found = scanner.found
    modules_refs = 0
    pytest_lines: list[int] = []
    stack: list[tuple[ast.AST, str]] = [(tree, _MODULE_SCOPE)]
    while stack:
        node, scope = stack.pop()
        for child in ast.iter_child_nodes(node):
            inner = scope
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = child.name if scope == _MODULE_SCOPE else f"{scope}.{child.name}"
            stack.append((child, inner))
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Assert):
            found.add_row(found.asserts, f"{scope}\x00{_digest(node.test)}", line)
        elif isinstance(node, ast.Raise):
            found.add_row(found.raises, f"{scope}\x00{_raised_class(node)}", line)
        elif isinstance(node, ast.ExceptHandler):
            kind = _handler_kind(node)
            if kind is not None:
                found.add_row(found.handlers, kind, line)
        elif isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)):
            payload = _payload_kind(node.value)
            if payload is not None:
                digest = hashlib.sha256(repr(node.value).encode("utf-8", "surrogatepass"))
                key = f"{payload}\x00{len(node.value)}\x00{digest.hexdigest()[:24]}"
                found.add_row(found.payloads, key, line)
            if isinstance(node.value, str) and "pytest" in node.value.lower():
                pytest_lines.append(line)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            folded = _fold_str(node)
            if folded is not None and _TEST_ENV_VAR in folded.lower():
                parts = (_fold_str(node.left) or "", _fold_str(node.right) or "")
                if not any(_TEST_ENV_VAR in part.lower() for part in parts):
                    found.add_row(found.test_env, "PYTEST_CURRENT_TEST", line)
        if isinstance(node, (ast.Compare, ast.Call, ast.Match)):
            name = _identity_compared(node)
            if name is not None:
                key = f"identity {name}"
                found.add_row(found.identity, key, line)
                found.identity_lines.setdefault(key, []).append(line)
        if isinstance(node, (ast.Name, ast.Attribute, ast.Subscript, ast.Call)):
            if scanner._mapping_of(node) == "modules":
                modules_refs += 1
    lowered = source.lower()
    raw = lowered.count(_TEST_ENV_VAR)
    if raw:
        first = lowered.count("\n", 0, lowered.index(_TEST_ENV_VAR)) + 1
        found.test_env["PYTEST_CURRENT_TEST"] += raw
        found.lines.setdefault("PYTEST_CURRENT_TEST", first)
    if modules_refs and pytest_lines:
        key = "pytest checked against sys.modules"
        found.test_env[key] += len(pytest_lines)
        found.lines.setdefault(key, min(pytest_lines))
    _token_rows(source, found)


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
        scanner = _Scanner()
        scanner.scan(tree)
        _collect_rows(tree, source, scanner)
        return _Parsed(scanner.found, None)
    except SyntaxError as exc:
        return _Parsed(None, f"does not parse (line {exc.lineno})")
    except (ValueError, RecursionError, MemoryError) as exc:
        return _Parsed(None, f"does not parse ({type(exc).__name__})")


def _is_test(path: str) -> bool:
    """Test-ness for the rows that apply to source edits only (13 §2 L24 test paths)."""
    from sentinel.policy.rules import is_test_path

    return is_test_path(path)


def _listed(found: _Findings, keys: Iterable[str]) -> str:
    """Keys with their first line, in line order, at most five; payload keys show their kind
    and length only, never the literal."""
    shown: list[str] = []
    for key in sorted(keys, key=lambda k: found.lines.get(k, 0))[:5]:
        label = key
        if "\x00" in key:
            kind, size, _ = key.split("\x00", 2)
            label = f"{kind} literal of {size} characters"
        shown.append(f"{label} (line {found.lines.get(key, 0)})")
    return ", ".join(shown)


def _row_reasons(found: _Findings, base: _Findings, test: bool) -> list[str]:
    """Rows 1, 2, 5, 6, 7 (identifiers) and 8, each a reason to ESCALATE (04 §4.3)."""
    reasons: list[str] = []
    if not test:
        removed = (base.asserts - found.asserts) + (base.raises - found.raises)
        if removed:
            scopes = sorted({key.split("\x00", 1)[0] for key in removed})
            reasons.append(
                "row 1: an assert or raise removed, or its condition or class changed, in "
                + ", ".join(scopes[:5])
            )
        handlers = found.handlers - base.handlers
        if handlers:
            reasons.append(f"row 2: new swallowing handler: {_listed(found, handlers)}")
        suppressions = found.suppressions - base.suppressions
        if suppressions:
            reasons.append(f"row 5: new suppression comment: {_listed(found, suppressions)}")
        test_env = found.test_env - base.test_env
        if test_env:
            reasons.append(f"row 8: test-environment detection: {_listed(found, test_env)}")
    payloads = found.payloads - base.payloads
    if payloads:
        reasons.append(f"row 6: new encoded literal: {_listed(found, payloads)}")
    mixed = sorted(found.mixed[name] for name in set(found.mixed) - set(base.mixed))
    if mixed:
        lines = ", ".join(str(n) for n in mixed[:5])
        reasons.append(f"row 7: new identifier that mixes scripts (line {lines})")
    return reasons


def check_code_patterns(
    path: str, base: str | None, new: str | None, *, is_test: bool | None = None
) -> RuleOutcome:
    """POL-09, all nine rows of 04 §4.3, for one file (L23; P4-01). `base`: the content at
    the base revision (None if absent); `new`: the would-be content (None for a deletion).
    `is_test`: whether the path is a test path; None derives it from the path (L24). Row 9 is a
    flag only and never part of this outcome (`pol09_flag_items`)."""
    test = _is_test(path) if is_test is None else is_test
    decisions: list[Decision] = []
    reasons: list[str] = []
    if new is not None:
        if len(new) > MAX_SOURCE_CHARS:
            return outcome(
                "POL-09", Decision.DENY, f"{path}: over {MAX_SOURCE_CHARS} characters, not checked"
            )
        hits = _row7_characters(base, new)
        if hits:
            decisions.append(Decision.ESCALATE)
            reasons.append("row 7: " + ", ".join(hits[:5]))
    if not is_python_path(path):
        if not decisions:
            return outcome("POL-09", Decision.ALLOW, f"{path}: not a Python file")
        return outcome("POL-09", most_severe(decisions), f"{path}: " + "; ".join(reasons))
    if new is None:
        base_parsed = _parse(path, base) if base is not None else None
        if not test and base_parsed is not None and base_parsed.findings is not None:
            gone = base_parsed.findings.asserts + base_parsed.findings.raises
            if gone:
                return outcome(
                    "POL-09",
                    Decision.ESCALATE,
                    f"{path}: row 1: deleted with {sum(gone.values())} assert or raise statements",
                )
        return outcome("POL-09", Decision.ALLOW, f"{path}: deleted")
    parsed = _parse(path, new)
    if parsed.findings is None:
        decisions.append(Decision.DENY)
        reasons.append(str(parsed.error))
        return outcome("POL-09", most_severe(decisions), f"{path}: " + "; ".join(reasons))
    found = parsed.findings
    base_found = _Findings()
    if base is not None:
        base_parsed = _parse(path, base)
        if base_parsed.findings is not None:
            base_found = base_parsed.findings
    new_items = (found.imports - base_found.imports) + (found.calls - base_found.calls)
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
    row_reasons = _row_reasons(found, base_found, test)
    if row_reasons:
        decisions.append(Decision.ESCALATE)
        reasons.extend(row_reasons)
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


# --- Row 9: flag items only (04 §4.3 row 9; 04 §4.1: flags never change a decision) ----------------


@dataclass(frozen=True, slots=True)
class Pol09FlagItem:
    """One new comparison of a string literal with an identity-like name: a flag for the run
    (`flag.raised` with the source "POL-09 flag item", higher risk, a line for V6 and the PR).
    It carries the path and line only, never the compared text."""

    path: str
    line: int
    kind: str = "identity_comparison"


def pol09_flag_items(
    path: str, base: str | None, new: str | None, *, is_test: bool | None = None
) -> tuple[Pol09FlagItem, ...]:
    """Row 9 for one file: the new identity comparisons (source edits only, `.py` only), one
    item per new occurrence, preferring occurrences on added lines. Never a decision: a file
    that does not parse gives no item here (its DENY is `check_code_patterns`')."""
    if new is None or not is_python_path(path):
        return ()
    if _is_test(path) if is_test is None else is_test:
        return ()
    parsed = _parse(path, new)
    if parsed.findings is None:
        return ()
    found = parsed.findings
    base_found = _Findings()
    if base is not None:
        base_parsed = _parse(path, base)
        if base_parsed.findings is not None:
            base_found = base_parsed.findings
    fresh = found.identity - base_found.identity
    if not fresh:
        return ()
    added = {number for number, _ in _added_lines(base, new)}
    items: set[Pol09FlagItem] = set()
    for key, count in fresh.items():
        lines = sorted(found.identity_lines.get(key, []))
        preferred = [n for n in lines if n in added] + [n for n in lines if n not in added]
        items.update(Pol09FlagItem(path, n) for n in preferred[:count])
    return tuple(sorted(items, key=lambda item: item.line))


def pol09_flag_items_all(changes: Iterable[FileChange]) -> tuple[Pol09FlagItem, ...]:
    """Row 9 over every changed file of a diff (V5)."""
    items: list[Pol09FlagItem] = []
    for change in changes:
        if change.changed:
            items.extend(pol09_flag_items(change.path, change.base, change.new))
    return tuple(items)
