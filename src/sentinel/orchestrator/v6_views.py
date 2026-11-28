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
"""

from __future__ import annotations

import ast
import codecs
import difflib
import io
import re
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


def _strip(text: str, index: int) -> _Stripped:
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
                     source_reads=_source_reads(tree))


# --- The diff and the views ----------------------------------------------------------------------


def _is_python(path: str) -> bool:
    return path.endswith(".py")


def build_views(files: Sequence[FileText]) -> V6Views:
    """Both views for the evidence paths, in the order given (the numbered file list)."""
    hunks: list[Hunk] = []
    comments: list[CommentItem] = []
    for index, item in enumerate(files, start=1):
        if not _is_python(item.path):
            raise ViewUnavailable("not_python", index)
        if item.new is None:
            raise ViewUnavailable("missing_at_evidence_tree", index)
        base = _strip(_decode(item.base, index), index) if item.base is not None else _strip("", index)
        new = _strip(_decode(item.new, index), index)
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
