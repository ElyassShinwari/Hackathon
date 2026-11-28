# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The budget and reservation interface (POL-16) and the per-attempt gate entry for model calls.

Sources: 03 §3.1 step 3, §7; 04 POL-16; REG T-19; 05 §5a BUD-01; 13 §2 L33, L35, L36, L41, L46;
13 §4 P2-04 item 5 ("reserves through the P2-02 budget interface"), P2-06a item 7;
14 L181, L194.

Who builds what:
- `BudgetGuard`: `llm/` (P2-04). One lock covers the run, data-directory day (L35), host day
  (L181) and lifetime (L194) totals; reservations never under-reserve (L33).
- `RunCounters`: the orchestrator (P2-08), which owns the run's step, tool-call and wall-time
  counters in `Run.usage`.
- `ModelCallGate`: the ToolGate (P2-06a). P2-04 calls it once per attempt, retry and fallback
  (L36); the gate runs steps 1-3 (log `llm.request`, kill, budget) and, on ALLOW, returns the
  reservation its budget step made.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Protocol, Self

from pydantic import Field, model_validator

from sentinel.domain.common import ContractModel, Provenance, Usd, UtcDatetime
from sentinel.domain.grammars import PermitId, Sha256Hex, Ulid
from sentinel.domain.policy import Decision, PolicyDecision
from sentinel.domain.run import RunState, Usage


class BudgetRefusal(StrEnum):
    """Why a reservation was refused; each ends the run BUDGET_EXHAUSTED (POL-16)."""

    RUN_USD = "run_usd"
    #: Steps, tool calls or wall time of the run (04 POL-16), from `RunCounters`.
    RUN_COUNTERS = "run_counters"
    #: This data directory's UTC-day total (L35).
    DAY = "day"
    #: The host-wide UTC-day total (14 L181).
    HOST_DAY = "host_day"
    #: The $120 lifetime cap (D19; 14 L194); also sets the persisted budget stop.
    LIFETIME = "lifetime"
    #: The persisted global budget stop is engaged (L46).
    BUDGET_STOP = "budget_stop"


class Reservation(ContractModel):
    """A worst-case cost reserved under the lock before a model call (L33; REG T-19)."""

    #: 128 random bits as hex, like a permit ID.
    reservation_id: PermitId
    run_id: Ulid
    role: str = Field(min_length=1, max_length=32)
    model: str = Field(min_length=1, max_length=64)
    attempt: int = Field(ge=1)
    worst_case_usd: Usd
    created_at: UtcDatetime


class BudgetGuard(Protocol):
    """Reservations and totals (13 §2 L35), built in `llm/` by P2-04."""

    def reserve(
        self, run_id: str, role: str, model: str, attempt: int, worst_case_usd: Usd
    ) -> Reservation | BudgetRefusal:
        """Check every cap under one lock and reserve, or refuse. An unreadable lifetime record
        refuses (fail closed, L194)."""
        ...

    def settle(self, reservation: Reservation, actual_usd: Usd | None) -> Usd:
        """Settle at actual usage. `None` (no usage object: error, mid-stream failure, timeout,
        kill) settles at the full reservation (L36). Returns the settled amount."""
        ...

    def release(self, reservation: Reservation) -> None:
        """Drop a reservation whose request was never sent (for example the gate's step-7 kill
        re-check refused it). A request that was sent is always settled, never released."""
        ...


class RunCounters(Protocol):
    """The run's own counters for POL-16 (steps, tool calls, wall time), kept by P2-08."""

    def usage(self, run_id: str) -> Usage: ...


class ModelAttempt(ContractModel):
    """One model-call attempt as the client hands it to the gate (L36). The gate logs it as
    `llm.request` before any check (04 §4.1 step 1)."""

    run_id: Ulid
    state: RunState
    role: str = Field(min_length=1, max_length=32)
    model: str = Field(min_length=1, max_length=64)
    attempt: int = Field(ge=1)
    fallback: bool
    prompt_id: str = Field(min_length=1, max_length=64)
    #: SHA-256 of the rendered system prompt plus the tool list (09 §1 rule 7).
    prompt_sha256: Sha256Hex
    #: The L33 worst case: input bound at the cache-write rate plus `max_tokens` x output price.
    worst_case_usd: Usd
    provenance: Provenance
    #: P4-INT (16 L-J7; P4-04 M6): the exact request body as canonical JSON text. The gate
    #: stores it (redacted, counted against the run's blob cap) as the `llm.request` event's
    #: `input_blob` BEFORE it writes that event, and refuses the attempt when the blob is not
    #: stored (fail closed: nothing is sent). None only for a caller with no body (unit tests);
    #: the production client always passes it.
    request_body: str | None = None


class ModelAdmission(ContractModel):
    """The gate's answer for one attempt: the logged decision and, on ALLOW, the reservation."""

    decision: PolicyDecision
    reservation: Reservation | None

    @model_validator(mode="after")
    def _reservation_iff_allowed(self) -> Self:
        if (self.decision.decision is Decision.ALLOW) != (self.reservation is not None):
            raise ValueError("an admitted attempt carries its reservation, a refused one none")
        if self.reservation is not None and self.reservation.run_id != self.decision.run_id:
            raise ValueError("the reservation belongs to another run")
        return self


class ModelCallGate(Protocol):
    """The ToolGate's entry for model calls (P2-06a), called by P2-04 once per attempt, retry
    and fallback (L36). Runs: log `llm.request`, kill (POL-18), budget (POL-16, through
    `BudgetGuard.reserve`). Model calls skip POL-01 (L28). The kill flag is re-checked right
    before the call is sent (step 7)."""

    def admit_model_attempt(self, attempt: ModelAttempt) -> ModelAdmission: ...
