# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The operator-interface hardening of the event page (03 §12; 04 §8; REG T-03, T-18).

One pure-ASGI layer in front of every route. In this order, for every HTTP request:

1. The Host header must appear exactly once and be `127.0.0.1:<port>` or `localhost:<port>`
   (DNS rebinding, HOST-01); anything else gets 421 and no data.
2. The method and path must be one of the few routes below; anything else gets 404 or 405.
   There is no rearm, approve or settings endpoint (P9); the only POST routes are `/login`,
   `/api/kill`, since decision L288 `/api/reports`, which hands a typed report to the inbox
   the page was started with and does nothing else, and since decisions L289 and L290
   `/api/github-token` and `/api/model-key`, which store a GitHub token and the model API key
   in `.env` once and never return them; all guarded by steps 3 to 5.
3. Every POST needs an Origin of `http://127.0.0.1:<port>` or `http://localhost:<port>`; a
   missing Origin and `Origin: null` are refused.
4. Every route except the login page, the stylesheet and `POST /login` needs a valid session
   cookie (a random ID kept in server memory; never the token).
5. Every POST but the login (`/api/kill`, `/api/reports`, `/api/github-token`,
   `/api/model-key`) also needs the header `X-Sentinel-Client`
   (`dashboard` or `http`) and a JSON body type, which a cross-site form cannot send. There is
   no rearm route.

Every response, errors included, gets the CSP and the other fixed headers (P8). The query string
is never read, so a token sent in a URL is ignored; nothing here logs a path or a query.

The referrer policy is `same-origin`, not `no-referrer` (P6-08). Step 3 needs the browser to name
its origin. For a form post (a navigation, not a `fetch`) the Fetch standard makes a browser send
`Origin: null` when the posting document's policy is `no-referrer`; under that policy the login
form was answered 403 (seen in Chromium 159 and Chrome 152). `same-origin` is the strictest
policy under which a browser names the origin of a same-origin form post. A request to another
origin gets what it got before: no Referer, and `Origin: null` with a form post. The page's own
address now goes, as Referer, to this server only, which reads no Referer and logs no request.
"""

from __future__ import annotations

import hmac
import logging
import re
import secrets
import threading
import time
from collections.abc import Awaitable, Callable, MutableMapping
from http.cookies import CookieError, SimpleCookie
from importlib import resources
from typing import Any

from sentinel.domain.common import utc_now

logger = logging.getLogger("sentinel.monitor")

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]

SESSION_COOKIE = "sentinel_session"
SESSION_TTL_S = 12 * 3600
MAX_SESSIONS = 64
LOGIN_BODY_MAX = 4096
LOGIN_FAIL_LIMIT = 10
LOGIN_FAIL_WINDOW_S = 60.0

CSP = (
    "default-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'self'"
)
FIXED_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"content-security-policy", CSP.encode("ascii")),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"same-origin"),  # not no-referrer: see the module docstring
    (b"cache-control", b"no-store"),
)
_FIXED_NAMES = frozenset(name for name, _ in FIXED_HEADERS)

_EVENTS_PATH = re.compile(r"^/api/runs/[^/]+/events$")
_DETAIL_PATH = re.compile(r"^/api/runs/[^/]+$")
CLIENT_HEADER = b"x-sentinel-client"
CLIENT_VALUES = frozenset({b"dashboard", b"http"})

#: (method, exact path) -> needs a session. The login page and the stylesheet are the only
#: unauthenticated pages (L105).
_EXACT_ROUTES: dict[tuple[str, str], bool] = {
    ("GET", "/login"): False,
    ("POST", "/login"): False,
    ("GET", "/static/app.css"): False,
    ("GET", "/"): True,
    ("GET", "/static/app.js"): True,
    ("GET", "/static/demo.json"): True,  # L291: the recorded run the Demo button replays
    ("GET", "/api/runs"): True,
    ("GET", "/api/system"): True,
    ("POST", "/api/kill"): True,
    # L288: the hand-over of a typed report to the watched inbox, and whether it is offered.
    ("GET", "/api/submit"): True,
    ("POST", "/api/reports"): True,
    # L289: whether a GitHub token is stored, and storing one once.
    ("GET", "/api/github-token"): True,
    ("POST", "/api/github-token"): True,
    # L290: the same for the model API key.
    ("GET", "/api/model-key"): True,
    ("POST", "/api/model-key"): True,
}
#: POST routes that also need the custom header and a JSON content type (step 5).
_HEADER_ROUTES = frozenset({"/api/kill", "/api/reports", "/api/github-token", "/api/model-key"})
_KNOWN_PATHS = frozenset(path for _, path in _EXACT_ROUTES)


class SessionStore:
    """Random session IDs in memory only. Nothing is persisted; `serve` ending ends them."""

    def __init__(self, ttl_s: float = SESSION_TTL_S, max_sessions: int = MAX_SESSIONS) -> None:
        self._ttl = ttl_s
        self._max = max_sessions
        self._lock = threading.Lock()
        self._sessions: dict[str, float] = {}
        self._failures: list[float] = []

    def create(self) -> str:
        sid = secrets.token_urlsafe(32)
        now = time.monotonic()
        with self._lock:
            self._sessions = {s: t for s, t in self._sessions.items() if now - t < self._ttl}
            while len(self._sessions) >= self._max:
                self._sessions.pop(min(self._sessions, key=self._sessions.__getitem__))
            self._sessions[sid] = now
        return sid

    def valid(self, sid: str) -> bool:
        now = time.monotonic()
        with self._lock:
            started = self._sessions.get(sid)
            if started is None:
                return False
            if now - started >= self._ttl:
                del self._sessions[sid]
                return False
            return True

    def too_many_failures(self) -> bool:
        now = time.monotonic()
        with self._lock:
            self._failures = [t for t in self._failures if now - t < LOGIN_FAIL_WINDOW_S]
            return len(self._failures) >= LOGIN_FAIL_LIMIT

    def record_failure(self) -> None:
        with self._lock:
            self._failures.append(time.monotonic())


def token_matches(supplied: str, expected: str) -> bool:
    """Constant-time comparison of the submitted token with the configured one."""
    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


def _static(name: str) -> bytes:
    return resources.files("sentinel.monitor").joinpath("static", name).read_bytes()


class SecurityMiddleware:
    def __init__(self, app: Any, *, port: int, sessions: SessionStore) -> None:
        self.app = app
        self.sessions = sessions
        self.hosts = frozenset({f"127.0.0.1:{port}", f"localhost:{port}"})
        self.origins = frozenset({f"http://127.0.0.1:{port}", f"http://localhost:{port}"})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            # No WebSocket and no lifespan work here: refuse anything that is not plain HTTP.
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            elif scope["type"] == "lifespan":
                await self.app(scope, receive, send)
            return

        async def guarded_send(message: MutableMapping[str, Any]) -> None:
            if message["type"] == "http.response.start":
                kept = [
                    (k, v) for k, v in message.get("headers", []) if k.lower() not in _FIXED_NAMES
                ]
                message = {**message, "headers": [*kept, *FIXED_HEADERS]}
            await send(message)

        scope.setdefault("sentinel_received_at", utc_now())
        refusal = self._check(scope)
        if refusal is not None:
            status, body, ctype, extra = refusal
            headers = [(b"content-type", ctype), (b"content-length", str(len(body)).encode())]
            headers.extend(extra)
            await guarded_send(
                {"type": "http.response.start", "status": status, "headers": headers}
            )
            await guarded_send({"type": "http.response.body", "body": body})
            return
        started = False

        async def tracking_send(message: MutableMapping[str, Any]) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await guarded_send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception as exc:
            # C-10: the server's own 500 page sits outside this layer and has no security
            # headers, so an internal error is answered here. Class name only, never request data.
            logger.error("event page request failed: %s", type(exc).__name__)
            if started:
                raise
            body = b"internal error"
            await guarded_send(
                {
                    "type": "http.response.start",
                    "status": 500,
                    "headers": [
                        (b"content-type", b"text/plain; charset=utf-8"),
                        (b"content-length", str(len(body)).encode()),
                    ],
                }
            )
            await guarded_send({"type": "http.response.body", "body": body})

    # -- the checks ---------------------------------------------------------------------------

    def _check(self, scope: Scope) -> tuple[int, bytes, bytes, list[tuple[bytes, bytes]]] | None:
        headers: list[tuple[bytes, bytes]] = list(scope.get("headers", []))

        hosts = [v for k, v in headers if k.lower() == b"host"]
        if len(hosts) != 1 or hosts[0].decode("latin-1").lower() not in self.hosts:
            return 421, b"misdirected request", b"text/plain; charset=utf-8", []

        method: str = scope["method"]
        path: str = scope["path"]
        needs_session = _EXACT_ROUTES.get((method, path))
        if (
            needs_session is None
            and method == "GET"
            and (_EVENTS_PATH.match(path) or _DETAIL_PATH.match(path))
        ):
            needs_session = True
        if needs_session is None:
            known = (
                path in _KNOWN_PATHS
                or bool(_EVENTS_PATH.match(path))
                or bool(_DETAIL_PATH.match(path))
            )
            if known:
                allow = (
                    b"GET, POST"
                    if path in ("/login", "/api/github-token", "/api/model-key")
                    else b"POST"
                    if path in _HEADER_ROUTES
                    else b"GET"
                )
                return 405, b"method not allowed", b"text/plain; charset=utf-8", [(b"allow", allow)]
            return 404, b"not found", b"text/plain; charset=utf-8", []

        if method == "POST":
            origins = [v for k, v in headers if k.lower() == b"origin"]
            if len(origins) != 1 or origins[0].decode("latin-1") not in self.origins:
                logger.warning("POST refused: missing or foreign Origin")
                return 403, b"forbidden", b"text/plain; charset=utf-8", []

        sid = self._session_id(headers)
        scope["sentinel_session"] = sid
        if needs_session and sid is None:
            return 401, _static("unauthorized.html"), b"text/html; charset=utf-8", []
        if method == "POST" and path in _HEADER_ROUTES:
            client = [v for k, v in headers if k.lower() == CLIENT_HEADER]
            ctype = [v for k, v in headers if k.lower() == b"content-type"]
            if (
                len(client) != 1
                or client[0].lower() not in CLIENT_VALUES
                or len(ctype) != 1
                or ctype[0].split(b";")[0].strip().lower() != b"application/json"
            ):
                logger.warning("POST refused: custom header or content type missing")
                return 403, b"forbidden", b"text/plain; charset=utf-8", []
        return None

    def _session_id(self, headers: list[tuple[bytes, bytes]]) -> str | None:
        for key, value in headers:
            if key.lower() != b"cookie":
                continue
            jar: SimpleCookie = SimpleCookie()
            try:
                jar.load(value.decode("latin-1"))
            except CookieError:
                continue
            morsel = jar.get(SESSION_COOKIE)
            if morsel is not None and self.sessions.valid(morsel.value):
                return morsel.value
        return None
