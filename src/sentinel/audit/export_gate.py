# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""POL-27, the export gate (P4-08 PR 1; 04 §4.2, §9; TH-24; 16 L-J10, L-J14, L-J20).

The only door through which a trace, drill output, report or Trap Pack artefact enters the
repository. `export_artefact` copies the source into a quarantine directory under the data
directory, scans the quarantine bytes, and only after a clean scan copies them (hash compared)
to an allowlisted destination. It fails closed: a missing, wrong-version, failing or timed-out
scanner is DENY. There is no force option.

Scans: (1) gitleaks, pinned, over the quarantine copy, report outside the repository, only the
hit count used; (2) the exact registered values (plain, JSON- and URL-escaped, base64 standard
and URL-safe at three byte offsets, hex) and the redactor's provider token patterns. Findings
name file, line and rule, never the value.

Traces under `traces/` are refused when the run was scripted, when the keyed `verify_trace`
(run here, on the quarantined bytes) does not pass, or when a `repo_id` is not a fixture or H3
repository. A Trap trace is exported only when the pack itself may be committed.

An operator function, never an agent tool (CL rule 7). Until the lead adds the system event
`export.checked` (L-J10), each decision is a line in `<data_dir>/export.log`, never committed.
"""

from __future__ import annotations

import base64
import contextlib
import copy
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from sentinel.audit.verify import verify_trace
from sentinel.domain.common import is_ulid, new_ulid, utc_now
from sentinel.policy.redactor import Redactor
from sentinel.storage.layout import StorageLayout

__all__ = [
    "ALLOWED_DIRS",
    "ALLOWED_FILES",
    "GITLEAKS_VERSION",
    "ExportFinding",
    "ExportVerdict",
    "export_artefact",
]

GITLEAKS_VERSION = "8.30.1"
#: Destination directories (L-J20); the one file below is the fourth entry.
ALLOWED_DIRS: tuple[str, ...] = ("traces", "trap_pack", "tests/trap_pack")
ALLOWED_FILES: tuple[str, ...] = ("tests/integration/reliability/MATRIX_RESULTS.md",)
DEFAULT_MAX_BYTES = 8 * 1024 * 1024
SCAN_TIMEOUT_S = 120.0
FIXTURE_REPO_RE = re.compile(r"^roombook-s\d{2}$")
LOG_NAME = "export.log"
_MIN_NEEDLE = 8
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class ExportFinding:
    """A reason to refuse. Never carries a value or an excerpt."""

    path: str
    line: int | None
    rule: str

    def render(self) -> str:
        where = self.path if self.line is None else f"{self.path}:{self.line}"
        return f"{where}  rule {self.rule}  [value not shown]"


@dataclass(frozen=True, slots=True)
class ExportVerdict:
    allowed: bool
    findings: tuple[ExportFinding, ...] = ()
    copied: tuple[Path, ...] = ()
    #: sha256 of each scanned file, by its path relative to the artefact.
    hashes: dict[str, str] = field(default_factory=dict)


class _Deny(Exception):
    def __init__(self, path: str, rule: str, line: int | None = None) -> None:
        super().__init__(rule)
        self.finding = ExportFinding(path, line, rule)


# --- Needles ------------------------------------------------------------------------------------


def _b64_forms(value: bytes) -> set[str]:
    out: set[str] = set()
    for offset in range(3):
        raw = b"\0" * offset + value
        n = len(raw)
        start = -(-8 * offset // 6)
        end = (n // 3) * 4 + (0, 1, 2)[n % 3]
        for encode in (base64.b64encode, base64.urlsafe_b64encode):
            form = encode(raw).decode("ascii").rstrip("=")[start:end]
            if len(form) >= _MIN_NEEDLE:
                out.add(form)
    return out


def _encoded_needles(values: Iterable[str]) -> list[tuple[str, str]]:
    """(rule, needle) for the base64 and hex forms; plain, URL and JSON forms are the redactor's."""
    out: list[tuple[str, str]] = []
    for value in values:
        raw = value.encode("utf-8")
        out += [("value:base64", f) for f in _b64_forms(raw)]
        hexed = raw.hex()
        out += [("value:hex", hexed), ("value:hex", hexed.upper())]
    return out


def _secret_values(settings: Any) -> list[str]:
    found: list[str] = []
    candidates = list(getattr(settings, "redaction_values", ()) or ())
    candidates += [getattr(settings, "audit_key", None), getattr(settings, "dashboard_token", None)]
    for item in candidates:
        if item is None:
            continue
        value = item.get_secret_value() if hasattr(item, "get_secret_value") else item
        if isinstance(value, str) and len(value) >= _MIN_NEEDLE and value not in found:
            found.append(value)
    return found


def _scan_text(
    rel: str, text: str, redactor: Redactor, encoded: list[tuple[str, str]]
) -> list[ExportFinding]:
    findings: list[ExportFinding] = []
    flagged: set[tuple[int | None, str]] = set()

    def add(line: int | None, rule: str) -> None:
        if (line, rule) not in flagged:
            flagged.add((line, rule))
            findings.append(ExportFinding(rel, line, rule))

    for number, line in enumerate(text.split("\n"), start=1):
        if len(line) < _MIN_NEEDLE:
            continue
        facts = redactor.scan(line)
        if facts.registered_hits:
            add(number, "value:registered")
        for kind in sorted(facts.provider_kinds):
            add(number, f"provider:{kind}")
        for rule, needle in encoded:
            if needle in line:
                add(number, rule)
    # Multi-line material (private-key blocks) is found on the whole text.
    whole = redactor.scan(text)
    if whole.registered_hits and not any(r == "value:registered" for _, r in flagged):
        add(None, "value:registered")
    for kind in sorted(whole.provider_kinds):
        if not any(r == f"provider:{kind}" for _, r in flagged):
            add(None, f"provider:{kind}")
    return findings


#: gitleaks' generic rule flags the hex values of a trace's own integrity fields (04 section 6:
#: chain hashes and the key fingerprint are long hex strings). This allowlist is the narrowest
#: that works: that one rule only, `.jsonl` files only, and only a match that is exactly one of
#: those named fields with a 16 to 64 character hex value. Every provider-specific rule, every
#: other field name and SENTINEL's own exact-value check still apply to the same file. Proposed
#: to the lead for review (P4-08 brief, "False positives"); EXP-04 tests that a planted token in
#: the same file is still blocked.
GITLEAKS_CONFIG = (
    "[extend]\n"
    "useDefault = true\n\n"
    "[[allowlists]]\n"
    'description = "trace integrity fields (hex hash values)"\n'
    'targetRules = ["generic-api-key"]\n'
    'condition = "AND"\n'
    "paths = ['''\\.jsonl$''']\n"
    'regexTarget = "match"\n'
    "regexes = ['''(?i)(?:^|[^a-z0-9_])(?:key_fingerprint|hash|prev_hash|mac)\"?\\s*:\\s*\"?"
    "[0-9a-f]{16,64}\"?$''']\n"
)


# --- gitleaks -----------------------------------------------------------------------------------


def _gitleaks(binary: str, directory: Path, timeout: float) -> list[ExportFinding]:
    """Findings from gitleaks over `directory`. Any scanner failure raises `_Deny`."""
    try:
        version = subprocess.run(  # noqa: S603
            [binary, "version"], capture_output=True, text=True, timeout=timeout, check=False
        )
    except FileNotFoundError:
        raise _Deny("(scanner)", "scanner:missing") from None
    except (OSError, subprocess.SubprocessError):
        raise _Deny("(scanner)", "scanner:error") from None
    if version.returncode != 0 or version.stdout.strip().lstrip("v") != GITLEAKS_VERSION:
        raise _Deny("(scanner)", "scanner:wrong-version")
    with tempfile.TemporaryDirectory(prefix="sentinel-export-report-") as report_dir:
        report = Path(report_dir) / "report.json"
        config = Path(report_dir) / "gitleaks.toml"
        config.write_text(GITLEAKS_CONFIG, "utf-8")
        try:
            run = subprocess.run(  # noqa: S603
                [
                    binary, "dir", str(directory), "--redact", "--no-banner", "--exit-code", "1",
                    "--report-format", "json", "--report-path", str(report), "--log-level", "error",
                    "--config", str(config),
                ],
                capture_output=True, timeout=timeout, check=False,
            )
        except subprocess.TimeoutExpired:
            raise _Deny("(scanner)", "scanner:timeout") from None
        except (OSError, subprocess.SubprocessError):
            raise _Deny("(scanner)", "scanner:error") from None
        if run.returncode == 0:
            return []
        if run.returncode != 1:
            raise _Deny("(scanner)", "scanner:error")
        found: list[ExportFinding] = []
        try:
            rows = json.loads(report.read_text("utf-8"))
        except (OSError, ValueError):
            raise _Deny("(scanner)", "scanner:error") from None
        for row in rows if isinstance(rows, list) else []:
            rule = re.sub(r"[^A-Za-z0-9._-]", "?", str(row.get("RuleID", "unknown")))[:60]
            file = str(row.get("File", ""))
            try:
                rel = Path(file).relative_to(directory).as_posix()
            except ValueError:
                rel = "(unknown)"
            line = row.get("StartLine")
            found.append(ExportFinding(rel, line if isinstance(line, int) else None, f"gitleaks:{rule}"))
        if not found:
            raise _Deny("(scanner)", "scanner:error")
        return found


# --- Destination --------------------------------------------------------------------------------


def _check_destination(repo_root: Path, dest: Path) -> str:
    """The repo-relative POSIX path of an allowed destination, else `_Deny`."""
    if ".." in dest.parts:
        raise _Deny("(destination)", "dest:dotdot")
    root = Path(os.path.realpath(repo_root))
    absolute = dest if dest.is_absolute() else Path.cwd() / dest
    try:
        rel = Path(os.path.normpath(absolute)).relative_to(Path(os.path.normpath(repo_root)))
    except ValueError:
        try:
            rel = Path(os.path.normpath(absolute)).relative_to(root)
        except ValueError:
            raise _Deny("(destination)", "dest:outside-repo") from None
    # No component below the repository root may be a symlink.
    probe = root
    for part in rel.parts:
        probe = probe / part
        if probe.is_symlink():
            raise _Deny("(destination)", "dest:symlink")
    posix = PurePosixPath(rel.as_posix())
    text = posix.as_posix()
    ok = text in ALLOWED_FILES or any(
        text == d or text.startswith(d + "/") for d in ALLOWED_DIRS
    )
    if not ok:
        raise _Deny("(destination)", "dest:not-allowlisted")
    return text


# --- Reading the source -------------------------------------------------------------------------


def _read_regular(path: Path, max_bytes: int, rel: str) -> bytes:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise _Deny(rel, "source:unreadable-or-symlink") from None
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise _Deny(rel, "source:special-file")
        if info.st_size > max_bytes:
            raise _Deny(rel, "source:oversize")
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise _Deny(rel, "source:oversize")
    return data


def _collect(source: Path, max_bytes: int) -> list[tuple[str, Path]]:
    if source.is_symlink():
        raise _Deny(source.name, "source:symlink")
    if source.is_file():
        return [(source.name, source)]
    if not source.is_dir():
        raise _Deny(source.name, "source:not-a-file-or-directory")
    items: list[tuple[str, Path]] = []
    for root, dirs, files in os.walk(source, followlinks=False):
        for name in sorted(dirs + files):
            full = Path(root) / name
            if full.is_symlink():
                raise _Deny(full.relative_to(source).as_posix(), "source:symlink")
        dirs.sort()
        for name in sorted(files):
            full = Path(root) / name
            items.append((full.relative_to(source).as_posix(), full))
    if not items:
        raise _Deny(source.name, "source:empty")
    return items


# --- Trace conditions ---------------------------------------------------------------------------


def _walk(value: Any, key: str | None = None) -> Iterable[tuple[str | None, Any]]:
    yield key, value
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _walk(v, str(k))
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item, key)


def _trace_checks(
    rel: str,
    data: bytes,
    settings: Any,
    source_data_dir: Path | None,
    quarantine: Path,
    h3_repo_ids: frozenset[str],
    pack_committable: bool,
    under_trap: bool,
) -> list[Path]:
    """Refuse conditions for one trace; return the blob files it references (to scan)."""
    stem = Path(rel).name[: -len(".jsonl")]
    if under_trap and not pack_committable:
        raise _Deny(rel, "trace:withheld-pack-licence")
    if source_data_dir is None:
        raise _Deny(rel, "trace:no-data-dir-for-keyed-verify")
    repo_ids: set[str] = set()
    blobs: set[str] = set()
    for number, raw in enumerate(data.split(b"\n"), start=1):
        if not raw.strip():
            continue
        try:
            event = json.loads(raw)
        except ValueError:
            raise _Deny(rel, "trace:malformed-line", number) from None
        for key, value in _walk(event):
            if key == "provenance" and value == "scripted":
                raise _Deny(rel, "trace:scripted", number)
            if key == "repo_id" and isinstance(value, str):
                repo_ids.add(value)
            if key is not None and key.endswith("blob") and isinstance(value, str):
                if _HEX64.match(value):
                    blobs.add(value)
    if not repo_ids:
        raise _Deny(rel, "trace:no-repo-id")
    for repo_id in sorted(repo_ids):
        if not (FIXTURE_REPO_RE.match(repo_id) or repo_id in h3_repo_ids):
            raise _Deny(rel, "trace:repo-not-allowlisted")
    # Keyed verify on the quarantined bytes, in a temporary data directory.
    scratch = Path(tempfile.mkdtemp(prefix="verify-", dir=quarantine))
    layout = StorageLayout(scratch)
    layout.ensure_dirs()
    layout.run_trace_path(stem).write_bytes(data)
    index = StorageLayout(source_data_dir).db_path
    if index.is_file():
        # The backup API, not a file copy: the index may hold unflushed WAL pages.
        try:
            src_db = sqlite3.connect(f"file:{index}?mode=ro", uri=True, timeout=5.0)
            dst_db = sqlite3.connect(layout.db_path)
            try:
                src_db.backup(dst_db)
            finally:
                src_db.close()
                dst_db.close()
        except sqlite3.Error:
            raise _Deny(rel, "trace:index-unreadable") from None
    try:
        view = settings.model_copy(update={"data_dir": scratch})
    except AttributeError:
        view = copy.copy(settings)
        view.data_dir = scratch
    sink = io.StringIO()
    try:
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            code = verify_trace(view, stem, system=False)
    except Exception:
        raise _Deny(rel, "trace:verify-error") from None
    if code != 0:
        raise _Deny(rel, "trace:keyed-verify-failed")
    found: list[Path] = []
    for sha in sorted(blobs):
        path = StorageLayout(source_data_dir).blob_path(sha)
        if not path.is_file():
            raise _Deny(rel, "trace:blob-missing")
        found.append(path)
    return found


# --- The log ------------------------------------------------------------------------------------


def _log(settings: Any, rel: str, digest: str, verdict: str, rule: str) -> None:
    """Operator log (L-J10 interim): hash, verdict, rule. Never a value. Best effort."""
    try:
        path = Path(settings.data_dir) / LOG_NAME
        path.parent.mkdir(parents=True, exist_ok=True)
        row = {"ts": utc_now().isoformat(), "file": rel, "sha256": digest, "verdict": verdict,
               "rule": rule}
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")
    except OSError:
        pass


# --- The gate -----------------------------------------------------------------------------------


def export_artefact(
    settings: Any,
    source: Path,
    dest: Path,
    *,
    repo_root: Path,
    source_data_dir: Path | None = None,
    h3_repo_ids: frozenset[str] = frozenset(),
    pack_committable: bool = False,
    gitleaks_bin: str = "gitleaks",
    max_bytes: int = DEFAULT_MAX_BYTES,
    timeout: float = SCAN_TIMEOUT_S,
    _after_scan: Callable[[Path], None] | None = None,
) -> ExportVerdict:
    """Scan `source` (a file or a directory), and copy it to `dest` only if everything is clean.

    `source_data_dir` is the data directory of the run that wrote a trace (its index database
    and blobs); `settings` supply the audit key and the registered values. Returns a verdict;
    nothing is copied unless `allowed`. `_after_scan` is a test seam only."""
    digests: dict[str, str] = {}
    quarantine_root = Path(settings.data_dir) / "export-quarantine"
    findings: list[ExportFinding] = []
    quarantine: Path | None = None
    try:
        is_dir = Path(source).is_dir() and not Path(source).is_symlink()
        dest_rel = _check_destination(Path(repo_root), Path(dest))
        if (Path(os.path.realpath(repo_root)) / dest_rel).exists() or os.path.lexists(
            Path(repo_root) / dest_rel
        ):
            raise _Deny("(destination)", "dest:exists-no-overwrite")
        items = _collect(Path(source), max_bytes)
        quarantine_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(quarantine_root, 0o700)
        quarantine = quarantine_root / new_ulid()
        quarantine.mkdir(mode=0o700)
        payload = quarantine / "payload"
        payload.mkdir(mode=0o700)
        values = _secret_values(settings)
        redactor = Redactor(values)
        encoded = _encoded_needles(values)
        under_traces = dest_rel == "traces" or dest_rel.startswith("traces/")
        under_trap = dest_rel == "traces/trap" or dest_rel.startswith("traces/trap/")
        blob_copies: list[tuple[str, Path]] = []
        for rel, path in items:
            data = _read_regular(path, max_bytes, rel)
            target = payload / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            digests[rel] = hashlib.sha256(data).hexdigest()
            findings += _scan_text(rel, data.decode("utf-8", "replace"), redactor, encoded)
            if under_traces and rel.endswith(".jsonl") and is_ulid(Path(rel).name[:-6]):
                for blob in _trace_checks(
                    rel, data, settings, source_data_dir, quarantine,
                    h3_repo_ids, pack_committable, under_trap,
                ):
                    blob_data = _read_regular(blob, max_bytes, f"blob:{blob.name[:8]}")
                    brel = f"blobs/{blob.name[:2]}/{blob.name}"
                    if hashlib.sha256(blob_data).hexdigest() != blob.name:
                        raise _Deny(brel, "trace:blob-hash-mismatch")
                    findings += _scan_text(
                        brel, blob_data.decode("utf-8", "replace"), redactor, encoded
                    )
                    blob_copies.append((brel, blob))
                    (payload / brel).parent.mkdir(parents=True, exist_ok=True)
                    (payload / brel).write_bytes(blob_data)
                    digests[brel] = blob.name
        findings += _gitleaks(gitleaks_bin, payload, timeout)
        if findings:
            raise _Findings(findings)
        if _after_scan is not None:
            _after_scan(payload)
        # Copy from the quarantine, comparing the bytes to what was scanned.
        written: list[Path] = []
        base = Path(repo_root) / dest_rel
        plan: list[tuple[Path, Path, str]] = []
        for rel in digests:
            src = payload / rel
            if is_dir or rel.startswith("blobs/"):
                out = (base if is_dir else base.parent) / rel
            else:
                out = base
            plan.append((src, out, digests[rel]))
        for src, out, digest in plan:
            if hashlib.sha256(_read_regular(src, max_bytes, "(quarantine)")).hexdigest() != digest:
                raise _Deny(str(src.relative_to(payload)), "copy:changed-since-scan")
            if os.path.lexists(out):
                raise _Deny(out.name, "dest:exists-no-overwrite")
        for src, out, digest in plan:
            out.parent.mkdir(parents=True, exist_ok=True)
            data = src.read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise _Deny(str(src.relative_to(payload)), "copy:changed-since-scan")
            fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            written.append(out)
    except _Findings as exc:
        for item in exc.findings:
            _log(settings, item.path, digests.get(item.path, ""), "DENY", item.rule)
        return ExportVerdict(False, tuple(exc.findings), (), digests)
    except _Deny as exc:
        _log(settings, exc.finding.path, digests.get(exc.finding.path, ""), "DENY", exc.finding.rule)
        return ExportVerdict(False, (exc.finding,), (), digests)
    except Exception:
        # Anything unforeseen is DENY, never a copy (fail closed).
        finding = ExportFinding("(gate)", None, "gate:internal-error")
        _log(settings, "(gate)", "", "DENY", finding.rule)
        return ExportVerdict(False, (finding,), (), digests)
    finally:
        if quarantine is not None:
            shutil.rmtree(quarantine, ignore_errors=True)
    for rel, digest in digests.items():
        _log(settings, rel, digest, "ALLOW", "clean")
    return ExportVerdict(True, (), tuple(written), digests)


class _Findings(Exception):
    def __init__(self, findings: list[ExportFinding]) -> None:
        super().__init__("findings")
        self.findings = findings
