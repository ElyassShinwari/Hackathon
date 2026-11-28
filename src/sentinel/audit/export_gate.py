# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""POL-27, the export gate (P4-08 PR 1; 04 §4.2, §9; TH-24; 16 L-J1, L-J10, L-J14, L-J20; L242).

The only door through which a trace, drill output or Trap Pack result enters the repository.
`export_artefact` reads the source into a quarantine directory under the data directory, checks
and scans the quarantined bytes, and only after a clean result copies them (hash compared) to an
allowlisted destination, all files or none. `check_export` runs the same content policy and the
same scanners on a trace and its blobs held in memory (P4-04's curated samples). Both fail
closed: any scanner failure, a missing or wrong-version binary and a timeout are DENY. There is
no force option.

Destinations (L242 H6; L247): `traces/` (`.jsonl`, `.json`, `.md`, `.txt` for drill output and
`blobs/<aa>/<sha256>`) and exactly `tests/trap_pack/RESULTS.md` and
`tests/trap_pack/results.json` (L-J1). Nothing else, so no code, test configuration or dotfile
can reach the tree.

Content policy (L242 C1, H1, H4). Strict UTF-8 text only (no BOM, no control character other
than tab, newline and carriage return, no PDF, RTF, PostScript or SVG signature), with an allowed
name: every path component in `[A-Za-z0-9._-]`, no dotfile, no `__init__` or `conftest` stem.
Any artefact holding gitleaks' inline allow marker (`gitleaks` then `:allow`), in any case, is
refused.

Scans, both over the FULL content, both always (L242 C1):

- gitleaks, pinned 8.30.1, through `gitleaks stdin --ignore-gitleaks-allow` with the content on
  stdin (so no path allowlist applies), an explicit default-only config, an empty ignore path
  and an empty working directory (a `.gitleaks.toml` there would be read). A neutral first line
  keeps gitleaks' file-type sniffing from skipping the content (it skips a "%PDF" start or
  "ustar" at byte 257). The report goes to a temporary directory outside the repository.
- SENTINEL's own checks: every registered value (settings: `.env` values, the audit key and the
  dashboard token) in plain, URL- and JSON-escaped, base64 (standard and URL-safe at the three
  offsets) and hex form; the redactor's provider patterns and private-key armour; and an entropy
  rule for random-looking tokens (hex digests, ULIDs, UUIDs and Anthropic request, message and
  tool-use IDs are left alone, 04 §6). No cap: nothing is skipped (L242 H3).
- Both also scan a decoded view of JSON content (every string, with control characters as line
  breaks): a token followed by an escaped tab or `\\u001b` evades gitleaks' rule boundaries in
  the raw text (measured on 8.30.1).

Proven-derived values only (L242 H2). Before scanning, a trace's values that the gate has proven
are derived get a same-shape placeholder: the top-level `hash` and `prev_hash` of each event
after the keyed chain check passed; `data.key_fingerprint` of `run.created` when it equals this
key's fingerprint; a blob reference at its schema position when it is the sha256 of an
exported blob; and, after the keyed chain check passed, `data.idempotency_key` of a `manager.*`
event (a sha256 by construction, L247). Only on a line that is exactly the writer's canonical
JSON; nothing nested or unknown is touched. Anything a scanner still flags refuses the export.

Traces (L48; L-J14; L-J20; L242 H5): every `.jsonl` is a trace, and so is any file with an event
line (which must then be `.jsonl`). The run ID comes from the content. The gate runs the keyed
`verify_trace` itself on the quarantined bytes in a scratch data directory that holds copies of
all its anchors (index database, PR records, kill reports); anything but exit 0 refuses
(another key, an edit, a torn tail, a missing `trace.closed`, an anchor MISMATCH). A scripted
trace is refused except under `traces/scripted/`, which takes only traces whose every marker is
`scripted`. Every `repo_id` must be a fixture ID or the configured H3 repository. Blob
references are found at the schema's fields; each blob is checked against its hash, scanned and
exported with the trace; any other 64-hex reference refuses the trace.

A finding prints the rule ID, the file's index and its sha256 (and a line number), never a name,
a value or an excerpt (L242 H4).

An operator function, never an agent tool (CL rule 7). Until the lead adds the system event
`export.checked` (L-J10), each decision is a line in `<data_dir>/export.log`, never committed;
an ALLOW is logged before the copy, and the copy does not start if that write fails.

Known limits: a hex-only or letters-only secret that is not registered and has no provider
shape is caught only by gitleaks' generic rule, which misses about 2 % of random generic values
(stopwords, letters-only values). gitleaks flags a 64-hex value named `idempotency_key` 299 of
300 times; outside the masked `manager.*` position such a value refuses the export.
"""

from __future__ import annotations

import base64
import bisect
import contextlib
import copy
import errno
import hashlib
import io
import json
import math
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Final
from urllib.parse import quote, quote_plus

from sentinel.audit.chain import Chain, ChainKeyError
from sentinel.audit.safeio import UnsafeFile, open_regular, strict_loads
from sentinel.audit.verify import verify_trace
from sentinel.domain.common import canonical_json_bytes, is_ulid, new_ulid, utc_now
from sentinel.policy.redactor import _PROVIDER_PATTERNS, private_key_spans
from sentinel.storage.layout import StorageLayout

__all__ = [
    "ALLOWED_DIRS",
    "ALLOWED_FILES",
    "GITLEAKS_VERSION",
    "ExportFinding",
    "ExportVerdict",
    "check_export",
    "export_artefact",
]

GITLEAKS_VERSION: Final = "8.30.1"
#: The destinations (L242 H6): the one directory and the two exact files (L-J1).
ALLOWED_DIRS: Final[tuple[str, ...]] = ("traces",)
ALLOWED_FILES: Final[tuple[str, ...]] = (
    "tests/trap_pack/RESULTS.md",
    "tests/trap_pack/results.json",
)
TEXT_SUFFIXES: Final = frozenset({".jsonl", ".json", ".md", ".txt"})
#: Under `traces/` only; `.txt` is drill output (L247). The two results files are exact names.
TRACES_SUFFIXES: Final = frozenset({".jsonl", ".json", ".md", ".txt"})
SCRIPTED_DIR: Final = "traces/scripted"
TRAP_DIR: Final = "traces/trap"
DEFAULT_MAX_BYTES: Final = 8 * 1024 * 1024
MAX_TOTAL_BYTES: Final = 64 * 1024 * 1024
MAX_FILES: Final = 2000
SCAN_TIMEOUT_S: Final = 120.0
#: The version probe has its own fixed timeout, so a slow host cannot turn a scan timeout into
#: a version error (P4-08r L6).
VERSION_TIMEOUT_S: Final = 30.0
FIXTURE_REPO_RE: Final = re.compile(r"^roombook-s\d{2}$")
LOG_NAME: Final = "export.log"
#: gitleaks' exit code for "leaks found"; every other non-zero code is a scanner failure.
_LEAKS_EXIT: Final = 42
_GITLEAKS_CONFIG: Final = "[extend]\nuseDefault = true\n"
#: The neutral first line in front of everything gitleaks reads (see the module docstring).
_PAD_LINE: Final = b"#" + b" " * 65534 + b"\n"
_SEPARATOR: Final = "\n" * 8
_MIN_NEEDLE: Final = 8
_MAX_JSON_DEPTH: Final = 64
_MAX_HITS_PER_RULE: Final = 5
_MAX_PR_RECORD_BYTES: Final = 1024 * 1024
_MAX_REPORT_BYTES: Final = 256 * 1024
_MAX_REPORTS: Final = 200
_MAX_BINARY_BYTES: Final = 256 * 1024 * 1024
_HEX64: Final = re.compile(r"[0-9a-f]{64}")
_ANY_HEX64: Final = re.compile(r"[0-9a-fA-F]{64}")
_HEX16: Final = re.compile(r"[0-9a-f]{16}")
#: One wall-clock budget for the whole gate (P4-08r L8).
GATE_BUDGET_S: Final = 900.0

# Names (L242 H4, H6).
_PATH_RE: Final = re.compile(r"[A-Za-z0-9._/-]{1,400}")
_COMPONENT_RE: Final = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,119}")
_BLOB_TAIL_RE: Final = re.compile(r"(?:^|/)blobs/([0-9a-f]{2})/([0-9a-f]{64})$")
_FORBIDDEN_STEMS: Final = ("__init__", "conftest")

# Content (L242 C1, H1).
_CONTROL_RE: Final = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
#: gitleaks' inline allow marker, assembled so that this line is not itself one.
_ALLOW_MARKER_RE: Final = re.compile("gitleaks" + ":allow", re.IGNORECASE)
_SIGNATURES: Final = ("%PDF", "{\\rtf", "%!PS", "%!", "BZh")
_SVG_RE: Final = re.compile(r"<svg[\s>]|<!DOCTYPE\s+svg", re.IGNORECASE)

# Trace schema (domain/events.py).
_EVENT_KEYS: Final = frozenset({"seq", "prev_hash", "hash", "scope", "type"})
#: Blob references at their schema positions, per event type (P4-08r M3; L242 M3).
_SCHEMA_REFS: Final[dict[str, tuple[tuple[str, ...], ...]]] = {
    "llm.request": (("input_blob",),),
    "llm.response": (("output_blob",),),
    "tool.finished": (("output_blob",),),
    "tool.failed": (("output_blob",),),
    "evidence.recorded": (("evidence", "output_ref"),),
}
#: A key that names a blob reference; one off a schema position refuses the trace.
_REFLIKE_KEY_RE: Final = re.compile(r"(?i)blob|(?:^|_)ref$|(?:^|_)refs$")
_PROVENANCE_TYPES: Final = frozenset({"run.created", "llm.request", "llm.attempt", "llm.response"})

# Entropy rule.
_TOKEN_RE: Final = re.compile(r"[A-Za-z0-9+_=-]{20,}")
_HEX_RE: Final = re.compile(r"[0-9a-fA-F]+")
_ULID_IN_RE: Final = re.compile(r"[0-7][0-9A-HJKMNP-TV-Z]{25}")
_UUID_RE: Final = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_PUBLIC_ID_RE: Final = re.compile(r"(?:req|msg|toolu|srvtoolu|msgbatch)_[A-Za-z0-9]{12,48}")


# --- Findings and verdicts ------------------------------------------------------------------------


def _safe_rule(rule: str) -> str:
    return re.sub(r"[^A-Za-z0-9._:-]", "?", str(rule))[:80] or "unknown"


class ExportFinding(str):
    """A reason to refuse, as its one printable line: the rule ID, the file's index, its sha256
    and a line number. Never a name, a value or an excerpt (L242 H4). It is a `str` (its
    rendering), so a caller may join findings directly; `rule`, `index`, `sha256` and `line`
    are the parts."""

    rule: str
    index: int | None
    sha256: str | None
    line: int | None

    def __new__(
        cls,
        rule: str,
        index: int | None = None,
        sha256: str | None = None,
        line: int | None = None,
    ) -> ExportFinding:
        rule = _safe_rule(rule)
        digest = sha256 if isinstance(sha256, str) and _HEX64.fullmatch(sha256) else None
        parts = []
        if index is not None:
            parts.append(f"file #{int(index)}")
        if digest is not None:
            parts.append(f"sha256 {digest}")
        if line is not None:
            parts.append(f"line {int(line)}")
        where = ", ".join(parts) if parts else "export"
        self = super().__new__(cls, f"{where}: rule {rule} [no name or value shown]")
        self.rule = rule
        self.index = None if index is None else int(index)
        self.sha256 = digest
        self.line = None if line is None else int(line)
        return self

    def render(self) -> str:
        return str.__str__(self)


@dataclass(frozen=True, slots=True)
class ExportVerdict:
    allowed: bool
    findings: tuple[ExportFinding, ...] = ()
    copied: tuple[Path, ...] = ()
    #: sha256 of each file, by its index in the export (1-based).
    hashes: dict[int, str] = field(default_factory=dict)
    #: Paths a failed copy wrote and could not remove again (normally empty).
    leftover: tuple[Path, ...] = ()
    #: "copy" when the refusal happened during the copy (everything written was removed,
    #: except `leftover`); otherwise nothing was written.
    stage: str = "check"


class _Deny(Exception):
    def __init__(self, finding: ExportFinding, *, classes: tuple[str, ...] = ()) -> None:
        super().__init__(finding.rule)
        self.finding = finding
        self.classes = classes


class _Findings(Exception):
    def __init__(self, findings: list[ExportFinding]) -> None:
        super().__init__("findings")
        self.findings = findings


# --- Items --------------------------------------------------------------------------------------


@dataclass
class _Item:
    """One file of the export (or of a `check_export` call), by index, never by name."""

    index: int
    data: bytes
    #: The repository-relative output path ("" for `check_export`). Never printed.
    out_rel: str = ""
    kind: str = "text"  # text | trace | blob
    sha256: str = ""
    text: str = ""
    #: The text the scanners read (a trace's proven values replaced by placeholders).
    scan_text: str = ""
    quarantined: Path | None = None
    #: A trace's events, one per line (None for an empty line).
    events: list[dict[str, Any] | None] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.sha256 = hashlib.sha256(self.data).hexdigest()

    def deny(self, rule: str, line: int | None = None) -> _Deny:
        return _Deny(ExportFinding(rule, self.index, self.sha256, line))

    def finding(self, rule: str, line: int | None = None) -> ExportFinding:
        return ExportFinding(rule, self.index, self.sha256, line)


def _suffix(rel: str) -> str:
    return PurePosixPath(rel).suffix.lower()


def _is_blob_rel(rel: str) -> bool:
    match = _BLOB_TAIL_RE.search(rel)
    return match is not None and match.group(2).startswith(match.group(1))


def _name_rule(rel: str) -> str | None:
    """Why an output path is not acceptable (L242 H4, H6), or None. Never echoes the name."""
    if not _PATH_RE.fullmatch(rel):
        return "name:charset"
    parts = rel.split("/")
    if any(not _COMPONENT_RE.fullmatch(part) for part in parts):
        return "name:component"
    if any(part.startswith(".") for part in parts):
        return "name:dotfile"
    stem = PurePosixPath(rel).name.split(".", 1)[0].lower()
    if any(stem.startswith(bad) for bad in _FORBIDDEN_STEMS):
        return "name:forbidden-stem"
    if rel in ALLOWED_FILES:
        return None
    if not rel.startswith("traces/"):
        return "dest:not-allowlisted"
    if _is_blob_rel(rel):
        return None
    if "blobs" in parts:
        return "name:bad-blob-path"
    if _suffix(rel) not in TRACES_SUFFIXES:
        return "name:extension"
    return None


# --- Content policy (C1, H1) ----------------------------------------------------------------------


def _content_rule(data: bytes) -> tuple[str | None, str, int | None]:
    """(refusal rule or None, decoded text, line of the problem)."""
    if data.startswith(b"\xef\xbb\xbf"):
        return "content:bom", "", 1
    try:
        text = data.decode("utf-8", "strict")
    except UnicodeDecodeError:
        return "content:not-utf8-text", "", None
    bad = _CONTROL_RE.search(text)
    if bad is not None:
        return "content:control-character", "", text.count("\n", 0, bad.start()) + 1
    head = text.lstrip()[:16]
    if any(head.startswith(sig) for sig in _SIGNATURES):
        return "content:binary-or-document-signature", "", 1
    if _SVG_RE.search(text[:4096]):
        return "content:svg", "", None
    marker = _ALLOW_MARKER_RE.search(text)
    if marker is not None:
        return "content:gitleaks-allow-marker", "", text.count("\n", 0, marker.start()) + 1
    return None, text, None


# --- JSON helpers --------------------------------------------------------------------------------


def _strings(value: Any, depth: int = 0) -> Iterator[str]:
    """Every string of a JSON value, keys included (bounded depth)."""
    if depth > _MAX_JSON_DEPTH:
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _strings(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item, depth + 1)


def _walk(value: Any, key: str | None = None, depth: int = 0) -> Iterator[tuple[str | None, Any]]:
    yield key, value
    if depth > _MAX_JSON_DEPTH:
        return
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _walk(v, str(k), depth + 1)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item, key, depth + 1)


def _get(obj: Any, path: tuple[str, ...]) -> Any:
    for part in path:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(part)
    return obj


def _looks_like_event(obj: Any) -> bool:
    return isinstance(obj, dict) and _EVENT_KEYS <= set(obj)


def _parse_jsonl(text: str) -> list[dict[str, Any] | None] | int:
    """One parsed object per line (None for an empty last line); the bad line number on error."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    out: list[dict[str, Any] | None] = []
    for number, line in enumerate(lines, start=1):
        try:
            obj = strict_loads(line, max_depth=_MAX_JSON_DEPTH)
        except ValueError:
            return number
        if not isinstance(obj, dict):
            return number
        out.append(obj)
    return out


def _has_event_line(text: str) -> bool:
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped.startswith("{") or '"prev_hash"' not in stripped:
            continue
        try:
            obj = json.loads(stripped)
        except ValueError:
            continue
        if _looks_like_event(obj):
            return True
    return False


# --- Blob references (M3) -----------------------------------------------------------------------


def _refs(events: list[dict[str, Any] | None]) -> tuple[dict[str, set[int]], list[int]]:
    """({sha: lines} of the references at schema positions, lines with an unknown reference)."""
    known: dict[str, set[int]] = {}
    unknown: list[int] = []
    for number, event in enumerate(events, start=1):
        if event is None:
            continue
        data = event.get("data")
        if not isinstance(data, dict):
            continue
        positions = _SCHEMA_REFS.get(str(event.get("type")), ())
        allowed_ids: set[int] = set()
        for path in positions:
            value = _get(data, path)
            if value is None:
                continue
            if not isinstance(value, str) or not _HEX64.fullmatch(value):
                unknown.append(number)
                continue
            known.setdefault(value, set()).add(number)
            allowed_ids.add(id(value))
        for key, value in _walk(data):
            if key is None or not _REFLIKE_KEY_RE.search(key) or not isinstance(value, str):
                continue
            if id(value) in allowed_ids:
                continue
            if _ANY_HEX64.fullmatch(value):
                unknown.append(number)
    return known, unknown


# --- Placeholders (H2) --------------------------------------------------------------------------


@dataclass(frozen=True)
class _Proofs:
    chain_ok: bool
    fingerprint: str | None
    blobs: frozenset[str]


def _placeholder_text(item: _Item, proofs: _Proofs) -> str:
    """The trace text with only the proven-derived values replaced by same-shape zeros."""
    lines = item.text.split("\n")
    out: list[str] = []
    for number, line in enumerate(lines, start=1):
        event = item.events[number - 1] if number <= len(item.events) else None
        if event is None:
            out.append(line)
            continue
        try:
            if canonical_json_bytes(event).decode("utf-8") != line:
                out.append(line)  # not the writer's canonical form: scanned as it is
                continue
            new = dict(event)
            if proofs.chain_ok:
                for key in ("hash", "prev_hash"):
                    value = new.get(key)
                    if isinstance(value, str) and _HEX64.fullmatch(value):
                        new[key] = "0" * 64
            data = new.get("data")
            if isinstance(data, dict):
                data = copy.deepcopy(data)
                kind = str(new.get("type"))
                fp = data.get("key_fingerprint")
                if (
                    kind == "run.created"
                    and proofs.fingerprint is not None
                    and fp == proofs.fingerprint
                    and _HEX16.fullmatch(fp)
                ):
                    data["key_fingerprint"] = "0" * len(fp)
                for path in _SCHEMA_REFS.get(kind, ()):
                    holder = _get(data, path[:-1]) if len(path) > 1 else data
                    if not isinstance(holder, dict):
                        continue
                    value = holder.get(path[-1])
                    if isinstance(value, str) and _HEX64.fullmatch(value) and value in proofs.blobs:
                        holder[path[-1]] = "0" * 64
                # L247: our code computes a `manager.*` event's idempotency key as a sha256, so
                # after the keyed chain verify passed it is proven derived. Top-level `data` only.
                key = data.get("idempotency_key")
                if (
                    proofs.chain_ok
                    and kind.startswith("manager.")
                    and isinstance(key, str)
                    and _HEX64.fullmatch(key)
                ):
                    data["idempotency_key"] = "0" * 64
                new["data"] = data
            out.append(canonical_json_bytes(new).decode("utf-8"))
        except (ValueError, TypeError):
            out.append(line)
    return "\n".join(out)


def _chain_intact(events: list[dict[str, Any] | None], chain: Chain) -> bool:
    """The keyed chain of a trace held in memory: genesis, seq, prev_hash and every HMAC."""
    present = [e for e in events if e is not None]
    if not present or len(present) != len(events):
        return False
    first = present[0]
    trace_id = "system" if first.get("scope") == "system" else first.get("run_id")
    if not isinstance(trace_id, str):
        return False
    prev = chain.genesis(trace_id)
    try:
        for seq, event in enumerate(present, start=1):
            if event.get("seq") != seq or event.get("prev_hash") != prev:
                return False
            if not chain.verify_fields(event):
                return False
            prev = event["hash"]
    except (KeyError, TypeError, ValueError):
        return False
    return True


# --- SENTINEL's own checks (C1 (b), H3) -----------------------------------------------------------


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


def _secret_values(settings: Any) -> list[str]:
    found: list[str] = []
    candidates = list(getattr(settings, "redaction_values", ()) or ())
    candidates += [getattr(settings, "audit_key", None), getattr(settings, "dashboard_token", None)]
    candidates += [getattr(settings, "anthropic_api_key", None), getattr(settings, "github_token", None)]
    for item in candidates:
        if item is None:
            continue
        value = item.get_secret_value() if hasattr(item, "get_secret_value") else item
        if isinstance(value, str) and len(value) >= _MIN_NEEDLE and value not in found:
            found.append(value)
    return found


def _needles(values: Iterable[str]) -> list[tuple[str, str]]:
    """(rule, needle) for every form of every registered value (L-J20)."""
    out: dict[str, str] = {}
    for value in values:
        parts = {value}
        if "\n" in value:
            parts |= {
                ln.rstrip("\r") for ln in value.split("\n") if len(ln.rstrip("\r")) >= _MIN_NEEDLE
            }
        for part in parts:
            forms = {
                part,
                quote(part, safe=""),
                quote(part),
                quote_plus(part),
                json.dumps(part, ensure_ascii=True)[1:-1],
                json.dumps(part, ensure_ascii=False)[1:-1],
            }
            for form in forms:
                if len(form) >= _MIN_NEEDLE:
                    out.setdefault(form, "value:registered")
        raw = value.encode("utf-8")
        for form in _b64_forms(raw):
            out.setdefault(form, "value:base64")
        out.setdefault(raw.hex(), "value:hex")
        out.setdefault(raw.hex().upper(), "value:hex")
    return [(rule, needle) for needle, rule in out.items()]


def _entropy(text: str) -> float:
    counts = Counter(text)
    n = len(text)
    return -sum(c / n * math.log2(c / n) for c in counts.values())


def _class(ch: str) -> int:
    return 0 if ch.isupper() else 1 if ch.islower() else 2 if ch.isdigit() else 3


def _looks_random(token: str) -> bool:
    """A random-looking token: mixed case and digits, frequent class changes, high entropy.
    Hex digests, ULIDs, UUIDs and Anthropic public IDs are not secrets (04 §6)."""
    core = token.strip("=")
    if len(core) < 20 or _HEX_RE.fullmatch(core) or _UUID_RE.fullmatch(core):
        return False
    if _PUBLIC_ID_RE.fullmatch(core):
        return False
    core = _ULID_IN_RE.sub("", core)
    if len(core) < 20 or _HEX_RE.fullmatch(core):
        return False
    if not (any(c.isupper() for c in core) and any(c.islower() for c in core)):
        return False
    if not any(c.isdigit() for c in core):
        return False
    changes = sum(_class(a) != _class(b) for a, b in zip(core, core[1:], strict=False))
    if changes < 0.4 * (len(core) - 1):
        return False
    return _entropy(core) >= min(4.4, 0.9 * math.log2(len(core)))


class _Lines:
    """Maps an offset of a text to its (1-based) line number."""

    def __init__(self, text: str) -> None:
        self.starts = [0] + [m.end() for m in re.finditer("\n", text)]

    def line(self, offset: int) -> int:
        return bisect.bisect_right(self.starts, offset)


def _own_scan(text: str, lines: _Lines, needles: list[tuple[str, str]]) -> list[tuple[str, int | None]]:
    """(rule, line) for each hit of SENTINEL's own checks over the full text (no cap)."""
    hits: list[tuple[str, int | None]] = []
    count: Counter[str] = Counter()

    def add(rule: str, offset: int) -> None:
        if count[rule] < _MAX_HITS_PER_RULE:
            count[rule] += 1
            hits.append((rule, lines.line(offset)))

    for rule, needle in needles:
        start = text.find(needle)
        while start != -1 and count[rule] < _MAX_HITS_PER_RULE:
            add(rule, start)
            start = text.find(needle, start + 1)
    for kind, pattern in _PROVIDER_PATTERNS:
        for match in pattern.finditer(text):
            add(f"provider:{kind}", match.start())
            if count[f"provider:{kind}"] >= _MAX_HITS_PER_RULE:
                break
    for start, _end in private_key_spans(text):
        add("provider:private_key", start)
    for match in _TOKEN_RE.finditer(text):
        if _random_token(match.group()):
            add("entropy:high", match.start())
            if count["entropy:high"] >= _MAX_HITS_PER_RULE:
                break
    return hits


def _random_token(token: str) -> bool:
    """`_looks_random` for a token; a very long one is judged in overlapping windows, so
    nothing in it is skipped."""
    if len(token) <= 1024:
        return _looks_random(token)
    return any(
        _looks_random(token[start : start + 256]) for start in range(0, len(token) - 127, 128)
    )


def _decoded_view(item: _Item) -> tuple[str, list[int | None]]:
    """Every JSON string of the item on its own lines, control characters as line breaks, with
    the source line of each output line. Empty when the item holds no JSON escape."""
    if "\\" not in item.scan_text:
        return "", []
    pieces: list[str] = []
    line_map: list[int | None] = []

    def emit(values: Iterable[str], source: int | None) -> None:
        for value in values:
            if len(value) < _MIN_NEEDLE:
                continue
            for part in re.split(r"[\x00-\x1f\x7f-\x9f  ]", value):
                if part:
                    pieces.append(part)
                    line_map.append(source)

    if item.kind == "trace" or _suffix(item.out_rel) == ".jsonl":
        for number, line in enumerate(item.scan_text.split("\n"), start=1):
            if "\\" not in line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            emit(_strings(obj), number)
    else:
        try:
            obj = json.loads(item.scan_text)
        except ValueError:
            obj = None
        if obj is not None:
            emit(_strings(obj), None)
        else:
            for number, line in enumerate(item.scan_text.split("\n"), start=1):
                if "\\" in line:
                    try:
                        emit(_strings(json.loads(line)), number)
                    except ValueError:
                        continue
    return "\n".join(pieces), line_map


# --- gitleaks (C1 (a), H1) ------------------------------------------------------------------------


@dataclass(frozen=True)
class _Scanner:
    path: str
    sha256: str


def _resolve_scanner(binary: str) -> _Scanner:
    """The gitleaks binary, resolved once to an absolute path, version-checked (L3)."""
    found = shutil.which(binary)
    if found is None:
        raise _Deny(ExportFinding("scanner:missing"))
    path = os.path.realpath(found)
    try:
        fd = open_regular(Path(path), _MAX_BINARY_BYTES)
    except (OSError, UnsafeFile):
        raise _Deny(ExportFinding("scanner:missing")) from None
    digest = hashlib.sha256()
    with os.fdopen(fd, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    with tempfile.TemporaryDirectory(prefix="sentinel-export-version-") as empty:
        try:
            version = subprocess.run(  # noqa: S603
                [path, "version"], capture_output=True, text=True, timeout=VERSION_TIMEOUT_S,
                check=False, cwd=empty, env={"PATH": os.defpath},
            )
        except subprocess.TimeoutExpired:
            raise _Deny(ExportFinding("scanner:version-timeout")) from None
        except (OSError, subprocess.SubprocessError):
            raise _Deny(ExportFinding("scanner:error")) from None
    if version.returncode != 0 or version.stdout.strip().lstrip("v") != GITLEAKS_VERSION:
        raise _Deny(ExportFinding("scanner:wrong-version"))
    return _Scanner(path, digest.hexdigest())


def _gitleaks(scanner: _Scanner, payload: bytes, timeout: float) -> list[tuple[str, int | None]]:
    """(rule, line of the payload) for each gitleaks finding. Any failure raises `_Deny`."""
    with tempfile.TemporaryDirectory(prefix="sentinel-export-scan-") as tmp:
        base = Path(tmp)
        empty = base / "empty"
        empty.mkdir()
        report = base / "report.json"
        config = base / "gitleaks.toml"
        config.write_text(_GITLEAKS_CONFIG, "utf-8")
        try:
            run = subprocess.run(  # noqa: S603
                [
                    scanner.path, "stdin", "--no-banner", "--redact", "--ignore-gitleaks-allow",
                    "--exit-code", str(_LEAKS_EXIT), "--report-format", "json",
                    "--report-path", str(report), "--log-level", "error",
                    "--config", str(config), "--gitleaks-ignore-path", str(empty),
                ],
                input=payload, capture_output=True, timeout=timeout, check=False,
                cwd=empty, env={"PATH": os.defpath},
            )
        except subprocess.TimeoutExpired:
            raise _Deny(ExportFinding("scanner:timeout")) from None
        except (OSError, subprocess.SubprocessError):
            raise _Deny(ExportFinding("scanner:error")) from None
        if run.returncode not in (0, _LEAKS_EXIT):
            raise _Deny(ExportFinding("scanner:error"))
        try:
            rows = json.loads(report.read_text("utf-8"))
        except (OSError, ValueError):
            raise _Deny(ExportFinding("scanner:error")) from None
        if not isinstance(rows, list) or (run.returncode == _LEAKS_EXIT and not rows):
            raise _Deny(ExportFinding("scanner:error"))
        found: list[tuple[str, int | None]] = []
        for row in rows:
            if not isinstance(row, dict):
                raise _Deny(ExportFinding("scanner:error"))
            rule = re.sub(r"[^A-Za-z0-9._-]", "?", str(row.get("RuleID", "unknown")))[:60]
            line = row.get("StartLine")
            found.append((f"gitleaks:{rule}", line if isinstance(line, int) else None))
        return found


# --- The shared scan core ----------------------------------------------------------------------------


def _scan(
    items: list[_Item],
    names: str | None,
    settings: Any,
    scanner: _Scanner,
    timeout: float,
) -> list[ExportFinding]:
    """Both scanners over every item, its decoded JSON view and (for an export) the list of
    output names. One gitleaks run over everything, with a line map back to each item."""
    needles = _needles(_secret_values(settings))
    findings: list[ExportFinding] = []
    payload_parts: list[str] = []
    #: (first payload line, line count, finding builder) of each part.
    owners: list[tuple[int, int, Callable[[str, int | None], ExportFinding]]] = []
    line_no = 2  # line 1 of the payload is the pad line

    def add_part(
        text: str, line_map: list[int | None] | None, make: Callable[..., ExportFinding]
    ) -> None:
        nonlocal line_no
        build = _part_maker(make, line_map)
        for rule, line in _own_scan(text, _Lines(text), needles):
            findings.append(build(rule, line))
        owners.append((line_no, text.count("\n") + 1, build))
        payload_parts.append(text)
        payload_parts.append(_SEPARATOR)
        line_no += text.count("\n") + _SEPARATOR.count("\n")

    for item in items:
        text = item.scan_text if item.scan_text else item.text
        add_part(text, None, item.finding)
        view, view_map = _decoded_view(item)
        if view:
            add_part(view, view_map, item.finding)
    if names is not None:
        by_line = {n: it for n, it in enumerate(items, start=1)}

        def name_finding(rule: str, line: int | None = None) -> ExportFinding:
            owner = by_line.get(line) if line is not None else None
            if owner is None:
                return ExportFinding(f"name:{rule}")
            return ExportFinding(f"name:{rule}", owner.index, owner.sha256)

        add_part(names, None, name_finding)
    payload = _PAD_LINE + "".join(payload_parts).encode("utf-8")
    for rule, line in _gitleaks(scanner, payload, timeout):
        findings.append(_owner_finding(owners, rule, line))
    return _dedup(findings)


def _part_maker(
    make: Callable[..., ExportFinding], line_map: list[int | None] | None
) -> Callable[[str, int | None], ExportFinding]:
    def build(rule: str, local: int | None) -> ExportFinding:
        if local is None:
            return make(rule, None)
        if line_map is None:
            return make(rule, local)
        mapped = line_map[local - 1] if 0 < local <= len(line_map) else None
        return make(rule, mapped)

    return build


def _owner_finding(
    owners: list[tuple[int, int, Callable[[str, int | None], ExportFinding]]],
    rule: str,
    line: int | None,
) -> ExportFinding:
    if line is not None:
        for first, count, build in owners:
            if first <= line < first + count:
                return build(rule, line - first + 1)
    # A hit on the pad line, a separator or an unknown line still refuses the export.
    return ExportFinding(rule)


def _dedup(findings: list[ExportFinding]) -> list[ExportFinding]:
    seen: set[str] = set()
    out: list[ExportFinding] = []
    for item in findings:
        if str(item) not in seen:
            seen.add(str(item))
            out.append(item)
    return out


# --- check_export: the in-memory entry (P4-04) ---------------------------------------------------


def _load_settings() -> Any:
    from sentinel.config import ConfigError, load_settings

    try:
        return load_settings()
    except ConfigError:
        raise _Deny(ExportFinding("gate:settings-unavailable")) from None


def check_export(
    trace: bytes,
    blobs: dict[str, bytes],
    *,
    settings: Any = None,
    gitleaks_bin: str = "gitleaks",
    timeout: float = SCAN_TIMEOUT_S,
) -> tuple[bool, list[ExportFinding]]:
    """The content policy and both scanners over a trace and its blobs held in memory (P4-04's
    curated samples; L242). Writes nothing. The dict keys are the blobs' sha256 hex strings;
    every blob the trace references at a schema position must be in it, each must match its
    hash, and none may be unreferenced. Allowed only with no finding; any scanner error is a
    finding. `settings` default to the loaded configuration (the registered values and the key)."""
    try:
        return _check_export(trace, blobs, settings, gitleaks_bin, timeout)
    except _Deny as exc:
        return False, [exc.finding]
    except Exception:
        return False, [ExportFinding("gate:internal-error")]


def _check_export(
    trace: bytes, blobs: dict[str, bytes], settings: Any, gitleaks_bin: str, timeout: float
) -> tuple[bool, list[ExportFinding]]:
    if not isinstance(trace, bytes | bytearray) or not isinstance(blobs, dict):
        raise _Deny(ExportFinding("gate:bad-arguments"))
    if settings is None:
        settings = _load_settings()
    scanner = _resolve_scanner(gitleaks_bin)
    item = _Item(1, bytes(trace), kind="trace")
    items = [item]
    findings: list[ExportFinding] = []
    for number, sha in enumerate(sorted(blobs), start=2):
        data = blobs[sha]
        blob = _Item(number, bytes(data) if isinstance(data, bytes | bytearray) else b"", kind="blob")
        if not isinstance(sha, str) or not _HEX64.fullmatch(sha) or blob.sha256 != sha:
            findings.append(blob.finding("blob:hash-mismatch"))
        items.append(blob)
    for it in items:
        rule, text, line = _content_rule(it.data)
        if rule is not None:
            findings.append(it.finding(rule, line))
        it.text = text
    if findings:
        return False, findings
    parsed = _parse_jsonl(item.text)
    if isinstance(parsed, int):
        return False, [item.finding("trace:malformed-line", parsed)]
    item.events = list(parsed)
    if not item.events or not all(_looks_like_event(e) for e in item.events):
        return False, [item.finding("trace:not-a-trace")]
    known, unknown = _refs(item.events)
    for line in unknown:
        findings.append(item.finding("trace:unknown-blob-ref", line))
    present = {it.sha256 for it in items[1:]}
    for sha, lines in sorted(known.items()):
        if sha not in present:
            findings.append(item.finding("trace:blob-missing", min(lines)))
    for it in items[1:]:
        if it.sha256 not in known:
            findings.append(it.finding("blob:not-referenced"))
    chain_ok, fingerprint = False, None
    try:
        chain = Chain(getattr(settings, "audit_key", None))
        chain_ok = _chain_intact(item.events, chain)
        fingerprint = chain.fingerprint()
    except ChainKeyError:
        pass
    item.scan_text = _placeholder_text(item, _Proofs(chain_ok, fingerprint, frozenset(present)))
    for it in items[1:]:
        it.scan_text = it.text
    findings += _scan(items, None, settings, scanner, timeout)
    return not findings, findings


# --- Destination ----------------------------------------------------------------------------------


def _check_destination(repo_root: Path, dest: Path) -> str:
    """The repo-relative POSIX path of an allowed destination, else `_Deny`."""
    if ".." in Path(dest).parts:
        raise _Deny(ExportFinding("dest:dotdot"))
    root = Path(os.path.realpath(repo_root))
    absolute = dest if dest.is_absolute() else Path.cwd() / dest
    normal = Path(os.path.normpath(absolute))
    try:
        rel = normal.relative_to(Path(os.path.normpath(repo_root)))
    except ValueError:
        try:
            rel = normal.relative_to(root)
        except ValueError:
            raise _Deny(ExportFinding("dest:outside-repo")) from None
    probe = root
    for part in rel.parts:
        probe = probe / part
        if probe.is_symlink():
            raise _Deny(ExportFinding("dest:symlink"))
    text = PurePosixPath(rel.as_posix()).as_posix()
    if text not in ALLOWED_FILES and not text.startswith("traces/"):
        raise _Deny(ExportFinding("dest:not-allowlisted"))
    return text


# --- Reading the source -----------------------------------------------------------------------------


def _read_regular(path: Path, max_bytes: int) -> bytes:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        raise _Deny(ExportFinding("source:unreadable-or-symlink")) from None
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise _Deny(ExportFinding("source:special-file"))
        if info.st_size > max_bytes:
            raise _Deny(ExportFinding("source:oversize"))
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise _Deny(ExportFinding("source:oversize"))
    return data


def _collect(source: Path, dest_rel: str) -> list[tuple[str, Path]]:
    """(output path, source path) of every file, sorted; symlinks and special files refuse."""
    if source.is_symlink():
        raise _Deny(ExportFinding("source:symlink"))
    if source.is_file():
        return [(dest_rel, source)]
    if not source.is_dir():
        raise _Deny(ExportFinding("source:not-a-file-or-directory"))
    if dest_rel in ALLOWED_FILES:
        raise _Deny(ExportFinding("dest:file-entry-needs-a-file"))
    items: list[tuple[str, Path]] = []
    for root, dirs, files in os.walk(source, followlinks=False):
        for name in dirs + files:
            full = Path(root) / name
            if full.is_symlink():
                raise _Deny(ExportFinding("source:symlink"))
            if name in files and not full.is_file():
                raise _Deny(ExportFinding("source:special-file"))
        dirs.sort()
        for name in sorted(files):
            full = Path(root) / name
            items.append((f"{dest_rel}/{full.relative_to(source).as_posix()}", full))
        if len(items) > MAX_FILES:
            raise _Deny(ExportFinding("source:too-many-files"))
    if not items:
        raise _Deny(ExportFinding("source:empty"))
    return sorted(items)


# --- Trace conditions (H5, M4, M5) ----------------------------------------------------------------


@dataclass(frozen=True)
class _TraceInfo:
    run_id: str | None
    system: bool
    refs: dict[str, set[int]]


def _h3_repo(settings: Any) -> str | None:
    github = getattr(settings, "github", None)
    value = getattr(github, "repo_id", None)
    return value if isinstance(value, str) and value else None


def _trace_conditions(
    item: _Item,
    settings: Any,
    source_data_dir: Path | None,
    quarantine: Path,
    pack_committable: bool,
) -> _TraceInfo:
    parsed = _parse_jsonl(item.text)
    if isinstance(parsed, int):
        raise item.deny("trace:malformed-line", parsed)
    events = list(parsed)
    item.events = events
    if not events or not all(_looks_like_event(e) for e in events):
        raise item.deny("trace:not-a-trace")
    first = events[0]
    assert first is not None
    scope = first.get("scope")
    if scope == "run":
        run_id = first.get("run_id")
        if not isinstance(run_id, str) or not is_ulid(run_id):
            raise item.deny("trace:no-run-id", 1)
        if first.get("type") != "run.created":
            raise item.deny("trace:first-event-not-run-created", 1)
        system = False
    elif scope == "system":
        run_id, system = None, True
    else:
        raise item.deny("trace:unknown-scope", 1)
    for number, event in enumerate(events, start=1):
        assert event is not None
        if event.get("scope") != scope or event.get("run_id") != run_id:
            raise item.deny("trace:mixed-traces", number)
    _provenance(item, events, system)
    _repo_ids(item, events, system, settings)
    if (item.out_rel + "/").startswith(TRAP_DIR + "/") and not pack_committable:
        raise item.deny("trace:withheld-pack-licence")
    if source_data_dir is None:
        raise item.deny("trace:no-data-dir-for-keyed-verify")
    _keyed_verify(item, run_id, system, settings, Path(source_data_dir), quarantine)
    refs, unknown = _refs(events)
    if unknown:
        raise item.deny("trace:unknown-blob-ref", unknown[0])
    store = StorageLayout(Path(source_data_dir))
    for number, event in enumerate(events, start=1):
        assert event is not None
        for _key, value in _walk(event.get("data")):
            if (
                isinstance(value, str)
                and _HEX64.fullmatch(value)
                and value not in refs
                and os.path.lexists(store.blob_path(value))
            ):
                # A 64-hex value that names a stored blob off a schema position (M3).
                raise item.deny("trace:unknown-blob-ref", number)
    return _TraceInfo(run_id, system, refs)


def _provenance(item: _Item, events: list[dict[str, Any] | None], system: bool) -> None:
    """L48: no scripted event outside `traces/scripted/`; only scripted traces inside it."""
    markers: list[tuple[int, Any]] = []
    nested_scripted: int | None = None
    for number, event in enumerate(events, start=1):
        assert event is not None
        data = event.get("data")
        if event.get("type") in _PROVENANCE_TYPES:
            markers.append((number, data.get("provenance") if isinstance(data, dict) else None))
        if nested_scripted is None and any(
            key == "provenance" and value == "scripted" for key, value in _walk(event)
        ):
            nested_scripted = number
    run_marker = None if system else (markers[0][1] if markers and markers[0][0] == 1 else None)
    if (item.out_rel + "/").startswith(SCRIPTED_DIR + "/"):
        if system or run_marker != "scripted":
            raise item.deny("trace:scripted-folder-needs-a-scripted-trace", 1)
        for number, value in markers:
            if value != "scripted":
                raise item.deny("trace:scripted-folder-needs-a-scripted-trace", number)
        return
    if nested_scripted is not None:
        raise item.deny("trace:scripted", nested_scripted)
    if not system and run_marker != "live":
        raise item.deny("trace:no-live-marker", 1)
    for number, value in markers:
        if value != "live":
            raise item.deny("trace:no-live-marker", number)


def _repo_ids(
    item: _Item, events: list[dict[str, Any] | None], system: bool, settings: Any
) -> None:
    """L-J14, L-J20: every `repo_id` is a fixture ID or the configured H3 repository (M5)."""
    h3 = _h3_repo(settings)
    seen = False
    for number, event in enumerate(events, start=1):
        for key, value in _walk(event):
            if key != "repo_id" or value is None:
                continue
            seen = True
            if not isinstance(value, str) or not (
                FIXTURE_REPO_RE.match(value) or (h3 is not None and value == h3)
            ):
                raise item.deny("trace:repo-not-allowlisted", number)
    if not system and not seen:
        raise item.deny("trace:no-repo-id")


def _copy_small(src: Path, dst: Path, cap: int) -> bool:
    """Copy a small regular file (no symlink, size cap) for the scratch verify; False if not."""
    try:
        fd = open_regular(src, cap)
    except (OSError, UnsafeFile):
        return False
    with os.fdopen(fd, "rb") as handle:
        data = handle.read(cap + 1)
    if len(data) > cap:
        return False
    dst.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    dst.write_bytes(data)
    return True


def _keyed_verify(
    item: _Item,
    run_id: str | None,
    system: bool,
    settings: Any,
    source_data_dir: Path,
    quarantine: Path,
) -> None:
    """`verify_trace` itself, on the quarantined bytes, in a scratch data directory that holds
    copies of every anchor it reads: the index database, the PR records, the kill reports (M4)."""
    scratch = Path(tempfile.mkdtemp(prefix="verify-", dir=quarantine))
    layout = StorageLayout(scratch)
    layout.ensure_dirs()
    layout.trace_path("system" if system else str(run_id)).write_bytes(item.data)
    index = StorageLayout(source_data_dir).db_path
    if index.is_file() and not index.is_symlink():
        try:
            src_db = sqlite3.connect(index.resolve().as_uri() + "?mode=ro", uri=True, timeout=5.0)
            dst_db = sqlite3.connect(layout.db_path)
            try:
                src_db.backup(dst_db)  # the backup API: the index may hold unflushed WAL pages
            finally:
                src_db.close()
                dst_db.close()
        except sqlite3.Error:
            raise item.deny("trace:index-unreadable") from None
    prs = source_data_dir / "prs"
    if prs.is_dir() and not prs.is_symlink():
        for d_index, folder in enumerate(sorted(p for p in prs.iterdir() if p.is_dir())):
            if folder.is_symlink():
                continue
            for r_index, record in enumerate(sorted(folder.glob("*.json"))):
                _copy_small(record, scratch / "prs" / f"d{d_index}" / f"r{r_index}.json",
                            _MAX_PR_RECORD_BYTES)
    reports = source_data_dir / "reports"
    if reports.is_dir() and not reports.is_symlink():
        for r_index, report in enumerate(sorted(reports.glob("kill-*.txt"))[-_MAX_REPORTS:]):
            _copy_small(report, scratch / "reports" / f"kill-{r_index:06d}.txt", _MAX_REPORT_BYTES)
    try:
        view = settings.model_copy(update={"data_dir": scratch})
    except AttributeError:
        view = copy.copy(settings)
        view.data_dir = scratch
    sink = io.StringIO()
    try:
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            code = verify_trace(view, None if system else run_id, system=system)
    except Exception:
        raise item.deny("trace:verify-error") from None
    if code == 0:
        return
    classes = tuple(sorted(set(re.findall(r"^\s+\[([a-z_]+)\]", sink.getvalue(), re.MULTILINE))))
    if ": MISMATCH - " in sink.getvalue():
        classes = tuple(sorted({*classes, "anchor"}))
    rule = {8: "trace:other-key", 2: "trace:verify-cannot-run"}.get(code, "trace:keyed-verify-failed")
    raise _Deny(item.finding(rule), classes=classes)


# --- The log (L-J10 interim; L9) ----------------------------------------------------------------


def _log_rows(settings: Any, rows: list[dict[str, Any]], *, required: bool) -> None:
    """Append decision rows (hash, verdict, rule; never a name or a value). An ALLOW row is
    `required`: if it cannot be written, the copy does not start."""
    try:
        path = Path(settings.data_dir) / LOG_NAME
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps({"ts": utc_now().isoformat(), **row}) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
    except OSError:
        if required:
            raise _Deny(ExportFinding("log:unwritable")) from None


def _deny_rows(findings: Iterable[ExportFinding], extra: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {"verdict": "DENY", "rule": f.rule, "index": f.index, "sha256": f.sha256, "line": f.line,
         **extra}
        for f in findings
    ]


# --- The copy (M1, M2) ----------------------------------------------------------------------------


def _open_dir_chain(root_fd: int, parts: list[str], created: list[Path], root: Path) -> int:
    """Walk (and create) the directories `parts` below `root_fd` without following a symlink;
    return the last directory's descriptor."""
    fd = os.dup(root_fd)
    here = root
    for part in parts:
        here = here / part
        try:
            nfd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                          dir_fd=fd)
        except FileNotFoundError:
            os.mkdir(part, 0o755, dir_fd=fd)
            created.append(here)
            nfd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                          dir_fd=fd)
        except OSError:
            os.close(fd)
            raise _Deny(ExportFinding("dest:symlink-or-not-a-directory")) from None
        os.close(fd)
        fd = nfd
    return fd


def _copy(
    repo_root: Path, plan: list[tuple[_Item, str]], stage: Path
) -> tuple[list[Path], list[Path]]:
    """Stage every output in the quarantine, then link each into place without overwriting;
    on any failure remove everything this call created. Returns (written, leftover)."""
    root = Path(os.path.realpath(repo_root))
    staged: list[tuple[_Item, str, Path]] = []
    for item, out_rel in plan:
        assert item.quarantined is not None
        try:
            data = _read_regular(item.quarantined, len(item.data))
        except _Deny:
            raise item.deny("copy:changed-since-scan") from None
        if hashlib.sha256(data).hexdigest() != item.sha256:
            raise item.deny("copy:changed-since-scan")
        target = stage / f"{item.index:06d}"
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        staged.append((item, out_rel, target))
    written: list[Path] = []
    created: list[Path] = []
    root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for item, out_rel, target in staged:
            if hashlib.sha256(target.read_bytes()).hexdigest() != item.sha256:
                raise item.deny("copy:changed-since-scan")
            parts = out_rel.split("/")
            dir_fd = _open_dir_chain(root_fd, parts[:-1], created, root)
            try:
                name = parts[-1]
                try:
                    info = os.lstat(name, dir_fd=dir_fd)
                except FileNotFoundError:
                    info = None
                if info is not None:
                    if item.kind == "blob" and stat.S_ISREG(info.st_mode) and _same_bytes(
                        dir_fd, name, item
                    ):
                        continue  # a blob shared with an earlier export, identical (M2)
                    raise item.deny("dest:exists-no-overwrite")
                os.link(target, name, dst_dir_fd=dir_fd, follow_symlinks=False)
                written.append(root / out_rel)
            finally:
                os.close(dir_fd)
    except BaseException as exc:
        leftover = _rollback(written, created)
        if isinstance(exc, _Deny):
            raise _CopyFailed(exc.finding, leftover) from None
        if isinstance(exc, OSError) and exc.errno == errno.EXDEV:
            # The data directory is on another filesystem than the repository.
            raise _CopyFailed(ExportFinding("copy:cross-device"), leftover) from None
        if isinstance(exc, Exception):
            raise _CopyFailed(ExportFinding("copy:failed"), leftover) from None
        raise
    finally:
        os.close(root_fd)
    return written, []


class _CopyFailed(Exception):
    def __init__(self, finding: ExportFinding, leftover: list[Path]) -> None:
        super().__init__(finding.rule)
        self.finding = finding
        self.leftover = leftover


def _same_bytes(dir_fd: int, name: str, item: _Item) -> bool:
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dir_fd)
    except OSError:
        return False
    with os.fdopen(fd, "rb") as handle:
        data = handle.read(len(item.data) + 1)
    return data == item.data


def _rollback(written: list[Path], created: list[Path]) -> list[Path]:
    leftover: list[Path] = []
    for path in reversed(written):
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        except OSError:
            leftover.append(path)
    for directory in reversed(created):
        try:
            os.rmdir(directory)
        except FileNotFoundError:
            pass
        except OSError:
            leftover.append(directory)
    return leftover


# --- The gate -----------------------------------------------------------------------------------------


def export_artefact(
    settings: Any,
    source: Path,
    dest: Path,
    *,
    repo_root: Path,
    source_data_dir: Path | None = None,
    pack_committable: bool = False,
    gitleaks_bin: str = "gitleaks",
    max_bytes: int = DEFAULT_MAX_BYTES,
    timeout: float = SCAN_TIMEOUT_S,
    _after_scan: Callable[[Path], None] | None = None,
) -> ExportVerdict:
    """Check and scan `source` (a file or a directory) and copy it to `dest` only if everything
    is clean: all files or none. `source_data_dir` is the data directory of the run that wrote a
    trace (its anchors and blobs); `settings` supply the audit key, the registered values and
    the H3 repository ID. Returns a verdict; nothing is copied unless `allowed`. `_after_scan` is
    a test seam only (it receives the quarantine payload directory)."""
    quarantine: Path | None = None
    items: list[_Item] = []
    started = time.monotonic()
    try:
        dest_rel = _check_destination(Path(repo_root), Path(dest))
        root = Path(os.path.realpath(repo_root))
        if os.path.lexists(root / dest_rel) or os.path.lexists(Path(repo_root) / dest_rel):
            raise _Deny(ExportFinding("dest:exists-no-overwrite"))
        sources = _collect(Path(source), dest_rel)
        quarantine_root = Path(settings.data_dir) / "export-quarantine"
        quarantine_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(quarantine_root, 0o700)
        quarantine = quarantine_root / new_ulid()
        quarantine.mkdir(mode=0o700)
        payload = quarantine / "payload"
        payload.mkdir(mode=0o700)
        total = 0
        for index, (out_rel, path) in enumerate(sources, start=1):
            data = _read_regular(path, max_bytes)
            total += len(data)
            if total > MAX_TOTAL_BYTES:
                raise _Deny(ExportFinding("source:total-oversize"))
            items.append(_quarantine(payload, _Item(index, data, out_rel=out_rel), max_bytes))
        for item in items:
            rule = _name_rule(item.out_rel)
            if rule is not None:
                raise item.deny(rule)
        _policy(items)
        scanner = _resolve_scanner(gitleaks_bin)
        blob_root = dest_rel if Path(source).is_dir() else str(PurePosixPath(dest_rel).parent)
        proofs_blobs: set[str] = set()
        fingerprint = _fingerprint(settings)
        for item in list(items):
            is_trace = _suffix(item.out_rel) == ".jsonl" or _has_event_line(item.text)
            if not is_trace:
                item.scan_text = item.text
                continue
            if _suffix(item.out_rel) != ".jsonl":
                raise item.deny("trace:not-jsonl")
            item.kind = "trace"
            info = _trace_conditions(item, settings, source_data_dir, quarantine, pack_committable)
            assert source_data_dir is not None
            for sha in sorted(info.refs):
                blob_rel = f"{blob_root}/blobs/{sha[:2]}/{sha}"
                existing = next((it for it in items if it.out_rel == blob_rel), None)
                if existing is not None:
                    if existing.sha256 != sha:
                        raise existing.deny("trace:blob-hash-mismatch")
                    existing.kind = "blob"
                    proofs_blobs.add(sha)
                    continue
                store = StorageLayout(Path(source_data_dir)).blob_path(sha)
                if not store.is_file():
                    raise item.deny("trace:blob-missing", min(info.refs[sha]))
                data = _read_regular(store, max_bytes)
                total += len(data)
                if total > MAX_TOTAL_BYTES:
                    raise _Deny(ExportFinding("source:total-oversize"))
                blob = _quarantine(
                    payload, _Item(len(items) + 1, data, out_rel=blob_rel, kind="blob"), max_bytes
                )
                if blob.sha256 != sha:
                    raise blob.deny("trace:blob-hash-mismatch")
                items.append(blob)
                _policy([blob])
                blob.scan_text = blob.text
                proofs_blobs.add(sha)
        for item in items:
            if item.kind == "trace":
                item.scan_text = _placeholder_text(
                    item, _Proofs(True, fingerprint, frozenset(proofs_blobs))
                )
            elif not item.scan_text:
                item.scan_text = item.text
            if time.monotonic() - started > GATE_BUDGET_S:
                raise _Deny(ExportFinding("gate:time-budget"))
        names = "\n".join(it.out_rel for it in items)
        for item in items:
            rule = _name_rule(item.out_rel)
            if rule is not None:
                raise item.deny(rule)
        findings = _scan(items, names, settings, scanner, timeout)
        if findings:
            raise _Findings(findings)
        if _after_scan is not None:
            _after_scan(payload)
        _log_rows(
            settings,
            [{"verdict": "ALLOW", "rule": "clean", "index": it.index, "sha256": it.sha256,
              "scanner": scanner.path, "scanner_sha256": scanner.sha256} for it in items],
            required=True,
        )
        stage = quarantine / "stage"
        stage.mkdir(mode=0o700)
        try:
            written, _ = _copy(Path(repo_root), [(it, it.out_rel) for it in items], stage)
        except _CopyFailed as exc:
            _log_rows(settings, _deny_rows([exc.finding], {"stage": "copy"}), required=False)
            return ExportVerdict(
                False, (exc.finding,), (), {it.index: it.sha256 for it in items},
                tuple(exc.leftover), "copy",
            )
    except _Findings as exc:
        _log_rows(settings, _deny_rows(exc.findings, {}), required=False)
        return ExportVerdict(False, tuple(exc.findings), (), {it.index: it.sha256 for it in items})
    except _Deny as exc:
        _log_rows(settings, _deny_rows([exc.finding], {"classes": list(exc.classes)}),
                  required=False)
        return ExportVerdict(False, (exc.finding,), (), {it.index: it.sha256 for it in items})
    except Exception:
        # Anything unforeseen is DENY, never a copy (fail closed).
        finding = ExportFinding("gate:internal-error")
        _log_rows(settings, _deny_rows([finding], {}), required=False)
        return ExportVerdict(False, (finding,), (), {it.index: it.sha256 for it in items})
    finally:
        if quarantine is not None:
            shutil.rmtree(quarantine, ignore_errors=True)
    return ExportVerdict(True, (), tuple(written), {it.index: it.sha256 for it in items})


def _quarantine(payload: Path, item: _Item, max_bytes: int) -> _Item:
    """Write the item's bytes into the quarantine and keep the bytes read back from there."""
    target = payload / f"{item.index:06d}"
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(item.data)
    item.quarantined = target
    back = _read_regular(target, max_bytes)
    if back != item.data:
        raise item.deny("copy:changed-since-scan")
    return item


def _policy(items: list[_Item]) -> None:
    for item in items:
        rule, text, line = _content_rule(item.data)
        if rule is not None:
            raise item.deny(rule, line)
        item.text = text


def _fingerprint(settings: Any) -> str | None:
    try:
        return Chain(getattr(settings, "audit_key", None)).fingerprint()
    except ChainKeyError:
        return None
