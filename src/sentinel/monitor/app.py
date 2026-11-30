# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The read-only live event page: `create_app(settings)` (14 L80; 06 P2-15).

Reads only through P2-03's `TraceReader` (the index and the JSONL files), so it works in a
separate `serve` process. Its one write path is a STOP click: `POST /api/kill` calls the kill
switch's own `request_kill` (`kill_route.py`), which writes the kill request and its events as
every other channel does. Otherwise it writes no event, no file and no SQLite row (L15). The
routes are the few in `security.py`; the security layer runs before them (Host, Origin, session,
headers).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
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
    parse_kill_body,
    resolve_kill_api,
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
from sentinel.monitor.submit import (
    REPORT_BODY_MAX,
    REPORT_TEXT_MAX,
    InboxFull,
    parse_report_body,
    write_report,
)
from sentinel.monitor.token_store import (
    TOKEN_BODY_MAX,
    EnvFileUnsafe,
    TokenPresent,
    key_stored,
    parse_key_body,
    parse_token_body,
    store_key,
    store_token,
    token_stored,
)

logger = logging.getLogger("sentinel.monitor")


UNAVAILABLE = "dashboard kill unavailable: use `sentinel stop`"
FAILED = "kill request failed: use `sentinel stop`"
#: L288: the answers of the report hand-over (`POST /api/reports`).
NO_INBOX = "this page watches no inbox: start it with `sentinel serve --inbox DIR --repo ID`"
INBOX_FULL = "5 reports from the page are still waiting in the inbox folder"
REPORT_FAILED = "the report could not be handed to the inbox"
#: L289: the answers of the GitHub token route (`POST /api/github-token`).
TOKEN_PRESENT = "a GitHub token is already stored: to change it, edit .env by hand"
ENV_UNSAFE = "the .env file is missing or not a private file of yours: run `sentinel doctor`"
TOKEN_FAILED = "the token could not be stored"
#: L290: the answers of the model key route (`POST /api/model-key`).
KEY_PRESENT = "a model API key is already stored: to change it, edit .env by hand"
KEY_FAILED = "the key could not be stored"
MAX_STREAMS_PER_SESSION = 4
MAX_STREAMS_TOTAL = 16


class StreamLimiter:
    """Open SSE streams per session and in total; a stream over the cap is refused with 429."""

    def __init__(self) -> None:
        self.per: dict[str, int] = {}
        self.total = 0

    def acquire(self, sid: str) -> bool:
        if self.total >= MAX_STREAMS_TOTAL or self.per.get(sid, 0) >= MAX_STREAMS_PER_SESSION:
            return False
        self.total += 1
        self.per[sid] = self.per.get(sid, 0) + 1
        return True

    def release(self, sid: str) -> None:
        self.total -= 1
        self.per[sid] -= 1
        if self.per[sid] <= 0:
            del self.per[sid]

    async def guard(self, sid: str, body: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
        try:
            async for chunk in body:
                yield chunk
        finally:
            self.release(sid)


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
    kill_switch: Any = None,
    clock: stream.Clock = time.monotonic,
    submit_dir: Path | None = None,
) -> FastAPI:
    """Build the ASGI app. Fails closed without a dashboard token (03 §1 principle 7).

    `submit_dir` (decision L288) is the inbox folder `serve --inbox` watches, or None. Only
    with it does `POST /api/reports` hand a typed report to that folder; otherwise the route
    answers 501 and the page shows no "New run" box."""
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
    # Resolved once, at start (14 L80). None: both scopes answer 501 and the page says so.
    kill = kill_api if kill_api is not None else resolve_kill_api()
    if kill_switch is None:
        # P4-INTr L4 (P4-10a item 8): the in-process kill switch when one is armed (`serve
        # --inbox` arms before it builds the page), so a click takes step 1 in this process
        # with no lookup. None: `request_kill` still finds an armed switch at the click, else
        # takes the cross-process stop with these settings.
        kill_switch = _armed_kill_switch()
    kill_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="monitor-kill")
    try:
        stale_s = stream.stale_after_s(settings)
    except ValueError as exc:
        raise MonitorConfigError(str(exc)) from None
    limiter = StreamLimiter()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, title="SENTINEL monitor")

    @app.get("/login")
    async def login_page() -> Response:
        return _html("login.html")

    @app.post("/login")
    async def login(request: Request) -> Response:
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
        # RT-OPS-06: the token is compared first, in constant time, so a local process that
        # sends wrong tokens can never lock the operator out. The failure limit only answers
        # 429 to a WRONG token, and every failure is logged. The guessing bound is the token's
        # entropy (L258): the doctor's token is 32 random bytes (43 characters); a hand-set token
        # must be random, since create_app only refuses one under 16 characters.
        matches = bool(supplied) and token_matches(supplied, token)
        if not matches:
            if sessions.too_many_failures():
                logger.warning("login refused: too many failures")
                return Response("too many attempts", status_code=429, media_type="text/plain")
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

    @app.get("/static/demo.json")
    async def demo_json() -> Response:
        # L291: one committed live trace, as the stream would send it (`scripts/make_page_demo.py`).
        # The page's Demo button replays it in the browser; nothing runs and nothing is read here.
        return Response(_static("demo.json"), media_type="application/json")

    @app.get("/api/runs")
    async def runs() -> JSONResponse:
        found = await asyncio.to_thread(source.list_runs)
        ordered = sorted(found, key=lambda r: (r.created_at, r.id), reverse=True)
        body = [stream.run_row(r) for r in ordered[: stream.RUNS_MAX]]
        more = max(0, len(ordered) - stream.RUNS_MAX)
        return JSONResponse(body, headers={"x-sentinel-more-runs": str(more)})

    @app.get("/api/system")
    async def system(request: Request) -> JSONResponse:
        body = await asyncio.to_thread(stream.system_snapshot, source, (settings.stop_file,))
        return JSONResponse(body)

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
        sid = request.scope.get("sentinel_session") or ""
        if not limiter.acquire(sid):
            return Response("too many streams", status_code=429, media_type="text/plain")
        return _sse_response(
            limiter.guard(
                sid,
                stream.run_stream(
                    source,
                    run_id,
                    _last_event_id(request),
                    disconnected=request.is_disconnected,
                    clock=clock,
                    stale_s=stale_s,
                ),
            )
        )

    @app.get("/api/submit")
    async def submit_info() -> JSONResponse:
        return JSONResponse({"enabled": submit_dir is not None, "max_bytes": REPORT_TEXT_MAX})

    @app.post("/api/reports")
    async def submit_report(request: Request) -> Response:
        # L288: the typed text becomes one new file in the watched inbox, nothing more. Host,
        # Origin, cookie and the custom header were checked by the security layer, as for the
        # kill route. The watcher reads the file like any other; this route starts no run.
        if submit_dir is None:
            return Response(NO_INBOX, status_code=501, media_type="text/plain")
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > REPORT_BODY_MAX:
                return Response("too large", status_code=413, media_type="text/plain")
        text = parse_report_body(body)
        if text is None:
            return Response("bad request", status_code=400, media_type="text/plain")
        try:
            name = await asyncio.to_thread(write_report, submit_dir, text)
        except InboxFull:
            return Response(INBOX_FULL, status_code=429, media_type="text/plain")
        except Exception as exc:  # the class name only; the text is never logged
            logger.error("report hand-over failed: %s", type(exc).__name__)
            return Response(REPORT_FAILED, status_code=500, media_type="text/plain")
        return JSONResponse({"status": "handed to the inbox", "file": name}, status_code=202)

    @app.get("/api/github-token")
    async def github_token_info() -> JSONResponse:
        # Whether one is stored, never the value (L289).
        stored = await asyncio.to_thread(token_stored, settings.env_file)
        return JSONResponse({"stored": stored})

    @app.post("/api/github-token")
    async def github_token_store(request: Request) -> Response:
        # L289: one new line in the settings' own `.env`, once; never replaced, never returned.
        # Host, Origin, cookie and the custom header were checked by the security layer.
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > TOKEN_BODY_MAX:
                return Response("too large", status_code=413, media_type="text/plain")
        token = parse_token_body(body)
        if token is None:
            return Response("bad request", status_code=400, media_type="text/plain")
        try:
            await asyncio.to_thread(store_token, settings.env_file, token)
        except TokenPresent:
            return Response(TOKEN_PRESENT, status_code=409, media_type="text/plain")
        except EnvFileUnsafe:
            return Response(ENV_UNSAFE, status_code=409, media_type="text/plain")
        except Exception as exc:  # the class name only; the value is never logged
            logger.error("token store failed: %s", type(exc).__name__)
            return Response(TOKEN_FAILED, status_code=500, media_type="text/plain")
        return JSONResponse({"status": "stored"}, status_code=201)

    @app.get("/api/model-key")
    async def model_key_info() -> JSONResponse:
        # Whether one is stored (under either name), never the value (L290).
        stored = await asyncio.to_thread(key_stored, settings.env_file)
        return JSONResponse({"stored": stored})

    @app.post("/api/model-key")
    async def model_key_store(request: Request) -> Response:
        # L290: the model API key, under the rules of the GitHub token route above.
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > TOKEN_BODY_MAX:
                return Response("too large", status_code=413, media_type="text/plain")
        key = parse_key_body(body)
        if key is None:
            return Response("bad request", status_code=400, media_type="text/plain")
        try:
            await asyncio.to_thread(store_key, settings.env_file, key)
        except TokenPresent:
            return Response(KEY_PRESENT, status_code=409, media_type="text/plain")
        except EnvFileUnsafe:
            return Response(ENV_UNSAFE, status_code=409, media_type="text/plain")
        except Exception as exc:  # the class name only; the value is never logged
            logger.error("key store failed: %s", type(exc).__name__)
            return Response(KEY_FAILED, status_code=500, media_type="text/plain")
        return JSONResponse({"status": "stored"}, status_code=201)

    @app.post("/api/kill")
    async def kill_route(request: Request) -> Response:
        # The thin route (L-J3): parse, then one call to the kill API. Host, Origin, cookie
        # and the custom header were checked by the security layer. No index pre-check (L6).
        received_at = request.scope["sentinel_received_at"]
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > KILL_BODY_MAX:
                return Response("too large", status_code=413, media_type="text/plain")
        parsed = parse_kill_body(body)
        if parsed is None:
            return Response("bad request", status_code=400, media_type="text/plain")
        if kill is None:
            return Response(UNAVAILABLE, status_code=501, media_type="text/plain")
        scope, run_id = parsed
        channel = CHANNELS[request.headers[CLIENT_HEADER].lower()]
        loop = asyncio.get_running_loop()
        try:
            receipt = await loop.run_in_executor(
                kill_pool,
                lambda: kill(
                    scope,
                    run_id,
                    channel,
                    Actor.OPERATOR,
                    received_at,
                    settings=settings,
                    switch=kill_switch,
                ),
            )
        except Exception as exc:  # the class name only; never 202 on any exception
            logger.error("kill request failed: %s", type(exc).__name__)
            return Response(FAILED, status_code=500, media_type="text/plain")
        request_id = getattr(receipt, "request_id", None)
        return JSONResponse({"status": "kill requested", "request_id": request_id}, status_code=202)

    app.add_middleware(SecurityMiddleware, port=settings.monitor.port, sessions=sessions)
    return app


def _armed_kill_switch() -> Any:
    """The process's armed kill switch, or None (never arms one: the page only reports)."""
    from sentinel.killswitch.thread import KillSwitchUnavailable, current

    try:
        return current()
    except KillSwitchUnavailable:
        return None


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
