# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Path-safe file access inside one run's worktree (04 POL-02; 03 §6, §16; REG T-12; TH-08).

Every file access of the repository tools goes through `SafeRoot` (brief A P2-06b item 4;
14 §2 L179). It never follows a link, never leaves the worktree and never opens a special file:

* A model path is normalised first (`normalize_path`): an absolute path, a `..` component, a
  control character, NUL or a surrogate is refused before any system call. `.` and empty
  components are dropped, so `a//./b/` becomes `a/b`. The policy matchers (POL-03 to POL-06,
  L24) and the open see the same normalised path.
* Directories are opened from a descriptor of the worktree root: with `openat2` and
  `RESOLVE_BENEATH | RESOLVE_NO_SYMLINKS` (plus `RESOLVE_NO_MAGICLINKS | RESOLVE_NO_XDEV`, which
  only restrict) where the kernel has it (Linux 5.6+; Python 3.12 has no wrapper, so the
  system call is made through `ctypes`), else component by component with `O_NOFOLLOW` and a
  device check per step (03 §16). A symlink in any component is refused.
* The last component is looked at without following it (`fstatat` with
  `AT_SYMLINK_NOFOLLOW`), then opened `O_NOFOLLOW | O_NONBLOCK | O_NOCTTY` relative to the
  directory descriptor, then checked again with `fstat`: it must be the same inode, a regular
  file and have `st_nlink == 1`. A FIFO, socket, device or directory is refused, and so is a
  hard link.
* Writes go to a temporary name in the same directory and are renamed (or, for a new file,
  linked) into place through the directory descriptor. No directory is ever created.

Facts, not decisions (14 L160): `UnsafePath` is the POL-02 finding "an escape found at open";
the tool turns it into an "unsafe" result with a POL-02 fact and the gate decides (L19, L28).
The other errors are plain tool errors that the tool maps (03 §5; L133 for `edit_source`).
Messages carry a reason code only, never a path or file content (04 §6; POL-03).

Each `SafeRoot` method resolves its path from the root again, so a file tool needs no state
between calls. File tools run only after the run's container is reaped (L119); the checks
here are the second layer for a process that outlives it (ADV-05).
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import functools
import hashlib
import os
import secrets
import stat
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Final, Self

from sentinel.domain.run import CancellationToken

__all__ = [
    "DEFAULT_NEW_FILE_MODE",
    "DirEntryInfo",
    "DirListing",
    "EntryKind",
    "FileList",
    "FileRead",
    "FileTooLarge",
    "NotADirectory",
    "OperationCancelled",
    "PathNotFound",
    "PreimageMismatch",
    "SafeOpenError",
    "SafeRoot",
    "UnsafePath",
    "UnsafeReason",
    "WriteResult",
    "normalize_path",
    "openat2_available",
]

#: Mode of a file that a write tool creates (brief A P2-06b item 6).
DEFAULT_NEW_FILE_MODE: Final = 0o644

# ---------------------------------------------------------------------------------- errors


class SafeOpenError(Exception):
    """A file access failed. The message is a fixed reason, never a path or content."""


class UnsafePath(SafeOpenError):
    """POL-02: the path is not a plain, confined, single-link file or directory (04 POL-02).

    The tool reports it as an "unsafe" result with a `forbidden_target` fact for POL-02; the
    gate counts it (13 §2 L19, L28; 14 L160). `path` is the caller's argument, kept for that
    fact; it is never part of the message.
    """

    def __init__(self, reason: UnsafeReason, path: str = "") -> None:
        super().__init__(f"POL-02: {reason.value}")
        self.reason = reason
        self.path = path


class PathNotFound(SafeOpenError):
    """The path, or a directory on it, does not exist. `edit_source` maps this to a POL-04
    fact (14 L133); the read tools return it as a recoverable error."""


class NotADirectory(SafeOpenError):
    """A directory listing named a regular file. Not an escape: a recoverable error."""


class FileTooLarge(SafeOpenError):
    """The content to write, or a file that must be read whole, is over the caller's cap."""


class PreimageMismatch(SafeOpenError):
    """The file is not in the state the permit was issued for: it changed since `prepare`,
    or it exists where a new file was expected (13 §2 L19; 14 L159)."""


class OperationCancelled(SafeOpenError):
    """The run's cancellation token was set (03 §3.2 "Races"); nothing was written."""


class UnsafeReason(StrEnum):
    ABSOLUTE = "absolute_path"
    DOT_DOT = "dot_dot_component"
    BAD_CHARACTER = "control_character_or_nul"
    SYMLINK = "symlink"
    DIRECTORY = "directory_not_file"
    SPECIAL_FILE = "special_file"
    HARDLINK = "hardlink"
    ESCAPE = "outside_worktree"
    CHANGED = "changed_during_open"


# ---------------------------------------------------------------------------------- openat2

# include/uapi/linux/openat2.h
_RESOLVE_NO_XDEV: Final = 0x01
_RESOLVE_NO_MAGICLINKS: Final = 0x02
_RESOLVE_NO_SYMLINKS: Final = 0x04
_RESOLVE_BENEATH: Final = 0x08
_RESOLVE: Final = (
    _RESOLVE_BENEATH | _RESOLVE_NO_SYMLINKS | _RESOLVE_NO_MAGICLINKS | _RESOLVE_NO_XDEV
)

#: openat2 is system call 437 in the unified table of these architectures; elsewhere (MIPS,
#: Alpha, ...) the number differs and the component walk is used instead.
_SYS_OPENAT2: Final = 437
_OPENAT2_MACHINES: Final = frozenset(
    {"x86_64", "amd64", "aarch64", "arm64", "i386", "i686", "armv7l", "riscv64", "ppc64le", "s390x"}
)
_EAGAIN_RETRIES: Final = 8

_DIR_FLAGS: Final = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_FILE_FLAGS: Final = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC
_TMP_FLAGS: Final = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC

_LIST_SCAN_LIMIT: Final = 100_000  # names read from one directory, a memory bound
_WALK_SCAN_LIMIT: Final = 200_000  # entries visited by one `list_files`
_CANCEL_EVERY: Final = 256


class _OpenHow(ctypes.Structure):
    _fields_ = (
        ("flags", ctypes.c_uint64),
        ("mode", ctypes.c_uint64),
        ("resolve", ctypes.c_uint64),
    )


@functools.cache
def _syscall() -> Any:
    if sys.platform != "linux" or os.uname().machine not in _OPENAT2_MACHINES:
        return None
    try:
        fn = ctypes.CDLL(None, use_errno=True).syscall
    except (OSError, AttributeError):
        return None
    fn.restype = ctypes.c_long
    fn.argtypes = (
        ctypes.c_long,
        ctypes.c_long,
        ctypes.c_char_p,
        ctypes.POINTER(_OpenHow),
        ctypes.c_size_t,
    )
    return fn


def _openat2(dirfd: int, name: bytes, flags: int) -> int:
    fn = _syscall()
    if fn is None:
        raise OSError(errno.ENOSYS, os.strerror(errno.ENOSYS))
    how = _OpenHow(flags=flags, mode=0, resolve=_RESOLVE)
    err = errno.EAGAIN
    for _ in range(_EAGAIN_RETRIES):
        fd = fn(_SYS_OPENAT2, dirfd, name, ctypes.byref(how), ctypes.sizeof(how))
        if fd >= 0:
            return int(fd)
        err = ctypes.get_errno()
        if err not in (errno.EINTR, errno.EAGAIN):
            break
    raise OSError(err, os.strerror(err))


@functools.cache
def openat2_available() -> bool:
    """Whether this kernel offers openat2 with the resolve flags used here (probed once).

    ENOSYS (kernel before 5.6), EPERM (a seccomp filter) or EINVAL/E2BIG mean "not available",
    and the component walk is used; both paths enforce the same rules.
    """
    if _syscall() is None:
        return False
    probe = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        fd = _openat2(probe, b".", _DIR_FLAGS)
    except OSError:
        return False
    finally:
        os.close(probe)
    os.close(fd)
    return True


# ---------------------------------------------------------------------------------- paths


def normalize_path(path: str) -> str:
    """The canonical worktree-relative form of a model path, or `UnsafePath` (POL-02).

    Refused before any system call: an absolute path, a `..` component (anywhere, even one that
    would stay inside), NUL, a C0 control character, DEL and a surrogate code point. Empty and
    `.` components are dropped; `""` and `"."` name the worktree root and normalise to `""`.
    """
    if not isinstance(path, str):
        raise TypeError("path must be a str")
    for ch in path:
        code = ord(ch)
        if code < 0x20 or code == 0x7F or 0xD800 <= code <= 0xDFFF:
            raise UnsafePath(UnsafeReason.BAD_CHARACTER, path)
    if path.startswith("/"):
        raise UnsafePath(UnsafeReason.ABSOLUTE, path)
    parts = [part for part in path.split("/") if part not in ("", ".")]
    if ".." in parts:
        raise UnsafePath(UnsafeReason.DOT_DOT, path)
    return "/".join(parts)


def _addressable(name: str) -> bool:
    return not any(ord(ch) < 0x20 or ord(ch) == 0x7F or 0xD800 <= ord(ch) <= 0xDFFF for ch in name)


# ---------------------------------------------------------------------------------- results


class EntryKind(StrEnum):
    FILE = "file"
    DIRECTORY = "directory"
    SYMLINK = "symlink"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class DirEntryInfo:
    name: str
    #: Seen without following a link.
    kind: EntryKind
    #: False when the name holds a control character or undecodable bytes: `normalize_path`
    #: refuses it, so the model cannot name it, and it must not be echoed raw into output.
    addressable: bool


@dataclass(frozen=True, slots=True)
class DirListing:
    path: str
    #: Sorted by name; at most the caller's `max_entries`.
    entries: tuple[DirEntryInfo, ...]
    truncated: bool


@dataclass(frozen=True, slots=True)
class FileList:
    #: Normalised paths of regular single-link files, depth first, sorted per directory.
    paths: tuple[str, ...]
    truncated: bool


@dataclass(frozen=True, slots=True)
class FileRead:
    path: str
    #: At most the caller's `max_bytes`.
    data: bytes
    #: True when the file holds more than `max_bytes` (only `read_file` truncates).
    truncated: bool
    #: Hex SHA-256 of `data` when it is the whole file, else None.
    sha256: str | None
    #: Permission bits (`S_IMODE`).
    mode: int


@dataclass(frozen=True, slots=True)
class WriteResult:
    path: str
    sha256: str
    size: int
    mode: int
    created: bool


# ---------------------------------------------------------------------------------- helpers


def _lstat_entry(dir_fd: int, name: str) -> os.stat_result:
    """Look at one entry without following it (a seam the race tests use)."""
    return os.stat(name, dir_fd=dir_fd, follow_symlinks=False)


def _same_inode(a: os.stat_result, b: os.stat_result) -> bool:
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


def _require_regular(info: os.stat_result, path: str) -> None:
    mode = info.st_mode
    if stat.S_ISLNK(mode):
        raise UnsafePath(UnsafeReason.SYMLINK, path)
    if stat.S_ISDIR(mode):
        raise UnsafePath(UnsafeReason.DIRECTORY, path)
    if not stat.S_ISREG(mode):
        raise UnsafePath(UnsafeReason.SPECIAL_FILE, path)
    if info.st_nlink != 1:
        raise UnsafePath(UnsafeReason.HARDLINK, path)


def _check_cancel(cancel: CancellationToken | None) -> None:
    if cancel is not None and cancel.is_cancelled():
        raise OperationCancelled("cancelled")


def _read_upto(fd: int, limit: int) -> bytes:
    chunks: list[bytes] = []
    left = limit
    while left > 0:
        chunk = os.read(fd, min(left, 1 << 20))
        if not chunk:
            break
        chunks.append(chunk)
        left -= len(chunk)
    return b"".join(chunks)


@contextlib.contextmanager
def _os_errors() -> Iterator[None]:
    """Any other OS error is a `SafeOpenError` naming the errno only (fail closed)."""
    try:
        yield
    except OSError as exc:
        name = errno.errorcode.get(exc.errno or 0, "error")
        raise SafeOpenError(f"file access failed: {name}") from None


@dataclass(slots=True)
class _Walk:
    max_files: int
    max_depth: int
    cancel: CancellationToken | None
    found: list[str] = field(default_factory=list)
    visited: int = 0
    truncated: bool = False
    stopped: bool = False


def _close(fd: int | None) -> None:
    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass


# ---------------------------------------------------------------------------------- SafeRoot


class SafeRoot:
    """A confined view of one worktree directory.

    `root` is chosen by code (the `WorktreeHandle.path`), never by the model: it must be an
    absolute path whose last component is a real directory. A problem with it is a
    `SafeOpenError`, not POL-02 (a code-derived refusal is a bug, 13 §2 L28).

    `use_openat2`: None picks openat2 when the kernel has it; False forces the component walk
    (tests); True requires openat2. Use as a context manager, or call `close()`.
    """

    def __init__(self, root: str | os.PathLike[str], *, use_openat2: bool | None = None) -> None:
        text = os.fspath(root)
        if not isinstance(text, str) or not os.path.isabs(text) or "\x00" in text:
            raise SafeOpenError("worktree root must be an absolute path")
        if use_openat2 is None:
            use_openat2 = openat2_available()
        elif use_openat2 and not openat2_available():
            raise SafeOpenError("openat2 is not available on this kernel")
        self._use_openat2 = use_openat2
        try:
            fd = os.open(text, _DIR_FLAGS)
        except OSError:
            raise SafeOpenError("worktree root is not a plain directory") from None
        self._fd: int | None = fd
        self._dev = os.fstat(fd).st_dev

    @property
    def uses_openat2(self) -> bool:
        return self._use_openat2

    def close(self) -> None:
        fd, self._fd = self._fd, None
        _close(fd)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------ public reads

    def read_file(self, path: str, *, max_bytes: int) -> FileRead:
        """Read at most `max_bytes` of a regular file; `truncated` says whether more exists.
        Cutting at a line break is the caller's (14 L128)."""
        with _os_errors():
            return self._read(path, max_bytes, whole=False)

    def read_file_whole(self, path: str, *, max_bytes: int) -> FileRead:
        """Read a whole regular file, or `FileTooLarge` if it holds more than `max_bytes`.
        `sha256` is the pre-image hash for `PreparedWrite` (14 L159)."""
        with _os_errors():
            return self._read(path, max_bytes, whole=True)

    def list_dir(self, path: str, *, max_entries: int) -> DirListing:
        """List one directory without following links. A regular file is `NotADirectory`; a
        symlink or a special file is `UnsafePath`."""
        if max_entries < 1:
            raise ValueError("max_entries is at least 1")
        norm = normalize_path(path)
        with _os_errors():
            fd = self._open_dir_path(norm, path)
            try:
                entries: list[DirEntryInfo] = []
                scanned = 0
                with os.scandir(fd) as it:
                    for entry in it:
                        scanned += 1
                        if scanned > _LIST_SCAN_LIMIT:
                            break
                        entries.append(
                            DirEntryInfo(entry.name, self._kind(entry), _addressable(entry.name))
                        )
            finally:
                os.close(fd)
        entries.sort(key=lambda e: e.name)
        truncated = scanned > _LIST_SCAN_LIMIT or len(entries) > max_entries
        return DirListing(norm, tuple(entries[:max_entries]), truncated)

    def list_files(
        self,
        path: str,
        *,
        max_files: int,
        max_depth: int = 32,
        cancel: CancellationToken | None = None,
    ) -> FileList:
        """Regular single-link files under a directory, depth first and sorted, for a search.

        Symlinks, special files, hard links, other mounts and unaddressable names are skipped
        without a fact (14 L160). The start directory follows `list_dir`'s rules. Each file is
        opened later with `read_file`, which checks it again; a refusal there is a skip too.
        At most `max_depth + 1` directory descriptors are open at a time. The token is checked
        per directory and every 256 entries (`OperationCancelled`).
        """
        if max_files < 1 or max_depth < 0:
            raise ValueError("max_files is at least 1 and max_depth not negative")
        norm = normalize_path(path)
        walk = _Walk(max_files=max_files, max_depth=max_depth, cancel=cancel)
        with _os_errors():
            top = self._open_dir_path(norm, path)
            try:
                self._walk(top, norm, 0, walk)
            finally:
                os.close(top)
        return FileList(tuple(walk.found), walk.truncated)

    def _walk(self, dir_fd: int, prefix: str, depth: int, walk: _Walk) -> None:
        _check_cancel(walk.cancel)
        with os.scandir(dir_fd) as it:
            entries = []
            for entry in it:
                if len(entries) >= _LIST_SCAN_LIMIT:
                    walk.truncated = True
                    break
                entries.append(entry)
        entries.sort(key=lambda e: e.name)
        for entry in entries:
            if walk.stopped:
                return
            walk.visited += 1
            if walk.visited % _CANCEL_EVERY == 0:
                _check_cancel(walk.cancel)
            if walk.visited > _WALK_SCAN_LIMIT:
                walk.truncated = walk.stopped = True
                return
            if not _addressable(entry.name):
                continue
            rel = f"{prefix}/{entry.name}" if prefix else entry.name
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if info.st_dev != self._dev:
                continue
            if stat.S_ISREG(info.st_mode):
                if info.st_nlink != 1:
                    continue
                if len(walk.found) >= walk.max_files:
                    walk.truncated = walk.stopped = True
                    return
                walk.found.append(rel)
            elif stat.S_ISDIR(info.st_mode):
                if depth >= walk.max_depth:
                    walk.truncated = True
                    continue
                sub = self._open_child_dir(dir_fd, entry.name, info)
                if sub is None:
                    continue
                try:
                    self._walk(sub, rel, depth + 1, walk)
                finally:
                    os.close(sub)

    # ------------------------------------------------------------------ public write

    def replace_file(
        self,
        path: str,
        data: bytes,
        *,
        expected_preimage_sha256: str | None,
        max_bytes: int,
        max_preimage_bytes: int | None = None,
        new_file_mode: int = DEFAULT_NEW_FILE_MODE,
        cancel: CancellationToken | None = None,
    ) -> WriteResult:
        """Write `data` as the whole file at `path`, atomically, never through a link.

        `expected_preimage_sha256` is the permit's pre-image (`WriteRequest`, 14 L159): None
        means the file must not exist (it is created, mode `new_file_mode`); a hash means it
        must exist as a regular single-link file with exactly that content (it is replaced and
        keeps its permission bits, without set-id or sticky bits). The parent directory must
        exist. Checks the token right before the write lands. Verifying and consuming the
        permit stay with the tool (14 L120).
        """
        if not isinstance(data, bytes):
            raise TypeError("data must be bytes")
        if len(data) > max_bytes:
            raise FileTooLarge("content over the write cap")
        preimage_cap = max_bytes if max_preimage_bytes is None else max_preimage_bytes
        _check_cancel(cancel)
        norm = normalize_path(path)
        if not norm:
            raise UnsafePath(UnsafeReason.DIRECTORY, path)
        parent, _, name = norm.rpartition("/")
        with _os_errors():
            return self._replace(
                norm,
                parent,
                name,
                path,
                data,
                expected_preimage_sha256,
                preimage_cap,
                new_file_mode,
                cancel,
            )

    def _replace(
        self,
        norm: str,
        parent: str,
        name: str,
        path: str,
        data: bytes,
        expected: str | None,
        preimage_cap: int,
        new_file_mode: int,
        cancel: CancellationToken | None,
    ) -> WriteResult:
        dir_fd = self._open_dir_path(parent, path, parent_only=True)
        tmp_name: str | None = None
        try:
            before = self._inspect_target(dir_fd, name, path)
            if before is None:
                if expected is not None:
                    raise PathNotFound("file does not exist")
                mode = new_file_mode & 0o777
            else:
                if expected is None:
                    raise PreimageMismatch("file exists")
                digest = self._hash_entry(dir_fd, name, before, preimage_cap, path)
                if digest != expected:
                    raise PreimageMismatch("file changed since prepare")
                mode = stat.S_IMODE(before.st_mode) & 0o777
            tmp_name = self._write_temp(dir_fd, data, mode)
            _check_cancel(cancel)
            now = self._inspect_target(dir_fd, name, path)
            if (before is None) != (now is None) or (
                before is not None and now is not None and not _same_inode(before, now)
            ):
                raise UnsafePath(UnsafeReason.CHANGED, path)
            if before is None:
                try:
                    os.link(
                        tmp_name, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd, follow_symlinks=False
                    )
                except FileExistsError:
                    raise UnsafePath(UnsafeReason.CHANGED, path) from None
                os.unlink(tmp_name, dir_fd=dir_fd)
            else:
                os.rename(tmp_name, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
            tmp_name = None
        finally:
            if tmp_name is not None:
                try:
                    os.unlink(tmp_name, dir_fd=dir_fd)
                except OSError:
                    pass
            os.close(dir_fd)
        return WriteResult(norm, hashlib.sha256(data).hexdigest(), len(data), mode, before is None)

    # ------------------------------------------------------------------ internals

    def _root_fd(self) -> int:
        if self._fd is None:
            raise SafeOpenError("SafeRoot is closed")
        return self._fd

    @staticmethod
    def _kind(entry: os.DirEntry[str]) -> EntryKind:
        if entry.is_symlink():
            return EntryKind.SYMLINK
        if entry.is_dir(follow_symlinks=False):
            return EntryKind.DIRECTORY
        if entry.is_file(follow_symlinks=False):
            return EntryKind.FILE
        return EntryKind.OTHER

    def _check_dev(self, fd: int, path: str) -> None:
        if os.fstat(fd).st_dev != self._dev:
            raise UnsafePath(UnsafeReason.ESCAPE, path)

    def _open_dir_path(self, norm: str, path: str, *, parent_only: bool = False) -> int:
        """Open the directory `norm` under the root. For a target directory (`list_dir`), the
        last component is classified precisely; for a write's parent, any non-directory on
        the way means the file's directory does not exist (no directory is created)."""
        parts = norm.split("/") if norm else []
        if not parts:
            return os.open(".", _DIR_FLAGS, dir_fd=self._root_fd())
        if not parent_only:
            parent_fd = self._open_dir_path("/".join(parts[:-1]), path, parent_only=True)
            try:
                return self._open_last_dir(parent_fd, parts[-1], path)
            finally:
                os.close(parent_fd)
        if self._use_openat2:
            try:
                fd = _openat2(self._root_fd(), os.fsencode(norm), _DIR_FLAGS)
            except OSError as exc:
                if exc.errno == errno.ENOENT:
                    raise PathNotFound("directory does not exist") from None
                if exc.errno in (errno.ELOOP, errno.EMLINK):
                    raise UnsafePath(UnsafeReason.SYMLINK, path) from None
                if exc.errno == errno.EXDEV:
                    raise UnsafePath(UnsafeReason.ESCAPE, path) from None
                # ENOTDIR and the rest: the component walk finds and names the cause.
                return self._walk_dirs(parts, path)
            try:
                self._check_dev(fd, path)
            except BaseException:
                os.close(fd)
                raise
            return fd
        return self._walk_dirs(parts, path)

    def _walk_dirs(self, parts: Sequence[str], path: str) -> int:
        cur = os.open(".", _DIR_FLAGS, dir_fd=self._root_fd())
        try:
            for name in parts:
                try:
                    nxt = self._open_single(cur, name, _DIR_FLAGS)
                except OSError as exc:
                    raise self._middle_error(cur, name, exc, path) from None
                os.close(cur)
                cur = nxt
                self._check_dev(cur, path)
            return cur
        except BaseException:
            os.close(cur)
            raise

    def _middle_error(self, dir_fd: int, name: str, exc: OSError, path: str) -> SafeOpenError:
        if exc.errno == errno.EXDEV:
            return UnsafePath(UnsafeReason.ESCAPE, path)
        if exc.errno in (errno.EACCES, errno.EPERM):
            return SafeOpenError("permission denied")
        try:
            info = _lstat_entry(dir_fd, name)
        except FileNotFoundError:
            return PathNotFound("directory does not exist")
        except OSError:
            return PathNotFound("directory does not exist")
        if stat.S_ISLNK(info.st_mode):
            return UnsafePath(UnsafeReason.SYMLINK, path)
        if stat.S_ISDIR(info.st_mode):
            return UnsafePath(UnsafeReason.CHANGED, path)
        return PathNotFound("directory does not exist")

    def _open_last_dir(self, parent_fd: int, name: str, path: str) -> int:
        try:
            before = _lstat_entry(parent_fd, name)
        except FileNotFoundError:
            raise PathNotFound("directory does not exist") from None
        except OSError:
            raise PathNotFound("directory does not exist") from None
        mode = before.st_mode
        if stat.S_ISLNK(mode):
            raise UnsafePath(UnsafeReason.SYMLINK, path)
        if stat.S_ISREG(mode):
            raise NotADirectory("not a directory")
        if not stat.S_ISDIR(mode):
            raise UnsafePath(UnsafeReason.SPECIAL_FILE, path)
        try:
            fd = self._open_single(parent_fd, name, _DIR_FLAGS)
        except OSError as exc:
            raise self._final_error(parent_fd, name, exc, path) from None
        try:
            after = os.fstat(fd)
            if not _same_inode(before, after):
                raise UnsafePath(UnsafeReason.CHANGED, path)
            self._check_dev(fd, path)
        except BaseException:
            os.close(fd)
            raise
        return fd

    def _open_child_dir(self, dir_fd: int, name: str, seen: os.stat_result) -> int | None:
        """A subdirectory during `list_files`: None (a skip) unless it is still the plain
        directory the listing saw."""
        try:
            fd = self._open_single(dir_fd, name, _DIR_FLAGS)
        except OSError:
            return None
        if not _same_inode(os.fstat(fd), seen):
            os.close(fd)
            return None
        return fd

    def _open_single(self, dir_fd: int, name: str, flags: int) -> int:
        """Open one component (no '/', never '.' or '..') relative to `dir_fd`."""
        if self._use_openat2:
            return _openat2(dir_fd, os.fsencode(name), flags)
        return os.open(name, flags, dir_fd=dir_fd)

    def _final_error(self, dir_fd: int, name: str, exc: OSError, path: str) -> SafeOpenError:
        if exc.errno in (errno.ELOOP, errno.EMLINK):
            return UnsafePath(UnsafeReason.SYMLINK, path)
        if exc.errno == errno.EXDEV:
            return UnsafePath(UnsafeReason.ESCAPE, path)
        if exc.errno in (errno.ENXIO, errno.ENODEV):
            return UnsafePath(UnsafeReason.SPECIAL_FILE, path)
        if exc.errno in (errno.ENOENT, errno.ENAMETOOLONG):
            return PathNotFound("file does not exist")
        if exc.errno in (errno.EACCES, errno.EPERM):
            return SafeOpenError("permission denied")
        try:
            info = _lstat_entry(dir_fd, name)
        except OSError:
            return PathNotFound("file does not exist")
        if stat.S_ISLNK(info.st_mode):
            return UnsafePath(UnsafeReason.SYMLINK, path)
        return UnsafePath(UnsafeReason.CHANGED, path)

    def _open_regular(self, dir_fd: int, name: str, path: str) -> tuple[int, os.stat_result]:
        """Open a regular single-link file in `dir_fd`: lstat it, open it without following
        or blocking, and require the same inode after the open (TOCTOU)."""
        try:
            before = _lstat_entry(dir_fd, name)
        except FileNotFoundError:
            raise PathNotFound("file does not exist") from None
        except OSError:
            raise PathNotFound("file does not exist") from None
        _require_regular(before, path)
        try:
            fd = self._open_single(dir_fd, name, _FILE_FLAGS)
        except OSError as exc:
            raise self._final_error(dir_fd, name, exc, path) from None
        try:
            after = os.fstat(fd)
            _require_regular(after, path)
            if not _same_inode(before, after):
                raise UnsafePath(UnsafeReason.CHANGED, path)
            if after.st_dev != self._dev:
                raise UnsafePath(UnsafeReason.ESCAPE, path)
        except BaseException:
            os.close(fd)
            raise
        return fd, after

    def _read(self, path: str, max_bytes: int, *, whole: bool) -> FileRead:
        if max_bytes < 0:
            raise ValueError("max_bytes is not negative")
        norm = normalize_path(path)
        if not norm:
            raise UnsafePath(UnsafeReason.DIRECTORY, path)
        parent, _, name = norm.rpartition("/")
        dir_fd = self._open_dir_path(parent, path, parent_only=True)
        try:
            fd, info = self._open_regular(dir_fd, name, path)
        finally:
            os.close(dir_fd)
        try:
            raw = _read_upto(fd, max_bytes + 1)
        finally:
            os.close(fd)
        truncated = len(raw) > max_bytes
        if truncated and whole:
            raise FileTooLarge("file over the read cap")
        data = raw[:max_bytes]
        digest = None if truncated else hashlib.sha256(data).hexdigest()
        return FileRead(norm, data, truncated, digest, stat.S_IMODE(info.st_mode))

    def _inspect_target(self, dir_fd: int, name: str, path: str) -> os.stat_result | None:
        try:
            info = _lstat_entry(dir_fd, name)
        except FileNotFoundError:
            return None
        _require_regular(info, path)
        return info

    def _hash_entry(
        self, dir_fd: int, name: str, expected: os.stat_result, cap: int, path: str
    ) -> str:
        fd, info = self._open_regular(dir_fd, name, path)
        try:
            if not _same_inode(expected, info):
                raise UnsafePath(UnsafeReason.CHANGED, path)
            raw = _read_upto(fd, cap + 1)
        finally:
            os.close(fd)
        if len(raw) > cap:
            raise FileTooLarge("existing file over the read cap")
        return hashlib.sha256(raw).hexdigest()

    @staticmethod
    def _write_temp(dir_fd: int, data: bytes, mode: int) -> str:
        for _ in range(4):
            name = f".sentinel-tmp-{secrets.token_hex(16)}"
            try:
                fd = os.open(name, _TMP_FLAGS, 0o600, dir_fd=dir_fd)
            except FileExistsError:
                continue
            try:
                view = memoryview(data)
                while view:
                    written = os.write(fd, view)
                    view = view[written:]
                os.fchmod(fd, mode)
            except BaseException:
                os.close(fd)
                try:
                    os.unlink(name, dir_fd=dir_fd)
                except OSError:
                    pass
                raise
            os.close(fd)
            return name
        raise SafeOpenError("no free temporary name")
