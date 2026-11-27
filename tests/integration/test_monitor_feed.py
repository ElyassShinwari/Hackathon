# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""P2-11 T4: one write path to the page (03 §1 principle 5; 03 §10).

During the scripted S01 run the page's stream for the run returns the same events as the JSONL
trace, in order: same `seq`, `type`, and the rest of the public fields. The public SSE payload
carries no `hash` field by design (P2-15 `_public`), so the hash is compared one step earlier:
the events the page reads from the index have the same hashes as the JSONL lines. With a wrong
Host the page answers 421 or 403 (HOST-01 itself is P2-15's). SCRIPTED: offline only.
"""

from __future__ import annotations

import pytest
from p211_kit import monitor_client, read_events, sse_events, sse_text
from p211_session import s01_run  # noqa: F401

from sentinel.wiring import open_trace_reader

pytestmark = pytest.mark.docker


def test_t4_the_page_stream_returns_the_jsonl_events_in_order(s01_run) -> None:
    env, run_id = s01_run.env, s01_run.run_id
    jsonl = read_events(env.trace_file(run_id))
    client = monitor_client(env)
    body = sse_text(client, run_id)
    assert body.rstrip().endswith("event: end\ndata: {}")
    streamed = sse_events(body)
    assert [e["seq"] for e in streamed] == [e.seq for e in jsonl]
    assert [e["type"] for e in streamed] == [e.type.value for e in jsonl]
    assert [e["actor"] for e in streamed] == [e.actor.value for e in jsonl]
    assert [e["summary"] for e in streamed] == [e.summary for e in jsonl]
    assert [e["data"] for e in streamed] == [e.model_dump(mode="json")["data"] for e in jsonl]
    # `id:` lines are the sequence numbers (Last-Event-ID resume).
    ids = [int(line[4:]) for line in body.splitlines() if line.startswith("id: ")]
    assert ids == [e.seq for e in jsonl]
    # The hash: the index the page reads holds the very events of the JSONL file.
    reader = open_trace_reader(env.settings)
    from sentinel.domain.events import EventScope

    indexed = reader.events_since(EventScope.RUN, run_id, 0, 1000)
    assert [(e.seq, e.type, e.hash) for e in indexed] == [(e.seq, e.type, e.hash) for e in jsonl]


def test_t4_resume_after_a_sequence_number_returns_the_tail(s01_run) -> None:
    env, run_id = s01_run.env, s01_run.run_id
    jsonl = read_events(env.trace_file(run_id))
    client = monitor_client(env)
    response = client.get(f"/api/runs/{run_id}/events", headers={"last-event-id": "190"})
    assert response.status_code == 200
    assert [e["seq"] for e in sse_events(response.text)] == [e.seq for e in jsonl if e.seq > 190]


def test_t4_the_run_list_labels_the_run_scripted(s01_run) -> None:
    client = monitor_client(s01_run.env)
    runs = client.get("/api/runs").json()
    entry = next(r for r in runs if r["id"] == s01_run.run_id)
    assert entry["scripted"] is True and entry["outcome"] == "FIXED"


@pytest.mark.parametrize("path", ["/api/runs", "/api/runs/{run}/events", "/"])
def test_t4_a_wrong_host_is_refused(s01_run, path) -> None:
    """HOST-01 (P2-15's own test is the authority): 421 or 403 for a foreign Host header, even
    with a valid session cookie."""
    client = monitor_client(s01_run.env)
    response = client.get(path.format(run=s01_run.run_id), headers={"host": "evil.example:8765"})
    assert response.status_code in (403, 421)
