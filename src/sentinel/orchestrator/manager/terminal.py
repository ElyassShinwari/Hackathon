# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Terminal records the manager writes itself (15 L-G7, L-G33; brief item 4 "Terminal records").

Three cases only: the ST-02 NO_ACTION record of a duplicate, the INTERRUPTED record of a run
whose process died, and ERROR for a run whose `start_run` raised. Never CANCELLED: the kill
thread is that record's only writer (13 §2 L29, L58).

Why not `Orchestrator.end_unstarted`: it maps every non-CANCELLED outcome to ST-13 and needs the
run in this process's `RunTable`, which a dead process's run never is. So this writer follows the
same order as `Orchestrator._write_terminal` (state.transition, run.outcome, report.written,
trace.closed, then the saved Run) through the same EventSink and index. It is idempotent: a run
whose saved record is already ENDED is left alone, so a recovery that itself crashed can be
repeated.

P3-INT (P3-14r M5(b)): with an `unstarted` delegate (`entry.end_unstarted_run`), a QUEUED run
that this process created and never started, the ST-02 duplicate, ends through
`Orchestrator.end_unstarted` with its own reason instead, so it gets the stop documents of every
other end (maintainer summary, the reply draft through the ToolGate with a permit). A run of a
dead process (INTERRUPTED, an orphan) keeps the records below: no run table holds its facts.

It is also the manager's one path into the EventSink for its decisions (L-G8; P3-LC, M9): the
typed `manager.*` run events, the system-scope `manager.*` events that belong to no run (13 §2
L68), and a POL-19 wait as a real `policy.decision` QUEUE on the code action ADMIT (L27, L62).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from sentinel.domain.actions import CodeAction
from sentinel.domain.common import Actor, Provenance, utc_now
from sentinel.domain.events import (
    EventDraft,
    EventScope,
    EventType,
    RunOutcomeData,
    StateTransitionData,
)
from sentinel.domain.policy import (
    Decision,
    GateStage,
    PolicyDecision,
    Requester,
    RuleOutcome,
    is_code_derived_deny,
    pol24_counts,
)
from sentinel.domain.run import Outcome, ReasonCode, Run, RunState
from sentinel.orchestrator.report import ReportFacts, render_report, report_ref, write_report

#: The only outcomes this writer may write.
ALLOWED = frozenset({Outcome.NO_ACTION, Outcome.INTERRUPTED, Outcome.ERROR})
POL19 = "POL-19"


#: P3-INT (P3-14r M5(b)): ends a run this process created and never started through the
#: orchestrator's own end path (stop documents, gated drafts); False when it cannot.
Unstarted = Callable[..., bool]


class TerminalWriter:
    def __init__(self, *, events: Any, index: Any, report_dir: Path,
                 unstarted: Unstarted | None = None) -> None:
        self._events = events
        self._index = index
        self._report_dir = Path(report_dir)
        self._unstarted = unstarted

    def end(
        self,
        run_id: str,
        outcome: Outcome,
        reason: ReasonCode | None,
        detail: str,
        *,
        rule_ids: tuple[str, ...] = (),
        notes: tuple[str, ...] = (),
    ) -> bool:
        """Close `run_id`. True when every record is on disk (or the run was already ENDED)."""
        if outcome not in ALLOWED:
            raise ValueError(f"the manager never writes {outcome.value} (L29, L58)")
        run = self._index.read_run(run_id)
        if run is None:
            return False
        if run.state is RunState.ENDED:
            # A retry after a crash between `save_run(ENDED)` and the report (review L5): every
            # outcome writes a report (03 §4), so a missing one is written now, never rewritten.
            return self._repair_report(run, detail, rule_ids, notes)
        if run.state is RunState.QUEUED and self._unstarted is not None:
            # A run this process created and never started (the ST-02 duplicate) ends through
            # the orchestrator's end path: the same stop documents and gated drafts as every
            # other end (P3-14r M5(b)). Anything else keeps the records below.
            try:
                if self._unstarted(run_id, outcome, reason, detail, rule_ids=tuple(rule_ids),
                                   notes=tuple(notes)):
                    return True
            except Exception:
                ended = self._index.read_run(run_id)
                if ended is not None and ended.state is RunState.ENDED:
                    return True
        from_state = run.state
        ok = self._write(run_id, from_state, EventType.STATE_TRANSITION,
                         f"{from_state.value} -> ENDED: {outcome.value}",
                         StateTransitionData(from_state=from_state, to_state=RunState.ENDED,
                                             guard=detail[:200]).model_dump(mode="json"))
        ok = self._write(run_id, RunState.ENDED, EventType.RUN_OUTCOME,
                         f"run {outcome.value}" + (f" ({reason.value})" if reason else ""),
                         RunOutcomeData(outcome=outcome, reason=reason,
                                        rule_ids=rule_ids).model_dump(mode="json")) and ok
        ended = Run.model_validate({
            **run.model_dump(), "state": RunState.ENDED, "outcome": outcome, "reason": reason,
            "ended_at": utc_now(), "updated_at": utc_now()})
        text = render_report(ReportFacts(
            run=ended,
            provenance=Provenance.SCRIPTED if run.scripted else Provenance.LIVE,
            rule_ids=rule_ids, detail=detail, evidence=(), flags=tuple(run.flags), notes=notes))
        try:
            path, digest = write_report(self._report_dir, run_id, text)
            ok = self._write(run_id, RunState.ENDED, EventType.REPORT_WRITTEN,
                             f"report written ({outcome.value})",
                             {"path": report_ref(path), "sha256": digest,
                              "outcome": outcome.value}) and ok
        except FileExistsError:
            pass  # a report from an earlier attempt of this same recovery
        except OSError:
            ok = False
        try:
            ok = bool(self._events.close_run(run_id, outcome).persisted) and ok
        except Exception:
            ok = False
        try:
            self._index.save_run(ended)
        except Exception:
            ok = False
        return ok

    def _repair_report(self, run: Run, detail: str, rule_ids: tuple[str, ...],
                       notes: tuple[str, ...]) -> bool:
        path = self._report_dir / f"{run.id}.md"
        if path.exists():
            return True
        text = render_report(ReportFacts(
            run=run, provenance=Provenance.SCRIPTED if run.scripted else Provenance.LIVE,
            rule_ids=rule_ids, detail=detail, evidence=(), flags=tuple(run.flags), notes=notes))
        try:
            written, digest = write_report(self._report_dir, run.id, text)
        except FileExistsError:
            return True
        except OSError:
            return False
        # The trace is closed; the event is best effort and the file is the record.
        self._write(run.id, RunState.ENDED, EventType.REPORT_WRITTEN,
                    f"report written ({run.outcome.value if run.outcome else 'unknown'})",
                    {"path": report_ref(written), "sha256": digest,
                     "outcome": run.outcome.value if run.outcome else ""})
        return True

    def read_run(self, run_id: str) -> Run | None:
        return self._index.read_run(run_id)

    def add_settled_usd(self, run_id: str, amount: Any) -> bool:
        """Add reservations settled at recovery to the run's persisted usage (the run total)."""
        from decimal import Decimal

        run = self._index.read_run(run_id)
        if run is None:
            return False
        usage = run.usage.model_copy(update={
            "usd_settled": Decimal(run.usage.usd_settled) + Decimal(amount)})
        self._index.save_run(Run.model_validate({**run.model_dump(), "usage": usage,
                                                 "updated_at": utc_now()}))
        return True

    def last_seq(self, run_id: str) -> int | None:
        """The last event `seq` of the run's trace, for the recovery report; None if unknown."""
        try:
            return int(self._events.head(EventScope.RUN, run_id).seq)
        except Exception:
            return None

    def close_orphans(self, work_item_id: str) -> None:
        """A submit died between `create_run` and saving its item: close any open run of that
        work item with ERROR (L5)."""
        for run in self._index.list_runs():
            if run.work_item_id == work_item_id and run.state is not RunState.ENDED:
                self.end(run.id, Outcome.ERROR, ReasonCode.ST_13,
                         "the submitting process died before the run was queued",
                         notes=("recovery report written by the run manager",))

    def event(self, run_id: str, etype: EventType, summary: str, payload: BaseModel) -> bool:
        """A typed `manager.*` event in the run's own trace (L-G8; P3-LC): hashes, counts, IDs
        and rule IDs only (L64). False when the run is gone or ended or nothing was written;
        never raises."""
        try:
            run = self._index.read_run(run_id)
            if run is None or run.state is RunState.ENDED:
                return False
            data = payload.model_dump(mode="json")
        except Exception:
            return False
        return self._write(run_id, run.state, etype, summary, data)

    def system(self, etype: EventType, summary: str, payload: BaseModel) -> bool:
        """A `manager.*` event that belongs to no run: the system trace (13 §2 L68). Never
        raises."""
        try:
            result = self._events.write(EventDraft(
                scope=EventScope.SYSTEM, type=etype, actor=Actor.SYSTEM, summary=summary[:300],
                data=payload.model_dump(mode="json")))
        except Exception:
            return False
        return bool(result.persisted)

    def policy_queue(self, run_id: str, blocked_by: str) -> bool:
        """A POL-19 wait as a real `policy.decision` (actor policy): decision QUEUE on the code
        action ADMIT of the QUEUED run (L27, L62, L63; P3-LC). Never counted (L28). Never
        raises."""
        try:
            run = self._index.read_run(run_id)
            if run is None or run.state is RunState.ENDED:
                return False
            none: frozenset[str] = frozenset()
            args = (Decision.QUEUE, Requester.CODE, none, frozenset({POL19}))
            decision = PolicyDecision(
                decision=Decision.QUEUE, stage=GateStage.POLICY, run_id=run_id,
                state=run.state, requester=Requester.CODE, action=CodeAction.ADMIT,
                model_supplied=none,
                rules=(RuleOutcome(rule_id=POL19, outcome=Decision.QUEUE,
                                   detail=blocked_by[:500]),),
                full_reason=f"POL-19: one active run per repository; waits ({blocked_by})"[:4000],
                short_reason="POL-19: one active run per repository; this run waits its turn",
                counted=pol24_counts(*args), code_derived_deny=is_code_derived_deny(*args))
            result = self._events.write(EventDraft(
                scope=EventScope.RUN, run_id=run_id, type=EventType.POLICY_DECISION,
                state=run.state, actor=Actor.POLICY, summary="QUEUE admit at policy: POL-19",
                data=decision.model_dump(mode="json")))
        except Exception:
            return False
        return bool(result.persisted)

    def _write(self, run_id: str, state: RunState, etype: EventType, summary: str,
               data: dict[str, Any]) -> bool:
        try:
            result = self._events.write(EventDraft(
                scope=EventScope.RUN, run_id=run_id, type=etype, state=state,
                actor=Actor.SYSTEM, summary=summary[:300], data=data))
        except Exception:
            return False
        return bool(result.persisted)
