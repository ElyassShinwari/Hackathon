# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Helpers for the P4-07 REC-4 red-team tests of the POL-27 export gate.

Every artefact is made in a temporary directory: a throwaway repository root, a throwaway data
directory and a throwaway audit key. Fake secrets are assembled at runtime from a fixed seed and
fragments, so no credential-shaped string is ever written to a file (CLAUDE.md rule 2). The real
repository's `traces/`, `trap_pack/` and `tests/trap_pack/` are never touched."""

from __future__ import annotations

import json
import random
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from pydantic import SecretStr

from sentinel.audit.export_gate import ExportVerdict, export_artefact
from sentinel.config import TraceSettings
from sentinel.domain.common import Actor, new_ulid
from sentinel.domain.events import (
    EventDraft,
    EventScope,
    EventType,
    ManagerAdmittedData,
    ToolResultData,
)
from sentinel.domain.grammars import REPO_ID_RE, matches
from sentinel.domain.run import Outcome, RunState
from sentinel.storage.layout import StorageLayout
from sink_support import heartbeat, make_writer, new_key, run_created

_UP = "ABCDEFGHJKLMNPQRSTUVWXYZ"
_LOW = "abcdefghijkmnopqrstuvwxyz"
_DIG = "23456789"
_HEX = "0123456789abcdef"


class Fakes:
    """Runtime fakes from a fixed seed (deterministic; never written to a file)."""

    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)

    def value(self) -> str:
        """A registered-value-shaped fake: mixed case and digits, 31 characters."""
        return "V" + "".join(self.rng.choice(_UP + _LOW + _DIG) for _ in range(30))

    def provider(self) -> str:
        """A provider-token-shaped fake (the GitHub classic token shape), never registered."""
        return "gh" + "p_" + "".join(self.rng.choice(_UP + _LOW + _DIG) for _ in range(36))

    def hexs(self, n: int) -> str:
        return "".join(self.rng.choice(_HEX) for _ in range(n))


def settings_for(data: Path, key: str, values: list[str] | None = None) -> Any:
    return SimpleNamespace(
        data_dir=data,
        audit_key=SecretStr(key),
        dashboard_token=None,
        trace=TraceSettings(),
        redaction_values=tuple(SecretStr(v) for v in (values or [])),
        github=SimpleNamespace(repo_id=None),
    )


class World:
    """A throwaway repository root, data directory and key (the P4-08 test pattern)."""

    def __init__(self, base: Path, values: list[str] | None = None) -> None:
        self.base = base
        self.repo = base / "repo"
        for d in ("traces", "tests/trap_pack"):
            (self.repo / d).mkdir(parents=True)
        self.data = base / ".sentinel"
        self.key = new_key()
        self.settings = settings_for(self.data, self.key, values)
        self.src = base / "src"
        self.src.mkdir()

    def export(self, source: Path, dest: str, **kw: Any) -> ExportVerdict:
        kw.setdefault("source_data_dir", self.data)
        sink = make_writer(self.data, self.key)
        try:
            return export_artefact(
                self.settings, source, self.repo / dest, repo_root=self.repo, events=sink, **kw
            )
        finally:
            sink.close()

    def file(self, body: str | bytes, name: str = "note.md") -> Path:
        path = self.src / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(body, bytes):
            path.write_bytes(body)
        else:
            path.write_text(body, "utf-8")
        return path

    def trace(
        self,
        data: dict[str, Any] | None = None,
        *,
        scripted: bool = False,
        blobs: tuple[str, ...] = (),
        extra_for: Any = None,
        close: Outcome | None = None,
        repo_id: str = "roombook-s01",
    ) -> tuple[Path, str]:
        """A keyed trace written by the real EventWriter (its redactor double knows no value)."""
        writer = make_writer(self.data, self.key)
        try:
            run_id = new_ulid()
            created = run_created(run_id)
            if scripted:
                created.data["provenance"] = "scripted"
            assert writer.write(created).persisted
            payload = {"repo_id": repo_id, **(data or {})}
            assert writer.write(heartbeat(run_id, data=payload)).persisted
            for text in blobs:
                result = writer.put_blob(text.encode("utf-8"))
                assert result.sha256 is not None, result.error_class
                done = ToolResultData(
                    action="run_tests",
                    result_class="ok",
                    summary="done",
                    duration_ms=1,
                    output_blob=result.sha256,
                )
                assert writer.write(
                    EventDraft(
                        scope=EventScope.RUN,
                        run_id=run_id,
                        type=EventType.TOOL_FINISHED,
                        state=RunState.REPRODUCING,
                        actor=Actor.SYSTEM,
                        summary="tool finished",
                        data=done.model_dump(mode="json"),
                    )
                ).persisted
            for draft in extra_for(run_id) if extra_for else []:
                assert writer.write(draft.model_copy(update={"run_id": run_id})).persisted
            if matches(REPO_ID_RE, repo_id):
                # F-22: the run's repository at a code-written position too, as in a real run
                # (the heartbeat above is not one). Written last, so no earlier line moves; an
                # ID the event schema refuses stays in the heartbeat alone.
                admitted = ManagerAdmittedData(repo_id=repo_id, active_runs=1, concurrency_limit=1)
                assert writer.write(EventDraft(
                    scope=EventScope.RUN, run_id=run_id, type=EventType.MANAGER_ADMITTED,
                    state=RunState.QUEUED, actor=Actor.SYSTEM, summary="manager: admitted",
                    data=admitted.model_dump(mode="json"))).persisted
            if close is not None:
                assert writer.close_run(run_id, close).persisted
        finally:
            writer.close()
        return StorageLayout(self.data).run_trace_path(run_id), run_id


def rules(verdict: ExportVerdict) -> set[str]:
    return {f.rule for f in verdict.findings}


def nothing_new(world: World) -> bool:
    """No file below the throwaway repository's export roots."""
    return not any(p.is_file() for p in (world.repo / "traces").rglob("*")) and not any(
        p.is_file() for p in (world.repo / "tests/trap_pack").rglob("*")
    )


def checked(world: World) -> list[dict[str, Any]]:
    """The `export.checked` records in the throwaway data directory's system trace."""
    path = StorageLayout(world.data).system_trace_path
    if not path.is_file():
        return []
    events = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]
    return [e["data"] for e in events if e["type"] == "export.checked"]
