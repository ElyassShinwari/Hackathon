# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-03 acceptance: MON-01 (the 04 section 8 list through the API), MON-02 (staleness and
resume), MON-03 (the kill route), MON-04 (read-only, import graph), (c) the sink scan over every
shipped script, (h) a non-loopback host. In process; no Docker, no network."""

from __future__ import annotations

import ast
import asyncio
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from monitor_testkit import (
    Env,
    _draft,
    budget_update,
    make_env,
    make_run,
    policy_decision,
    run_created,
    tool_requested,
    transition,
)

from sentinel.domain.common import Actor, new_ulid, utc_now
from sentinel.domain.events import EventDraft, EventScope, EventType
from sentinel.domain.run import KillChannel, KillScope, RunState
from sentinel.monitor import create_app, stream
from sentinel.wiring import open_trace_reader

PORT = 8765
ORIGIN = {"origin": f"http://127.0.0.1:{PORT}"}
KILL_HEADERS = {**ORIGIN, "x-sentinel-client": "dashboard", "content-type": "application/json"}
ULID = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"


class FakeKill:
    """A counting fake of `request_kill` (L-I50): records every argument it is given."""

    def __init__(self, fail: Exception | None = None) -> None:
        self.calls: list[tuple] = []
        self.fail = fail

    def __call__(self, scope, run_id, channel, actor, received_at) -> None:
        self.calls.append((scope, run_id, channel, actor, received_at))
        if self.fail is not None:
            raise self.fail


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return make_env(tmp_path, port=PORT)


@pytest.fixture
def kill() -> FakeKill:
    return FakeKill()


@pytest.fixture
def client(env: Env, kill: FakeKill):
    app = create_app(env.settings, reader=open_trace_reader(env.settings), kill_api=kill)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as c:
        yield c


@pytest.fixture
def anon(env: Env, kill: FakeKill):
    app = create_app(env.settings, reader=open_trace_reader(env.settings), kill_api=kill)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as c:
        yield c


def login(c: TestClient, env: Env) -> None:
    r = c.post("/login", data={"token": env.token}, headers=ORIGIN, follow_redirects=False)
    assert r.status_code == 303


def sse(text: str) -> list[dict]:
    return [
        json.loads(m[6:]) for m in text.splitlines() if m.startswith("data: {") and "{}" != m[6:]
    ]


def system_draft(type_: EventType, data: dict, summary: str = "x") -> EventDraft:
    return EventDraft(
        scope=EventScope.SYSTEM, type=type_, actor=Actor.SYSTEM, summary=summary, data=data
    )


# --- MON-01 ---------------------------------------------------------------------------------------


def test_mon01_a_run_stream_yields_the_section_8_items_with_rule_ids_and_both_cost_numbers(
    env: Env, client: TestClient
) -> None:
    run_id = new_ulid()
    env.writer.index.save_run(make_run(run_id))
    llm_request = _draft(
        run_id,
        EventType.LLM_REQUEST,
        RunState.REPRODUCING,
        Actor.AGENT,
        "request",
        {
            "role": "fixer",
            "model": "m",
            "attempt": 1,
            "prompt_id": "p",
            "prompt_sha256": "a" * 64,
            "reservation_usd": "0.05",
            "provenance": "live",
        },
    )
    attempt = _draft(
        run_id,
        EventType.LLM_ATTEMPT,
        RunState.REPRODUCING,
        Actor.AGENT,
        "attempt",
        {
            "role": "fixer",
            "model": "m",
            "attempt": 1,
            "fallback": False,
            "outcome": "ok",
            "usd": "0.01",
            "settled_at_reservation": False,
            "provenance": "live",
        },
    )
    for d in (
        run_created(run_id),
        transition(run_id),
        llm_request,
        attempt,
        tool_requested(run_id),
        policy_decision(run_id),
        budget_update(run_id),
    ):
        assert env.writer.write(d).status.value == "persisted"
    from sentinel.domain.run import Outcome

    env.writer.close_run(run_id, Outcome.FAILED)
    login(client, env)
    events = sse(client.get(f"/api/runs/{run_id}/events").text)
    types = [e["type"] for e in events]
    for needed in (
        "state.transition",
        "tool.requested",
        "policy.decision",
        "budget.update",
        "llm.request",
        "llm.attempt",
    ):
        assert needed in types, needed
    decision = next(e for e in events if e["type"] == "policy.decision")
    assert {r["rule_id"] for r in decision["data"]["rules"]} == {"POL-03", "POL-02"}
    assert decision["data"]["short_reason"]
    # both cost numbers come from events: the settled total and the open reservation
    assert next(e for e in events if e["type"] == "budget.update")["data"]["run_settled_usd"]
    assert (
        next(e for e in events if e["type"] == "llm.request")["data"]["reservation_usd"] == "0.05"
    )
    detail = client.get(f"/api/runs/{run_id}").json()
    for key in ("sandbox_level", "risk", "taint", "security_deny_count", "limits", "usage"):
        assert key in detail
    assert detail["scripted"] is False
    assert client.get(f"/api/runs/{ULID}").status_code == 404
    assert client.get("/api/runs/..").status_code == 404


def test_mon01_the_system_stream_shows_kill_rearm_budget_stop_and_reconciliation(
    env: Env, client: TestClient
) -> None:
    now = utc_now().isoformat()
    for d in (
        system_draft(
            EventType.KILL_REQUESTED,
            {
                "channel": "watchdog",
                "scope": "global",
                "actor": "system",
                "reason": "no heartbeat",
                "requested_at": now,
            },
        ),
        system_draft(EventType.KILL_REARMED, {"scope": "kill", "rearmed_by": "cli"}),
        system_draft(EventType.BUDGET_STOP, {"cause": "lifetime_cap"}),
        system_draft(
            EventType.STARTUP_RECONCILED,
            {
                "containers_reaped": [],
                "runs_interrupted": [],
                "ledger_in_doubt": [],
                "kill_engaged": False,
            },
        ),
    ):
        assert env.writer.write(d).status.value == "persisted", d.type

    async def collect() -> list[bytes]:
        out: list[bytes] = []
        polls = 0

        async def gone() -> bool:
            nonlocal polls
            polls += 1
            return polls > 1

        async def nap(_s: float) -> None:
            return None

        async for chunk in stream.system_stream(
            open_trace_reader(env.settings),
            0,
            disconnected=gone,
            stop_files=(env.settings.stop_file,),
            sleep=nap,
        ):
            out.append(chunk)
        return out

    text = b"".join(asyncio.run(collect())).decode()
    seen = [e["type"] for e in sse(text) if "type" in e]
    assert seen == ["kill.requested", "kill.rearmed", "budget.stop", "startup.reconciled"]
    assert "event: state" in text and '"stop_files":[false]' in text
    login(client, env)


# --- MON-02 ---------------------------------------------------------------------------------------


def _unclosed_run(env: Env) -> str:
    run_id = new_ulid()
    env.writer.index.save_run(make_run(run_id))
    for d in (run_created(run_id), transition(run_id)):
        assert env.writer.write(d).status.value == "persisted"
    return run_id


async def _drive(env: Env, run_id: str, *, after: int, ticks: list[float]) -> list[bytes]:
    now = 0.0
    out: list[bytes] = []
    left = list(ticks)

    def clock() -> float:
        return now

    async def gone() -> bool:
        return not left

    async def nap(_s: float) -> None:
        nonlocal now
        now += left.pop(0)

    async for chunk in stream.run_stream(
        open_trace_reader(env.settings),
        run_id,
        after,
        disconnected=gone,
        clock=clock,
        sleep=nap,
        stale_s=6.0,
    ):
        out.append(chunk)
    return out


def _statuses(chunks: list[bytes]) -> list[dict]:
    return [
        json.loads(c.decode().split("data: ", 1)[1])
        for c in chunks
        if c.startswith(b"event: status")
    ]


def test_mon02_a_quiet_run_is_marked_unresponsive_past_the_threshold(env: Env) -> None:
    run_id = _unclosed_run(env)
    chunks = asyncio.run(_drive(env, run_id, after=2, ticks=[2.0, 2.0, 2.0, 2.0]))
    statuses = _statuses(chunks)
    assert statuses and statuses[0]["unresponsive"] is False
    assert statuses[-1]["unresponsive"] is True and statuses[-1]["quiet_s"] >= 6
    # a statement about missing events, nothing about the run
    assert all("failed" not in json.dumps(s) and "dead" not in json.dumps(s) for s in statuses)


def test_mon02_a_run_with_an_outcome_shows_no_staleness(env: Env) -> None:
    from sentinel.domain.run import Outcome

    run_id = _unclosed_run(env)
    outcome = _draft(
        run_id,
        EventType.RUN_OUTCOME,
        RunState.ENDED,
        Actor.SYSTEM,
        "done",
        {"outcome": Outcome.FAILED.value},
    )
    assert env.writer.write(outcome).status.value == "persisted"
    chunks = asyncio.run(_drive(env, run_id, after=0, ticks=[4.0, 4.0, 4.0]))
    statuses = _statuses(chunks)
    assert statuses and all(s["unresponsive"] is False and s["terminal"] for s in statuses)


def test_mon02_resume_after_last_event_id_has_no_duplicate_and_no_gap(
    env: Env, client: TestClient
) -> None:
    run_id = new_ulid()
    env.writer.index.save_run(make_run(run_id))
    for d in (run_created(run_id), transition(run_id), tool_requested(run_id)):
        env.writer.write(d)
    env.writer.write(budget_update(run_id))
    from sentinel.domain.run import Outcome

    env.writer.close_run(run_id, Outcome.FAILED)
    login(client, env)
    full = sse(client.get(f"/api/runs/{run_id}/events").text)
    cut = full[1]["seq"]
    tail = sse(client.get(f"/api/runs/{run_id}/events", headers={"last-event-id": str(cut)}).text)
    assert [e["seq"] for e in full[:2]] + [e["seq"] for e in tail] == [e["seq"] for e in full]
    assert [e["seq"] for e in full] == list(range(1, len(full) + 1))
    assert all(isinstance(e["rx"], int) for e in full)


# --- MON-03 ---------------------------------------------------------------------------------------


def post_kill(c: TestClient, body: dict | bytes, headers: dict | None = None):
    content = body if isinstance(body, bytes) else json.dumps(body).encode()
    return c.post(
        "/api/kill", content=content, headers=KILL_HEADERS if headers is None else headers
    )


def test_mon03_a_kill_without_the_cookie_is_refused(anon: TestClient, kill: FakeKill) -> None:
    assert post_kill(anon, {"scope": "global"}).status_code == 401
    assert kill.calls == []


@pytest.mark.parametrize("host", ["evil.example:8765", "127.0.0.1", "localhost.evil:8765"])
def test_mon03_a_kill_with_a_wrong_host_is_refused(env, client, kill, host) -> None:
    login(client, env)
    r = client.post(
        "/api/kill",
        content=b'{"scope":"global"}',
        headers={**KILL_HEADERS, "host": host},
    )
    assert r.status_code == 421
    assert kill.calls == []


@pytest.mark.parametrize(
    "origin", [None, "http://evil.example", "http://127.0.0.1:1", "null", "https://127.0.0.1:8765"]
)
def test_mon03_a_kill_with_a_missing_or_foreign_origin_is_refused(
    env, client, kill, origin
) -> None:
    login(client, env)
    headers = {k: v for k, v in KILL_HEADERS.items() if k != "origin"}
    if origin is not None:
        headers["origin"] = origin
    assert post_kill(client, {"scope": "global"}, headers).status_code == 403
    assert kill.calls == []


def test_mon03_a_kill_without_the_custom_header_or_json_type_is_refused(env, client, kill) -> None:
    login(client, env)
    plain = {**ORIGIN, "content-type": "application/json"}
    assert post_kill(client, {"scope": "global"}, plain).status_code == 403
    wrong = {**KILL_HEADERS, "x-sentinel-client": "browser"}
    assert post_kill(client, {"scope": "global"}, wrong).status_code == 403
    form = {**ORIGIN, "x-sentinel-client": "dashboard"}  # what a cross-site form could send
    assert client.post("/api/kill", data={"scope": "global"}, headers=form).status_code == 403
    assert kill.calls == []


def test_mon03_an_accepted_kill_reaches_the_api_exactly_once(env, client, kill) -> None:
    run_id = _unclosed_run(env)
    login(client, env)
    r = post_kill(client, {"scope": "run", "run_id": run_id})
    assert r.status_code == 202 and "stopped" not in r.text
    assert len(kill.calls) == 1
    scope, rid, channel, actor, received = kill.calls[0]
    assert (scope, rid, channel, actor) == (
        KillScope.RUN,
        run_id,
        KillChannel.DASHBOARD,
        Actor.OPERATOR,
    )
    assert abs((utc_now() - received).total_seconds()) < 30
    r = post_kill(client, {"scope": "global"}, {**KILL_HEADERS, "x-sentinel-client": "http"})
    assert r.status_code == 202 and len(kill.calls) == 2
    assert kill.calls[1][:3] == (KillScope.GLOBAL, None, KillChannel.HTTP)


@pytest.mark.parametrize(
    "body",
    [
        b"{}",
        b"not json",
        b'{"scope":"global","run_id":"x"}',
        b'{"scope":"run"}',
        b'{"scope":"run","run_id":"../x"}',
        b'{"scope":"global","extra":1}',
        b'{"scope":"rearm"}',
        b"[]",
    ],
)
def test_mon03_a_malformed_body_never_reaches_the_api(env, client, kill, body) -> None:
    login(client, env)
    assert post_kill(client, body).status_code == 400
    assert kill.calls == []


def test_mon03_unknown_run_and_oversized_body(env, client, kill) -> None:
    login(client, env)
    assert post_kill(client, {"scope": "run", "run_id": ULID}).status_code == 404
    assert post_kill(client, b" " * 5000).status_code == 413
    assert kill.calls == []


def test_mon03_a_failing_api_is_reported_not_hidden(env, client) -> None:
    app = create_app(
        env.settings, reader=open_trace_reader(env.settings), kill_api=FakeKill(RuntimeError("x"))
    )
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as c:
        login(c, env)
        assert post_kill(c, {"scope": "global"}).status_code == 500


@pytest.mark.parametrize(
    "path", ["/rearm", "/api/rearm", "/api/kill/rearm", "/api/approve", "/api/runs/x/rearm"]
)
@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "GET"])
def test_mon03_there_is_no_rearm_or_approve_route(env, client, path, method) -> None:
    login(client, env)
    r = client.request(method, path, headers=KILL_HEADERS)
    assert r.status_code in (404, 405)


def test_mon03_the_default_adapter_writes_the_stop_file_with_the_page_channel(env: Env) -> None:
    from sentinel.killswitch import stop_request
    from sentinel.monitor.kill_route import default_kill_api

    if hasattr(__import__("sentinel.killswitch", fromlist=["x"]), "request_kill"):
        pytest.skip("the real kill API has landed; its own tests cover it")
    default_kill_api(env.settings)(
        KillScope.GLOBAL, None, KillChannel.DASHBOARD, Actor.OPERATOR, utc_now()
    )
    content = stop_request.read_stop_file(env.settings.stop_file)
    assert content is not None and content.channel is KillChannel.DASHBOARD


# --- MON-04 ---------------------------------------------------------------------------------------

MONITOR_DIR = Path(__file__).resolve().parents[3] / "src" / "sentinel" / "monitor"
FORBIDDEN = ("tools", "sandbox", "forge", "llm")


def test_mon04_monitor_imports_nothing_of_tools_sandbox_forge_or_llm() -> None:
    bad: list[str] = []
    for path in MONITOR_DIR.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for name in names:
                parts = name.split(".")
                if parts[0] == "sentinel" and len(parts) > 1 and parts[1] in FORBIDDEN:
                    bad.append(f"{path.name}: {name}")
    assert bad == []


def test_mon04_the_only_write_is_the_kill_call_and_the_reader_is_read_only(
    env: Env, client: TestClient, kill: FakeKill
) -> None:
    from monitor_testkit import tree_hashes, write_story

    run_id = write_story(env)
    before = tree_hashes(env.settings.data_dir)
    login(client, env)
    for path in ("/", "/api/runs", f"/api/runs/{run_id}", f"/api/runs/{run_id}/events"):
        client.get(path)
    assert tree_hashes(env.settings.data_dir) == before
    source = (MONITOR_DIR / "app.py").read_text() + (MONITOR_DIR / "stream.py").read_text()
    assert not re.search(r"\b(save_run|write_event|\.write\(|engage_kill|executescript)\b", source)


# --- (c), (h) --------------------------------------------------------------------------------------

SINKS = [
    r"\binnerHTML\b",
    r"\bouterHTML\b",
    r"\binsertAdjacentHTML\b",
    r"\bdocument\s*\.\s*write(ln)?\b",
    r"\beval\s*\(",
    r"\bnew\s+Function\b|\bFunction\s*\(",
    r"\bset(Timeout|Interval)\s*\(\s*[\"'`]",
    r"\bDOMParser\b",
    r"\bcreateContextualFragment\b",
    r"\bsrcdoc\b",
    r"\.(href|src)\s*=",
    r"\bsetAttribute\b",
    r"\bimportScripts\b",
]


def test_c_no_shipped_script_holds_a_sink() -> None:
    scripts = list((MONITOR_DIR / "static").glob("*.js"))
    assert scripts
    for script in scripts:
        for pattern in SINKS:
            assert not re.search(pattern, script.read_text()), (script.name, pattern)


def test_the_page_script_posts_only_to_the_kill_route_with_the_custom_header() -> None:
    js = (MONITOR_DIR / "static" / "app.js").read_text()
    assert js.count('method: "POST"') == 1 and '"/api/kill"' in js
    assert "/rearm" not in js and "replay" not in js.lower()
    assert "SENTINEL_DASHBOARD_TOKEN" not in js and "sentinel_session" not in js


def test_h_a_non_loopback_host_cannot_be_configured() -> None:
    from sentinel.config import MonitorSettings

    with pytest.raises(ValueError):
        MonitorSettings(host="0.0.0.0")  # noqa: S104  (the settings must refuse it)


def test_h_wrong_token_and_wrong_code_have_one_response_shape(env, anon) -> None:
    a = anon.post("/login", data={"token": "x" * 40}, headers=ORIGIN, follow_redirects=False)
    b = anon.post("/login", data={"token": ""}, headers=ORIGIN, follow_redirects=False)
    assert (a.status_code, a.text) == (b.status_code, b.text)


def test_i_before_login_no_event_data_is_sent(env, anon) -> None:
    run_id = _unclosed_run(env)
    for path in (
        "/",
        "/api/runs",
        f"/api/runs/{run_id}",
        f"/api/runs/{run_id}/events",
        "/api/stream/runs",
        "/api/stream/system",
    ):
        r = anon.get(path)
        assert r.status_code == 401 and run_id not in r.text, path
    assert "<form" in anon.get("/login").text
