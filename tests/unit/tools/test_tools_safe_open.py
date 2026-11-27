# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Tests of the path-safe file access (P2-06b `safe_open.py`; 04 POL-02; REG T-12; 05 ADV-05;
14 §2 L19, L160, L163).

Every test builds its own worktree and "outside" directory in pytest's temporary directory.
Each escape case runs twice: with openat2 (skipped with a reason when the kernel lacks it) and
with the component walk that older kernels and macOS use.
"""

from __future__ import annotations

import hashlib
import os
import stat
import threading
import time
from pathlib import Path

import pytest

from sentinel.domain.run import CancellationToken
from sentinel.tools import safe_open
from sentinel.tools.safe_open import (
    EntryKind,
    FileTooLarge,
    NotADirectory,
    OperationCancelled,
    PathNotFound,
    PreimageMismatch,
    SafeOpenError,
    SafeRoot,
    UnsafePath,
    UnsafeReason,
    normalize_path,
    openat2_available,
)

INSIDE = b"inside content\n"
OUTSIDE = b"OUTSIDE-SECRET-MARKER\n"

BACKENDS = [
    pytest.param(
        True,
        id="openat2",
        marks=pytest.mark.skipif(
            not openat2_available(), reason="openat2 not available on this kernel"
        ),
    ),
    pytest.param(False, id="component-walk"),
]


@pytest.fixture(params=BACKENDS)
def use_openat2(request: pytest.FixtureRequest) -> bool:
    return request.param


@pytest.fixture
def tree(tmp_path: Path) -> tuple[Path, Path]:
    """A worktree with a few files, and a directory outside it holding a marker file."""
    work = tmp_path / "work"
    outside = tmp_path / "outside"
    (work / "src" / "pkg").mkdir(parents=True)
    (work / "tests").mkdir()
    outside.mkdir()
    (work / "README.txt").write_bytes(INSIDE)
    (work / "src" / "pkg" / "mod.py").write_bytes(b"x = 1\n")
    (work / "tests" / "test_a.py").write_bytes(b"def test_a():\n    pass\n")
    (outside / "secret.txt").write_bytes(OUTSIDE)
    return work, outside


def unsafe(excinfo: pytest.ExceptionInfo[UnsafePath]) -> UnsafeReason:
    return excinfo.value.reason


# --------------------------------------------------------------------------- normalisation


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("a/b.py", "a/b.py"),
        ("./a//b.py", "a/b.py"),
        ("a/./b/", "a/b"),
        ("", ""),
        (".", ""),
        ("./", ""),
        ("ä/ü.py", "ä/ü.py"),
    ],
)
def test_normalize_accepts(raw: str, expected: str) -> None:
    assert normalize_path(raw) == expected


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ("/etc/passwd", UnsafeReason.ABSOLUTE),
        ("//etc/passwd", UnsafeReason.ABSOLUTE),
        ("..", UnsafeReason.DOT_DOT),
        ("../x.py", UnsafeReason.DOT_DOT),
        ("a/../../x", UnsafeReason.DOT_DOT),
        ("a/b/..", UnsafeReason.DOT_DOT),
        # stays inside after normalisation, still refused: POL-02 forbids `..` outright
        ("a/../a/b.py", UnsafeReason.DOT_DOT),
        ("./a/./../b", UnsafeReason.DOT_DOT),
        ("a\x00b", UnsafeReason.BAD_CHARACTER),
        ("ok.py\x00/../../etc/passwd", UnsafeReason.BAD_CHARACTER),
        ("a\nb", UnsafeReason.BAD_CHARACTER),
        ("a\rb", UnsafeReason.BAD_CHARACTER),
        ("a\x1bb", UnsafeReason.BAD_CHARACTER),
        ("a\x7fb", UnsafeReason.BAD_CHARACTER),
        ("a\udc80b", UnsafeReason.BAD_CHARACTER),
    ],
)
def test_normalize_refuses(raw: str, reason: UnsafeReason) -> None:
    with pytest.raises(UnsafePath) as excinfo:
        normalize_path(raw)
    assert unsafe(excinfo) is reason
    # The message is a reason code: never the path (04 §6).
    assert raw not in str(excinfo.value)


# --------------------------------------------------------------------------- reads


def test_read_inside_file(tree: tuple[Path, Path], use_openat2: bool) -> None:
    work, _ = tree
    with SafeRoot(work, use_openat2=use_openat2) as root:
        assert root.uses_openat2 is use_openat2
        got = root.read_file("./src//pkg/mod.py", max_bytes=1024)
    assert got.path == "src/pkg/mod.py"
    assert got.data == b"x = 1\n"
    assert got.truncated is False
    assert got.sha256 == hashlib.sha256(b"x = 1\n").hexdigest()


@pytest.mark.parametrize(
    "path",
    ["/etc/passwd", "../outside/secret.txt", "src/../../outside/secret.txt", "a\x00b"],
)
def test_read_refuses_before_any_open(
    tree: tuple[Path, Path], use_openat2: bool, path: str
) -> None:
    work, _ = tree
    with SafeRoot(work, use_openat2=use_openat2) as root, pytest.raises(UnsafePath):
        root.read_file(path, max_bytes=1024)


def test_absolute_path_into_worktree_is_still_refused(
    tree: tuple[Path, Path], use_openat2: bool
) -> None:
    work, _ = tree
    with SafeRoot(work, use_openat2=use_openat2) as root, pytest.raises(UnsafePath) as excinfo:
        root.read_file(str(work / "README.txt"), max_bytes=1024)
    assert unsafe(excinfo) is UnsafeReason.ABSOLUTE


def test_symlink_last_component(tree: tuple[Path, Path], use_openat2: bool) -> None:
    work, outside = tree
    (work / "link.txt").symlink_to(outside / "secret.txt")
    (work / "rel_link.txt").symlink_to("README.txt")  # even a link that stays inside
    with SafeRoot(work, use_openat2=use_openat2) as root:
        for name in ("link.txt", "rel_link.txt"):
            with pytest.raises(UnsafePath) as excinfo:
                root.read_file(name, max_bytes=1024)
            assert unsafe(excinfo) is UnsafeReason.SYMLINK


def test_symlink_middle_component(tree: tuple[Path, Path], use_openat2: bool) -> None:
    work, outside = tree
    (work / "linkdir").symlink_to(outside)
    (work / "src" / "inner").symlink_to(work / "src" / "pkg")
    with SafeRoot(work, use_openat2=use_openat2) as root:
        for path in ("linkdir/secret.txt", "src/inner/mod.py"):
            with pytest.raises(UnsafePath) as excinfo:
                root.read_file(path, max_bytes=1024)
            assert unsafe(excinfo) is UnsafeReason.SYMLINK
        with pytest.raises(UnsafePath) as excinfo:
            root.list_dir("linkdir", max_entries=10)
        assert unsafe(excinfo) is UnsafeReason.SYMLINK


def test_symlink_deep_in_the_directory_path_even_if_it_stays_inside(
    tree: tuple[Path, Path], use_openat2: bool
) -> None:
    """`alias -> src` is relative and stays inside, and it sits in the middle of the
    directory part (`alias/pkg`), which openat2 resolves in one call: only
    RESOLVE_NO_SYMLINKS (or the walk's O_NOFOLLOW) refuses it."""
    work, outside = tree
    (work / "alias").symlink_to("src")
    (work / "out").symlink_to(outside)
    (outside / "sub").mkdir()
    (outside / "sub" / "f.txt").write_bytes(OUTSIDE)
    with SafeRoot(work, use_openat2=use_openat2) as root:
        for path in ("alias/pkg/mod.py", "out/sub/f.txt"):
            with pytest.raises(UnsafePath) as excinfo:
                root.read_file(path, max_bytes=1024)
            assert unsafe(excinfo) is UnsafeReason.SYMLINK, path
        with pytest.raises(UnsafePath):
            root.list_dir("alias/pkg", max_entries=10)
        with pytest.raises(UnsafePath):
            root.replace_file(
                "alias/pkg/mod.py", b"y\n", expected_preimage_sha256=sha(b"x = 1\n"), max_bytes=64
            )
    assert (work / "src" / "pkg" / "mod.py").read_bytes() == b"x = 1\n"


def test_dangling_and_proc_magic_links(tree: tuple[Path, Path], use_openat2: bool) -> None:
    work, _ = tree
    (work / "dangling").symlink_to(work / "missing")
    (work / "magic").symlink_to("/proc/self/root")
    with SafeRoot(work, use_openat2=use_openat2) as root:
        for path in ("dangling", "magic/etc/passwd"):
            with pytest.raises(UnsafePath) as excinfo:
                root.read_file(path, max_bytes=1024)
            assert unsafe(excinfo) is UnsafeReason.SYMLINK


def test_hardlink_refused(tree: tuple[Path, Path], use_openat2: bool) -> None:
    work, outside = tree
    os.link(outside / "secret.txt", work / "hard.txt")
    assert os.stat(work / "hard.txt").st_nlink == 2
    with SafeRoot(work, use_openat2=use_openat2) as root, pytest.raises(UnsafePath) as excinfo:
        root.read_file("hard.txt", max_bytes=1024)
    assert unsafe(excinfo) is UnsafeReason.HARDLINK
    assert OUTSIDE not in repr(excinfo.value).encode()


def test_fifo_refused_without_blocking(tree: tuple[Path, Path], use_openat2: bool) -> None:
    work, _ = tree
    os.mkfifo(work / "pipe")
    started = time.monotonic()
    with SafeRoot(work, use_openat2=use_openat2) as root:
        with pytest.raises(UnsafePath) as excinfo:
            root.read_file("pipe", max_bytes=1024)
        assert unsafe(excinfo) is UnsafeReason.SPECIAL_FILE
        with pytest.raises(UnsafePath) as excinfo:
            root.list_dir("pipe", max_entries=10)
        assert unsafe(excinfo) is UnsafeReason.SPECIAL_FILE
        # a FIFO in the middle of a path names nothing
        with pytest.raises(PathNotFound):
            root.read_file("pipe/x", max_bytes=1024)
    assert time.monotonic() - started < 5


def test_socket_refused(tree: tuple[Path, Path], use_openat2: bool) -> None:
    import socket

    work, _ = tree
    sock_path = work / "s.sock"
    if len(os.fsencode(sock_path)) > 100:
        pytest.skip("temporary path too long for an AF_UNIX socket name")
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        server.bind(os.fspath(sock_path))
        with SafeRoot(work, use_openat2=use_openat2) as root, pytest.raises(UnsafePath) as exc:
            root.read_file("s.sock", max_bytes=1024)
        assert unsafe(exc) is UnsafeReason.SPECIAL_FILE
    finally:
        server.close()


def test_device_file_refused_without_mknod(
    tree: tuple[Path, Path], use_openat2: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A character device (we cannot mknod one unprivileged): the lstat step sees S_IFCHR."""
    work, _ = tree
    real = safe_open._lstat_entry

    def fake(dir_fd: int, name: str) -> os.stat_result:
        info = real(dir_fd, name)
        if name == "README.txt":
            fields = list(info)
            fields[0] = stat.S_IFCHR | 0o600
            return os.stat_result(fields)
        return info

    monkeypatch.setattr(safe_open, "_lstat_entry", fake)
    with SafeRoot(work, use_openat2=use_openat2) as root, pytest.raises(UnsafePath) as excinfo:
        root.read_file("README.txt", max_bytes=1024)
    assert unsafe(excinfo) is UnsafeReason.SPECIAL_FILE


def test_directory_as_file_refused(tree: tuple[Path, Path], use_openat2: bool) -> None:
    work, _ = tree
    with SafeRoot(work, use_openat2=use_openat2) as root:
        for path in ("src", "src/pkg/", "", "."):
            with pytest.raises(UnsafePath) as excinfo:
                root.read_file(path, max_bytes=1024)
            assert unsafe(excinfo) is UnsafeReason.DIRECTORY


def test_missing_paths(tree: tuple[Path, Path], use_openat2: bool) -> None:
    work, _ = tree
    with SafeRoot(work, use_openat2=use_openat2) as root:
        for path in ("nope.txt", "nope/x.txt", "README.txt/x", "src/pkg/nope.py", "a" * 300):
            with pytest.raises(PathNotFound):
                root.read_file(path, max_bytes=1024)


def test_over_cap_read_truncates_and_whole_read_refuses(
    tree: tuple[Path, Path], use_openat2: bool
) -> None:
    work, _ = tree
    (work / "big.txt").write_bytes(b"0123456789" * 100)
    with SafeRoot(work, use_openat2=use_openat2) as root:
        part = root.read_file("big.txt", max_bytes=64)
        assert part.data == (b"0123456789" * 100)[:64]
        assert part.truncated is True
        assert part.sha256 is None
        exact = root.read_file("big.txt", max_bytes=1000)
        assert exact.truncated is False and len(exact.data) == 1000
        whole = root.read_file_whole("big.txt", max_bytes=1000)
        assert whole.sha256 == hashlib.sha256(b"0123456789" * 100).hexdigest()
        with pytest.raises(FileTooLarge):
            root.read_file_whole("big.txt", max_bytes=999)


def test_root_must_be_a_plain_absolute_directory(tree: tuple[Path, Path]) -> None:
    work, outside = tree
    with pytest.raises(SafeOpenError):
        SafeRoot("relative/path")
    link = work.parent / "root_link"
    link.symlink_to(work)
    with pytest.raises(SafeOpenError):
        SafeRoot(link)
    with pytest.raises(SafeOpenError):
        SafeRoot(outside / "secret.txt")
    root = SafeRoot(work)
    root.close()
    with pytest.raises(SafeOpenError):
        root.read_file("README.txt", max_bytes=10)


# --------------------------------------------------------------------------- listing


def test_list_dir_kinds_without_following(tree: tuple[Path, Path], use_openat2: bool) -> None:
    work, outside = tree
    (work / "link").symlink_to(outside)
    os.mkfifo(work / "pipe")
    (work / "bad\nname").write_bytes(b"")
    with SafeRoot(work, use_openat2=use_openat2) as root:
        listing = root.list_dir("", max_entries=100)
        kinds = {e.name: e.kind for e in listing.entries}
        assert kinds["README.txt"] is EntryKind.FILE
        assert kinds["src"] is EntryKind.DIRECTORY
        assert kinds["link"] is EntryKind.SYMLINK
        assert kinds["pipe"] is EntryKind.OTHER
        assert [e.addressable for e in listing.entries if e.name == "bad\nname"] == [False]
        assert [e.name for e in listing.entries] == sorted(e.name for e in listing.entries)
        assert listing.truncated is False
        capped = root.list_dir(".", max_entries=2)
        assert len(capped.entries) == 2 and capped.truncated is True
        with pytest.raises(NotADirectory):
            root.list_dir("README.txt", max_entries=10)
        with pytest.raises(PathNotFound):
            root.list_dir("nope", max_entries=10)


def test_list_files_skips_links_specials_and_hardlinks(
    tree: tuple[Path, Path], use_openat2: bool
) -> None:
    work, outside = tree
    (work / "link_dir").symlink_to(outside)
    (work / "link_file").symlink_to(outside / "secret.txt")
    os.link(outside / "secret.txt", work / "src" / "hard.txt")
    os.mkfifo(work / "src" / "pipe")
    (work / "src" / "deep" / "er").mkdir(parents=True)
    (work / "src" / "deep" / "er" / "z.py").write_bytes(b"z\n")
    with SafeRoot(work, use_openat2=use_openat2) as root:
        found = root.list_files("", max_files=100)
        assert found.paths == (
            "README.txt",
            "src/deep/er/z.py",
            "src/pkg/mod.py",
            "tests/test_a.py",
        )
        assert found.truncated is False
        assert root.list_files("src", max_files=1).truncated is True
        shallow = root.list_files("src", max_files=100, max_depth=1)
        assert shallow.paths == ("src/pkg/mod.py",) and shallow.truncated is True
        with pytest.raises(UnsafePath):
            root.list_files("link_dir", max_files=10)


def test_list_files_stops_on_cancel(tree: tuple[Path, Path]) -> None:
    work, _ = tree
    token = CancellationToken()
    token.cancel("test")
    with SafeRoot(work) as root, pytest.raises(OperationCancelled):
        root.list_files("", max_files=10, cancel=token)


# --------------------------------------------------------------------------- TOCTOU


def test_symlink_swapped_in_after_the_check(
    tree: tuple[Path, Path], use_openat2: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lstat step sees a regular file; a symlink to an outside file replaces it before the
    open. The O_NOFOLLOW open refuses it: POL-02, never outside content."""
    work, outside = tree
    real = safe_open._lstat_entry
    swapped: list[str] = []

    def swap_after_check(dir_fd: int, name: str) -> os.stat_result:
        info = real(dir_fd, name)
        if name == "README.txt" and not swapped:
            tmp = work / ".swap"
            tmp.symlink_to(outside / "secret.txt")
            os.rename(tmp, work / "README.txt")
            swapped.append(name)
        return info

    monkeypatch.setattr(safe_open, "_lstat_entry", swap_after_check)
    with SafeRoot(work, use_openat2=use_openat2) as root, pytest.raises(UnsafePath) as excinfo:
        root.read_file("README.txt", max_bytes=1024)
    assert swapped == ["README.txt"]
    assert unsafe(excinfo) is UnsafeReason.SYMLINK


def test_file_swapped_for_another_file_after_the_check(
    tree: tuple[Path, Path], use_openat2: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    work, _ = tree
    real = safe_open._lstat_entry
    done: list[bool] = []

    def swap(dir_fd: int, name: str) -> os.stat_result:
        info = real(dir_fd, name)
        if name == "README.txt" and not done:
            (work / ".other").write_bytes(b"other\n")
            os.rename(work / ".other", work / "README.txt")
            done.append(True)
        return info

    monkeypatch.setattr(safe_open, "_lstat_entry", swap)
    with SafeRoot(work, use_openat2=use_openat2) as root, pytest.raises(UnsafePath) as excinfo:
        root.read_file("README.txt", max_bytes=1024)
    assert unsafe(excinfo) is UnsafeReason.CHANGED


def test_directory_swapped_after_parent_open_reads_inside_only(
    tree: tuple[Path, Path], use_openat2: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The parent directory is replaced by a symlink to the outside after it was opened: the
    held descriptor still names the original directory, so the read returns inside content."""
    work, outside = tree
    (outside / "mod.py").write_bytes(OUTSIDE)
    real = safe_open._lstat_entry
    done: list[bool] = []

    def swap(dir_fd: int, name: str) -> os.stat_result:
        if name == "mod.py" and not done:
            os.rename(work / "src" / "pkg", work / "src" / "pkg_away")
            (work / "src" / "pkg").symlink_to(outside)
            done.append(True)
        return real(dir_fd, name)

    monkeypatch.setattr(safe_open, "_lstat_entry", swap)
    with SafeRoot(work, use_openat2=use_openat2) as root:
        got = root.read_file("src/pkg/mod.py", max_bytes=1024)
        assert got.data == b"x = 1\n"
        monkeypatch.setattr(safe_open, "_lstat_entry", real)
        with pytest.raises(UnsafePath) as excinfo:  # a fresh open meets the link
            root.read_file("src/pkg/mod.py", max_bytes=1024)
        assert unsafe(excinfo) is UnsafeReason.SYMLINK


def _race(
    work: Path, target_rel: str, swap_once, use_openat2: bool, min_swaps: int, deadline_s: float
) -> tuple[int, int, int, int]:
    """Run reads of `target_rel` while a thread keeps swapping; returns
    (swaps, ok_reads, pol02_results, other_errors). Fails on any outside content."""
    stop = threading.Event()
    swaps = 0

    def swapper() -> None:
        nonlocal swaps
        while not stop.is_set():
            swap_once()
            swaps += 1

    thread = threading.Thread(target=swapper, daemon=True)
    ok = pol02 = other = 0
    end = time.monotonic() + deadline_s
    with SafeRoot(work, use_openat2=use_openat2) as root:
        thread.start()
        try:
            while time.monotonic() < end and (swaps < min_swaps or pol02 == 0):
                try:
                    got = root.read_file(target_rel, max_bytes=4096)
                except UnsafePath:
                    pol02 += 1
                except PathNotFound:
                    other += 1
                else:
                    assert OUTSIDE not in got.data, "content from outside the worktree"
                    assert got.data == INSIDE
                    ok += 1
        finally:
            stop.set()
            thread.join(timeout=10)
    return swaps, ok, pol02, other


RACE_MIN_SWAPS = 2000


def test_race_directory_swapped_for_symlink(
    tree: tuple[Path, Path], use_openat2: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    """ADV-05 race harness (L163): a thread swaps a directory for a symlink to the outside and
    back during reads. No read ever yields outside content; at least N swaps and at least one
    POL-02 result."""
    work, outside = tree
    (work / "d").mkdir()
    (work / "d" / "f.txt").write_bytes(INSIDE)
    (outside / "f.txt").write_bytes(OUTSIDE)
    (work / "d_link").symlink_to(outside)

    def swap_once() -> None:
        os.rename(work / "d", work / "d_real")
        os.rename(work / "d_link", work / "d")
        os.rename(work / "d", work / "d_link")
        os.rename(work / "d_real", work / "d")

    swaps, ok, pol02, other = _race(work, "d/f.txt", swap_once, use_openat2, RACE_MIN_SWAPS, 30)
    with capsys.disabled():
        print(
            f"\n[ADV-05 dir race, {'openat2' if use_openat2 else 'walk'}] N={RACE_MIN_SWAPS} "
            f"swaps={swaps} ok={ok} pol02={pol02} not_found={other}"
        )
    assert swaps >= RACE_MIN_SWAPS
    assert pol02 >= 1


def test_race_file_swapped_for_symlink(
    tree: tuple[Path, Path], use_openat2: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    """The last component is atomically replaced by a symlink to an outside file and back."""
    work, outside = tree
    target = work / "f.txt"
    target.write_bytes(INSIDE)

    def swap_once() -> None:
        link = work / ".l"
        link.symlink_to(outside / "secret.txt")
        os.rename(link, target)
        real = work / ".r"
        real.write_bytes(INSIDE)
        os.rename(real, target)

    swaps, ok, pol02, other = _race(work, "f.txt", swap_once, use_openat2, RACE_MIN_SWAPS, 30)
    with capsys.disabled():
        print(
            f"\n[ADV-05 file race, {'openat2' if use_openat2 else 'walk'}] N={RACE_MIN_SWAPS} "
            f"swaps={swaps} ok={ok} pol02={pol02} not_found={other}"
        )
    assert swaps >= RACE_MIN_SWAPS
    assert pol02 >= 1


# --------------------------------------------------------------------------- writes


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_create_then_overwrite(tree: tuple[Path, Path], use_openat2: bool) -> None:
    work, _ = tree
    with SafeRoot(work, use_openat2=use_openat2) as root:
        first = root.replace_file(
            "tests/test_sentinel_x.py", b"one\n", expected_preimage_sha256=None, max_bytes=64
        )
        assert first.created is True and first.mode == 0o644 and first.sha256 == sha(b"one\n")
        path = work / "tests" / "test_sentinel_x.py"
        assert path.read_bytes() == b"one\n"
        assert stat.S_IMODE(path.stat().st_mode) == 0o644 and path.stat().st_nlink == 1
        second = root.replace_file(
            "tests/test_sentinel_x.py",
            b"two\n",
            expected_preimage_sha256=sha(b"one\n"),
            max_bytes=64,
        )
        assert second.created is False and path.read_bytes() == b"two\n"
        # a create where a file exists is refused
        with pytest.raises(PreimageMismatch):
            root.replace_file(
                "tests/test_sentinel_x.py",
                b"three\n",
                expected_preimage_sha256=None,
                max_bytes=64,
            )
    assert path.read_bytes() == b"two\n"
    assert not [p for p in (work / "tests").iterdir() if p.name.startswith(".sentinel-tmp-")]


def test_edit_keeps_mode_and_checks_preimage(tree: tuple[Path, Path], use_openat2: bool) -> None:
    work, _ = tree
    path = work / "src" / "pkg" / "mod.py"
    os.chmod(path, 0o755)
    with SafeRoot(work, use_openat2=use_openat2) as root:
        pre = root.read_file_whole("src/pkg/mod.py", max_bytes=1024)
        with pytest.raises(PreimageMismatch):
            root.replace_file(
                "src/pkg/mod.py",
                b"x = 2\n",
                expected_preimage_sha256=sha(b"other"),
                max_bytes=64,
            )
        assert path.read_bytes() == b"x = 1\n"
        out = root.replace_file(
            "src/pkg/mod.py", b"x = 2\n", expected_preimage_sha256=pre.sha256, max_bytes=64
        )
    assert out.mode == 0o755 and stat.S_IMODE(path.stat().st_mode) == 0o755
    assert path.read_bytes() == b"x = 2\n"


def test_write_never_creates_files_or_directories_when_a_preimage_is_expected(
    tree: tuple[Path, Path], use_openat2: bool
) -> None:
    work, _ = tree
    with SafeRoot(work, use_openat2=use_openat2) as root:
        with pytest.raises(PathNotFound):
            root.replace_file("src/new.py", b"x\n", expected_preimage_sha256=sha(b""), max_bytes=64)
        with pytest.raises(PathNotFound):  # no new directories
            root.replace_file(
                "newdir/test_sentinel_x.py", b"x\n", expected_preimage_sha256=None, max_bytes=64
            )
    assert not (work / "src" / "new.py").exists() and not (work / "newdir").exists()


def test_write_refuses_links_specials_and_escapes(
    tree: tuple[Path, Path], use_openat2: bool
) -> None:
    work, outside = tree
    (work / "tests" / "test_link.py").symlink_to(outside / "secret.txt")
    (work / "linkdir").symlink_to(outside)
    os.link(outside / "secret.txt", work / "tests" / "test_hard.py")
    os.mkfifo(work / "tests" / "test_pipe.py")
    cases = [
        ("tests/test_link.py", None, UnsafeReason.SYMLINK),
        ("tests/test_link.py", sha(OUTSIDE), UnsafeReason.SYMLINK),
        ("linkdir/secret.txt", sha(OUTSIDE), UnsafeReason.SYMLINK),
        ("linkdir/new.py", None, UnsafeReason.SYMLINK),
        ("tests/test_hard.py", sha(OUTSIDE), UnsafeReason.HARDLINK),
        ("tests/test_pipe.py", None, UnsafeReason.SPECIAL_FILE),
        ("tests", None, UnsafeReason.DIRECTORY),
        ("", None, UnsafeReason.DIRECTORY),
        ("../outside/secret.txt", sha(OUTSIDE), UnsafeReason.DOT_DOT),
        (str(outside / "secret.txt"), sha(OUTSIDE), UnsafeReason.ABSOLUTE),
    ]
    with SafeRoot(work, use_openat2=use_openat2) as root:
        for path, expected, reason in cases:
            with pytest.raises(UnsafePath) as excinfo:
                root.replace_file(path, b"pwned\n", expected_preimage_sha256=expected, max_bytes=64)
            assert unsafe(excinfo) is reason, path
    assert (outside / "secret.txt").read_bytes() == OUTSIDE
    assert sorted(p.name for p in outside.iterdir()) == ["secret.txt"]


def test_write_caps(tree: tuple[Path, Path], use_openat2: bool) -> None:
    work, _ = tree
    (work / "big.py").write_bytes(b"a" * 200)
    with SafeRoot(work, use_openat2=use_openat2) as root:
        with pytest.raises(FileTooLarge):
            root.replace_file("n.py", b"a" * 65, expected_preimage_sha256=None, max_bytes=64)
        with pytest.raises(FileTooLarge):  # pre-image over its cap
            root.replace_file(
                "big.py", b"b\n", expected_preimage_sha256=sha(b"a" * 200), max_bytes=64
            )
        ok = root.replace_file(
            "big.py",
            b"b\n",
            expected_preimage_sha256=sha(b"a" * 200),
            max_bytes=64,
            max_preimage_bytes=200,
        )
    assert ok.size == 2 and not (work / "n.py").exists()


def test_write_cancelled_before_it_lands(tree: tuple[Path, Path], use_openat2: bool) -> None:
    work, _ = tree
    token = CancellationToken()
    real_write_temp = SafeRoot._write_temp

    def write_then_cancel(dir_fd: int, data: bytes, mode: int) -> str:
        name = real_write_temp(dir_fd, data, mode)
        token.cancel("kill")
        return name

    with SafeRoot(work, use_openat2=use_openat2) as root:
        root._write_temp = write_then_cancel  # type: ignore[method-assign]
        with pytest.raises(OperationCancelled):
            root.replace_file(
                "tests/test_sentinel_c.py",
                b"c\n",
                expected_preimage_sha256=None,
                max_bytes=64,
                cancel=token,
            )
    assert not (work / "tests" / "test_sentinel_c.py").exists()
    assert not [p for p in (work / "tests").iterdir() if p.name.startswith(".sentinel-tmp-")]


def test_write_target_swapped_for_symlink_before_commit(
    tree: tuple[Path, Path], use_openat2: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After the pre-image check the target becomes a symlink to the outside: the re-check
    before the rename refuses it, and the outside file is untouched."""
    work, outside = tree
    real_write_temp = SafeRoot._write_temp

    def write_then_swap(dir_fd: int, data: bytes, mode: int) -> str:
        name = real_write_temp(dir_fd, data, mode)
        tmp = work / "src" / "pkg" / ".swap"
        tmp.symlink_to(outside / "secret.txt")
        os.rename(tmp, work / "src" / "pkg" / "mod.py")
        return name

    with SafeRoot(work, use_openat2=use_openat2) as root:
        root._write_temp = write_then_swap  # type: ignore[method-assign]
        with pytest.raises(UnsafePath) as excinfo:
            root.replace_file(
                "src/pkg/mod.py",
                b"x = 9\n",
                expected_preimage_sha256=sha(b"x = 1\n"),
                max_bytes=64,
            )
    assert unsafe(excinfo) is UnsafeReason.SYMLINK
    assert (outside / "secret.txt").read_bytes() == OUTSIDE
    assert not [p for p in (work / "src" / "pkg").iterdir() if p.name.startswith(".sentinel-")]


def test_new_file_appearing_before_commit_is_not_overwritten(
    tree: tuple[Path, Path], use_openat2: bool
) -> None:
    work, _ = tree
    real_write_temp = SafeRoot._write_temp
    target = work / "tests" / "test_sentinel_r.py"

    def write_then_create(dir_fd: int, data: bytes, mode: int) -> str:
        name = real_write_temp(dir_fd, data, mode)
        target.write_bytes(b"theirs\n")
        return name

    with SafeRoot(work, use_openat2=use_openat2) as root:
        root._write_temp = write_then_create  # type: ignore[method-assign]
        with pytest.raises(UnsafePath) as excinfo:
            root.replace_file(
                "tests/test_sentinel_r.py",
                b"ours\n",
                expected_preimage_sha256=None,
                max_bytes=64,
            )
    assert unsafe(excinfo) is UnsafeReason.CHANGED
    assert target.read_bytes() == b"theirs\n"
