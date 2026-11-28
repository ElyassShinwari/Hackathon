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

`curate_sample` copies nothing unless P4-08's export gate (POL-27, `sentinel.audit.export_gate`,
resolved at call time) clears the exact bytes of the trace and of every blob it references: this
module has no secret scan of its own and no gate parameter, so no other check can stand in.
Until the gate module exists it refuses ("POL-27 export gate not available").
"""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from sentinel.audit.blobs import BlobRefused, read_blob, write_blob
from sentinel.audit.check import _blob_refs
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


def _resolve_gate() -> Callable[[bytes, dict[str, bytes]], tuple[bool, Sequence[str]]]:
    """P4-08's POL-27 export gate, looked up at call time: `sentinel.audit.export_gate` must
    provide `check_export(trace_bytes, blobs) -> (allowed, findings)`. Until it does, refuse."""
    try:
        module = importlib.import_module("sentinel.audit.export_gate")
        gate = module.check_export
    except (ImportError, AttributeError):
        raise SampleRefused("POL-27 export gate not available") from None
    return gate  # type: ignore[no-any-return]


def _referenced_blobs(data: bytes, source: StorageLayout) -> dict[str, bytes]:
    """Every blob the trace references, read strictly from the source store; one that is
    missing or altered refuses the sample (16 L-J20)."""
    refs: set[str] = set()
    for raw in data.split(b"\n"):
        if not raw.strip():
            continue
        try:
            doc = json.loads(raw)
        except ValueError:
            continue
        if isinstance(doc, dict):
            refs.update(v for _, v in _blob_refs(doc.get("data")) if isinstance(v, str))
    blobs: dict[str, bytes] = {}
    for ref in sorted(refs):
        try:
            blobs[ref] = read_blob(source, ref)
        except BlobRefused as exc:
            raise SampleRefused(f"a referenced blob cannot be exported: {exc}") from None
    return blobs


def curate_sample(
    trace: Path, destination: Path, *, run_id: str, label: str, source_data_dir: Path
) -> Path:
    """Copy one trace and the blobs it references into a new sample directory, after P4-08's
    POL-27 export gate cleared exactly those bytes (L-J14, L-J20). There is no way to pass a
    different gate. `destination` must not exist. The manifest is written on the exported copy."""
    gate = _resolve_gate()
    if destination.exists():
        raise SampleRefused("the destination already exists")
    data = _read(trace)
    try:
        first = json.loads(data.split(b"\n", 1)[0])
    except ValueError:
        raise SampleRefused("the trace's first line is not JSON") from None
    if not isinstance(first, dict) or first.get("run_id") != run_id:
        raise SampleRefused("the run ID does not match the trace")
    blobs = _referenced_blobs(data, StorageLayout(Path(source_data_dir)))
    allowed, findings = gate(data, blobs)
    if not allowed:
        raise SampleRefused("the export gate refused the trace: " + "; ".join(findings[:5]))
    layout = StorageLayout(destination)
    target = layout.run_trace_path(run_id)
    target.parent.mkdir(parents=True)
    target.write_bytes(data)
    for blob in blobs.values():
        write_blob(layout, blob)
    (destination / LABEL_NAME).write_text(
        f"{label}\nA curated sample trace. Verify with `sentinel trace verify --no-key`: "
        "structure only, HMAC not checked (no key). This is not tamper evidence.\n",
        encoding="utf-8",
    )
    write_manifest(destination)
    return destination
