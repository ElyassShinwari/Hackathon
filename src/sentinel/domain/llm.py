# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The LLM client interface and the one-method model adapter seam.

Sources: 03 §5, §7; 09 §3; 12 §1-§6; REG C2-C4, C7, C10-C12, T-19; 05 §1 rule 3;
13 §2 L35-L41, L48, L50; 13 §4 P2-04 item 5; 14 L178, L180.

The client is the only retry layer (SDK `max_retries=0`). Every attempt, retry and fallback
re-enters the gate's kill and budget steps with its own reservation and writes one
`llm.attempt` event (L36). Model, effort, `max_tokens` and timeout come from the profile in
configuration, never from the caller. No sampling parameters exist anywhere (REG C11).
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Any, Protocol, Self

from pydantic import Field, JsonValue, model_validator

from sentinel.domain.common import ContractModel, Provenance, Usd
from sentinel.domain.grammars import Sha256Hex, Ulid
from sentinel.domain.run import CancellationToken, RunState


class Role(StrEnum):
    """Model roles in P0 (03 §7; 09 §3). The P1 reporter and match check are not listed."""

    TRIAGE = "triage"
    REPRODUCER = "reproducer"
    FIXER = "fixer"
    V6A = "v6a"
    V6B = "v6b"


class StopReason(StrEnum):
    """Documented stop reasons (12 §4). Read before content. Unknown values are an ERROR
    (13 §2 L37); `pause_turn` ends the run ESCALATED."""

    END_TURN = "end_turn"
    MAX_TOKENS = "max_tokens"
    STOP_SEQUENCE = "stop_sequence"
    TOOL_USE = "tool_use"
    PAUSE_TURN = "pause_turn"
    REFUSAL = "refusal"
    MODEL_CONTEXT_WINDOW_EXCEEDED = "model_context_window_exceeded"


class RefusalCategory(StrEnum):
    """`stop_details.category` (12 §4). A `reasoning_extraction` refusal gets no fallback."""

    CYBER = "cyber"
    BIO = "bio"
    FRONTIER_LLM = "frontier_llm"
    REASONING_EXTRACTION = "reasoning_extraction"
    GENERAL_HARMS = "general_harms"


class ErrorClass(StrEnum):
    """Error classes of 13 §2 L37 (sources: 12 §4-§5)."""

    TRANSIENT = "transient"  # 408, 409, 429, 500, 502-504, 529, connection, timeout
    RAMP_LIMIT = "ramp_limit"  # 429 ramp_limit_exceeded: lower concurrency, then transient
    BUDGET_STOP = "budget_stop"  # spend-cap 429, Console-limit 400: global stop, no retry
    PERMANENT = "permanent"  # 400, 401, 402, 403, 404, 413; never retried
    CANCELLED = "cancelled"  # the run's token fired


class TokenUsage(ContractModel):
    """The `usage` object of one call, as the 12 §6 cost formula needs it."""

    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cache_creation_input_tokens: int = Field(default=0, ge=0)
    cache_read_input_tokens: int = Field(default=0, ge=0)


class LlmCallRequest(ContractModel):
    """One model call by role (13 §4 P2-02 LLM-client row).

    Tool loops send `tools` (strict, `tool_choice` auto with parallel calls disabled);
    tool-less calls send `output_format`; never both (09 §3; 12 §3).
    """

    run_id: Ulid
    #: The run state, which every gate request for the call carries (B2 of the review).
    state: RunState
    role: Role
    #: Prompt ID and version, for example `fixer@1` (09 §1 rule 7).
    prompt_id: str = Field(min_length=1, max_length=64)
    #: Trusted text only: untrusted bytes never enter a system prompt (09 §2; REG T-14).
    system: str
    #: The append-only conversation, as API message dicts; earlier messages are never edited
    #: and thinking blocks are passed back unchanged (13 §2 L43).
    messages: tuple[dict[str, JsonValue], ...] = Field(min_length=1)
    tools: tuple[dict[str, JsonValue], ...] = ()
    output_format: dict[str, JsonValue] | None = None

    @model_validator(mode="after")
    def _tools_or_format(self) -> Self:
        if self.tools and self.output_format is not None:
            raise ValueError("a call uses tools or an output format, never both (09 §3)")
        return self


class LlmCallResult(ContractModel):
    """One typed outcome per call (13 §4 P2-04 item 5). P2-08 maps it to the run outcome."""

    stop_reason: StopReason | None
    #: Content blocks unchanged, thinking included (03 §7), as API dicts.
    content: tuple[dict[str, JsonValue], ...]
    refusal_category: RefusalCategory | None = None
    usage: TokenUsage | None
    usd: Usd
    model: str = Field(min_length=1, max_length=64)
    request_id: str | None = Field(default=None, max_length=128)
    #: Attempts made for this call (first try, retries, fallback) and whether a fallback ran.
    attempts: int = Field(ge=1)
    fallback_used: bool
    provenance: Provenance
    #: Set when the call ended in an error after the retry layer.
    error_class: ErrorClass | None = None
    #: P3-LC (P3-06a request 1): the category of every refusal in this call, primary first, so a
    #: primary refusal followed by a successful fallback is carried here too, not only in the
    #: `llm.response` event. At most two: one call has at most one fallback (13 §2 L41). A
    #: refusal whose category is null (12 §4) adds no entry. Refusals in different calls never
    #: add up (14 L180).
    refusal_categories: tuple[RefusalCategory, ...] = Field(default=(), max_length=2)
    #: P3-LC (P3-06a request 2): the blob of the exact (redacted) answer, the same hash as the
    #: `llm.response` event's `output_blob`, so a record (V6) can link it.
    output_blob: Sha256Hex | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        # A refusal's category can be null (12 §4), so only the converse is checked.
        if self.refusal_category is not None and self.stop_reason is not StopReason.REFUSAL:
            raise ValueError("a refusal category belongs to a refusal")
        if (self.stop_reason is None) == (self.error_class is None):
            raise ValueError("a call ends with a stop reason or an error class, not both")
        return self


class LlmClient(Protocol):
    """Built by P2-04. Async, because an in-flight stream is cancelled through the event loop
    when the run's token fires (03 §3.2 step 3; REG C12)."""

    async def call(self, request: LlmCallRequest, *, cancel: CancellationToken) -> LlmCallResult:
        """One call with at most one client-side fallback (13 §2 L41). Refusals in different
        calls never add up (14 L180)."""
        ...


class ModelAdapter(Protocol):
    """The one-method seam between the client and the model (13 §2 L39; 14 L178).

    Production: the Anthropic SDK adapter (streaming, `max_retries=0`, explicit key and base
    URL, L34). Tests: the scripted model in `llm/scripted.py`, whose provenance is
    `scripted` and whose model names are never Anthropic IDs (05 §1 rule 3). Tests inject
    faults here by raising the SDK's own typed errors.

    The scripted adapter reaches a run only through the keyword-only `model_adapter`
    argument of `create_run` (see `seams.CreateRun`): never through configuration, a profile
    or the environment.
    """

    provenance: Provenance

    async def send(
        self, params: Mapping[str, Any], *, cancel: CancellationToken, timeout_seconds: float
    ) -> Any:
        """Send one request (the SDK's request parameters) and return the SDK's final message
        object, or raise the SDK's error."""
        ...
