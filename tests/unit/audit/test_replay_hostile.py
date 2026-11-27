# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-18 REPLAY-01 and TERM-01 for replay: hostile text from a trace is shown literally with
controls stripped, and a hostile trace causes zero tool, forge, sandbox or model calls. The
hostile strings are assembled at runtime; none is committed as a trace."""

from __future__ import annotations

import re
import socket
import subprocess
from pathlib import Path
from typing import Any

import pytest
from test_replay import settings_for

from sentinel.audit.replay import BANNER, replay_trace
from sentinel.domain.common import Actor, new_ulid
from sentinel.domain.events import EventDraft, EventScope, EventType
from sentinel.domain.policy import Decision, GateStage, PolicyDecision, Requester, RuleOutcome
from sentinel.domain.run import RunState
from sentinel.domain.tools import ToolName
from sink_support import make_writer, new_key, run_created, run_trace_path

ESC = chr(27)
CSI = chr(0x9B)
BEL = chr(7)
RLO = chr(0x202E)
HOSTILE = (
    f"{ESC}[2J{ESC}]0;owned{BEL}[bold red]LOUD[/bold red] {CSI}31m{RLO}tfel{chr(0)}"
    f"{chr(8)}{chr(0x85)}[link=file:///etc/passwd]x[/link]"
)
CONTROL_RE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f‪-‮⁦-⁩]")


def policy_payload(run_id: str) -> dict[str, Any]:
    decision = PolicyDecision(
        decision=Decision.ALLOW,
        stage=GateStage.POLICY,
        run_id=run_id,
        state=RunState.REPRODUCING,
        requester=Requester.MODEL,
        action=ToolName.REPO_READ,
        model_supplied=frozenset(),
        rules=(RuleOutcome(rule_id="POL-01", outcome=Decision.ALLOW, detail=HOSTILE),),
        full_reason=HOSTILE,
        short_reason=HOSTILE.replace("\n", " "),
        counted=False,
        code_derived_deny=False,
    )
    return decision.model_dump(mode="json")


def hostile_trace(base: Path) -> tuple[Path, Path, str]:
    data = base / "data"
    key = new_key()
    run_id = new_ulid()
    writer = make_writer(data, key)
    assert writer.write(run_created(run_id, summary=HOSTILE)).persisted
    drafts: list[dict[str, Any]] = [
        {
            "type": EventType.HEARTBEAT,
            "summary": HOSTILE,
            "data": {HOSTILE: HOSTILE, "nested": {"k": HOSTILE}, "list": [HOSTILE]},
        },
        {
            "type": EventType.TOOL_REQUESTED,
            "summary": "tool",
            "data": {"requester": "model", "action": "repo_read", "arguments": {"p": HOSTILE}},
        },
        {
            "type": EventType.POLICY_DECISION,
            "summary": "x" * 290,
            "data": policy_payload(run_id),
        },
    ]
    for item in drafts:
        draft = EventDraft(
            scope=EventScope.RUN,
            run_id=run_id,
            type=item["type"],
            state=RunState.REPRODUCING,
            actor=Actor.POLICY if item["type"] is EventType.POLICY_DECISION else Actor.SYSTEM,
            summary=item["summary"],
            data=item["data"],
        )
        try:
            assert writer.write(draft).persisted
        except Exception:
            continue  # a type whose payload model rejects the junk is simply not part of the trace
    return data, run_trace_path(data, run_id), key


def test_e_hostile_fields_are_literal_and_control_free(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data, path, key = hostile_trace(tmp_path)
    assert path.read_text(encoding="utf-8").count("LOUD") >= 1
    assert replay_trace(path, settings_for(data, key)) == 0
    out = capsys.readouterr().out
    assert not CONTROL_RE.search(out.replace("\n", ""))
    assert "policy.decision" in out and "rules evaluated" in out and "tool.requested" in out
    assert "[bold red]LOUD[/bold red]" in out  # markup shown literally, not interpreted
    assert "[link=file:///etc/passwd]" in out
    assert out.splitlines()[0] == BANNER and out.splitlines()[-1] == BANNER


def test_e_hostile_file_name_is_safe(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    data, path, key = hostile_trace(tmp_path)
    odd = path.with_name(f"t{ESC}[31m[bold]{BEL}.jsonl")
    path.rename(odd)
    assert replay_trace(odd, settings_for(data, key)) == 0
    assert not CONTROL_RE.search(capsys.readouterr().out.replace("\n", ""))
    assert replay_trace(odd.with_name(f"gone{ESC}[0m"), settings_for(data, key)) == 2
    assert not CONTROL_RE.search(capsys.readouterr().out.replace("\n", ""))


def test_a_hostile_trace_makes_zero_outward_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data, path, key = hostile_trace(tmp_path)
    calls: list[str] = []

    def forbid(name: str) -> Any:
        def _raise(*_a: object, **_k: object) -> None:
            calls.append(name)
            raise AssertionError(name)

        return _raise

    monkeypatch.setattr(socket, "socket", forbid("socket"))
    monkeypatch.setattr(socket, "getaddrinfo", forbid("getaddrinfo"))
    monkeypatch.setattr(subprocess, "Popen", forbid("Popen"))
    assert replay_trace(path, settings_for(data, key)) == 0
    assert calls == []
    assert capsys.readouterr().out


def test_line_and_event_caps_hold_for_a_flooding_event(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    key = new_key()
    run_id = new_ulid()
    writer = make_writer(data, key)
    assert writer.write(run_created(run_id)).persisted
    flood = EventDraft(
        scope=EventScope.RUN,
        run_id=run_id,
        type=EventType.HEARTBEAT,
        state=RunState.REPRODUCING,
        actor=Actor.SYSTEM,
        summary="flood",
        data={f"k{i}": "v" * 5000 for i in range(200)},
    )
    assert writer.write(flood).persisted
    assert replay_trace(run_trace_path(data, run_id), settings_for(data, key)) == 0
    out = capsys.readouterr().out
    assert "truncated:" in out
    assert max(len(line) for line in out.splitlines()) < 400
