# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Is the configured key this trace's key? Decision L244 (14 §2), in one place for `replay` and
`trace verify` (P4-04r HIGH-1 and R-HIGH-1; 14 L185; P3-11 F2; 16 L-J6).

Only this trace's OWN anchor row counts. Another trace's sealed row says nothing about this one,
so a judge who has run SENTINEL once still sees a shipped trace as not checked, never FAILED.

1. The row exists and its keyed seal verifies under the configured key: the trace is this key's.
   Its chain must verify, otherwise FAILED, and every anchor check runs.
2. The row exists but its seal does not verify under the configured key (L244 (2) as
   tightened after P4-04r re-check 3):
   - NOT CHECKED, "recorded under another key (fingerprint <fp>)", only for a whole-directory
     key rotation: the trace records another key's fingerprint, no keyed value of it verifies
     under this key, AND no anchor row of this index verifies under this key. A directory
     with rows of the current key and a row that does not verify is FAILED: a key-less rewrite
     plus one forged seal must not pass as a rotation;
   - the trace claims this key's fingerprint, or one of its keyed values (an event HMAC, the
     first `prev_hash`) verifies under this key: FAILED, a forged or edited row;
   - the trace records no fingerprint (the system trace) and nothing verifies: FAILED, "changed,
     or the key was rotated", because nothing tells the two apart;
   - the row carries no seal at all: FAILED. A rotated key leaves its rows sealed under the old
     key, so an unsealed row is a cleared one (or one from before keyed anchors, which the
     writer rebuilds at its next start).
3. No row for this trace:
   - the trace file lies inside this data directory's own traces folder (it was recorded here):
     FAILED, "a local trace without its anchor". A curated sample (`sample.py`: its label and
     its manifest, and no index database) records nothing, so its traces are not local there
     (P4-04r R3-MED-1);
   - otherwise NOT CHECKED, "no anchor for this trace in this data directory", whatever other
     sealed rows exist: the judge path. Two readings make it safer without touching the judge
     path (a genuine foreign trace has no keyed value that verifies under this key): a trace
     whose own keyed values verify under this key is checked as this key's, and one that claims
     this key's fingerprint while nothing verifies is FAILED.

The system trace's ID is the same on every host, so a row named `system` vouches only for this
data directory's own system trace file.

Limit: without the old key, a rotation of a whole directory and a key-less forgery of every
anchor seal in it look the same, so the forgery gets NOT CHECKED (never VERIFIED or PASS; verify
exits 8). Removing the index database and adding a sample's label and manifest also makes the
directory read as a sample until the writer's next start rebuilds the index.

NOT CHECKED is never described as tamper evidence (L-J6). Read-only: the database is opened only
after `lstat` shows a regular file (no FIFO, device, symlink or directory, here or in its `-wal`,
`-shm` or `-journal` file, so no open can block; P4-04r R-MED-2), and nothing is ever created or
repaired. Imports no tool, sandbox, forge or model module.
"""

from __future__ import annotations

import os
import re
import sqlite3
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from sentinel.audit.chain import SYSTEM_TRACE_ID, Chain
from sentinel.storage.layout import StorageLayout

__all__ = [
    "SAMPLE_MARKERS",
    "AnchorRow",
    "KeyStatus",
    "UnsafeIndex",
    "any_row_sealed",
    "connect_index_readonly",
    "is_curated_sample",
    "is_local_trace",
    "key_status",
    "read_anchor_row",
]

#: The files SQLite may open next to the database (WAL mode, or a rollback journal).
_SIDE_FILES: Final = ("-wal", "-shm", "-journal")
_FINGERPRINT_RE: Final = re.compile(r"[0-9a-f]{8,64}")

LOCAL_NO_ANCHOR: Final = "a local trace without its anchor"
#: The files `sample.py` writes into a curated sample (its LABEL_NAME and MANIFEST_NAME).
SAMPLE_MARKERS: Final = ("SAMPLE_LABEL.txt", "MANIFEST.sha256")
NO_ANCHOR_HERE: Final = "no anchor for this trace in this data directory"
#: Printed with every NOT CHECKED that rests on a whole-directory key rotation: the accepted
#: limit (a key-less forgery of every seal looks the same) is said, not hidden (L244 (2)).
ROTATION_WARNING: Final = (
    "this data directory holds no record under the current key: if you did not rotate the key, "
    "treat this trace as tampered"
)


class UnsafeIndex(Exception):
    """The index database (or a side file) is not a regular file; it is never opened."""


def _regular_or_absent(path: Path) -> bool:
    """True for a regular file that is not a symlink, False for no file; else UnsafeIndex."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise UnsafeIndex(f"{path.name} cannot be examined ({exc.strerror})") from None
    if not stat.S_ISREG(info.st_mode):
        raise UnsafeIndex(f"{path.name} is not a regular file")
    return True


def connect_index_readonly(db_path: Path) -> sqlite3.Connection | None:
    """A read-only connection to the index, or None when there is no database file.

    `lstat` first: a FIFO, device, symlink or directory, as the database or as one of the files
    SQLite opens next to it, raises UnsafeIndex and is never opened (no open can block)."""
    if not _regular_or_absent(db_path):
        return None
    present = {
        suffix: _regular_or_absent(db_path.with_name(db_path.name + suffix))
        for suffix in _SIDE_FILES
    }
    uri = Path(os.path.abspath(db_path)).as_uri() + "?mode=ro"
    if not (present["-wal"] and present["-shm"]):
        # No live WAL: everything is in the main file. A plain read-only open would CREATE the
        # -wal and -shm files here, and a replay or verify writes nothing (REPLAY-01).
        uri += "&immutable=1"
    return sqlite3.connect(uri, uri=True, timeout=2.0)


@dataclass(frozen=True)
class AnchorRow:
    seq: int
    hash: str | None
    final: bool
    rebuilt: bool
    mac: object


def read_anchor_row(data_dir: Path | str, trace_id: str) -> tuple[AnchorRow | None, str]:
    """(this trace's own anchor row, or None; why there is none). Read-only."""
    try:
        conn = connect_index_readonly(StorageLayout(Path(data_dir)).db_path)
    except UnsafeIndex as exc:
        return None, f"the index database is refused ({exc})"
    except sqlite3.Error:
        return None, "the index database could not be read"
    if conn is None:
        return None, "no index database in this data directory"
    try:
        conn.row_factory = sqlite3.Row
        found = conn.execute("SELECT * FROM traces WHERE trace_id = ?", (trace_id,)).fetchone()
    except sqlite3.Error:
        return None, "the index database could not be read"
    finally:
        conn.close()
    if found is None:
        return None, "no anchor row for this trace"
    mac = found["mac"] if "mac" in found.keys() else None  # noqa: SIM118 (a sqlite3.Row)
    try:
        row = AnchorRow(
            int(found["seq"]), found["hash"], bool(found["final"]), bool(found["rebuilt"]), mac
        )
    except (TypeError, ValueError):
        return None, "the anchor row for this trace is not readable"
    return row, ""


def is_curated_sample(data_dir: Path | str) -> bool:
    """A curated sample: the label and the manifest as regular files, and no index database
    (nor a side file of one). Nothing was recorded there (P4-04r R3-MED-1)."""
    base = Path(data_dir)
    try:
        for name in SAMPLE_MARKERS:
            if not stat.S_ISREG(os.lstat(base / name).st_mode):
                return False
        db = StorageLayout(base).db_path
        return not any(os.path.lexists(f"{db}{suffix}") for suffix in ("", *_SIDE_FILES))
    except OSError:
        return False


def any_row_sealed(data_dir: Path | str, chain: Chain) -> bool | None:
    """Whether any anchor row of this index verifies under `chain` (stops at the first one);
    None when the index cannot be read."""
    try:
        conn = connect_index_readonly(StorageLayout(Path(data_dir)).db_path)
    except (UnsafeIndex, sqlite3.Error):
        return None
    if conn is None:
        return False
    try:
        rows = conn.execute("SELECT trace_id, seq, hash, final, rebuilt, mac FROM traces")
        for trace_id, seq, head, final, rebuilt, mac in rows:
            if chain.anchor_ok(str(trace_id), int(seq), head, bool(final), bool(rebuilt), mac):
                return True
        return False
    except (sqlite3.Error, TypeError, ValueError):
        return None
    finally:
        conn.close()


def is_local_trace(path: Path | str, data_dir: Path | str) -> bool:
    """True when `path` lies inside this data directory's own traces folder, and the data
    directory is not a curated sample."""
    if is_curated_sample(data_dir):
        return False
    try:
        traces = Path(os.path.realpath(StorageLayout(Path(data_dir)).traces_dir))
        return Path(os.path.realpath(path)).is_relative_to(traces)
    except (OSError, ValueError):
        return False


@dataclass(frozen=True)
class KeyStatus:
    """How the trace is to be checked under the configured key (L244).

    `ours`: check the chain as this key's (every HMAC that does not recompute is an edit).
    `defect`: a key-level defect that makes the result FAILED whatever the chain says.
    `not_checked`: the reason the HMAC is not checkable here (never tamper evidence; L-J6).
    `row`: this trace's own anchor row (None if absent); `row_sealed`: its seal verifies."""

    ours: bool
    defect: str | None = None
    not_checked: str | None = None
    row: AnchorRow | None = None
    row_sealed: bool = False
    basis: str = ""
    #: A line every NOT CHECKED output must add (the whole-directory rotation case only).
    warning: str | None = None


def _fingerprint_text(claimed: object) -> str:
    if isinstance(claimed, str) and _FINGERPRINT_RE.fullmatch(claimed):
        return f"fingerprint {claimed}"
    return "a fingerprint that is not this key's"


def key_status(
    data_dir: Path | str,
    chain: Chain,
    trace_id: str,
    trace_path: Path | str,
    *,
    keyed_match: bool,
    claimed: object,
) -> KeyStatus:
    """Decide per L244 (module docstring). `keyed_match`: an event HMAC, or the first
    `prev_hash` as this trace's genesis, verifies under `chain`. `claimed`: the fingerprint that
    `run.created` records, or None."""
    local = is_local_trace(trace_path, data_dir)
    claims_current = isinstance(claimed, str) and claimed == chain.fingerprint()
    row: AnchorRow | None = None
    why = NO_ANCHOR_HERE
    if trace_id != SYSTEM_TRACE_ID or local:
        row, why = read_anchor_row(data_dir, trace_id)
    if row is not None:
        if chain.anchor_ok(trace_id, row.seq, row.hash, row.final, row.rebuilt, row.mac):
            return KeyStatus(
                True,
                row=row,
                row_sealed=True,
                basis="this trace's anchor row is sealed under this key",
            )
        seal = (
            "the anchor row of this trace carries no keyed seal"
            if row.mac is None
            else "the anchor row of this trace does not verify under this key"
        )
        if keyed_match or claims_current:
            basis = (
                "keyed values of this trace verify under this key"
                if keyed_match
                else "the trace claims this key's fingerprint"
            )
            return KeyStatus(
                True,
                defect=f"{seal}, yet {basis}: a forged or changed row",
                row=row,
                basis=basis,
            )
        if claimed is not None and row.mac is not None:
            # a rotated key leaves its rows sealed under the old key, never unsealed; and only a
            # whole-directory rotation leaves no row sealed under the current key (L244 (2))
            others = any_row_sealed(data_dir, chain)
            if others is False:
                return KeyStatus(
                    False,
                    not_checked=f"recorded under another key ({_fingerprint_text(claimed)})",
                    warning=ROTATION_WARNING,
                )
            why_not = (
                "while other anchor rows of this index verify under it"
                if others
                else "and the index cannot be read to show a whole-directory key rotation"
            )
            return KeyStatus(
                False,
                defect=f"{seal}, {why_not}: a forged or changed row, or a trace from an earlier "
                "key of this data directory (a directory with mixed keys cannot tell them apart)",
                row=row,
            )
        if claimed is not None:
            return KeyStatus(
                False,
                defect=f"{seal} (it was cleared, or written before keyed anchors), and no keyed "
                "value of the trace verifies under this key",
                row=row,
            )
        return KeyStatus(
            False,
            defect=f"{seal}, and the trace names no key fingerprint: it was changed, or the "
            "key was rotated",
            row=row,
        )
    if keyed_match:
        basis = "keyed values of this trace verify under this key"
        defect = f"{LOCAL_NO_ANCHOR} ({why})" if local else None
        return KeyStatus(True, defect=defect, basis=basis)
    if local:
        return KeyStatus(
            False,
            defect=f"{LOCAL_NO_ANCHOR} ({why}); no keyed value of it verifies under the "
            "configured key",
        )
    if claims_current:
        return KeyStatus(
            True,
            defect="the trace claims this key's fingerprint, yet no keyed value of it verifies "
            "under this key",
            basis="the trace claims this key's fingerprint",
        )
    return KeyStatus(False, not_checked=NO_ANCHOR_HERE)
