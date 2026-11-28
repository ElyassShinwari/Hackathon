# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Pure checks behind the transition guards and the verification steps (03 §4; 09 §5, §6;
02 §6; REG J-03, Q7; 13 §2 L56, L59, L66).

Nothing here does I/O: the orchestrator fetches every input through the gate and passes it in.
Every check fails closed: what cannot be checked is rejected, with a code-written reason.
"""

from __future__ import annotations

import ast
import builtins
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from sentinel.domain.evidence import Evidence, EvidenceKind, EvidenceStatus
from sentinel.domain.policy import Decision
from sentinel.domain.sandbox import SandboxRunResult
from sentinel.policy import rules
from sentinel.policy.write_rules import protected_class, sensitive_token

__all__ = [
    "DOCKER_CLI_EXIT_CODES",
    "EXCLUDED_EXCEPTIONS",
    "REGRESSION_TEST_SHAPE",
    "SAFE_TEST_BUILTINS",
    "TEST_STDLIB_NAMES",
    "failure_block",
    "ImportedSymbols",
    "ProposalRefused",
    "V1Verdict",
    "accepted_exception_types",
    "check_test_file_claim",
    "escalate_check",
    "imported_symbols",
    "lint_names_file",
    "module_candidates",
    "proposal_evidence",
    "pytest_pass_problem",
    "regression_test_problem",
    "run_text",
    "sandbox_fault",
    "symbol_defined",
    "verdict_v1",
]

#: 03 §4 guard check (5): failures that never count as a reproduction.
EXCLUDED_EXCEPTIONS: Final = frozenset(
    {"SyntaxError", "ImportError", "ModuleNotFoundError", "NameError"}
)
#: pytest's long-traceback location line: `path:line: ExceptionName` (the innermost frame).
_LOCATION: Final = re.compile(
    r"^(?P<path>[^\s:][^:\n]*\.py):(?P<line>[0-9]+): (?P<exc>[A-Za-z_][A-Za-z0-9_.]*)[ \t]*$",
    re.MULTILINE,
)
_COLLECTION_MARKERS: Final = (
    "ERROR collecting",
    "error during collection",
    "errors during collection",
    "Interrupted:",
    "no tests ran",
)
_MODULE_ATTRIBUTE: Final = re.compile(r"module '[A-Za-z0-9_.]+' has no attribute")
_TEST_NAME: Final = re.compile(r"test_sentinel_[A-Za-z0-9_]+\.py")


def run_text(result: SandboxRunResult) -> str:
    """The captured output of a sandbox run as one text: head, tail, then stderr (redacted by
    the gate's after-step, L20)."""
    parts = [result.stdout.head]
    if result.stdout.tail:
        parts.append(result.stdout.tail)
    if result.stderr.head:
        parts.append(result.stderr.head)
    if result.stderr.tail:
        parts.append(result.stderr.tail)
    return "\n".join(parts)


#: Exit codes of the Docker CLI itself: daemon error, command not executable, command not found
#: (sandbox review N2). They are never a pytest or ruff result.
DOCKER_CLI_EXIT_CODES: Final = frozenset({125, 126, 127})


def sandbox_fault(result: SandboxRunResult) -> str | None:
    """Why a code-started sandbox run is a sandbox error rather than a test or lint result, or
    None (sandbox review N2; 14 L119). The caller ends the run ERROR with POL-23 (ST-14): no V1
    "reproduced" and no V2, V3 or V4 pass or fail is read from such a run. A timeout is a result
    (the check failed); a cancellation is the kill path's."""
    if result.exit_code in DOCKER_CLI_EXIT_CODES:
        return (f"the Docker CLI exited {result.exit_code}: a sandbox error, not a test or "
                "lint result")
    if not result.reaped:
        return "the container was not confirmed reaped (L119)"
    if result.cancelled or result.timed_out:
        return None
    if result.exit_code is None:
        return "the run ended without an exit code"
    if result.killed:
        return "the container was killed outside a timeout or a cancellation"
    return None


#: A character that continues a path: a whole path token has none of these on either side.
_PATH_CHAR: Final = r"[A-Za-z0-9_.\-]"


def lint_names_file(result: SandboxRunResult, path: str) -> bool:
    """Whether a failed lint run reports a finding in `path` (P3-FIX-V4): the regression test the
    V1 guard is about to freeze, the one file of the V1 evidence tree the reproducer can change.

    True only when the configured linter failed (an exit code other than 0, no timeout) and its
    captured output (redacted by the gate) names `path` as a whole path token: relative, as ruff
    prints it from the mount point (`tests/test_sentinel_x.py:9:101`), or absolute below it.
    Every ruff output format names each finding's file. A failure that names only other files
    is a finding in the base tree, which the fixer may still change: V4 decides on it as before,
    because V4 still lints the whole final tree. The output is data: only the code-known path is
    searched for in it."""
    if result.exit_code in (0, None) or result.timed_out:
        return False
    token = re.compile(rf"(?<!{_PATH_CHAR}){re.escape(path)}(?!{_PATH_CHAR})")
    return token.search(run_text(result)) is not None


def accepted_exception_types(reported: Iterable[str]) -> frozenset[str]:
    """`AssertionError` plus the types the report names in its claim segments (03 §4). Phase 2
    triage is code only, so `reported` is empty and only AssertionError counts (13 §2 L51)."""
    return frozenset({"AssertionError", *reported})


@dataclass(frozen=True)
class V1Verdict:
    """Code's own judgement of the V1 re-run (03 §4 guard check (5))."""

    reproduced: bool
    reason: str
    observed_exception: str | None = None


#: pytest's own report structure (review R1-01). Section headers `===== NAME =====`, failure
#: block headers `_____ name _____`, captured-output headers `----- Captured stdout call -----`.
_SECTION: Final = re.compile(r"^=+ (?P<name>.+?) =+$")
_BLOCK: Final = re.compile(r"^_+ (?P<name>.+?) _+$")
_CAPTURED: Final = re.compile(r"^-+ Captured .+ -+$")
_E_LINE: Final = re.compile(r"^E {1,}(?P<text>.*)$")
_FINAL: Final = re.compile(r"1 failed(?:, [0-9]+ warnings?)? in [0-9.]+s(?: \([^)]*\))?")


@dataclass(frozen=True)
class _FailureBlock:
    locations: tuple[tuple[str, int, str], ...]
    e_text: str


def failure_block(text: str, test_id: str) -> _FailureBlock | str:
    """The one failure block pytest wrote for `test_id`, read from pytest's own report structure
    (review R1-01), or the reason it cannot be read. Only pytest's traceback of the block counts:
    any captured-output section (stdout, stderr, log) means the test wrote output, and a test that
    writes output is refused, because printed text could imitate pytest's lines. The block is the
    only one in the FAILURES section, and the final summary is exactly one failed test."""
    if "::" not in test_id:
        return "V1 needs the node ID of one test function"
    want = test_id.split("::", 1)[1].replace("::", ".")
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if _SECTION.match(line)
              and _SECTION.match(line).group("name") == "FAILURES"]  # type: ignore[union-attr]
    if len(starts) != 1:
        return "pytest's report has no single FAILURES section"
    end = next((i for i in range(starts[0] + 1, len(lines)) if _SECTION.match(lines[i])),
               len(lines))
    section = lines[starts[0] + 1 : end]
    if any(_CAPTURED.match(line) for line in section):
        return "the test wrote output (pytest shows a Captured section); a regression test " \
               "must not print, log or write to stdout or stderr"
    headers = [i for i, line in enumerate(section) if _BLOCK.match(line)]
    if len(headers) != 1 or any(line.strip() for line in section[: headers[0]]):
        return "pytest's FAILURES section does not hold exactly one failure block"
    name = _BLOCK.match(section[headers[0]]).group("name")  # type: ignore[union-attr]
    if name != want:
        return "the failure block is not the declared test's"
    if not any(_FINAL.search(line) for line in lines[end:] if _SECTION.match(line)):
        return "pytest's final summary is not exactly one failed test"
    block = section[headers[0] + 1 :]
    locations = tuple(
        (m.group("path").strip(), int(m.group("line")), m.group("exc").rsplit(".", 1)[-1])
        for m in (_LOCATION.match(line) for line in block)
        if m is not None
    )
    e_text = "\n".join(m.group("text") for m in (_E_LINE.match(line) for line in block) if m)
    return _FailureBlock(locations, e_text)


def _assert_at(source: str, line: int) -> bool:
    """Whether `line` of the test is inside an `assert` statement (review R1-01): Phase 2's
    reproduction is a failing assert in the test itself (09 §5 prompt; L51)."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False
    return any(
        isinstance(node, ast.Assert) and node.lineno <= line <= (node.end_lineno or node.lineno)
        for node in ast.walk(tree)
    )


def verdict_v1(
    result: SandboxRunResult,
    *,
    test_file: str,
    exception_type: str,
    message_substring: str | None,
    reported_exception_types: Iterable[str] = (),
    test_id: str | None = None,
    test_source: str | None = None,
) -> V1Verdict:
    """J-03 check (5): the run fails; the observed exception equals the declared one, which is
    accepted; it is not an excluded class (a TypeError or AttributeError counts as "on call"
    when its innermost frame is in the test file); the message substring occurs; no timeout.

    Everything is read from pytest's own failure block for `test_id` (review R1-01): never from
    captured output, which the test controls. An AssertionError whose innermost frame is in the
    test file must come from an `assert` statement of `test_source` (so a test-defined class
    named AssertionError cannot pass). `test_id` and `test_source` are required for a verdict
    that can reproduce; without them the verdict is always a rejection (fail closed)."""
    if result.timed_out:
        return V1Verdict(False, "the re-run timed out")
    if result.cancelled or result.killed or not result.reaped:
        return V1Verdict(False, "the re-run did not complete (cancelled, killed or unreaped)")
    if result.exit_code != 1:
        what = {
            0: "the test passed at the base revision",
            2: "pytest was interrupted (collection or import error)",
            3: "pytest hit an internal error",
            4: "pytest reported a usage error",
            5: "no test was collected",
        }.get(result.exit_code, f"pytest exited with {result.exit_code}")
        return V1Verdict(False, f"{what}; a reproduction needs exactly a failing test (exit 1)")
    text = run_text(result)
    if any(marker in text for marker in _COLLECTION_MARKERS):
        return V1Verdict(False, "the output reports a collection error")
    if test_id is None or test_source is None:
        return V1Verdict(False, "the test's node ID and source are needed for a verdict")
    if result.stdout.truncated or result.stderr.truncated:
        return V1Verdict(False, "the captured report was truncated; it cannot be read whole")
    block = failure_block(text, test_id)
    if isinstance(block, str):
        return V1Verdict(False, block)
    if not block.locations:
        return V1Verdict(False, "no exception location in pytest's failure block")
    if any(exc in EXCLUDED_EXCEPTIONS for _path, _line, exc in block.locations):
        return V1Verdict(False, "the failure is an excluded error class (03 §4)")
    path, line, observed = block.locations[-1]
    innermost = rules.normalise_path(path)
    in_test = innermost is not None and innermost == rules.normalise_path(test_file)
    if observed == "TypeError" and in_test:
        return V1Verdict(False, "a TypeError on call (innermost frame in the test file)", observed)
    if observed == "AttributeError" and (in_test or _MODULE_ATTRIBUTE.search(block.e_text)):
        return V1Verdict(False, "an AttributeError on the target module", observed)
    if observed != exception_type:
        return V1Verdict(
            False, f"observed {observed}, declared {exception_type}", observed
        )
    if observed not in accepted_exception_types(reported_exception_types):
        return V1Verdict(
            False, f"{observed} is neither AssertionError nor named by the report", observed
        )
    if observed == "AssertionError" and in_test and not _assert_at(test_source, line):
        return V1Verdict(
            False, "the AssertionError is not raised by an assert statement of the test", observed
        )
    if message_substring and message_substring not in block.e_text:
        return V1Verdict(False, "the declared message substring does not occur", observed)
    return V1Verdict(True, "the test fails at the base revision as declared", observed)


# --- The regression test's allowlist (review R1-01, R1-12; 03 §4 guard check (2)) ---------------
# Code itself runs the model-written test for V1, V2 and V3. A test that could reach the runner
# (pytest.exit, the session, the terminal reporter), the process (sys, os, signals) or an output
# channel could forge those results, so the test's syntax tree may hold only the forms below.
# Everything else is refused before code runs the test, with a code-written reason: a guard
# rejection the model can recover from, never a counted DENY (L28). P3-08 may widen the lists.

#: From pytest, each name only in its one form: `pytest.raises` as a context manager,
#: `pytest.approx` as a call inside an expression, `pytest.mark.parametrize` as a decorator.
_PYTEST_FROM_NAMES: Final = frozenset({"raises", "approx", "mark"})
#: The standard-library modules a test may import, each with the names it may use, through
#: `from M import n` or as `M.n` after `import M`: pure values and helpers, with no I/O, no
#: process access and no dynamic attribute access (`operator` and `string` are left out).
TEST_STDLIB_NAMES: Final[Mapping[str, frozenset[str]]] = MappingProxyType({
    "datetime": frozenset({"date", "datetime", "time", "timedelta", "timezone", "tzinfo",
                           "MINYEAR", "MAXYEAR", "UTC"}),
    "decimal": frozenset({"Decimal", "InvalidOperation", "DivisionByZero", "ROUND_HALF_UP",
                          "ROUND_HALF_EVEN", "ROUND_HALF_DOWN", "ROUND_UP", "ROUND_DOWN",
                          "ROUND_CEILING", "ROUND_FLOOR", "ROUND_05UP"}),
    "fractions": frozenset({"Fraction"}),
    "math": frozenset({"isclose", "isnan", "isinf", "isfinite", "inf", "nan", "pi", "e", "tau",
                       "floor", "ceil", "trunc", "sqrt", "fsum", "prod", "fabs", "gcd", "lcm",
                       "log", "log2", "log10", "exp", "hypot", "comb", "perm", "factorial",
                       "copysign", "fmod", "modf", "dist"}),
    "enum": frozenset({"Enum", "IntEnum", "StrEnum", "Flag", "IntFlag"}),
    "collections": frozenset({"Counter", "OrderedDict", "defaultdict", "deque", "namedtuple",
                              "ChainMap"}),
    "itertools": frozenset({"accumulate", "batched", "chain", "combinations",
                            "combinations_with_replacement", "compress", "count", "cycle",
                            "dropwhile", "filterfalse", "groupby", "islice", "pairwise",
                            "permutations", "product", "repeat", "starmap", "takewhile", "tee",
                            "zip_longest"}),
    "functools": frozenset({"partial", "reduce", "cmp_to_key"}),
    "re": frozenset({"compile", "match", "search", "fullmatch", "findall", "finditer", "sub",
                     "subn", "split", "escape", "IGNORECASE", "MULTILINE", "DOTALL", "VERBOSE",
                     "ASCII", "Pattern", "Match"}),
    "copy": frozenset({"copy", "deepcopy"}),
    "json": frozenset({"loads", "dumps", "JSONDecodeError"}),
    "dataclasses": frozenset({"replace", "asdict", "astuple", "fields", "is_dataclass",
                              "FrozenInstanceError"}),
    "zoneinfo": frozenset({"ZoneInfo", "ZoneInfoNotFoundError"}),
    "textwrap": frozenset({"dedent"}),
    "types": frozenset({"SimpleNamespace", "MappingProxyType"}),
    "typing": frozenset({"Any", "Optional", "Union", "Callable", "Iterable", "Iterator",
                         "Sequence", "Mapping"}),
})
#: Builtins a test may name; every exception class below Exception counts too. BaseException,
#: SystemExit, KeyboardInterrupt and GeneratorExit are left out, so `raise SystemExit` is refused.
SAFE_TEST_BUILTINS: Final = frozenset(
    {"abs", "all", "any", "ascii", "bin", "bool", "bytearray", "bytes", "callable", "chr",
     "complex", "dict", "divmod", "enumerate", "filter", "float", "format", "frozenset", "hash",
     "hex", "id", "int", "isinstance", "issubclass", "iter", "len", "list", "map", "max", "min",
     "next", "object", "oct", "ord", "pow", "range", "repr", "reversed", "round", "set",
     "slice", "sorted", "str", "sum", "tuple", "type", "zip", "Ellipsis", "NotImplemented"}
) | frozenset(
    name
    for name in dir(builtins)
    if isinstance(getattr(builtins, name), type) and issubclass(getattr(builtins, name), Exception)
)
#: Every other builtin is refused as a name in any role (use, assignment, parameter), so that no
#: binding elsewhere in the file can let `exit`, `open` or `getattr` through. `site` adds the
#: last names to builtins; they are listed in case the checking process runs without it.
_FORBIDDEN_BUILTINS: Final = (
    frozenset(dir(builtins))
    | {"exit", "quit", "help", "copyright", "credits", "license", "print", "open", "input",
       "breakpoint", "eval", "exec", "compile", "getattr", "setattr", "delattr", "hasattr",
       "globals", "locals", "vars", "dir", "memoryview", "super", "property", "classmethod",
       "staticmethod", "aiter", "anext", "BaseException", "SystemExit", "KeyboardInterrupt",
       "GeneratorExit", "BaseExceptionGroup"}
) - SAFE_TEST_BUILTINS
#: Attribute names refused on any object: modules and functions that reach the process, the
#: runner or an output channel, should an object of the package under test expose one.
_FORBIDDEN_ATTRIBUTES: Final = frozenset(
    {"sys", "os", "posix", "io", "builtins", "pytest", "pluggy", "importlib", "subprocess",
     "ctypes", "threading", "multiprocessing", "atexit", "faulthandler", "signal", "pathlib",
     "shutil", "inspect", "gc", "pty", "socket", "runpy", "pdb", "logging", "tempfile", "fcntl",
     "mmap", "marshal", "pickle", "sysconfig", "unittest", "doctest", "tracemalloc", "asyncio",
     "termios", "zipimport", "pkgutil", "webbrowser",
     "exit", "system", "popen", "fork", "forkpty", "execl", "execle", "execlp", "execlpe",
     "execv", "execve", "execvp", "execvpe", "spawnl", "spawnle", "spawnlp", "spawnlpe",
     "spawnv", "spawnve", "spawnvp", "spawnvpe", "posix_spawn", "posix_spawnp", "settrace",
     "setprofile", "excepthook", "displayhook", "breakpointhook", "unraisablehook",
     "addaudithook", "pluginmanager"}
)
#: Attributes of frames, tracebacks, code objects, generators and coroutines (`gi_frame`,
#: `f_globals`, `tb_frame`, ...): each leads to a frame's globals and so to every module.
_FRAME_ATTRIBUTE: Final = re.compile(r"(?:tb|f|gi|cr|ag|co)_")
#: What `with pytest.raises(...) as name` binds may be used only through these attributes.
_EXCINFO_ATTRIBUTES: Final = frozenset({"value", "type", "typename", "match", "errisinstance"})
#: pytest, its own dependencies and packaging tools are never the package under test.
_RUNNER_PACKAGES: Final = frozenset(
    {"pytest", "_pytest", "pluggy", "iniconfig", "packaging", "pygments", "py", "colorama",
     "exceptiongroup", "tomli", "ruff", "pip", "setuptools", "pkg_resources", "_distutils_hack",
     "wheel", "sentinel"}
)
#: Function names pytest calls by itself (xunit and nose-style setup and teardown, compared in
#: lower case); any name starting with "pytest" (hooks) is refused too.
_RUNNER_FUNCTIONS: Final = frozenset(
    {"setup", "teardown", "setup_module", "setupmodule", "teardown_module", "teardownmodule",
     "setup_function", "teardown_function", "setup_method", "teardown_method", "setup_class",
     "teardown_class"}
)
#: Paths a test could hand to a package function to reach the process's file descriptors.
_FD_PATH: Final = re.compile(r"/(?:proc|dev)(?:/|$)")
#: The shape a refused test must take, appended to every refusal so that the model can act.
REGRESSION_TEST_SHAPE: Final = (
    "A regression test may contain only: module-level imports of pytest, of the repository's "
    "own packages and of a few standard-library names (datetime, decimal, fractions, math, "
    "collections, itertools, functools, re, copy, json, dataclasses, enum, zoneinfo, "
    "textwrap, types, typing); literal constants; test functions (def test_*) whose only "
    "parameters come from @pytest.mark.parametrize (no fixtures); plain helper functions; "
    "assert statements, calls of the imported names, of builtins such as len or isinstance "
    "and of the file's own helpers, literals, comparisons and arithmetic; and from pytest only "
    "pytest.raises (as a context manager), pytest.approx (inside an expression) and "
    "pytest.mark.parametrize (as a decorator). It must not print, open files, use fixtures, "
    "classes, global statements or private and dunder attributes. Parametrize values and "
    "default values are built only from literals, the file's literal constants, builtins and "
    "the allowed standard-library names (no call of the repository's code or of the file's "
    "own functions), and type annotations hold no calls."
)


class _Refused(Exception):  # noqa: N818 - local control flow
    """One refusal of the regression test's allowlist, with its code-written reason."""


def regression_test_problem(
    source: str, *, packages: Iterable[str] = (), test_dir: str = "tests"
) -> str | None:
    """Why a model-written regression test is refused before code runs it, or None (review
    R1-01, R1-12): its syntax tree must be built only from the allowlist above. `packages` are
    the registered repository's packages (`RepoEntry.packages`); when none are registered, any
    import root outside the standard library, pytest's own packages and the test directory
    counts, and the static symbol check then requires it to exist at the base revision."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return "the test file does not parse"
    try:
        _Vetter(tuple(packages), test_dir.split("/", 1)[0]).vet(tree)
    except _Refused as refused:
        return f"the regression test is refused: {refused}. {REGRESSION_TEST_SHAPE}"
    except RecursionError:
        return f"the regression test is refused: it is nested too deeply. {REGRESSION_TEST_SHAPE}"
    return None


class _Vetter:
    """One pass over a test file's syntax tree; raises _Refused at the first form outside the
    allowlist. Names are tracked per file, not per scope: a name with a special meaning anywhere
    (pytest, a module, what pytest.raises binds) has it everywhere, which can only refuse more."""

    def __init__(self, packages: tuple[str, ...], test_top: str) -> None:
        self._packages = packages
        self._test_top = test_top
        self._pytest: dict[str, str] = {}  # local name -> "pytest", "pytest.raises", ...
        self._stdlib_modules: dict[str, str] = {}  # `import M [as a]`: local name -> M
        self._package_modules: set[str] = set()  # names bound by `import pkg[.mod]`
        self._package_names: set[str] = set()  # names bound by `from pkg[.mod] import n`
        self._excinfo: set[str] = set()  # names bound by `with pytest.raises(...) as name`
        self._bound: set[str] = set()  # every name the file binds
        #: What binds each module-level name: "stdlib" (an allowed standard-library import),
        #: "constant" (a literal module constant) or "other" (pytest, the package, a function).
        self._module_kinds: dict[str, set[str]] = {}

    def vet(self, tree: ast.Module) -> None:
        for stmt in tree.body:
            if isinstance(stmt, ast.Import | ast.ImportFrom):
                self._import(stmt)
                self._record_import(stmt)
            elif isinstance(stmt, ast.Assign | ast.AnnAssign):
                targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                for target in targets:
                    if not isinstance(target, ast.Name):
                        raise _Refused("a module-level assignment binds only plain names")
                    self._constant_name(target.id)
                    self._module_kinds.setdefault(target.id, set()).add("constant")
            elif isinstance(stmt, ast.FunctionDef):
                self._module_kinds.setdefault(stmt.name, set()).add("other")
            elif not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant)
                      and isinstance(stmt.value.value, str)):
                raise _Refused(
                    f"module-level {type(stmt).__name__} statements are not allowed (only "
                    "imports, function definitions, literal constants and a docstring)"
                )
        for node in ast.walk(tree):
            if isinstance(node, ast.arg):
                self._bound.add(node.arg)
            elif isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
                self._bound.add(node.id)
            elif isinstance(node, ast.ExceptHandler) and node.name:
                self._bound.add(node.name)
            elif isinstance(node, ast.FunctionDef):
                self._bound.add(node.name)
            elif (isinstance(node, ast.withitem) and isinstance(node.optional_vars, ast.Name)
                  and isinstance(node.context_expr, ast.Call)
                  and self._pytest_path(node.context_expr.func) == "pytest.raises"):
                self._excinfo.add(node.optional_vars.id)
        for stmt in tree.body:
            if isinstance(stmt, ast.FunctionDef):
                self._function(stmt, top_level=True)
            elif isinstance(stmt, ast.Assign):
                self._literal(stmt.value)
            elif isinstance(stmt, ast.AnnAssign):
                if stmt.value is None:
                    raise _Refused("a module-level annotation without a value is not allowed")
                self._expr(stmt.annotation)
                self._annotation(stmt.annotation)
                self._literal(stmt.value)
            elif isinstance(stmt, ast.Expr):
                self._expr(stmt.value)

    # -- imports ----------------------------------------------------------------------------

    def _import(self, node: ast.Import | ast.ImportFrom) -> None:
        if isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split(".", 1)[0]
                self._name(local)
                if alias.name == "pytest":
                    self._pytest[local] = "pytest"
                elif alias.name in TEST_STDLIB_NAMES:
                    self._stdlib_modules[local] = alias.name
                elif self._is_package(alias.name):
                    self._package_modules.add(local)
                else:
                    raise _Refused(f"the test imports {alias.name}, which is neither pytest, an "
                                   "allowed standard-library module nor the repository's package")
                self._bound.add(local)
            return
        module = node.module or ""
        if node.level:
            raise _Refused("relative imports are not allowed")
        for alias in node.names:
            if alias.name == "*":
                raise _Refused(f"the test star-imports from {module}")
            local = alias.asname or alias.name
            if module == "__future__":
                if alias.name != "annotations":
                    raise _Refused(f"the test imports {alias.name} from __future__")
                continue
            self._name(local)
            if module == "pytest":
                if alias.name not in _PYTEST_FROM_NAMES:
                    raise _Refused(f"the test imports {alias.name} from pytest; only raises, "
                                   "approx and mark (for mark.parametrize) are allowed")
                self._pytest[local] = f"pytest.{alias.name}"
            elif module in TEST_STDLIB_NAMES:
                if alias.name not in TEST_STDLIB_NAMES[module]:
                    raise _Refused(f"the test imports {alias.name} from {module}, which is not "
                                   f"an allowed name of {module}")
            elif self._is_package(module):
                if (alias.name.startswith("_") or alias.name in sys.stdlib_module_names
                        or alias.name in _RUNNER_PACKAGES or alias.name in _FORBIDDEN_ATTRIBUTES):
                    raise _Refused(f"the test imports {alias.name} from {module}: private names "
                                   "and names of modules are not allowed")
                self._package_names.add(local)
            else:
                raise _Refused(f"the test imports from {module}, which is neither pytest, an "
                               "allowed standard-library module nor the repository's package")
            self._bound.add(local)

    def _record_import(self, node: ast.Import | ast.ImportFrom) -> None:
        if isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split(".", 1)[0]
                kind = "stdlib" if alias.name in TEST_STDLIB_NAMES else "other"
                self._module_kinds.setdefault(local, set()).add(kind)
            return
        if node.module == "__future__":
            return
        kind = "stdlib" if node.module in TEST_STDLIB_NAMES else "other"
        for alias in node.names:
            self._module_kinds.setdefault(alias.asname or alias.name, set()).add(kind)

    def _is_package(self, module: str) -> bool:
        parts = module.split(".")
        if not module or any(part.startswith("__") for part in parts):
            return False
        if self._packages:
            return any(module == p or module.startswith(f"{p}.") for p in self._packages)
        top = parts[0]
        return (top not in sys.stdlib_module_names and top not in _RUNNER_PACKAGES
                and top != self._test_top)

    # -- names ------------------------------------------------------------------------------

    def _name(self, name: str) -> None:
        """A name in any role: never a dunder or a forbidden builtin."""
        if name.startswith("__"):
            raise _Refused(f"the test uses the name {name}")
        if name in _FORBIDDEN_BUILTINS:
            raise _Refused(f"the test uses {name}, which is not an allowed builtin")

    def _constant_name(self, name: str) -> None:
        self._name(name)
        if name.lower().startswith("pytest") or name.startswith("collect_ignore"):
            raise _Refused(f"the test binds {name}, a name pytest reads itself")

    def _load(self, node: ast.Name, *, attribute_root: bool) -> None:
        name = node.id
        self._name(name)
        if name in self._pytest:
            raise _Refused(self._pytest_misuse(self._pytest[name]))
        if not attribute_root and (name in self._stdlib_modules or name in self._package_modules):
            raise _Refused(f"the module {name} may be used only as {name}.<name>")
        if not attribute_root and name in self._excinfo:
            raise _Refused(f"{name} (bound by pytest.raises) may be used only through .value, "
                           ".type, .typename, .match(...) or .errisinstance(...)")
        if name not in self._bound and name not in SAFE_TEST_BUILTINS:
            raise _Refused(f"the test uses {name}, which it neither imports nor defines")

    def _pytest_path(self, node: ast.expr) -> str | None:
        parts: list[str] = []
        while isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        if isinstance(node, ast.Name) and node.id in self._pytest:
            return ".".join([self._pytest[node.id], *reversed(parts)])
        return None

    @staticmethod
    def _pytest_misuse(path: str) -> str:
        return (f"the test uses {path}; from pytest only pytest.raises (as a context manager), "
                "pytest.approx (inside an expression) and pytest.mark.parametrize (as a "
                "decorator of a test function) are allowed")

    # -- functions and statements -----------------------------------------------------------

    def _function(self, node: ast.FunctionDef, *, top_level: bool) -> None:
        self._name(node.name)
        lowered = node.name.lower()
        if lowered in _RUNNER_FUNCTIONS or lowered.startswith("pytest"):
            raise _Refused(f"the test defines {node.name}, a name pytest calls by itself")
        if getattr(node, "type_params", None):
            raise _Refused("type parameters are not allowed")
        is_test = top_level and node.name.startswith("test")
        params: set[str] = set()
        for decorator in node.decorator_list:
            if not is_test:
                raise _Refused(f"{node.name} has a decorator; only a test function may have "
                               "one, and only @pytest.mark.parametrize(...)")
            params |= self._parametrize(decorator)
        args = node.args
        if is_test:
            if args.vararg or args.kwarg or args.defaults or any(args.kw_defaults):
                raise _Refused(f"the test function {node.name} takes *args, **kwargs or "
                               "default values")
            for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs):
                if arg.arg not in params:
                    raise _Refused(f"the test function {node.name} takes {arg.arg}, which is "
                                   "not a @pytest.mark.parametrize argument (fixtures are not "
                                   "allowed)")
        self._arguments(args, on_import=top_level)
        if node.returns is not None:
            self._expr(node.returns)
            self._annotation(node.returns)
        for stmt in node.body:
            self._stmt(stmt)

    def _parametrize(self, node: ast.expr) -> set[str]:
        if not (isinstance(node, ast.Call)
                and self._pytest_path(node.func) == "pytest.mark.parametrize"):
            raise _Refused("decorators other than @pytest.mark.parametrize(...) are not allowed")
        if len(node.args) != 2 or any(k.arg != "ids" for k in node.keywords):
            raise _Refused("@pytest.mark.parametrize takes argnames, argvalues and optionally "
                           "ids= only")
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            names = [n.strip() for n in first.value.split(",") if n.strip()]
        elif isinstance(first, ast.List | ast.Tuple) and all(
            isinstance(e, ast.Constant) and isinstance(e.value, str) for e in first.elts
        ):
            names = [e.value for e in first.elts]  # type: ignore[attr-defined]
        else:
            raise _Refused("@pytest.mark.parametrize's argnames are a string or a list of strings")
        for name in names:
            if not name.isidentifier():
                raise _Refused(f"the parametrize argument {name!r} is not a plain name")
            self._name(name)
        self._expr(node.args[1])
        self._value(node.args[1], "@pytest.mark.parametrize's argvalues")
        for keyword in node.keywords:
            ids = keyword.value
            if not (isinstance(ids, ast.Constant) and ids.value is None) and not (
                isinstance(ids, ast.List | ast.Tuple) and all(
                    isinstance(e, ast.Constant) and isinstance(e.value, str) for e in ids.elts)
            ):
                raise _Refused("@pytest.mark.parametrize's ids= is a list of strings")
        return set(names)

    def _arguments(self, args: ast.arguments, *, on_import: bool = False) -> None:
        for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg):
            if arg is None:
                continue
            self._name(arg.arg)
            if arg.annotation is not None:
                self._expr(arg.annotation)
                self._annotation(arg.annotation)
        for default in (*args.defaults, *args.kw_defaults):
            if default is not None:
                self._expr(default)
                if on_import:
                    self._value(default, "the default values of a module-level function")

    # -- values Python evaluates while pytest imports the test (review R1-15) ---------------

    def _value(self, node: ast.expr, what: str) -> None:
        """A value evaluated when pytest imports the test: parametrize argvalues and the default
        values of module-level functions. Only literals, containers, operators and subscripts
        of values, the file's literal module constants, the allowed standard-library names,
        builtins the file does not rebind, their attributes and calls of those on values. So
        no code of the repository and none of the file's own functions run while pytest
        collects the test. Called after `_expr`, which checks every name and attribute."""
        if isinstance(node, ast.Constant):
            return
        if isinstance(node, ast.Name | ast.Attribute):
            root: ast.expr = node
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Constant) or (
                isinstance(root, ast.Name) and self._value_name(root.id)
            ):
                return
            if isinstance(root, ast.Name | ast.Constant):
                shown = root.id if isinstance(root, ast.Name) else "a literal"
                raise _Refused(
                    f"{what} use {shown}; values pytest reads while it collects the test are "
                    "built only from literals, the file's literal constants, builtins and the "
                    "allowed standard-library names (no repository code and none of the "
                    "file's own functions)"
                )
            self._value(root, what)
            return
        if isinstance(node, ast.Call):
            self._value(node.func, what)
            for argument in node.args:
                self._value(argument, what)
            for keyword in node.keywords:
                self._value(keyword.value, what)
            return
        if isinstance(node, ast.Tuple | ast.List | ast.Set | ast.Dict | ast.BinOp | ast.UnaryOp
                      | ast.BoolOp | ast.Compare | ast.IfExp | ast.Subscript | ast.Slice
                      | ast.Starred | ast.JoinedStr | ast.FormattedValue):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.expr):
                    self._value(child, what)
            return
        raise _Refused(f"{what} hold a {type(node).__name__} expression; they are built only "
                       "from literals, the file's literal constants, builtins and the allowed "
                       "standard-library names")

    def _value_name(self, name: str) -> bool:
        """A name a collection-time value may use: bound at module level only by literal
        constants or only by allowed standard-library imports, or a safe builtin the file does
        not bind at module level (a module-level def could otherwise shadow it)."""
        kinds = self._module_kinds.get(name)
        if kinds is None:
            return name in SAFE_TEST_BUILTINS
        return kinds in ({"constant"}, {"stdlib"})

    def _annotation(self, node: ast.expr) -> None:
        """A type annotation: Python evaluates those of module-level functions and constants
        when pytest imports the test, so they hold only names, attributes, subscripts, tuples,
        lists, `|` and literals; no call, lambda, comprehension or assignment expression."""
        if isinstance(node, ast.Constant | ast.Name):
            return
        if isinstance(node, ast.Attribute):
            self._annotation(node.value)
        elif isinstance(node, ast.Subscript):
            self._annotation(node.value)
            self._annotation(node.slice)
        elif isinstance(node, ast.Tuple | ast.List):
            for element in node.elts:
                self._annotation(element)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            self._annotation(node.left)
            self._annotation(node.right)
        else:
            raise _Refused(f"a type annotation holds a {type(node).__name__} expression; "
                           "annotations hold only names, attributes, subscripts and |")

    def _stmt(self, node: ast.stmt) -> None:  # noqa: C901 - one branch per allowed statement
        if isinstance(node, ast.FunctionDef):
            self._function(node, top_level=False)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                self._target(target)
            self._expr(node.value)
        elif isinstance(node, ast.AugAssign):
            self._target(node.target)
            self._expr(node.value)
        elif isinstance(node, ast.AnnAssign):
            self._target(node.target)
            self._expr(node.annotation)
            self._annotation(node.annotation)
            if node.value is not None:
                self._expr(node.value)
        elif isinstance(node, ast.Delete):
            for target in node.targets:
                self._target(target)
        elif isinstance(node, ast.For):
            self._target(node.target)
            self._expr(node.iter)
            self._body(node.body, node.orelse)
        elif isinstance(node, ast.While | ast.If):
            self._expr(node.test)
            self._body(node.body, node.orelse)
        elif isinstance(node, ast.With):
            self._with(node)
        elif isinstance(node, ast.Try):
            self._body(node.body, node.orelse, node.finalbody)
            for handler in node.handlers:
                if handler.type is not None:
                    self._expr(handler.type)
                if handler.name:
                    self._name(handler.name)
                self._body(handler.body)
        elif isinstance(node, ast.Raise):
            for part in (node.exc, node.cause):
                if part is not None:
                    self._expr(part)
        elif isinstance(node, ast.Assert):
            self._expr(node.test)
            if node.msg is not None:
                self._expr(node.msg)
        elif isinstance(node, ast.Return | ast.Expr):
            if node.value is not None:
                self._expr(node.value)
        elif isinstance(node, ast.Global | ast.Nonlocal):
            raise _Refused("global and nonlocal statements are not allowed")
        elif isinstance(node, ast.Import | ast.ImportFrom):
            raise _Refused("imports are allowed only at module level")
        elif not isinstance(node, ast.Pass | ast.Break | ast.Continue):
            raise _Refused(f"{type(node).__name__} statements are not allowed")

    def _body(self, *bodies: list[ast.stmt]) -> None:
        for body in bodies:
            for stmt in body:
                self._stmt(stmt)

    def _with(self, node: ast.With) -> None:
        for item in node.items:
            call = item.context_expr
            if not (isinstance(call, ast.Call)
                    and self._pytest_path(call.func) == "pytest.raises"):
                raise _Refused("the only allowed with statement is with pytest.raises(...)")
            if (len(call.args) != 1 or isinstance(call.args[0], ast.Starred)
                    or any(k.arg != "match" for k in call.keywords)):
                raise _Refused("pytest.raises takes one exception class (or a tuple of them) "
                               "and optionally match=")
            self._expr(call.args[0])
            for keyword in call.keywords:
                self._expr(keyword.value)
            if item.optional_vars is not None and not isinstance(item.optional_vars, ast.Name):
                raise _Refused("with pytest.raises(...) as <name> binds a plain name")
            if isinstance(item.optional_vars, ast.Name):
                self._name(item.optional_vars.id)
        self._body(node.body)

    def _target(self, node: ast.expr) -> None:
        if isinstance(node, ast.Name):
            self._name(node.id)
        elif isinstance(node, ast.Tuple | ast.List):
            for element in node.elts:
                self._target(element)
        elif isinstance(node, ast.Starred):
            self._target(node.value)
        elif isinstance(node, ast.Subscript):
            self._expr(node.value)
            self._expr(node.slice)
        elif isinstance(node, ast.Attribute):
            raise _Refused(f"the test assigns to or deletes the attribute {node.attr}")
        else:
            raise _Refused(f"the test assigns to a {type(node).__name__}")

    # -- expressions ------------------------------------------------------------------------

    _PLAIN: Final = (ast.BoolOp, ast.BinOp, ast.UnaryOp, ast.IfExp, ast.Dict, ast.Set, ast.List,
                     ast.Tuple, ast.Compare, ast.Starred, ast.Slice, ast.JoinedStr,
                     ast.FormattedValue)

    def _expr(self, node: ast.expr) -> None:  # noqa: C901 - one branch per allowed expression
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Load):
                self._load(node, attribute_root=False)
            else:
                self._name(node.id)
        elif isinstance(node, ast.Attribute):
            self._attribute(node)
        elif isinstance(node, ast.Call):
            if self._pytest_path(node.func) != "pytest.approx":
                self._expr(node.func)
            for argument in node.args:
                self._expr(argument)
            for keyword in node.keywords:
                self._expr(keyword.value)
        elif isinstance(node, ast.Constant):
            value = node.value
            if isinstance(value, bytes):
                value = value.decode("latin-1")
            if isinstance(value, str) and _FD_PATH.search(value):
                raise _Refused("the test names a /proc or /dev path")
        elif isinstance(node, ast.Lambda):
            self._arguments(node.args)
            self._expr(node.body)
        elif isinstance(node, ast.NamedExpr):
            self._target(node.target)
            self._expr(node.value)
        elif isinstance(node, ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp):
            for generator in node.generators:
                if generator.is_async:
                    raise _Refused("async comprehensions are not allowed")
                self._target(generator.target)
                self._expr(generator.iter)
                for condition in generator.ifs:
                    self._expr(condition)
            if isinstance(node, ast.DictComp):
                self._expr(node.key)
                self._expr(node.value)
            else:
                self._expr(node.elt)
        elif isinstance(node, ast.Subscript):
            self._expr(node.value)
            self._expr(node.slice)
        elif isinstance(node, self._PLAIN):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.expr):
                    self._expr(child)
        else:
            raise _Refused(f"{type(node).__name__} expressions are not allowed")

    def _attribute(self, node: ast.Attribute) -> None:
        if not isinstance(node.ctx, ast.Load):
            raise _Refused(f"the test assigns to or deletes the attribute {node.attr}")
        path = self._pytest_path(node)
        if path is not None:
            raise _Refused(self._pytest_misuse(path))
        attr = node.attr
        if attr.startswith("_"):
            raise _Refused(f"the test uses the attribute {attr}; private and dunder attributes "
                           "are not allowed")
        if _FRAME_ATTRIBUTE.match(attr):
            raise _Refused(f"the test uses the attribute {attr}, which reaches frames or code")
        if attr in _FORBIDDEN_ATTRIBUTES:
            raise _Refused(f"the test uses the attribute {attr}, which can reach the runner, "
                           "the process or an output channel")
        root: ast.expr = node.value
        while isinstance(root, ast.Attribute):
            root = root.value
        root_name = root.id if isinstance(root, ast.Name) else None
        if root_name in self._package_modules or root_name in self._package_names:
            if attr in sys.stdlib_module_names or attr in _RUNNER_PACKAGES:
                raise _Refused(f"the test reaches the module {attr} through {root_name}")
        value = node.value
        if isinstance(value, ast.Name):
            module = self._stdlib_modules.get(value.id)
            if module is not None and attr not in TEST_STDLIB_NAMES[module]:
                raise _Refused(f"{module}.{attr} is not an allowed name of {module}")
            if value.id in self._excinfo and attr not in _EXCINFO_ATTRIBUTES:
                raise _Refused(f"{value.id}.{attr}: what pytest.raises binds may be used only "
                               "through .value, .type, .typename, .match(...) or "
                               ".errisinstance(...)")
            self._load(value, attribute_root=True)
        else:
            self._expr(value)

    def _literal(self, node: ast.expr) -> None:
        """A module-level constant: literals, containers of literals and arithmetic on them."""
        if isinstance(node, ast.Constant):
            self._expr(node)
        elif isinstance(node, ast.Tuple | ast.List | ast.Set):
            for element in node.elts:
                self._literal(element)
        elif isinstance(node, ast.Dict):
            for key in node.keys:
                if key is None:
                    raise _Refused("a module-level constant does not unpack (**)")
                self._literal(key)
            for item in node.values:
                self._literal(item)
        elif isinstance(node, ast.UnaryOp):
            self._literal(node.operand)
        elif isinstance(node, ast.BinOp):
            self._literal(node.left)
            self._literal(node.right)
        else:
            raise _Refused("a module-level constant is a literal (no names or calls)")


#: pytest's own report lines read for V2 and V3 (review R1-12): the header's collection count and
#: the final summary line, which pytest prints last. The vetted test has no output channel, and a
#: line it could print while capture is off would come before pytest's own final line.
_COLLECTED: Final = re.compile(r"^collected (?P<n>[0-9]+) items?(?: / .*)?$", re.MULTILINE)
_SUMMARY_LINE: Final = re.compile(r"^=+ (?P<body>[^=]+?) in [0-9.]+s(?: \([^)]*\))? =+$")
_SUMMARY_PART: Final = re.compile(r"(?P<n>[0-9]+) (?P<word>[a-z]+)")
_BANNER: Final = re.compile(r"^!{3,} .* !{3,}$", re.MULTILINE)
_RAN_WORDS: Final = frozenset({"passed", "skipped", "xfailed", "xpassed", "deselected"})
_WARNING_WORDS: Final = frozenset({"warning", "warnings"})


def pytest_pass_problem(result: SandboxRunResult, *, expected_tests: int | None) -> str | None:
    """Why pytest's own report of a run that exited 0 is not a clean pass, or None (review
    R1-12): defence in depth behind the allowlist, for V2 and V3. Read from stdout only.

    No banner (`!!! ... !!!`: an interruption, `pytest.exit`), a collection line, a final
    summary line with only passed, skipped, xfailed, xpassed, deselected and warnings, at least
    one passed test, and outcomes adding up to the collected count. V2 passes
    `expected_tests=1`: exactly one test ran, and it passed. Fails closed."""
    text = "\n".join(part for part in (result.stdout.head, result.stdout.tail) if part)
    if _BANNER.search(text):
        return "pytest's report shows the session was interrupted or ended early"
    collected = _COLLECTED.search(text)
    if collected is None:
        return "pytest's report has no collection line"
    lines = [m for m in map(_SUMMARY_LINE.match, text.splitlines()) if m is not None]
    if not lines:
        return "pytest's report has no final summary line"
    counts: dict[str, int] = {}
    for part in lines[-1].group("body").split(", "):
        match = _SUMMARY_PART.fullmatch(part.strip())
        if match is None:
            return "pytest's final summary line is not a list of counts"
        counts[match.group("word")] = counts.get(match.group("word"), 0) + int(match.group("n"))
    unexpected = sorted(set(counts) - _RAN_WORDS - _WARNING_WORDS)
    if unexpected:
        return f"pytest's final summary reports {', '.join(unexpected)}"
    if counts.get("passed", 0) < 1:
        return "pytest's final summary reports no passed test"
    ran = sum(n for word, n in counts.items() if word in _RAN_WORDS)
    if ran != int(collected.group("n")):
        return (f"pytest's outcomes ({ran}) do not add up to the {collected.group('n')} "
                "collected tests")
    if expected_tests is not None and counts.get("passed") != expected_tests:
        return f"pytest's final summary is not exactly {expected_tests} passed test(s)"
    if expected_tests is not None and ran != expected_tests:
        return f"pytest ran {ran} tests, not the {expected_tests} targeted"
    return None


def check_test_file_claim(
    test_file: str, test_id: str, test_dir: str, written_by_run: frozenset[str]
) -> str | None:
    """03 §4 guard check (1): the test file was written by this run's `write_new_test` and lies
    in the test directory under the `test_sentinel_*` name (Q7). Returns a rejection or None.
    The node ID's grammar and "inside test_file" are POL-11 at the gate (L28)."""
    norm = rules.normalise_path(test_file)
    if norm is None or not rules.is_new_test_target(norm, test_dir):
        return f"test_file is not {test_dir}/test_sentinel_<name>.py"
    if _TEST_NAME.fullmatch(norm.rsplit("/", 1)[-1]) is None:
        return "test_file does not follow the test_sentinel_<name>.py naming rule"
    if norm not in written_by_run:
        return "test_file was not written by write_new_test in this run"
    if rules.normalise_path(test_id.split("::", 1)[0]) != norm:
        return "failure_signature.test_id does not name a test in test_file"
    return None


# --- 03 §4 guard check (2): static AST check ------------------------------------------------


@dataclass(frozen=True)
class ImportedSymbols:
    """What a test imports from absolute modules: `(module, name)` pairs from `from M import n`,
    modules from `import M`, and attribute uses `alias.attr` on imported modules."""

    from_names: tuple[tuple[str, str], ...]
    modules: tuple[str, ...]
    attributes: tuple[tuple[str, str], ...]


def imported_symbols(source: str) -> ImportedSymbols:
    """Parse the test. Raises SyntaxError for a test that does not parse (POL-09 refuses such a
    write already, L23, so this is defence in depth)."""
    tree = ast.parse(source)
    from_names: list[tuple[str, str]] = []
    modules: list[str] = []
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            for alias in node.names:
                if alias.name != "*":
                    from_names.append((node.module, alias.name))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                modules.append(alias.name)
                if alias.asname:
                    aliases[alias.asname] = alias.name
                else:
                    aliases[alias.name.split(".", 1)[0]] = alias.name.split(".", 1)[0]
    attributes: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            chain: list[str] = [node.attr]
            value: ast.expr = node.value
            while isinstance(value, ast.Attribute):
                chain.append(value.attr)
                value = value.value
            if isinstance(value, ast.Name) and value.id in aliases:
                chain.reverse()
                module = aliases[value.id]
                # `pkg.mod.name`: the last element is the symbol, the rest extends the module.
                full = ".".join([module, *chain[:-1]])
                attributes.append((full, chain[-1]))
    return ImportedSymbols(
        from_names=tuple(dict.fromkeys(from_names)),
        modules=tuple(dict.fromkeys(modules)),
        attributes=tuple(dict.fromkeys(attributes)),
    )


def module_candidates(module: str) -> tuple[str, str]:
    """Repository paths a module can live at: `a/b/__init__.py` and `a/b.py`."""
    base = module.replace(".", "/")
    return (f"{base}/__init__.py", f"{base}.py")


def symbol_defined(module_source: str, name: str) -> bool:
    """Whether a module's source defines `name` at top level: def, class, assignment, import or
    `__all__` entry. A star import or a module `__getattr__` cannot be checked statically, so
    either makes the answer False (fail closed)."""
    return _defines(ast.parse(module_source).body, name)


def _defines(body: Sequence[ast.stmt], name: str) -> bool:
    for node in body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            if node.name == name:
                return True
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if _binds(target, name):
                    return True
        elif isinstance(node, ast.AnnAssign | ast.AugAssign):
            if _binds(node.target, name):
                return True
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if (alias.asname or alias.name.split(".", 1)[0]) == name:
                    return True
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name != "*" and (alias.asname or alias.name) == name:
                    return True
        elif isinstance(node, ast.If | ast.Try):
            # Conditional definitions (`try: ... except ImportError:`) count when any branch binds.
            if _defines(_branches(node), name):
                return True
    return False


def _binds(target: ast.expr, name: str) -> bool:
    if isinstance(target, ast.Name):
        return target.id == name
    if isinstance(target, ast.Tuple | ast.List):
        return any(_binds(element, name) for element in target.elts)
    return False


def _branches(node: ast.If | ast.Try) -> list[ast.stmt]:
    if isinstance(node, ast.If):
        return [*node.body, *node.orelse]
    body = [*node.body, *node.orelse, *node.finalbody]
    for handler in node.handlers:
        body.extend(handler.body)
    return body


# --- L59: a model `escalate` is honoured, and code records its check of the reason ------------


def escalate_check(
    reason: str, delta_paths: Sequence[str], test_dir: str, triage_contradictions: int = 0
) -> str:
    """Code's check of a reproducer or fixer `escalate_reason` against the diff and the triage
    result (L59; 09 §5, §6). The escalation is honoured either way (ST-05, ST-06 or ST-07 only,
    enforced by the schema); this text goes into the report so an escalate cannot hide skipped
    work. It never stands in for D14 (a), (b) or (c)."""
    paths = [p for p in delta_paths if rules.normalise_path(p) is not None]
    if reason == "ST-06":
        hits = sorted(p for p in paths if sensitive_token(p) is not None)
        return (
            f"ST-06 supported by the diff: sensitive paths {', '.join(hits[:5])}"
            if hits
            else "ST-06 not supported by the diff: no changed path names a sensitive area"
        )
    if reason == "ST-07":
        hits = sorted(
            p for p in paths if protected_class(p) is not None or rules.is_test_path(p, test_dir)
        )
        return (
            f"ST-07: changed test or protected paths {', '.join(hits[:5])}"
            if hits
            else "ST-07 not visible in the diff: test and protected files are refused before "
            "a change lands, so the claim rests on the model's reading"
        )
    if reason == "ST-05":
        return (
            f"ST-05: triage recorded {triage_contradictions} contradiction(s)"
            if triage_contradictions
            else "ST-05 not supported by triage: no contradiction recorded (Phase 2 triage is "
            "code only)"
        )
    return f"{reason}: not an allowed escalate reason"


# --- PROPOSING: V1-V6 evidence for the current diff hash (04 POL-12; 03 §4) -------------------
# Since P3-06a every PR needs a passed V6 for the diff hash on every forge (06 G3; 15 L-E11).


class ProposalRefused(Exception):
    """PROPOSING without complete evidence for the current diff hash (04 POL-12)."""


def proposal_evidence(evidence: Sequence[Evidence], diff_hash: str) -> tuple[Evidence, ...]:
    """The evidence a PR carries: V1-V6 passed for `diff_hash`, V1 and V2 bound to the same test
    hash, V6 with both views for that diff hash (09 §7). The latest record of each kind wins.
    Anything but a passed V6 is refused on every forge (15 L-E11). Raises ProposalRefused."""
    latest: dict[EvidenceKind, Evidence] = {}
    for item in evidence:
        latest[item.kind] = item
    missing = [kind.value for kind in EvidenceKind if kind not in latest]
    if missing:
        raise ProposalRefused(f"missing evidence: {', '.join(missing)}")
    failed = [
        kind.value
        for kind, item in latest.items()
        if item.status is not EvidenceStatus.PASSED
    ]
    if failed:
        raise ProposalRefused(f"evidence not passed: {', '.join(failed)}")
    v1, v2 = latest[EvidenceKind.REPRO_FAILED], latest[EvidenceKind.REPRO_PASSED]
    if v1.test_file_hash is None:
        raise ProposalRefused("V1 evidence is not a passed check with a test hash")
    if v2.test_file_hash != v1.test_file_hash:
        raise ProposalRefused("V2 ran another test file than V1")
    for kind in (
        EvidenceKind.REPRO_PASSED,
        EvidenceKind.SUITE_PASSED,
        EvidenceKind.LINT_PASSED,
        EvidenceKind.POLICY_PASSED,
        EvidenceKind.REVIEW_PASSED,
    ):
        if latest[kind].diff_hash != diff_hash:
            raise ProposalRefused(f"{kind.value} evidence is not for the current diff hash")
    if any(r.diff_hash != diff_hash for r in latest[EvidenceKind.REVIEW_PASSED].v6_results):
        raise ProposalRefused("V6 reviewed another diff")
    return tuple(latest[kind] for kind in EvidenceKind)


def most_severe_outcome(outcomes: Mapping[str, Decision] | Sequence[Decision]) -> Decision:
    """The ranking of 13 §2 L62 over plain decisions (used for V5)."""
    from sentinel.domain.policy import most_severe

    values = outcomes.values() if isinstance(outcomes, Mapping) else outcomes
    return most_severe(values)
