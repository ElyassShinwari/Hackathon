# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Crash recovery: INTERRUPTED, never resumed (02 §5; 16 L-I10, L-I25, L-I39, L-I47, L-I50).

`recover_interrupted(run_id, reaped, tools)` is the one function that ends a run whose process
died. P4-02a's reconciler calls it, at startup and under the runner lock, once for each admitted
run left non-terminal; the run manager's dead-owner sweep reaches it the same way, so P3-03's
minimum recovery is this path and not a second one. It:

- ends the run INTERRUPTED through the manager's terminal writer (state transition, outcome,
  report, trace closed). No audit byte is rewritten (04 §9): a torn tail stays, and the writer
  of `audit/` marks it (L-I24);
- settles every open reservation at its full value, so spend is never under-counted (L35, L36);
- lists every ledger entry, with each IN_DOUBT entry named for a human;
- states that the run is NOT resumed and what a human can do.

It never moves a run to a state other than INTERRUPTED, and `refuse_resume` makes sure that no
INTERRUPTED or CANCELLED run is started again (KS-I5; L-I25, L-I47).
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any

from sentinel.domain.evidence import LedgerEntry, LedgerStatus
from sentinel.domain.run import Outcome, Run

__all__ = [
    "InterruptedReport",
    "RecoveryTools",
    "ResumeRefused",
    "recover_interrupted",
    "refuse_resume",
    "tools_from_writer",
]

#: Outcomes that are final for good: no path starts or moves such a run (02 §5; L-I47).
NEVER_RESUMED: frozenset[Outcome] = frozenset({Outcome.INTERRUPTED, Outcome.CANCELLED})

NOT_RESUMED = "not resumed: a crashed run is never resumed automatically (02 §5)"
HUMAN_OPTIONS = (
    "what a human can do: read the trace and this report; check each IN_DOUBT ledger entry "
    "against the forge by hand; then decide whether to ingest the work item again as a new "
    "item (a human-only re-run command is on the P1 list, L-I25)"
)


class ResumeRefused(ValueError):  # noqa: N818 - the name states the refusal
    """A later `start_run` of an INTERRUPTED or CANCELLED run (never resumed)."""


def refuse_resume(run: Run | None) -> None:
    """Raise `ResumeRefused` when `run` ended INTERRUPTED or CANCELLED."""
    if run is not None and run.outcome in NEVER_RESUMED:
        raise ResumeRefused(
            f"run {run.id} ended {run.outcome.value}; it is never resumed (02 §5, L-I25)"
        )


@dataclass(frozen=True)
class InterruptedReport:
    """The recovery report of 02 §5, as data (the report file carries its text)."""

    run_id: str
    last_state: str
    last_seq: int | None
    attempts: dict[str, int]
    containers_reaped: tuple[str, ...]
    ledger: tuple[str, ...]
    in_doubt: tuple[str, ...]
    settled_reservations: tuple[tuple[str, Decimal], ...]
    worktree: str
    ended: bool
    #: Open reservations with no recorded owner (an older record): never settled automatically.
    unattributed: tuple[tuple[str, Decimal], ...] = ()

    @property
    def settled_total(self) -> Decimal:
        return sum((amount for _, amount in self.settled_reservations), Decimal("0"))

    def notes(self) -> tuple[str, ...]:
        in_doubt = ", ".join(self.in_doubt) if self.in_doubt else "none"
        reaped = ", ".join(self.containers_reaped) if self.containers_reaped else "none"
        seq = self.last_seq if self.last_seq is not None else "unknown"
        return (
            f"recovery report: the owning process died in state {self.last_state} "
            f"(last event seq {seq}); attempts used {self.attempts}",
            f"containers reaped: {reaped}",
            "ledger: " + ("; ".join(self.ledger) if self.ledger else "no entries"),
            f"IN_DOUBT entries for a human: {in_doubt}",
            f"open reservations settled at their full value: {len(self.settled_reservations)} "
            f"reservation(s), {self.settled_total} USD (counted as spend, never released)",
            *(f"unattributed open reservation {rid} ({amount} USD): settle by a human"
              for rid, amount in self.unattributed),
            f"worktree: {self.worktree}",
            NOT_RESUMED,
            HUMAN_OPTIONS,
        )


@dataclass(frozen=True)
class RecoveryTools:
    """The collaborators of the recovery, passed in so tests can stand in for each.

    `end(run_id, outcome, reason, detail, notes=...)` is `TerminalWriter.end`; `last_seq` reads
    the run trace's head. `settle` settles the open reservations once per call (idempotent) and
    returns them."""

    end: Callable[..., bool]
    read_run: Callable[[str], Run | None]
    entries_for_run: Callable[[str], Sequence[LedgerEntry]]
    settle: Callable[[str], Sequence[tuple[str, Decimal]]]
    last_seq: Callable[[str], int | None]
    keep_worktree_on_failure: bool = False
    #: Adds settled USD to the run's persisted usage (the run total), or None.
    add_usage: Callable[[str, Decimal], bool] | None = None
    unattributed: Callable[[], Sequence[tuple[str, Decimal]]] | None = None


def _ledger_lines(entries: Sequence[LedgerEntry]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    latest: dict[str, LedgerEntry] = {}
    for entry in entries:
        latest[entry.idempotency_key] = entry
    lines: list[str] = []
    doubt: list[str] = []
    for key, entry in latest.items():
        lines.append(f"{entry.action.value} {entry.status.value} ({key})")
        if entry.status is LedgerStatus.INTENT:
            doubt.append(f"{entry.action.value} {key}: INTENT without COMMITTED (IN_DOUBT)")
    return tuple(lines), tuple(doubt)


def recover_interrupted(
    run_id: str, reaped: Sequence[str], tools: RecoveryTools
) -> InterruptedReport:
    """End `run_id` INTERRUPTED and return its recovery report (L-I50). Safe to repeat: a run
    that already ended is left as it is, and `ended` is False only when a record could not be
    written, so the caller retries at its next sweep."""
    run = tools.read_run(run_id)
    entries: Sequence[LedgerEntry] = ()
    with contextlib.suppress(Exception):
        entries = tools.entries_for_run(run_id)
    lines, doubt = _ledger_lines(entries)
    settled: Sequence[tuple[str, Decimal]] = ()
    with contextlib.suppress(Exception):  # a record that cannot be written stays counted
        settled = tools.settle(run_id)
    unattributed: Sequence[tuple[str, Decimal]] = ()
    if tools.unattributed is not None:
        with contextlib.suppress(Exception):
            unattributed = tools.unattributed()
    total = sum((Decimal(a) for _, a in settled), Decimal("0"))
    if total and tools.add_usage is not None:
        with contextlib.suppress(Exception):
            tools.add_usage(run_id, total)
    seq: int | None = None
    with contextlib.suppress(Exception):
        seq = tools.last_seq(run_id)
    attempts: dict[str, int] = {}
    last_state = "unknown"
    if run is not None:
        last_state = run.state.value
        attempts = {k: int(v) for k, v in run.attempts.model_dump().items()}
    worktree = (
        "kept (keep_worktree_on_failure is set)" if tools.keep_worktree_on_failure
        else "left in place: a crashed run's worktree is not removed automatically"
    )
    report = InterruptedReport(
        run_id=run_id, last_state=last_state, last_seq=seq, attempts=attempts,
        containers_reaped=tuple(reaped), ledger=lines, in_doubt=doubt,
        settled_reservations=tuple((rid, Decimal(amount)) for rid, amount in settled),
        worktree=worktree, ended=False,
        unattributed=tuple((rid, Decimal(amount)) for rid, amount in unattributed))
    try:
        ok = bool(tools.end(
            run_id, Outcome.INTERRUPTED, None,
            "the process that was running this run is gone; it is not resumed",
            notes=report.notes()))
    except Exception:
        ok = False
    return replace(report, ended=ok)


def tools_from_writer(
    writer: Any, ledger: Any,
    settle: Callable[[str], Sequence[tuple[str, Decimal]]] | None = None,
    *, keep_worktree_on_failure: bool = False,
    unattributed: Callable[[], Sequence[tuple[str, Decimal]]] | None = None,
) -> RecoveryTools:
    """Build the tools from the manager's terminal writer. `ledger` may be None (no entries are
    listed then); `settle` may be None (nothing to settle)."""
    return RecoveryTools(
        end=writer.end,
        read_run=writer.read_run,
        entries_for_run=(ledger.entries_for_run if ledger is not None else (lambda _r: ())),
        settle=settle if settle is not None else (lambda _run_id: ()),
        add_usage=getattr(writer, "add_settled_usd", None),
        unattributed=unattributed,
        last_seq=getattr(writer, "last_seq", lambda _run_id: None),
        keep_worktree_on_failure=keep_worktree_on_failure,
    )
