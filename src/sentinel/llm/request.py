# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Routing per role, the request builder, the prompt hash and the L33 input bound.

Sources: 03 §7; 09 §1 rule 7, §3, §9; 12 §1-§3; REG C9-C11, O3, Q12; 13 §2 L33, L40-L43;
13 §4 P2-04 item 6 (routing, requests, caching).

Request rules, enforced here for every role and profile:
- model, effort, `max_tokens` and timeout come from the profile, never from the caller;
- no `temperature`, `top_p` or `top_k`, anywhere (REG C11); thinking is `adaptive`, never
  disabled (12 §1);
- tool loops (reproducer, fixer): strict tools, `tool_choice` auto with
  `disable_parallel_tool_use` inside it, never `any` or `tool`, never `output_config.format`;
- tool-less calls (triage, V6a, V6b): `output_config.format`, no tools (12 §3; 09 §3);
- caching: tools, then the system prompt with an explicit 5-minute breakpoint at its end, plus
  top-level automatic caching (2 of the 4 slots, 09 §9); tools and `tool_use` inputs are
  serialised with sorted keys so two renders of one conversation are byte-identical.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from sentinel.domain.common import Provenance, canonical_json_bytes, sha256_hex
from sentinel.domain.llm import LlmCallRequest, Role
from sentinel.llm.pricing import TOOL_USE_SYSTEM_PROMPT_TOKENS

#: The fixed endpoint (13 §2 L34). `ANTHROPIC_BASE_URL` is never read.
API_BASE_URL: Final = "https://api.anthropic.com"
#: Roles that run a bounded tool loop; the others make one tool-less structured call (03 §5).
TOOL_LOOP_ROLES: Final = frozenset({Role.REPRODUCER, Role.FIXER})
#: The thinking setting of every call: adaptive, never disabled (12 §1; C10).
THINKING: Final = {"type": "adaptive"}
#: One ephemeral breakpoint, 5-minute TTL (the default; 09 §9).
EPHEMERAL: Final = {"type": "ephemeral"}
#: Model names the scripted model answers with: never an Anthropic ID (05 §1 rule 3; C-LQ-17).
SCRIPTED_MODEL_NAMES: Final[Mapping[str, str]] = {
    "claude-haiku-5-5": "scripted-haiku",
    "claude-sonnet-5-5": "scripted-sonnet",
    "claude-opus-5-5": "scripted-opus",
}
SCRIPTED_MODEL_FALLBACK_NAME: Final = "scripted-model"


class LlmRequestError(ValueError):
    """A request that breaks the request rules: refused before any gate call or spend."""


@dataclass(frozen=True)
class Route:
    """The profile's settings for one role (03 §7; 09 §3)."""

    role: Role
    model: str
    fallback: str
    effort: str
    max_tokens: int
    timeout_s: float


def route_for(profile: Any, role: Role) -> Route:
    """Read the role's settings from a `config.ProfileSettings` (the lead's settings object)."""
    settings = profile.role(role.value)
    return Route(
        role=role,
        model=settings.model,
        fallback=settings.fallback,
        effort=settings.effort,
        max_tokens=settings.max_tokens,
        timeout_s=float(settings.timeout_s),
    )


def display_model(model: str, provenance: Provenance) -> str:
    """The model name events and results carry: the Anthropic ID for live calls, a
    `scripted-*` name for scripted ones (05 §1 rule 3)."""
    if provenance is Provenance.LIVE:
        return model
    return SCRIPTED_MODEL_NAMES.get(model, SCRIPTED_MODEL_FALLBACK_NAME)


def is_anthropic_model_id(name: str) -> bool:
    return name.startswith("claude-")


def _sorted(value: Any) -> Any:
    """A copy with every mapping's keys sorted (deterministic serialisation)."""
    if isinstance(value, Mapping):
        return {key: _sorted(value[key]) for key in sorted(value)}
    if isinstance(value, list | tuple):
        return [_sorted(item) for item in value]
    return value


def _plain(value: Any) -> Any:
    # A JSON round trip: a deep copy of plain JSON data that fails on anything else.
    return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))


def _message(message: Mapping[str, Any]) -> dict[str, Any]:
    """A copy of one message in which only `tool_use` inputs are key-sorted. Every other
    block, thinking blocks included, is passed back unchanged (13 §2 L43)."""
    copied = _plain(message)
    content = copied.get("content")
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_use" and "input" in block:
                block["input"] = _sorted(block["input"])
    return copied


def check_request_shape(request: LlmCallRequest) -> None:
    """Refuse a request that breaks the role's call shape (09 §3; 12 §3; REG O3)."""
    if request.role in TOOL_LOOP_ROLES:
        if not request.tools:
            raise LlmRequestError(f"role {request.role.value} runs a tool loop and needs tools")
        if request.output_format is not None:
            raise LlmRequestError("a tool loop never sets output_config.format (12 §3)")
    else:
        if request.tools:
            raise LlmRequestError(f"role {request.role.value} is a tool-less call: no tools")
        if request.output_format is None:
            raise LlmRequestError(f"role {request.role.value} needs output_config.format")
    for tool in request.tools:
        name = tool.get("name")
        if not isinstance(name, str) or not name:
            raise LlmRequestError("every tool has a name")
        if tool.get("type", "custom") != "custom":
            raise LlmRequestError("server tools are not used (pause_turn, 12 §4)")
        if tool.get("strict") is not True:
            raise LlmRequestError(f"tool {name!r} must be strict (12 §3; 09 §3)")
        if not isinstance(tool.get("input_schema"), dict):
            raise LlmRequestError(f"tool {name!r} needs an input_schema object")
    if not request.messages or request.messages[0].get("role") != "user":
        raise LlmRequestError("the conversation starts with a user message")


def build_params(request: LlmCallRequest, *, model: str, effort: str, max_tokens: int) -> dict:
    """The SDK request parameters for one attempt. Fixed keys only, so nothing else can be set."""
    output_config: dict[str, Any] = {"effort": effort}
    if request.output_format is not None:
        output_config["format"] = _sorted(_plain(request.output_format))
    params: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "system": [{"type": "text", "text": request.system, "cache_control": dict(EPHEMERAL)}],
        "messages": [_message(message) for message in request.messages],
        "thinking": dict(THINKING),
        "output_config": output_config,
        # Top-level automatic caching: the breakpoint follows the growing history (09 §9).
        "cache_control": dict(EPHEMERAL),
    }
    if request.tools:
        params["tools"] = [_sorted(_plain(tool)) for tool in request.tools]
        params["tool_choice"] = {"type": "auto", "disable_parallel_tool_use": True}
    return params


def prompt_sha256(params: Mapping[str, Any]) -> str:
    """09 §1 rule 7: SHA-256 of the rendered system prompt plus the tool list."""
    return sha256_hex(
        canonical_json_bytes({"system": params["system"], "tools": params.get("tools", [])})
    )


def render_prefix(params: Mapping[str, Any]) -> bytes:
    """The cached prefix as sent: tools, then system, in request order (12 §2; 09 §9)."""
    prefix = {"tools": params.get("tools", []), "system": params["system"]}
    return json.dumps(prefix, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def json_bytes(value: Any) -> int:
    return len(canonical_json_bytes(value))


def request_bytes(params: Mapping[str, Any]) -> int:
    """UTF-8 bytes of the whole request body that carries input (system, tools, messages and
    their settings). A token never covers less than one byte (L33), so this bounds the input."""
    keys = ("system", "tools", "tool_choice", "messages", "output_config")
    return json_bytes({key: params[key] for key in keys if key in params})


@dataclass(frozen=True)
class _Seen:
    message_count: int
    prefix_sha256: str
    input_tokens: int
    turn: int


class ConversationTracker:
    """Per conversation (run, role, model, prompt hash): the last call's exact input tokens,
    for the L33 bound, and the turn number, for the turn-2 cache check (C-LQ-12)."""

    def __init__(self) -> None:
        self._seen: dict[tuple[str, str, str, str], _Seen] = {}

    @staticmethod
    def _messages_sha(messages: list[Any], count: int) -> str:
        return sha256_hex(canonical_json_bytes(messages[:count]))

    def _previous(self, key: tuple[str, str, str, str], messages: list[Any]) -> _Seen | None:
        seen = self._seen.get(key)
        if seen is None or len(messages) <= seen.message_count:
            return None
        if self._messages_sha(messages, seen.message_count) != seen.prefix_sha256:
            return None  # not the same append-only conversation: start again from bytes
        return seen

    def input_bound(self, key: tuple[str, str, str, str], params: Mapping[str, Any]) -> int:
        """L33: the previous call's exact input tokens plus the bytes of the messages added
        since; the first call of a conversation uses the bytes of the whole request. Plus the
        286-token tool-use system prompt when tools are sent (12 §1)."""
        messages = params["messages"]
        previous = self._previous(key, messages)
        if previous is None:
            bound = request_bytes(params)
        else:
            bound = previous.input_tokens + json_bytes(messages[previous.message_count :])
        if params.get("tools"):
            bound += TOOL_USE_SYSTEM_PROMPT_TOKENS
        return bound

    def record(
        self, key: tuple[str, str, str, str], params: Mapping[str, Any], input_tokens: int
    ) -> int:
        """Remember a settled call; returns its turn number in the conversation (1-based)."""
        messages = params["messages"]
        previous = self._previous(key, messages)
        turn = 1 if previous is None else previous.turn + 1
        self._seen[key] = _Seen(
            message_count=len(messages),
            prefix_sha256=self._messages_sha(messages, len(messages)),
            input_tokens=input_tokens,
            turn=turn,
        )
        return turn
