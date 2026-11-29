# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""RT-REC-42: the `llm.response` output blob is the exact model output (04 §9; 16 L-J7).

Every content block the model returned is recorded, in order, with no stop-reason filter; the
filter (12 §4; 03 §5) applies only to what the client returns, so a refusal's partial output and
a `tool_use` block cut by `max_tokens` are recorded and never returned. The blob goes through the
writer's redaction like every blob: the last tests use the production writer and redactor
(`wiring.make_event_sink`) with secrets generated at runtime (05 §1 rule 7).

Offline: the scripted model only (05 §1 rule 3).
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import string
from pathlib import Path
from typing import Any

import pytest
from llm_fakes import (
    CONFIG_FILE,
    FakeGate,
    MemoryStateStore,
    RecordingSink,
    make_ledger,
    make_request,
    make_settings,
)

from sentinel import wiring
from sentinel.audit.blobs import read_blob
from sentinel.config import LlmSettings, load_settings
from sentinel.domain.common import new_ulid
from sentinel.domain.events import EventScope, EventType
from sentinel.domain.llm import ErrorClass, Role, StopReason
from sentinel.domain.run import CancellationToken
from sentinel.llm.client import ModelClient
from sentinel.llm.scripted import ScriptedModel, ScriptedTurn
from sink_support import run_created

pytestmark = pytest.mark.asyncio

TEXT = ({"type": "text", "text": "Done."},)
CUT = (
    {"type": "text", "text": "calling tools"},
    {"type": "server_tool_use", "id": "srvtoolu_01", "name": "web_search", "input": {"q": "x"}},
    {"type": "tool_use", "id": "toolu_01", "name": "finish_state", "input": {"summary": "x"}},
)
INCOMPLETE = ["max_tokens", "model_context_window_exceeded", "pause_turn"]
EXECUTABLE = {"tool_use", "server_tool_use"}


async def _no_sleep(_seconds: float) -> None:
    return None


def _client(settings: Any, sink: Any, adapter: Any) -> tuple[ModelClient, str, CancellationToken]:
    store = MemoryStateStore()
    ledger = make_ledger(settings, store, sink)
    token = CancellationToken()
    caps = settings.profile("judge")
    run_id = new_ulid()
    ledger.register_run(run_id, run_usd=caps.run_usd, day_usd=caps.day_usd)
    client = ModelClient(
        profile=caps,
        llm_settings=LlmSettings(max_retries=0, backoff_initial_s=0.001, backoff_max_s=0.002),
        adapter=adapter,
        gate=FakeGate(ledger, sink, token=token),
        budget=ledger,
        sink=sink,
        sleep=_no_sleep,
    )
    return client, run_id, token


async def _call(client: ModelClient, run_id: str, token: CancellationToken) -> Any:
    request = make_request(Role.FIXER, run_id=run_id)
    return await asyncio.wait_for(client.call(request, cancel=token), timeout=30)


def _stored(sink: RecordingSink) -> list[list[dict[str, Any]]]:
    return [
        json.loads(sink.blobs[response.output_blob])
        for response in sink.payloads(EventType.LLM_RESPONSE)
    ]


# --- What is recorded and what is returned (RecordingSink) --------------------------------------


@pytest.mark.parametrize("stop", INCOMPLETE)
async def test_a_cut_tool_call_is_recorded_whole_and_never_returned(
    tmp_path: Path, stop: str
) -> None:
    sink = RecordingSink()
    client, run_id, token = _client(
        make_settings(tmp_path), sink, ScriptedModel([ScriptedTurn(content=CUT, stop_reason=stop)])
    )
    result = await _call(client, run_id, token)
    assert result.error_class is None and result.stop_reason is StopReason(stop)
    assert result.content == CUT[:1]  # unchanged for the caller: no executable block (03 §5)
    assert not any(block["type"] in EXECUTABLE for block in result.content)
    assert _stored(sink) == [list(CUT)]  # every block, in the order the model sent them


async def test_a_refused_fallback_records_both_partial_outputs_and_returns_none(
    tmp_path: Path,
) -> None:
    first = ({"type": "text", "text": "partial one"}, CUT[2])
    second = ({"type": "text", "text": "partial two"},)
    sink = RecordingSink()
    adapter = ScriptedModel(
        [
            ScriptedTurn(content=first, stop_reason="refusal", refusal_category="bio"),
            ScriptedTurn(content=second, stop_reason="refusal", refusal_category="bio"),
        ]
    )
    client, run_id, token = _client(make_settings(tmp_path), sink, adapter)
    result = await _call(client, run_id, token)
    assert result.stop_reason is StopReason.REFUSAL and result.fallback_used
    assert result.content == () and result.attempts == 2  # unchanged for the caller (12 §4)
    assert _stored(sink) == [list(first), list(second)]
    assert result.output_blob == sink.payloads(EventType.LLM_RESPONSE)[-1].output_blob


@pytest.mark.parametrize(
    ("content", "stop"), [(TEXT, "end_turn"), (CUT, "tool_use"), (TEXT, "stop_sequence")]
)
async def test_a_complete_answer_blob_is_the_returned_content(
    tmp_path: Path, content: tuple[dict[str, Any], ...], stop: str
) -> None:
    # A complete answer is returned whole, so its blob bytes are what they were before.
    sink = RecordingSink()
    adapter = ScriptedModel([ScriptedTurn(content=content, stop_reason=stop)])
    client, run_id, token = _client(make_settings(tmp_path), sink, adapter)
    result = await _call(client, run_id, token)
    assert result.error_class is None and result.content == content
    assert _stored(sink) == [list(result.content)]


class _Unrecordable(ScriptedModel):
    """Answers with a content block that has no JSON form (no SDK block could)."""

    async def send(self, params: Any, *, cancel: Any, timeout_seconds: float) -> Any:
        message = await super().send(params, cancel=cancel, timeout_seconds=timeout_seconds)
        message.content = [object()]
        return message


async def test_a_refusal_whose_output_cannot_be_recorded_fails_closed(tmp_path: Path) -> None:
    # A refusal's blob used to be `[]` and always storable; now it holds the output, so a block
    # with no JSON form (no SDK block lacks one) means the exact output is not in the audit:
    # PERMANENT, nothing returned, no fallback (the client's rule for an unstored blob, L-J7);
    # the billed attempt still gets its `llm.attempt` event (L36).
    sink = RecordingSink()
    adapter = _Unrecordable([ScriptedTurn(stop_reason="refusal"), ScriptedTurn(content=TEXT)])
    client, run_id, token = _client(make_settings(tmp_path), sink, adapter)
    result = await _call(client, run_id, token)
    assert result.error_class is ErrorClass.PERMANENT and result.content == ()
    assert sink.payloads(EventType.LLM_RESPONSE) == [] and sink.blobs == {}
    (attempt,) = sink.payloads(EventType.LLM_ATTEMPT)
    assert attempt.outcome == "error" and attempt.error_class is ErrorClass.PERMANENT
    assert adapter.remaining == 1  # the fallback was never sent


# --- The production writer redacts the recorded output (wiring.make_event_sink) ----------------


def _provider_token() -> str:
    """A provider-shaped fake, built at runtime from fragments (05 §1 rule 7)."""
    alphabet = string.ascii_letters + string.digits
    return "gh" + "p_" + "".join(secrets.choice(alphabet) for _ in range(36))


def _production(tmp_path: Path) -> tuple[Any, Any, str]:
    """Settings whose `.env` (in the temporary project only) holds a runtime audit key and a
    runtime secret, and the writer `make_event_sink` builds from them."""
    home = tmp_path / "home"
    home.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    value = secrets.token_urlsafe(24)
    env = project / ".env"
    env.write_text(
        f"SENTINEL_AUDIT_KEY={secrets.token_hex(32)}\nSERVICE_SECRET_FOR_TEST={value}\n",
        encoding="utf-8",
    )
    os.chmod(env, 0o600)
    settings = load_settings(
        project,
        config_file=CONFIG_FILE,
        environ={
            "HOME": str(home),
            "XDG_STATE_HOME": str(tmp_path / "xdg-state"),
            "XDG_CACHE_HOME": str(tmp_path / "xdg-cache"),
        },
    )
    return settings, wiring.make_event_sink(settings), value


def _persisted_bytes(settings: Any) -> bytes:
    """Every byte under the data directory: traces, blobs, SQLite and its journal."""
    return b"".join(
        path.read_bytes() for path in sorted(Path(settings.data_dir).rglob("*")) if path.is_file()
    )


@pytest.mark.parametrize("case", ["refusal", "cut_tool_use"])
async def test_a_secret_in_unreturned_output_is_masked_in_the_stored_blob(
    tmp_path: Path, case: str
) -> None:
    settings, sink, value = _production(tmp_path)
    token_like = _provider_token()
    if case == "refusal":
        content = ({"type": "text", "text": f"partial: {value} and {token_like}"},)
        turns = [ScriptedTurn(content=content, stop_reason="refusal", refusal_category="bio")] * 2
    else:
        tool_input = {"summary": f"use {value}", "nested": [{"key": token_like}]}
        content = (
            {"type": "text", "text": "calling a tool"},
            {"type": "tool_use", "id": "toolu_01", "name": "finish_state", "input": tool_input},
        )
        turns = [ScriptedTurn(content=content, stop_reason="max_tokens")]
    client, run_id, token = _client(settings, sink, ScriptedModel(turns))
    assert sink.write(run_created(run_id)).persisted
    try:
        result = await _call(client, run_id, token)
        # The caller gets what it got before: nothing of a refusal, no cut tool call.
        assert result.error_class is None
        assert result.content == (() if case == "refusal" else content[:1])
        responses = [
            event
            for event in wiring.open_trace_reader(settings).events_since(
                EventScope.RUN, run_id, 0, 1000
            )
            if event.type is EventType.LLM_RESPONSE
        ]
        assert responses
        for event in responses:
            stored = read_blob(sink.layout, event.data["output_blob"]).decode("utf-8")
            blocks = json.loads(stored)
            # Every block is recorded (the structure survives the masking) ...
            assert [block["type"] for block in blocks] == [block["type"] for block in content]
            # ... and the writer masked both secrets in it, as in every blob.
            assert value not in stored and token_like not in stored
            assert stored.count("[REDACTED:") >= 2
        persisted = _persisted_bytes(settings)
        assert value.encode() not in persisted and token_like.encode() not in persisted
    finally:
        sink.close()
