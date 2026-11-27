# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The tree materialiser: a git tree becomes a plain directory with exactly its blob bytes and
file modes, or nothing (P2-05b).

Sources: 03 §8 Worktree; 04 POL-02, TH-08; 13 §2 L24, L66; 14 §2 L123; REG T-02, T-12, T-19;
brief A P2-05b item 5 "Materialisation".

Two steps:

1. `plan_tree` reads the tree objects themselves (raw, through `cat-file --batch` of
   `sentinel.hostgit`) and checks every entry before anything is written. Refused, with a typed
   error and a recorded reason (L123): symlinks, submodule links, any other mode than a regular
   or executable file or a directory; an empty, `.` or `..` name; a name containing `/`; any
   `.git` entry, compared case-insensitively and in its HFS and NTFS spellings (L24 matching
   rule); any directory shaped like a git directory (`HEAD` beside `objects`, `refs`,
   `commondir` or `config`), which git's discovery would take for a repository and whose
   `config` could run a program on the host when someone runs git in a kept worktree
   (P2-12b R1b-01; REG T-02; L130); names that are not UTF-8 or hold control characters;
   duplicate names; trees deeper, larger or with more entries than the caps.
2. `write_plan` writes the files through directory descriptors, never following a link
   (`O_NOFOLLOW`, `O_DIRECTORY`, `O_EXCL`): the POL-02 rules applied to the writer. It writes the
   blob bytes as git stores them: no `.gitattributes` conversion, no `export-ignore` or
   `export-subst` (so no `git archive`), no smudge filter. Files are 0644 or 0755 and
   directories 0755: readable by the sandbox user, writable only by SENTINEL's own user. The
   cap on materialised bytes (REG T-19) is checked before each file is written.

The run's cancellation token is checked between batches; a set token stops the step and nothing
more is created (03 §3.2 "Races"). Results are facts: a plan, or a typed error.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from sentinel.hostgit import GitObject, GitOutputLimit, HostGit, HostGitError

if TYPE_CHECKING:
    from sentinel.domain.run import CancellationToken

__all__ = [
    "DIR_MODE",
    "MAX_TREE_DEPTH",
    "MAX_TREE_ENTRIES",
    "PlannedFile",
    "TreePlan",
    "TreeRefused",
    "WorktreeCancelled",
    "WorktreeError",
    "is_dot_git",
    "looks_like_git_dir",
    "plan_tree",
    "write_plan",
]

#: Tree-entry modes, as git writes them in tree objects.
_MODE_TREE: Final = b"40000"
_MODE_SYMLINK: Final = b"120000"
_MODE_GITLINK: Final = b"160000"
#: The two blob modes a worktree may hold, and the file mode each gets.
FILE_MODES: Final = {b"100644": 0o644, b"100755": 0o755}
DIR_MODE: Final = 0o755
#: Caps without a plan figure: proposals, fixed in code (REG T-19).
MAX_TREE_ENTRIES: Final = 100_000
MAX_TREE_DEPTH: Final = 64
_NAME_MAX: Final = 255
_PATH_MAX: Final = 4095
#: Objects per `cat-file --batch` call, and the bound per object header.
_BATCH: Final = 256
_HEADER_SLACK: Final = 128
#: Characters HFS+ ignores when it compares names (git's `is_hfs_dotgit`).
_HFS_IGNORABLE: Final = dict.fromkeys(
    [0x200C, 0x200D, 0x200E, 0x200F, 0x202A, 0x202B, 0x202C, 0x202D, 0x202E]
    + [0x206A, 0x206B, 0x206C, 0x206D, 0x206E, 0x206F, 0xFEFF]
)
#: Names git's discovery (`is_git_directory` in git's setup.c) accepts beside a `HEAD`:
#: `objects` and `refs`, or `commondir`. `config` is added because it alone can carry
#: `core.fsmonitor` and `core.worktree`; any one of them beside `HEAD` is refused (R1b-01).
_GIT_DIR_MARKERS: Final = frozenset({"objects", "refs", "commondir", "config"})
_SHA1_RAW: Final = 20
_DETAIL_MAX: Final = 200


def _escape(raw: bytes | str) -> str:
    """Untrusted path text as printable ASCII, capped. Only ever an error attribute."""
    data = raw.encode("utf-8", "surrogateescape") if isinstance(raw, str) else raw
    text = data.decode("ascii", "backslashreplace")
    text = "".join(ch if 0x20 <= ord(ch) < 0x7F else f"\\x{ord(ch):02x}" for ch in text)
    return text[:_DETAIL_MAX]


class WorktreeError(Exception):
    """Base error of the worktree manager and the materialiser: a fact for the caller to
    record, never an outcome (13 §2 L27, L58).

    `reason` is a short fixed token for the record. `detail` describes the offending entry when
    there is one; it is untrusted repository text (escaped, capped) and is never part of the
    message.
    """

    def __init__(self, reason: str, message: str, *, detail: str | None = None) -> None:
        super().__init__(message)
        self.reason = reason
        self.detail = detail


class TreeRefused(WorktreeError):
    """The tree holds an entry that a worktree may not hold, or exceeds a cap (14 L123)."""


class WorktreeCancelled(WorktreeError):
    """The run's cancellation token was set; the step stopped and nothing more was created.
    `partial` names a partly written worktree that was left in place (inert; 14 L130)."""

    def __init__(self, partial: str | None = None) -> None:
        super().__init__("cancelled", "the run was cancelled")
        self.partial = partial


def check_cancel(cancel: CancellationToken) -> None:
    if cancel.is_cancelled():
        raise WorktreeCancelled()


def _fold(name: str) -> str:
    """A name as case-insensitive, HFS+ and NTFS file systems compare it: casefolded, without
    HFS-ignorable code points and without trailing dots and spaces."""
    return name.translate(_HFS_IGNORABLE).casefold().rstrip(" .")


def is_dot_git(name: str) -> bool:
    """True for `.git` in any case, and for the spellings HFS+ and NTFS treat as `.git`
    (ignorable code points, trailing dots and spaces, the `git~1` short name, a stream suffix)."""
    folded = name.translate(_HFS_IGNORABLE).casefold()
    return _fold(name) in (".git", "git~1") or folded.startswith(".git:")


def looks_like_git_dir(names: Iterable[str]) -> bool:
    """True when a directory holding these entry names could be taken by git for a git
    directory: a `HEAD` beside `objects`, `refs`, `commondir` or `config`, compared as `_fold`
    does (a superset of git's own test, so a kept worktree never holds a repository)."""
    folded = {_fold(name) for name in names}
    return "head" in folded and not folded.isdisjoint(_GIT_DIR_MARKERS)


def _refuse(reason: str, message: str, path: bytes | str | None = None) -> TreeRefused:
    return TreeRefused(reason, message, detail=None if path is None else _escape(path))


def _check_name(raw: bytes, parent: tuple[str, ...]) -> str:
    where = b"/".join([*(p.encode("utf-8") for p in parent), raw])
    if not raw:
        raise _refuse("empty_name", "a tree entry has an empty name", where)
    if b"/" in raw:
        raise _refuse("slash_in_name", "a tree entry name contains '/'", where)
    if raw in (b".", b".."):
        raise _refuse("dot_name", "a tree entry is named '.' or '..'", where)
    if len(raw) > _NAME_MAX:
        raise _refuse("name_too_long", "a tree entry name is too long", where)
    try:
        name = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise _refuse("not_utf8", "a tree entry name is not UTF-8", where) from None
    if any(ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F for ch in name):
        raise _refuse("control_character", "a tree entry name holds a control character", where)
    if is_dot_git(name):
        raise _refuse("dot_git", "a tree entry is a .git entry", where)
    return name


def parse_tree(data: bytes) -> Iterator[tuple[bytes, bytes, str]]:
    """Yield (mode, name, object ID) for each entry of a raw SHA-1 tree object."""
    pos = 0
    while pos < len(data):
        space = data.find(b" ", pos)
        nul = data.find(b"\0", space + 1) if space >= 0 else -1
        if space < 0 or nul < 0 or nul + 1 + _SHA1_RAW > len(data):
            raise _refuse("malformed_tree", "a tree object is malformed")
        yield data[pos:space], data[space + 1 : nul], data[nul + 1 : nul + 1 + _SHA1_RAW].hex()
        pos = nul + 1 + _SHA1_RAW


@dataclass(frozen=True)
class PlannedFile:
    parts: tuple[str, ...]
    oid: str
    mode: int


@dataclass(frozen=True)
class TreePlan:
    """What a checked tree holds, parents before children."""

    tree_id: str
    directories: tuple[tuple[str, ...], ...]
    files: tuple[PlannedFile, ...]


def _chunks(items: Sequence[str], size: int) -> Iterator[list[str]]:
    for start in range(0, len(items), size):
        yield list(items[start : start + size])


def _read_objects(
    git: HostGit, git_dir: Path, oids: Sequence[str], budget: int
) -> dict[str, GitObject]:
    """Read objects with at most `budget` content bytes per call; split a batch that overflows.
    A single object over the budget is refused as too large."""
    found: dict[str, GitObject] = {}
    pending = [list(oids)]
    while pending:
        batch = pending.pop()
        if not batch:
            continue
        try:
            objects = git.cat_file_batch(
                git_dir, batch, max_output=budget + _HEADER_SLACK * len(batch)
            )
        except GitOutputLimit:
            if len(batch) == 1:
                raise _refuse("too_large", "the tree exceeds the byte cap") from None
            half = len(batch) // 2
            pending += [batch[:half], batch[half:]]
            continue
        except HostGitError as exc:
            raise TreeRefused("object_unreadable", "a tree object could not be read") from exc
        for obj in objects:
            found[obj.oid] = obj
    return found


def plan_tree(
    git: HostGit,
    git_dir: Path,
    tree_id: str,
    *,
    cancel: CancellationToken,
    max_bytes: int,
    max_entries: int = MAX_TREE_ENTRIES,
    max_depth: int = MAX_TREE_DEPTH,
) -> TreePlan:
    """Check every entry of `tree_id` and return what to write. Writes nothing."""
    level: list[tuple[tuple[str, ...], str]] = [((), tree_id)]
    directories: list[tuple[str, ...]] = []
    files: list[PlannedFile] = []
    entries = 0
    while level:
        check_cancel(cancel)
        unique = list(dict.fromkeys(oid for _, oid in level))
        objects: dict[str, GitObject] = {}
        for chunk in _chunks(unique, _BATCH):
            objects.update(_read_objects(git, git_dir, chunk, max(max_bytes, 1)))
        next_level: list[tuple[tuple[str, ...], str]] = []
        for parts, oid in level:
            obj = objects.get(oid)
            if obj is None or obj.type != "tree":
                raise _refuse(
                    "not_a_tree", "a tree entry does not point to a tree", "/".join(parts)
                )
            seen: set[bytes] = set()
            for mode, raw_name, child in parse_tree(obj.data):
                entries += 1
                if entries > max_entries:
                    raise _refuse("too_many_entries", "the tree has too many entries")
                name = _check_name(raw_name, parts)
                if raw_name in seen:
                    raise _refuse("duplicate_entry", "a tree holds a name twice", name)
                seen.add(raw_name)
                child_parts = (*parts, name)
                if len(child_parts) > max_depth:
                    raise _refuse("too_deep", "the tree is nested too deeply", "/".join(parts))
                if len("/".join(child_parts).encode("utf-8")) > _PATH_MAX:
                    raise _refuse("path_too_long", "a tree path is too long", "/".join(parts))
                if mode == _MODE_TREE:
                    directories.append(child_parts)
                    next_level.append((child_parts, child))
                elif mode in FILE_MODES:
                    files.append(PlannedFile(child_parts, child, FILE_MODES[mode]))
                elif mode == _MODE_SYMLINK:
                    raise _refuse("symlink", "the tree holds a symlink", "/".join(child_parts))
                elif mode == _MODE_GITLINK:
                    raise _refuse(
                        "submodule", "the tree holds a submodule link", "/".join(child_parts)
                    )
                else:
                    raise _refuse(
                        "unsupported_mode",
                        "the tree holds an entry of an unsupported mode",
                        "/".join(child_parts),
                    )
            names = [raw.decode("utf-8") for raw in seen]
            if looks_like_git_dir(names):
                raise _refuse(
                    "embedded_git_dir",
                    "a tree directory has the shape of a git directory",
                    "/".join(parts) or ".",
                )
        level = next_level
    files.sort(key=lambda f: (f.parts[:-1], f.parts[-1]))
    return TreePlan(tree_id, tuple(directories), tuple(files))


# --------------------------------------------------------------------------- writing

_DIR_FLAGS: Final = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_FILE_FLAGS: Final = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC


def _open_dir(root_fd: int, parts: tuple[str, ...]) -> int:
    """Open a directory below `root_fd` one component at a time, never following a link."""
    current = os.open(".", _DIR_FLAGS, dir_fd=root_fd)
    try:
        for part in parts:
            following = os.open(part, _DIR_FLAGS, dir_fd=current)
            os.close(current)
            current = following
    except BaseException:
        os.close(current)
        raise
    return current


def _write_file(dir_fd: int, name: str, data: bytes, mode: int) -> None:
    fd = os.open(name, _FILE_FLAGS, 0o600, dir_fd=dir_fd)
    try:
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            view = view[written:]
        os.fchmod(fd, mode)
    finally:
        os.close(fd)


def write_plan(
    git: HostGit,
    git_dir: Path,
    plan: TreePlan,
    root_fd: int,
    *,
    cancel: CancellationToken,
    max_bytes: int,
) -> int:
    """Write `plan` below the empty directory `root_fd`; return the bytes written.

    Raises `TreeRefused` (cap, wrong object type), `WorktreeCancelled`, or `OSError` for a
    file-system failure; the caller removes or keeps the partial directory.
    """
    with os.scandir(root_fd) as listing:
        if any(True for _ in listing):
            raise WorktreeError("target_not_empty", "the worktree directory is not empty")
    for count, parts in enumerate(plan.directories):
        if count % _BATCH == 0:
            check_cancel(cancel)
        parent = _open_dir(root_fd, parts[:-1])
        try:
            os.mkdir(parts[-1], 0o700, dir_fd=parent)
            child = os.open(parts[-1], _DIR_FLAGS, dir_fd=parent)
            try:
                os.fchmod(child, DIR_MODE)
            finally:
                os.close(child)
        finally:
            os.close(parent)
    written = 0
    current_parts: tuple[str, ...] | None = None
    current_fd: int | None = None
    try:
        for start in range(0, len(plan.files), _BATCH):
            check_cancel(cancel)
            batch = plan.files[start : start + _BATCH]
            unique = list(dict.fromkeys(f.oid for f in batch))
            blobs = _read_objects(git, git_dir, unique, max(max_bytes - written, 1))
            for planned in batch:
                blob = blobs.get(planned.oid)
                if blob is None or blob.type != "blob":
                    raise _refuse(
                        "not_a_blob",
                        "a file entry does not point to a blob",
                        "/".join(planned.parts),
                    )
                if written + len(blob.data) > max_bytes:
                    raise _refuse("too_large", "the tree exceeds the byte cap")
                parent_parts = planned.parts[:-1]
                if parent_parts != current_parts:
                    if current_fd is not None:
                        os.close(current_fd)
                        current_fd = None
                    current_fd = _open_dir(root_fd, parent_parts)
                    current_parts = parent_parts
                _write_file(current_fd, planned.parts[-1], blob.data, planned.mode)
                written += len(blob.data)
    finally:
        if current_fd is not None:
            os.close(current_fd)
    return written
