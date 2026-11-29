# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Verify a held-out hand-over against the committed SHA256SUMS before anyone reads a file.

Never prints file contents, and never prints hashes of unlisted files. Output is one status line
per listed path (OK, MISMATCH, MISSING, EXTRA), counts, and a final PASS or FAIL.

Usage:
  heldout_reveal_check.py HANDOVER_DIR [--committed FILE] [--library DIR]
  heldout_reveal_check.py --repo-copy [--committed FILE] [--library DIR]
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path, PurePosixPath

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_COMMITTED = REPO_ROOT / "fixtures" / "heldout" / "SHA256SUMS"
DEFAULT_LIBRARY = REPO_ROOT / "fixtures" / "roombook"
DEFAULT_REPO_HELDOUT = REPO_ROOT / "fixtures" / "heldout"

_LINE = re.compile(r"([0-9a-f]{64})  (\S.*)")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_committed(data: bytes) -> tuple[list[tuple[str, str]], list[str]]:
    """Return (entries, errors); entries are (hash, relative posix path)."""
    entries: list[tuple[str, str]] = []
    errors: list[str] = []
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return [], ["committed list is not UTF-8"]
    for no, line in enumerate(text.split("\n"), 1):
        if line == "":
            continue
        m = _LINE.fullmatch(line)
        if m is None:
            errors.append(f"line {no}: malformed")
            continue
        rel = m.group(2)
        pp = PurePosixPath(rel)
        if pp.is_absolute() or ".." in pp.parts or "\\" in rel:
            errors.append(f"line {no}: unsafe path")
            continue
        entries.append((m.group(1), rel))
    if not entries and not errors:
        errors.append("committed list is empty")
    return entries, errors


def _unlisted(root: Path, listed: set[str], tops: tuple[str, ...]) -> list[str]:
    """Files under the given top-level folders that the list does not name."""
    extra: list[str] = []
    for path in sorted(root.rglob("*")):
        if not (path.is_file() or path.is_symlink()):
            continue
        rel = path.relative_to(root).as_posix()
        if rel in listed:
            continue
        top = rel.split("/", 1)[0]
        if "/" in rel and any(re.fullmatch(t, top) for t in tops):
            extra.append(rel)
    return extra


def check(
    handover: Path | None,
    committed: Path,
    library: Path,
    repo_heldout: Path = DEFAULT_REPO_HELDOUT,
) -> tuple[bool, list[str]]:
    """Run the check. handover None means --repo-copy. Returns (passed, output lines)."""
    out: list[str] = []
    ok = True
    try:
        data = committed.read_bytes()
    except OSError:
        return False, [f"cannot read committed list: {committed}", "REVEAL CHECK: FAIL"]
    entries, errors = parse_committed(data)
    for err in errors:
        out.append(f"BAD COMMITTED LIST: {err}")
        ok = False

    repo_mode = handover is None
    root = repo_heldout if handover is None else handover
    if not repo_mode:
        theirs = root / "SHA256SUMS"
        if not theirs.is_file() or theirs.read_bytes() != data:
            out.append("COMMITMENT MISMATCH: hand-over SHA256SUMS differs from the committed list")
            ok = False

    counts = {"OK": 0, "MISMATCH": 0, "MISSING": 0, "EXTRA": 0}

    def emit(status: str, rel: str) -> None:
        nonlocal ok
        counts[status] += 1
        out.append(f"{status} {rel}")
        if status != "OK":
            ok = False

    for digest, rel in entries:
        is_base = rel.startswith("base/")
        if repo_mode and is_base:
            # The repository keeps no base/ copy: the library stands in for it.
            lib_file = library / rel[len("base/"):]
            if not lib_file.is_file():
                emit("MISSING", rel)
            else:
                emit("OK" if _sha256(lib_file) == digest else "MISMATCH", rel)
            continue
        target = root / rel
        if target.is_symlink():
            # A link could stand in for a file elsewhere: only regular files count.
            emit("MISMATCH", rel)
            continue
        if not target.is_file():
            emit("MISSING", rel)
            continue
        status = "OK" if _sha256(target) == digest else "MISMATCH"
        if status == "OK" and is_base:
            lib_file = library / rel[len("base/"):]
            if not lib_file.is_file() or _sha256(lib_file) != digest:
                status = "MISMATCH"
        emit(status, rel)

    listed = {r for _, r in entries}
    tops = (r"S\d+",) if repo_mode else (r"base", r"S\d+")
    for rel in _unlisted(root, listed, tops):
        emit("EXTRA", rel)

    out.append(
        f"counts: OK={counts['OK']} MISMATCH={counts['MISMATCH']} "
        f"MISSING={counts['MISSING']} EXTRA={counts['EXTRA']}"
    )
    out.append("REVEAL CHECK: PASS" if ok else "REVEAL CHECK: FAIL")
    return ok, out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Check a held-out hand-over against the commitment.")
    p.add_argument("handover", nargs="?", type=Path, help="hand-over folder")
    p.add_argument("--repo-copy", action="store_true",
                   help="check fixtures/heldout/S*/ in the repository instead")
    p.add_argument("--committed", type=Path, default=DEFAULT_COMMITTED)
    p.add_argument("--library", type=Path, default=DEFAULT_LIBRARY)
    p.add_argument("--repo-heldout", type=Path, default=DEFAULT_REPO_HELDOUT,
                   help=argparse.SUPPRESS)
    args = p.parse_args(argv)
    if args.repo_copy == (args.handover is not None):
        p.error("give either HANDOVER_DIR or --repo-copy")
    passed, lines = check(None if args.repo_copy else args.handover, args.committed,
                          args.library, args.repo_heldout)
    print("\n".join(lines))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
