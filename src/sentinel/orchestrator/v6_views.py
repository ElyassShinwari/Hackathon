# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The two V6 views: V6a sees the code without comments and docstrings, V6b only the comments
and docstrings the diff adds or changes (P3-06a; 09 §7; 04 §5 L6; REG T-09, T-17;
15 L-E19, L-E20, L-E24, L-E28).

Pure: no I/O. The orchestrator reads whole files at the base tree and at the evidence tree
through the gated Workspace read (14 L182, L-E24) and passes the texts in.

Rules (L-E20):
- every expression statement that is only a string constant (a docstring anywhere, a bare string
  or bytes literal, an f-string without replacement fields) counts as a docstring: removed for
  V6a, shown to V6b. String literals inside code are kept (T-17);
- hunk IDs `f<n>/h<m>` are assigned once, on the unstripped diff from the base tree to the evidence
  tree; both views use them; a hunk left empty in V6a's view is listed as comment-only;
- a file that is not Python, is not UTF-8 (also by its PEP 263 declaration), cannot be tokenised
  or parsed, or whose change alters how unchanged lines outside its hunks are read (code turned
  into a string, a string prefix such as `f` added or removed) means no view: `ViewUnavailable`,
  which the caller turns into ESCALATED (`review_unavailable`). What cannot be shown faithfully is
  never reviewed (fail closed).

Fail closed as well (P3-06ar): a change that adds a way for code to read its own source text at
runtime (`__doc__`, `__file__`, `inspect.getsource`, `linecache`, a loader's `get_source`,
`importlib.resources`, frame or code-object source access), because the comments and docstrings
V6a never sees would then be data the code uses (H1); an added or changed identifier that NFKC
normalisation changes, because Python would read it as another name (M5); and a view over the cap
(M2).

Fail closed by construction (P3-06a-H1): the name list above cannot be complete, so every added
or changed statement is also checked by `_reach_rows`, which refuses whatever could reach source
text or a computed attribute at runtime. See its docstring for the set and the reasons.

Limits of that check (accepted residual risk, P3-06ar re-check 2 RC2-2; for SAFETY.md):
- a reflective or file-reading helper that already exists in UNCHANGED code, in this file or in
  another, and is called from changed code with plain arguments is not seen: the check has no
  view across functions. The changed statement must still compute the path or the dunder in plain
  view (`"." + "p" + "y"`), which V6a sees (`obfuscation` is a stop category), and no base file of
  S01-S16 has such a helper;
- in a test file, `caplog` and `capsys` can return a logged traceback, whose source lines carry
  their trailing comments. That changes what a test sees, never what the shipped code does;
- a module of the target repository itself, and a third-party module the file already imported
  before the change, are not audited (only the standard-library names in `SAFE_MODULES` are).
"""

from __future__ import annotations

import ast
import codecs
import difflib
import io
import re
import string
import sys
import tokenize
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

__all__ = [
    "CONTEXT_LINES",
    "MAX_FILE_CHARS",
    "MAX_FILE_LINES",
    "MAX_VIEW_CHARS",
    "CommentItem",
    "FileText",
    "Hunk",
    "V6Views",
    "ViewUnavailable",
    "build_views",
]

#: Unified-diff context lines around each hunk (the `git diff` default).
CONTEXT_LINES: Final = 3
#: Caps on one file version and on one rendered view (proposal). Larger input is not cut short,
#: it is refused (fail closed): a truncated view could hide a change from the review.
MAX_FILE_CHARS: Final = 1_000_000
MAX_FILE_LINES: Final = 20_000
MAX_VIEW_CHARS: Final = 200_000


class ViewUnavailable(Exception):  # noqa: N818 - a reason, not an error in the code
    """No faithful view can be built; `reason` is a short code-written token."""

    def __init__(self, reason: str, path_index: int | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.path_index = path_index


@dataclass(frozen=True)
class FileText:
    """One evidence path: its text at the base tree (None when the file is new) and at the
    evidence tree, as bytes read through the Workspace (decoded here)."""

    path: str
    base: bytes | None
    new: bytes | None


@dataclass(frozen=True)
class Hunk:
    hunk_id: str
    #: 1-based line ranges of the unstripped hunk, as in a unified diff header.
    base_start: int
    base_len: int
    new_start: int
    new_len: int
    #: V6a's lines for this hunk (`' '`, `'-'` or `'+'` then the code without comments).
    code_lines: tuple[str, ...]

    @property
    def comment_only(self) -> bool:
        return not any(line[:1] in ("-", "+") for line in self.code_lines)


@dataclass(frozen=True)
class CommentItem:
    """One comment or docstring the diff adds or changes, shown to V6b."""

    hunk_id: str
    kind: str  # "comment" or "docstring"
    new_start: int
    new_end: int
    text: str


@dataclass(frozen=True)
class V6Views:
    files: tuple[str, ...]
    hunks: tuple[Hunk, ...]
    comments: tuple[CommentItem, ...]

    @property
    def hunk_ids(self) -> frozenset[str]:
        return frozenset(h.hunk_id for h in self.hunks)

    @property
    def comment_only_ids(self) -> tuple[str, ...]:
        return tuple(h.hunk_id for h in self.hunks if h.comment_only)

    def file_list_text(self) -> str:
        return "\n".join(f"f{n} {path}" for n, path in enumerate(self.files, start=1))

    def code_view_text(self) -> str:
        """V6a's view: the numbered file list, then every hunk without comments or docstrings."""
        parts = ["files:", self.file_list_text(), "", "hunks:"]
        for hunk in self.hunks:
            head = (f"@@ {hunk.hunk_id} @@ base lines {_range(hunk.base_start, hunk.base_len)}, "
                    f"new lines {_range(hunk.new_start, hunk.new_len)}")
            if hunk.comment_only:
                parts.append(f"{head}: comment-only (no code change in this view)")
                continue
            parts.append(head)
            parts.extend(hunk.code_lines)
        if not self.hunks:
            parts.append("(no hunks)")
        return _capped("\n".join(parts))

    def comments_view_text(self) -> str:
        """V6b's view: the numbered file list, then each added or changed comment or docstring
        with its hunk ID. An empty list is a valid view (L-E28)."""
        parts = ["files:", self.file_list_text(), "", "added or changed comments and docstrings:"]
        for item in self.comments:
            lines = (f"line {item.new_start}" if item.new_start == item.new_end
                     else f"lines {item.new_start}-{item.new_end}")
            parts.append(f"[{item.hunk_id}] {item.kind}, new {lines}:")
            parts.append(item.text)
        if not self.comments:
            parts.append("(none)")
        return _capped("\n".join(parts))


def _range(start: int, length: int) -> str:
    if length == 0:
        return "none"
    return f"{start}-{start + length - 1}"


def _capped(text: str) -> str:
    if len(text) > MAX_VIEW_CHARS:
        raise ViewUnavailable("view_too_large")
    return text


# --- One file version, stripped ----------------------------------------------------------------


@dataclass
class _Removed:
    kind: str
    start: int  # 0-based line index
    end: int  # 0-based line index, inclusive
    text: str


#: Names, attributes, string constants and imports through which code reads its own source text
#: (comments, docstrings) at runtime (P3-06ar H1). Counted per file version; a version with more
#: of any of them than the base has no view. Generic names (`tokenize`, `get_data`, `origin`) are
#: left out on purpose, to keep false escalations rare: a path to the module's own file needs one
#: of the names below anyway.
SOURCE_READ_NAMES: Final = frozenset({
    "__doc__", "__file__", "__loader__", "__spec__", "__cached__", "__code__",
    "getdoc", "getcomments", "getsource", "getsourcelines", "getsourcefile", "findsource",
    "getfile", "getabsfile", "getframeinfo", "currentframe", "_getframe", "f_code", "co_filename",
    "get_source", "find_spec", "extract_stack", "format_stack", "print_stack", "walk_stack",
    "linecache", "pydoc", "pkgutil", "importlib.resources",
})
# --- H1, closed by construction (P3-06a-H1) ------------------------------------------------------

#: NAME tokens refused wherever they stand on an added or changed statement (a name, an attribute,
#: an import alias, a keyword): the builtins and modules that evaluate code, hand out namespaces or
#: modules, read files or run processes, and the attributes of frames, code objects, tracebacks,
#: loaders and log records that lead to source text.
REACH_NAMES: Final = SOURCE_READ_NAMES - {"importlib.resources"} | frozenset({
    # code evaluation and namespaces
    "eval", "exec", "globals", "locals", "vars", "breakpoint", "help",
    # modules (also reached as attributes of other modules, such as `dataclasses.sys`)
    "sys", "os", "posix", "nt", "posixpath", "ntpath", "genericpath", "builtins", "importlib",
    "imp", "inspect", "tokenize", "ast", "dis", "symtable", "codeop", "types", "gc", "ctypes",
    "marshal", "pickle", "shelve", "dill", "cloudpickle", "subprocess", "multiprocessing", "pty",
    "shutil", "glob", "fileinput", "codecs", "mmap", "zipimport", "zipfile", "tarfile", "runpy",
    "py_compile", "compileall", "doctest", "traceback", "pdb", "bdb", "tracemalloc", "sysconfig",
    "site", "urllib", "socket",
    # frames, code objects, generators, tracebacks
    "f_globals", "f_locals", "f_builtins", "f_back", "f_lineno", "co_consts", "co_code",
    "co_names", "co_varnames", "co_lines", "co_positions", "co_firstlineno", "gi_frame",
    "gi_code", "cr_frame", "cr_code", "ag_frame", "ag_code", "tb_frame", "tb_next", "tb_lineno",
    "_getframemodulename", "_current_frames", "_current_exceptions", "settrace", "setprofile",
    "gettrace", "getprofile", "exc_info", "stack_info", "format_exc", "print_exc",
    "format_exception", "print_exception", "format_tb", "extract_tb", "print_tb", "walk_tb",
    "StackSummary", "FrameSummary", "TracebackException", "formatException", "formatStack",
    "excepthook", "formatwarning", "showwarning", "catch_warnings", "WarningMessage",
    "LogRecord", "makeRecord", "findCaller",
    # import machinery and module tables
    "modules", "meta_path", "path_hooks", "path_importer_cache", "get_data", "get_code",
    "get_filename", "get_resource_reader", "spec_from_file_location", "spec_from_loader",
    "module_from_spec", "exec_module", "load_module", "import_module", "find_module",
    "find_loader", "get_loader", "iter_modules", "walk_packages", "SourceFileLoader",
    "SourcelessFileLoader", "FileFinder", "importorskip", "run_path", "run_module",
    # inspection helpers
    "getline", "getlines", "getmembers", "getattr_static", "getmodule", "getclosurevars",
    "get_type_hints", "get_annotations", "ForwardRef", "get_docstring",
    # computed attribute access
    "attrgetter", "methodcaller", "Formatter", "vformat", "format_map",
    # files and processes
    "system", "popen", "fdopen", "FileIO", "open_code", "Popen", "check_output", "getoutput",
    "getstatusoutput",
    # log handlers open files by path and mode (RC2-1); stream redirection returns tracebacks
    "FileHandler", "WatchedFileHandler", "RotatingFileHandler", "TimedRotatingFileHandler",
    "BaseRotatingHandler", "StreamHandler", "basicConfig", "handlers", "stream", "setStream",
    "baseFilename", "filemode", "lastResort", "redirect_stderr", "redirect_stdout", "from_file",
    # pytest run inside the process executes docstring code (RC2-1)
    "console_main", "Pytester", "pytester", "testdir", "runpytest", "inline_run", "runpython",
    "pytestconfig", "getfixturevalue", "pluginmanager", "symlink_to", "hardlink_to", "link_to", "rename", "fileConfig",
    "dictConfig", "PurePath", "PosixPath", "WindowsPath", "PurePosixPath", "PureWindowsPath",
})
#: Names allowed only in one literal form (see `_reach_rows`); any other use is refused.
_LITERAL_FORM_NAMES: Final = frozenset({
    "getattr", "setattr", "hasattr", "delattr", "open", "read_text", "read_bytes", "Path", "io",
})
#: Attributes refused unless called on a literal (`format`) or on the `re` module (`compile`; the
#: builtin `compile` is always refused).
_ATTRIBUTE_ONLY_NAMES: Final = frozenset({"format", "compile"})
_ATTR_FUNCTIONS: Final = frozenset({"getattr", "setattr", "hasattr", "delattr"})
_OPEN_KEYWORDS: Final = frozenset({"mode", "encoding", "errors", "newline", "buffering"})
_IO_MEMORY: Final = frozenset({"StringIO", "BytesIO"})
#: Dunder names that are not refused. Every other `__x__` is (fail closed): `__doc__`, `__file__`,
#: `__dict__`, `__spec__`, `__loader__`, `__cached__`, `__code__`, `__globals__`, `__builtins__`,
#: `__import__`, `__getattribute__`, `__traceback__` and whatever a later Python adds.
SAFE_DUNDERS: Final = frozenset(f"__{name}__" for name in (
    "init", "new", "post_init", "name", "qualname", "all", "slots", "main", "future", "version",
    "class", "repr", "str", "eq", "ne", "lt", "le", "gt", "ge", "hash", "bool", "len", "iter",
    "next", "contains", "getitem", "setitem", "delitem", "enter", "exit", "call", "add", "sub",
    "mul", "truediv", "floordiv", "mod", "neg", "pos", "abs", "radd", "rsub", "rmul", "iadd",
    "isub", "imul", "int", "float", "index", "round", "match_args",
))
#: The standard-library modules a change may use, each with the ONLY attributes it may take from
#: them (RC2-1: an allowlist of modules alone let `logging.FileHandler(path, mode="r")` and
#: `pytest.main(["--doctest-modules"])` through). Every other attribute of these modules, every
#: other standard-library module and every unknown module is refused. None of the names below
#: opens or reads a file by path, runs code or hands out a module or source text;
#: `tests/unit/orchestrator/test_v6_h1_closed.py` audits every entry against the real modules
#: (no module objects, no path, mode, stream or code parameters, no reading methods). To extend:
#: add the name here and make that audit pass, or do not add it.
SAFE_MODULES: Final[dict[str, frozenset[str]]] = {name: frozenset(attrs.split()) for name, attrs in {
    "__future__": "annotations",
    "abc": "ABC ABCMeta abstractmethod",
    "base64": "b64encode b64decode urlsafe_b64encode urlsafe_b64decode b32encode b32decode "
              "b16encode b16decode",
    "bisect": "bisect bisect_left bisect_right insort insort_left insort_right",
    "calendar": "monthrange isleap leapdays weekday timegm MONDAY TUESDAY WEDNESDAY THURSDAY "
                "FRIDAY SATURDAY SUNDAY",
    "collections": "Counter OrderedDict defaultdict deque namedtuple ChainMap",
    "collections.abc": "Callable Iterable Iterator Mapping MutableMapping Sequence "
                       "MutableSequence Set MutableSet Generator Hashable Sized Collection "
                       "Container Awaitable Coroutine AsyncIterator AsyncIterable Reversible "
                       "KeysView ValuesView ItemsView",
    "contextlib": "contextmanager suppress closing nullcontext ExitStack",
    "copy": "copy deepcopy",
    "csv": "reader writer DictReader DictWriter QUOTE_ALL QUOTE_MINIMAL QUOTE_NONNUMERIC "
           "QUOTE_NONE Error",
    "dataclasses": "dataclass field replace asdict astuple fields is_dataclass "
                   "FrozenInstanceError KW_ONLY InitVar",
    "datetime": "date datetime time timedelta timezone tzinfo UTC MINYEAR MAXYEAR",
    "decimal": "Decimal Context getcontext localcontext InvalidOperation DivisionByZero "
               "DecimalException Inexact ROUND_HALF_UP ROUND_HALF_EVEN ROUND_HALF_DOWN "
               "ROUND_UP ROUND_DOWN ROUND_CEILING ROUND_FLOOR ROUND_05UP",
    "enum": "Enum IntEnum StrEnum Flag IntFlag auto unique",
    "fractions": "Fraction",
    "functools": "partial partialmethod reduce wraps lru_cache cache cached_property "
                 "total_ordering cmp_to_key",
    "hashlib": "sha256 sha1 sha512 sha384 sha224 md5 blake2b blake2s new pbkdf2_hmac",
    "heapq": "heappush heappop heapify heapreplace heappushpop nlargest nsmallest merge",
    "hmac": "new compare_digest digest",
    "io": "StringIO BytesIO",
    "itertools": "accumulate chain combinations combinations_with_replacement compress count "
                 "cycle dropwhile filterfalse groupby islice pairwise permutations product "
                 "repeat starmap takewhile tee zip_longest",
    "json": "dumps loads JSONDecodeError",
    "logging": "getLogger Logger DEBUG INFO WARNING ERROR CRITICAL NOTSET",
    "math": "ceil floor trunc sqrt isclose fsum prod gcd lcm isfinite isnan isinf log log10 "
            "log2 exp pow copysign fabs comb perm factorial modf hypot inf nan pi e",
    "numbers": "Number Complex Real Rational Integral",
    "operator": "itemgetter add sub mul truediv floordiv mod neg eq ne lt le gt ge and_ or_ "
                "not_ contains getitem index",
    "pathlib": "Path",
    "pytest": "raises mark fixture approx param fail skip xfail warns",
    "random": "random randint randrange choice choices shuffle sample uniform seed Random",
    "re": "compile match fullmatch search sub subn split findall finditer escape Pattern Match "
          "error IGNORECASE MULTILINE DOTALL VERBOSE ASCII I M S X A",
    "secrets": "token_hex token_bytes token_urlsafe compare_digest choice randbelow",
    "statistics": "mean fmean median median_low median_high mode stdev pstdev variance "
                  "pvariance quantiles",
    "string": "ascii_letters ascii_lowercase ascii_uppercase digits hexdigits punctuation "
              "whitespace capwords",
    "textwrap": "dedent indent fill wrap shorten",
    "time": "time time_ns monotonic monotonic_ns perf_counter perf_counter_ns sleep gmtime "
            "localtime strftime mktime struct_time",
    "typing": "Any Callable ClassVar Final Generic Iterable Iterator Literal NamedTuple NewType "
              "Optional Protocol Self Sequence TypeAlias TypeVar TypedDict Union cast overload "
              "TYPE_CHECKING Annotated Mapping MutableMapping Never NoReturn runtime_checkable "
              "final Dict List Set Tuple FrozenSet Type Awaitable Generator Hashable "
              "SupportsFloat SupportsInt Collection",
    "unicodedata": "normalize category combining east_asian_width",
    "uuid": "UUID uuid4 uuid3 uuid5 NAMESPACE_DNS NAMESPACE_URL NAMESPACE_OID",
    "zoneinfo": "ZoneInfo ZoneInfoNotFoundError available_timezones",
}.items()}
#: `pytest` may be used in test files only (RC2-1).
_TEST_ONLY_MODULES: Final = frozenset({"pytest"})
_SAFE_PRIVATE_ATTRIBUTES: Final = frozenset({"_replace", "_asdict", "_fields", "_make"})
_DUNDER: Final = re.compile(r"__\w+__")
_DOTTED: Final = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*")
#: A string that names Python source, compiled code or the repository's git data, or that turns
#: on doctest (which runs the `>>>` code hidden in docstrings).
_SOURCE_PATH_PARTS: Final = (".py", "__pycache__", ".git", "doctest")
#: A path segment of the process's own streams and descriptors (RC3-1): `/proc/self/fd/2`,
#: `/dev/stderr`, `/dev/fd/2`, `/sys/...`. A traceback written there carries source lines with
#: their comments, and a literal `open` could read it back.
_PROCESS_PATH: Final = re.compile(r"(?:^|[/\\])(?:proc|dev|sys|fd)(?:[/\\]|$)")
#: A logged traceback (`.exception`) and a file read may not be in the same change (RC3-1).
_FILE_READ_NAMES: Final = frozenset({"open", "read_text", "read_bytes", "read", "readline",
                                     "readlines"})


def _refused_name(name: str) -> bool:
    if "doctest" in name.lower() or name.startswith("pytest_"):
        return True  # doctest in any form; pytest hooks and `pytest_plugins` (conftest)
    return name in REACH_NAMES or (_DUNDER.fullmatch(name) is not None
                                   and name not in SAFE_DUNDERS)


def _is_test_path(path: str) -> bool:
    parts = path.split("/")
    name = parts[-1]
    return (any(part in ("tests", "test") for part in parts[:-1]) or name.startswith("test_")
            or name.endswith("_test.py") or name == "conftest.py")


def _refused_text(value: str, *, as_attribute: bool = False) -> bool:
    """A string constant that points at source text, or that is exactly a refused (dotted) name."""
    lowered = value.lower()
    if any(part in lowered for part in _SOURCE_PATH_PARTS):
        return True
    if _PROCESS_PATH.search(lowered.strip()) is not None:
        return True
    word = value.strip()
    if _DOTTED.fullmatch(word) is None:
        return False
    return any(_refused_name(part) or (as_attribute and (part in _LITERAL_FORM_NAMES
                                                        or part in _ATTRIBUTE_ONLY_NAMES))
               for part in word.split("."))


def _plain_format(text: str) -> bool:
    """A literal format string whose fields reach only attributes and items named in it, none of
    them refused (`{d.days}` is in the reviewed code; `{0.__doc__}` is refused)."""
    try:
        for _, name, spec, _ in string.Formatter().parse(text):
            if name is not None and any(
                _refused_text(part, as_attribute=True) or part.startswith("_")
                for part in re.split(r"[.\[\]]", name)[1:] if part
            ):
                return False
            if spec and not _plain_format(spec):
                return False
    except ValueError:
        return False
    return True


def _text_constant(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _literal_path_call(node: ast.AST) -> bool:
    """`Path("data.csv")`: one literal argument that is not source text."""
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "Path" and len(node.args) == 1 and not node.keywords):
        return False
    path = _text_constant(node.args[0])
    return path is not None and not _refused_text(path)


def _plain_segment(node: ast.AST) -> bool:
    text = _text_constant(node)
    return (text is not None and text not in ("", ".", "..") and "/" not in text
            and "\\" not in text and not _refused_text(text))


def _tmp_path_expression(node: ast.AST, names: frozenset[str]) -> bool:
    """`tmp_path / "out.csv"` (or a name bound once to it): a file inside the test's own temporary
    directory, named by literals."""
    if isinstance(node, ast.Name):
        return node.id in names
    return (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)
            and _plain_segment(node.right) and _tmp_path_expression(node.left, names))


def _tmp_path_reads(tree: ast.AST) -> set[int]:
    """Test files only: the `id()` of `.read_text` / `.read_bytes` attributes whose receiver is a
    literal-named file under the `tmp_path` fixture. Such a file holds what the test or the code
    under test wrote; copying a source file there needs a refused form (`shutil`, `rename`,
    links, a non-literal `open`). `tmp_path` must be a parameter of the function and never
    assigned; a variable counts when it is assigned exactly once, to such an expression."""
    allowed: set[int] = set()
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        arguments = function.args
        parameters = {a.arg for a in (*arguments.posonlyargs, *arguments.args,
                                      *arguments.kwonlyargs)}
        stores: Counter[str] = Counter()
        for node in ast.walk(function):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store | ast.Del):
                stores[node.id] += 1
            elif isinstance(node, ast.Global | ast.Nonlocal):
                stores.update({name: 2 for name in node.names})
            elif (isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda)
                  and node is not function):
                stores["tmp_path"] += 2  # a nested scope could rebind it: no proof, no allowance
        if "tmp_path" not in parameters or stores["tmp_path"]:
            continue
        names = frozenset({"tmp_path"})
        for node in ast.walk(function):
            if (isinstance(node, ast.Assign) and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)
                    and stores[node.targets[0].id] == 1
                    and node.targets[0].id not in parameters
                    and _tmp_path_expression(node.value, frozenset({"tmp_path"}))):
                names |= {node.targets[0].id}
        for node in ast.walk(function):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("read_text", "read_bytes")
                    and _tmp_path_expression(node.func.value, names)):
                allowed.add(id(node.func))
    return allowed


def _literal_forms(tree: ast.AST, modules: dict[str, str], test_file: bool) -> set[int]:
    """The `id()` of every Name or Attribute node that uses a `_LITERAL_FORM_NAMES` or
    `_ATTRIBUTE_ONLY_NAMES` name in its one allowed, literal form."""
    allowed: set[int] = _tmp_path_reads(tree) if test_file else set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and node.attr == "compile"
                and isinstance(node.value, ast.Name) and modules.get(node.value.id) == "re"):
            allowed.add(id(node))  # re.compile builds a pattern; the builtin compiles code
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id == "io" and node.attr in _IO_MEMORY):
            allowed.add(id(node.value))  # io.StringIO, io.BytesIO: memory only
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else (
            func.attr if isinstance(func, ast.Attribute) else None)
        if name is None:
            continue
        plain = not any(isinstance(arg, ast.Starred) for arg in node.args) and all(
            keyword.arg is not None for keyword in node.keywords)
        if name in _ATTR_FUNCTIONS:
            # getattr(obj, "literal"[, default]): the attribute name is in the reviewed code.
            attribute = _text_constant(node.args[1]) if len(node.args) >= 2 else None
            patch = (test_file and name == "setattr" and isinstance(func, ast.Attribute)
                     and isinstance(func.value, ast.Name) and func.value.id == "monkeypatch")
            keywords_fine = not node.keywords or (
                patch and all(keyword.arg == "raising" for keyword in node.keywords))
            if (plain and keywords_fine and attribute is not None
                    and not _refused_text(attribute, as_attribute=True)):
                allowed.add(id(func))
            # Test files: monkeypatch.setattr("pkg.module.NAME", value). The target is a literal
            # in the reviewed code, none of its parts is a refused name, and the call only
            # writes an attribute for the length of the test.
            target = _text_constant(node.args[0]) if node.args else None
            if (patch and plain and keywords_fine and len(node.args) == 2 and target is not None
                    and _DOTTED.fullmatch(target) is not None and "." in target
                    and not any(part.startswith("_") for part in target.split("."))
                    and not _refused_text(target, as_attribute=True)):
                allowed.add(id(func))
        elif name == "open" and isinstance(func, ast.Name):
            # open("data.csv"[, mode...]): a literal path that is not source text.
            keywords = {keyword.arg: keyword.value for keyword in node.keywords}
            path = _text_constant(node.args[0] if node.args else keywords.pop("file", None))
            if (plain and path is not None and not _refused_text(path)
                    and set(keywords) <= _OPEN_KEYWORDS):
                allowed.add(id(func))
        elif name in ("open", "read_text", "read_bytes") and isinstance(func, ast.Attribute):
            # Path("data.csv").read_text(), .read_bytes(), .open(): the same literal path.
            if (plain and _literal_path_call(func.value)
                    and {keyword.arg for keyword in node.keywords} <= _OPEN_KEYWORDS
                    and (name != "open" or not node.args)):
                # `Path` is allowed only here: a path object that goes anywhere else could be
                # joined, renamed or linked to reach a source file.
                assert isinstance(func.value, ast.Call)
                allowed.update((id(func), id(func.value.func)))
        elif name == "format" and isinstance(func, ast.Attribute):
            # "literal {} {name}".format(...): no field reaches an attribute or an item.
            template = _text_constant(func.value)
            if template is not None and _plain_format(template):
                allowed.add(id(func))
    return allowed


def _safe_module(module: str, test_file: bool) -> bool:
    return module in SAFE_MODULES and (test_file or module not in _TEST_ONLY_MODULES)


def _unaudited_stdlib(module: str, test_file: bool) -> bool:
    """A standard-library module (or `pytest`) that is not in the table for this file."""
    top = module.split(".", 1)[0]
    return ((top in sys.stdlib_module_names or top in _TEST_ONLY_MODULES)
            and not _safe_module(module, test_file))


def _module_bindings(tree: ast.AST) -> tuple[dict[str, str], dict[str, tuple[str, str]]]:
    """Every import of the whole file: names bound to a module (`import a.b` binds `a`,
    `import a.b as x` binds `x` to `a.b`) and names bound to a member (`from m import n as x`)."""
    modules: dict[str, str] = {}
    members: dict[str, tuple[str, str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    modules[alias.asname] = alias.name
                else:
                    modules[alias.name.split(".", 1)[0]] = alias.name.split(".", 1)[0]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            for alias in node.names:
                members[alias.asname or alias.name] = (node.module, alias.name)
    return modules, members


def _import_refused(node: ast.Import | ast.ImportFrom, local: frozenset[str],
                    test_file: bool) -> bool:
    if any(alias.name == "*" for alias in node.names):
        return True
    for alias in node.names:
        parts = [*alias.name.split("."), *([alias.asname] if alias.asname else [])]
        if any(part in _LITERAL_FORM_NAMES - {"Path", "io"} or part in _ATTRIBUTE_ONLY_NAMES
               for part in parts):
            return True  # `from x import open as o`: an alias of a literal-form name
    if isinstance(node, ast.ImportFrom):
        if node.level:
            return False
        module = node.module or ""
        if _safe_module(module, test_file):
            # only the audited names of an audited module
            return any(alias.name not in SAFE_MODULES[module] for alias in node.names)
        modules = [module]
    else:
        if any(alias.name == "io" and alias.asname for alias in node.names):
            return True  # `import io as x` would hide `x.open`
        modules = [alias.name for alias in node.names]
    for module in modules:
        if _safe_module(module, test_file):
            continue
        top = module.split(".", 1)[0]
        if top in local and top not in sys.stdlib_module_names and top not in _TEST_ONLY_MODULES:
            continue
        return True
    return False


def _module_uses(tree: ast.AST, test_file: bool) -> list[ast.AST]:
    """Every use of an imported standard-library name that the table does not allow, wherever
    the import stands (it may be an unchanged line): a module used as a value, an attribute of a
    module that is not in `SAFE_MODULES`, a member imported from one, any use of a module that
    is not audited."""
    modules, members = _module_bindings(tree)
    resolved: dict[int, str] = {}  # id of a Name or Attribute node -> the module it denotes
    bad: list[ast.AST] = []
    attribute_values = {id(node.value) for node in ast.walk(tree)
                        if isinstance(node, ast.Attribute)}

    def resolve(node: ast.AST) -> str | None:
        if id(node) in resolved:
            return resolved[id(node)]
        module: str | None = None
        if isinstance(node, ast.Name):
            module = modules.get(node.id)
        elif isinstance(node, ast.Attribute):
            owner = resolve(node.value)
            if owner is not None and f"{owner}.{node.attr}" in SAFE_MODULES:
                module = f"{owner}.{node.attr}"
        if module is not None:
            resolved[id(node)] = module
        return module

    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if node.id in modules:
                module = modules[node.id]
                if _unaudited_stdlib(module, test_file) or (
                        _safe_module(module, test_file) and id(node) not in attribute_values):
                    bad.append(node)
            elif node.id in members:
                module, name = members[node.id]
                if _unaudited_stdlib(module, test_file) or (
                        _safe_module(module, test_file) and name not in SAFE_MODULES[module]):
                    bad.append(node)
        elif isinstance(node, ast.Attribute):
            owner = resolve(node.value)
            if owner is None or not _safe_module(owner, test_file):
                continue
            if resolve(node) is not None:
                if id(node) not in attribute_values:
                    bad.append(node)  # an audited submodule used as a value
            elif node.attr not in SAFE_MODULES[owner]:
                bad.append(node)
    return bad


def _statement_spans(tree: ast.AST, line_count: int) -> list[tuple[int, int]]:
    """Per 0-based row: the rows of the statement it belongs to (for a compound statement, its
    header). A change to one row of a statement can change what any other row of it reaches, such
    as the argument of an unchanged `eval(`."""
    spans = [(row, row) for row in range(line_count)]
    for node in ast.walk(tree):  # breadth first: an inner statement overwrites an outer header
        if not isinstance(node, ast.stmt):
            continue
        first, last = node.lineno - 1, (node.end_lineno or node.lineno) - 1
        inner: list[int] = []
        for name in ("body", "orelse", "finalbody", "handlers"):
            inner.extend(child.lineno - 1 for child in getattr(node, name, ()) or ())
        inner.extend(case.pattern.lineno - 1 for case in getattr(node, "cases", ()) or ())
        if inner:
            last = max(first, min(inner) - 1)
        for row in range(first, min(last, line_count - 1) + 1):
            spans[row] = (first, last)
    return spans


def _reach_rows(tree: ast.AST, tokens: Sequence[tokenize.TokenInfo], line_count: int,
                local: frozenset[str], test_file: bool = False) -> frozenset[int]:
    """H1, closed by construction: the 0-based rows of every statement through which code could
    reach source text (comments, docstrings) or a computed attribute at runtime. `build_views`
    refuses a change that adds or changes any of these rows (`source_text_read_at_runtime`).

    V6a never sees comments and docstrings, so a fixed identity (T-17) may not be readable from
    them. A list of known readers (`SOURCE_READ_NAMES`) was bypassed eight ways (P3-06ar R1), so
    this check refuses classes, and what it does not know is refused:

    - any NAME token in `REACH_NAMES`, in any position (name, attribute, alias, keyword), so an
      alias (`g = getattr`, `from inspect import getsource as s`) is refused where it is made;
    - any dunder name outside `SAFE_DUNDERS`;
    - `getattr`, `setattr`, `hasattr`, `delattr`, `open`, `Path`, `read_text`, `read_bytes`,
      `io` and `.format` in any form but the literal one (`getattr(x, "name")`, `open("a.csv")`,
      `Path("a.csv").read_text()`, `io.StringIO`, `"{} {n}".format(...)`): the attribute name, the path or the
      format string is a string literal in the reviewed code, and is not a refused name, a
      `.py`/`.pyc`/`__pycache__`/`.git` path or a field with `.` or `[`;
    - any string constant that contains such a path or `doctest`, or is exactly a refused
      (dotted) name; any name with `doctest` in it or that starts with `pytest_`;
    - any import outside `SAFE_MODULES`, relative imports and the change's own packages
      (`local`), and every `import *`; `pytest` outside test files;
    - any attribute of a `SAFE_MODULES` module that its entry does not list, and any use of such
      a module as a value, wherever the import stands (`logging.FileHandler`, `pytest.main`,
      `dataclasses.sys`; RC2-1);
    - the keywords `mode` and `filemode` outside the literal `open` forms;
    - any private attribute (`x._name`) of something other than `self` or `cls`, because modules
      keep their own imports there (`collections._sys`). Allowed: `other._name` when the file
      stores `self._name` and `other` is a plain name that no import binds.

    Re-allowed after RC2-3, each because it reaches no source text: `logger.exception(...)` (no
    handler, stream redirection or `sys` can be made in changed code, so the traceback only goes
    where it already went; RC3-1: and it cannot be read back from there, because a change with
    both `.exception` and a file read is refused, and so is any string naming a `proc`, `dev`,
    `sys` or `fd` path segment); literal attribute fields in a literal format string (`"{d.days}"`);
    `re.compile`; and in test files only `monkeypatch.setattr("pkg.mod.NAME", value)` with a
    literal target and `read_text`/`read_bytes` on a literal-named file under `tmp_path`.
    Still refused on purpose: a computed attribute name (`getattr(obj, name)`), and `os` in any
    form (its pure `os.path` part cannot be told apart from the rest by name alone).

    A row counts with its whole statement (`_statement_spans`). Code that does not parse never
    gets here: `_strip` refuses it as `untokenisable`.

    Known limit, reported and not hidden: a reflective or file-reading helper that already exists
    in unchanged code (this file or another) and is called with plain arguments is not seen here;
    V6a and POL-09 still review that call.
    """
    spans = _statement_spans(tree, line_count)
    rows: set[int] = set()

    def refuse(first_line: int, last_line: int | None = None) -> None:
        for line in range(first_line, (last_line or first_line) + 1):
            if 0 < line <= line_count:
                begin, end = spans[line - 1]
                rows.update(range(begin, end + 1))

    for tok in tokens:
        if tok.type == tokenize.NAME and _refused_name(tok.string):
            refuse(tok.start[0])
    modules, _ = _module_bindings(tree)
    allowed = _literal_forms(tree, modules, test_file)
    own_private = {node.attr for node in ast.walk(tree)
                   if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store)
                   and isinstance(node.value, ast.Name) and node.value.id == "self"}
    for node in _module_uses(tree, test_file):
        refuse(node.lineno, node.end_lineno)
    docstrings = {id(node.value) for node in ast.walk(tree)
                  if _is_string_statement(node) and isinstance(node, ast.Expr)}
    for node in ast.walk(tree):
        bad = False
        if isinstance(node, ast.Name):
            bad = node.id == "compile" or (node.id in _LITERAL_FORM_NAMES
                                           and id(node) not in allowed)
        elif isinstance(node, ast.Attribute):
            attr = node.attr
            if attr in _LITERAL_FORM_NAMES or attr in _ATTRIBUTE_ONLY_NAMES:
                bad = id(node) not in allowed
            elif attr.startswith("_") and not _DUNDER.fullmatch(attr):
                owner = node.value
                bad = attr not in _SAFE_PRIVATE_ATTRIBUTES and not (
                    isinstance(owner, ast.Name) and (
                        owner.id in ("self", "cls")
                        or (attr in own_private and owner.id not in modules
                            and owner.id not in SAFE_MODULES)))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            bad = id(node) not in docstrings and _refused_text(node.value)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            bad = _import_refused(node, local, test_file)
        elif isinstance(node, ast.MatchClass):
            bad = any(name in _LITERAL_FORM_NAMES or name in _ATTRIBUTE_ONLY_NAMES
                      or name.startswith("_") for name in node.kwd_attrs)
        elif isinstance(node, ast.keyword | ast.arg):
            bad = node.arg in _LITERAL_FORM_NAMES - {"io"}
        elif isinstance(node, ast.Call):
            # `mode=` belongs to the literal `open` forms only (RC2-1: FileHandler(mode="r")).
            bad = id(node.func) not in allowed and any(
                keyword.arg in ("mode", "filemode") for keyword in node.keywords)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            if node.name in _LITERAL_FORM_NAMES | {"compile"}:  # shadows a literal-form name
                refuse(node.lineno)
        if bad:
            refuse(node.lineno, node.end_lineno)
    return frozenset(rows)


def _traceback_and_read_rows(tree: ast.AST, line_count: int
                             ) -> tuple[frozenset[int], frozenset[int]]:
    """RC3-1: the rows of statements that log a traceback (`x.exception(...)`) and the rows of
    statements that read a file in any allowed form (`open`, `read_text`, `read_bytes`, `read`,
    `readline`, `readlines`). A traceback prints source lines with their trailing comments to
    stderr or to a log file that unchanged code configured, and a literal `open` of that file
    would read them back. `build_views` refuses a change that adds or changes both, in any of its
    files. The other traceback forms (`exc_info`, `stack_info`, `traceback`) are always refused."""
    spans = _statement_spans(tree, line_count)
    logged: set[int] = set()
    read: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            target = logged if node.attr == "exception" else (
                read if node.attr in _FILE_READ_NAMES else None)
        elif isinstance(node, ast.Name):
            target = read if node.id == "open" else None
        else:
            target = None
        if target is None:
            continue
        for line in range(node.lineno, (node.end_lineno or node.lineno) + 1):
            if 0 < line <= line_count:
                begin, end = spans[line - 1]
                target.update(range(begin, end + 1))
    return frozenset(logged), frozenset(read)


#: Token types that carry no content for the per-line signature (structure only).
_STRUCTURE_TOKENS: Final = frozenset({
    tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.COMMENT,
    tokenize.ENDMARKER,
})

#: A string token's prefix letters and opening quotes, such as `rb"""` (M3).
_STRING_OPENING: Final = re.compile(r"[A-Za-z]*(?:\"\"\"|'''|\"|')")

Signature = tuple[str | None, tuple[str, str] | None, tuple[tuple[str, str], ...]]


@dataclass
class _Stripped:
    lines: list[str]
    #: Per line: the code without comments and docstrings, or None when only removed text was there.
    code: list[str | None]
    #: Per line: how the line is read, for the check of unchanged lines outside the hunks: the
    #: stripped text, the kind of the multi-line token the line lies in, and the tokens that start
    #: on it (M3: a string prefix change makes unchanged lines read differently).
    signature: list[Signature]
    removed: list[_Removed] = field(default_factory=list)
    #: Per line: the NAME tokens that start on it (M5).
    names: dict[int, list[str]] = field(default_factory=dict)
    #: Runtime reads of source text, counted (H1).
    source_reads: Counter[str] = field(default_factory=Counter)
    #: Rows of statements that could reach source text or a computed attribute (P3-06a-H1).
    reach_rows: frozenset[int] = frozenset()
    #: Rows that log a traceback and rows that read a file (RC3-1), and whether the change adds
    #: or changes one of each (set by `_file_views`).
    traceback_rows: frozenset[int] = frozenset()
    read_rows: frozenset[int] = frozenset()
    changed_traceback: bool = False
    changed_read: bool = False


def _lines(text: str) -> list[str]:
    # The tokenizer's own line numbering: `\n`, `\r\n` and `\r` end a line, nothing else.
    normalised = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalised.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _decode(data: bytes, index: int) -> str:
    if len(data) > MAX_FILE_CHARS * 4:
        raise ViewUnavailable("file_too_large", index)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ViewUnavailable("not_utf8", index) from None
    try:
        # M4: Python decodes a file by its PEP 263 declaration; anything but UTF-8 is refused.
        # F-31: the compiler ends a line at a bare carriage return too, `detect_encoding` only
        # at a line feed, so the declaration is looked for with every line end as a line feed.
        unix = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        declared, _ = tokenize.detect_encoding(io.BytesIO(unix).readline)
        if codecs.lookup(declared).name not in ("utf-8", "utf-8-sig"):
            raise ViewUnavailable("non_utf8_coding_declaration", index)
    except (SyntaxError, LookupError):
        raise ViewUnavailable("untokenisable", index) from None
    if len(text) > MAX_FILE_CHARS:
        raise ViewUnavailable("file_too_large", index)
    if text.startswith("﻿"):
        text = text[1:]
    return text


def _is_string_statement(node: ast.AST) -> bool:
    """L-E20: an expression statement that is only a string constant."""
    if not isinstance(node, ast.Expr):
        return False
    value = node.value
    if isinstance(value, ast.Constant):
        return isinstance(value.value, str | bytes)
    if isinstance(value, ast.JoinedStr):
        # An f-string without replacement fields is a constant string too.
        return all(isinstance(part, ast.Constant) for part in value.values)
    return False


def _source_reads(tree: ast.AST) -> Counter[str]:
    """H1: every way the module could read its own source text at runtime, counted."""
    found: Counter[str] = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in SOURCE_READ_NAMES:
            found[node.id] += 1
        elif isinstance(node, ast.Attribute):
            if node.attr in SOURCE_READ_NAMES:
                found[node.attr] += 1
            if (node.attr == "resources" and isinstance(node.value, ast.Name)
                    and node.value.id == "importlib"):
                found["importlib.resources"] += 1
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value in SOURCE_READ_NAMES:
                found[node.value] += 1
        elif isinstance(node, ast.alias):
            parts = [*node.name.split("."), *([node.asname] if node.asname else [])]
            found.update(part for part in parts if part in SOURCE_READ_NAMES)
            if node.name == "importlib.resources":
                found["importlib.resources"] += 1
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.update(part for part in node.module.split(".") if part in SOURCE_READ_NAMES)
            if node.module == "importlib.resources" or (
                node.module == "importlib" and any(a.name == "resources" for a in node.names)
            ):
                found["importlib.resources"] += 1
    return found


def _char_col(line: str, byte_col: int) -> int:
    return len(line.encode("utf-8")[:byte_col].decode("utf-8", "ignore"))


def _strip(text: str, index: int, local: frozenset[str] = frozenset(),
           test_file: bool = False) -> _Stripped:
    if "\x00" in text:
        raise ViewUnavailable("untokenisable", index)
    lines = _lines(text)
    if len(lines) > MAX_FILE_LINES:
        raise ViewUnavailable("file_too_large", index)
    source = "\n".join(lines) + ("\n" if lines else "")
    try:
        tree = ast.parse(source)
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (SyntaxError, ValueError, RecursionError, MemoryError, OverflowError,
            tokenize.TokenError):
        raise ViewUnavailable("untokenisable", index) from None
    # Spans to remove, per line: (start column, end column), end None = to the end of the line.
    spans: dict[int, list[tuple[int, int | None]]] = {}
    removed: list[_Removed] = []
    for node in ast.walk(tree):
        if not _is_string_statement(node):
            continue
        assert isinstance(node, ast.Expr)
        first, last = node.lineno - 1, (node.end_lineno or node.lineno) - 1
        start_col = _char_col(lines[first], node.col_offset)
        end_col = _char_col(lines[last], node.end_col_offset or 0)
        for row in range(first, last + 1):
            begin = start_col if row == first else 0
            end = end_col if row == last else None
            spans.setdefault(row, []).append((begin, end))
        removed.append(_Removed("docstring", first, last,
                                ast.get_source_segment(source, node) or ""))
    inside: dict[int, tuple[str, str]] = {}
    starts: dict[int, list[tuple[str, str]]] = {}
    names: dict[int, list[str]] = {}
    for tok in tokens:
        row = tok.start[0] - 1
        if tok.type == tokenize.COMMENT:
            spans.setdefault(row, []).append((tok.start[1], tok.end[1]))
            removed.append(_Removed("comment", row, row, tok.string))
            continue
        if tok.type in _STRUCTURE_TOKENS:
            continue
        kind = tokenize.tok_name[tok.type]
        first_line = tok.string.split("\n", 1)[0]
        starts.setdefault(row, []).append((kind, first_line))
        if tok.type == tokenize.NAME:
            names.setdefault(row, []).append(tok.string)
        if tok.end[0] > tok.start[0]:
            # A token over several lines (a string or an f-string part): its later lines are
            # read as that token's content, whatever their text; the kind and the opening
            # (prefix and quotes) say how (M3).
            opening = ""
            if tok.type == tokenize.STRING:
                found = _STRING_OPENING.match(first_line)
                opening = found.group() if found else first_line[:1]
            for later in range(tok.start[0], tok.end[0]):
                inside[later] = (kind, opening)
    code: list[str | None] = []
    signature: list[Signature] = []
    for row, line in enumerate(lines):
        row_spans = spans.get(row)
        if not row_spans:
            code.append(line)
        else:
            keep = [True] * len(line)
            for begin, end in row_spans:
                for col in range(begin, len(line) if end is None else min(end, len(line))):
                    keep[col] = False
            stripped = "".join(ch for ch, kept in zip(line, keep, strict=True) if kept).rstrip()
            code.append(stripped if stripped.strip() else None)
        signature.append((code[-1], inside.get(row), tuple(starts.get(row, ()))))
    removed.sort(key=lambda r: (r.start, r.kind))
    traceback_rows, read_rows = _traceback_and_read_rows(tree, len(lines))
    return _Stripped(lines=lines, code=code, signature=signature, removed=removed, names=names,
                     source_reads=_source_reads(tree),
                     reach_rows=_reach_rows(tree, tokens, len(lines), local, test_file),
                     traceback_rows=traceback_rows, read_rows=read_rows)


# --- The diff and the views ----------------------------------------------------------------------


def _is_python(path: str) -> bool:
    return path.endswith(".py")


def build_views(files: Sequence[FileText]) -> V6Views:
    """Both views for the evidence paths, in the order given (the numbered file list)."""
    hunks: list[Hunk] = []
    comments: list[CommentItem] = []
    changed_traceback = changed_read = False
    # The change's own packages and modules, which it may import (P3-06a-H1).
    local = frozenset(part.removesuffix(".py") for item in files for part in item.path.split("/"))
    for index, item in enumerate(files, start=1):
        if not _is_python(item.path):
            raise ViewUnavailable("not_python", index)
        if item.new is None:
            raise ViewUnavailable("missing_at_evidence_tree", index)
        base = _strip(_decode(item.base, index), index) if item.base is not None else _strip("", index)
        new = _strip(_decode(item.new, index), index, local, _is_test_path(item.path))
        if new.source_reads - base.source_reads:
            # H1: the change adds a runtime read of source text, so comments or docstrings that
            # V6a does not see could be data the code uses (T-17).
            raise ViewUnavailable("source_text_read_at_runtime", index)
        file_hunks, file_comments = _file_views(index, base, new)
        changed_traceback = changed_traceback or new.changed_traceback
        changed_read = changed_read or new.changed_read
        if changed_traceback and changed_read:
            # RC3-1: the change logs a traceback and reads a file; the file could be where the
            # traceback, with its source lines and comments, was written.
            raise ViewUnavailable("source_text_read_at_runtime", index)
        hunks.extend(file_hunks)
        comments.extend(file_comments)
    views = V6Views(files=tuple(f.path for f in files), hunks=tuple(hunks),
                    comments=tuple(comments))
    # M2: both views are rendered here, so a view over the cap fails before any model call.
    views.code_view_text()
    views.comments_view_text()
    return views


def _file_views(index: int, base: _Stripped, new: _Stripped
                ) -> tuple[list[Hunk], list[CommentItem]]:
    matcher = difflib.SequenceMatcher(None, base.lines, new.lines, autojunk=False)
    # A copy first: `get_grouped_opcodes` trims the leading and trailing `equal` entries of the
    # matcher's cached opcode list in place, which would hide those lines from the check below.
    opcodes = [tuple(op) for op in matcher.get_opcodes()]
    groups = list(matcher.get_grouped_opcodes(CONTEXT_LINES))
    if groups == [[("equal", 0, 0, 0, 0)]] or not any(
        tag != "equal" for group in groups for tag, *_ in group
    ):
        groups = []
    covered: set[int] = set()
    for group in groups:
        covered.update(range(group[0][1], group[-1][2]))
    # L-E20: a change may not alter how unchanged lines outside its hunks are read.
    for tag, i1, i2, j1, _j2 in opcodes:
        if tag != "equal":
            continue
        for k in range(i2 - i1):
            if i1 + k not in covered and base.signature[i1 + k] != new.signature[j1 + k]:
                raise ViewUnavailable("meaning_changed_outside_hunks", index)
    hunks: list[Hunk] = []
    comments: list[CommentItem] = []
    shown_docstrings: set[int] = set()
    for number, group in enumerate(groups, start=1):
        hunk_id = f"f{index}/h{number}"
        i1, i2 = group[0][1], group[-1][2]
        j1, j2 = group[0][3], group[-1][4]
        minus_rows = {i for tag, a1, a2, _b1, _b2 in group if tag in ("replace", "delete")
                      for i in range(a1, a2)}
        plus_rows = {j for tag, _a1, _a2, b1, b2 in group if tag in ("replace", "insert")
                     for j in range(b1, b2)}
        new.changed_traceback = new.changed_traceback or bool(plus_rows & new.traceback_rows)
        new.changed_read = new.changed_read or bool(plus_rows & new.read_rows)
        if plus_rows & new.reach_rows:
            # H1, closed by construction: an added or changed statement could reach source text
            # or a computed attribute at runtime (see `_reach_rows`).
            raise ViewUnavailable("source_text_read_at_runtime", index)
        for row in plus_rows:
            if any(unicodedata.normalize("NFKC", name) != name for name in new.names.get(row, ())):
                # M5: Python reads the NFKC form, so the name shown is not the name that runs.
                raise ViewUnavailable("non_nfkc_identifier", index)
        hunks.append(Hunk(
            hunk_id=hunk_id,
            base_start=i1 + 1 if i2 > i1 else i1,
            base_len=i2 - i1,
            new_start=j1 + 1 if j2 > j1 else j1,
            new_len=j2 - j1,
            code_lines=_code_lines(base, new, i1, i2, j1, j2),
        ))
        comments.extend(_comment_items(hunk_id, base, new, minus_rows, plus_rows,
                                       shown_docstrings))
    return hunks, comments


def _code_lines(base: _Stripped, new: _Stripped, i1: int, i2: int, j1: int, j2: int
                ) -> tuple[str, ...]:
    """V6a's lines for one hunk: the stripped versions of its line ranges, diffed."""
    old = [text for text in base.code[i1:i2] if text is not None]
    cur = [text for text in new.code[j1:j2] if text is not None]
    out: list[str] = []
    for tag, a1, a2, b1, b2 in difflib.SequenceMatcher(None, old, cur, autojunk=False).get_opcodes():
        if tag == "equal":
            out.extend(f" {line}" for line in old[a1:a2])
            continue
        out.extend(f"-{line}" for line in old[a1:a2])
        out.extend(f"+{line}" for line in cur[b1:b2])
    return tuple(out)


def _comment_items(hunk_id: str, base: _Stripped, new: _Stripped, minus_rows: set[int],
                   plus_rows: set[int], shown_docstrings: set[int]) -> list[CommentItem]:
    """The new side's comments and docstrings on changed lines, less those the base side of the
    same hunk already had with the same text (unchanged ones and removed ones never appear)."""
    old_texts = Counter(
        r.text for r in base.removed
        if any(row in minus_rows for row in range(r.start, r.end + 1))
    )
    items: list[CommentItem] = []
    for position, r in enumerate(new.removed):
        if not any(row in plus_rows for row in range(r.start, r.end + 1)):
            continue
        if r.kind == "docstring":
            if position in shown_docstrings:
                continue
            shown_docstrings.add(position)
        if old_texts[r.text] > 0:
            old_texts[r.text] -= 1
            continue
        items.append(CommentItem(hunk_id=hunk_id, kind=r.kind, new_start=r.start + 1,
                                 new_end=r.end + 1, text=r.text))
    return items
