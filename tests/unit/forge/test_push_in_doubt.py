# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""D-03: an unknown push outcome is never recorded as FAILED (D12, KS-I4)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from forge_support import Harness, build_harness
from sentinel.domain.evidence import LedgerEntry, LedgerStatus
from sentinel.forge import ForgeFailed, ForgeInDoubt, LocalForge
from sentinel.hostgit import GitTimeout
from sentinel.killswitch.reconciler import open_intents_as_in_doubt


class _Stub:
    """Delegates to the real runner; `push` can land the ref first, then raise."""

    def __init__(self, real: Any, *, land: bool, error: Exception) -> None:
        self._real, self._land, self._error = real, land, error

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    def push(self, *args: Any, **kwargs: Any) -> None:
        if self._land:
            self._real.push(*args, **kwargs)
        raise self._error


class _Reader:
    """Open INTENTs from the recorded ledger events: the latest status per key is INTENT."""

    def __init__(self, h: Harness) -> None:
        self._h = h

    def open_intents(self) -> tuple[LedgerEntry, ...]:
        latest: dict[str, LedgerEntry] = {}
        for d in self._h.events.drafts:
            if d.type.value.startswith("ledger."):
                entry = LedgerEntry.model_validate(d.data["entry"])
                latest[entry.idempotency_key] = entry
        return tuple(e for e in latest.values() if e.status is LedgerStatus.INTENT)


def _staged(tmp_path: Path, *, land: bool) -> tuple[Harness, str]:
    h = build_harness(tmp_path)
    commit = h.do_commit().commit_id
    h.forge = LocalForge(
        git=h.runner,
        push_git=_Stub(h.runner, land=land, error=GitTimeout("timed out")),
        permits=h.permits,
        events=h.events,
        kill_flag=h.kill,
        forge_dir=h.forge_dir,
        records_dir=h.records_dir,
        source_for=lambda _r: h.source,
        default_branch_for=lambda _r: "main",
        mirrors_dir=h.tmp / "data" / "mirrors",
    )
    return h, commit


def test_a_push_that_lands_then_times_out_is_committed_after_the_ref_check(
    tmp_path: Path,
) -> None:
    h, commit = _staged(tmp_path, land=True)
    result = h.do_push(commit)
    assert result.commit_id == commit
    assert h.events.types()[-2:] == ["ledger.intent", "ledger.committed"]
    assert "ledger.failed" not in h.events.types()


def test_a_push_that_lands_and_whose_ref_cannot_be_read_stays_in_doubt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, commit = _staged(tmp_path, land=True)

    real = h.runner.resolve_commit

    def unreadable(repo: Path, rev: str) -> str:
        if Path(repo) == h.remote:
            raise GitTimeout("timed out")
        return real(repo, rev)

    monkeypatch.setattr(h.runner, "resolve_commit", unreadable)
    with pytest.raises(ForgeInDoubt):
        h.do_push(commit)
    assert "ledger.failed" not in h.events.types()
    assert "ledger.committed" not in h.events.types()
    (entry,) = open_intents_as_in_doubt(_Reader(h))
    assert entry.status is LedgerStatus.IN_DOUBT  # the kill path reports it
    assert entry.action.value == "push_branch"


def test_a_push_that_provably_did_not_land_is_failed(tmp_path: Path) -> None:
    h, commit = _staged(tmp_path, land=False)
    with pytest.raises(ForgeFailed):
        h.do_push(commit)
    assert h.events.types()[-2:] == ["ledger.intent", "ledger.failed"]
    assert open_intents_as_in_doubt(_Reader(h)) == ()
