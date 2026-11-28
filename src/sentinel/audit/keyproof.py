# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Does the host's own index prove that the configured key is this trace's key? (P4-04r HIGH-1)

A trace in which every keyed value was rewritten looks, by itself, like a trace written under
another key. The SQLite anchor rows on the host carry a keyed seal (`Chain.anchor_mac`). If the
anchor row of this trace, or, for a trace whose row was removed, any other row of the same
database, verifies under the configured key, then the key is the host's key and a trace whose
HMACs do not recompute was changed: it is an edit, never "another key".

A trace copied to a data directory without that database (the judge path) has no such proof, and
the other-key verdict stays. The caveat stays too: a trace in which every keyed value was changed
and whose anchor was removed together with the whole database looks the same.

Read-only; never creates or repairs the database. Imports no tool, sandbox, forge or model module.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Final

from sentinel.audit.chain import Chain
from sentinel.storage.layout import StorageLayout

__all__ = ["key_vouched_by_index"]

_MAX_ROWS: Final = 10_000


def key_vouched_by_index(data_dir: Path | str, chain: Chain, trace_id: str) -> bool:
    """True when a sealed anchor row in `data_dir`'s index verifies under `chain`'s key: this
    trace's own row, or (when it has no row) any other trace's row."""
    db_path = StorageLayout(Path(data_dir)).db_path
    if not db_path.exists():
        return False
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
    except sqlite3.Error:
        return False
    try:
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                "SELECT trace_id, seq, hash, final, rebuilt, mac FROM traces LIMIT ?",
                (_MAX_ROWS,),
            ).fetchall()
        except sqlite3.Error:
            return False  # a schema without the seal column: no proof
    finally:
        conn.close()
    for row in sorted(rows, key=lambda r: r["trace_id"] != trace_id):
        if chain.anchor_ok(
            str(row["trace_id"]),
            int(row["seq"]),
            row["hash"],
            bool(row["final"]),
            bool(row["rebuilt"]),
            row["mac"],
        ):
            return True
    return False
