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

`curate_sample` builds the sample (the trace, every blob it references, the label and the
manifest) in a private staging directory under the data directory, then hands that directory to
P4-08's export gate, `export_artefact` (POL-27, `sentinel.audit.export_gate`, resolved at call
time): the same path as `sentinel export`, with the keyed verify against the source data
directory, the scripted rule (L48, L250: a scripted sample goes only into `traces/scripted/`),
the `repo_id` allowlist (L-J14), the destination allowlist (L242 H6), both scanners over every
file and the `export.checked` records (L-J10). Nothing is written into the repository unless the
gate allows all of it (RT-REC-23). This module has no scan or check of its own and no gate
parameter, so nothing can stand in for the gate; without the gate module it refuses ("POL-27
export gate not available").
"""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Final

from sentinel.audit.blobs import BlobRefused, blob_refs, read_blob, write_blob
from sentinel.audit.safeio import UnsafeFile, open_regular
from sentinel.domain.common import is_ulid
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

#: `.txt`, so that the export gate's extension rule (L242) admits it like every other file.
MANIFEST_NAME: Final = "MANIFEST.sha256.txt"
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


def _resolve_gate() -> ModuleType:
    """P4-08's POL-27 export gate module, looked up at call time: it must provide
    `export_artefact` (the one export path) and `_load_settings`. Until it does, refuse."""
    try:
        module = importlib.import_module("sentinel.audit.export_gate")
    except ImportError:
        module = None
    if module is None or not callable(getattr(module, "export_artefact", None)):
        raise SampleRefused("POL-27 export gate not available")
    return module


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
            refs.update(v for _, v in blob_refs(doc.get("data")) if isinstance(v, str))
    blobs: dict[str, bytes] = {}
    for ref in sorted(refs):
        try:
            blobs[ref] = read_blob(source, ref)
        except BlobRefused as exc:
            raise SampleRefused(f"a referenced blob cannot be exported: {exc}") from None
    return blobs


def curate_sample(
    trace: Path,
    destination: Path,
    *,
    run_id: str,
    label: str,
    source_data_dir: Path,
    repo_root: Path | None = None,
    settings: Any = None,
    events: Any = None,
    gitleaks_bin: str = "gitleaks",
) -> Path:
    """Curate one trace and the blobs it references as a sample directory at `destination`,
    through P4-08's export gate (`export_artefact`, the path of `sentinel export`; L-J14, L-J20,
    L242, L250; RT-REC-23). `destination` must not exist and must be an export destination
    inside `repo_root` (default: the settings' project root): `traces/<name>` for a live trace,
    `traces/scripted/<name>` for a scripted one. `settings` default to the loaded configuration;
    `events` is the sink for the `export.checked` records (default: the production sink). The
    manifest is written in staging, so the gate scans it and it lists exactly what was copied."""
    gate = _resolve_gate()
    if settings is None:
        try:
            settings = gate._load_settings()
        except Exception:
            raise SampleRefused("the settings could not be loaded for the export gate") from None
    root = repo_root if repo_root is not None else getattr(settings, "project_root", None)
    if root is None:
        raise SampleRefused("no repository root: a sample is exported only into the repository")
    if os.path.lexists(destination):
        raise SampleRefused("the destination already exists")
    data = _read(trace)
    try:
        first = json.loads(data.split(b"\n", 1)[0])
    except ValueError:
        raise SampleRefused("the trace's first line is not JSON") from None
    if not isinstance(first, dict) or first.get("run_id") != run_id or not is_ulid(run_id):
        raise SampleRefused("the run ID does not match the trace")
    blobs = _referenced_blobs(data, StorageLayout(Path(source_data_dir)))
    staging_root = Path(settings.data_dir) / "export-quarantine"
    try:
        staging_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        staging = Path(tempfile.mkdtemp(prefix="sample-", dir=staging_root))
    except OSError:
        raise SampleRefused("no staging directory could be made under the data directory") from None
    try:
        layout = StorageLayout(staging)
        target = layout.run_trace_path(run_id)
        target.parent.mkdir(parents=True)
        target.write_bytes(data)
        for blob in blobs.values():
            write_blob(layout, blob)
        (staging / LABEL_NAME).write_text(
            f"{label}\nA curated sample trace. Verify with `sentinel trace verify --no-key`: "
            "structure only, HMAC not checked (no key). This is not tamper evidence.\n",
            encoding="utf-8",
        )
        write_manifest(staging)
        verdict = gate.export_artefact(
            settings,
            staging,
            Path(destination),
            repo_root=Path(root),
            source_data_dir=Path(source_data_dir),
            events=events,
            gitleaks_bin=gitleaks_bin,
        )
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    if not verdict.allowed:
        shown = "; ".join(str(f) for f in tuple(verdict.findings)[:5]) or "no finding given"
        raise SampleRefused("the export gate refused the sample: " + shown)
    return destination
