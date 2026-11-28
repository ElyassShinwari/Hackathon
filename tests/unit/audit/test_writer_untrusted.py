# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-INT K (P4-01 call site 10; 16 L-I48): the EventSink applies the entropy detector only to
the `data` keys the event schema marks untrusted (`domain.events.untrusted_fields`), every other
field exactly as before; kill-path events never pay for it (P4-01r L1). And `make_event_sink`
passes the untrusted redactor and the per-run blob cap (P4-04 M6). Real writer, temp data dir,
fakes generated at runtime. Offline."""

from __future__ import annotations

import os
import secrets
import string
from pathlib import Path

from sentinel.domain.actions import ToolName
from sentinel.domain.common import Actor, Requester, new_ulid
from sentinel.domain.events import (
    UNTRUSTED_FIELDS,
    EventDraft,
    EventScope,
    EventType,
    ToolRequestedData,
    WriteStatus,
)
from sentinel.domain.run import RunState
from sentinel.policy import entropy
from sentinel.policy.redactor import Redactor
from sentinel.storage.layout import StorageLayout
from sink_support import heartbeat, make_writer, new_key, read_lines, run_created, run_trace_path
from sink_support import system_event as kill_requested

ALNUM = string.ascii_letters + string.digits
MARKER = "[REDACTED:entropy]"
REPO_TOML = Path(__file__).resolve().parents[3] / "sentinel.toml"


def random_token(n: int = 32) -> str:
    """A random alphanumeric string the entropy detector flags, made at runtime."""
    while True:
        token = "".join(secrets.choice(ALNUM) for _ in range(n))
        if entropy.is_entropy_hit(token):
            return token


class CountingUntrusted:
    """The production untrusted pass (`redact_untrusted`), counting its calls."""

    def __init__(self, redactor: Redactor) -> None:
        self._redactor = redactor
        self.calls = 0

    def __call__(self, text: str) -> str:
        self.calls += 1
        return self._redactor.redact_untrusted(text).text


def _tool_requested(run_id: str, arguments: dict) -> EventDraft:
    data = ToolRequestedData(requester=Requester.MODEL, action=ToolName.REPO_SEARCH,
                             arguments=arguments, tool_use_id="toolu_1")  # fmt: skip
    return EventDraft(scope=EventScope.RUN, run_id=run_id, type=EventType.TOOL_REQUESTED,
                      state=RunState.REPRODUCING, actor=Actor.AGENT,
                      summary="model requested repo_search", data=data.model_dump(mode="json"))  # fmt: skip


def _writer(tmp_path: Path):
    redactor = Redactor([secrets.token_hex(16)])
    untrusted = CountingUntrusted(redactor)
    writer = make_writer(tmp_path / "data", new_key(), redactor=redactor,
                         untrusted_redactor=untrusted)  # fmt: skip
    return writer, untrusted


def test_an_entropy_only_string_in_an_untrusted_field_is_masked(tmp_path: Path) -> None:
    writer, untrusted = _writer(tmp_path)
    try:
        run_id = new_ulid()
        token = random_token()
        assert writer.write(run_created(run_id)).persisted
        assert writer.write(_tool_requested(run_id, {"query": f"find {token} here"})).persisted
        lines = read_lines(run_trace_path(tmp_path / "data", run_id))
        stored = lines[-1]["data"]["arguments"]["query"]
        assert token not in stored and MARKER in stored and stored.startswith("find ")
        assert untrusted.calls >= 1
    finally:
        writer.close()


def test_the_same_string_outside_an_untrusted_field_is_kept(tmp_path: Path) -> None:

    writer, untrusted = _writer(tmp_path)
    try:
        run_id = new_ulid()
        token = random_token()
        assert writer.write(run_created(run_id)).persisted
        before = untrusted.calls
        # `heartbeat` lists no untrusted field: exact values and provider patterns only.
        assert writer.write(heartbeat(run_id, data={"note": f"value {token}"})).persisted
        # The top-level summary is never an untrusted field either.
        assert writer.write(_tool_requested(run_id, {"query": "plain words"}).model_copy(
            update={"summary": f"model requested {token}"})).persisted
        lines = read_lines(run_trace_path(tmp_path / "data", run_id))
        assert lines[1]["data"]["note"] == f"value {token}"
        assert lines[2]["summary"] == f"model requested {token}"
        assert untrusted.calls - before >= 1  # only the tool.requested arguments took the pass
    finally:
        writer.close()


def test_a_registered_value_is_masked_in_every_field_as_before(tmp_path: Path) -> None:

    value = "val" + secrets.token_hex(12)
    redactor = Redactor([value])
    writer = make_writer(tmp_path / "data", new_key(), redactor=redactor,
                         untrusted_redactor=lambda s: redactor.redact_untrusted(s).text)  # fmt: skip
    try:
        run_id = new_ulid()
        assert writer.write(run_created(run_id)).persisted
        assert writer.write(heartbeat(run_id, data={"note": value})).persisted
        assert writer.write(_tool_requested(run_id, {"query": value})).persisted
        text = run_trace_path(tmp_path / "data", run_id).read_text()
        assert value not in text
    finally:
        writer.close()


def test_kill_path_events_never_take_the_untrusted_pass(tmp_path: Path) -> None:
    """P4-01r L1: the kill thread's 200 ms write budget (13 §2 L29) never pays for entropy."""
    writer, untrusted = _writer(tmp_path)
    try:
        token = random_token()
        for _ in range(3):
            assert writer.write(kill_requested(reason=f"stop {token}")).persisted
        assert untrusted.calls == 0
        # The reason is code-built in production; here it keeps its text (no entropy pass).
        system = read_lines(StorageLayout(tmp_path / "data").system_trace_path)
        assert all(token in line["data"]["reason"] for line in system)
    finally:
        writer.close()
    assert not set(UNTRUSTED_FIELDS) & {EventType.KILL_REQUESTED, EventType.KILL_ACKNOWLEDGED,
                                        EventType.KILL_COMPLETED}  # fmt: skip


def test_an_untrusted_redactor_that_fails_refuses_the_event(tmp_path: Path) -> None:

    def broken(text: str) -> str:
        raise RuntimeError("boom")

    writer = make_writer(tmp_path / "data", new_key(), redactor=Redactor([]),
                         untrusted_redactor=broken)  # fmt: skip
    try:
        run_id = new_ulid()
        assert writer.write(run_created(run_id)).persisted
        result = writer.write(_tool_requested(run_id, {"query": "x"}))
        assert not result.persisted and result.error_class == "redaction_failed"
    finally:
        writer.close()


def test_make_event_sink_wires_the_untrusted_pass_and_the_run_blob_cap(tmp_path: Path) -> None:
    from sentinel import wiring
    from sentinel.config import load_settings

    root = tmp_path / "project"
    root.mkdir()
    toml = REPO_TOML.read_text(encoding="utf-8").replace(
        "max_run_blob_bytes = 536870912", "max_run_blob_bytes = 1048576")
    (root / "sentinel.toml").write_text(toml, encoding="utf-8")
    env = root / ".env"
    env.write_text(f"SENTINEL_AUDIT_KEY={secrets.token_hex(32)}\n", encoding="utf-8")
    os.chmod(env, 0o600)
    settings = load_settings(root, environ={"HOME": str(tmp_path / "home")})
    assert settings.audit.max_run_blob_bytes == 1048576
    sink = wiring.make_event_sink(settings)
    try:
        run_id = new_ulid()
        token = random_token()
        assert sink.write(run_created(run_id)).persisted
        assert sink.write(_tool_requested(run_id, {"query": token})).persisted
        assert sink.write(heartbeat(run_id, data={"note": token})).persisted
        lines = read_lines(sink.layout.run_trace_path(run_id))
        assert token not in str(lines[1]["data"]["arguments"])
        assert lines[2]["data"]["note"] == token
        # The per-run cap counts the stored bytes of each run (L-J7): 1 MiB here.
        part = ("a" * (600 * 1024)).encode()
        assert sink.put_blob(part, run_id=run_id).status is WriteStatus.PERSISTED
        over = sink.put_blob(part + b"b", run_id=run_id)  # 1.2 MiB for this run: refused
        assert over.status is WriteStatus.FAILED and over.error_class == "too_large"
        assert sink.put_blob(part + b"c", run_id=new_ulid()).status is WriteStatus.PERSISTED
    finally:
        sink.close()
