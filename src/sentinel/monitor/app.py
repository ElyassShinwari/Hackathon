# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The read-only live event page: `create_app(settings)` (14 L80; 06 P2-15).

Reads only through P2-03's `TraceReader` (the index and the JSONL files), so it works in a
separate `serve` process. It writes no event, no file and no SQLite row (L15). The routes are
the few in `security.py`; the security layer runs before them (Host, Origin, session, headers).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from sentinel.config import Settings
from sentinel.domain.common import Actor
from sentinel.domain.events import EventScope, TraceReader
from sentinel.domain.grammars import ULID_RE, matches
from sentinel.monitor import stream
from sentinel.monitor.kill_route import (
    CHANNELS,
    CLIENT_HEADER,
    KILL_BODY_MAX,
    KillApi,
    KillUnavailable,
    default_kill_api,
    parse_kill_body,
)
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


class MonitorConfigError(RuntimeError):
    """The event page cannot start safely (no token, wrong host)."""


def _html(name: str, status: int = 200) -> Response:
    return Response(_static(name), status_code=status, media_type="text/html; charset=utf-8")


def _open_reader(settings: Settings) -> TraceReader:
    from sentinel.wiring import open_trace_reader

    return open_trace_reader(settings)


def create_app(
    settings: Settings,
    *,
    reader: TraceReader | None = None,
    kill_api: KillApi | None = None,
    clock: stream.Clock = time.monotonic,
) -> FastAPI:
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
    kill = kill_api if kill_api is not None else default_kill_api(settings)
    stale_s = stream.stale_after_s(settings)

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
        return JSONResponse([stream.run_row(r) for r in ordered])

    @app.get("/api/runs/{run_id}")
    async def run_detail(run_id: str) -> Response:
        if not matches(ULID_RE, run_id):
            return Response("not found", status_code=404, media_type="text/plain")
        run = await asyncio.to_thread(source.read_run, run_id)
        if run is None:
            return Response("not found", status_code=404, media_type="text/plain")
        return JSONResponse(stream.run_detail(run))

    @app.get("/api/runs/{run_id}/events")
    async def events(run_id: str, request: Request) -> Response:
        if not matches(ULID_RE, run_id):
            return Response("not found", status_code=404, media_type="text/plain")
        known = await asyncio.to_thread(_run_known, source, run_id)
        if not known:
            return Response("not found", status_code=404, media_type="text/plain")
        return _sse_response(
            stream.run_stream(
                source,
                run_id,
                _last_event_id(request),
                disconnected=request.is_disconnected,
                clock=clock,
                stale_s=stale_s,
            )
        )

    @app.get("/api/stream/runs")
    async def runs_feed(request: Request) -> Response:
        return _sse_response(
            stream.runs_stream(source, disconnected=request.is_disconnected, clock=clock)
        )

    @app.get("/api/stream/system")
    async def system_feed(request: Request) -> Response:
        return _sse_response(
            stream.system_stream(
                source,
                _last_event_id(request),
                disconnected=request.is_disconnected,
                stop_files=(settings.stop_file,),
                clock=clock,
            )
        )

    @app.post("/api/kill")
    async def kill_route(request: Request) -> Response:
        # The thin route (L-J3): parse, then one call to the kill API. Host, Origin, cookie
        # and the custom header were checked by the security layer.
        received_at = request.scope["sentinel_received_at"]
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > KILL_BODY_MAX:
                return Response("too large", status_code=413, media_type="text/plain")
        parsed = parse_kill_body(body)
        if parsed is None:
            return Response("bad request", status_code=400, media_type="text/plain")
        scope, run_id = parsed
        if run_id is not None and not await asyncio.to_thread(_run_known, source, run_id):
            return Response("not found", status_code=404, media_type="text/plain")
        channel = CHANNELS[request.headers[CLIENT_HEADER].lower()]
        try:
            await asyncio.to_thread(kill, scope, run_id, channel, Actor.OPERATOR, received_at)
        except KillUnavailable:
            return Response("not implemented", status_code=501, media_type="text/plain")
        except Exception as exc:  # the class name only; the operator sees that it failed
            logger.error("kill request failed: %s", type(exc).__name__)
            return Response("kill request failed", status_code=500, media_type="text/plain")
        return JSONResponse({"status": "kill requested"}, status_code=202)

    app.add_middleware(SecurityMiddleware, port=settings.monitor.port, sessions=sessions)
    return app


def _last_event_id(request: Request) -> int:
    raw = request.headers.get("last-event-id", "0").strip()
    return int(raw) if raw.isascii() and raw.isdigit() and len(raw) < 12 else 0


def _sse_response(body: AsyncIterator[bytes]) -> StreamingResponse:
    return StreamingResponse(
        body, media_type="text/event-stream", headers={"x-accel-buffering": "no"}
    )


def _run_known(source: TraceReader, run_id: str) -> bool:
    if source.read_run(run_id) is not None:
        return True
    head = getattr(source, "head", None)
    if head is None:
        return False
    return head(EventScope.RUN, run_id).seq > 0
