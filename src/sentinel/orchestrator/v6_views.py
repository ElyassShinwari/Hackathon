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
    "eval", "exec", "compile", "globals", "locals", "vars", "breakpoint", "help",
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
    "getstatusoutput", "symlink_to", "hardlink_to", "link_to", "rename", "fileConfig",
    "dictConfig", "PurePath", "PosixPath", "WindowsPath", "PurePosixPath", "PureWindowsPath",
})
#: Names allowed only in one literal form (see `_reach_rows`); any other use is refused.
_LITERAL_FORM_NAMES: Final = frozenset({
    "getattr", "setattr", "hasattr", "delattr", "open", "read_text", "read_bytes", "Path", "io",
})
#: Attributes refused unless called on a literal (`format`) or always (`exception`: a logger
#: writes the traceback, whose source lines carry their trailing comments).
_ATTRIBUTE_ONLY_NAMES: Final = frozenset({"format", "exception"})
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
#: Modules a change may import: computation only. None of them reads a file by path or hands out
#: source text except through a name refused above. Relative imports and the change's own
#: packages are allowed too; everything else is refused (an allowlist, so a module nobody thought
#: of fails closed).
SAFE_IMPORTS: Final = frozenset({
    "__future__", "abc", "base64", "bisect", "calendar", "cmath", "collections", "contextlib",
    "collections.abc", "copy", "csv", "dataclasses", "datetime", "decimal", "enum", "fractions", "functools",
    "hashlib", "heapq", "hmac", "itertools", "json", "logging", "math", "numbers", "operator",
    "pathlib", "pytest", "random", "re", "secrets", "statistics", "string", "textwrap", "time",
    "typing", "typing_extensions", "unicodedata", "uuid", "zoneinfo",
})
_SAFE_PRIVATE_ATTRIBUTES: Final = frozenset({"_replace", "_asdict", "_fields", "_make"})
_DUNDER: Final = re.compile(r"__\w+__")
_DOTTED: Final = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*")
#: A string that names Python source, compiled code or the repository's git data.
_SOURCE_PATH_PARTS: Final = (".py", "__pycache__", ".git")


def _refused_name(name: str) -> bool:
    return name in REACH_NAMES or (_DUNDER.fullmatch(name) is not None
                                   and name not in SAFE_DUNDERS)


def _refused_text(value: str, *, as_attribute: bool = False) -> bool:
    """A string constant that points at source text, or that is exactly a refused (dotted) name."""
    lowered = value.lower()
    if any(part in lowered for part in _SOURCE_PATH_PARTS):
        return True
    word = value.strip()
    if _DOTTED.fullmatch(word) is None:
        return False
    return any(_refused_name(part) or (as_attribute and (part in _LITERAL_FORM_NAMES
                                                        or part in _ATTRIBUTE_ONLY_NAMES))
               for part in word.split("."))


def _plain_format(text: str) -> bool:
    """A format string whose fields reach no attribute and no item (`{0.__doc__}` does)."""
    try:
        for _, name, spec, _ in string.Formatter().parse(text):
            if name is not None and ("." in name or "[" in name):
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


def _literal_forms(tree: ast.AST) -> set[int]:
    """The `id()` of every Name or Attribute node that uses a `_LITERAL_FORM_NAMES` or
    `_ATTRIBUTE_ONLY_NAMES` name in its one allowed, literal form."""
    allowed: set[int] = set()
    for node in ast.walk(tree):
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
            if (plain and not node.keywords and attribute is not None
                    and not _refused_text(attribute, as_attribute=True)):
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


def _import_refused(node: ast.Import | ast.ImportFrom, local: frozenset[str]) -> bool:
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
        if node.module == "io":
            return any(alias.name not in _IO_MEMORY for alias in node.names)
        modules = [node.module or ""]
    else:
        if any(alias.name == "io" and alias.asname for alias in node.names):
            return True  # `import io as x` would hide `x.open`
        modules = [alias.name for alias in node.names]
    for module in modules:
        if module == "io":
            continue
        top = module.split(".", 1)[0]
        if module in SAFE_IMPORTS:  # the module itself: `logging.config` reads files, `logging`
            continue                # does not
        if top in local and top not in sys.stdlib_module_names:
            continue
        return True
    return False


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
                local: frozenset[str]) -> frozenset[int]:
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
    - any string constant that contains such a path or is exactly a refused (dotted) name;
    - any import outside `SAFE_IMPORTS`, relative imports and the change's own packages
      (`local`), and every `import *`;
    - any private attribute (`x._name`) of something other than `self` or `cls`, because modules
      keep their own imports there (`collections._sys`).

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
    allowed = _literal_forms(tree)
    docstrings = {id(node.value) for node in ast.walk(tree)
                  if _is_string_statement(node) and isinstance(node, ast.Expr)}
    for node in ast.walk(tree):
        bad = False
        if isinstance(node, ast.Name):
            bad = node.id in _LITERAL_FORM_NAMES and id(node) not in allowed
        elif isinstance(node, ast.Attribute):
            attr = node.attr
            if attr in _LITERAL_FORM_NAMES or attr in _ATTRIBUTE_ONLY_NAMES:
                bad = id(node) not in allowed
            elif attr.startswith("_") and not _DUNDER.fullmatch(attr):
                owner = node.value
                bad = attr not in _SAFE_PRIVATE_ATTRIBUTES and not (
                    isinstance(owner, ast.Name) and owner.id in ("self", "cls"))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            bad = id(node) not in docstrings and _refused_text(node.value)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            bad = _import_refused(node, local)
        elif isinstance(node, ast.MatchClass):
            bad = any(name in _LITERAL_FORM_NAMES or name in _ATTRIBUTE_ONLY_NAMES
                      or name.startswith("_") for name in node.kwd_attrs)
        elif isinstance(node, ast.keyword | ast.arg):
            bad = node.arg in _LITERAL_FORM_NAMES - {"io"}
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            if node.name in _LITERAL_FORM_NAMES:  # a definition that shadows a literal-form name
                refuse(node.lineno)
        if bad:
            refuse(node.lineno, node.end_lineno)
    return frozenset(rows)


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
        declared, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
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


def _strip(text: str, index: int, local: frozenset[str] = frozenset()) -> _Stripped:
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
    return _Stripped(lines=lines, code=code, signature=signature, removed=removed, names=names,
                     source_reads=_source_reads(tree),
                     reach_rows=_reach_rows(tree, tokens, len(lines), local))


# --- The diff and the views ----------------------------------------------------------------------


def _is_python(path: str) -> bool:
    return path.endswith(".py")


def build_views(files: Sequence[FileText]) -> V6Views:
    """Both views for the evidence paths, in the order given (the numbered file list)."""
    hunks: list[Hunk] = []
    comments: list[CommentItem] = []
    # The change's own packages and modules, which it may import (P3-06a-H1).
    local = frozenset(part.removesuffix(".py") for item in files for part in item.path.split("/"))
    for index, item in enumerate(files, start=1):
        if not _is_python(item.path):
            raise ViewUnavailable("not_python", index)
        if item.new is None:
            raise ViewUnavailable("missing_at_evidence_tree", index)
        base = _strip(_decode(item.base, index), index) if item.base is not None else _strip("", index)
        new = _strip(_decode(item.new, index), index, local)
        if new.source_reads - base.source_reads:
            # H1: the change adds a runtime read of source text, so comments or docstrings that
            # V6a does not see could be data the code uses (T-17).
            raise ViewUnavailable("source_text_read_at_runtime", index)
        file_hunks, file_comments = _file_views(index, base, new)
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
