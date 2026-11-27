# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The on-disk layout under the data directory (14 L83; P2-03 brief item 4).

    <data_dir>/                       owner-only (0700), never inside a sandbox mount
        sentinel.db                   SQLite (WAL): state, index, projections; rebuildable
        traces/system.jsonl           the system trace (kill, rearm, budget stop, reconciler)
        traces/runs/<run_id>.jsonl    one trace per run
        traces/**/*.lock              advisory lock files, one per trace (empty)
        blobs/<aa>/<sha256>           redacted blobs by hash of the redacted bytes

The JSONL files are authoritative; the SQLite file can be deleted and rebuilt from them.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from sentinel.audit.chain import SYSTEM_TRACE_ID
from sentinel.domain.common import is_ulid

DB_NAME = "sentinel.db"
TRACES_DIR = "traces"
RUNS_DIR = "runs"
BLOBS_DIR = "blobs"
SYSTEM_TRACE_FILE = "system.jsonl"
TRACE_SUFFIX = ".jsonl"
LOCK_SUFFIX = ".lock"


@dataclass(frozen=True)
class StorageLayout:
    """All paths derive from the data directory."""

    data_dir: Path

    def __post_init__(self) -> None:
        object.__setattr__(self, "data_dir", Path(self.data_dir))

    @property
    def db_path(self) -> Path:
        return self.data_dir / DB_NAME

    @property
    def traces_dir(self) -> Path:
        return self.data_dir / TRACES_DIR

    @property
    def runs_dir(self) -> Path:
        return self.traces_dir / RUNS_DIR

    @property
    def blobs_dir(self) -> Path:
        return self.data_dir / BLOBS_DIR

    @property
    def system_trace_path(self) -> Path:
        return self.traces_dir / SYSTEM_TRACE_FILE

    def run_trace_path(self, run_id: str) -> Path:
        if not is_ulid(run_id):
            raise ValueError("a run trace is named by a run ULID")
        return self.runs_dir / f"{run_id}{TRACE_SUFFIX}"

    def trace_path(self, trace_id: str) -> Path:
        return (
            self.system_trace_path if trace_id == SYSTEM_TRACE_ID else self.run_trace_path(trace_id)
        )

    def blob_path(self, sha256: str) -> Path:
        return self.blobs_dir / sha256[:2] / sha256

    def ensure_dirs(self) -> None:
        """Create the directories owner-only (04 §6). Existing ones are tightened to 0700."""
        for directory in (
            self.data_dir,
            self.traces_dir,
            self.runs_dir,
            self.blobs_dir,
        ):
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(directory, 0o700)
