# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Curated sample traces for judges without the audit key (16 L-J6; P3-11 F3).

A judge has no `SENTINEL_AUDIT_KEY`, so the keyed `trace verify` is not available to them. A
curated sample is a data directory holding one trace, its manifest and a label, laid out as
`StorageLayout` expects, so that

    sentinel trace verify --no-key --data-dir <sample dir> <run id>
    sentinel replay --no-key <the trace file inside the sample dir>

work without a key. Both say "HMAC not checked (no key)".

The manifest is an unkeyed SHA-256 list of the sample's files. It shows that the files are the
ones that were curated, if the manifest itself came from a source you trust. Anyone can
recompute it after an edit, so it is not tamper evidence and is never called that.

`curate_sample` copies nothing unless the export gate (P4-08, POL-27) clears the exact bytes: this
module has no secret scan of its own and never writes a raw trace. The gate is a parameter, and a
missing gate refuses.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from sentinel.audit.safeio import UnsafeFile, open_regular
from sentinel.storage.layout import StorageLayout

__all__ = [
    "MANIFEST_NAME",
    "MANIFEST_NOTE",
    "ManifestResult",
    "SampleRefused",
    "check_manifest",
    "curate_sample",
    "write_manifest",
]

MANIFEST_NAME: Final = "MANIFEST.sha256"
LABEL_NAME: Final = "SAMPLE_LABEL.txt"
MANIFEST_NOTE: Final = (
    "# Unkeyed SHA-256 manifest. HMAC not checked (no key). Not tamper evidence: anyone can "
    "recompute it after an edit."
)
_MAX_FILE_BYTES: Final = 64 * 1024 * 1024
_LINE_RE: Final = re.compile(r"^([0-9a-f]{64})  ([A-Za-z0-9._/-]{1,200})$")

#: The export gate: takes the exact bytes, returns (allowed, findings).
Gate = Callable[[bytes], tuple[bool, Sequence[str]]]


class SampleRefused(Exception):
    """The sample was not made; the message is code-written and safe to print."""


@dataclass(frozen=True)
class ManifestResult:
    ok: bool
    findings: tuple[str, ...]


def _read(path: Path) -> bytes:
    try:
        fd = open_regular(path, _MAX_FILE_BYTES)
    except (UnsafeFile, FileNotFoundError, OSError) as exc:
        raise SampleRefused(f"{path.name}: cannot be read as a regular file") from exc
    with os.fdopen(fd, "rb") as handle:
        return handle.read(_MAX_FILE_BYTES + 1)


def _files(directory: Path) -> list[str]:
    found = [
        p.relative_to(directory).as_posix()
        for p in sorted(directory.rglob("*"))
        if p.is_file() and p.name != MANIFEST_NAME
    ]
    return found


def write_manifest(directory: Path) -> Path:
    """Write the unkeyed SHA-256 manifest of every file under `directory` (never itself)."""
    lines = [MANIFEST_NOTE]
    for name in _files(directory):
        if not _LINE_RE.match("0" * 64 + "  " + name):
            raise SampleRefused(f"a file name is not manifest-safe: {name[:60]!r}")
        lines.append(f"{hashlib.sha256(_read(directory / name)).hexdigest()}  {name}")
    target = directory / MANIFEST_NAME
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def check_manifest(directory: Path) -> ManifestResult:
    """Compare the files with the manifest; name every changed, missing or extra file."""
    try:
        text = _read(directory / MANIFEST_NAME).decode("utf-8")
    except (SampleRefused, UnicodeDecodeError):
        return ManifestResult(False, ("the manifest is missing or unreadable",))
    listed: dict[str, str] = {}
    findings: list[str] = []
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith("#") or not line:
            continue
        match = _LINE_RE.match(line)
        if match is None:
            findings.append(f"manifest line {number} is malformed")
            continue
        listed[match.group(2)] = match.group(1)
    present = set(_files(directory))
    for name, digest in sorted(listed.items()):
        if name not in present:
            findings.append(f"{name}: missing")
            continue
        try:
            actual = hashlib.sha256(_read(directory / name)).hexdigest()
        except SampleRefused:
            findings.append(f"{name}: unreadable")
            continue
        if actual != digest:
            findings.append(f"{name}: changed (hash differs from the manifest)")
    findings.extend(f"{name}: not in the manifest" for name in sorted(present - set(listed)))
    return ManifestResult(not findings, tuple(findings))


def curate_sample(
    trace: Path, destination: Path, *, run_id: str, label: str, gate: Gate | None
) -> Path:
    """Copy one trace into a new sample directory, after the export gate cleared its bytes.

    `gate` is P4-08's POL-27 export check; `None` refuses. `destination` must not exist.
    Returns the sample directory (trace, label and manifest)."""
    if gate is None:
        raise SampleRefused("no export gate (POL-27): a raw trace is never copied without one")
    if destination.exists():
        raise SampleRefused("the destination already exists")
    data = _read(trace)
    allowed, findings = gate(data)
    if not allowed:
        raise SampleRefused("the export gate refused the trace: " + "; ".join(findings[:5]))
    layout = StorageLayout(destination)
    target = layout.run_trace_path(run_id)
    target.parent.mkdir(parents=True)
    target.write_bytes(data)
    (destination / LABEL_NAME).write_text(
        f"{label}\nA curated sample trace. Verify with `sentinel trace verify --no-key`: "
        "structure only, HMAC not checked (no key). This is not tamper evidence.\n",
        encoding="utf-8",
    )
    write_manifest(destination)
    return destination
