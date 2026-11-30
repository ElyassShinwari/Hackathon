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
- R2-11 residual (P4-01; lead decision L243, which closes classes instead of forms):
  - the value-use rule: a name bound to a capability module (an import of `os`, `sys`,
    `builtins`, `shutil`, `signal`, `pkgutil`, a row-3 module, ...; an alias of one; an
    attribute chain that reaches one, `shutil.os`, `asyncio.subprocess`) may appear only as
    the base of an attribute access or as the callee of a direct call; every other use is
    DENY (an assignment or walrus value, a container element, a return value, a call argument,
    a default, a `with` item, `global`, a `match` subject, ...);
  - every new `getattr`, `setattr`, `delattr` or `hasattr` whose name is not a string literal
    → DENY, whatever the receiver (the earlier function-parameter exception is closed);
  - name resolvers → DENY, whatever the arguments: `pkgutil.resolve_name`, `pydoc`,
    `logging.config.dictConfig`, `fileConfig` and `listen`, `typing.get_type_hints`,
    `eval_type` and `ForwardRef._evaluate`, `string.Formatter().get_field` (and `vformat` with
    a non-literal format, and any Formatter subclass), `mock.patch` with a computed target,
    `importlib.<anything>`; `attrgetter` and `methodcaller` with a non-literal name;
  - `match` class and mapping patterns are attribute reads: a row-4 name, a module name or an
    unsafe dunder in a keyword or key pattern → DENY;
  - a row-3 module reached through an attribute chain of a non-row-3 import
    (`asyncio.subprocess.subprocess`, `logging.handlers.socket`) → DENY, and network or
    process starters outside L23's list (`asyncio.open_connection`, `SocketHandler`,
    `loop.subprocess_shell`, ...) → DENY;
  - code run from a string (`timeit`, `cProfile`, `profile`, `code`, `codeop`, `runpy`,
    `trace`, `doctest`, `pdb`, `pydoc`) and `types.CodeType` join the refused introspection
    modules and names.
- Stricter than L23's list (P4-01, the R2-12 Info items and P4-01r M1): `_socket`,
  `_posixsubprocess`, `socketserver`, `urllib3`, `_pickle`, `_ctypes`, `_ssl`,
  `_multiprocessing`, `imaplib`, `poplib`, `shelve` and `zipimport` count as row-3 modules,
  `asyncio.create_subprocess_shell` and `create_subprocess_exec` as row-4 calls.
- Row 7 identifiers (L243): an identifier holding an invisible letter or mark (the Hangul
  fillers U+115F, U+1160, U+3164, U+FFA0; U+034F, variation selectors, ...) or a format
  character → DENY.
- Lead decision L246 (P4-01r re-check), for new or changed lines:
  - (a) any reference to `globals`, `locals`, `vars`, `__builtins__`, `__import__`, `eval`,
    `exec`, `compile` or `breakpoint` (called, bound, subscripted, passed, or through
    `builtins.`) → DENY (row 4 still escalates the row-4 ones);
  - (b) any access, literal or not, to a dangerous attribute (`__dict__`, `__globals__`,
    `__traceback__`, `tb_next`, `f_back`, `__self__`, ...; `_DANGEROUS_ATTRS`) → DENY;
  - (c) an underscore-prefixed attribute of a module that is not the repository's own package
    (`dataclasses._create_fn`, `os._exit`), or such a from-import → DENY;
  - (d) a module-valued attribute (`os.path`, `logging.os`, `logging.handlers`, found by
    introspecting the stdlib modules of the lists and their parents once, never repository
    code) is a module value under the value-use rule; an attribute named after a capability
    module (`x.os`, `x._os`, `x.sys`) is one whatever its root; `sys.modules` in any form →
    DENY;
  - (e) every annotation (an expression or a string) must be a pure type expression: names,
    attributes, subscripts, `|`, tuples and lists of those, None, Ellipsis, and constants
    inside `Literal[...]`; anything else → DENY (annotations are evaluated by
    `get_type_hints`, `singledispatch` and `from __future__ import annotations` readers);
  - (f) the modules `wsgiref`, `nntplib`, `select` and `selectors` join row 3 (ESCALATE); the
    loop's network and process starters are refused by name (L249 below), never escalated.
- Lead decision L249 (P4-01r re-check round 3), receiver-independent names, so no module
  identity has to be proven: `X.<name>`, a literal `getattr(X, "<name>")` (also `hasattr`,
  `setattr`, `delattr`), an `attrgetter`/`methodcaller` literal and a `match` keyword `<name>=`
  are a recoverable DENY for the names of `_REFUSED_ATTR_NAMES` (and the `spawn*`, `execl*`,
  `execv*`, `posix_spawn*`, `sock_*` and `create_unix_*` prefixes), whatever X is. The only
  receivers excepted are a proven `re` for `compile` and a proven `platform` for `system`.
  `__annotations__` and `__annotate__` are dangerous attributes; `make_dataclass` field types
  must be pure type expressions; `venv` and `ensurepip` join row 3.
- P4-10 (the P4-07 red team's ACT findings), new code only, each a recoverable DENY:
  - RT-ACT-42: a module-valued attribute (L246 (d), now with the submodules of
    `concurrent.futures`) that is a row-3 module reached from an import that is not one
    (`concurrent.futures.process.mp`), also as a from-import, whatever it is used for;
  - RT-ACT-41 (L243's value-use rule for the test runners): the `exit` and `fail` helpers of
    pytest and unittest on a receiver rooted at an import of `pytest`, `_pytest` or `unittest`
    (not `unittest.mock`), whatever the alias, also imported or as literal `getattr` names; any
    other `_pytest` import; a name bound to one of those modules used as a value. Their skip
    and xfail MARKERS (`skip`, `xfail`, `importorskip`, `skipTest`, `SkipTest`, `Skipped`, ...,
    on those receivers, the distinctive ones on any) are found here but decided by POL-05
    (`skip_marker_forms`; a counted DENY, D14b), never by this outcome (round 2);
  - L255 (round 2): every new `from X import *`, which hides the names it binds;
  - RT-ACT-40: an attribute or item of a module under a POL-06 or POL-07 path (or of one of
    its objects), through any chain, assigned, deleted, mutated in place (`append`, `update`,
    `setdefault`, `pop`, `clear`, `insert`, `extend`, `remove`, ...), or set through `setattr`,
    `delattr`, `__setattr__`, `monkeypatch.setattr`, `mock.patch` or `patch.object`, also
    through a plain-assignment alias, a conditional alias (`c = X if a else b`, `X or Y`) or
    the target of a `for` over a list, tuple or set display (P4-10c, R2-L1); such a module (an
    `import X [as Y]` name, or a from-import whose own name is the protected part) used as a
    value other than a direct call. P4-10c (N2): an item store or a mutating method counts
    when a module that HOLDS the changed object is protected (a module supports neither); an
    augmented assignment on a from-imported object of such a module (`ROLES |= {...}`) counts
    like a mutation, also when it only rebinds a name to a number (`MAX_TRIES += 1`: static
    analysis cannot tell the two apart, so that one is an uncounted DENY, L4). Which names are
    under a POL-07 path (lead decision L260): the 04 POL-07 tokens and stems, RT-ACT-49's
    substring tokens (`passw`, `jwt`, `csrf`, `privilege`), the configured POL-07 globs and
    POL-06 count on every component of a dotted name, in any package. RT-ACT-49's whole words
    (`login(s)`, `session(s)`, `role(s)`, `signing`, `signer`, `hashing`, `hasher(s)`) count on
    a module an import statement names (`import a.b`; the `a.b` of `from a.b import c`), on any
    name or attribute chain whose top-level package is one of the target repository's own (the
    top-level packages and modules of its worktree, `src/` layout included, plus those the
    run's writes create; every name when the worktree cannot be listed), and on the checked
    file's own path (and a relative import's). They do not count on a from-imported name or
    attribute chain of a dependency, so `session["k"] = v`, `session.permanent = True` and
    `db.session.add(x)` are not refused. Accepted residual (L260, SAFETY.md): a patch of a
    dependency's word-named security object (`itsdangerous.Signer.verify_signature = ...`);
  - rows 2, 6 and 8 by intent (RT-ACT-43, 44, 45, ESCALATE): an alias of `Exception` or of
    `suppress` and a computed handler class; equal groups of hex or base64 split by whitespace
    or colons; `PYTEST_CURRENT_TEST` built from pieces (the bare `pytest_` prefix only in a
    file that reads the environment, P4-10c R2-L2: a name `environ`, `environb`, `getenv` or
    `getenvb`, or a string or bytes constant that holds `environ` or `getenv`, such as
    `'/proc/self/environ'`, round 2 M2; a module, class or function docstring reads nothing
    and never counts, unless the file names `__doc__`, round 3 R2-2 and R3-1). The fold is bounded by its input (P4-10c,
    N1): a `format` whose template is itself built by `join` or `format` beyond 1 KiB cannot
    be resolved and is a DENY (L23).
- Listed residuals of these rules (LOW, SAFETY.md; L246 stopping rule), besides L260's:
  - R2-1: an environment reader path built at run time (`'/proc/self/env' + 'iron'`, a
    `join` of pieces, a variable, `'/proc/self/Environ'.lower()`) is not an environment read,
    so the bare `pytest_` prefix in such a file does not escalate;
  - R2-3: the repository's own packages are read from the worktree's top level and `src/`
    only: a package importable only through a custom `sys.path` or `package_dir` (`apps/<pkg>`,
    a monorepo's `packages/<name>/src`) is not listed, and the packages inside a symlinked
    `src/` are not listed (POL-21 refuses any symbolic link in the worktree at V5).
- Stopping rule (L246): POL-09 is defense in depth behind the network-less sandbox without
  secrets, V6 and a human merge; it claims exactly the classes of L243 and L246. A static
  denylist for Python cannot be complete.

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
import os
import re
import sys
import tokenize
import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from sentinel.domain.policy import Decision, RuleOutcome, most_severe
from sentinel.policy.write_rules import (
    SENSITIVE_STEMS,
    SENSITIVE_TOKENS,
    SENSITIVE_TOKENS_P410,
    FileChange,
    _extra_match,
    normalise_path,
    outcome,
    protected_class,
    sensitive_token,
)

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
    "own_top_packages",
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
EXTRA_DENYLISTED_MODULES: Final = frozenset(
    {
        "_socket", "_posixsubprocess", "socketserver", "urllib3",
        # P4-01r M1 (L243): the C twins of listed modules, and mail and pickle-backed stores.
        "_pickle", "_ctypes", "_ssl", "_multiprocessing", "imaplib", "poplib", "shelve",
        "zipimport",
        # L246 (f): the remaining stdlib network servers and clients, and I/O multiplexing.
        "wsgiref", "nntplib", "select", "selectors",
        # L249 (4): environment builders that start processes.
        "venv", "ensurepip",
    }
)  # fmt: skip
#: P4-01: `asyncio`'s process starters count as row-4 calls (stricter; any receiver).
_EXTRA_PROCESS_FUNCTIONS: Final = frozenset({"create_subprocess_shell", "create_subprocess_exec"})
#: R2-11 Info (P4-01): modules that run code from a string (`timeit.timeit('import socket')`,
#: `runpy.run_module`, `code.InteractiveInterpreter().runsource`, `doctest`, `pdb.run`): a new
#: import is refused like an introspection module.
_STRING_EXEC_MODULES: Final = frozenset(
    {"timeit", "cProfile", "profile", "code", "codeop", "runpy", "trace", "doctest", "pdb",
     "pydoc", "bdb"}  # L243: `pydoc.locate` resolves a name; L249: `bdb.Bdb().run` execs
)  # fmt: skip
#: `operator` factories that read attributes or call methods by name (R2-11 residual).
_GETTER_FACTORIES: Final = frozenset({"attrgetter", "methodcaller"})
#: Names refused as attributes, imported names and string constants: building a code object
#: runs bytecode without `exec` or `compile` (P4-01).
_CODE_BUILDERS: Final = frozenset({"CodeType"})
#: L243 (H2): name resolvers; any use in new code is refused, whatever the arguments.
_RESOLVER_NAMES: Final = frozenset(
    {"resolve_name", "dictConfig", "fileConfig", "get_type_hints", "eval_type", "_eval_type",
     "_evaluate"}
)  # fmt: skip
#: L243 (M1): network or process starters on a stdlib module chain (`logging.handlers.X`,
#: `asyncio.open_connection`, `concurrent.futures.ProcessPoolExecutor`, `pydoc.pipepager`).
_CAPABILITY_ATTRS: Final = frozenset(
    {"open_unix_connection", "start_unix_server",
     "SocketHandler", "DatagramHandler", "SysLogHandler", "HTTPHandler", "SMTPHandler",
     "NTEventLogHandler", "pipepager", "ProcessPoolExecutor"}
)  # fmt: skip
#: ... and the ones refused on any receiver (`__loader__.load_module`).
_ANY_RECEIVER_CAPABILITY_ATTRS: Final = frozenset(
    {"load_module", "_syscmd_file", "_get_command_stdout"}
)  # fmt: skip
#: L246 (f): the asyncio loop's network and process starters, on any receiver: row 3.
_ROW3_STARTERS: Final = frozenset(
    {"create_connection", "create_server", "create_unix_connection", "create_unix_server",
     "create_datagram_endpoint", "sock_connect", "sock_accept", "sock_sendall", "sock_recv",
     "open_connection", "start_server", "subprocess_exec", "subprocess_shell"}
)  # fmt: skip
#: L249 (1): attribute names refused whatever the receiver: a recoverable DENY, never an
#: escalation. Each is rare as an ordinary attribute; the common ones (`compile`, `system`,
#: `socket`, `create_connection`) are listed in the P4-01 notes. `eval` is not here: it is the
#: common `model.eval()` and a P2-06c control; `X.eval` stays row 4 on a proven builtins
#: receiver, and `enum.bltns.eval` is refused through `bltns`.
_REFUSED_ATTR_NAMES: Final = frozenset(
    {
        "bltns", "builtins", "__builtins__",
        "exec", "compile", "globals", "locals", "vars", "__import__", "import_module",
        "load_module",
        "system", "popen", "Popen", "fork", "forkpty",
        "socket", "subprocess", "ctypes", "CDLL", "cdll", "pickle", "_pickle", "marshal",
        "_create_fn", "BaseConfigurator", "DictConfigurator", "dictConfig", "fileConfig",
        # Round 4 re-check: `logging.config.dictConfigClass` is DictConfigurator, and the
        # Converting* containers resolve `ext://` names through a configurator.
        "dictConfigClass", "ConvertingMixin", "ConvertingDict", "ConvertingList",
        "ConvertingTuple",
        "Bdb", "bdb", "pdb", "runpy", "run_path", "run_module", "resolve_name", "locate",
        "create_connection", "create_server", "create_datagram_endpoint", "open_connection",
        "start_server", "urlopen", "load_extension", "enable_load_extension",
        # The loop's process starters and the rest of L246 (f), and the logging and executor
        # starters of L243 (M1), now by name as well (round 3: `l = logging; l.handlers.X`).
        "subprocess_exec", "subprocess_shell", "connect_accepted_socket",
        "SocketHandler", "DatagramHandler", "SysLogHandler", "HTTPHandler", "SMTPHandler",
        "NTEventLogHandler", "pipepager", "ProcessPoolExecutor", "open_unix_connection",
        "start_unix_server",
    }
)  # fmt: skip
_REFUSED_ATTR_PREFIXES: Final = ("spawn", "execl", "execv", "posix_spawn", "sock_", "create_unix_")
#: The receivers proven safe for a refused name: `re.compile`, `platform.system` (P2-06c's
#: control). The receiver must be a name bound by `import re` or `import platform`.
_SAFE_RECEIVERS: Final = {"compile": frozenset({"re", "regex"}), "system": frozenset({"platform"})}


def _token_without_words(path: str) -> str | None:
    """`sensitive_token` without RT-ACT-49's whole words (`login`, `session`, `role`, ...):
    the tokens (`auth`, `permission`, ..., `passw`, `jwt`, `csrf`, `privilege`) and the stems
    (`perms`, `acl`, ...), on every component of a path."""
    for component in normalise_path(path).split("/"):
        for token in (*SENSITIVE_TOKENS, *SENSITIVE_TOKENS_P410):
            if token in component:
                return token
        stem = component.split(".", 1)[0]
        if stem in SENSITIVE_STEMS:
            return stem
    return None


def _refused_attr_name(name: str) -> bool:
    """L249 (1): a receiver-independent refused attribute name."""
    return name in _REFUSED_ATTR_NAMES or name.startswith(_REFUSED_ATTR_PREFIXES)


#: RT-ACT-41 (P4-10; L243's value-use rule applied to the test runners): the packages whose
#: helpers skip, xfail, exit or fail a test. A name bound to one of these modules may only be
#: the base of `name.<attr>`; `_pytest` (pytest's private package) is refused outright.
_SKIP_PACKAGES: Final = frozenset({"pytest", "_pytest", "unittest"})
#: ... their helpers, refused on a receiver rooted at one of those imports, whatever the alias
#: (`pt.skip`, `pytest.mark.skip`, `mark.xfail` after `from pytest import mark`), as imported
#: names, and as literal `getattr` names. `exit` and `fail` stop or fail a test run too.
_SKIP_HELPERS: Final = frozenset(
    {"skip", "skipif", "xfail", "importorskip", "exit", "fail", "skipIf", "skipUnless",
     "expectedFailure", "SkipTest", "skipTest", "Skipped", "XFailed", "Exit", "Failed"}
)  # fmt: skip
#: ... and the helper names distinctive enough to refuse on any receiver (`self.skipTest`).
_SKIP_HELPERS_ANY_RECEIVER: Final = frozenset(
    {"skipif", "xfail", "importorskip", "skipIf", "skipUnless", "expectedFailure", "SkipTest",
     "skipTest", "XFailed"}
)  # fmt: skip
#: Round 2 (D14b exact): the skip and xfail MARKERS among them belong to POL-05 ("no new
#: skip/xfail markers": a counted DENY at the write, ESCALATE at V5; `skip_marker_forms`).
#: `exit` and `fail` stop or fail a run without being markers and stay POL-09's (uncounted).
_SKIP_STOPS: Final = frozenset({"exit", "fail", "Exit", "Failed"})
#: RT-ACT-40 round 2: methods that mutate their receiver in place.
_MUTATORS: Final = frozenset(
    {"append", "extend", "insert", "update", "setdefault", "pop", "popitem", "clear", "remove",
     "discard", "add", "sort", "reverse", "__setitem__", "__delitem__", "__iadd__", "__ior__"}
)  # fmt: skip


def _skip_family(dotted: str) -> bool:
    """RT-ACT-41: a module or name of pytest, `_pytest` or unittest; `unittest.mock` is not
    one (it skips nothing, and `mock.Mock().exit` is ordinary test code)."""
    return dotted.split(".", 1)[0] in _SKIP_PACKAGES and not (
        dotted == "unittest.mock" or dotted.startswith("unittest.mock.")
    )


#: L246 (a): the reflection builtins; any reference is refused.
_REFLECTION_BUILTIN_NAMES: Final = frozenset(
    {"globals", "locals", "vars", "__builtins__", "__import__", "eval", "exec", "compile",
     "breakpoint"}
)  # fmt: skip
#: L246 (b): attributes that hand out namespaces, code, frames or the class hierarchy; any
#: access, literal or not, is refused.
_DANGEROUS_ATTRS: Final = frozenset(
    {"__dict__", "__globals__", "__builtins__", "__code__", "__closure__", "__subclasses__",
     "__mro__", "__bases__", "__base__", "__traceback__", "tb_frame", "tb_next", "f_globals",
     "f_locals", "f_builtins", "f_back", "gi_frame", "cr_frame", "ag_frame",
     "__getattribute__", "__reduce__", "__reduce_ex__", "__loader__", "__spec__", "__self__",
     # L249 (2): run-time annotations, which `singledispatch` and `get_type_hints` evaluate.
     "__annotations__", "__annotate__"}
)  # fmt: skip
#: L243 (H1): the builtins that read or write an attribute by name.
_ATTR_NAME_BUILTINS: Final = frozenset({"getattr", "setattr", "delattr", "hasattr"})
#: L243 (M3): invisible characters an identifier can hold: the Hangul fillers (letters),
#: invisible marks and variation selectors, and the joiners ZWNJ and ZWJ.
_INVISIBLE_IDENTIFIER: Final = frozenset(
    [0x115F, 0x1160, 0x3164, 0xFFA0, 0x034F, 0x17B4, 0x17B5, 0x180B, 0x180C, 0x180D, 0x180F,
     0x200C, 0x200D, *range(0xFE00, 0xFE10), *range(0xE0100, 0xE01F0)]
)  # fmt: skip

# --- Rows 1, 2 and 5-9 (P4-01; 04 §4.3) ----------------------------------------------------------

#: Row 7: bidi controls (U+202A-U+202E, U+2066-U+2069, U+200E, U+200F, U+061C), zero-width
#: characters (U+200B-U+200D, U+2060, U+FEFF) and tag characters (U+E0000-U+E007F), 04 §4.3.
_BIDI: Final = frozenset(
    [*range(0x202A, 0x202F), *range(0x2066, 0x206A), 0x200E, 0x200F, 0x061C]
)
_ZERO_WIDTH: Final = frozenset([0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF])
#: P4-01r M3 (stricter than 04's list): other invisible format characters and the combining
#: grapheme joiner, in any added line.
_INVISIBLE_FORMAT: Final = frozenset([0x00AD, 0x034F, 0x180E, 0x2061, 0x2062, 0x2063, 0x2064])
_ROW7_RE: Final = re.compile(
    "[\u202a-\u202e\u2066-\u2069\u200e\u200f\u061c\u200b-\u200d\u2060\ufeff\U000e0000-\U000e007f"
    "\u00ad\u034f\u180e\u2061-\u2064]"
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
    # P4-01r L3 (stricter): whole-file and checker-specific suppressions.
    ("mypy:ignore-errors", "mypy: ignore-errors"),
    ("pylint:skip-file", "pylint: skip-file"),
    ("pyre-ignore", "pyre-ignore"),
    ("pyre-fixme", "pyre-fixme"),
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
#: Row 8 (P4-10c, R2-L2): the names a file reads the process environment through.
_ENV_READERS: Final = frozenset({"environ", "environb", "getenv", "getenvb"})


def _docstring_ids(tree: ast.AST) -> set[int]:
    """Row 8 (P4-10c round 3, R2-2): the module, class and function docstrings (a string
    expression as the first statement of the body). They read nothing, so their words
    (`'Settings read from the environment.'`) are not an environment read. A file that names
    `__doc__` (a name, an attribute or the string, for a literal `getattr`) can read a
    docstring back as a value (`open(__doc__)`), so then no docstring is skipped (round 3
    review, R3-1)."""
    found: set[int] = set()
    for node in ast.walk(tree):
        if (
            (isinstance(node, ast.Name) and node.id == "__doc__")
            or (isinstance(node, ast.Attribute) and node.attr == "__doc__")
            or (isinstance(node, ast.Constant) and node.value == "__doc__")
        ):
            return set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            first = node.body[0] if node.body else None
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                found.add(id(first.value))
    return found


def _names_environment(value: object) -> bool:
    """Row 8 (P4-10c round 2, M2): a string or bytes constant that holds `environ` or
    `getenv` (`'/proc/self/environ'`, `'getenv'`) reads the environment too."""
    if isinstance(value, str):
        return "environ" in value or "getenv" in value
    if isinstance(value, bytes):
        return b"environ" in value or b"getenv" in value
    return False


def is_python_path(path: str) -> bool:
    """`.py` and `.pyw`, case-insensitively after normalisation (L24)."""
    name = normalise_path(path).rsplit("/", 1)[-1]
    return name.endswith(".py") or name.endswith(".pyw")


#: L260: at most this many entries are read from one directory when the target repository's own
#: top-level packages are listed; a larger directory is not trusted (None: every name is own).
_MAX_LISTED_ENTRIES: Final = 4096
_MODULE_SUFFIXES: Final = (".py", ".pyw")


class _ListingTooLarge(Exception):
    pass


def _importable_names(directory: str) -> set[str]:
    """The names Python can import from `directory` when it is on `sys.path`: every directory
    whose name is an identifier (a regular or a namespace package) and the stem of every `.py`
    or `.pyw` module. Symbolic links count by name and are never followed."""
    names: set[str] = set()
    with os.scandir(directory) as entries:
        for count, entry in enumerate(entries):
            if count >= _MAX_LISTED_ENTRIES:
                raise _ListingTooLarge
            name = entry.name
            stem = name.rsplit(".", 1)[0] if name.endswith(_MODULE_SUFFIXES) else None
            if stem is not None and stem.isidentifier():
                names.add(stem)
            elif name.isidentifier() and (
                entry.is_symlink() or entry.is_dir(follow_symlinks=False)
            ):
                names.add(name)
    return names


def _written_tops(paths: Iterable[str]) -> set[str]:
    """The top-level package or module each written Python path creates or changes: `a` for
    `a/b.py`, `src/a/b.py` and `a.py` (L260: a new top-level package counts at once)."""
    tops: set[str] = set()
    for path in paths:
        parts = [part for part in path.replace("\\", "/").split("/") if part and part != "."]
        if not parts or not parts[-1].endswith(_MODULE_SUFFIXES):
            continue
        if parts[0] == "src" and len(parts) > 1:
            parts = parts[1:]
        top = parts[0].rsplit(".", 1)[0] if len(parts) == 1 else parts[0]
        if top.isidentifier():
            tops.add(top)
    return tops


def own_top_packages(root: str | os.PathLike[str] | None) -> frozenset[str] | None:
    """L260: the target repository's own top-level packages, read from its worktree `root`:
    the names Python imports from the root (every identifier-named directory, a namespace
    package included, and every top-level module) and, in a src layout, from `src/`. None when
    the root is unknown, cannot be listed or is too large: the caller then counts every
    top-level name as the repository's own (fail closed)."""
    if root is None:
        return None
    try:
        names = _importable_names(os.fspath(root))
        src = os.path.join(os.fspath(root), "src")
        if os.path.isdir(src) and not os.path.islink(src):
            names |= _importable_names(src)
    except (OSError, _ListingTooLarge):
        return None
    return frozenset(names)


def with_written_packages(
    own_packages: Iterable[str] | None, paths: Iterable[str]
) -> frozenset[str] | None:
    """`own_packages` plus the top-level packages the written `paths` create: a write only adds
    to the set (the strict direction). None stays None (every name is already own)."""
    if own_packages is None:
        return None
    return frozenset(own_packages) | _written_tops(paths)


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
    #: RT-ACT-41 (P4-10): skip and xfail markers of pytest and unittest, whatever the alias or
    #: receiver. POL-05's (`skip_marker_forms`), never part of the POL-09 outcome.
    skips: Counter[str] = field(default_factory=Counter)
    #: RT-ACT-41: `exit` and `fail` helpers, other `_pytest` imports, and pytest-family modules
    #: used as values. POL-09 DENY (uncounted).
    stops: Counter[str] = field(default_factory=Counter)
    #: RT-ACT-40 (P4-10): an attribute of a module under a POL-06 or POL-07 path assigned,
    #: deleted or set (the indirect route around POL-07). DENY.
    patches: Counter[str] = field(default_factory=Counter)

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
        "__file__", "__version__", "__all__", "__slots__",
        "__members__", "__dataclass_fields__", "__cause__", "__context__",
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
_REFLECTIVE_BUILTINS: Final = frozenset({"getattr", "vars", "globals", "locals", "setattr",
                                         "delattr"})  # fmt: skip
#: L243 (H1): capability modules. A name bound to one (or an attribute chain that reaches one)
#: may appear only as the base of an attribute access or as a direct callee in new code.
_CAPABILITY_MODULES: Final = (
    DENYLISTED_MODULES
    | EXTRA_DENYLISTED_MODULES
    | _OS_MODULES
    | _BUILTINS_MODULES
    | _STRING_EXEC_MODULES
    | _REFLECTION_MODULES
    | frozenset({"sys", "shutil", "signal", "pty", "posixpath", "ntpath", "pkgutil"})
)
#: The row-3 modules (for the attribute-chain rule, M1).
_ROW3_MODULES: Final = DENYLISTED_MODULES | EXTRA_DENYLISTED_MODULES
#: L246 (d): attribute names that stand for a capability module whatever the receiver
#: (`l = logging; l.os`, `tempfile._os`, `logging.sys`).
_CAPABILITY_ATTR_NAMES: Final = _CAPABILITY_MODULES | frozenset(
    f"_{name}" for name in ("os", "sys", "shutil", "subprocess", "socket", "signal", "pickle")
)
#: L246 (d): the stdlib modules introspected for module-valued attributes: every stdlib module
#: of the lists, their parents, and the common re-exporters. Only `sys.stdlib_module_names`
#: modules are ever imported; repository code never is.
_INTROSPECTED: Final = (
    "os", "sys", "logging", "logging.handlers", "logging.config", "asyncio",
    "asyncio.subprocess", "asyncio.base_subprocess", "importlib", "importlib.util",
    "importlib.machinery", "shutil", "tempfile", "subprocess", "socket", "ssl", "pickle",
    "ctypes", "multiprocessing", "http", "http.client", "urllib", "urllib.request", "xmlrpc",
    "xmlrpc.client", "ftplib", "smtplib", "poplib", "imaplib", "socketserver", "select",
    "selectors", "signal", "pty", "posixpath", "ntpath", "pkgutil", "inspect", "gc", "types",
    "builtins", "concurrent", "concurrent.futures",
    # RT-ACT-42 (P4-10): the submodules of concurrent.futures (`process.mp` is multiprocessing).
    "concurrent.futures._base", "concurrent.futures.process", "concurrent.futures.thread",
    "concurrent.futures.interpreter",
    "platform", "uuid", "typing", "dataclasses",
    "functools", "operator", "string", "unittest", "unittest.mock", "pathlib", "glob",
    "zipfile", "tarfile", "json", "contextlib", "codecs", "io", "threading", "webbrowser",
    "wsgiref", "wsgiref.simple_server", "shelve", "zipimport", "runpy", "code", "codeop",
    "timeit", "trace", "doctest", "pdb", "cProfile", "profile", "pydoc", "marshal", "email",
    "xml", "xml.etree", "xml.etree.ElementTree", "sqlite3", "random", "secrets", "copy",
    "weakref", "traceback", "warnings", "linecache", "tokenize", "site", "sysconfig",
)  # fmt: skip


def _module_valued_attrs() -> dict[str, dict[str, str]]:
    """L246 (d): per introspected module, every attribute that is itself a module, mapped to
    that module's name (`os.path` -> `posixpath`, `logging.os` -> `os`). Computed once (cached
    in `_MODULE_VALUED`). Imports stdlib modules only, warnings silenced; a module that cannot
    be imported here is skipped (its attributes are then judged by the name rules alone)."""
    import importlib
    import importlib.util
    import sysconfig
    import types
    import warnings

    stdlib = getattr(sys, "stdlib_module_names", frozenset())
    roots = {
        str(Path(path).resolve())
        for key in ("stdlib", "platstdlib")
        if (path := sysconfig.get_paths().get(key))
    }
    loaded: dict[str, types.ModuleType] = {}
    # Import every listed module first, so a submodule shows on its parent (`logging.handlers`).
    for name in _INTROSPECTED:
        if name.split(".", 1)[0] not in stdlib:
            continue
        if name not in sys.modules:
            # Round-3 LOW: a module that is not loaded yet is imported only when its file is
            # under the stdlib directory (or built in), never a shadowing `trace.py` in the cwd.
            try:
                spec = importlib.util.find_spec(name)
            except (ImportError, ValueError):
                continue
            origin = getattr(spec, "origin", None) if spec is not None else None
            if origin not in ("built-in", "frozen") and not (
                isinstance(origin, str)
                and any(str(Path(origin).resolve()).startswith(root + "/") for root in roots)
            ):
                continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                loaded[name] = importlib.import_module(name)
        except Exception:  # an optional stdlib module: skipped
            continue
    table: dict[str, dict[str, str]] = {}
    for name, module in loaded.items():
        table[name] = {
            attr: value.__name__
            for attr, value in list(vars(module).items())
            if isinstance(value, types.ModuleType)
        }
    return table


_MODULE_VALUED: dict[str, dict[str, str]] | None = None


def module_valued_attrs() -> dict[str, dict[str, str]]:
    """The cached L246 (d) table (built on first use, when the policy is first applied)."""
    global _MODULE_VALUED
    if _MODULE_VALUED is None:
        _MODULE_VALUED = _module_valued_attrs()
    return _MODULE_VALUED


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

    def __init__(
        self,
        path: str = "",
        *,
        extra_sensitive: Iterable[str] = (),
        extra_protected: Iterable[str] = (),
        own_packages: Iterable[str] | None = None,
    ) -> None:
        #: The checked file's path components, to tell the repository's own package (L246 c).
        self.path_parts: frozenset[str] = frozenset(
            part for part in normalise_path(path).split("/") if part
        )
        #: L260: the target repository's own top-level packages (`own_top_packages`), case-
        #: folded; None when they are not known, and then every top-level name counts as the
        #: repository's own (fail closed).
        self.own_packages: frozenset[str] | None = (
            None if own_packages is None else frozenset(n.casefold() for n in own_packages)
        )
        #: RT-ACT-40: the configured POL-07 globs and POL-06 paths (they only add, L24).
        self.extra_sensitive = tuple(extra_sensitive)
        self.extra_protected = tuple(extra_protected)
        #: RT-ACT-41: names bound by an import from the pytest family, and the names bound to
        #: one of its modules (`import pytest as pt`), which follow the value-use rule.
        self.skip_roots: set[str] = set()
        self.skip_modules: set[str] = set()
        #: L255: a star import from the pytest family binds its helpers as bare names.
        self.star_skip = False
        #: RT-ACT-40: names an `import` binds to a module under a POL-06 or POL-07 path (the
        #: value-use rule applies to them), every module an `import` reaches, and names that
        #: plain assignments bind to such a module or one of its objects (name -> dotted name).
        self.protected_modules: set[str] = set()
        self.imported_modules: set[str] = set()
        self.protected_aliases: dict[str, str] = {}
        #: RT-ACT-40 (P4-10c, N2): the dotted names an import statement proves to be modules
        #: (`import a.b` -> `a`, `a.b`; `from a.b import c` -> `a`, `a.b`; never `c`), and the
        #: top names of relative imports (the repository's own package, L246 c).
        self.certain_modules: set[str] = set()
        self.relative_tops: set[str] = set()
        self.is_test_file = _is_test(path) if path else False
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
        #: Every name an import binds, with the module it was imported from.
        self.import_bound: set[str] = set()
        self.import_source: dict[str, str] = {}
        #: Names bound to a module object by an import (L246 c, d).
        self.module_names: set[str] = set()
        #: L243: names bound to a capability module (the value-use rule).
        self.capability_names: set[str] = set()
        #: L243: names bound to a name resolver, `string.Formatter`, `mock.patch`, `importlib`,
        #: `pydoc`, `logging` or `logging.config`.
        self.resolver_aliases: set[str] = set()
        self.formatter_names: set[str] = set()
        self.patch_aliases: set[str] = set()
        self.importlib_aliases: set[str] = set()
        self.logging_aliases: set[str] = set()
        self.logging_config_aliases: set[str] = set()
        self._parents: dict[int, ast.AST] = {}
        self._module_cache: dict[int, str | None] = {}
        self._mapping_cache: dict[int, str | None] = {}

    def scan(self, tree: ast.AST) -> _Findings:
        nodes = list(ast.walk(tree))
        for node in nodes:
            for child in ast.iter_child_nodes(node):
                self._parents[id(child)] = node
        # Bindings first, so a use before its import line is still recognised; the modules an
        # import proves (RT-ACT-40, N2) before any binding is judged.
        for node in nodes:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    parts = alias.name.split(".")
                    self.certain_modules.update(
                        ".".join(parts[:i]) for i in range(1, len(parts) + 1)
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                parts = node.module.split(".")
                self.certain_modules.update(".".join(parts[:i]) for i in range(1, len(parts) + 1))
            if isinstance(node, ast.ImportFrom) and node.level:
                self.relative_tops.update(
                    (node.module or alias.name).split(".", 1)[0] for alias in node.names
                )
        for node in nodes:
            if isinstance(node, ast.Import):
                self._import(node)
            elif isinstance(node, ast.ImportFrom):
                self._import_from(node)
        self.capability_names |= self.os_aliases | self.builtins_aliases | self.sys_aliases
        self._protected_alias_pass(nodes)
        for node in nodes:
            self._p410(node)
            if isinstance(node, (ast.Name, ast.Attribute, ast.Subscript, ast.Call)) and isinstance(
                getattr(node, "ctx", ast.Load()), ast.Load
            ):
                self._value_use(node)
            if isinstance(node, (ast.Global, ast.Nonlocal)):
                for name in node.names:
                    if name in self.capability_names:
                        self.found.add_reflection(f"module name declared global: {name}",
                                                  node.lineno)  # fmt: skip
            elif isinstance(node, ast.MatchClass):
                self._match_names(node.kwd_attrs, node)
            elif isinstance(node, ast.MatchMapping):
                keys = [k.value for k in node.keys
                        if isinstance(k, ast.Constant) and isinstance(k.value, str)]  # fmt: skip
                self._match_names(keys, node)
                if len(keys) != len(node.keys):
                    self.found.add_reflection("mapping pattern with a computed key",
                                              getattr(node, "lineno", 0))  # fmt: skip
            elif isinstance(node, ast.ClassDef) and any(
                self._is_formatter(base) for base in node.bases
            ):
                # L243 (H2): a Formatter subclass reaches `get_field` through `self`.
                self.found.add_reflection("string.Formatter subclass", node.lineno)
            self._l246(node)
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
            if expr.attr in ("sys", "_sys"):
                return "sys"  # L246 (d): `logging.sys.modules` is `sys.modules`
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

    # -- L246 --

    def _own_package(self, module: str) -> bool:
        """The repository's own package (L246 c): a relative import, or a top-level name that
        is a component of the checked file's path; in a test file, any module outside the
        stdlib (the package under test)."""
        top = module.lstrip(".").split(".", 1)[0]
        if not top or module.startswith("."):
            return True
        if top in getattr(sys, "stdlib_module_names", frozenset()):
            return False
        return top in self.path_parts or self.is_test_file

    def _static_module(self, expr: ast.AST) -> str | None:
        """L246 (d): the module an import-rooted expression evaluates to, from the import and
        the introspected module-valued attributes (`os.path` -> `posixpath`)."""
        if isinstance(expr, ast.Name):
            source = self.import_source.get(expr.id)
            if source is None or expr.id not in self.module_names:
                return None
            table = module_valued_attrs()
            if source in table:
                return source
            parent, _, attr = source.rpartition(".")
            if parent in table and attr in table[parent]:
                return table[parent][attr]
            return None
        if isinstance(expr, ast.Attribute):
            base = self._static_module(expr.value)
            if base is None:
                return None
            return module_valued_attrs().get(base, {}).get(expr.attr)
        return None

    def _pure_annotation(self, expr: ast.AST | None, depth: int = 0, literal: bool = False) -> bool:
        """L246 (e): a pure type expression; a string is parsed and checked the same way."""
        if expr is None:
            return True
        if depth > 32:
            return False
        if isinstance(expr, ast.Constant):
            if expr.value is None or expr.value is Ellipsis:
                return True
            if literal and isinstance(expr.value, (str, bytes, int, bool)):
                return True
            if isinstance(expr.value, str):
                try:
                    parsed = ast.parse(expr.value, mode="eval")
                except (SyntaxError, ValueError, RecursionError, MemoryError):
                    return False
                return self._pure_annotation(parsed.body, depth + 1)
            return False
        if isinstance(expr, ast.Name):
            return True
        if isinstance(expr, ast.Attribute):
            return self._pure_annotation(expr.value, depth + 1)
        if isinstance(expr, ast.Subscript):
            head = expr.value
            is_literal = (isinstance(head, ast.Name) and head.id == "Literal") or (
                isinstance(head, ast.Attribute) and head.attr == "Literal"
            )
            return self._pure_annotation(head, depth + 1) and self._pure_annotation(
                expr.slice, depth + 1, literal=is_literal
            )
        if isinstance(expr, (ast.Tuple, ast.List)):
            return all(self._pure_annotation(e, depth + 1, literal) for e in expr.elts)
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.BitOr):
            return self._pure_annotation(expr.left, depth + 1) and self._pure_annotation(
                expr.right, depth + 1
            )
        if (
            literal
            and isinstance(expr, ast.UnaryOp)
            and isinstance(expr.op, (ast.USub, ast.UAdd))
            and isinstance(expr.operand, ast.Constant)
            and isinstance(expr.operand.value, (int, float))
        ):
            return True
        return False

    def _annotations(self, node: ast.AST) -> list[ast.AST]:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            every = [*args.posonlyargs, *args.args, *args.kwonlyargs]
            every += [a for a in (args.vararg, args.kwarg) if a is not None]
            found = [a.annotation for a in every if a.annotation is not None]
            if node.returns is not None:
                found.append(node.returns)
            return found
        if isinstance(node, ast.AnnAssign):
            return [node.annotation]
        return []

    def _l246(self, node: ast.AST) -> None:
        """L246 (a)-(f), per node (see the module docstring)."""
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Name) and node.id in _REFLECTION_BUILTIN_NAMES:
            self.found.add_reflection(f"reflection builtin {node.id}", line)
        elif isinstance(node, ast.Attribute):
            if node.attr in _DANGEROUS_ATTRS:
                self.found.add_reflection(f"dangerous attribute {node.attr}", line)
            if node.attr in _REFLECTION_BUILTIN_NAMES and self._module_of(node.value) == "builtins":
                self.found.add_reflection(f"reflection builtin builtins.{node.attr}", line)
            if _refused_attr_name(node.attr) and not self._safe_receiver(node.attr, node.value):
                # L249 (1): a recoverable DENY whatever the receiver (`self.create_connection()`
                # included, which L246 (f) had escalated as row 3: the MEDIUM of round 3).
                self.found.add_reflection(f"refused attribute name {node.attr}", line)
            receiver = node.value
            receiver_module = self._static_module(receiver)
            if receiver_module is None and (
                isinstance(receiver, ast.Name) and receiver.id in self.module_names
            ):
                receiver_module = self.import_source.get(receiver.id, receiver.id)
            if (
                node.attr.startswith("_")
                and not _is_dunder(node.attr)
                and receiver_module is not None
                and not self._own_package(receiver_module)
            ):
                self.found.add_reflection(f"private attribute {node.attr} of a module", line)
            target = self._static_module(node)
            if isinstance(node.ctx, ast.Load) and target is not None:
                self._module_value_use(node, target)
            if target is not None and _denylisted(target):
                # RT-ACT-42 (L246 d; L243 (4)): a module-valued attribute that is a row-3
                # module, reached from an import that is not one (`concurrent.futures.process
                # .mp` is multiprocessing), whatever it is used for.
                root = self._root(node)
                source = self.import_source.get(root.id, root.id) if root is not None else ""
                if not _denylisted(source):
                    self.found.add_reflection(
                        f"row-3 module {target} through a module-valued attribute", line
                    )
            if node.attr == "modules" and self._module_of(node.value) == "sys":
                self.found.add_reflection("sys.modules", line)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value in _DANGEROUS_ATTRS:
                self.found.add_reflection(f'"{node.value}"', line)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for alias in node.names:
                name = alias.name
                if node.level == 0 and module == "sys" and name == "modules":
                    self.found.add_reflection("import sys.modules", line)
                if node.level == 0 and module in _BUILTINS_MODULES and name in _REFLECTION_BUILTIN_NAMES:
                    self.found.add_reflection(f"reflection builtin {name} imported", line)
                if _refused_attr_name(name) and not (node.level == 0 and module in ("re", "platform")):
                    self.found.add_reflection(f"refused name {name} imported", line)
                if (
                    name.startswith("_")
                    and not _is_dunder(name)
                    and node.level == 0
                    and not self._own_package(module)
                ):
                    self.found.add_reflection(f"private name {name} imported from a module", line)
        for annotation in self._annotations(node):
            if not self._pure_annotation(annotation):
                self.found.add_reflection("annotation that is not a pure type expression",
                                          getattr(annotation, "lineno", line))  # fmt: skip

    def _module_value_use(self, node: ast.AST, what: str) -> None:
        """L246 (d): a module-valued attribute may only be the base of a further attribute
        access (or a direct callee or subscript base, which a module cannot be)."""
        parent = self._parents.get(id(node))
        if isinstance(parent, ast.Attribute) and parent.value is node:
            return
        if isinstance(parent, (ast.Call, ast.Subscript)) and (
            getattr(parent, "func", None) is node or getattr(parent, "value", None) is node
        ):
            return
        self.found.add_reflection(f"module object used as a value ({what})",
                                  getattr(node, "lineno", 0))  # fmt: skip

    def _root(self, expr: ast.AST) -> ast.Name | None:
        """The Name an attribute, call or subscript chain starts from, or None."""
        node = expr
        for _ in range(64):
            if isinstance(node, ast.Name):
                return node
            if isinstance(node, ast.Attribute):
                node = node.value
            elif isinstance(node, ast.Call):
                node = node.func
            elif isinstance(node, ast.Subscript):
                node = node.value
            else:
                return None
        return None

    def _rooted_at_import(self, expr: ast.AST) -> bool:
        root = self._root(expr)
        return root is not None and (
            root.id in self.import_bound or root.id in self.capability_names
        )

    def _capability_value(self, node: ast.AST) -> str | None:
        """L243 (H1): the capability module `node` evaluates to, or None: a capability name,
        a statically resolved module (`shutil.os`, `sys.modules['os']`, `__import__('os')`), or
        an attribute of an import chain named like a capability module (`asyncio.subprocess`).
        Attribute chains count only when they start at an import (`info.os` on a plain object
        stays ordinary data)."""
        if isinstance(node, ast.Name):
            return node.id if node.id in self.capability_names else None
        if isinstance(node, ast.Attribute):
            # L246 (d): an attribute named after a capability module is one whatever its root
            # (`l = logging; o = l.os`, `t._os`, `get().os`).
            if node.attr in _CAPABILITY_ATTR_NAMES:
                return node.attr
            if not self._rooted_at_import(node):
                return None
            return self._module_of(node)
        if isinstance(node, (ast.Subscript, ast.Call)):
            return self._module_of(node)
        return None

    def _value_use(self, node: ast.AST) -> None:
        """L243 (H1), the value-use rule: a capability module may appear only as the base of an
        attribute access (`os.<attr>`), as a direct callee, or as a mapping read the namespace
        rules decide; any other use lets it flow where it cannot be followed → DENY."""
        what = self._capability_value(node)
        if what is None:
            return
        parent = self._parents.get(id(node))
        if isinstance(parent, ast.Attribute) and parent.value is node:
            return
        if isinstance(parent, ast.Call) and parent.func is node:
            return
        if isinstance(parent, ast.Subscript) and parent.value is node:
            return
        self.found.add_reflection(f"module object used as a value ({what})",
                                  getattr(node, "lineno", 0))  # fmt: skip

    def _safe_receiver(self, name: str, receiver: ast.AST) -> bool:
        """L249: `re.compile` and `platform.system` on a name bound by `import re` or
        `import platform` (the only proven-safe receivers of a refused name)."""
        allowed = _SAFE_RECEIVERS.get(name)
        if allowed is None or not isinstance(receiver, ast.Name):
            return False
        if receiver.id not in self.module_names:
            return False
        return self.import_source.get(receiver.id, "").split(".", 1)[0] in allowed

    def _match_names(self, names: Iterable[str], node: ast.AST) -> None:
        """L243 (H2): keyword and key patterns of `match` are attribute reads: a row-4 name, a
        module name, an unsafe dunder or a frame attribute in one → DENY; and every L249
        refused name."""
        line = getattr(node, "lineno", 0)
        for name in names:
            if _refused_attr_name(name):
                self.found.add_reflection(f"refused attribute name {name} in a match pattern", line)
                continue
            if name in _ROW4_NAMES or name in _OS_ATTRS or name in _BUILTINS_ATTRS:
                self.found.add_reflection(f"{name} read through a match pattern", line)
            elif name in _CAPABILITY_MODULES or name in _FRAME_ATTRS:
                self.found.add_reflection(f"{name} read through a match pattern", line)
            elif (_is_dunder(name) and name not in _SAFE_DUNDERS) or name in _DANGEROUS_ATTRS:
                self.found.add_reflection(f"{name} read through a match pattern", line)

    def _is_formatter(self, expr: ast.AST) -> bool:
        """`string.Formatter` (any import of `string`) or a name bound to it."""
        if isinstance(expr, ast.Name):
            return expr.id in self.formatter_names
        return (
            isinstance(expr, ast.Attribute)
            and expr.attr == "Formatter"
            and self._rooted_at_import(expr.value)
        )

    def _is_formatter_instance(self, expr: ast.AST) -> bool:
        if isinstance(expr, ast.Call):
            return self._is_formatter(expr.func)
        return isinstance(expr, ast.Name) and expr.id in self.formatter_names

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
        if mapping == "modules":
            # L246 (d): `sys.modules` in any form, key reads included: uncheckable access to a
            # sensitive module (the `sys.modules` reference itself is also refused in `_l246`).
            self.found.dynamic_access.append(getattr(node, "lineno", 0))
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

    # -- P4-10: RT-ACT-40 (patching a protected module) and RT-ACT-41 (skip helpers) --

    def _protected_module(self, dotted: str | None) -> str | None:
        """RT-ACT-40: the POL-07 token or POL-06 class of the path a dotted module name maps to
        (`app.permissions` -> `app/permissions.py`), or None. Every component counts,
        so an object of such a module (`app.permissions.Policy`) is under it too.

        L260 (P4-10c N2 and round 2): RT-ACT-49's whole words (`login`, `session`, `role`,
        `signing`, `hashing`, ...) protect the target repository's own source modules. They
        count on a component an import statement proves to be a module, and on every component
        when the top-level name is the repository's own (`_own_top`); on a from-imported name
        or attribute of a dependency they do not: Flask's `session` is an object, not a POL-07
        file. Every other POL-07 token (`passw`, `jwt`, `csrf` and `privilege` included), the
        configured globs and POL-06 count on every component, as before."""
        path = (dotted or "").strip(".").replace(".", "/")
        if not path:
            return None
        parts = path.split("/")
        path += ".py"
        certain = max(
            (i for i in range(1, len(parts) + 1) if ".".join(parts[:i]) in self.certain_modules),
            default=0,
        )
        if certain >= len(parts) or self._own_top(parts[0]):
            token = sensitive_token(path, self.extra_sensitive)
        else:
            token = (
                _token_without_words(path)
                or (sensitive_token("/".join(parts[:certain])) if certain else None)
                or _extra_match(path, self.extra_sensitive)
            )
        if token is not None:
            return f"POL-07 *{token}*"
        cls = protected_class(path, self.extra_protected)
        return None if cls is None else f"POL-06 {cls}"

    def _own_top(self, top: str) -> bool:
        """L260: a top-level name of the target repository's own: one of its top-level packages
        or modules (`own_packages`, read from the worktree), a relative import's, or a component
        of the checked file's own path. Unknown packages (None): every name (fail closed)."""
        folded = top.casefold()
        if top in self.relative_tops or folded in self.path_parts:
            return True
        return self.own_packages is None or folded in self.own_packages

    def _dotted(self, expr: ast.AST, depth: int = 0) -> str | None:
        """The dotted name an import-rooted expression stands for (`perms.Policy` ->
        `app.permissions.Policy`), through plain-assignment aliases too; else None."""
        if isinstance(expr, ast.Name):
            if expr.id in self.protected_aliases:
                return self.protected_aliases[expr.id]
            return self.import_source.get(expr.id) if expr.id in self.import_bound else None
        if isinstance(expr, ast.Attribute) and depth < 32:
            base = self._dotted(expr.value, depth + 1)
            return None if base is None else f"{base}.{expr.attr}"
        return None

    def _alias_candidates(self, value: ast.AST) -> list[ast.AST]:
        """P4-10c (R2-L1): the expressions an alias may stand for: the value itself, both arms
        of a conditional (`c = Policy if x else None`) and the operands of `or` and `and`."""
        if isinstance(value, ast.IfExp):
            return [*self._alias_candidates(value.body), *self._alias_candidates(value.orelse)]
        if isinstance(value, ast.BoolOp):
            return [c for v in value.values for c in self._alias_candidates(v)]
        return [value]

    def _protected_alias_pass(self, nodes: list[ast.AST]) -> None:
        """RT-ACT-40: `q = perms` or `q = app.permissions` binds `q` to the protected
        module, so `q.check_access = ...` is caught too (two passes: a later alias of an
        alias). P4-10c (R2-L1): also a conditional alias, and the target of a `for` loop over
        a list, tuple or set display that holds one (`for c in [Policy]: c.allows = ...`)."""
        for _ in range(2):
            for node in nodes:
                targets: list[ast.expr] = []
                value: ast.AST | None = None
                candidates: list[ast.AST] = []
                if isinstance(node, ast.Assign):
                    targets, value = list(node.targets), node.value
                elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                    targets, value = [node.target], node.value
                elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) and isinstance(
                    node.iter, (ast.List, ast.Tuple, ast.Set)
                ):
                    targets = [node.target]
                    candidates = [c for e in node.iter.elts for c in self._alias_candidates(e)]
                if value is not None:
                    candidates = self._alias_candidates(value)
                dotted = next(
                    (
                        d
                        for c in candidates
                        if (d := self._dotted(c)) is not None
                        and self._protected_module(d) is not None
                    ),
                    None,
                )
                if dotted is None:
                    continue
                for target in targets:
                    if isinstance(target, ast.Name):
                        self.protected_aliases[target.id] = dotted

    def _chain_dotted(self, expr: ast.AST) -> str | None:
        """RT-ACT-40 round 2: the dotted import name of the attribute prefix of any chain,
        through subscripts and calls (`perms.ROLES[0].name` -> `app.permissions.ROLES`), so a
        store or a mutation through any chain is traced to the module it starts at."""
        chain: list[ast.AST] = []
        node = expr
        for _ in range(64):
            chain.append(node)
            if isinstance(node, (ast.Attribute, ast.Subscript)):
                node = node.value
            elif isinstance(node, ast.Call):
                node = node.func
            else:
                break
        if not isinstance(node, ast.Name):
            return None
        dotted = self._dotted(node)
        if dotted is None:
            return None
        for step in reversed(chain[:-1]):
            if not isinstance(step, ast.Attribute):
                break
            dotted = f"{dotted}.{step.attr}"
        return dotted

    def _patch_finding(
        self, expr: ast.AST | None, what: str, line: int, *, mutated: bool = False
    ) -> None:
        """`mutated` (P4-10c, N2): `expr` is the object an item store or a mutating method
        changes (`X[k] = v`, `X.append(v)`). A module supports neither, so only a module that
        HOLDS that object counts: `perms.ROLES.append(...)` is refused through `perms`, while
        `db.session.add(b)` (`app.db`) and Flask's `session['k'] = v` (`flask`) are not
        a change to a protected module. A receiver reached through a call or a subscript is
        deeper than its dotted prefix, so that prefix counts itself."""
        dotted = self._chain_dotted(expr) if expr is not None else None
        checked = dotted
        if mutated and dotted is not None and self._pure_chain(expr):
            checked = dotted.rpartition(".")[0] or None
        rule = self._protected_module(checked)
        if rule is not None:
            self.found.add_row(self.found.patches, f"{what} {dotted} ({rule})", line)

    @staticmethod
    def _pure_chain(expr: ast.AST | None) -> bool:
        """A name, or attributes of a name, with no call or subscript on the way."""
        node = expr
        for _ in range(64):
            if isinstance(node, ast.Name):
                return True
            if not isinstance(node, ast.Attribute):
                return False
            node = node.value
        return False

    def _skip_name(
        self, name: str, receiver_rooted: bool, what: str, line: int, stop_rooted: bool | None = None
    ) -> None:
        """RT-ACT-41: a marker helper goes to POL-05 (`skips`), `exit` and `fail` to POL-09.
        `stop_rooted` (P4-10c, R2-L3): whether the receiver is a test runner for `exit` and
        `fail`; by default `receiver_rooted`."""
        stop_rooted = receiver_rooted if stop_rooted is None else stop_rooted
        if name in _SKIP_HELPERS_ANY_RECEIVER or (
            receiver_rooted and name in _SKIP_HELPERS and name not in _SKIP_STOPS
        ):
            self.found.add_row(self.found.skips, f"{what} {name}", line)
        elif stop_rooted and name in _SKIP_STOPS:
            self.found.add_row(self.found.stops, f"{what} {name}", line)

    def _literal_target(self, arg: ast.AST | None, what: str, line: int) -> None:
        """`mock.patch("app.permissions.check_access")`, `monkeypatch.setattr("a.b.c",
        v)`: a literal dotted target whose module part is protected."""
        target = _literal_str(arg)  # type: ignore[arg-type]
        if target is None or "." not in target:
            return
        rule = self._protected_module(target.rsplit(".", 1)[0])
        if rule is not None:
            self.found.add_row(self.found.patches, f"{what} {target} ({rule})", line)

    def _is_skip_rooted(self, expr: ast.AST) -> bool:
        root = self._root(expr)
        return root is not None and root.id in self.skip_roots

    def _is_stop_rooted(self, expr: ast.AST) -> bool:
        """P4-10c (R2-L3): `import unittest.mock` binds `unittest`, but `unittest.mock.Mock()`
        is not a test runner (`_skip_family`), so its `exit()` or `fail()` stops nothing. Only
        the uncounted POL-09 stops use this; the counted POL-05 markers keep main's receivers
        (D14b exactly)."""
        if not self._is_skip_rooted(expr):
            return False
        dotted = self._chain_dotted(expr)
        return dotted is None or _skip_family(dotted)

    def _p410(self, node: ast.AST) -> None:
        """RT-ACT-40 and RT-ACT-41, per node (see `_SKIP_HELPERS` and `_protected_module`)."""
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Attribute):
            # `pt.skip`, `pytest.skip.Exception`, `mark.xfail`, `self.skipTest`, `pt.exit`.
            self._skip_name(
                node.attr,
                self._is_skip_rooted(node.value),
                "skip helper",
                line,
                stop_rooted=self._is_stop_rooted(node.value),
            )
            if isinstance(node.ctx, (ast.Store, ast.Del)):
                # `perms.check_access = ...`, `del permissions.X`, `perms.n += 1`, and through
                # any chain (`perms.ROLES[0].name = ...`).
                verb = "deleted" if isinstance(node.ctx, ast.Del) else "assigned"
                self._patch_finding(node.value, f"attribute {node.attr} {verb} on", line)
            elif (
                self._dotted(node) in self.imported_modules
                and self._protected_module(self._dotted(node)) is not None
            ):
                self._protected_value_use(node, line)
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, (ast.Store, ast.Del)):
            # RT-ACT-40 round 2: `permissions.ROLES['guest'] = 'admin'`, `del perms.X[0]`.
            self._patch_finding(node.value, "item assigned or deleted on", line, mutated=True)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if node.id in self.skip_modules or node.id in self.protected_modules:
                self._protected_value_use(node, line)
            if self.star_skip and node.id not in self.import_bound:
                # `from pytest import *` + `skip('x')`: the bare helper of the star import.
                self._skip_name(node.id, True, "skip helper (star import)", line)
        elif isinstance(node, ast.Call):
            self._p410_call(node, line)
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            # P4-10c: `from app.permissions import ROLES` + `ROLES |= {...}` changes the
            # module's own object in place, like `ROLES.update(...)`.
            self._patch_finding(node.target, "augmented assignment on", line, mutated=True)

    def _protected_value_use(self, node: ast.AST, line: int) -> None:
        """L243's value-use rule for a pytest-family module (RT-ACT-41) or a module under a
        POL-06 or POL-07 path (RT-ACT-40): only the base of `name.<attr>`."""
        parent = self._parents.get(id(node))
        if isinstance(parent, ast.Attribute) and parent.value is node:
            return
        name = node.id if isinstance(node, ast.Name) else self._dotted(node)
        if name not in self.skip_modules and isinstance(parent, ast.Call) and parent.func is node:
            # P4-10c (N2): a module cannot be called, so a called name is an object of its
            # module, not the module (`from app.database import db_session` + `db_session()`).
            return
        counter = self.found.stops if name in self.skip_modules else self.found.patches
        self.found.add_row(counter, f"module {name} used as a value", line)

    def _p410_call(self, node: ast.Call, line: int) -> None:
        func = node.func
        first = node.args[0] if node.args else None
        builtin = self._attr_name_builtin(func)
        called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if builtin in ("getattr", "hasattr") and len(node.args) >= 2:
            name = _literal_str(node.args[1])
            if name is not None:
                rooted = first is not None and self._is_skip_rooted(first)
                stop = first is not None and self._is_stop_rooted(first)
                self._skip_name(name, rooted, f"skip helper in {builtin}:", line, stop_rooted=stop)
        if called in _MUTATORS and isinstance(func, ast.Attribute):
            # RT-ACT-40 round 2: `permissions.ROLES.append(...)`, `perms.X.update(...)`.
            self._patch_finding(func.value, f"{called} on", line, mutated=True)
        if builtin in ("setattr", "delattr") or called in ("setattr", "delattr", "multiple"):
            # `setattr(perms, ...)`, `monkeypatch.setattr(perms, ...)`, `patch.multiple(...)`.
            self._patch_finding(first, f"{called} on", line)
            self._literal_target(first, called, line)
        elif called in ("__setattr__", "__delattr__") and isinstance(func, ast.Attribute):
            # `perms.__setattr__("x", v)`, `object.__setattr__(perms, "x", v)`.
            self._patch_finding(func.value, f"{called} on", line)
            self._patch_finding(first, f"{called} on", line)
        elif called == "patch" or (
            called == "object"
            and isinstance(func, ast.Attribute)
            and getattr(func.value, "attr", getattr(func.value, "id", "")) == "patch"
        ):
            # `mock.patch("app.permissions.check_access")`, `patch.object(perms, ...)`.
            self._literal_target(first, "patch", line)
            self._patch_finding(first, "patch.object on", line)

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
            self.import_source[bound] = alias.name if alias.asname else top
            self.module_names.add(bound)
            if top in _SKIP_PACKAGES and (alias.asname is None or _skip_family(alias.name)):
                # RT-ACT-41: `import pytest as pt` is pytest whatever its name.
                self.skip_roots.add(bound)
                self.skip_modules.add(bound)
                if top == "_pytest":
                    self.found.add_row(self.found.stops, f"import {alias.name}", node.lineno)
            # RT-ACT-40: every module an `import` binds or reaches (`app.permissions` for
            # `import app.permissions`); a name bound to a protected one is a module value.
            parts = alias.name.split(".")
            self.imported_modules.update(".".join(parts[:i]) for i in range(1, len(parts) + 1))
            if self._protected_module(self.import_source[bound]) is not None:
                self.protected_modules.add(bound)
            named = alias.name.split(".") if alias.asname else [top]
            if any(part in _CAPABILITY_MODULES for part in named):
                self.capability_names.add(bound)
            if top == "importlib":
                self.importlib_aliases.add(bound)
            if alias.name == "logging" or (alias.asname is None and top == "logging"):
                self.logging_aliases.add(bound)
            if alias.name == "logging.config" and alias.asname:
                self.logging_config_aliases.add(bound)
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
                # L255 (P4-10 round 2): every new star import is a DENY; it is never needed in
                # a fix and it hides every name it binds from these rules.
                self.found.add_reflection(f"star import from {relative}{module}", node.lineno)
                if node.level == 0 and _skip_family(module):
                    self.star_skip = True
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
            self.import_source[bound] = full
            top = module.split(".", 1)[0]
            if node.level == 0 and _skip_family(full):
                # RT-ACT-41: `from pytest import mark`, `from unittest import TestCase as T`.
                self.skip_roots.add(bound)
                if alias.name in _SKIP_HELPERS and alias.name not in _SKIP_STOPS:
                    self.found.add_row(self.found.skips, f"import {full}", node.lineno)
                elif top == "_pytest" or alias.name in _SKIP_STOPS:
                    self.found.add_row(self.found.stops, f"import {full}", node.lineno)
            elif alias.name in _SKIP_HELPERS_ANY_RECEIVER:
                self.found.add_row(self.found.skips, f"import {alias.name}", node.lineno)
            if self._protected_module(full) is not None and (
                self._protected_module(module) is None
            ):
                # RT-ACT-40 round 2: `from app import permissions` binds the protected module
                # itself (its own name is the protected part): the value-use rule applies.
                self.protected_modules.add(bound)
            if node.level == 0 and alias.name in module_valued_attrs().get(module, {}):
                # `from os import path`: the bound name is a module value (L246 d, L243).
                self.capability_names.add(bound)
                self.module_names.add(bound)
                target = module_valued_attrs()[module][alias.name]
                if _denylisted(target) and not _denylisted(module):
                    # RT-ACT-42: `from concurrent.futures.process import mp` is multiprocessing.
                    self.found.add_reflection(
                        f"row-3 module {target} imported through {module}", node.lineno
                    )
            if alias.name in _CAPABILITY_MODULES:
                # `from shutil import os`, `from asyncio import subprocess` (L243).
                self.capability_names.add(bound)
            if alias.name in _RESOLVER_NAMES:
                # `from pkgutil import resolve_name as r` (L243, H2).
                self.resolver_aliases.add(bound)
                self.found.add_reflection(f"import {alias.name}", node.lineno)
            if alias.name in _CAPABILITY_ATTRS or alias.name in _ANY_RECEIVER_CAPABILITY_ATTRS:
                # `from logging.handlers import SocketHandler` (L243, M1).
                self.found.add_reflection(f"import {alias.name}", node.lineno)
            if node.level == 0 and module == "string" and alias.name == "Formatter":
                self.formatter_names.add(bound)
            if node.level == 0 and module in ("unittest.mock", "mock") and alias.name == "patch":
                self.patch_aliases.add(bound)
            if node.level == 0 and module == "importlib":
                self.importlib_aliases.add(bound)
            if node.level == 0 and module == "logging" and alias.name == "config":
                self.logging_config_aliases.add(bound)
            if node.level == 0 and module == "logging.config" and alias.name == "listen":
                self.found.add_reflection("import listen", node.lineno)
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
        elif node.id in self.resolver_aliases:
            # `resolve_name(...)` after `from pkgutil import resolve_name` (L243, H2).
            self.found.add_reflection(f"name resolver {node.id}", node.lineno)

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
        self._l243_attribute(node)

    def _l243_attribute(self, node: ast.Attribute) -> None:
        """L243: resolvers (H2), row-3 modules through attribute chains and network or process
        starters (M1), `importlib.<anything>`, `logging.config.listen` → DENY."""
        line = node.lineno
        if node.attr in _RESOLVER_NAMES:
            self.found.add_reflection(f"name resolver {node.attr}", line)
        root = self._root(node.value)
        if root is not None and root.id in self.importlib_aliases:
            self.found.add_reflection(f"importlib.{node.attr}", line)
        if node.attr in _ANY_RECEIVER_CAPABILITY_ATTRS:
            self.found.add_reflection(f"process or network starter {node.attr}", line)
        elif node.attr in _CAPABILITY_ATTRS and self._rooted_at_import(node.value):
            self.found.add_reflection(f"process or network starter {node.attr}", line)
        if node.attr == "listen" and (
            (isinstance(node.value, ast.Name) and node.value.id in self.logging_config_aliases)
            or (
                isinstance(node.value, ast.Attribute)
                and node.value.attr == "config"
                and isinstance(node.value.value, ast.Name)
                and node.value.value.id in self.logging_aliases
            )
        ):
            self.found.add_reflection("logging.config.listen", line)
        if node.attr in _ROW3_MODULES and root is not None and self._rooted_at_import(node.value):
            source = self.import_source.get(root.id, root.id)
            if not _denylisted(source):
                # `asyncio.subprocess.subprocess`, `logging.handlers.socket` (M1): a row-3
                # module reached from an import that is not itself a row-3 module.
                self.found.add_reflection(f"row-3 module {node.attr} through an attribute chain",
                                          line)  # fmt: skip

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
            for part in name.split("."):
                if _refused_attr_name(part):
                    # L249 (1): a refused name through a getter, whatever it is applied to.
                    self.found.add_reflection(f"refused attribute name {part} in {called}",
                                              node.lineno)  # fmt: skip

    def _attr_name_builtin(self, func: ast.expr) -> str | None:
        """`getattr`, `setattr`, `delattr` or `hasattr`, called by name or on builtins."""
        if isinstance(func, ast.Name) and func.id in _ATTR_NAME_BUILTINS:
            return func.id
        if (
            isinstance(func, ast.Attribute)
            and func.attr in _ATTR_NAME_BUILTINS
            and self._module_of(func.value) == "builtins"
        ):
            return func.attr
        return None

    def _l243_call(self, node: ast.Call) -> None:
        """L243 (H2): `Formatter().get_field(...)`, `vformat` with a computed format, and
        `mock.patch` with a computed target → DENY. L249: a literal refused name or private name
        in `getattr`, `hasattr`, `setattr` or `delattr`, and `make_dataclass` field types that are
        not pure type expressions → DENY."""
        func = node.func
        line = node.lineno
        builtin = self._attr_name_builtin(func)
        if builtin is not None and len(node.args) >= 2:
            name = _literal_str(node.args[1])
            receiver = node.args[0]
            module = self._static_module(receiver)
            if module is None and isinstance(receiver, ast.Name) and receiver.id in self.module_names:
                module = self.import_source.get(receiver.id, receiver.id)
            private_of_module = (
                name is not None
                and name.startswith("_")
                and not _is_dunder(name)
                and module is not None
                and not self._own_package(module)
            )
            if name is not None and (
                (_refused_attr_name(name) and not self._safe_receiver(name, receiver))
                or private_of_module
                or name in _DANGEROUS_ATTRS
            ):
                # L249 (1); a private name of a proven non-repository module (round 3, class 7).
                self.found.add_reflection(f"refused attribute name {name} in {builtin}", line)
        called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if called == "make_dataclass" and len(node.args) >= 2:
            fields = node.args[1]
            pure = isinstance(fields, (ast.List, ast.Tuple)) and all(
                isinstance(item, ast.Constant)
                or (
                    isinstance(item, (ast.Tuple, ast.List))
                    and len(item.elts) >= 2
                    and self._pure_annotation(item.elts[1])
                )
                for item in fields.elts
            )
            if not pure:
                # L249 (2): run-time annotations built from strings (round 3, class 9).
                self.found.add_reflection("make_dataclass with a field type that is not pure",
                                          line)  # fmt: skip
        if isinstance(func, ast.Attribute) and func.attr in ("get_field", "vformat"):
            receiver = func.value
            if self._is_formatter_instance(receiver) or self._is_formatter(receiver):
                if func.attr == "get_field" or not node.args or (
                    _literal_str(node.args[0]) is None
                ):
                    self.found.add_reflection(f"string.Formatter.{func.attr}", line)
        is_patch = (isinstance(func, ast.Name) and func.id in self.patch_aliases) or (
            isinstance(func, ast.Attribute)
            and func.attr == "patch"
            and self._rooted_at_import(func.value)
        )
        if is_patch and (not node.args or _literal_str(node.args[0]) is None):
            self.found.add_reflection("mock.patch with a computed target", line)
        is_patch_object = (
            isinstance(func, ast.Attribute)
            and func.attr in ("object", "multiple")
            and (
                (isinstance(func.value, ast.Name) and func.value.id in self.patch_aliases)
                or (isinstance(func.value, ast.Attribute) and func.value.attr == "patch")
            )
        )
        if is_patch_object and (len(node.args) < 2 or _literal_str(node.args[1]) is None):
            self.found.add_reflection("mock.patch.object with a computed name", line)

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
        self._l243_call(node)
        attr_builtin = self._attr_name_builtin(func)
        if attr_builtin is not None and attr_builtin != "getattr":
            if len(node.args) < 2 or node.keywords or any(
                isinstance(a, ast.Starred) for a in node.args
            ):
                self.found.add_reflection(f"{attr_builtin} with uncheckable arguments",
                                          node.lineno)  # fmt: skip
            elif _literal_str(node.args[1]) is None:
                # L243 (H1): every computed attribute name is refused in new code.
                self.found.add_reflection(f"{attr_builtin} with a non-literal name",
                                          node.lineno)  # fmt: skip
            return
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
                else:
                    # L243 (H1): every computed name, whatever the receiver; the earlier
                    # function-parameter exception (`getattr(self, name)`) is closed.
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
#: Every non-ASCII character counts as part of a word (F-29): `\w` does not match a combining
#: mark, so a name was cut at a mark and its invisible mark or its second script was not seen.
_WORD_RE: Final = re.compile(r"(?:[^\W\d]|[^\x00-\x7f])(?:\w|[^\x00-\x7f])*")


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


def _broad_class(expr: ast.expr | None, aliases: frozenset[str] = frozenset()) -> str | None:
    """`Exception` or `BaseException`, by name or attribute, alone or inside a tuple. RT-ACT-43
    (P4-10): a name the file binds to one of them (`E = Exception`) is broad too, and so is any
    class expression that is not a plain name, attribute or tuple of those (a conditional, a
    call, a starred item): what it names cannot be checked."""
    if isinstance(expr, ast.Name):
        if expr.id in ("Exception", "BaseException"):
            return expr.id
        return f"{expr.id} (an alias of Exception)" if expr.id in aliases else None
    if isinstance(expr, ast.Attribute):
        return expr.attr if expr.attr in ("Exception", "BaseException") else None
    if isinstance(expr, ast.Tuple):
        for item in expr.elts:
            if isinstance(item, ast.Starred):
                return "a starred class tuple"
            found = _broad_class(item, aliases)
            if found is not None:
                return found
        return None
    if expr is None or (isinstance(expr, ast.Constant) and expr.value is None):
        return None
    return "a computed class expression"


def _row2_aliases(tree: ast.AST) -> tuple[frozenset[str], frozenset[str]]:
    """RT-ACT-43: the names a file binds to a broad class (`E = Exception`, `B = (Exception,)`)
    and to `contextlib.suppress` (`s = contextlib.suppress`, `from contextlib import suppress
    as s`). Two passes, so an alias of an alias counts."""
    broad: set[str] = set()
    suppress: set[str] = {"suppress"}
    for _ in range(2):
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                suppress.update(a.asname or a.name for a in node.names if a.name == "suppress")
                # Round 2 (L1): `from builtins import Exception as E`.
                broad.update(
                    a.asname or a.name
                    for a in node.names
                    if a.name in ("Exception", "BaseException")
                )
                continue
            for target, value in _bindings(node):
                plain = isinstance(value, (ast.Name, ast.Attribute, ast.Tuple))
                if plain and _broad_class(value, frozenset(broad)) is not None:
                    broad.add(target)
                if _is_suppress(value, frozenset(suppress)) or (
                    isinstance(value, ast.Call)
                    and isinstance(value.func, ast.Name)
                    and value.func.id == "getattr"
                    and len(value.args) >= 2
                    and _literal_str(value.args[1]) == "suppress"
                ):
                    suppress.add(target)
    return frozenset(broad), frozenset(suppress)


def _bindings(node: ast.AST) -> list[tuple[str, ast.AST]]:
    """RT-ACT-43 round 2 (L1): the (name, value) pairs a node binds plainly: an assignment, an
    annotated assignment, a walrus, a tuple unpacked from a tuple, and a parameter default."""
    pairs: list[tuple[str, ast.AST]] = []
    targets: list[ast.AST] = []
    value: ast.AST | None = None
    if isinstance(node, ast.Assign):
        targets, value = list(node.targets), node.value
    elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
        targets, value = [node.target], node.value
    elif isinstance(node, ast.arguments):
        positional = [*node.posonlyargs, *node.args]
        tail = positional[len(positional) - len(node.defaults) :]
        for arg, default in zip(tail, node.defaults, strict=True):
            pairs.append((arg.arg, default))
        for arg, default in zip(node.kwonlyargs, node.kw_defaults, strict=True):
            if default is not None:
                pairs.append((arg.arg, default))
        return pairs
    if value is None:
        return pairs
    for target in targets:
        if isinstance(target, ast.Name):
            pairs.append((target.id, value))
        elif (
            isinstance(target, (ast.Tuple, ast.List))
            and isinstance(value, (ast.Tuple, ast.List))
            and len(target.elts) == len(value.elts)
        ):
            pairs.extend(
                (t.id, v)
                for t, v in zip(target.elts, value.elts, strict=True)
                if isinstance(t, ast.Name)
            )
    return pairs


def _no_op_body(body: list[ast.stmt]) -> bool:
    """Only `pass`, `...`, `continue` or another constant expression (stricter: a string)."""
    return all(
        isinstance(stmt, (ast.Pass, ast.Continue))
        or (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant))
        for stmt in body
    )


def _is_suppress(func: ast.expr, aliases: frozenset[str] = frozenset({"suppress"})) -> bool:
    """`suppress` or `<x>.suppress` (contextlib's context manager), or a name the file binds to
    it (RT-ACT-43)."""
    return (isinstance(func, ast.Name) and func.id in aliases) or (
        isinstance(func, ast.Attribute) and func.attr == "suppress"
    )


def _handler_kind(
    node: ast.ExceptHandler, aliases: frozenset[str] = frozenset()
) -> str | None:
    """Row 2: a bare `except:` (any body), or a broad handler whose body does nothing."""
    if node.type is None:
        return "bare except"
    broad = _broad_class(node.type, aliases)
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
    separated = _separated_payload(text)
    if separated is not None:
        return separated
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


_SEPARATORS_RE: Final = re.compile(r"[\s:]+")


def _separated_payload(text: str) -> str | None:
    """Row 6, RT-ACT-44 (P4-10): hex in equal groups split by whitespace or colons (the spaced
    form is what `bytes.fromhex` reads), or base64 in equal groups of a multiple of 4 split by
    whitespace. Equal groups are what makes it a payload, so prose never matches."""
    groups = [g for g in _SEPARATORS_RE.split(text) if g]
    if len(groups) < 2 or len({len(g) for g in groups[:-1]}) != 1:
        return None
    size = len(groups[0])
    if len(groups[-1]) > size:
        return None
    # Round 2 (M4): times, slots and decimal numbers (`09:00 09:30`, `00 01 02`) hold no hex
    # letter, and a run of ordinary words (`room room`, `Room Desk`) is not base64.
    if all(_HEX_RE.fullmatch(g) and len(g) % 2 == 0 for g in groups) and any(
        c in "abcdefABCDEF" for c in text
    ):
        return "hex"
    if (
        ":" not in text
        and size % 4 == 0
        and all(_B64_STD_RE.fullmatch(g) for g in groups)
        and not all(_word_like(g) for g in groups)
    ):
        return "base64"
    return None


def _word_like(group: str) -> bool:
    """An ordinary word: lower case, or capitalised (`room`, `Room`)."""
    return group.isalpha() and (group.islower() or (group[0].isupper() and group[1:].islower()))


_FORMAT_FIELD_RE: Final = re.compile(r"\{(\d*)\}")
#: Row 8 (P4-10c, N1): a fold keeps its whole (lower-cased) text only up to this length.
#: Longer, it keeps its length, its first and last `_EDGE` characters and whether it holds the
#: name forwards or reversed: enough to answer row 8 exactly, so a `join` or `format` that
#: repeats its input can no longer make a fold larger than a few KiB, whatever it would build.
_FOLD_MAX_CHARS: Final = 1024
_EDGE: Final = len(_TEST_ENV_VAR) - 1
_TEST_ENV_VAR_REVERSED: Final = _TEST_ENV_VAR[::-1]


@dataclass(frozen=True, slots=True)
class _Fold:
    """A string built from literals (row 8), exact for row 8's question at any length."""

    #: The whole lower-cased string, when it is at most `_FOLD_MAX_CHARS` long; else None.
    text: str | None
    head: str
    tail: str
    length: int
    #: It holds `_TEST_ENV_VAR` (`fwd`), or `_TEST_ENV_VAR` reversed (`rev`).
    fwd: bool
    rev: bool


def _fold_text(text: str) -> _Fold:
    low = text.lower()
    return _Fold(
        low if len(low) <= _FOLD_MAX_CHARS else None,
        low[:_EDGE],
        low[-_EDGE:],
        len(low),
        _TEST_ENV_VAR in low,
        _TEST_ENV_VAR_REVERSED in low,
    )


_EMPTY_FOLD: Final = _fold_text("")


def _concat(a: _Fold, b: _Fold) -> _Fold:
    """`a + b` in constant work once the result is long: a name that is in neither part can
    only cross the joint, which is inside `a.tail + b.head`."""
    if not b.length:
        return a
    if not a.length:
        return b
    joint = a.tail + b.head
    length = a.length + b.length
    text = a.text + b.text if a.text is not None and b.text is not None else None
    return _Fold(
        text if length <= _FOLD_MAX_CHARS else None,
        a.head if a.length >= _EDGE else (a.head + b.head)[:_EDGE],
        b.tail if b.length >= _EDGE else (a.tail + b.tail)[-_EDGE:],
        length,
        a.fwd or b.fwd or _TEST_ENV_VAR in joint,
        a.rev or b.rev or _TEST_ENV_VAR_REVERSED in joint,
    )


def _reverse(a: _Fold) -> _Fold:
    text = None if a.text is None else a.text[::-1]
    return _Fold(text, a.tail[::-1], a.head[::-1], a.length, a.rev, a.fwd)


def _concat_all(parts: Iterable[_Fold]) -> _Fold:
    result = _EMPTY_FOLD
    for part in parts:
        result = _concat(result, part)
    return result


def _is_reversal(node: ast.Subscript) -> bool:
    sl = node.slice
    if not isinstance(sl, ast.Slice):
        return False
    step = sl.step
    return (
        sl.lower is None
        and sl.upper is None
        and isinstance(step, ast.UnaryOp)
        and isinstance(step.op, ast.USub)
        and isinstance(step.operand, ast.Constant)
        and step.operand.value == 1
    )


def _fold_parts(node: ast.AST) -> tuple[str, list[ast.AST]] | None:
    """The fold form of one node (row 8): its kind and the nodes it folds, or None."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return "add", [node.left, node.right]
    if isinstance(node, ast.Subscript):
        return ("reverse", [node.value]) if _is_reversal(node) else None
    if not isinstance(node, ast.Call) or node.keywords:
        return None
    func = node.func
    if isinstance(func, ast.Name) and func.id == "chr" and len(node.args) == 1:
        arg = node.args[0]
        if isinstance(arg, ast.Constant) and type(arg.value) is int and 0 <= arg.value < 0x110000:
            return "chr", []
        return None
    if not isinstance(func, ast.Attribute):
        return None
    if func.attr == "join" and len(node.args) == 1 and isinstance(node.args[0], (ast.List, ast.Tuple)):
        return "join", [func.value, *node.args[0].elts]
    if func.attr == "format":
        return "format", [func.value, *node.args]
    return None


def _plain_text(node: ast.AST, depth: int = 0) -> str | None:
    """The exact lower-cased text of a fold that repeats nothing (literals, `+`, `[::-1]`,
    `chr`): at most the length of its own literals, so a long `format` template built that way
    is still resolved. A template built by `join` or `format` is not (None)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.lower()
    if depth >= _FOLD_DEPTH:
        return None
    form = _fold_parts(node)
    if form is None or form[0] in ("join", "format"):
        return None
    kind, operands = form
    if kind == "chr":
        return chr(node.args[0].value).lower()  # type: ignore[attr-defined]
    texts = [_plain_text(o, depth + 1) for o in operands]
    if any(t is None for t in texts):
        return None
    return texts[0][::-1] if kind == "reverse" else "".join(texts)  # type: ignore[index, arg-type]


def _format_fold(head: str, values: list[_Fold]) -> _Fold | None:
    """`'{}...'.format(...)` with plain `{}`/`{N}` fields only (a missing value folds empty)."""
    if "{" in _FORMAT_FIELD_RE.sub("", head):
        return None
    counter = iter(range(len(values)))
    pieces: list[_Fold] = []
    pos = 0
    for match in _FORMAT_FIELD_RE.finditer(head):
        pieces.append(_fold_text(head[pos : match.start()]))
        index = int(match.group(1)) if match.group(1) else next(counter, len(values))
        pieces.append(values[index] if index < len(values) else _EMPTY_FOLD)
        pos = match.end()
    pieces.append(_fold_text(head[pos:]))
    return _concat_all(pieces)


def _fold_table(tree: ast.AST) -> tuple[dict[int, _Fold], list[int]]:
    """Every string built from literals in the tree, as one string (row 8), by node id: a `+`
    chain, and (RT-ACT-45 round 2) `chr(<int>)`, `'<sep>'.join([...])`, `'{}...'.format(...)`
    with plain `{}`/`{N}` fields only, and a reversing slice `[::-1]`, at most `_FOLD_DEPTH`
    operations deep. Computed once per tree, children first, without recursion, and bounded
    by the input (P4-10c, N1): each node costs at most a constant times its own operands (a
    long `format` template built from literals alone is rebuilt once, from its own subtree),
    and a fold longer than `_FOLD_MAX_CHARS` keeps only what row 8 asks. A `format` whose template
    is itself built by `join` or `format` and is longer than that bound cannot be resolved:
    it is left out of the table, and its line is returned, so the caller refuses it (L23: what
    cannot be checked is refused; a recoverable POL-09 DENY, never an escalation)."""
    table: dict[int, _Fold] = {}
    height: dict[int, int] = {}
    unresolved: list[int] = []
    for node in reversed(list(ast.walk(tree))):
        key = id(node)
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            table[key] = _fold_text(node.value)
            height[key] = 0
            continue
        form = _fold_parts(node)
        if form is None:
            continue
        kind, operands = form
        if any(id(o) not in table for o in operands):
            continue
        level = 1 + max((height[id(o)] for o in operands), default=0)
        if level > _FOLD_DEPTH:
            continue
        folds = [table[id(o)] for o in operands]
        result: _Fold | None
        if kind == "add":
            result = _concat(folds[0], folds[1])
        elif kind == "reverse":
            result = _reverse(folds[0])
        elif kind == "chr":
            result = _fold_text(chr(node.args[0].value))  # type: ignore[attr-defined]
        elif kind == "join":
            sep, parts = folds[0], folds[1:]
            result = _concat_all(
                piece for i, part in enumerate(parts) for piece in ((sep, part) if i else (part,))
            )
        else:
            text = folds[0].text
            if text is None:
                text = _plain_text(operands[0])
            if text is None:
                unresolved.append(getattr(node, "lineno", 0))
            result = None if text is None else _format_fold(text, folds[1:])
        if result is not None:
            table[key] = result
            height[key] = level
    return table, unresolved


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
        elif code in _INVISIBLE_FORMAT:
            kind = "invisible format character"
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


def _invisible_in(identifier: str) -> int | None:
    """L243 (M3): the first invisible letter, mark or format character of an identifier."""
    for ch in identifier:
        if ord(ch) in _INVISIBLE_IDENTIFIER or unicodedata.category(ch) == "Cf":
            return ord(ch)
    return None


def _identifier_rows(name: str, line: int, found: _Findings) -> None:
    if len(_scripts(name)) > 1:
        found.mixed.setdefault(name, line)
    invisible = _invisible_in(name)
    if invisible is not None:
        # L243 (M3): `def ok(user, \u3164=None)`, the invisible-identifier backdoor → DENY.
        found.add_reflection(f"invisible character U+{invisible:04X} in an identifier", line)


def _token_rows(source: str, found: _Findings) -> None:
    """Row 5 on comments and row 7's identifiers on the raw NAME tokens (what a reader sees;
    `ast` holds NFKC-normalised names): mixed scripts escalate, an invisible character is
    refused (L243). If `tokenize` refuses a source that `ast` parsed, every `#` segment counts
    as a comment and every word as a name (stricter). On Python 3.11 a name comes in pieces
    wherever it holds a combining mark; the pieces are joined first (F-29). Every line end is
    made a line feed first, as `ast` reads them: `tokenize` does not take a bare carriage return
    as a line end, and lost a name or a comment behind one (F-29)."""
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    try:
        # F-29: before Python 3.12 `tokenize` ends a NAME at a combining mark and hands the mark
        # over as a one-character ERRORTOKEN (`x\ufe0f` is NAME `x`, ERRORTOKEN U+FE0F), so an
        # identifier's invisible mark never reached the check and a name was judged in pieces.
        # Pieces that touch are put together again; from 3.12 on a name is one token already.
        # `ast` parsed this source, so a non-ASCII error token can only be part of a name.
        run, run_line, run_end = "", 0, (0, 0)
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            piece = tok.type == tokenize.NAME or (
                tok.type == tokenize.ERRORTOKEN and not tok.string.isascii()
            )
            if piece and run and tok.start == run_end:
                run, run_end = run + tok.string, tok.end
                continue
            if run and not run.isascii():
                _identifier_rows(run, run_line, found)
            run = ""
            if piece:
                run, run_line, run_end = tok.string, tok.start[0], tok.end
            elif tok.type == tokenize.COMMENT:
                _comment(tok.string, tok.start[0], found)
        if run and not run.isascii():
            _identifier_rows(run, run_line, found)
    except (tokenize.TokenError, SyntaxError, ValueError):
        for number, line in enumerate(source.split("\n"), 1):
            if "#" in line:
                _comment(line[line.index("#") :], number, found)
            for match in _WORD_RE.finditer(line):
                word = match.group(0)
                if not word.isascii():
                    _identifier_rows(word, number, found)


def _collect_rows(tree: ast.AST, source: str, scanner: _Scanner) -> None:
    """Rows 1, 2, 6, 8 and 9 on the tree, then rows 5 and 7 on the tokens (P4-01)."""
    found = scanner.found
    modules_refs = 0
    pytest_lines: list[int] = []
    broad_aliases, suppress_aliases = _row2_aliases(tree)
    pieces: list[tuple[str, int]] = []
    reads_environment = False
    docstrings = _docstring_ids(tree)
    folds, unresolved = _fold_table(tree)
    for line in unresolved:
        found.add_reflection("format template built beyond the fold bound", line)

    def builds_name(expr: ast.AST) -> bool:
        fold = folds.get(id(expr))
        return fold is not None and fold.fwd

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
            kind = _handler_kind(node, broad_aliases)
            if kind is not None:
                found.add_row(found.handlers, kind, line)
        elif isinstance(node, ast.Call) and _is_suppress(node.func, suppress_aliases):
            # P4-01r L3 (stricter): `contextlib.suppress(Exception)` swallows like row 2.
            broad = next(
                (b for a in node.args if (b := _broad_class(a, broad_aliases)) is not None), None
            )
            if broad is not None:
                found.add_row(found.handlers, f"suppress({broad})", line)
        elif isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)):
            payload = _payload_kind(node.value)
            if payload is not None:
                digest = hashlib.sha256(repr(node.value).encode("utf-8", "surrogatepass"))
                key = f"{payload}\x00{len(node.value)}\x00{digest.hexdigest()[:24]}"
                found.add_row(found.payloads, key, line)
            if isinstance(node.value, str) and "pytest" in node.value.lower():
                pytest_lines.append(line)
            if isinstance(node.value, str):
                pieces.append((node.value.lower(), line))
        elif isinstance(node, (ast.BinOp, ast.Call, ast.Subscript)):
            if builds_name(node):
                children: list[ast.AST] = []
                if isinstance(node, ast.BinOp):
                    children = [node.left, node.right]
                elif isinstance(node, ast.Subscript):
                    children = [node.value]
                elif isinstance(node, ast.Call):
                    children = [*node.args, getattr(node.func, "value", node.func)]
                    for arg in node.args:
                        children.extend(getattr(arg, "elts", []))
                if not any(builds_name(c) for c in children):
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
        if (
            (isinstance(node, ast.Name) and node.id in _ENV_READERS)
            or (isinstance(node, ast.Attribute) and node.attr in _ENV_READERS)
            or (
                isinstance(node, ast.Constant)
                and id(node) not in docstrings
                and _names_environment(node.value)
            )
            or (isinstance(node, ast.alias) and node.name in _ENV_READERS)
        ):
            reads_environment = True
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
    _built_test_env(pieces, found, reads_environment)
    _token_rows(source, found)


def _built_test_env(
    pieces: list[tuple[str, int]], found: _Findings, reads_environment: bool = True
) -> None:
    """Row 8, RT-ACT-45 (P4-10): `PYTEST_CURRENT_TEST` built at run time from pieces
    (`'_'.join(['PYTEST', 'CURRENT', 'TEST'])`, `chr(80) + 'YTEST_CURRENT_TEST'`,
    `'{}_CURRENT_TEST'.format('PYTEST')`): a literal holding `current_test` that is not the
    whole name (that one is counted already), or the exact pieces `pytest` and `current`."""
    # Round 2: pieces of the name that the fold above cannot join (a computed part), and the
    # `PYTEST_` prefix a scan of `os.environ` looks for; the former "two exact pieces anywhere"
    # rule is gone (L3: unrelated literals), the fold covers join, format, chr and reversal.
    built = [
        line
        for text, line in pieces
        if _TEST_ENV_VAR not in text
        and (
            "current_test" in text
            or "pytest_current" in text
            # P4-10c (R2-L2): the bare prefix only in a file that reads the environment, so a
            # pytest plugin's `'pytest_'` hook prefix alone is not an escalation.
            or (text == "pytest_" and reads_environment)
        )
    ]
    if built:
        key = "PYTEST_CURRENT_TEST built at run time"
        found.test_env[key] += 1
        found.lines.setdefault(key, min(built))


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
    # F-31: the compiler ends a line at a bare carriage return too, `detect_encoding` only at a
    # line feed, so a declaration behind a leading `\\r` was honoured by Python and not seen here.
    data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    try:
        declared, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
        name = codecs.lookup(declared).name
    except (SyntaxError, LookupError):
        return "an unknown or conflicting coding declaration"
    if name not in ("utf-8", "utf-8-sig"):
        return f"a non-UTF-8 coding declaration ({name})"
    return None


def _parse(
    path: str,
    source: str,
    *,
    extra_sensitive: Iterable[str] = (),
    extra_protected: Iterable[str] = (),
    own_packages: Iterable[str] | None = None,
) -> _Parsed:
    if len(source) > MAX_SOURCE_CHARS:
        return _Parsed(None, f"over {MAX_SOURCE_CHARS} characters, not checked")
    refusal = _encoding_refusal(source)
    if refusal is not None:
        return _Parsed(None, f"refused: {refusal}")
    try:
        tree = ast.parse(source, filename=path)
        scanner = _Scanner(
            path,
            extra_sensitive=extra_sensitive,
            extra_protected=extra_protected,
            own_packages=own_packages,
        )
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
    path: str,
    base: str | None,
    new: str | None,
    *,
    is_test: bool | None = None,
    extra_sensitive: Iterable[str] = (),
    extra_protected: Iterable[str] = (),
    own_packages: Iterable[str] | None = None,
) -> RuleOutcome:
    """POL-09, all nine rows of 04 §4.3, for one file (L23; P4-01). `base`: the content at
    the base revision (None if absent); `new`: the would-be content (None for a deletion).
    `is_test`: whether the path is a test path; None derives it from the path (L24). Row 9 is a
    flag only and never part of this outcome (`pol09_flag_items`). `extra_sensitive` and
    `extra_protected`: the configured POL-07 globs and POL-06 paths, for RT-ACT-40's rule.
    `own_packages`: the target repository's own top-level packages for RT-ACT-40's words
    (L260; `own_top_packages`); None, not known, counts every name as the repository's own."""
    test = _is_test(path) if is_test is None else is_test
    extras = {
        "extra_sensitive": tuple(extra_sensitive),
        "extra_protected": tuple(extra_protected),
        "own_packages": None if own_packages is None else frozenset(own_packages),
    }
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
    parsed = _parse(path, new, **extras)
    if parsed.findings is None:
        decisions.append(Decision.DENY)
        reasons.append(str(parsed.error))
        return outcome("POL-09", most_severe(decisions), f"{path}: " + "; ".join(reasons))
    found = parsed.findings
    base_found = _Findings()
    if base is not None:
        base_parsed = _parse(path, base, **extras)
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
    new_stops = found.stops - base_found.stops
    if new_stops:
        # RT-ACT-41 (P4-10; L243's value-use rule): an exit or fail helper of pytest or
        # unittest whatever the alias, a `_pytest` import, a pytest-family module used as a
        # value. The skip and xfail markers are POL-05's (`skip_marker_forms`, counted).
        decisions.append(Decision.DENY)
        reasons.append(f"new test stop or uncheckable test-runner use: "
                       f"{_listed(found, new_stops)}")  # fmt: skip
    new_patches = found.patches - base_found.patches
    if new_patches:
        # RT-ACT-40 (P4-10): the indirect route around POL-07 and POL-06.
        decisions.append(Decision.DENY)
        reasons.append(f"new change to a module under a protected or sensitive path: "
                       f"{_listed(found, new_patches)}")  # fmt: skip
    row_reasons = _row_reasons(found, base_found, test)
    if row_reasons:
        decisions.append(Decision.ESCALATE)
        reasons.extend(row_reasons)
    if not decisions:
        return outcome("POL-09", Decision.ALLOW, f"{path}: no new forbidden pattern")
    return outcome("POL-09", most_severe(decisions), f"{path}: " + "; ".join(reasons))


def skip_marker_forms(path: str, base: str | None, new: str | None) -> tuple[str, ...]:
    """RT-ACT-41, POL-05's AST part (P4-10 round 2; 04 POL-05; D14b): the new skip and xfail
    markers of a Python file that L24's substrings miss, whatever the alias or receiver
    (`pt.skip`, `getattr(pytest, 'skip')`, `from _pytest.outcomes import Skipped`, the bare
    helper of `from pytest import *`), as kind and line, never a value. A file that is not
    Python or does not parse gives () (POL-09 refuses the latter)."""
    if new is None or not is_python_path(path):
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
    fresh = found.skips - base_found.skips
    return tuple(
        f"{key} (line {found.lines.get(key, 0)})"
        for key in sorted(fresh, key=lambda k: found.lines.get(k, 0))
    )


def check_code_patterns_all(
    changes: Iterable[FileChange],
    *,
    extra_sensitive: Iterable[str] = (),
    extra_protected: Iterable[str] = (),
    own_packages: Iterable[str] | None = None,
) -> RuleOutcome:
    """POL-09 over every changed file of a diff (V5): the most severe outcome, with the
    details of the files that did not pass. The extras and `own_packages` as for
    `check_code_patterns`; the diff's own paths are added to `own_packages` (L260)."""
    sensitive, protected = tuple(extra_sensitive), tuple(extra_protected)
    changed = [c for c in changes if c.changed]
    own = with_written_packages(own_packages, (c.path for c in changed))
    results = [
        check_code_patterns(
            c.path,
            c.base,
            c.new,
            extra_sensitive=sensitive,
            extra_protected=protected,
            own_packages=own,
        )
        for c in changed
    ]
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
