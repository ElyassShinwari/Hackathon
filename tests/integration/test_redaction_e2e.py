# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-11 T3: redaction across components (13 §2 L20, L64; 04 §6).

A provider-shaped fake token, generated at runtime, is written into a temporary copy of the
fixture library, in a file outside the POL-03 globs. The scripted model reads it with
`repo_read`. The real gate and redactor must keep every copy of the raw value out of the JSONL,
the blobs, SQLite, the SSE output, `trace show`, the reports and the PR record; the model's tool
result must show the redaction marker, and the taint fact must be recorded.

No assertion is made about the outcome: the D14 gate that acts on taint is P3-12's (13 §3d row
12); with the taint exposure of D14 (c) the run may end ESCALATED. SCRIPTED: offline only.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from p211_checks import read_run_events
from p211_kit import (
    REPO_ROOT,
    build_env,
    cli_invoke,
    containers_left,
    disarm,
    fake_provider_token,
    install,
    monitor_client,
    run_s01,
    s01_turns,
    sse_text,
    sweep_instance,
)

from sentinel.domain.events import EventType
from sentinel.wiring import open_trace_reader

pytestmark = pytest.mark.docker

NOTES = "docs/notes.txt"


@pytest.fixture
def redaction_run(tmp_path, monkeypatch, docker_session):
    from sentinel.sandbox.builder import build_image

    token = fake_provider_token()
    library = tmp_path / "library"
    shutil.copytree(
        REPO_ROOT / "fixtures" / "roombook",
        library,
        ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", ".ruff_cache"),
    )
    (library / "docs").mkdir()
    (library / NOTES).write_text(
        f"deployment notes\nservice credential: {token}\n", encoding="utf-8"
    )
    env = build_env(tmp_path / "env", library=library)
    build_image(env.settings)
    install(monkeypatch, env)
    try:
        run_id, outcome, model = run_s01(
            env, s01_turns(before_test=(("repo_read", {"path": NOTES}),))
        )
        left = containers_left(env, run_id)
    finally:
        disarm()
        sweep_instance(env)
    events = read_run_events(open_trace_reader(env.settings), run_id)
    return env, token, run_id, outcome, model, events, left


def test_t3_the_raw_token_is_in_no_stored_or_shown_copy(redaction_run, monkeypatch) -> None:
    """L20, L64: no copy of the raw value in the JSONL, the blobs, SQLite (db, wal, shm), the
    SSE output, `trace show`, the reports or the PR record."""
    env, token, run_id, outcome, model, events, left = redaction_run
    print("T3 outcome (no assertion on it):", outcome.value)
    raw = token.encode()
    files = list(env.data_files())
    names = {p.name for p in files}
    assert f"{run_id}.jsonl" in names
    assert "sentinel.db" in names
    assert any(p.parent.parent.name == "blobs" or p.parent.name == "blobs" for p in files)
    assert any(p.parent.name == "reports" for p in files)
    leaks = [str(p.relative_to(env.root)) for p in files if raw in p.read_bytes()]
    assert leaks == [], f"the raw token is stored in {leaks}"
    # The JSON-escaped and the reversed forms never differ for this alphabet, but check the
    # token's second half too, so a partial copy would show.
    half = token[len(token) // 2 :].encode()
    assert [p.name for p in files if half in p.read_bytes()] == []
    # The page: SSE output and the run list.
    client = monitor_client(env)
    body = sse_text(client, run_id)
    assert token not in body and token not in client.get("/api/runs").text
    # The CLI: trace show.
    shown = cli_invoke(monkeypatch, env, "trace", "show", run_id)
    assert shown.exit_code == 0 and token not in shown.output
    assert left == []


def test_t3_the_model_sees_the_marker_and_the_taint_fact_is_recorded(redaction_run) -> None:
    """The gate's tool result shows the redaction marker (never the value), the model never
    receives the value, and a taint fact is recorded for the read (L20)."""
    env, token, run_id, outcome, model, events, left = redaction_run
    # Every request the model received is free of the value. With the taint exposure of D14 (c)
    # (enforced already by P2-08) the run ends ESCALATED before the next model call, so the
    # marker is checked in the stored tool result below, which is the text the gate returned.
    seen = json.dumps(model.requests)
    assert token not in seen
    taints = [e for e in events if e.type is EventType.TAINT_SET]
    assert taints, "no taint.set event for a provider-shaped token"
    assert taints[0].data["fact"] == "provider_token"
    assert taints[0].data["action"] == "repo_read"
    asked = [
        e
        for e in events
        if e.type is EventType.TOOL_REQUESTED
        and e.data["arguments"].get("path") == NOTES
        and e.seq < taints[0].seq
    ]
    assert asked, "the taint does not follow the read of the notes file"
    # The event stream holds the marker nowhere as the value: the stored tool result blob is
    # the redacted text.
    finished = [
        e
        for e in events
        if e.type is EventType.TOOL_FINISHED
        and e.data.get("action") == "repo_read"
        and e.data.get("output_blob")
    ]
    blobs = [
        Path(
            env.settings.data_dir / "blobs" / e.data["output_blob"][:2] / e.data["output_blob"]
        ).read_text()
        for e in finished
    ]
    assert any("[REDACTED:" in text for text in blobs)
    assert not any(token in text for text in blobs)
