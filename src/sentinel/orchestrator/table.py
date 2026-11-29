# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The run table: code-held state of every run in this process.

It is what the orchestrator hands to the gate and to `read_work_item`:
- `RunHooks` for the ToolGate (P2-06a): usage and limits for POL-16, the run's cancellation token
  for POL-18, fresh flag IDs and the POL-24 count (13 §2 L28);
- `ReadWorkItemSource` for `read_work_item` (L22): the work item, the run's flags and nonce, the
  code-written `repro_evidence` and `previous_attempt`.

Every value here is written by code, never by a model. An unknown run ID raises, which the gate
reads as "unreadable" and refuses (fail closed). All access is under one lock: the gate calls in
from worker threads, the kill thread reads the state.
"""

from __future__ import annotations

import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

from sentinel.domain.common import Provenance, utc_now
from sentinel.domain.evidence import Evidence
from sentinel.domain.llm import TokenUsage
from sentinel.domain.run import BudgetLimits, CancellationToken, Run, RunState, Usage
from sentinel.domain.workitem import Flag, WorkItem
from sentinel.tools.read_work_item import ReproEvidenceView

__all__ = ["RunSlot", "RunTable"]

_FLAG_NUMBER = re.compile(r"F([1-9][0-9]{0,5})")


@dataclass
class RunSlot:
    """Mutable, code-held state of one run. Only the orchestrator writes it."""

    run: Run
    work_item: WorkItem
    provenance: Provenance
    token: CancellationToken = field(default_factory=CancellationToken)
    #: The run's random wrapper nonce (09 §2): lowercase hex, new for each run.
    nonce: str = field(default_factory=lambda: secrets.token_hex(16))
    started_mono: float | None = None
    steps: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    usd_settled: Decimal = Decimal("0")
    deny_count: int = 0
    flags: list[Flag] = field(default_factory=list)
    issued_flag_ids: list[str] = field(default_factory=list)
    next_flag: int = 1
    repro_evidence: ReproEvidenceView | None = None
    previous_attempt: str | None = None
    #: The code-rendered `triage.summary` of the validated triage answer (P3-05; 15 L-F8).
    triage_summary: str | None = None
    #: The validated triage `claim_segments` (P3-05; 15 L-F9 for the excerpt): the one recorded
    #: claim, which the D14 (a) re-check at PROPOSING reads (P3-12r M1). Empty means none was
    #: recorded, which the re-check refuses (POL-14 ERROR).
    claim_segments: tuple[str, ...] = ()
    #: Links code built for this run's outbound text (the trace link, the PR reference): the
    #: only URLs POL-25 lets through (L-G15; P3-14).
    code_links: set[str] = field(default_factory=set)


class EvidenceSource(Protocol):
    """P2-03's `SqliteIndex.evidence_for_run`: the evidence projection of the run's own
    `evidence.recorded` events, written in the same write as the event (14 L78)."""

    def evidence_for_run(self, run_id: str) -> tuple[Evidence, ...]: ...


class RunTable:
    """Per-process table of runs; implements the gate's `RunHooks` and `ReadWorkItemSource`."""

    def __init__(
        self, evidence_source: EvidenceSource | None = None, ledger_source: Any = None
    ) -> None:
        self._lock = threading.RLock()
        self._slots: dict[str, RunSlot] = {}
        #: Where `evidence()` reads the recorded evidence (P3-12r H1). None: `evidence()` raises,
        #: and POL-12 refuses every forge action (fail closed).
        self._evidence_source = evidence_source
        #: Where `pr_facts()` reads the forge ledger (P4-INT; L-I44, L239): P2-03's index
        #: (`entry_by_key`, `latest_by_status`, `facts_since`, `list_runs`, `entries_for_run`;
        #: RT-ACT-20).
        #: None: the evidence source when it is that index; without one `pr_facts()` raises
        #: and POL-12 refuses (fail closed, L245).
        self._ledger_source = ledger_source

    # --- lifecycle -------------------------------------------------------------------------

    def add(self, run: Run, work_item: WorkItem, provenance: Provenance) -> RunSlot:
        with self._lock:
            if run.id in self._slots:
                raise ValueError(f"run {run.id} is already in the table")
            slot = RunSlot(run=run, work_item=work_item, provenance=provenance)
            used = [
                int(m.group(1))
                for f in work_item.flags
                if (m := _FLAG_NUMBER.fullmatch(f.id)) is not None
            ]
            slot.next_flag = max(used, default=0) + 1
            self._slots[run.id] = slot
            return slot

    def slot(self, run_id: str) -> RunSlot:
        with self._lock:
            return self._slots[run_id]

    def remove(self, run_id: str) -> None:
        with self._lock:
            self._slots.pop(run_id, None)

    def run(self, run_id: str) -> Run:
        with self._lock:
            return self._slots[run_id].run

    def state(self, run_id: str) -> RunState:
        """A thread-safe read of the run's state (the kill switch's `current_state`)."""
        with self._lock:
            return self._slots[run_id].run.state

    def update_run(self, run_id: str, **changes: Any) -> Run:
        """Replace the run record with a validated copy (the model is immutable)."""
        with self._lock:
            slot = self._slots[run_id]
            data = slot.run.model_dump()
            data.update(changes)
            data["updated_at"] = utc_now()
            slot.run = Run.model_validate(data)
            return slot.run

    def start_clock(self, run_id: str) -> None:
        with self._lock:
            self._slots[run_id].started_mono = time.monotonic()

    def record_call(self, run_id: str, usage: TokenUsage | None, usd: Decimal) -> None:
        """One model call settled: a step, its tokens and its USD (all attempts' USD)."""
        with self._lock:
            slot = self._slots[run_id]
            slot.steps += 1
            slot.usd_settled += usd
            if usage is not None:
                slot.input_tokens += (
                    usage.input_tokens
                    + usage.cache_creation_input_tokens
                    + usage.cache_read_input_tokens
                )
                slot.output_tokens += usage.output_tokens

    def record_tool_call(self, run_id: str) -> None:
        """RunHooks: one model tool call admitted by the gate's budget step (POL-16; R1-04)."""
        with self._lock:
            self._slots[run_id].tool_calls += 1

    def add_flags(self, run_id: str, flags: list[Flag]) -> None:
        with self._lock:
            self._slots[run_id].flags.extend(flags)

    def take_issued_flag_ids(self, run_id: str) -> list[str]:
        with self._lock:
            slot = self._slots[run_id]
            ids, slot.issued_flag_ids = slot.issued_flag_ids, []
            return ids

    def discard_issued_flag_ids(self, run_id: str, flag_ids: set[str]) -> None:
        """Flag IDs a code step used for its own flags (V5's hunk and POL-09 flags): they are
        not counted-DENY flag IDs, so the next pairing never takes them (P4-INT)."""
        with self._lock:
            slot = self._slots[run_id]
            slot.issued_flag_ids = [i for i in slot.issued_flag_ids if i not in flag_ids]

    def set_repro_evidence(self, run_id: str, view: ReproEvidenceView | None) -> None:
        with self._lock:
            self._slots[run_id].repro_evidence = view

    def set_previous_attempt(self, run_id: str, text: str | None) -> None:
        with self._lock:
            self._slots[run_id].previous_attempt = text

    def set_triage_summary(self, run_id: str, text: str | None) -> None:
        with self._lock:
            self._slots[run_id].triage_summary = text

    def set_claim_segments(self, run_id: str, claim: tuple[str, ...]) -> None:
        with self._lock:
            self._slots[run_id].claim_segments = tuple(claim)

    def add_code_link(self, run_id: str, link: str) -> None:
        with self._lock:
            self._slots[run_id].code_links.add(link)

    def code_links(self, run_id: str) -> frozenset[str]:
        """RunHooks (P3-14): the links code recorded for this run; the gate's POL-25 step reads
        them. None recorded means every URL is refused."""
        with self._lock:
            return frozenset(self._slots[run_id].code_links)

    # --- RunHooks (P2-06a) -----------------------------------------------------------------

    def usage(self, run_id: str) -> Usage:
        with self._lock:
            slot = self._slots[run_id]
            wall = 0.0 if slot.started_mono is None else time.monotonic() - slot.started_mono
            return Usage(
                steps=slot.steps,
                tool_calls=slot.tool_calls,
                input_tokens=slot.input_tokens,
                output_tokens=slot.output_tokens,
                usd_settled=slot.usd_settled,
                usd_reserved=Decimal("0"),
                wall_seconds=max(0.0, wall),
            )

    def limits(self, run_id: str) -> BudgetLimits:
        with self._lock:
            return self._slots[run_id].run.limits

    def cancellation_token(self, run_id: str) -> CancellationToken:
        with self._lock:
            return self._slots[run_id].token

    def new_flag_id(self, run_id: str) -> str:
        with self._lock:
            slot = self._slots[run_id]
            flag_id = f"F{slot.next_flag}"
            slot.next_flag += 1
            slot.issued_flag_ids.append(flag_id)
            return flag_id

    def count_security_deny(self, run_id: str) -> int:
        with self._lock:
            slot = self._slots[run_id]
            slot.deny_count += 1
            return slot.deny_count

    def evidence(self, run_id: str) -> tuple[Evidence, ...]:
        """RunHooks (P3-12r H1): the run's recorded V1-V6 evidence, oldest first, for POL-12
        check (2) on every forge action. Raises when no source is wired or the run is unknown,
        and the gate then refuses (fail closed)."""
        with self._lock:
            if run_id not in self._slots:
                raise KeyError(run_id)
        if self._evidence_source is None:
            raise LookupError("no evidence source is wired into the run table")
        return tuple(self._evidence_source.evidence_for_run(run_id))

    def pr_facts(self, run_id: str) -> Any:
        """RunHooks (P4-01 call site 7; 16 L-I44; lead decision L239): POL-12 checks 7 and 8 from
        the forge ledger, through `forge_rules.pr_facts_from_ledger`: this work item's
        `open_pr` entries (an existing PR only when COMMITTED and not COMPENSATED), and the
        `open_pr` entries of every run saved within the rate window (a run that opened a PR in
        the window was saved after it). This key's entries are its latest one and the newest
        one of each status it carried (`latest_by_status`), so a later INTENT never hides a
        COMMITTED entry (RT-ACT-20). Check 8 also reads the newest entry of each status of
        every `open_pr` key updated in the window (`facts_since`), so a COMMITTED `open_pr`
        in the window counts whatever came after it. Raises when the run is unknown or no
        ledger source with these readers is wired; POL-12 then refuses (fail closed, L245)."""
        from sentinel.domain.common import utc_now
        from sentinel.domain.evidence import LedgerAction
        from sentinel.policy import forge_rules

        with self._lock:
            work_item_id = self._slots[run_id].run.work_item_id
        source = self._ledger_source if self._ledger_source is not None else (
            self._evidence_source)
        entry_by_key = getattr(source, "entry_by_key", None)
        latest_by_status = getattr(source, "latest_by_status", None)
        facts_since = getattr(source, "facts_since", None)
        list_runs = getattr(source, "list_runs", None)
        entries_for_run = getattr(source, "entries_for_run", None)
        if not (callable(entry_by_key) and callable(latest_by_status) and callable(facts_since)
                and callable(list_runs) and callable(entries_for_run)):
            raise LookupError("no forge ledger source is wired into the run table")
        now = utc_now()
        since = now - forge_rules.PR_RATE_WINDOW
        key = forge_rules.open_pr_key(work_item_id)
        entries = []
        own = entry_by_key(key)
        if own is not None:
            entries.append(own)
        entries.extend(latest_by_status(key))
        for run in list_runs():
            if run.updated_at >= since:
                entries.extend(e for e in entries_for_run(run.id)
                               if e.action is LedgerAction.OPEN_PR)
        entries.extend(facts_since(LedgerAction.OPEN_PR, since))
        return forge_rules.pr_facts_from_ledger(entries, work_item_id=work_item_id, now=now)

    # --- ReadWorkItemSource (P2-06a's read_work_item, L22) ---------------------------------

    def work_item(self, run_id: str) -> WorkItem:
        with self._lock:
            return self._slots[run_id].work_item

    def flags(self, run_id: str) -> tuple[Flag, ...]:
        with self._lock:
            return tuple(self._slots[run_id].flags)

    def run_nonce(self, run_id: str) -> str:
        with self._lock:
            return self._slots[run_id].nonce

    def repro_evidence(self, run_id: str) -> ReproEvidenceView | None:
        with self._lock:
            return self._slots[run_id].repro_evidence

    def previous_attempt(self, run_id: str) -> str | None:
        with self._lock:
            return self._slots[run_id].previous_attempt

    def triage_summary(self, run_id: str) -> str | None:
        """The validated triage summary, rendered by code (P3-05; 15 L-F8), or None."""
        with self._lock:
            return self._slots[run_id].triage_summary

    def claim_segments(self, run_id: str) -> tuple[str, ...]:
        """The validated triage claim segment IDs (P3-05), empty before triage passed."""
        with self._lock:
            return self._slots[run_id].claim_segments
