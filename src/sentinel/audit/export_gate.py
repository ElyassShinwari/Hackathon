# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""POL-27, the export gate (P4-08; 04 §4.2, §9; TH-24; 16 L-J1, L-J10, L-J14, L-J20; L242, L244,
L247, L250).

The only door through which a trace, drill output or Trap Pack result enters the repository.
`export_artefact` reads the source into a quarantine directory under the data directory, checks
and scans the quarantined bytes, and only after a clean result copies them (hash compared) to an
allowlisted destination, all files or none. It fails closed: any scanner failure, a missing or
wrong-version binary and a timeout are DENY. There is no force option, and no second entry:
P4-04's curated samples (`sample.curate_sample`) are built in a staging directory and go through
`export_artefact` like any other export, with every trace condition, the destination checks and
the `export.checked` records (RT-REC-23; the in-memory `check_export` was removed).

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
  "ustar" at byte 257). The report goes to a temporary directory outside the repository. The
  default-only config is the repository's own: it has no `.gitleaks.toml`, and its CI runs
  plain `gitleaks git` and `gitleaks dir` (a test pins both). gitleaks reads every file raw as
  well, unmasked, so the gate never allows a file whose committed bytes CI's scan flags
  (P5-06c); the placeholders below spare only SENTINEL's own checks and the derived views.
- SENTINEL's own checks: every registered value (settings: `.env` values, the audit key and the
  dashboard token) in plain, URL- and JSON-escaped, base64 (standard and URL-safe at the three
  offsets) and hex form; the redactor's provider patterns and private-key armour; and an entropy
  rule for random-looking tokens (hex digests, ULIDs, UUIDs and Anthropic request, message and
  tool-use IDs are left alone, 04 §6). No cap: nothing is skipped (L242 H3).
- Both also scan a decoded view of JSON content (every string, every duplicate key kept, at any
  depth, with control characters as line breaks): a token followed by an escaped tab or
  `\\u001b` evades gitleaks' rule boundaries in the raw text (measured on 8.30.1). The view is
  built without recursion; a document over the node cap, or too deep for the JSON parser,
  refuses (`content:json-too-large`, `content:json-too-deep`), never skips (P4-08r N8).
- Both also scan a normalised view of every file (RT-REC-20, RT-REC-21): HTML entities, JSON and
  Python backslash escapes and percent-encoding decoded until nothing changes, NFKC, and every
  format (Cf) character (zero-width characters, the soft hyphen, bidi controls) and the other
  invisible fillers removed. SENTINEL's own checks also read a hex view (every hex digit in
  order, `0x` prefixes dropped), which catches hex with any separator and `\\xNN` escapes. The
  joined views also remove terminal escapes and controls, and the lead view removes only each
  escape's introducer, so an unterminated control string inside a value does not split it
  (P4-10b-recr L10). Any hit in any view refuses; the raw text is always scanned too.

Proven-derived values only (L242 H2). Before scanning, a trace's values that the gate has proven
are derived get a same-shape placeholder: the top-level `hash` and `prev_hash` of each event
after the keyed verify PASSED; `data.key_fingerprint` of `run.created` when it equals this key's
fingerprint; a blob reference at its schema position when it is the sha256 of an exported blob;
and, after the keyed verify PASSED, `data.dedupe_sha256` of a `manager.*` event
(`data.idempotency_key` in a trace written before P5-06c; a sha256 by construction, L247).
Before any value is masked it is checked against every registered value: a
value that equals or contains one is never masked, and the export refuses
(`value:registered-at-masked-position`, RT-REC-22). For that key the gate also reads the run's own work-item record from the
source's `manager.db` (by `run.created`'s `work_item_id`): when the record is there, only the
recorded key is masked; when there is no store or no record, the L247 shape rule stands (a
lowercase 64-hex value); a store that cannot be read safely masks nothing (P4-08r N5). Only on a
line that is exactly the writer's canonical JSON; nothing nested or unknown is touched. Anything
a scanner still flags refuses the export.

The API's opaque block fields (P5-06d). Two more values get a same-shape placeholder in
SENTINEL's own checks: the top-level `signature` of a `thinking` block and the top-level `data`
of a `redacted_thinking` block. The API sets them (an integrity token, encrypted data), the model
never writes them, and they are not credentials, but they are random base64 that the entropy
rule flags. Only in a blob that a trace whose keyed verify PASSED references as an
`llm.response` event's `output_blob` (the blob is the API's content-block list) or as an
`llm.request` event's `input_blob` (a Messages API request body, `llm/request.py::build_params`:
only the blocks of an assistant message's `content` list, which pass earlier thinking back).
Only when the blob is exactly the canonical JSON of that shape, the block has exactly the API's
keys and the value is strict, canonical, padded standard base64 (no `_` or `-`). The value is
decoded, and the value and its bytes are checked before anything is masked (P5-06dr): the
RT-REC-22 rule holds (one that holds a registered value, plain or in its hex view, is never
masked, and the export refuses with `value:registered-at-masked-position`); a provider pattern
(also without its boundary lookaround, as inside base64 a key next to a letter has none) or
private-key armour in either, or a random-looking token in the bytes, is not masked and refuses
by its rule. The registered-value checks also read such a blob raw, every view and decode round
of it with its hex view, and gitleaks reads it raw as every file (L268). The thinking text,
every other block (user messages, tool inputs and results, the system prompt, the tools) and
every other blob are scanned as before.

Traces (L48; L-J14; L-J20; L242 H5; P4-08r N2). Every `.jsonl` is a trace, and every line of a
trace must be exactly the writer's canonical JSON (`trace:not-canonical`). Trace-event-shaped
content anywhere else (an object with `seq`, `prev_hash` and `hash`, at any depth: a JSON array,
pretty-printed JSON, escaped keys, JSON inside a JSON string, a code block in Markdown) refuses
(`trace:not-jsonl` for JSONL events in another file, else `trace:event-shaped-content`), and so
does such content in a blob. The run ID comes from the content.

The keyed check is P4-04's `verify_trace_result` on the quarantined bytes, with the anchors of
the source data directory (its index row, PR records, run reports and kill reports): exactly
what `sentinel trace verify` checks (M4; L244). Only PASS under the current key exports. Every
other verdict refuses, with the verdict as the rule: `trace:keyed-verify-failed` (FAILED),
`trace:keyed-verify-not-checked` (NOT CHECKED: another key, or no anchor for the trace there),
`trace:keyed-verify-cannot-run`, `trace:keyed-verify-rebuilt-anchor` (the SQLite anchor was
rebuilt from the file, so a cut made before the rebuild is not excluded: never a pass, RT-REC-01). A refused trace is still scanned with its blobs (unmasked where
nothing is proven), and every finding is reported by rule ID: no secret check is skipped
because a trace condition refused first.

Scripted traces (L48, L250): only into `traces/scripted/`, and only when every provenance
marker of the trace is `scripted` (`run.created`'s, each `llm.*` event's, and any other
`provenance` field at any depth). Never anywhere else, and a live or system trace never goes
into `traces/scripted/`. Every `repo_id` must be a registered fixture repository (the
`roombook-sNN` pattern AND a key of `settings.repos`; P4-08r N7) or the configured H3 repository.
A Trap trace (one bound for `traces/trap/`, or one whose source data directory carries the Trap
marker that `cli._trap_isolated_dir` writes, lies under a `trap_runs/` folder or is otherwise not
shown to be another data directory; `_is_trap_source`) is withheld unless the pack may be
committed (L-J20; RT-REC-27; P4-10b-rec M3).

The run's repository (L-J14, L-J20; F-22). The allowlist check above reads every `repo_id`,
whoever wrote it and at any depth. A run trace must also name its own repository at a position
that only SENTINEL's code writes, with actor `system`, always from the run's bound repository
(`WorkItem.repo_id`; 15 L-G28: no report text and no model output reaches it): the run manager's
`manager.queued`, `manager.admitted` and `manager.duplicate` (the top-level `data.repo_id`), or
the orchestrator's own request to prepare the repository (`tool.requested` with requester `code`
and action `prepare_from_revision`; `data.arguments.repo_id`). The manager writes its events
before triage, so the trace of a run that ended at triage names its repository like any other.
A run trace in which none of these positions names a repository refuses (`trace:no-repo-id`),
whatever else in it does: the model's triage answer, a model's tool arguments, an event with
another actor, any other event type or depth. All of these positions must carry the same ID
(`trace:repo-ids-disagree`). The list is explicit (`_code_written_repo_id`), the rule only
refuses more than the allowlist check alone did, and the keyed check above is what shows that
SENTINEL's writer wrote these events.

Blob references (P4-08r M3, N3) are found where the event schema (`domain/events.py`) types
them: every `Sha256Hex` field named `*_blob` or `*_ref` of a payload model in `EVENT_PAYLOADS`,
at any depth (`llm.request` `input_blob`, `llm.response` and `tool.*` `output_blob`,
`evidence.recorded` `evidence.output_ref`). For a type the schema leaves free-form (no payload
model, such as `plan.updated`), a top-level `*_blob` field (`text_blob`) is one. Each blob is
read from the source store, checked against its hash, scanned and exported with the trace; any
other 64-hex value under a reference-like key, or naming a stored blob, refuses the trace.

A finding prints the rule ID, the file's index and its sha256 (and a line number), never a name,
a value or an excerpt (L242 H4).

Decisions (16 L-J10): each one is an `export.checked` system event (file sha256, verdict, rule,
and the file index, line, verify classes, stage and scanner sha256). An event the system trace
does not take goes to `<data_dir>/export.log` instead, never committed; the verdict counts such
fallbacks (`fallback`) and decisions recorded nowhere (`unrecorded`), and the CLI prints both.
An ALLOW is recorded before the copy, and the copy does not start if neither record is written.

An operator function, never an agent tool (CL rule 7).

Known limits:

- A hex-only or letters-only secret that is not registered and has no provider shape is caught
  only by gitleaks' generic rule, which misses about 2 % of random generic values (stopwords,
  letters-only values).
- The entropy rule does not read the API's opaque block fields themselves (P5-06d, above), and
  only the API sets them in a live run (a scripted run's come from committed fixtures, which CI
  scans). So three cases pass that the rule refused before (P5-06dr): a token that only gitleaks
  knows (no SENTINEL pattern, not random-looking by the rule) inside the decoded bytes, as
  gitleaks decodes only a value that is base64 as a whole; a value split across two such
  fields, or across one and the next text (REC-4.11: split across fields); and a token encoded
  a second time inside the decoded bytes (hex, base64 or percent-encoded there), since the
  decoded bytes are checked once, not decoded again (P5-06dr LOW-6, 5 of 43 probes).
- A Google-key shape (`AIza` and 35 letters or digits) occurs in about 2 in 100,000 random
  1 KB fields by chance; that field is not masked and the export refuses (fail closed).
- gitleaks' generic rule flags a proven-derived value under a name that holds `key` (measured on
  8.30.1 with random values: a 64-hex `idempotency_key` 299 of 300 times, a 16-hex
  `key_fingerprint` 10 of 300), and the raw pass refuses it like any other finding, masked or
  not: that is what CI would flag in the committed file. So the run manager names its digest
  `dedupe_sha256` (0 of 300, P5-06c), a trace written before that is refused, and an audit key
  whose fingerprint gitleaks flags cannot export a trace until the key or the field changes.
- gitleaks reads stdin in chunks and can miss a generic key that a chunk boundary cuts (P4-08r
  N4: about 1 to 3 per 3,000 such keys, varying with the position). gitleaks therefore reads the
  payload twice, the second time with a blank line after every line, which gives its reader a
  safe boundary after each line: in P4-10c-rec2's probe (3 x 3,000 generic keys) every
  position-dependent miss was caught by that pass, and the only keys missed by both passes were
  missed when scanned alone too (the rule's own misses, above). SENTINEL's own checks do not
  depend on the position.
- The copy hard-links from the quarantine. When the data directory is on another filesystem
  than the repository (EXDEV), each file's verified bytes are written to a temporary file in its
  destination directory, synced and linked to the name there, never overwriting (P4-08r N6); a
  crash in between can leave that temporary dotfile (`.export-*.tmp`, scanned content) behind.
- A settings object without a repository registry (`repos`), which only tests build, keeps the
  fixture pattern alone for the `repo_id` check (P4-08r N7).
- Two kinds of real run trace hold no code-written position that names a repository and are
  refused (`trace:no-repo-id`; F-22): a duplicate delivery recorded before F-21 (the manager
  writes no `manager.queued` for a duplicate, and its `manager.duplicate`, a code-written
  position, carried no `repo_id` then), and a `sentinel trap run` trace recorded while the
  runner's manager wrote to another data directory than the run (F-20: no `manager.*` event
  reached the trace, so it holds no such position at all), unless that run prepared its
  repository.
- The repository rule believes what SENTINEL's own code wrote at those positions. It does not
  check that the named repository is the one the sandbox prepared or the forge was called for,
  it does not look at the order of the events, and a `repo_id` at any other position (a hint)
  is only checked against the allowlist: one that names another allowlisted repository than
  the run's own does not refuse.
- The system trace is snapshotted when read: an event written to it before the keyed verify
  reads its anchor makes the anchor run ahead of the copy, and the export refuses (fail closed).
- The normalised view does not map look-alike letters of other scripts (confusables), and a
  value split by whitespace, across lines or across fields is not one string (REC-4.11).
- gitleaks reads every view of a file (raw, decoded JSON, normalised, joined, bare, lead), in
  two passes (N4), so a very large export can reach the scan timeout; that refuses
  (`scanner:timeout`), never skips.
"""

from __future__ import annotations

import base64
import bisect
import contextlib
import copy
import errno
import functools
import hashlib
import html
import json
import math
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import types
import typing
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Final, get_args, get_origin
from urllib.parse import quote, quote_plus, unquote

from pydantic import BaseModel

from sentinel.audit.chain import Chain, ChainKeyError
from sentinel.audit.keyproof import UnsafeIndex, connect_index_readonly
from sentinel.audit.safeio import UnsafeFile, open_regular, strict_loads
from sentinel.audit.verify import verify_trace_result
from sentinel.domain.common import (
    INSTANCE_ID_FILE,
    Actor,
    canonical_json_bytes,
    is_ulid,
    new_ulid,
    utc_now,
)
from sentinel.domain.events import (
    DEDUPE_FIELD,
    EVENT_PAYLOADS,
    LEGACY_DEDUPE_FIELD,
    EventDraft,
    EventScope,
    EventType,
    ExportCheckedData,
)
from sentinel.domain.grammars import Sha256Hex
from sentinel.policy.redactor import _PROVIDER_PATTERNS, private_key_spans
from sentinel.storage.layout import StorageLayout

__all__ = [
    "ALLOWED_DIRS",
    "ALLOWED_FILES",
    "GITLEAKS_VERSION",
    "ExportFinding",
    "ExportVerdict",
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
#: Applied with `fullmatch`; `\Z` and ASCII digits so that neither `re.match` nor a trailing
#: newline nor a non-ASCII digit can widen it (RT-REC-25).
FIXTURE_REPO_RE: Final = re.compile(r"^roombook-s[0-9]{2}\Z")
#: The folder `trap run` keeps its isolated data directories in (`cli._trap_isolated_dir`): a
#: trace whose source data directory lies under it is a Trap trace whatever the destination
#: (L-J20; RT-REC-27).
TRAP_RUNS_DIR: Final = "trap_runs"
#: The instance ID file of a data directory (`domain.common.INSTANCE_ID_FILE`).
INSTANCE_ID_NAME: Final = INSTANCE_ID_FILE
#: The Trap marker: `cli._trap_isolated_dir` writes it into every `trap run` isolated data
#: directory, so the gate identifies a Trap source positively, wherever it lies (P4-10b-rec M3).
#: Anything at that name (file, link or directory) marks the directory as a Trap source.
TRAP_MARKER_NAME: Final = "trap_run.marker"
TRAP_MARKER_TEXT: Final = "sentinel trap run: an isolated data directory of Trap items (L-J20)\n"
LOG_NAME: Final = "export.log"
#: The run manager's store (`orchestrator/manager/store.py` DB_NAME), read for N5 only.
MANAGER_DB_NAME: Final = "manager.db"
#: gitleaks' exit code for "leaks found"; every other non-zero code is a scanner failure.
_LEAKS_EXIT: Final = 42
_GITLEAKS_CONFIG: Final = "[extend]\nuseDefault = true\n"
#: The neutral first line in front of everything gitleaks reads (see the module docstring).
_PAD_LINE: Final = b"#" + b" " * 65534 + b"\n"
_SEPARATOR: Final = "\n" * 8
_MIN_NEEDLE: Final = 8
_MAX_JSON_DEPTH: Final = 64
#: Nodes of one decoded JSON document or event payload; more refuses (N8), never skips.
_MAX_JSON_NODES: Final = 4_000_000
_MAX_HITS_PER_RULE: Final = 5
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
#: The chain fields of an event: an object with all three keys is trace-event-shaped (N2).
_CHAIN_KEY_RES: Final = tuple(re.compile(rf'"{key}"\s*:') for key in ("prev_hash", "seq", "hash"))
_U_ESCAPE_RE: Final = re.compile(r"\\u([0-9a-fA-F]{4})")
_MAX_UNESCAPE_PASSES: Final = 8
#: Schema fields of type `Sha256Hex` with one of these name endings are blob references (N3).
_BLOB_NAME_SUFFIXES: Final = ("_blob", "_ref")
#: In a free-form event (no payload model), a top-level field with this ending is one.
_FREE_FORM_BLOB_SUFFIX: Final = "_blob"
#: A key that names a blob reference; one off a schema position refuses the trace.
_REFLIKE_KEY_RE: Final = re.compile(r"(?i)blob|(?:^|_)ref$|(?:^|_)refs$")
_PROVENANCE_TYPES: Final = frozenset({"run.created", "llm.request", "llm.attempt", "llm.response"})
#: The top-level `data` names of a `manager.*` event's idempotency key (L247; P5-06c).
_DEDUPE_FIELDS: Final = (DEDUPE_FIELD, LEGACY_DEDUPE_FIELD)
#: F-22: the run manager's events that carry the run's repository as the top-level
#: `data.repo_id` (`manager.duplicate` since F-21), and the code action whose request carries
#: it as `data.arguments.repo_id` (`_code_written_repo_id`). An explicit list: a new source is
#: a decision, never a side effect of a new event field.
_REPO_SOURCE_TYPES: Final = frozenset({"manager.queued", "manager.admitted", "manager.duplicate"})
_REPO_PREPARE_ACTION: Final = "prepare_from_revision"
#: P5-06d: the API's opaque field of each content-block type that carries one, with the block's
#: exact keys (`anthropic.types.ThinkingBlock`, `RedactedThinkingBlock`). The API sets the value
#: (an integrity token, encrypted data); the model never writes it, and it is not a credential.
_OPAQUE_BLOCKS: Final[dict[str, tuple[str, frozenset[str]]]] = {
    "thinking": ("signature", frozenset({"type", "thinking", "signature"})),
    "redacted_thinking": ("data", frozenset({"type", "data"})),
}
#: Strict standard base64, padded, the API's form of these fields (P5-06dr LOW-2): no `_` or `-`,
#: so no provider shape that holds one fits, and none of the gate's decoders (entities, escapes,
#: percent-encoding, NFKC, invisibles) changes such a value: every view holds it as the raw text
#: does. `_strict_base64` also requires the canonical encoding (zero padding bits).
_OPAQUE_VALUE_RE: Final = re.compile(
    r"(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?"
)
#: A provider pattern's one-character boundary lookaround, `(?<![...])` or `(?![...])`.
_LOOKAROUND_RE: Final = re.compile(r"\(\?<?!\[[^\]]*\]\)")
#: A Messages API request body: the keys `llm/request.py::build_params` writes (a test pins it).
_REQUEST_KEYS: Final = frozenset({
    "cache_control", "max_tokens", "messages", "model", "output_config", "system", "thinking",
    "tool_choice", "tools",
})
_REQUEST_REQUIRED_KEYS: Final = frozenset({"max_tokens", "messages", "model"})
#: The keyed verify's verdicts other than PASS, each with its rule (L244; the verdict is the rule).
_VERDICT_RULES: Final = {
    "DEFECT": "trace:keyed-verify-failed",
    "OTHER_KEY": "trace:keyed-verify-not-checked",
    "CANNOT_RUN": "trace:keyed-verify-cannot-run",
    # A REBUILT SQLite anchor is never a pass (RT-REC-01): a cut made before it is not excluded.
    "REBUILT": "trace:keyed-verify-rebuilt-anchor",
}

# Entropy rule.
_TOKEN_RE: Final = re.compile(r"[A-Za-z0-9+_=-]{20,}")
_HEX_RE: Final = re.compile(r"[0-9a-fA-F]+")
_ULID_IN_RE: Final = re.compile(r"[0-7][0-9A-HJKMNP-TV-Z]{25}")
_UUID_RE: Final = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
#: The shape of Anthropic's public IDs only (prefix, `01`, then base62 of the real lengths), so a
#: random secret behind one of these prefixes is still judged (RT-REC-28).
_PUBLIC_ID_RE: Final = re.compile(r"(?:req|msg|toolu|srvtoolu|msgbatch)_01[A-Za-z0-9]{18,30}")


# --- Findings and verdicts ------------------------------------------------------------------------


def _safe_rule(rule: str) -> str:
    return re.sub(r"[^A-Za-z0-9._:-]", "_", str(rule))[:80] or "unknown"


class ExportFinding(str):
    """A reason to refuse, as its one printable line: the rule ID, the file's index, its sha256
    and a line number. Never a name, a value or an excerpt (L242 H4). It is a `str` (its
    rendering), so a caller may join findings directly; `rule`, `index`, `sha256` and `line`
    are the parts, and `classes` the keyed verify's defect classes (recorded, not printed)."""

    rule: str
    index: int | None
    sha256: str | None
    line: int | None
    classes: tuple[str, ...]

    def __new__(
        cls,
        rule: str,
        index: int | None = None,
        sha256: str | None = None,
        line: int | None = None,
        *,
        classes: tuple[str, ...] = (),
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
        self.classes = tuple(classes)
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
    #: Decisions the system trace did not take, written to `<data_dir>/export.log` instead.
    fallback: int = 0
    #: Decisions written nowhere (neither the system trace nor `export.log` took them).
    unrecorded: int = 0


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
    """One file of the export, by index, never by name."""

    index: int
    data: bytes
    #: The repository-relative output path. Never printed.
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

    def finding(
        self, rule: str, line: int | None = None, *, classes: tuple[str, ...] = ()
    ) -> ExportFinding:
        return ExportFinding(rule, self.index, self.sha256, line, classes=classes)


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


# --- JSON helpers (N8: any depth, no recursion, a node cap that refuses) -------------------------


class _Pairs(list):  # type: ignore[type-arg]
    """A decoded JSON object as its (key, value) pairs, so a duplicate key hides nothing."""


def _loads_all(text: str) -> Any:
    """`json.loads` keeping every pair of every object; too deep for the parser refuses."""
    try:
        return json.loads(text, object_pairs_hook=_Pairs)
    except RecursionError:
        raise _Deny(ExportFinding("content:json-too-deep")) from None


def _strings(value: Any) -> Iterator[str]:
    """Every string of a decoded JSON value, keys included, at any depth."""
    stack: list[Any] = [value]
    nodes = 0
    while stack:
        item = stack.pop()
        nodes += 1
        if nodes > _MAX_JSON_NODES:
            raise _Deny(ExportFinding("content:json-too-large"))
        if isinstance(item, str):
            yield item
        elif isinstance(item, _Pairs):
            for key, sub in reversed(item):
                stack.append(sub)
                stack.append(key)
        elif isinstance(item, dict):
            for key, sub in reversed(list(item.items())):
                stack.append(sub)
                stack.append(str(key))
        elif isinstance(item, list):
            stack.extend(reversed(item))


def _nodes(value: Any) -> Iterator[tuple[tuple[Any, ...], str | None, Any]]:
    """(path, key, value) of every node of a parsed payload, at any depth; a list item carries
    its list's key."""
    stack: list[tuple[tuple[Any, ...], str | None, Any]] = [((), None, value)]
    count = 0
    while stack:
        path, key, item = stack.pop()
        count += 1
        if count > _MAX_JSON_NODES:
            raise _Deny(ExportFinding("content:json-too-large"))
        yield path, key, item
        if isinstance(item, dict):
            for sub_key, sub in reversed(list(item.items())):
                stack.append(((*path, str(sub_key)), str(sub_key), sub))
        elif isinstance(item, list):
            for position in range(len(item) - 1, -1, -1):
                stack.append(((*path, position), key, item[position]))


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
        except (ValueError, RecursionError):
            continue
        if _looks_like_event(obj):
            return True
    return False


def _event_shaped(text: str) -> bool:
    """N2: the text holds the chain keys of a trace event (`prev_hash`, `seq`, `hash`) as JSON
    keys, however they are encoded: every `\\uXXXX` escape decoded (repeatedly, for JSON inside
    JSON strings) and every backslash dropped. A superset of "an event-shaped object at any
    depth", so a JSON array, pretty-printed JSON, escaped keys and a Markdown code block are all
    caught; it fails closed."""
    if "\\" not in text and '"prev_hash"' not in text:
        return False
    for _ in range(_MAX_UNESCAPE_PASSES):
        decoded = _U_ESCAPE_RE.sub(lambda m: chr(int(m.group(1), 16)), text)
        if decoded == text:
            break
        text = decoded
    flat = text.replace("\\", "")
    return all(pattern.search(flat) for pattern in _CHAIN_KEY_RES)


def _non_canonical_line(item: _Item) -> int | None:
    """The first line of a trace that is not exactly the writer's canonical JSON, or None."""
    lines = item.text.split("\n")
    for number, event in enumerate(item.events, start=1):
        if event is None:
            continue
        try:
            canonical = canonical_json_bytes(event).decode("utf-8")
        except (ValueError, TypeError):
            return number
        if number > len(lines) or lines[number - 1] != canonical:
            return number
    return None


# --- Blob references, from the event schema (M3, N3) ---------------------------------------------


def _is_sha256_type(hint: Any) -> bool:
    if hint == Sha256Hex:
        return True
    if get_origin(hint) in (typing.Union, types.UnionType):
        return any(_is_sha256_type(arg) for arg in get_args(hint))
    return False


def _nested_models(hint: Any, many: bool = False) -> Iterator[tuple[type[BaseModel], bool]]:
    """Payload models inside a type hint, and whether they sit in a list, tuple or mapping."""
    origin = get_origin(hint)
    if origin is Annotated:
        yield from _nested_models(get_args(hint)[0], many)
    elif origin in (typing.Union, types.UnionType):
        for arg in get_args(hint):
            yield from _nested_models(arg, many)
    elif origin in (list, tuple, set, frozenset):
        for arg in get_args(hint):
            if arg is not Ellipsis:
                yield from _nested_models(arg, True)
    elif origin is dict:
        args = get_args(hint)
        if len(args) == 2:
            yield from _nested_models(args[1], True)
    elif origin is None and isinstance(hint, type) and issubclass(hint, BaseModel):
        yield hint, many


def _collect_positions(
    model: type[BaseModel], prefix: tuple[str, ...], found: list[tuple[str, ...]], seen: frozenset
) -> None:
    if model in seen or len(prefix) > 24:
        return
    seen = seen | {model}
    try:
        hints = typing.get_type_hints(model, include_extras=True)
    except Exception:
        hints = {}
    for name, info in model.model_fields.items():
        hint = hints.get(name, info.annotation)
        typed = _is_sha256_type(hint) or (
            info.annotation is str and list(info.metadata) == list(get_args(Sha256Hex)[1:])
        )
        if name.endswith(_BLOB_NAME_SUFFIXES) and typed:
            found.append((*prefix, name))
            continue
        for nested, many in _nested_models(hint):
            _collect_positions(nested, (*prefix, name, "*") if many else (*prefix, name), found, seen)


@functools.cache
def _schema_positions() -> dict[str, tuple[tuple[str, ...], ...]]:
    """{event type: the paths in `data` that the schema types as blob references}, for every
    type with a payload model (an empty tuple when it has none). `*` is any list item."""
    out: dict[str, tuple[tuple[str, ...], ...]] = {}
    for etype, model in EVENT_PAYLOADS.items():
        found: list[tuple[str, ...]] = []
        _collect_positions(model, (), found, frozenset())
        out[etype.value] = tuple(found)
    return out


def _values_at(data: Any, path: tuple[str, ...]) -> list[tuple[tuple[Any, ...], Any]]:
    current: list[tuple[tuple[Any, ...], Any]] = [((), data)]
    for part in path:
        following: list[tuple[tuple[Any, ...], Any]] = []
        for where, obj in current:
            if part == "*":
                if isinstance(obj, list):
                    following.extend(((*where, i), v) for i, v in enumerate(obj))
                elif isinstance(obj, dict):
                    following.extend(((*where, str(k)), v) for k, v in obj.items())
            elif isinstance(obj, dict) and part in obj:
                following.append(((*where, part), obj[part]))
        current = following
    return current


def _event_ref_values(event: dict[str, Any]) -> list[tuple[tuple[Any, ...], Any]]:
    """(path in `data`, value) of every blob-reference position of one event (module docstring)."""
    data = event.get("data")
    if not isinstance(data, dict):
        return []
    kind = str(event.get("type"))
    positions = _schema_positions()
    if kind in positions:
        return [hit for path in positions[kind] for hit in _values_at(data, path)]
    return [
        ((key,), value)
        for key, value in data.items()
        if isinstance(key, str) and key.endswith(_FREE_FORM_BLOB_SUFFIX)
    ]


def _set_at(data: Any, where: tuple[Any, ...], value: Any) -> None:
    holder = data
    for part in where[:-1]:
        holder = holder[part]
    holder[where[-1]] = value


def _refs(events: list[dict[str, Any] | None]) -> tuple[dict[str, set[int]], list[int]]:
    """({sha: lines} of the references at schema positions, lines with an unknown reference)."""
    known: dict[str, set[int]] = {}
    unknown: list[int] = []
    for number, event in enumerate(events, start=1):
        if event is None or not isinstance(event.get("data"), dict):
            continue
        accepted: set[tuple[Any, ...]] = set()
        for where, value in _event_ref_values(event):
            if value is None:
                continue
            if not isinstance(value, str) or not _HEX64.fullmatch(value):
                unknown.append(number)
                continue
            known.setdefault(value, set()).add(number)
            accepted.add(where)
        for where, key, value in _nodes(event["data"]):
            if where in accepted or key is None or not isinstance(value, str):
                continue
            if _REFLIKE_KEY_RE.search(key) and _ANY_HEX64.fullmatch(value):
                unknown.append(number)
    return known, unknown


# --- Placeholders (H2) --------------------------------------------------------------------------


@dataclass(frozen=True)
class _Proofs:
    chain_ok: bool
    fingerprint: str | None
    blobs: frozenset[str]
    #: N5: the run's own work-item key from the source's manager store. With
    #: `work_item_known=False` there was no record, and the L247 shape rule applies.
    work_item_key: str | None = None
    work_item_known: bool = False
    #: Every form of every registered value, lower-cased (RT-REC-22): a value holding one is
    #: never masked.
    registered: tuple[str, ...] = ()

    def idempotency_proven(self, value: str) -> bool:
        return value == self.work_item_key if self.work_item_known else True

    def may_mask(self, value: str) -> bool:
        """RT-REC-22: masking never hides a registered value. A value that equals or contains
        any form of one is left in place, so the scans see it, and the line is reported. The
        comparison is case-folded, so a case-changed hex key counts too."""
        folded = value.lower()
        return not any(needle in folded for needle in self.registered)


def _placeholder_text(item: _Item, proofs: _Proofs, flagged: list[int] | None = None) -> str:
    """The trace text with only the proven-derived values replaced by same-shape zeros. A value
    at a masked position that holds a registered value is never masked; its line goes to
    `flagged` (RT-REC-22)."""
    lines = item.text.split("\n")
    out: list[str] = []

    def mask(value: str, number: int) -> bool:
        if proofs.may_mask(value):
            return True
        if flagged is not None and number not in flagged:
            flagged.append(number)
        return False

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
                    if isinstance(value, str) and _HEX64.fullmatch(value) and mask(value, number):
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
                    and mask(fp, number)
                ):
                    data["key_fingerprint"] = "0" * len(fp)
                for where, value in _event_ref_values({"type": kind, "data": data}):
                    if (
                        isinstance(value, str)
                        and _HEX64.fullmatch(value)
                        and value in proofs.blobs
                        and mask(value, number)
                    ):
                        _set_at(data, where, "0" * 64)
                # L247: our code computes a `manager.*` event's idempotency key as a sha256, so
                # after the keyed verify passed it is proven derived. Top-level `data` only; when
                # the run's work-item record is available, only its own key (N5). Its name is
                # `dedupe_sha256` since P5-06c, `idempotency_key` in an older trace; the raw
                # pass (`_scan`) still reads it unmasked, as CI does.
                for name in _DEDUPE_FIELDS:
                    key = data.get(name)
                    if (
                        proofs.chain_ok
                        and kind.startswith("manager.")
                        and isinstance(key, str)
                        and _HEX64.fullmatch(key)
                        and proofs.idempotency_proven(key)
                        and mask(key, number)
                    ):
                        data[name] = "0" * 64
                new["data"] = data
            out.append(canonical_json_bytes(new).decode("utf-8"))
        except (ValueError, TypeError, KeyError, IndexError):
            out.append(line)
    return "\n".join(out)


# --- The API's opaque block fields (P5-06d) ---------------------------------------------------------


def _api_blob_refs(item: _Item) -> tuple[set[str], set[str]]:
    """(input blobs, output blobs) of a trace: the top-level `data.input_blob` of each
    `llm.request` event and `data.output_blob` of each `llm.response` event, on a line that is
    exactly the writer's canonical JSON. The caller takes them only from a trace whose keyed
    verify PASSED, so the events are the writer's own."""
    lines = item.text.split("\n")
    found: dict[str, set[str]] = {"llm.request": set(), "llm.response": set()}
    names = {"llm.request": "input_blob", "llm.response": "output_blob"}
    for number, event in enumerate(item.events, start=1):
        kind = event.get("type") if isinstance(event, dict) else None
        if kind not in names or number > len(lines):
            continue
        data = event.get("data") if isinstance(event, dict) else None
        value = data.get(names[kind]) if isinstance(data, dict) else None
        if not isinstance(value, str) or not _HEX64.fullmatch(value):
            continue
        try:
            if canonical_json_bytes(event).decode("utf-8") != lines[number - 1]:
                continue
        except (ValueError, TypeError):
            continue
        found[kind].add(value)
    return found["llm.request"], found["llm.response"]


def _is_block(value: Any) -> bool:
    return isinstance(value, dict) and isinstance(value.get("type"), str)


def _api_blocks(doc: Any, *, request: bool, response: bool) -> list[dict[str, Any]] | None:
    """The content blocks whose opaque field may be masked, or None when `doc` does not have
    the API's shape. An `llm.response` output blob: the content-block list itself. An
    `llm.request` input blob, a Messages API request body: the blocks of each assistant
    message's `content` list only, never a user message (tool results included), the system
    prompt or the tools."""
    if response and isinstance(doc, list):
        return doc if all(_is_block(block) for block in doc) else None
    if not request or not isinstance(doc, dict):
        return None
    if not _REQUEST_REQUIRED_KEYS <= set(doc) <= _REQUEST_KEYS:
        return None
    messages, model, max_tokens = doc["messages"], doc["model"], doc["max_tokens"]
    if not isinstance(messages, list) or not isinstance(model, str):
        return None
    if not isinstance(max_tokens, int) or isinstance(max_tokens, bool):
        return None
    blocks: list[dict[str, Any]] = []
    for message in messages:
        if not isinstance(message, dict) or set(message) != {"role", "content"}:
            return None
        role, content = message["role"], message["content"]
        if role not in ("user", "assistant"):
            return None
        if isinstance(content, str):
            continue
        if not isinstance(content, list) or not all(_is_block(block) for block in content):
            return None
        if role == "assistant":
            blocks.extend(content)
    return blocks


def _strict_base64(value: str) -> bytes | None:
    """The bytes of a strict, canonical, padded standard base64 value, else None."""
    if not value or not _OPAQUE_VALUE_RE.fullmatch(value):
        return None
    try:
        raw = base64.b64decode(value, validate=True)
    except ValueError:
        return None
    return raw if base64.b64encode(raw).decode("ascii") == value else None


@functools.cache
def _unbounded_patterns() -> tuple[tuple[str, re.Pattern[str]], ...]:
    """SENTINEL's provider patterns that have a boundary lookaround, without it (P5-06dr LOW-2):
    inside base64 an AWS or Google key next to a letter has no boundary, for SENTINEL's pattern
    or for gitleaks' rule."""
    out: list[tuple[str, re.Pattern[str]]] = []
    for kind, pattern in _PROVIDER_PATTERNS:
        bare = _LOOKAROUND_RE.sub("", pattern.pattern)
        if bare != pattern.pattern:
            out.append((kind, re.compile(bare, re.ASCII)))
    return tuple(out)


def _opaque_hits(value: str, decoded: str) -> list[str]:
    """The rules SENTINEL's provider and entropy checks find in an opaque value or in its
    decoded bytes (P5-06dr LOW-2, LOW-3): every provider pattern, also without its boundary
    lookaround, and private-key armour, in either; the entropy rule in the decoded bytes (the
    value itself is random base64 by design: that is the rule it is spared)."""
    found: list[str] = []
    for kind, pattern in (*_PROVIDER_PATTERNS, *_unbounded_patterns()):
        rule = f"provider:{kind}"
        if rule not in found and (pattern.search(value) or pattern.search(decoded)):
            found.append(rule)
    if any(next(iter(private_key_spans(text)), None) is not None for text in (value, decoded)):
        found.append("provider:private_key")
    if any(_random_token(match.group()) for match in _TOKEN_RE.finditer(decoded)):
        found.append("entropy:high")
    return found


def _opaque_placeholder_text(
    text: str,
    *,
    request: bool,
    response: bool,
    registered: tuple[str, ...],
    flagged: list[int],
    hits: list[str] | None = None,
) -> str:
    """P5-06d: an `llm.request` input blob or `llm.response` output blob with only the API's
    opaque block fields (a `thinking` block's top-level `signature`, a `redacted_thinking`
    block's top-level `data`) replaced by same-shape zeros, at the positions `_api_blocks`
    names. Only when the blob is exactly the canonical JSON of that shape (as the model client
    writes it), the block has exactly the API's keys and the value is strict standard base64.
    The value and its decoded bytes (as Latin-1, and as UTF-8 for a non-ASCII registered value)
    are checked first. One that holds a registered value, plain or in its hex view, is never
    masked; its line goes to `flagged` (RT-REC-22). One in which `_opaque_hits` finds a
    provider shape or (decoded) a random-looking token is not masked either; its rules go to
    `hits`, and they refuse the export. Everything else is the text as it is."""
    try:
        doc = strict_loads(text, max_depth=_MAX_JSON_DEPTH)
        if canonical_json_bytes(doc).decode("utf-8") != text:
            return text
    except (ValueError, TypeError):
        return text
    blocks = _api_blocks(doc, request=request, response=response)
    if not blocks:
        return text
    proofs = _Proofs(False, None, frozenset(), registered=registered)
    changed = False
    for block in blocks:
        spec = _OPAQUE_BLOCKS.get(block["type"])
        if spec is None or set(block) != spec[1]:
            continue
        name = spec[0]
        value = block[name]
        raw = _strict_base64(value) if isinstance(value, str) else None
        if raw is None:
            continue
        decoded = raw.decode("latin-1")
        forms = (value, decoded, raw.decode("utf-8", errors="replace"))
        if not all(proofs.may_mask(form) and proofs.may_mask(_hex_view(form)) for form in forms):
            if 1 not in flagged:
                flagged.append(1)  # canonical JSON is one line
            continue
        found = _opaque_hits(value, decoded)
        if found:
            if hits is not None:
                hits.extend(rule for rule in found if rule not in hits)
            continue
        block[name] = "0" * len(value)
        changed = True
    return canonical_json_bytes(doc).decode("utf-8") if changed else text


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
            if " " in part:
                forms.add(part.replace(" ", "+"))  # a form-encoded space, inside a decoded view
            forms.add(_fold(part))  # an accented value as the folded views hold it (L1)
            for form in forms:
                if len(form) >= _MIN_NEEDLE:
                    out.setdefault(form, "value:registered")
        raw = value.encode("utf-8")
        for form in _b64_forms(raw):
            out.setdefault(form, "value:base64")
        out.setdefault(raw.hex(), "value:hex")
        out.setdefault(raw.hex().upper(), "value:hex")
    return [(rule, needle) for needle, rule in out.items()]


def _hex_needles(values: Iterable[str]) -> list[tuple[str, str]]:
    """(rule, needle) for the hex view (RT-REC-20): the lower-case hex of every registered value,
    and a value that is itself long hex (the audit key), lower-cased."""
    out: dict[str, str] = {}
    for value in values:
        out.setdefault(value.encode("utf-8").hex(), "value:hex")
        if len(value) >= 32 and _HEX_RE.fullmatch(value):
            out.setdefault(value.lower(), "value:registered")
    return [(rule, needle) for needle, rule in out.items()]


# --- Normalised views (RT-REC-20, RT-REC-21) -------------------------------------------------------
#
# Besides its raw bytes, every file is scanned in a normalised view: the text decoded until
# nothing changes (at most `_MAX_DECODE_PASSES` rounds) from HTML entities, JSON and Python
# backslash escapes (`\uXXXX`, `\UXXXXXXXX`, `\xNN` runs as UTF-8 bytes, octal, the one-letter
# escapes) and percent-encoding, with NFKC applied and every format (Cf) character, every
# nonspacing combining mark (Mn) and the other invisible fillers removed in each round. A hex view (every `0x` prefix dropped, then every
# character that is not a hex digit, lower-cased) catches hex with any separator and `\xNN`.
# The registered-value needles and the provider patterns run over every view, the scanner reads
# the normalised view too, and any hit refuses. Every view is additive: the raw text is always
# scanned as well, so decoding can only add findings.

_MAX_DECODE_PASSES: Final = 8
#: Invisible characters outside Cf and Mn that render as nothing (Hangul and halfwidth fillers,
#: the Braille blank), as inclusive code point ranges.
_INVISIBLE_EXTRA: Final = (
    (0x115F, 0x1160), (0x2800, 0x2800), (0x3164, 0x3164), (0xFFA0, 0xFFA0),
)
#: H1 (RT-REC-21): every ECMA-48 escape form, removed from the joined view before the remaining
#: controls: CSI (7- and 8-bit), the control strings OSC, DCS, SOS, PM and APC up to their
#: terminator (BEL or ST), and every other escape, ESC + intermediates + one final byte
#: (`\x1b[ -/]*[0-~]`: `ESC 7`, `ESC c`, `ESC =`, `ESC # 8`, `ESC ( B`, `ESC M` ...).
_ANSI_RE: Final = re.compile(
    r"(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]"
    r"|(?:\x1b[\]PX^_]|[\x90\x98\x9d\x9e\x9f])[^\x07\x1b\x9c]*(?:\x07|\x1b\\|\x9c)?"
    r"|\x1b[ -/]*[0-~]"
)
#: Every C0 and C1 control except the line break, removed from the joined view (a tab becomes
#: a space first: a value split by whitespace is the documented REC-4.11 limit).
_JOIN_CONTROL_RE: Final = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
#: L10 (P4-10b-recr): the introducer of every escape form, without a final byte or a string body:
#: CSI with its parameter and intermediate bytes (7- and 8-bit), the string introducers OSC, DCS,
#: SOS, PM and APC, and ESC with its intermediates. Removed (then every other control) for the
#: lead view: an unterminated `ESC P` or `ESC ]` inside a value makes the joined view take the
#: rest of the value as the string's body, and a CSI whose final byte is the value's next letter
#: takes that letter; removing only the introducer makes the value one string again.
_ESC_LEAD_RE: Final = re.compile(r"(?:\x1b\[|\x9b)[0-?]*[ -/]*|\x1b[\]PX^_]|\x1b[ -/]*")
_HEX_RUN_RE: Final = re.compile(r"(?:\\x[0-9a-fA-F]{2})+")
_U_RUN_RE: Final = re.compile(r"(?:\\u[0-9a-fA-F]{4})+")
_ESCAPE_RE: Final = re.compile(r"\\(?:U([0-9a-fA-F]{8})|u\{([0-9a-fA-F]{1,6})\}|([0-7]{1,3})|(.))", re.DOTALL)
_SIMPLE_ESCAPES: Final = {
    "n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "a": "\a",
}
_HEX_PREFIX_RE: Final = re.compile(r"0[xX](?=[0-9a-fA-F])")
_VIEW_CONTROL_RE: Final = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029]")
_NOT_HEX_RE: Final = re.compile(r"[^0-9a-fA-F]+")


#: Removed from the normalised view: format characters (Cf: zero-width characters, the soft
#: hyphen, bidi controls, the word joiner, tag characters ...) and nonspacing marks (Mn: a
#: combining mark inserted between two letters survives NFKC; the combining grapheme joiner and
#: the variation selectors are Mn). The view only feeds the scanners.
_INVISIBLE_CATEGORIES: Final = frozenset({"Cf", "Mn"})


@functools.cache
def _invisible_table() -> dict[int, None]:
    """`str.translate` table that deletes every invisible code point (built once; every one of
    them is outside ASCII, so an ASCII text needs no pass at all)."""
    table: dict[int, None] = {
        code: None
        for code in range(0x80, sys.maxunicode + 1)
        if unicodedata.category(chr(code)) in _INVISIBLE_CATEGORIES
    }
    for first, last in _INVISIBLE_EXTRA:
        table.update(dict.fromkeys(range(first, last + 1)))
    return table


def _strip_invisible(text: str) -> str:
    return text if text.isascii() else text.translate(_invisible_table())


def _fold(text: str) -> str:
    """NFKD (compatibility forms to their plain letters, every accent split off), then every
    invisible code point and nonspacing mark removed: an inserted mark, a fullwidth or styled
    letter and an NFC or NFD accent all fold to the same plain text (L1). The needles are folded
    the same way (`_needles`)."""
    if text.isascii():
        return text
    return _strip_invisible(unicodedata.normalize("NFKD", _strip_invisible(text)))


def _code_point(value: int) -> str:
    """A decoded code point; a surrogate or a value past the Unicode range is U+FFFD, so the
    view always encodes (L3)."""
    if not 0 <= value <= sys.maxunicode or 0xD800 <= value <= 0xDFFF:
        return "\ufffd"
    return chr(value)


def _decode_u_run(match: re.Match[str]) -> str:
    """A run of `\\uXXXX` escapes, surrogate pairs joined (JSON's form of an astral character)."""
    units = [int(h, 16) for h in re.findall(r"[0-9a-fA-F]{4}", match.group())]
    out: list[str] = []
    i = 0
    while i < len(units):
        unit = units[i]
        if 0xD800 <= unit < 0xDC00 and i + 1 < len(units) and 0xDC00 <= units[i + 1] < 0xE000:
            out.append(chr(0x10000 + ((unit - 0xD800) << 10) + (units[i + 1] - 0xDC00)))
            i += 2
            continue
        out.append("\ufffd" if 0xD800 <= unit < 0xE000 else chr(unit))
        i += 1
    return "".join(out)


def _decode_x_run(match: re.Match[str]) -> str:
    """A run of `\\xNN` escapes as bytes: UTF-8 when it decodes, else one character per byte."""
    raw = bytes(int(h, 16) for h in re.findall(r"[0-9a-fA-F]{2}", match.group()))
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _decode_escape(match: re.Match[str]) -> str:
    long_u, braced, octal, other = match.groups()
    if long_u is not None:
        return _code_point(int(long_u, 16))
    if braced is not None:
        return _code_point(int(braced, 16))
    if octal is not None:
        return _code_point(int(octal, 8))
    return _SIMPLE_ESCAPES.get(other, other)


def _unescape(text: str) -> str:
    """JSON and Python backslash escapes, decoded (an unknown escape drops its backslash)."""
    if "\\" not in text:
        return text
    text = _U_RUN_RE.sub(_decode_u_run, text)
    text = _HEX_RUN_RE.sub(_decode_x_run, text)
    return _ESCAPE_RE.sub(_decode_escape, text)


@dataclass(frozen=True)
class _Views:
    """The views of one text (RT-REC-20, RT-REC-21; review H1, M1). `normal`: decoded to a
    fixed point and folded, every control a line break (the scanner's token boundaries).
    `joined`: the same decoded text with every terminal escape sequence and every other control
    removed, so a value split by one is one string again (H1). `bare`: only the controls removed
    (a lone ESC or CSI byte before a letter of the value is not a sequence). `rounds`: the text
    and every
    decode round, for the hex view (M1: a `%` or `\\` between hex pairs is consumed by the
    decoder, so the hex view also reads the text before it)."""

    normal: str
    joined: str
    bare: str
    rounds: tuple[str, ...]
    #: The joined, bare and lead views of every earlier decode round (RT-REC-21 r2): a later
    #: round can decode part of a value away, so each round's text is joined too.
    earlier: tuple[str, ...] = ()
    #: Only each escape's introducer removed, then the controls (L10: an unterminated control
    #: string, or a CSI that takes the value's next letter as its final byte).
    lead: str = ""


def _views(text: str) -> _Views:
    current = text
    rounds = [text]
    for _ in range(_MAX_DECODE_PASSES):
        step = _fold(current)
        if "&" in step:
            step = html.unescape(step)
        step = _unescape(step)
        if "%" in step:
            step = unquote(step, errors="replace")
        if step == current:
            break
        rounds.append(step)
        current = step
    if current == text:
        return _Views(text, text, text, tuple(rounds), (), text)
    joined, bare, lead = _join(current)
    earlier: list[str] = []
    for step in rounds[1:-1]:
        for view in _join(step):
            if view not in (joined, bare, lead, *earlier):
                earlier.append(view)
    # Control characters (decoded tab, ESC, NUL ...) become line breaks, as in the
    # decoded JSON view, so that no token boundary of the scanner is hidden by one.
    return _Views(
        _VIEW_CONTROL_RE.sub("\n", current), joined, bare, tuple(rounds), tuple(earlier), lead
    )


def _join(text: str) -> tuple[str, str, str]:
    """(joined, bare, lead) of one decoded text: every escape sequence and then every other
    control removed; only the controls removed (a lone ESC before a letter of a value); and only
    each escape's introducer removed, then the controls (L10). A tab is a space in all three (a
    value split by whitespace is the REC-4.11 limit)."""
    spaced = text.replace("\t", " ")
    return (
        _JOIN_CONTROL_RE.sub("", _ANSI_RE.sub("", spaced)),
        _JOIN_CONTROL_RE.sub("", spaced),
        _JOIN_CONTROL_RE.sub("", _ESC_LEAD_RE.sub("", spaced)),
    )


def _normalised(text: str) -> str:
    """The normalised view of a text (see above): decoded to a fixed point, folded, invisibles
    removed. Equal to `text` when nothing in it is encoded, invisible or a compatibility form."""
    return _views(text).normal


def _joined(text: str) -> str:
    """The joined view (H1): decoded and folded, terminal escapes and controls removed."""
    return _views(text).joined


def _hex_view(text: str) -> str:
    """Every hex digit of the text in order, lower-cased, after dropping `0x` prefixes: hex with
    any separator (`aa:bb`, `aa bb`, `0xaa,0xbb`, `\\xaa\\xbb`, `%aa%bb`) becomes contiguous."""
    return _NOT_HEX_RE.sub("", _HEX_PREFIX_RE.sub("", text)).lower()


def _hex_hits(texts: str | Iterable[str], needles: list[tuple[str, str]]) -> list[str]:
    """The rules whose needle the hex view of any of `texts` holds (no line: the view has
    none). Every separator run between hex pairs is dropped, `%` and `\\` included (M1)."""
    found: list[str] = []
    for text in [texts] if isinstance(texts, str) else texts:
        view = _hex_view(text)
        found += [rule for rule, needle in needles if needle in view and rule not in found]
    return found


def _needle_hits(texts: str | Iterable[str], needles: list[tuple[str, str]]) -> list[str]:
    """The rules whose registered-value needle any of `texts` holds (no line)."""
    found: list[str] = []
    for text in [texts] if isinstance(texts, str) else texts:
        found += [rule for rule, needle in needles if rule not in found and needle in text]
    return found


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
            for part in re.split(r"[\x00-\x1f\x7f-\x9f  ]", value):
                if part:
                    pieces.append(part)
                    line_map.append(source)

    def by_line() -> None:
        for number, line in enumerate(item.scan_text.split("\n"), start=1):
            if "\\" not in line:
                continue
            try:
                obj = _loads_all(line)
            except ValueError:
                continue
            emit(_strings(obj), number)

    if item.kind == "trace" or _suffix(item.out_rel) == ".jsonl":
        by_line()
    else:
        try:
            obj = _loads_all(item.scan_text)
        except ValueError:
            by_line()
        else:
            emit(_strings(obj), None)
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
            rule = re.sub(r"[^A-Za-z0-9._-]", "_", str(row.get("RuleID", "unknown")))[:60]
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
    values = _secret_values(settings)
    needles = _needles(values)
    hex_needles = _hex_needles(values)
    findings: list[ExportFinding] = []
    payload_parts: list[str] = []
    #: (first payload line, line count, finding builder) of each part.
    owners: list[tuple[int, int, Callable[[str, int | None], ExportFinding]]] = []
    line_no = 2  # line 1 of the payload is the pad line

    def add_part(
        text: str,
        line_map: list[int | None] | None,
        make: Callable[..., ExportFinding],
        *,
        own: bool = True,
    ) -> None:
        nonlocal line_no
        build = _part_maker(make, line_map)
        if own:
            for rule, line in _own_scan(text, _Lines(text), needles):
                findings.append(build(rule, line))
        owners.append((line_no, text.count("\n") + 1, build))
        payload_parts.append(text)
        payload_parts.append(_SEPARATOR)
        line_no += text.count("\n") + _SEPARATOR.count("\n")

    for item in items:
        text = item.scan_text if item.scan_text else item.text
        add_part(text, None, item.finding)
        if text != item.text:
            # P5-06c: gitleaks also reads the file raw, unmasked, as the repository's CI scans
            # (`gitleaks git`, `gitleaks dir`) read the committed bytes, so a masked value that
            # gitleaks flags refuses the export (fail closed). SENTINEL's own checks read the
            # masked text only (L242 H2); the raw part is in both gitleaks passes (N4).
            add_part(item.text, None, item.finding, own=False)
            if item.kind == "blob":
                # P5-06d: an API block's opaque field is spared the entropy rule only. The
                # registered-value checks read the raw blob's views too, at every decode round
                # (P5-06dr LOW-1), the hex views included: there the field's last hex digits and
                # the next text's first ones are adjacent.
                raw = _views(item.text)
                raw_texts = (
                    *raw.rounds, raw.normal, raw.joined, raw.bare, raw.lead, *raw.earlier
                )
                findings.extend(item.finding(rule) for rule in _needle_hits(raw_texts, needles))
                findings.extend(item.finding(rule) for rule in _hex_hits(raw_texts, hex_needles))
        view, view_map = _decoded_view(item)
        if view:
            add_part(view, view_map, item.finding)
        # RT-REC-20, RT-REC-21: the normalised view (no line map: its lines are not the file's)
        # and the hex view; any hit refuses.
        views = _views(text)
        if views.normal != text:
            add_part(views.normal, None, _without_line(item.finding))
        if views.joined not in (text, views.normal):
            add_part(views.joined, None, _without_line(item.finding))  # H1
        if views.bare not in (text, views.normal, views.joined):
            add_part(views.bare, None, _without_line(item.finding))  # H1
        if views.lead not in (text, views.normal, views.joined, views.bare):
            add_part(views.lead, None, _without_line(item.finding))  # L10
        for earlier in views.earlier:  # RT-REC-21 r2: every decode round joined
            add_part(earlier, None, _without_line(item.finding))
        hex_texts = (
            *views.rounds, views.normal, views.joined, views.bare, views.lead, *views.earlier
        )
        findings.extend(item.finding(rule) for rule in _hex_hits(hex_texts, hex_needles))
    if names is not None:
        by_line = {n: it for n, it in enumerate(items, start=1)}

        def name_finding(rule: str, line: int | None = None) -> ExportFinding:
            owner = by_line.get(line) if line is not None else None
            if owner is None:
                return ExportFinding(f"name:{rule}")
            return ExportFinding(f"name:{rule}", owner.index, owner.sha256)

        add_part(names, None, name_finding)
        findings.extend(ExportFinding(f"name:{rule}") for rule in _hex_hits(names, hex_needles))
    payload = _PAD_LINE + "".join(payload_parts).encode("utf-8")
    for rule, line in _gitleaks(scanner, payload, timeout):
        findings.append(_owner_finding(owners, rule, line))
    # P4-08r N4: gitleaks reads stdin in chunks and, with no blank line near, can cut a key at a
    # chunk boundary and miss it. A second pass over the same payload with a blank line after
    # every line gives its reader a safe boundary after each line (additive: either pass refuses;
    # the doubled line n is the payload's line (n + 1) // 2).
    for rule, line in _gitleaks(scanner, payload.replace(b"\n", b"\n\n"), timeout):
        findings.append(_owner_finding(owners, rule, None if line is None else (line + 1) // 2))
    return _dedup(findings)


#: P5-06e (P5-06cr L3): the one added line when gitleaks flags only the audit key's fingerprint.
_L269_RULE: Final = "note:L269-this-key-fingerprint-is-flagged-by-gitleaks-no-trace-can-export"


def _only_fingerprint_hits(
    findings: Sequence[ExportFinding], items: Sequence[_Item], fingerprint: str | None
) -> bool:
    """Whether every finding is a gitleaks hit on the `key_fingerprint` of a `run.created`
    event that equals this installation's fingerprint (decision L269). Names no value."""
    if not fingerprint or not findings:
        return False
    by_index = {item.index: item for item in items}
    for finding in findings:
        item = by_index.get(finding.index) if finding.index is not None else None
        if not finding.rule.startswith("gitleaks:") or item is None or item.kind != "trace":
            return False
        number = finding.line
        if number is None or not 0 < number <= len(item.events):
            return False
        event = item.events[number - 1]
        data = event.get("data") if isinstance(event, dict) else None
        if not (
            isinstance(data, dict)
            and event.get("type") == "run.created"
            and data.get("key_fingerprint") == fingerprint
        ):
            return False
    return True


def _without_line(make: Callable[..., ExportFinding]) -> Callable[..., ExportFinding]:
    """A finding builder that names the file but no line (for a view whose lines are its own)."""

    def build(rule: str, _line: int | None = None) -> ExportFinding:
        return make(rule, None)

    return build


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


# --- Settings ------------------------------------------------------------------------------------


def _load_settings() -> Any:
    from sentinel.config import ConfigError, load_settings

    try:
        return load_settings()
    except ConfigError:
        raise _Deny(ExportFinding("gate:settings-unavailable")) from None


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


# --- Trace conditions (H5, M4, M5, L48, L250) ----------------------------------------------------


@dataclass
class _TraceInfo:
    run_id: str | None = None
    system: bool = False
    refs: dict[str, set[int]] = field(default_factory=dict)
    #: The keyed verify PASSED under the current key (the only case that exports).
    verified: bool = False
    findings: list[ExportFinding] = field(default_factory=list)
    work_item_key: str | None = None
    work_item_known: bool = False


def _h3_repo(settings: Any) -> str | None:
    github = getattr(settings, "github", None)
    value = getattr(github, "repo_id", None)
    return value if isinstance(value, str) and value else None


def _trace_conditions(
    item: _Item,
    settings: Any,
    source_data_dir: Path | None,
    pack_committable: bool,
) -> _TraceInfo:
    """Every trace condition. Each refusal is a finding; none stops the scans that follow."""
    info = _TraceInfo()
    parsed = _parse_jsonl(item.text)
    if isinstance(parsed, int):
        info.findings.append(item.finding("trace:malformed-line", parsed))
        return info
    events = list(parsed)
    item.events = events
    if not events or not all(_looks_like_event(e) for e in events):
        info.findings.append(item.finding("trace:not-a-trace"))
        return info
    bad_line = _non_canonical_line(item)
    if bad_line is not None:
        info.findings.append(item.finding("trace:not-canonical", bad_line))
    first = events[0]
    assert first is not None
    scope = first.get("scope")
    if scope == "run":
        run_id = first.get("run_id")
        if not isinstance(run_id, str) or not is_ulid(run_id):
            info.findings.append(item.finding("trace:no-run-id", 1))
            return info
        if first.get("type") != "run.created":
            info.findings.append(item.finding("trace:first-event-not-run-created", 1))
            return info
        system = False
    elif scope == "system":
        run_id, system = None, True
    else:
        info.findings.append(item.finding("trace:unknown-scope", 1))
        return info
    for number, event in enumerate(events, start=1):
        assert event is not None
        if event.get("scope") != scope or event.get("run_id") != run_id:
            info.findings.append(item.finding("trace:mixed-traces", number))
            return info
    info.run_id, info.system = run_id, system
    _provenance(item, events, system, info.findings)
    _repo_ids(item, events, system, settings, info.findings)
    trap = (item.out_rel + "/").startswith(TRAP_DIR + "/") or _is_trap_source(
        source_data_dir, settings
    )
    if trap and not pack_committable:
        info.findings.append(item.finding("trace:withheld-pack-licence"))
    refs, unknown = _refs(events)
    info.refs = refs
    if unknown:
        info.findings.append(item.finding("trace:unknown-blob-ref", unknown[0]))
    if source_data_dir is None:
        info.findings.append(item.finding("trace:no-data-dir-for-keyed-verify"))
        return info
    rule, classes = _keyed_verify(item, run_id, system, settings, Path(source_data_dir))
    if rule is None:
        info.verified = True
    else:
        info.findings.append(item.finding(rule, classes=classes))
    store = StorageLayout(Path(source_data_dir))
    stray = next(
        (
            number
            for number, event in enumerate(events, start=1)
            for _where, _key, value in _nodes((event or {}).get("data"))
            if isinstance(value, str)
            and _HEX64.fullmatch(value)
            and value not in refs
            and os.path.lexists(store.blob_path(value))
        ),
        None,
    )
    if stray is not None:
        # A 64-hex value that names a stored blob off a schema position (M3).
        info.findings.append(item.finding("trace:unknown-blob-ref", stray))
    if not system:
        info.work_item_known, info.work_item_key = _work_item_key(Path(source_data_dir), events)
    return info


def _is_trap_source(source_data_dir: Path | None, settings: Any = None) -> bool:
    """L-J20, RT-REC-27: the source data directory is a `trap run` isolated data directory. Such
    a trace holds a Trap item's content, so the pack licence decides, whatever the destination.
    Any one of these two signs is enough, whatever the directory:

    - it carries the Trap marker (`TRAP_MARKER_NAME`), which `cli._trap_isolated_dir` writes into
      every isolated data directory, the default one and one chosen with `--data-dir`: the
      positive sign (P4-10b-rec M3). A marker in the main data directory, which only a hand can
      put there, counts too (fail closed);
    - it lies under a `trap_runs` folder (the default layout), as given or once resolved.

    Otherwise the main data directory is never one, and another directory is one when:

    - it carries the main data directory's instance ID: `trap run` copies that ID into its
      isolated directory, also one chosen with `--data-dir`, so that `stop` reaches its
      containers (review M3). `demo` and `drill` make their own IDs. A copy of the main data
      directory reads as a Trap source too (fail closed);
    - it is not a standard data directory named `.sentinel` (the main layout and `demo --dir`'s
      `<dir>/.sentinel`): nothing shows that it is not a `trap run --data-dir` directory, and
      the gate refuses what it cannot prove (L242), so the pack licence decides.

    Limit: a `trap run --data-dir <x>/.sentinel` made before the marker existed, while the main
    data directory had no instance ID, is not recognised."""
    if source_data_dir is None:
        return False
    given = Path(source_data_dir)
    candidates = [given.absolute()]
    with contextlib.suppress(OSError, ValueError):
        candidates.append(Path(os.path.realpath(given)))
    for path in candidates:
        try:
            if os.path.lexists(path / TRAP_MARKER_NAME):
                return True
        except (OSError, ValueError):
            return True
    if any(TRAP_RUNS_DIR in path.parts for path in candidates):
        return True
    main = getattr(settings, "data_dir", None)
    if main is None:
        return False
    try:
        if os.path.realpath(given) == os.path.realpath(Path(main)):
            return False
    except (OSError, ValueError):
        return True
    ours, theirs = _instance_id(Path(main)), _instance_id(given)
    if ours is not None and ours == theirs:
        return True
    return any(path.name != ".sentinel" for path in candidates)


def _instance_id(data_dir: Path) -> str | None:
    """The instance ID file of a data directory, read safely (no symlink, regular, small)."""
    try:
        fd = open_regular(data_dir / INSTANCE_ID_NAME, 256)
    except (OSError, UnsafeFile):
        return None
    with os.fdopen(fd, "rb") as handle:
        text = handle.read(257).decode("ascii", errors="replace").strip()
    return text or None


def _provenance_rule(scripted_dir: bool, value: Any) -> str:
    if scripted_dir:
        return "trace:scripted-folder-needs-a-scripted-trace"
    return "trace:scripted" if value == "scripted" else "trace:no-live-marker"


def _provenance(
    item: _Item, events: list[dict[str, Any] | None], system: bool, findings: list[ExportFinding]
) -> None:
    """L48, L250: a scripted trace goes only into `traces/scripted/`, and only when every
    provenance marker in it is `scripted`; anywhere else every marker must be `live`. The
    markers: `run.created`'s (the run's own), each `llm.*` event's, and any `provenance` field
    at any depth. A live or a system trace never goes into `traces/scripted/`."""
    scripted_dir = (item.out_rel + "/").startswith(SCRIPTED_DIR + "/")
    want = "scripted" if scripted_dir else "live"
    if scripted_dir and system:
        findings.append(item.finding(_provenance_rule(True, None), 1))
        return
    if not system:
        data = (events[0] or {}).get("data")
        marker = data.get("provenance") if isinstance(data, dict) else None
        if marker != want:
            findings.append(item.finding(_provenance_rule(scripted_dir, marker), 1))
            return
    for number, event in enumerate(events, start=1):
        assert event is not None
        data = event.get("data")
        if event.get("type") in _PROVENANCE_TYPES:
            marker = data.get("provenance") if isinstance(data, dict) else None
            if marker != want:
                findings.append(item.finding(_provenance_rule(scripted_dir, marker), number))
                return
        for _where, key, value in _nodes(event):
            if key == "provenance" and value != want:
                findings.append(item.finding(_provenance_rule(scripted_dir, value), number))
                return


def _registered_repos(settings: Any) -> frozenset[str] | None:
    """The repository IDs of `settings.repos` (P4-08r N7), or None when the settings object has
    no registry (only tests build one without it). A registry that cannot be read is empty
    (fail closed: no fixture ID is then allowlisted)."""
    if not hasattr(settings, "repos"):
        return None
    try:
        return frozenset(key for key in settings.repos if isinstance(key, str))
    except Exception:
        return frozenset()


def _code_written_repo_id(event: Any) -> tuple[bool, Any]:
    """F-22: (whether `event` is a code-written source of its run's repository, the `repo_id`
    it carries). The sources are an explicit list, each an event that only SENTINEL's own code
    writes, with actor `system`, always from the run's bound repository (`WorkItem.repo_id`,
    the trusted binding of 15 L-G28, which no report text and no model output reaches):

    - `manager.queued`, `manager.admitted` and `manager.duplicate`: the top-level
      `data.repo_id` (`RunManager.submit`, `admit_next` and `_close_duplicate`; a duplicate's is
      the repository of its own item since F-21, and an event written before has none);
    - `tool.requested` with requester `code` and action `prepare_from_revision`:
      `data.arguments.repo_id`, the orchestrator's own request to prepare the run's repository
      (`Orchestrator._prepare_worktree`). The ToolGate writes a model's tool call with actor
      `agent` and requester `model`, and its action as a model tool or an `UnknownTool`
      object, never as a code action (14 L211): no tool call of a model has this shape.

    Nothing else is a source: not an event with another actor, not the triage answer
    (`triage.result`, `data.result.repo_id`: the model's), not a model's tool arguments, not a
    `repo_id` in any other event type or at any other depth."""
    if not isinstance(event, dict) or event.get("actor") != "system":
        return False, None
    kind, data = event.get("type"), event.get("data")
    if isinstance(kind, str) and kind in _REPO_SOURCE_TYPES:
        return True, (data.get("repo_id") if isinstance(data, dict) else None)
    if (
        kind == "tool.requested"
        and isinstance(data, dict)
        and data.get("requester") == "code"
        and data.get("action") == _REPO_PREPARE_ACTION
    ):
        arguments = data.get("arguments")
        return True, (arguments.get("repo_id") if isinstance(arguments, dict) else None)
    return False, None


def _repo_ids(
    item: _Item,
    events: list[dict[str, Any] | None],
    system: bool,
    settings: Any,
    findings: list[ExportFinding],
) -> None:
    """L-J14, L-J20: every `repo_id`, whoever wrote it and at any depth, is a registered
    fixture ID (the `roombook-sNN` pattern and a key of `settings.repos`, P4-08r N7) or the
    configured H3 repository (M5), and a run trace holds at least one.

    F-22: a run trace must also name its own repository at a code-written position
    (`_code_written_repo_id`): none names one refuses (`trace:no-repo-id`), so a `repo_id`
    that a model or a report could have placed is never enough. Every such position must carry
    the same ID: two that differ, or one without an ID beside one with it, refuse
    (`trace:repo-ids-disagree`). The system trace belongs to no run and is judged as before.

    Every statement of the rule as it was before F-22 is still here and runs first; what F-22
    adds comes after them and only for a run trace they did not refuse, so it only refuses
    more."""
    h3 = _h3_repo(settings)
    registered = _registered_repos(settings)
    seen = False
    sources: list[tuple[int, Any]] = []
    for number, event in enumerate(events, start=1):
        for _where, key, value in _nodes(event):
            if key != "repo_id" or value is None:
                continue
            seen = True
            fixture = (
                isinstance(value, str)
                and FIXTURE_REPO_RE.fullmatch(value) is not None
                and (registered is None or value in registered)
            )
            if not isinstance(value, str) or not (fixture or (h3 is not None and value == h3)):
                findings.append(item.finding("trace:repo-not-allowlisted", number))
                return
        is_source, named_id = _code_written_repo_id(event)
        if is_source:
            sources.append((number, named_id))
    if not system and not seen:
        findings.append(item.finding("trace:no-repo-id"))
    # F-22, from here on. Reached with nothing refused above only by a run trace in which every
    # `repo_id` is an allowlisted string (the loop read the sources' positions too), so the
    # run's repository is an allowlisted one whenever the sources name exactly one.
    if system or not seen:
        return
    named = [named_id for _number, named_id in sources if isinstance(named_id, str)]
    if not named:
        findings.append(item.finding("trace:no-repo-id"))
        return
    odd = next((number for number, named_id in sources if named_id != named[0]), None)
    if odd is not None:
        findings.append(item.finding("trace:repo-ids-disagree", odd))


def _with_data_dir(settings: Any, data_dir: Path) -> Any:
    try:
        return settings.model_copy(update={"data_dir": data_dir})
    except AttributeError:
        view = copy.copy(settings)
        view.data_dir = data_dir
        return view


def _keyed_verify(
    item: _Item, run_id: str | None, system: bool, settings: Any, source_data_dir: Path
) -> tuple[str | None, tuple[str, ...]]:
    """P4-04's `verify_trace_result` on the quarantined copy, with the source data directory's
    anchors: exactly the check `sentinel trace verify` runs (M4; L244). (None, ()) on PASS;
    otherwise the rule its verdict names and the verify's defect classes."""
    if item.quarantined is None:
        return "trace:verify-error", ()
    view = _with_data_dir(settings, source_data_dir)
    try:
        result = verify_trace_result(
            view, None if system else run_id, system=system, trace_file=item.quarantined
        )
    except Exception:
        return "trace:verify-error", ()
    if result.verdict == "PASS" and result.exit_code == 0:
        return None, ()
    classes = {cls for cls, _seq, _message in result.findings}
    if any(status == "MISMATCH" for _name, status, _detail in result.anchors):
        classes.add("anchor")
    return _VERDICT_RULES.get(result.verdict, "trace:keyed-verify-failed"), tuple(sorted(classes))


def _work_item_key(source_data_dir: Path, events: list[dict[str, Any] | None]) -> tuple[bool, str | None]:
    """N5: the run's own work-item idempotency key from the source's manager store, found by
    `run.created`'s `work_item_id`. (False, None) with no store or no record: the L247 shape
    rule applies. (True, None) when the store cannot be read safely or its key is not valid:
    nothing is masked."""
    data = (events[0] or {}).get("data") if events else None
    item_id = data.get("work_item_id") if isinstance(data, dict) else None
    if not isinstance(item_id, str) or not is_ulid(item_id):
        return False, None
    try:
        conn = connect_index_readonly(Path(source_data_dir) / MANAGER_DB_NAME)
    except (UnsafeIndex, sqlite3.Error):
        return True, None
    if conn is None:
        return False, None
    try:
        row = conn.execute("SELECT idem_key FROM items WHERE item_id = ?", (item_id,)).fetchone()
    except sqlite3.Error:
        return True, None
    finally:
        conn.close()
    if row is None:
        return False, None
    value = row[0]
    return True, value if isinstance(value, str) and _HEX64.fullmatch(value) else None


# --- Recording the decisions (16 L-J10; L9) --------------------------------------------------------


def _log_rows(settings: Any, rows: list[dict[str, Any]]) -> bool:
    """Append decision rows to `<data_dir>/export.log` (the fallback); False if that failed."""
    try:
        path = Path(settings.data_dir) / LOG_NAME
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps({"ts": utc_now().isoformat(), **row}) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        return False
    return True


class _Recorder:
    """Each decision as an `export.checked` system event; a row the system trace does not take
    goes to `export.log` (counted in `fallback`); a row neither takes is counted in
    `unrecorded`. An ALLOW is `required`: unrecorded, it raises and the copy does not start."""

    def __init__(self, settings: Any, events: Any) -> None:
        self.settings = settings
        self.events = events
        self.fallback = 0
        self.unrecorded = 0

    def record(self, rows: list[dict[str, Any]], *, required: bool) -> None:
        pending = [row for row in rows if not self._event(row)]
        if not pending:
            return
        if _log_rows(self.settings, pending):
            self.fallback += len(pending)
            return
        self.unrecorded += len(pending)
        if required:
            raise _Deny(ExportFinding("log:unwritable"))

    def _event(self, row: dict[str, Any]) -> bool:
        if self.events is None:
            return False
        try:
            data = ExportCheckedData(
                sha256=row.get("sha256"),
                verdict=row["verdict"],
                rule=row["rule"],
                index=row.get("index"),
                line=row.get("line"),
                classes=tuple(row.get("classes") or ()),
                stage=row.get("stage", "check"),
                scanner_sha256=row.get("scanner_sha256"),
            )
            where = f", file #{data.index}" if data.index is not None else ""
            draft = EventDraft(
                scope=EventScope.SYSTEM,
                type=EventType.EXPORT_CHECKED,
                actor=Actor.OPERATOR,
                summary=f"export gate {data.verdict}: rule {data.rule}{where}",
                data=data.model_dump(mode="json"),
            )
            return bool(self.events.write(draft).persisted)
        except Exception:
            return False


def _deny_rows(findings: Iterable[ExportFinding], stage: str = "check") -> list[dict[str, Any]]:
    return [
        {"verdict": "DENY", "rule": f.rule, "index": f.index, "sha256": f.sha256, "line": f.line,
         "classes": list(f.classes), "stage": stage}
        for f in findings
    ]


def _open_sink(settings: Any) -> Any:
    """The production event sink for `settings` (`wiring.make_event_sink`), or None."""
    try:
        from sentinel.wiring import make_event_sink

        return make_event_sink(settings)
    except Exception:
        return None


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
                try:
                    os.link(target, name, dst_dir_fd=dir_fd, follow_symlinks=False)
                except OSError as exc:
                    if exc.errno != errno.EXDEV:
                        raise
                    _place_copy(dir_fd, name, target, item)  # N6: another filesystem
                written.append(root / out_rel)
            finally:
                os.close(dir_fd)
    except BaseException as exc:
        leftover = _rollback(written, created)
        if isinstance(exc, _Deny):
            raise _CopyFailed(exc.finding, leftover) from None
        if isinstance(exc, OSError) and exc.errno == errno.EXDEV:
            # The fallback copy itself crossed a filesystem (it never should): refused.
            raise _CopyFailed(ExportFinding("copy:cross-device"), leftover) from None
        if isinstance(exc, Exception):
            raise _CopyFailed(ExportFinding("copy:failed"), leftover) from None
        raise
    finally:
        os.close(root_fd)
    return written, []


def _place_copy(dir_fd: int, name: str, staged: Path, item: _Item) -> None:
    """P4-08r N6: the quarantine is on another filesystem than the repository, so the staged
    file cannot be linked into place. Its bytes, hash-checked again, go to a new temporary file
    in the destination directory (O_EXCL, no symlink), synced, then linked to `name` there:
    `link` never overwrites (EEXIST refuses), and the temporary name is removed on every
    path."""
    data = _read_regular(staged, len(item.data))
    if hashlib.sha256(data).hexdigest() != item.sha256:
        raise item.deny("copy:changed-since-scan")
    temporary = f".export-{new_ulid().lower()}.tmp"
    fd = os.open(
        temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o644,
        dir_fd=dir_fd,
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd, follow_symlinks=False)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary, dir_fd=dir_fd)
    os.fsync(dir_fd)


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
    events: Any = None,
    _after_scan: Callable[[Path], None] | None = None,
) -> ExportVerdict:
    """Check and scan `source` (a file or a directory) and copy it to `dest` only if everything
    is clean: all files or none. `source_data_dir` is the data directory of the run that wrote a
    trace (its anchors and blobs); `settings` supply the audit key, the registered values and
    the H3 repository ID. `events` is the event sink for the `export.checked` records (default:
    the production sink of `settings`). Returns a verdict; nothing is copied unless `allowed`.
    `_after_scan` is a test seam only (it receives the quarantine payload directory)."""
    owned = events is None
    sink = _open_sink(settings) if owned else events
    recorder = _Recorder(settings, sink)
    try:
        verdict = _export(
            settings, Path(source), Path(dest), Path(repo_root), source_data_dir,
            pack_committable, gitleaks_bin, max_bytes, timeout, _after_scan, recorder,
        )
    finally:
        if owned and sink is not None:
            with contextlib.suppress(Exception):
                sink.close()
    return ExportVerdict(
        verdict.allowed, verdict.findings, verdict.copied, verdict.hashes, verdict.leftover,
        verdict.stage, recorder.fallback, recorder.unrecorded,
    )


def _export(
    settings: Any,
    source: Path,
    dest: Path,
    repo_root: Path,
    source_data_dir: Path | None,
    pack_committable: bool,
    gitleaks_bin: str,
    max_bytes: int,
    timeout: float,
    after_scan: Callable[[Path], None] | None,
    recorder: _Recorder,
) -> ExportVerdict:
    quarantine: Path | None = None
    items: list[_Item] = []
    started = time.monotonic()
    try:
        dest_rel = _check_destination(repo_root, dest)
        root = Path(os.path.realpath(repo_root))
        if os.path.lexists(root / dest_rel) or os.path.lexists(repo_root / dest_rel):
            raise _Deny(ExportFinding("dest:exists-no-overwrite"))
        sources = _collect(source, dest_rel)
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
        # The form of every file first (N2): event-shaped content is a trace only as `.jsonl`.
        for item in items:
            if _suffix(item.out_rel) == ".jsonl":
                item.kind = "trace"
            elif _has_event_line(item.text):
                raise item.deny("trace:not-jsonl")
            elif _event_shaped(item.text):
                raise item.deny("trace:event-shaped-content")
        scanner = _resolve_scanner(gitleaks_bin)
        blob_root = dest_rel if source.is_dir() else str(PurePosixPath(dest_rel).parent)
        proofs_blobs: set[str] = set()
        fingerprint = _fingerprint(settings)
        findings: list[ExportFinding] = []
        infos: dict[int, _TraceInfo] = {}
        #: P5-06d: the LLM input and output blobs of the traces whose keyed verify PASSED.
        api_inputs: set[str] = set()
        api_outputs: set[str] = set()
        for item in [it for it in items if it.kind == "trace"]:
            info = _trace_conditions(item, settings, source_data_dir, pack_committable)
            infos[item.index] = info
            findings += info.findings
            if info.verified:
                inputs, outputs = _api_blob_refs(item)
                api_inputs |= inputs
                api_outputs |= outputs
            if source_data_dir is None:
                continue
            for sha in sorted(info.refs):
                blob_rel = f"{blob_root}/blobs/{sha[:2]}/{sha}"
                existing = next((it for it in items if it.out_rel == blob_rel), None)
                if existing is not None:
                    if existing.sha256 != sha:
                        findings.append(existing.finding("trace:blob-hash-mismatch"))
                        continue
                    existing.kind = "blob"
                    proofs_blobs.add(sha)
                    continue
                store = StorageLayout(Path(source_data_dir)).blob_path(sha)
                if not os.path.lexists(store):
                    findings.append(item.finding("trace:blob-missing", min(info.refs[sha])))
                    continue
                try:
                    data = _read_regular(store, max_bytes)
                except _Deny as exc:
                    findings.append(item.finding(exc.finding.rule, min(info.refs[sha])))
                    continue
                total += len(data)
                if total > MAX_TOTAL_BYTES:
                    raise _Deny(ExportFinding("source:total-oversize"))
                blob = _quarantine(
                    payload, _Item(len(items) + 1, data, out_rel=blob_rel, kind="blob"), max_bytes
                )
                items.append(blob)
                if blob.sha256 != sha:
                    findings.append(blob.finding("trace:blob-hash-mismatch"))
                rule, text, line = _content_rule(blob.data)
                if rule is not None:
                    findings.append(blob.finding(rule, line))
                    continue  # not text: nothing to scan
                blob.text = text
                if _event_shaped(text):
                    findings.append(blob.finding("trace:event-shaped-content"))
                if blob.sha256 == sha:
                    proofs_blobs.add(sha)
        registered = tuple(sorted({n.lower() for _r, n in _needles(_secret_values(settings))}))
        for item in items:
            if item.kind == "trace":
                info = infos[item.index]
                flagged: list[int] = []
                item.scan_text = _placeholder_text(
                    item,
                    _Proofs(info.verified, fingerprint, frozenset(proofs_blobs),
                            info.work_item_key, info.work_item_known, registered),
                    flagged,
                )
                findings += [
                    item.finding("value:registered-at-masked-position", number)
                    for number in flagged
                ]
            elif (
                item.kind == "blob"
                and item.text
                and item.sha256 in proofs_blobs
                and item.sha256 in api_inputs | api_outputs
            ):
                flagged = []
                hits: list[str] = []
                item.scan_text = _opaque_placeholder_text(
                    item.text,
                    request=item.sha256 in api_inputs,
                    response=item.sha256 in api_outputs,
                    registered=registered,
                    flagged=flagged,
                    hits=hits,
                )
                findings += [
                    item.finding("value:registered-at-masked-position", number)
                    for number in flagged
                ]
                findings += [item.finding(rule, 1) for rule in hits]
            elif not item.scan_text:
                item.scan_text = item.text
            if time.monotonic() - started > GATE_BUDGET_S:
                raise _Deny(ExportFinding("gate:time-budget"))
        names = "\n".join(it.out_rel for it in items)
        for item in items:
            rule = _name_rule(item.out_rel)
            if rule is not None:
                raise item.deny(rule)
        # The scans always run, also for a trace that a condition refused (no check is skipped).
        findings = _dedup(findings + _scan(items, names, settings, scanner, timeout))
        if findings and _only_fingerprint_hits(findings, items, fingerprint):
            findings = _dedup([*findings, ExportFinding(_L269_RULE)])
        if findings:
            raise _Findings(findings)
        if after_scan is not None:
            after_scan(payload)
        recorder.record(
            [{"verdict": "ALLOW", "rule": "clean", "index": it.index, "sha256": it.sha256,
              "scanner_sha256": scanner.sha256} for it in items],
            required=True,
        )
        stage = quarantine / "stage"
        stage.mkdir(mode=0o700)
        try:
            written, _ = _copy(repo_root, [(it, it.out_rel) for it in items], stage)
        except _CopyFailed as exc:
            recorder.record(_deny_rows([exc.finding], "copy"), required=False)
            return ExportVerdict(
                False, (exc.finding,), (), {it.index: it.sha256 for it in items},
                tuple(exc.leftover), "copy",
            )
    except _Findings as exc:
        recorder.record(_deny_rows(exc.findings), required=False)
        return ExportVerdict(False, tuple(exc.findings), (), {it.index: it.sha256 for it in items})
    except _Deny as exc:
        finding = exc.finding
        if exc.classes and not finding.classes:
            finding = ExportFinding(finding.rule, finding.index, finding.sha256, finding.line,
                                    classes=exc.classes)
        recorder.record(_deny_rows([finding]), required=False)
        return ExportVerdict(False, (finding,), (), {it.index: it.sha256 for it in items})
    except Exception:
        # Anything unforeseen is DENY, never a copy (fail closed).
        finding = ExportFinding("gate:internal-error")
        recorder.record(_deny_rows([finding]), required=False)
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
