# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The model client: every model call of a run goes through `ModelClient.call` (LlmClient).

Sources: 03 §3.1, §3.2 step 3, §5, §7; 09 §1 rule 7, §3, §9; 12 §1-§6; REG C2-C4, C7, C9-C12,
T-19; 05 §1 rule 3; 13 §2 L28, L33-L43, L46, L48-L50; 14 L180, L181, L194.

One call (L36, L37, L41):
1. The request is checked against the role's shape (`check_request_shape`).
2. Each attempt (first try, retry, fallback) builds the request from the profile, computes the
   L33 worst case and enters the gate (`ModelCallGate.admit_model_attempt`: `llm.request`, kill,
   budget). A refused attempt ends the call: kill -> CANCELLED; budget -> BUDGET_STOP (the run
   ends BUDGET_EXHAUSTED) with a `budget.exceeded` event; anything else -> PERMANENT.
3. The token is re-checked right before sending; a reservation whose request was never sent is
   released. The request streams through the adapter with the role's timeout; the run's token
   cancels it in flight (REG C12).
4. The attempt settles: at actual usage when a response came back, at its full reservation when
   none did (L36). Events: `budget.update`, `llm.response` (with the output blob), `llm.attempt`.
5. Transient and ramp-limit errors retry with backoff, at most `llm.max_retries` per call, each
   retry announced by `retry.scheduled`; the token interrupts the wait. A Console or spend-cap
   error sets the persisted global budget stop and is never retried. Permanent errors end the
   call.
6. `stop_reason` is read before content (12 §4). A refusal drops the partial output from what
   is returned, logs the category, costs the call by category and makes one client-side
   fallback to the profile's partner model, never for `reasoning_extraction` (L41). A refusal
   followed by a successful fallback returns the fallback's answer; a refused fallback, or a
   `reasoning_extraction` refusal, returns REFUSAL with `fallback_used` telling P2-08 which
   (ST-15). `max_tokens`, `model_context_window_exceeded` and `pause_turn` never return a
   `tool_use` block. An unknown stop reason is an error (PERMANENT).
7. The `llm.response` output blob holds the exact model output: every content block the API
   returned, in order, with no stop-reason filter (04 §9; 16 L-J7; RT-REC-42), redacted by the
   writer like every blob. The filter of item 6 applies only to what the caller receives, so a
   refusal's partial output or a cut `tool_use` block is recorded and never returned or run.

If an event or blob for an answered attempt cannot be persisted, the answer is not returned
(fail closed): the result is PERMANENT with no content.
"""

from __future__ import annotations

import asyncio
import contextlib
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Final, Literal

from sentinel.domain.budget import ModelAdmission, ModelAttempt, ModelCallGate
from sentinel.domain.common import Actor, Provenance, canonical_json_bytes
from sentinel.domain.events import (
    BudgetExceededData,
    BudgetUpdateData,
    EventDraft,
    EventScope,
    EventSink,
    EventType,
    LlmAttemptData,
    LlmResponseData,
    RetryScheduledData,
    WriteStatus,
)
from sentinel.domain.llm import (
    ErrorClass,
    LlmCallRequest,
    LlmCallResult,
    ModelAdapter,
    RefusalCategory,
    StopReason,
    TokenUsage,
)
from sentinel.domain.policy import Decision, GateStage
from sentinel.domain.run import CancellationToken
from sentinel.llm.budget import SpendLedger
from sentinel.llm.errors import ClassifiedError, backoff_delay, classify_error
from sentinel.llm.pricing import (
    builtin_model,
    cost_usd,
    known_model,
    refusal_billed,
    register_declared_models,
    usage_counts,
    worst_case_usd,
)
from sentinel.llm.request import (
    ConversationTracker,
    Route,
    build_params,
    check_request_shape,
    display_model,
    is_anthropic_model_id,
    prompt_sha256,
    route_for,
)

ZERO: Final = Decimal("0")
#: Stop reasons whose output may carry an executable `tool_use` block.
_COMPLETE_STOPS: Final = frozenset(
    {StopReason.END_TURN, StopReason.TOOL_USE, StopReason.STOP_SEQUENCE}
)
_EXECUTABLE_BLOCKS: Final = frozenset({"tool_use", "server_tool_use"})


@dataclass
class _Outcome:
    """What one attempt produced."""

    kind: Literal["response", "error", "gate", "cancelled", "audit"]
    model: str
    usd: Decimal = ZERO
    stop_reason: StopReason | None = None
    refusal_category: RefusalCategory | None = None
    content: tuple[dict[str, Any], ...] = ()
    usage: TokenUsage | None = None
    request_id: str | None = None
    error: ClassifiedError | None = None
    error_class: ErrorClass | None = None
    #: The `llm.response` event's `output_blob` (P3-LC item 7; P3-INT), for a response only.
    output_blob: str | None = None


@dataclass
class ColdCacheMark:
    """A conversation whose turn 2 read no cached tokens (C-LQ-12; 09 §9)."""

    run_id: str
    role: str
    model: str
    prompt_sha256: str


@dataclass
class _CallState:
    attempts: int = 0
    retries: int = 0
    fallback_used: bool = False
    usd: Decimal = ZERO
    last_request_id: str | None = None
    marks: list[str] = field(default_factory=list)
    #: Each refusal's category in this call, primary first (P3-LC item 6; P3-INT); a refusal
    #: with a null category adds none. One call has at most one fallback, so at most two.
    refusal_categories: list[RefusalCategory] = field(default_factory=list)


async def _sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)



async def _wait_out_cancels(future: asyncio.Future[Any]) -> Any:
    """Await `future` (already running in its own task or thread) to its end, whatever cancels
    reach this task meanwhile (P4-05r L-a, L-b): its result, or None if it raised. The caller
    re-raises its own cancel afterwards, so the task still ends cancelled."""
    while True:
        try:
            return await asyncio.shield(future)
        except asyncio.CancelledError:
            if future.done():
                break
        except Exception:
            return None
    if future.cancelled() or future.exception() is not None:
        return None
    return future.result()

class ModelClient:
    """`LlmClient` bound to one run's profile (13 §4 P2-04 item 5)."""

    def __init__(
        self,
        *,
        profile: Any,
        llm_settings: Any,
        adapter: ModelAdapter,
        gate: ModelCallGate,
        budget: SpendLedger,
        sink: EventSink,
        sleep: Callable[[float], Awaitable[None]] = _sleep,
        rng: random.Random | None = None,
        wall_remaining: Callable[[str], float | None] | None = None,
        on_ramp_limit: Callable[[], None] | None = None,
    ) -> None:
        #: `wall_remaining(run_id)`: seconds of the run's wall clock left, or None if unknown.
        #: A backoff or `retry-after` that would not fit is never slept (L-I22).
        self._wall_remaining = wall_remaining
        #: Called once per ramp-limit 429: the run manager lowers its concurrency (L37, L-I22).
        self._on_ramp_limit = on_ramp_limit
        if adapter.provenance not in (Provenance.LIVE, Provenance.SCRIPTED):
            raise ValueError("an adapter declares itself live or scripted")
        self._profile = profile
        # L285: the declared models of these settings, with their prices, are the ones in force.
        register_declared_models(getattr(llm_settings, "models", None))
        self._max_retries = int(llm_settings.max_retries)
        self._backoff_initial_s = float(llm_settings.backoff_initial_s)
        self._backoff_max_s = float(llm_settings.backoff_max_s)
        self._adapter = adapter
        self._provenance = adapter.provenance
        self._gate = gate
        self._budget = budget
        self._sink = sink
        self._sleep = sleep
        self._rng = rng or random.SystemRandom()
        self._tracker = ConversationTracker()
        #: Conversations whose turn 2 read 0 cached tokens (C-LQ-12).
        self.cold_cache_marks: list[ColdCacheMark] = []
        #: Ramp-limit 429s seen: the signal to lower concurrency (L37). One run at a time in
        #: Phase 2, so nothing else acts on it yet.
        self.ramp_limit_signals = 0

    @property
    def provenance(self) -> Provenance:
        return self._provenance

    # --- The call ----------------------------------------------------------------------------

    async def call(self, request: LlmCallRequest, *, cancel: CancellationToken) -> LlmCallResult:
        check_request_shape(request)
        route = route_for(self._profile, request.role)
        state = _CallState()
        model = route.model
        while True:
            state.attempts += 1
            outcome = await self._attempt(request, route, model, state, cancel)
            state.usd += outcome.usd
            if outcome.request_id is not None:
                state.last_request_id = outcome.request_id
            if outcome.kind == "response":
                if (
                    outcome.stop_reason is StopReason.REFUSAL
                    and outcome.refusal_category is not None
                    and len(state.refusal_categories) < 2
                ):
                    state.refusal_categories.append(outcome.refusal_category)
                if (
                    outcome.stop_reason is StopReason.REFUSAL
                    and not state.fallback_used
                    and outcome.refusal_category is not RefusalCategory.REASONING_EXTRACTION
                    and not cancel.is_cancelled()
                ):
                    # L41: one client-side fallback, logged; the call goes on.
                    state.fallback_used = True
                    model = route.fallback
                    continue
                return self._result(outcome, state)
            if outcome.kind == "error":
                assert outcome.error is not None
                if (
                    outcome.error.retryable
                    and state.retries < self._max_retries
                    and not cancel.is_cancelled()
                ):
                    state.retries += 1
                    delay = backoff_delay(
                        state.retries,
                        initial_s=self._backoff_initial_s,
                        max_s=self._backoff_max_s,
                        retry_after_s=outcome.error.retry_after_s,
                        rng=self._rng,
                    )
                    if self._wall_too_short(
                        request.run_id, max(delay, outcome.error.retry_after_s or 0.0)
                    ):
                        # The wait would outlive the run: fail now, sleep never (L-I22).
                        return self._error_result(outcome.model, state, outcome.error.error_class)
                    if not await asyncio.to_thread(
                        self._write_retry, request, outcome, state.attempts, delay
                    ):
                        return self._error_result(outcome.model, state, ErrorClass.PERMANENT)
                    if not await self._wait(delay, cancel):
                        return self._error_result(outcome.model, state, ErrorClass.CANCELLED)
                    continue
                return self._error_result(outcome.model, state, outcome.error.error_class)
            assert outcome.error_class is not None
            return self._error_result(outcome.model, state, outcome.error_class)

    # --- One attempt -------------------------------------------------------------------------

    async def _attempt(
        self,
        request: LlmCallRequest,
        route: Route,
        model: str,
        state: _CallState,
        cancel: CancellationToken,
    ) -> _Outcome:
        attempt = state.attempts
        shown = display_model(model, self._provenance)
        params = build_params(
            request, model=model, effort=route.effort, max_tokens=route.max_tokens
        )
        sha = prompt_sha256(params)
        key = (request.run_id, request.role.value, model, sha)
        worst_case = worst_case_usd(model, self._tracker.input_bound(key, params), route.max_tokens)
        try:
            # L-J7 (P4-04 M6): the exact request body; the gate stores it (redacted) as the
            # `llm.request` event's `input_blob` before that event, or refuses the attempt.
            body = canonical_json_bytes(params).decode("utf-8")
        except (TypeError, ValueError):
            return _Outcome(kind="gate", model=shown, error_class=ErrorClass.PERMANENT)
        # Off the loop (L-I37; P4-05r N1): the gate's entry reserves under the ledger's file
        # locks and reads SQLite, and every settle and event write below does I/O too, so each
        # runs through `asyncio.to_thread` and the call awaits its persisted result.
        admit = asyncio.ensure_future(
            asyncio.to_thread(
                self._gate.admit_model_attempt,
                ModelAttempt(
                    run_id=request.run_id,
                    state=request.state,
                    role=request.role.value,
                    model=shown,
                    attempt=attempt,
                    fallback=state.fallback_used,
                    prompt_id=request.prompt_id,
                    prompt_sha256=sha,
                    worst_case_usd=worst_case,
                    provenance=self._provenance,
                    request_body=body,
                ),
            )
        )
        try:
            admission = await asyncio.shield(admit)
        except asyncio.CancelledError:
            # Cancelled while the gate was admitting: a reservation it made is settled in full
            # and logged, as a cancel during the send would be (L36), then the cancel goes on.
            # P4-05r L-a: a further cancel never skips that settle. The wait goes on until the
            # admission has ended (bounded by the gate's own lock and busy timeouts), and the
            # settle and its event run in one shielded thread call that is awaited to its end.
            admitted = await _wait_out_cancels(admit)
            if (
                admitted is not None
                and admitted.decision.decision is Decision.ALLOW
                and admitted.reservation is not None
            ):
                settle = asyncio.ensure_future(
                    asyncio.to_thread(
                        self._settle_cancelled,
                        request,
                        admitted.reservation,
                        shown,
                        attempt,
                        state,
                    )
                )
                await _wait_out_cancels(settle)
            raise
        except Exception:
            # The gate failed: nothing is sent (fail closed).
            return _Outcome(kind="gate", model=shown, error_class=ErrorClass.PERMANENT)
        if admission.decision.decision is not Decision.ALLOW or admission.reservation is None:
            return await asyncio.to_thread(self._refused, request, admission, shown, attempt, state)
        reservation = admission.reservation

        if cancel.is_cancelled():
            # The kill re-check right before sending (03 §3.1 step 7): never sent, so released.
            await asyncio.to_thread(self._budget.release, reservation)
            await asyncio.to_thread(
                self._write_attempt,
                request,
                shown,
                attempt,
                state,
                "cancelled",
                ErrorClass.CANCELLED,
                None,
                None,
                ZERO,
                settled_at_reservation=False,
            )
            return _Outcome(kind="cancelled", model=shown, error_class=ErrorClass.CANCELLED)

        try:
            message = await self._send(params, cancel, route.timeout_s)
        except _Cancelled:
            usd = await asyncio.to_thread(
                self._settle_cancelled, request, reservation, shown, attempt, state
            )
            return _Outcome(
                kind="cancelled", model=shown, usd=usd, error_class=ErrorClass.CANCELLED
            )
        except asyncio.CancelledError:
            # Cancelled from outside (the run's task): settle in full, log the attempt (best
            # effort: `_write` never raises; L36, R2-05), then propagate. One thread call does
            # both and is shielded, so a second cancellation cannot leave the attempt unsettled.
            with contextlib.suppress(BaseException):
                await asyncio.shield(
                    asyncio.to_thread(
                        self._settle_cancelled, request, reservation, shown, attempt, state
                    )
                )
            raise
        except Exception as exc:
            error = classify_error(exc)
            usd = await asyncio.to_thread(self._settle, request, reservation, None)
            if error.budget_stop is not None:
                await asyncio.to_thread(
                    self._budget.engage_budget_stop,
                    error.budget_stop,
                    f"provider spend limit: HTTP {error.http_status}",
                )
            if error.error_class is ErrorClass.RAMP_LIMIT:
                self.ramp_limit_signals += 1
                if self._on_ramp_limit is not None:
                    try:
                        self._on_ramp_limit()
                    except Exception:
                        pass  # a signal that fails never changes the call's own outcome
            await asyncio.to_thread(
                self._write_attempt,
                request,
                shown,
                attempt,
                state,
                "timeout" if error.timed_out else "error",
                error.error_class,
                error.http_status,
                error.request_id,
                usd,
                settled_at_reservation=True,
            )
            return _Outcome(
                kind="error", model=shown, usd=usd, request_id=error.request_id, error=error
            )
        return await self._answered(
            request, route, model, shown, key, params, reservation, message, state
        )

    def _settle_cancelled(
        self,
        request: LlmCallRequest,
        reservation: Any,
        shown: str,
        attempt: int,
        state: _CallState,
    ) -> Decimal:
        """A cancelled send: settled at its full reservation, then its `llm.attempt` (L36)."""
        usd = self._settle(request, reservation, None)
        self._write_attempt(
            request,
            shown,
            attempt,
            state,
            "cancelled",
            ErrorClass.CANCELLED,
            None,
            None,
            usd,
            settled_at_reservation=True,
        )
        return usd

    async def _answered(
        self,
        request: LlmCallRequest,
        route: Route,
        model: str,
        shown: str,
        key: tuple[str, str, str, str],
        params: dict[str, Any],
        reservation: Any,
        message: Any,
        state: _CallState,
    ) -> _Outcome:
        attempt = state.attempts
        request_id = getattr(message, "_request_id", None)
        request_id = request_id[:128] if isinstance(request_id, str) and request_id else None
        try:
            counts = usage_counts(message.usage)
            if (
                self._provenance is Provenance.LIVE
                and not builtin_model(model)
                and counts.prompt_tokens == 0
            ):
                # L285: an endpoint that reports no input tokens for a request that had input
                # gives no usable usage; the attempt settles at its reservation, as below.
                raise ValueError("a declared model's answer reports no input tokens")
            usd = self._cost(model, message, counts)
        except Exception:
            # No usable usage object: the attempt settles at its full reservation (L36).
            usd = await asyncio.to_thread(self._settle, request, reservation, None)
            await asyncio.to_thread(
                self._write_attempt,
                request,
                shown,
                attempt,
                state,
                "error",
                ErrorClass.PERMANENT,
                None,
                request_id,
                usd,
                settled_at_reservation=True,
            )
            return _Outcome(
                kind="error",
                model=shown,
                usd=usd,
                request_id=request_id,
                error=ClassifiedError(ErrorClass.PERMANENT, request_id=request_id),
            )
        settle = asyncio.ensure_future(asyncio.to_thread(self._settle, request, reservation, usd))
        try:
            usd = await asyncio.shield(settle)
        except asyncio.CancelledError:
            # P4-05r L-b: cancelled while the answer's settle runs. The settle finishes in its
            # thread, and the billed attempt still gets its `llm.attempt` event (L36; R2-05),
            # in one shielded thread call that a further cancel cannot skip; the answer itself
            # is discarded and the cancel goes on.
            paid = await _wait_out_cancels(settle)
            log = asyncio.ensure_future(
                asyncio.to_thread(
                    self._write_attempt,
                    request,
                    shown,
                    attempt,
                    state,
                    "cancelled",
                    ErrorClass.CANCELLED,
                    None,
                    request_id,
                    paid if isinstance(paid, Decimal) else usd,
                    settled_at_reservation=False,
                )
            )
            await _wait_out_cancels(log)
            raise
        turn = self._tracker.record(key, params, counts.prompt_tokens)

        # The label check (05 §1 rule 3): a scripted answer never carries an Anthropic ID.
        answered_model = getattr(message, "model", None)
        if self._provenance is Provenance.SCRIPTED and (
            not isinstance(answered_model, str) or is_anthropic_model_id(answered_model)
        ):
            await asyncio.to_thread(
                self._write_attempt,
                request,
                shown,
                attempt,
                state,
                "error",
                ErrorClass.PERMANENT,
                None,
                request_id,
                usd,
                settled_at_reservation=False,
            )
            return _Outcome(
                kind="error",
                model=shown,
                usd=usd,
                request_id=request_id,
                error=ClassifiedError(ErrorClass.PERMANENT, request_id=request_id),
            )

        raw_stop = getattr(message, "stop_reason", None)
        try:
            stop = StopReason(raw_stop)
        except ValueError:
            stop = None
        category = self._category(message) if stop is StopReason.REFUSAL else None
        if stop is None:
            # L37: an unknown stop reason is an ERROR; its output is never used.
            await asyncio.to_thread(
                self._write_attempt,
                request,
                shown,
                attempt,
                state,
                "error",
                ErrorClass.PERMANENT,
                None,
                request_id,
                usd,
                settled_at_reservation=False,
            )
            return _Outcome(
                kind="error",
                model=shown,
                usd=usd,
                request_id=request_id,
                error=ClassifiedError(ErrorClass.PERMANENT, request_id=request_id),
            )

        content = self._content(message, stop)
        usage = counts.token_usage()
        if (
            self._provenance is Provenance.LIVE
            and isinstance(answered_model, str)
            and 0 < len(answered_model) <= 64
        ):
            shown = answered_model  # the model that actually answered (normally the one asked)
        summary = f"{shown} answered: {stop.value}"
        if stop is StopReason.REFUSAL:
            summary += f" (category {category.value if category else 'null'})"
        if turn == 2 and counts.cache_read == 0:
            # C-LQ-12: a conversation whose turn 2 reads 0 cached tokens is marked.
            summary += "; turn 2 read 0 cached tokens"
            self.cold_cache_marks.append(
                ColdCacheMark(request.run_id, request.role.value, shown, key[3])
            )
        try:
            # The exact model output, every block unfiltered (04 §9; L-J7; RT-REC-42); only
            # `content` is returned. Built inside this `try`: a block that cannot be recorded is
            # an unstored blob. Counted against the run's blob cap (L-J7; P4-04 M6); not stored
            # -> fail closed below.
            blob = await asyncio.to_thread(
                lambda: self._sink.put_blob(
                    canonical_json_bytes(self._output(message)), run_id=request.run_id)
            )
        except Exception:
            blob = None
        if blob is None or blob.status is not WriteStatus.PERSISTED or blob.sha256 is None:
            # The exact output is not in the audit: it is never returned (fail closed). The
            # billed attempt still gets its `llm.attempt` event (L36; R2-05).
            await asyncio.to_thread(
                self._write_attempt,
                request,
                shown,
                attempt,
                state,
                "error",
                ErrorClass.PERMANENT,
                None,
                request_id,
                usd,
                settled_at_reservation=False,
            )
            return _Outcome(kind="audit", model=shown, usd=usd, error_class=ErrorClass.PERMANENT)
        written = await asyncio.to_thread(
            self._write,
            request,
            EventType.LLM_RESPONSE,
            Actor.AGENT,
            summary,
            LlmResponseData(
                role=request.role.value,
                model=shown,
                attempt=attempt,
                stop_reason=stop,
                refusal_category=category,
                usage=usage,
                usd=usd,
                request_id=request_id,
                output_blob=blob.sha256,
                provenance=self._provenance,
            ),
        )
        outcome = "refusal" if stop is StopReason.REFUSAL else "ok"
        written &= await asyncio.to_thread(
            self._write_attempt,
            request,
            shown,
            attempt,
            state,
            outcome,
            None,
            None,
            request_id,
            usd,
            settled_at_reservation=False,
        )
        if not written:
            return _Outcome(kind="audit", model=shown, usd=usd, error_class=ErrorClass.PERMANENT)
        return _Outcome(
            kind="response",
            model=shown,
            usd=usd,
            stop_reason=stop,
            refusal_category=category,
            content=content,
            usage=usage,
            request_id=request_id,
            output_blob=blob.sha256,
        )

    # --- Helpers -----------------------------------------------------------------------------

    async def _send(
        self, params: dict[str, Any], cancel: CancellationToken, timeout_s: float
    ) -> Any:
        loop = asyncio.get_running_loop()
        task = loop.create_task(
            self._adapter.send(params, cancel=cancel, timeout_seconds=timeout_s)
        )

        def _on_cancel() -> None:
            try:
                loop.call_soon_threadsafe(task.cancel)
            except RuntimeError:
                pass  # the loop is closed: nothing is in flight any more

        cancel.add_callback(_on_cancel)
        try:
            async with asyncio.timeout(timeout_s):
                return await task
        except asyncio.CancelledError:
            if cancel.is_cancelled() and task.cancelled():
                raise _Cancelled() from None
            raise

    def _wall_too_short(self, run_id: str, delay: float) -> bool:
        if self._wall_remaining is None:
            return False
        try:
            left = self._wall_remaining(run_id)
        except Exception:
            return False
        return left is not None and delay >= left

    async def _wait(self, delay: float, cancel: CancellationToken) -> bool:
        """Back off; False if the token fired before or during the wait."""
        if cancel.is_cancelled():
            return False
        loop = asyncio.get_running_loop()
        task = loop.create_task(self._sleep(delay))

        def _on_cancel() -> None:
            try:
                loop.call_soon_threadsafe(task.cancel)
            except RuntimeError:
                pass

        cancel.add_callback(_on_cancel)
        try:
            await task
        except asyncio.CancelledError:
            if cancel.is_cancelled() and task.cancelled():
                return False
            raise
        return not cancel.is_cancelled()

    def _cost(self, model: str, message: Any, counts: Any) -> Decimal:
        usd = cost_usd(model, counts)
        answered = getattr(message, "model", None)
        if (
            self._provenance is Provenance.LIVE
            and isinstance(answered, str)
            and answered != model
            and known_model(answered)
        ):
            # Another model answered than the one asked: cost at the higher of the two.
            usd = max(usd, cost_usd(answered, counts))
        if getattr(message, "stop_reason", None) == StopReason.REFUSAL.value:
            raw = ModelClient._raw_category(message)
            try:
                category = None if raw is None else RefusalCategory(raw)
            except ValueError:
                return usd  # an unknown category is billed (never under-counted)
            if builtin_model(model) and not refusal_billed(category, counts.output):
                # 12 §4: not billed before any output in this category. That is Anthropic's
                # billing rule; a declared model's refusal is counted at its usage (L285).
                usd = ZERO
        return usd

    @staticmethod
    def _raw_category(message: Any) -> Any:
        details = getattr(message, "stop_details", None)
        return getattr(details, "category", None) if details is not None else None

    @staticmethod
    def _category(message: Any) -> RefusalCategory | None:
        raw = ModelClient._raw_category(message)
        if raw is None:
            return None
        try:
            return RefusalCategory(raw)
        except ValueError:
            # An unknown category is logged as null; `_cost` still bills it.
            return None

    @staticmethod
    def _block(block: Any) -> dict[str, Any]:
        """One content block in its JSON form (the SDK model's own dump)."""
        return (
            block.to_dict(mode="json", exclude_none=True)
            if hasattr(block, "to_dict")
            else dict(block)
        )

    @staticmethod
    def _content(message: Any, stop: StopReason) -> tuple[dict[str, Any], ...]:
        """What the caller receives: the stop-reason filter (12 §4; 03 §5) applies here only."""
        if stop is StopReason.REFUSAL:
            return ()  # partial output is dropped (12 §4)
        blocks = []
        for block in getattr(message, "content", None) or ():
            data = ModelClient._block(block)
            if stop not in _COMPLETE_STOPS and data.get("type") in _EXECUTABLE_BLOCKS:
                continue  # an incomplete or unexpected tool call is never returned (03 §5)
            blocks.append(data)
        return tuple(blocks)

    @staticmethod
    def _output(message: Any) -> list[dict[str, Any]]:
        """The output blob's content: every block the API returned, in order, with no
        stop-reason filter (04 §9 "the exact (redacted) model input and output"; 16 L-J7;
        RT-REC-42). A refusal's partial output and a `tool_use` block cut by `max_tokens` are
        recorded here and never returned (`_content`). The writer redacts it like every blob."""
        return [ModelClient._block(block) for block in getattr(message, "content", None) or ()]

    def _settle(self, request: LlmCallRequest, reservation: Any, actual: Decimal | None) -> Decimal:
        settled = self._budget.settle(reservation, actual)
        day = reservation.created_at.date()
        self._write(
            request,
            EventType.BUDGET_UPDATE,
            Actor.SYSTEM,
            f"settled ${settled} for attempt {reservation.attempt}"
            + (" at its full reservation" if actual is None else ""),
            BudgetUpdateData(
                reservation_id=reservation.reservation_id,
                settled_usd=settled,
                run_settled_usd=self._budget.run_settled(request.run_id),
                day_settled_usd=self._budget.day_settled(day),
            ),
        )
        return settled

    def _refused(
        self,
        request: LlmCallRequest,
        admission: ModelAdmission,
        shown: str,
        attempt: int,
        state: _CallState,
    ) -> _Outcome:
        stage = admission.decision.stage
        if stage in (GateStage.KILL, GateStage.KILL_RECHECK):
            error_class = ErrorClass.CANCELLED
            outcome: Literal["cancelled", "error"] = "cancelled"
        elif stage is GateStage.BUDGET or admission.decision.decision is Decision.BUDGET_EXHAUSTED:
            error_class = ErrorClass.BUDGET_STOP
            outcome = "error"
            record = self._budget.take_refusal(request.run_id, attempt)
            if record is not None:
                self._write(
                    request,
                    EventType.BUDGET_EXCEEDED,
                    Actor.SYSTEM,
                    f"reservation refused: {record.refusal.value}",
                    BudgetExceededData(
                        refusal=record.refusal,
                        requested_usd=record.requested_usd,
                        detail=record.detail,
                    ),
                )
        else:
            error_class = ErrorClass.PERMANENT
            outcome = "error"
        self._write_attempt(
            request,
            shown,
            attempt,
            state,
            outcome,
            error_class,
            None,
            None,
            ZERO,
            settled_at_reservation=False,
        )
        return _Outcome(kind="gate", model=shown, error_class=error_class)

    def _write(
        self,
        request: LlmCallRequest,
        event_type: EventType,
        actor: Actor,
        summary: str,
        payload: Any,
    ) -> bool:
        draft = EventDraft(
            scope=EventScope.RUN,
            run_id=request.run_id,
            type=event_type,
            state=request.state,
            actor=actor,
            summary=summary[:300],
            data=payload.model_dump(mode="json"),
        )
        try:
            return self._sink.write(draft).persisted
        except Exception:
            return False

    def _write_attempt(
        self,
        request: LlmCallRequest,
        shown: str,
        attempt: int,
        state: _CallState,
        outcome: Literal["ok", "error", "refusal", "cancelled", "timeout"],
        error_class: ErrorClass | None,
        http_status: int | None,
        request_id: str | None,
        usd: Decimal,
        *,
        settled_at_reservation: bool,
    ) -> bool:
        summary = f"attempt {attempt} on {shown}: {outcome}"
        if error_class is not None:
            summary += f" ({error_class.value})"
        return self._write(
            request,
            EventType.LLM_ATTEMPT,
            Actor.AGENT,
            summary,
            LlmAttemptData(
                role=request.role.value,
                model=shown,
                attempt=attempt,
                fallback=state.fallback_used,
                outcome=outcome,
                error_class=error_class,
                http_status=http_status,
                request_id=request_id,
                usd=usd,
                settled_at_reservation=settled_at_reservation,
                provenance=self._provenance,
            ),
        )

    def _write_retry(
        self, request: LlmCallRequest, outcome: _Outcome, attempt: int, delay: float
    ) -> bool:
        error = outcome.error
        assert error is not None
        return self._write(
            request,
            EventType.RETRY_SCHEDULED,
            Actor.SYSTEM,
            f"retry after attempt {attempt} in {delay:.3f} s ({error.error_class.value})",
            RetryScheduledData(
                role=request.role.value,
                model=outcome.model,
                attempt=attempt,
                error_class=error.error_class,
                http_status=error.http_status,
                error_type=error.error_type,
                error_code=error.error_code,
                request_id=error.request_id,
                delay_seconds=delay,
            ),
        )

    def _result(self, outcome: _Outcome, state: _CallState) -> LlmCallResult:
        return LlmCallResult(
            stop_reason=outcome.stop_reason,
            content=outcome.content,
            refusal_category=outcome.refusal_category,
            usage=outcome.usage,
            usd=state.usd,
            model=outcome.model,
            request_id=outcome.request_id,
            attempts=state.attempts,
            fallback_used=state.fallback_used,
            provenance=self._provenance,
            refusal_categories=tuple(state.refusal_categories),
            output_blob=outcome.output_blob,
        )

    def _error_result(
        self, model: str, state: _CallState, error_class: ErrorClass
    ) -> LlmCallResult:
        return LlmCallResult(
            stop_reason=None,
            content=(),
            usage=None,
            usd=state.usd,
            model=model,
            request_id=state.last_request_id,
            attempts=state.attempts,
            fallback_used=state.fallback_used,
            provenance=self._provenance,
            error_class=error_class,
            refusal_categories=tuple(state.refusal_categories),
        )


class _Cancelled(Exception):
    """The run's token fired while the request was in flight."""
