# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The read-only live event page: `create_app(settings)` (14 L80; 06 P2-15).

Reads only through P2-03's `TraceReader` (the index and the JSONL files), so it works in a
separate `serve` process. It writes no event, no file and no SQLite row (L15). The routes are
the few in `security.py`; the security layer runs before them (Host, Origin, session, headers).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from sentinel.config import Settings
from sentinel.domain.events import Event, EventScope, TraceReader
from sentinel.domain.grammars import ULID_RE, matches
from sentinel.monitor.security import (
    LOGIN_BODY_MAX,
    SESSION_COOKIE,
    SESSION_TTL_S,
    SecurityMiddleware,
    SessionStore,
    _static,
    token_matches,
)

logger = logging.getLogger("sentinel.monitor")

BATCH = 200
POLL_S = 0.5
KEEPALIVE_S = 15.0


class MonitorConfigError(RuntimeError):
    """The event page cannot start safely (no token, wrong host)."""


def _html(name: str, status: int = 200) -> Response:
    return Response(_static(name), status_code=status, media_type="text/html; charset=utf-8")


def _public(event: Event) -> dict[str, Any]:
    return {
        "seq": event.seq,
        "ts": event.model_dump(mode="json")["ts"],
        "type": event.type.value,
        "state": event.state.value if event.state is not None else None,
        "actor": event.actor.value,
        "summary": event.summary,
        "data": event.model_dump(mode="json")["data"],
    }


def _sse(event: Event) -> bytes:
    # One JSON object per message; json.dumps escapes newlines and U+2028/9, so no field can
    # change the framing (P7).
    payload = json.dumps(_public(event), separators=(",", ":"), ensure_ascii=True)
    return f"id: {event.seq}\ndata: {payload}\n\n".encode("ascii")


def _open_reader(settings: Settings) -> TraceReader:
    from sentinel.wiring import open_trace_reader

    return open_trace_reader(settings)


def create_app(settings: Settings, *, reader: TraceReader | None = None) -> FastAPI:
    """Build the ASGI app. Fails closed without a dashboard token (03 §1 principle 7)."""
    if settings.monitor_host != "127.0.0.1" or settings.monitor.host != "127.0.0.1":
        raise MonitorConfigError("the monitor binds 127.0.0.1 only (14 L104)")
    token_secret = settings.dashboard_token
    token = token_secret.get_secret_value() if token_secret is not None else ""
    if len(token) < 16:
        raise MonitorConfigError(
            "no usable SENTINEL_DASHBOARD_TOKEN: run `sentinel doctor` to create one"
        )
    source: TraceReader = reader if reader is not None else _open_reader(settings)
    sessions = SessionStore()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, title="SENTINEL monitor")

    @app.get("/login")
    async def login_page() -> Response:
        return _html("login.html")

    @app.post("/login")
    async def login(request: Request) -> Response:
        if sessions.too_many_failures():
            logger.warning("login refused: too many failures")
            return Response("too many attempts", status_code=429, media_type="text/plain")
        ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if ctype != "application/x-www-form-urlencoded":
            return Response("unsupported media type", status_code=415, media_type="text/plain")
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > LOGIN_BODY_MAX:
                return Response("too large", status_code=413, media_type="text/plain")
        fields = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
        supplied = (fields.get("token") or [""])[0]
        if not supplied or not token_matches(supplied, token):
            sessions.record_failure()
            logger.warning("login failed")
            return _html("login.html", status=401)
        sid = sessions.create()
        logger.info("login ok")
        response = Response(status_code=303, headers={"location": "/"})
        response.set_cookie(
            SESSION_COOKIE,
            sid,
            max_age=int(SESSION_TTL_S),
            httponly=True,
            samesite="strict",
            path="/",
        )
        return response

    @app.get("/")
    async def index() -> Response:
        return _html("index.html")

    @app.get("/static/app.js")
    async def app_js() -> Response:
        return Response(_static("app.js"), media_type="text/javascript; charset=utf-8")

    @app.get("/static/app.css")
    async def app_css() -> Response:
        return Response(_static("app.css"), media_type="text/css; charset=utf-8")

    @app.get("/api/runs")
    async def runs() -> JSONResponse:
        found = await asyncio.to_thread(source.list_runs)
        ordered = sorted(found, key=lambda r: (r.created_at, r.id), reverse=True)
        body = [
            {
                "id": r.id,
                "state": r.state.value,
                "outcome": r.outcome.value if r.outcome is not None else None,
                "started_at": r.model_dump(mode="json")["created_at"],
                "scripted": r.scripted,
            }
            for r in ordered
        ]
        return JSONResponse(body)

    @app.get("/api/runs/{run_id}/events")
    async def events(run_id: str, request: Request) -> Response:
        if not matches(ULID_RE, run_id):
            return Response("not found", status_code=404, media_type="text/plain")
        known = await asyncio.to_thread(_run_known, source, run_id)
        if not known:
            return Response("not found", status_code=404, media_type="text/plain")
        raw = request.headers.get("last-event-id", "0").strip()
        after = int(raw) if raw.isascii() and raw.isdigit() and len(raw) < 12 else 0
        return StreamingResponse(
            _stream(source, request, run_id, after),
            media_type="text/event-stream",
            headers={"x-accel-buffering": "no"},
        )

    app.add_middleware(SecurityMiddleware, port=settings.monitor.port, sessions=sessions)
    return app


def _run_known(source: TraceReader, run_id: str) -> bool:
    if source.read_run(run_id) is not None:
        return True
    head = getattr(source, "head", None)
    if head is None:
        return False
    return head(EventScope.RUN, run_id).seq > 0


def _is_final(source: TraceReader, run_id: str) -> bool:
    head = getattr(source, "head", None)
    return bool(head is not None and head(EventScope.RUN, run_id).final)


async def _stream(
    source: TraceReader, request: Request, run_id: str, after: int
) -> AsyncIterator[bytes]:
    last = after
    quiet_since = time.monotonic()
    while True:
        try:
            final = await asyncio.to_thread(_is_final, source, run_id)
            batch = await asyncio.to_thread(
                source.events_since, EventScope.RUN, run_id, last, BATCH
            )
        except Exception as exc:  # fail closed; the class name only, never request data
            logger.error("event stream read failed: %s", type(exc).__name__)
            return
        for event in batch:
            yield _sse(event)
            last = event.seq
        if batch:
            quiet_since = time.monotonic()
            continue
        if final:
            yield b"event: end\ndata: {}\n\n"
            return
        if await request.is_disconnected():
            return
        if time.monotonic() - quiet_since >= KEEPALIVE_S:
            yield b": keepalive\n\n"
            quiet_since = time.monotonic()
        await asyncio.sleep(POLL_S)
