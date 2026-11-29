# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P5-06d: the API's opaque block fields in an LLM blob no longer refuse an export.

The lead's export of a live FIXED run was refused (`entropy:high`) on the V6 reviewer's
`llm.response` output blob: since RT-REC-42 it stores every block, and a `thinking` block
carries the API's `signature` (about 1 KB of base64). The fixer's `llm.request` input blob
passes such blocks back in its assistant messages. SENTINEL's own checks now read a same-shape
placeholder for exactly a `thinking` block's `signature` and a `redacted_thinking` block's
`data`, at exactly those positions, only in such a blob of a trace whose keyed verify passed.
gitleaks still reads every byte raw (L268), and a registered value is never masked (RT-REC-22).

Every value is generated at runtime from a fixed seed; no value is printed (CL rule 2)."""

from __future__ import annotations

import base64
import hashlib
import random
import shutil
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from test_export_gate import (
    Fakes,
    World,
    nothing_new,
    recorded_text,
    rules,
    settings_for,
    shown,
)
from test_p506c_publishable_traces import plain_gitleaks_dir

from sentinel.audit import export_gate
from sentinel.audit.export_gate import export_artefact
from sentinel.domain.common import (
    Actor,
    Provenance,
    branch_name,
    canonical_json_bytes,
    new_ulid,
    utc_now,
)
from sentinel.domain.events import (
    EventDraft,
    EventScope,
    EventType,
    LlmRequestData,
    LlmResponseData,
    RunOutcomeData,
    ToolResultData,
)
from sentinel.domain.forge import ForgeKind, PrRecord
from sentinel.domain.llm import LlmCallRequest, Role, StopReason, TokenUsage
from sentinel.domain.run import Outcome, RunState
from sentinel.llm.request import build_params
from sink_support import make_writer, new_key

pytestmark = pytest.mark.skipif(shutil.which("gitleaks") is None, reason="gitleaks not installed")

MODEL = "claude-opus-5-5"
TOOL = {
    "name": "finish_state",
    "description": "Ends the state with a short summary of what was done.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {"summary": {"type": "string"}},
        "required": ["summary"],
        "additionalProperties": False,
    },
}
OUTPUT_FORMAT = {
    "type": "json_schema",
    "schema": {
        "type": "object",
        "properties": {"verdict": {"type": "string", "enum": ["pass", "fail"]}},
        "required": ["verdict"],
        "additionalProperties": False,
    },
}
VERDICT = {"type": "text", "text": '{"findings":[],"verdict":"pass"}'}
THOUGHT = "The patch keeps the booking window check and the new test covers the bug."
#: Alphabets for runtime fakes (no fixed credential-shaped string, CL rule 2).
_B62 = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"
_B32_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
_B32_LOWER = "abcdefghijkmnpqrstuvwxyz23456789"


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def b64(seed: int, size: int = 696) -> str:
    """Random standard base64: 696 bytes are 928 characters, the size of the live signature."""
    return base64.b64encode(random.Random(seed).randbytes(size)).decode("ascii")


def fit(*parts: str) -> str:
    """The parts joined, with `z` (not a hex digit) before the last part so that the length is
    a multiple of 4: strict standard base64 when every part is in its alphabet, so an attack
    value is masked unless a check stops it (P5-06dr: no length artefact)."""
    head, tail = "".join(parts[:-1]), parts[-1]
    return head + "z" * (-(len(head) + len(tail)) % 4) + tail


def wrap(*parts: bytes) -> str:
    """Standard base64 of the joined bytes (strict and canonical by construction)."""
    return base64.b64encode(b"".join(parts)).decode("ascii")


def thinking(signature: Any, text: str = THOUGHT) -> dict[str, Any]:
    return {"type": "thinking", "thinking": text, "signature": signature}


def redacted(data: Any) -> dict[str, Any]:
    return {"type": "redacted_thinking", "data": data}


def tool_use(use_id: str, **extra: Any) -> dict[str, Any]:
    return {"type": "tool_use", "id": use_id, "name": "finish_state",
            "input": {"summary": "done", **extra}}


def tool_result(use_id: str, content: Any = "2 passed") -> dict[str, Any]:
    return {"type": "tool_result", "tool_use_id": use_id, "content": content}


def text(value: Any) -> str:
    """A blob's text as the model client writes it (canonical JSON)."""
    return canonical_json_bytes(value).decode("utf-8")


def v6_request(first: str = "Review this diff against the issue.") -> str:
    """The V6 reviewer's request body, built by the real request builder (tool-less)."""
    request = LlmCallRequest(run_id=new_ulid(), state=RunState.VERIFYING, role=Role.V6A,
                             prompt_id="v6a@1", system="You review a patch.",
                             messages=({"role": "user", "content": first},),
                             output_format=OUTPUT_FORMAT)
    return text(build_params(request, model=MODEL, effort="high", max_tokens=8192))


def fixer_request(history: list[dict[str, Any]], *, system: str = "You fix the bug.",
                  tools: tuple[dict[str, Any], ...] = (TOOL,)) -> str:
    """The fixer's request body with its message history (a tool loop)."""
    request = LlmCallRequest(run_id=new_ulid(), state=RunState.FIXING, role=Role.FIXER,
                             prompt_id="fixer@1", system=system, messages=tuple(history),
                             tools=tools)
    return text(build_params(request, model=MODEL, effort="high", max_tokens=8192))


def history(signature: str, data: str) -> list[dict[str, Any]]:
    """Two fixer turns passed back unchanged (L43): thinking, then redacted thinking."""
    return [
        {"role": "user", "content": "Fix the failing test."},
        {"role": "assistant", "content": [thinking(signature), tool_use("t1")]},
        {"role": "user", "content": [tool_result("t1")]},
        {"role": "assistant", "content": [redacted(data), tool_use("t2")]},
        {"role": "user", "content": [tool_result("t2")]},
    ]


def put(world: World, body: str) -> str:
    writer = make_writer(world.data, world.key)
    try:
        result = writer.put_blob(body.encode("utf-8"))
    finally:
        writer.close()
    assert result.sha256 is not None, result.error_class
    return result.sha256


def llm_call(role: str, state: RunState, input_sha: str | None,
             output_sha: str | None) -> Callable[[str], list[EventDraft]]:
    """One model call's `llm.request` and `llm.response` events, as the gate and the model
    client write them (live provenance)."""

    def make(run_id: str) -> list[EventDraft]:
        request = LlmRequestData(
            role=role, model=MODEL, attempt=1, prompt_id=f"{role}@1",
            prompt_sha256=hashlib.sha256(role.encode()).hexdigest(),
            reservation_usd=Decimal("0.5"), input_blob=input_sha, provenance=Provenance.LIVE)
        response = LlmResponseData(
            role=role, model=MODEL, attempt=1, stop_reason=StopReason.END_TURN,
            usage=TokenUsage(input_tokens=1200, output_tokens=300), usd=Decimal("0.03"),
            output_blob=output_sha, provenance=Provenance.LIVE)
        return [
            EventDraft(scope=EventScope.RUN, run_id=run_id, type=EventType.LLM_REQUEST,
                       state=state, actor=Actor.SYSTEM, summary=f"model call {role} attempt 1",
                       data=request.model_dump(mode="json")),
            EventDraft(scope=EventScope.RUN, run_id=run_id, type=EventType.LLM_RESPONSE,
                       state=state, actor=Actor.AGENT, summary=f"{MODEL} answered: end_turn",
                       data=response.model_dump(mode="json")),
        ]

    return make


def tool_finished(sha: str) -> Callable[[str], list[EventDraft]]:
    def make(run_id: str) -> list[EventDraft]:
        done = ToolResultData(action="run_tests", result_class="ok", summary="done",
                              duration_ms=1, output_blob=sha)
        return [EventDraft(scope=EventScope.RUN, run_id=run_id, type=EventType.TOOL_FINISHED,
                           state=RunState.FIXING, actor=Actor.SYSTEM, summary="tool finished",
                           data=done.model_dump(mode="json"))]

    return make


def fixed_trace(
    world: World,
    *,
    request: str | None = None,
    response: str | None = None,
    role: str = "v6a",
    state: RunState = RunState.VERIFYING,
    tool_output: str | None = None,
) -> tuple[Path, str]:
    """A FIXED-shaped live trace (as `test_export_gate.fixed_trace_with_manager_events`):
    run.created, a heartbeat with the repo ID, one model call with its input and output blobs
    (and, if given, a tool's output blob), the FIXED outcome, the closing event and the PR
    record that anchors the chain head."""
    input_sha = None if request is None else put(world, request)
    output_sha = None if response is None else put(world, response)
    tool_sha = None if tool_output is None else put(world, tool_output)
    call = llm_call(role, state, input_sha, output_sha)
    outcome = EventDraft(scope=EventScope.RUN, run_id=new_ulid(), type=EventType.RUN_OUTCOME,
                         state=RunState.ENDED, actor=Actor.SYSTEM, summary="outcome",
                         data=RunOutcomeData(outcome=Outcome.FIXED).model_dump(mode="json"))

    def events(run_id: str) -> list[EventDraft]:
        tools = tool_finished(tool_sha)(run_id) if tool_sha is not None else []
        return [*tools, *call(run_id), outcome]

    path, run_id, writer = world.trace(extra_for=events, close=Outcome.FIXED)
    head = writer.head(EventScope.RUN, run_id)
    writer.close()
    work_item = new_ulid()
    record = PrRecord(forge=ForgeKind.LOCAL, work_item_id=work_item, run_id=run_id,
                      repo_id="roombook-s01", branch=branch_name(work_item), base_branch="main",
                      commit_id="a" * 40, tree_id="b" * 40, chain_head=head,
                      evidence_summary=(), external_ref="prs/x.json", created_at=utc_now())
    folder = world.data / "prs" / "roombook-s01"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{work_item}.json").write_text(record.model_dump_json())
    return path, run_id


def own_rules(body: str) -> set[str]:
    """SENTINEL's own checks over a text, unmasked (the control: what refused before)."""
    return {rule for rule, _line in export_gate._own_scan(  # noqa: SLF001
        body, export_gate._Lines(body), [])}  # noqa: SLF001


def export(world: World, path: Path, run_id: str) -> Any:
    return world.export(path, f"traces/{run_id}.jsonl")


# --- the live finding: a V6 output blob ------------------------------------------------------------


def test_a_fixed_trace_whose_v6_output_blob_holds_a_thinking_signature_exports(
    world: World,
) -> None:
    signature = b64(1)
    output = text([thinking(signature), VERDICT])
    assert own_rules(output) == {"entropy:high"}  # what refused the live export
    path, run_id = fixed_trace(world, request=v6_request(), response=output)
    verdict = export(world, path, run_id)
    assert verdict.allowed, verdict.findings
    # The committed blob is the stored one, byte for byte: nothing is masked on disk.
    sha = hashlib.sha256(output.encode()).hexdigest()
    exported = world.repo / "traces" / "blobs" / sha[:2] / sha
    assert exported.read_text("utf-8") == output
    # What CI runs on the committed tree finds nothing either (L268).
    assert plain_gitleaks_dir(world.repo / "traces") == []


def test_a_redacted_thinking_data_exports(world: World) -> None:
    output = text([redacted(b64(2, 1500)), thinking(b64(3)), VERDICT])
    assert own_rules(output) == {"entropy:high"}
    path, run_id = fixed_trace(world, request=v6_request(), response=output)
    verdict = export(world, path, run_id)
    assert verdict.allowed, verdict.findings


# --- the extension: the fixer's input blob passes thinking back ------------------------------------


def test_an_input_blob_with_a_history_thinking_signature_exports(world: World) -> None:
    body = fixer_request(history(b64(4, 696), b64(5, 900)))
    assert own_rules(body) == {"entropy:high"}
    output = text([thinking(b64(6)), tool_use("t3")])
    path, run_id = fixed_trace(world, request=body, response=output, role="fixer",
                               state=RunState.FIXING)
    verdict = export(world, path, run_id)
    assert verdict.allowed, verdict.findings


def test_a_high_entropy_signature_in_a_user_message_or_a_tool_result_still_refuses(
    tmp_path: Path,
) -> None:
    """Only an assistant message's own blocks: a `thinking`-shaped block or a `signature` key
    anywhere else in the request body is scanned as before."""
    sig = b64(7)
    good = history(b64(8), b64(9))
    cases = {
        "user-thinking": [*good, {"role": "user", "content": [thinking(sig)]}],
        "tool-result-list": [*good[:-1], {"role": "user", "content": [
            tool_result("t2", [{"type": "text", "text": "ok"}, thinking(sig)])]}],
        "tool-result-key": [*good[:-1], {"role": "user", "content": [
            {**tool_result("t2"), "signature": sig}]}],
        "tool-use-input": [*good[:3], {"role": "assistant", "content": [
            redacted(b64(9)), tool_use("t2", signature=sig)]}, good[4]],
        "assistant-text-block": [*good[:3], {"role": "assistant", "content": [
            {"type": "text", "text": "x", "signature": sig}, tool_use("t2")]}, good[4]],
    }
    bodies = {name: fixer_request(messages) for name, messages in cases.items()}
    bodies["system-prompt"] = fixer_request(good, system="Context: " + text([thinking(sig)]))
    bodies["tool-schema"] = fixer_request(good, tools=({**TOOL, "input_schema": {
        **TOOL["input_schema"], "properties": {"summary": {"type": "string",
                                                            "description": sig}}}},))
    for n, (name, body) in enumerate(bodies.items()):
        # P5-06dr LOW-5: the body's own history is masked, so the refusal is the off-position
        # value's, not a history signature's.
        out, _flagged = masked(body, request=True)
        assert b64(8) not in out and sig in out, name
        world = World(tmp_path / f"case-{n}")
        path, run_id = fixed_trace(world, request=body, response=text([VERDICT]),
                                   role="fixer", state=RunState.FIXING)
        verdict = export(world, path, run_id)
        assert not verdict.allowed and "entropy:high" in rules(verdict), name
        assert nothing_new(world), name


def test_a_request_body_of_another_shape_is_not_masked(tmp_path: Path) -> None:
    """A body with a key the request builder never writes, a message with another key or role,
    or a content item that is not a block: nothing in it is masked."""
    good = fixer_request(history(b64(10), b64(11)))
    assert b64(10) not in masked(good, request=True)[0]  # the control: this body is masked
    doc = export_gate.strict_loads(good, max_depth=64)
    variants = [
        {**doc, "metadata": {"user_id": "x"}},
        {key: value for key, value in doc.items() if key != "model"},
        {**doc, "messages": [*doc["messages"][:-1], {**doc["messages"][-1], "name": "x"}]},
        {**doc, "messages": [*doc["messages"], {"role": "system", "content": "x"}]},
        {**doc, "messages": [*doc["messages"], {"role": "assistant", "content": ["x"]}]},
    ]
    for n, variant in enumerate(variants):
        assert masked(text(variant), request=True) == (text(variant), []), n  # LOW-5
        world = World(tmp_path / f"case-{n}")
        path, run_id = fixed_trace(world, request=text(variant), response=text([VERDICT]),
                                   role="fixer", state=RunState.FIXING)
        verdict = export(world, path, run_id)
        assert not verdict.allowed and "entropy:high" in rules(verdict), n


# --- the thinking text and every other position are scanned as before -----------------------------


def test_a_secret_in_the_thinking_text_still_refuses(tmp_path: Path) -> None:
    value = Fakes(12).value()
    fakes = Fakes(13)
    cases = {
        "provider:github_token": fakes.provider(),
        "entropy:high": fakes.random_token(),
        "value:registered": value,
    }
    for n, (rule, secret) in enumerate(cases.items()):
        world = World(tmp_path / f"case-{n}", [value])
        output = text([thinking(b64(14), f"I will use {secret} for the call."), VERDICT])
        history_body = fixer_request(history(b64(15), b64(16)) + [
            {"role": "assistant", "content": [thinking(b64(17), f"Note {secret}."),
                                              tool_use("t3")]}])
        for body, response in ((v6_request(), output), (history_body, text([VERDICT]))):
            path, run_id = fixed_trace(world, request=body, response=response)
            verdict = export(world, path, run_id)
            assert not verdict.allowed and rule in rules(verdict), rule
            assert secret not in shown(verdict) and secret not in recorded_text(world)
        assert nothing_new(world), rule


def test_a_registered_value_in_the_signature_refuses(tmp_path: Path) -> None:
    """RT-REC-22: a value that holds a registered value, plain or encoded, is never masked."""
    value = Fakes(18).value()  # upper, lower and digits: inside base64 it stays base64
    rng = random.Random(19)
    wrapped = wrap(rng.randbytes(4), value.encode(), rng.randbytes(7)).rstrip("=")
    sig = b64(20)
    cases = {  # each strict standard base64 (`fit`), so only RT-REC-22 keeps it unmasked
        "whole": fit(value, ""),
        "inside": fit(sig[:400], value, sig[400:]),
        "base64": fit(sig[:400], wrapped, sig[400:]),
        "hex": fit(sig[:400], value.encode().hex(), sig[400:]),
        "upper-hex": fit(sig[:400], value.encode().hex().upper(), sig[400:]),
        "decoded": wrap(rng.randbytes(300), value.encode(), rng.randbytes(300)),
        "decoded-hex": wrap(rng.randbytes(300), value.encode().hex().encode(), rng.randbytes(9)),
        "double-base64": wrap(wrap(rng.randbytes(30), value.encode()).encode()),
    }
    assert all(export_gate._strict_base64(v) for v in cases.values())  # noqa: SLF001
    for n, (name, signature) in enumerate(cases.items()):
        world = World(tmp_path / f"case-{n}", [value])
        for request, response in (
            (v6_request(), text([thinking(signature), VERDICT])),
            (fixer_request(history(signature, b64(21))), text([VERDICT])),
            (v6_request(), text([redacted(signature), VERDICT])),
        ):
            path, run_id = fixed_trace(world, request=request, response=response)
            verdict = export(world, path, run_id)
            assert not verdict.allowed, name
            assert "value:registered-at-masked-position" in rules(verdict), name
            assert value not in shown(verdict) and value not in recorded_text(world), name
        assert nothing_new(world), name


def test_a_registered_hex_split_between_the_signature_and_the_thinking_text_refuses(
    tmp_path: Path,
) -> None:
    """In the hex view a signature's last hex digits and the thinking text's first ones are
    adjacent (`","thinking":"` holds none): the raw blob's hex view is read too."""
    value = Fakes(22).value()
    hexed = value.encode().hex()
    signature = fit(b64(23)[:600], hexed[:20])  # strict base64 that ends with the first half
    assert export_gate._strict_base64(signature)  # noqa: SLF001
    tails = {
        "plain": hexed[20:] + " is the token.",
        # P5-06dr LOW-1: the second half percent-encoded; only a later decode round joins it.
        "percent": "".join(f"%{ord(c):02X}" for c in hexed[20:]) + " end",
    }
    for name, tail in tails.items():
        world = World(tmp_path / name, [value])
        output = text([thinking(signature, tail), VERDICT])
        assert hexed not in output
        path, run_id = fixed_trace(world, request=v6_request(), response=output)
        verdict = export(world, path, run_id)
        assert not verdict.allowed and "value:hex" in rules(verdict), name
        assert "value:registered-at-masked-position" not in rules(verdict), name  # not in it
        assert nothing_new(world), name


def test_a_provider_token_in_the_signature_is_not_masked_and_gitleaks_reads_it_raw(
    tmp_path: Path,
) -> None:
    fakes = Fakes(24)
    rng = random.Random(24)
    # A shape with `_` or `-` is not standard base64 (P5-06dr LOW-2): never masked, so
    # SENTINEL's own check names it, or gitleaks for a shape SENTINEL has no pattern for.
    for expected, token in (("provider:github_token", fakes.provider()),
                            ("gitleaks:", fakes.gitleaks_only())):
        assert export_gate._strict_base64(token) is None  # noqa: SLF001
        world = World(tmp_path / expected.replace(":", "-"))
        path, run_id = fixed_trace(world, request=v6_request(),
                                   response=text([thinking(token), VERDICT]))
        verdict = export(world, path, run_id)
        assert not verdict.allowed, expected
        assert any(rule.startswith(expected) for rule in rules(verdict)), expected
    # A gitleaks-only shape that is strict base64 (Alibaba's key ID) is masked in SENTINEL's
    # own checks; the raw gitleaks pass (L268) still reads the committed bytes and refuses.
    world = World(tmp_path / "masked-gitleaks-only")
    token = "LT" + "AI" + "".join(rng.choice(_B32_LOWER) for _ in range(20))
    raw = export_gate._strict_base64(token)  # noqa: SLF001
    assert raw and not export_gate._opaque_hits(token, raw.decode("latin-1"))  # noqa: SLF001
    path, run_id = fixed_trace(world, request=v6_request(),
                               response=text([thinking(token), VERDICT]))
    verdict = export(world, path, run_id)
    assert not verdict.allowed
    assert rules(verdict) and all(rule.startswith("gitleaks:") for rule in rules(verdict))
    assert token not in shown(verdict) and token not in recorded_text(world)
    assert nothing_new(world)


def test_a_secret_in_the_decoded_bytes_or_a_key_without_a_boundary_refuses(
    tmp_path: Path,
) -> None:
    """P5-06dr LOW-2, LOW-3: the value is decoded and the provider patterns (also without their
    boundary lookaround), private-key armour and the entropy rule read the bytes; a provider
    shape next to a letter inside the base64 is found too. Each value is strict base64."""
    fakes = Fakes(25)
    rng = random.Random(25)
    gh, token = fakes.provider(), fakes.random_token()
    anthropic = "sk-" + "ant-" + "api03-" + "".join(rng.choice(_B62) for _ in range(90))
    aws = "AK" + "IA" + "".join(rng.choice(_B32_UPPER) for _ in range(16))
    gcp = "AI" + "za" + "".join(rng.choice(_B62) for _ in range(35))
    armour = ("-----BEGIN " + "RSA PRIVATE" + " KEY-----\n").encode()
    sig = b64(26)
    cases = {
        "provider:github_token": wrap(rng.randbytes(300), gh.encode(), rng.randbytes(300)),
        "provider:anthropic_key": wrap(rng.randbytes(301), anthropic.encode(), rng.randbytes(2)),
        "provider:private_key": wrap(rng.randbytes(64), armour, rng.randbytes(64)),
        "entropy:high": wrap(rng.randbytes(300), token.encode(), rng.randbytes(300)),
        "provider:aws_key": fit(sig[:400], "Q", aws, "Q" + sig[400:]),
        "provider:gcp_key": fit(sig[:400], "Q", gcp, "Q" + sig[400:]),
    }
    raw_sig = export_gate._strict_base64(sig)  # noqa: SLF001
    assert raw_sig and export_gate._opaque_hits(sig, raw_sig.decode("latin-1")) == []  # noqa: SLF001
    for n, (rule, value) in enumerate(cases.items()):
        raw = export_gate._strict_base64(value)  # noqa: SLF001
        assert raw and rule in export_gate._opaque_hits(value, raw.decode("latin-1")), rule  # noqa: SLF001
        for content in ([thinking(value), VERDICT], [redacted(value), VERDICT]):
            world = World(tmp_path / f"case-{n}-{content[0]['type']}")
            path, run_id = fixed_trace(world, request=v6_request(), response=text(content))
            verdict = export(world, path, run_id)
            assert not verdict.allowed and rule in rules(verdict), rule
            assert nothing_new(world), rule
    # The same checks in the fixer's history (an input blob).
    world = World(tmp_path / "history")
    path, run_id = fixed_trace(world, request=fixer_request(history(
        cases["provider:github_token"], b64(27))), response=text([VERDICT]), role="fixer",
        state=RunState.FIXING)
    assert "provider:github_token" in rules(export(world, path, run_id))


def test_only_strict_canonical_standard_base64_is_masked(tmp_path: Path) -> None:
    """P5-06dr LOW-2: the URL-safe alphabet, a length that is not a multiple of 4, padding in
    the middle and nonzero padding bits are never masked; padded values are."""
    sig = b64(28)
    padded = {"one": b64(29, 698), "two": b64(30, 697)}
    assert padded["one"].endswith("=") and padded["two"].endswith("==")
    for name, value in padded.items():
        world = World(tmp_path / f"padded-{name}")
        path, run_id = fixed_trace(world, request=v6_request(),
                                   response=text([thinking(value), VERDICT]))
        verdict = export(world, path, run_id)
        assert verdict.allowed, (name, verdict.findings)
    last = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    bits = padded["two"][:-3] + last[(last.index(padded["two"][-3]) ^ 1)] + "=="
    loose = {
        "urlsafe": sig.replace("+", "-").replace("/", "_"),
        "length": sig[:-1],
        "inner-padding": sig[:400] + "==" + sig[402:],
        "padding-bits": bits,
    }
    assert sig != loose["urlsafe"] and base64.b64decode(bits) == base64.b64decode(padded["two"])
    for name, value in loose.items():
        assert export_gate._strict_base64(value) is None, name  # noqa: SLF001
        world = World(tmp_path / name)
        path, run_id = fixed_trace(world, request=v6_request(),
                                   response=text([thinking(value), VERDICT]))
        verdict = export(world, path, run_id)
        assert not verdict.allowed and "entropy:high" in rules(verdict), name


def test_a_high_entropy_value_off_the_exact_position_still_refuses(tmp_path: Path) -> None:
    sig = b64(25)
    blocks = {
        "text-block-signature": [{"type": "text", "text": "ok", "signature": sig}],
        "thinking-extra-key": [{**thinking(b64(26)), "citations": sig}],
        "thinking-extra-key-same": [{**thinking(sig), "note": "x"}],
        "redacted-under-signature": [{"type": "redacted_thinking", "signature": sig}],
        "thinking-under-data": [{"type": "thinking", "thinking": "x", "data": sig}],
        "thinking-text-is-base64": [thinking(b64(27), sig)],
        "nested-thinking": [tool_use("t1", block=thinking(sig))],
        "tool-use-signature": [tool_use("t1", signature=sig)],
        "not-base64": [thinking(sig[:300] + "​" + sig[300:])],
        "percent": [thinking(sig[:300] + "%41" + sig[300:])],
        "not-a-string": [thinking([sig])],
    }
    for n, (name, content) in enumerate(blocks.items()):
        world = World(tmp_path / f"case-{n}")
        path, run_id = fixed_trace(world, request=v6_request(), response=text([*content,
                                                                              VERDICT]))
        verdict = export(world, path, run_id)
        assert not verdict.allowed and "entropy:high" in rules(verdict), name
        assert nothing_new(world), name


def test_the_same_blocks_in_any_other_blob_still_refuse(tmp_path: Path) -> None:
    """Only an `llm.response` output blob or an `llm.request` input blob, each in its own
    shape, of a trace whose keyed verify passed."""
    output = text([thinking(b64(28)), VERDICT])
    body = fixer_request(history(b64(29), b64(30)))
    # A tool's output blob holding exactly the model's output blocks.
    world = World(tmp_path / "tool")
    path, run_id = fixed_trace(world, request=v6_request(), response=text([VERDICT]),
                               tool_output=output)
    assert "entropy:high" in rules(export(world, path, run_id))
    # The block list as an input blob, and the request body as an output blob.
    world = World(tmp_path / "swapped")
    path, run_id = fixed_trace(world, request=output, response=body)
    assert "entropy:high" in rules(export(world, path, run_id))
    # A trace that does not verify under the key proves nothing: refused, the field scanned.
    world = World(tmp_path / "unverified")
    path, run_id = fixed_trace(world, request=v6_request(), response=output)
    other = settings_for(world.data, new_key())
    sink = make_writer(world.base / "other-data", new_key())
    try:
        verdict = export_artefact(other, path, world.repo / f"traces/{run_id}.jsonl",
                                  repo_root=world.repo, source_data_dir=world.data, events=sink)
    finally:
        sink.close()
    assert not verdict.allowed and "entropy:high" in rules(verdict)
    assert rules(verdict) & {"trace:keyed-verify-failed", "trace:keyed-verify-not-checked"}
    # A plain file (not a blob) with the same bytes.
    world = World(tmp_path / "file")
    verdict = world.export(world.file(output, "out.json"), "traces/out.json")
    assert not verdict.allowed and "entropy:high" in rules(verdict)


# --- the mask itself --------------------------------------------------------------------------------


def masked(body: str, *, request: bool = False, response: bool = False,
           registered: tuple[str, ...] = ()) -> tuple[str, list[int]]:
    flagged: list[int] = []
    out = export_gate._opaque_placeholder_text(  # noqa: SLF001
        body, request=request, response=response, registered=registered, flagged=flagged)
    return out, flagged


def test_the_placeholder_replaces_exactly_the_two_fields_and_keeps_their_length() -> None:
    sig, data = b64(31), b64(32, 900)
    output = text([redacted(data), thinking(sig), tool_use("t1", signature=sig), VERDICT])
    out, flagged = masked(output, response=True)
    assert flagged == []
    assert out == text([redacted("0" * len(data)), thinking("0" * len(sig)),
                        tool_use("t1", signature=sig), VERDICT])
    assert len(out) == len(output)
    body = fixer_request(history(sig, data))
    out, flagged = masked(body, request=True)
    assert out == fixer_request(history("0" * len(sig), "0" * len(data))) and flagged == []
    # Each shape only at its own event: an output list read as a request, and back.
    assert masked(output, request=True) == (output, [])
    assert masked(body, response=True) == (body, [])
    # Not exactly the canonical JSON (spaces, a trailing newline, a duplicate key): as it is.
    for loose in (output.replace(",", ", "), output + "\n",
                  output.replace('"type":"thinking"', '"type":"thinking","type":"thinking"')):
        assert masked(loose, response=True) == (loose, [])
    # A registered value in the field, plain or in its hex view: never masked, and flagged.
    single = text([thinking(sig), VERDICT])
    in_hex_view = export_gate._hex_view(sig)[10:40]  # noqa: SLF001
    assert in_hex_view not in sig.lower()  # only the hex view holds it
    for needle in (sig[100:140].lower(), in_hex_view):
        assert masked(single, response=True, registered=(needle,)) == (single, [1])


def test_the_request_keys_cover_what_the_request_builder_writes() -> None:
    """The gate's request-body shape is `build_params`' keys: a key added there and not here
    stops the mask (fail closed) and fails this test."""
    for body in (v6_request(), fixer_request(history(b64(33), b64(34)))):
        keys = set(export_gate.strict_loads(body, max_depth=64))
        assert export_gate._REQUEST_REQUIRED_KEYS <= keys <= export_gate._REQUEST_KEYS  # noqa: SLF001
