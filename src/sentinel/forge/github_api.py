# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The one GitHub request function, with its endpoint allowlist (P3-04a; 15 L-H10, L-H26).

Sources: 03 §9; 04 §6, POL-12; 00 §7 H3; REG T-05, T-10, T-11; 15 L-H19, L-H26; 16 L-I21.

* Every HTTP request of SENTINEL to GitHub goes through `GithubApi.request`. It accepts only a
  fixed list of (method, path template) pairs, for exactly one `owner/repo`, on
  `https://api.github.com`. Anything else is refused locally, before any I/O.
* The only write is `POST /repos/{repo}/pulls`. No merge, delete, comment, label, review, close,
  issue write, workflow dispatch or settings endpoint exists in the list (03 §6; POL-13).
* The `Authorization` header goes only to api.github.com. Redirects are never followed
  automatically. The job-log request answers with a redirect; the function follows exactly one
  credential-free hop to a host in a fixed list, and refuses a second hop or any other host.
* No retry loop (L-I21): a transient error is raised once. The single retry layer is PROPOSING.
* Errors name a class and a status only: never a header, a body, a URL or the token.
* Our own `httpx` client; never shared with the Anthropic SDK (05 §1 rule 3). `trust_env` is off,
  so no proxy variable can redirect the token.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import re
import socket
import ssl
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final
from urllib.parse import quote, urlsplit

import httpcore
import httpx
from httpcore._backends.sync import SyncStream
from pydantic import SecretStr

from sentinel.forge.errors import ForgeFailed, ForgeRefused

API_ORIGIN: Final = "https://api.github.com"
API_VERSION: Final = "2022-11-28"
USER_AGENT: Final = "sentinel-agent"

#: Hosts the credential-free log redirect may point to (a fixed list; the lead may extend it
#: through configuration, never from response data).
DEFAULT_LOG_HOSTS: Final[frozenset[str]] = frozenset(
    {"pipelines.actions.githubusercontent.com"}
    | {f"productionresultssa{i}.blob.core.windows.net" for i in range(10)}
)

#: The fixed allowlist: (method, path template). `{repo}` is the one configured `owner/repo`,
#: `{n}` and `{id}` are decimal numbers. Reads of the repository, issues, issue events (POL-26),
#: pull requests (list, read, and the single write: create) and the Actions read endpoints.
ALLOWED_ENDPOINTS: Final[tuple[tuple[str, str], ...]] = (
    ("GET", "/repos/{repo}"),
    ("GET", "/repos/{repo}/issues"),
    ("GET", "/repos/{repo}/issues/{n}"),
    ("GET", "/repos/{repo}/issues/{n}/events"),
    ("GET", "/repos/{repo}/pulls"),
    ("POST", "/repos/{repo}/pulls"),
    ("GET", "/repos/{repo}/pulls/{n}"),
    ("GET", "/repos/{repo}/actions/runs"),
    ("GET", "/repos/{repo}/actions/runs/{id}"),
    ("GET", "/repos/{repo}/actions/runs/{id}/jobs"),
    ("GET", "/repos/{repo}/actions/jobs/{id}"),
    ("GET", "/repos/{repo}/actions/jobs/{id}/logs"),
)
#: The one endpoint whose answer is a redirect to a log host.
_LOG_TEMPLATE: Final = "/repos/{repo}/actions/jobs/{id}/logs"

_QUERY_KEYS: Final[frozenset[str]] = frozenset(
    {
        "per_page",
        "page",
        "state",
        "head",
        "base",
        "labels",
        "since",
        "sort",
        "direction",
        "status",
        "branch",
        "event",
        "filter",
        "exclude_pull_requests",
        "head_sha",
    }
)
_QUERY_VALUE_RE: Final = re.compile(r"[A-Za-z0-9._:/,@+ -]{0,200}")
_POST_KEYS: Final[frozenset[str]] = frozenset({"title", "body", "head", "base"})
_OWNER_REPO_RE: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
_LINK_NEXT_RE: Final = re.compile(r'<[^>]*[?&]page=(\d{1,6})[^>]*>\s*;\s*rel="next"')

MAX_JSON_BYTES: Final = 8 * 1024 * 1024
MAX_LOG_BYTES: Final = 5 * 1024 * 1024
_REDIRECT_STATUSES: Final = frozenset({301, 302, 303, 307, 308})
_NOT_SENT: Final = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


class GithubRequestRefused(ForgeRefused):
    """Refused locally, before any request (allowlist, repository, host, hop)."""


class GithubTransientError(ForgeFailed):
    """5xx, connection error, timeout, secondary rate limit. Reported, never retried here.

    `not_sent` is True only when the request provably never left (connect failure)."""

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        retry_after: float | None = None,
        not_sent: bool = False,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        self.not_sent = not_sent


class GithubPermanentError(ForgeFailed):
    """400, 404, 409, 410, 422 and other 4xx that a retry cannot fix."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class GithubAuthError(ForgeFailed):
    """401, or 403 that is not a rate limit: the token is wrong or lacks a permission."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class GithubResponse:
    """What the caller sees: no headers except the one derived field."""

    status: int
    #: Parsed JSON (None for an empty body or for the log endpoint).
    data: Any
    #: Raw body, capped; set for the log endpoint only.
    body: bytes
    #: The next page number from the Link header, if any (callers paginate fully or fail closed).
    next_page: int | None


def _compile(template: str, repo: str) -> re.Pattern[str]:
    pattern = re.escape(template).replace(re.escape("{repo}"), re.escape(repo))
    pattern = pattern.replace(re.escape("{n}"), r"[1-9][0-9]{0,9}")
    pattern = pattern.replace(re.escape("{id}"), r"[1-9][0-9]{0,17}")
    return re.compile(pattern)


# --- The kill path's handle on a request in flight (RT-OPS-03; 16 L-K14 KILL-5) ---------------


class _KilledBeforeSend(Exception):  # noqa: N818 - control flow inside the transport
    """The kill re-check at the last moment refused the request: no request byte left."""


def _refusal(scope: Any) -> str | None:
    """Why a request of this scope may not go out (KS-I1): the scope's own stop test, then the
    global kill flag of this process's armed kill switch, so a request on a thread outside every
    gate and forge scope (a read of the intake, for example) is refused after a global kill too
    (P4-10ar R2-L1). Never blocks; both are in-memory reads."""
    from sentinel.killswitch.children import armed_kill_refusal

    return scope.refusal() or armed_kill_refusal()


def _shut(sock: socket.socket) -> bool:
    """Shut the socket down at the OS level, which wakes a thread blocked in its connect,
    send or recv at once (an SSL socket too: the base class call skips its TLS state)."""
    try:
        socket.socket.shutdown(sock, socket.SHUT_RDWR)
    except OSError:
        return False
    return True


class _RequestHandle:
    """One request's sockets and whether a request byte may have left (`sent`)."""

    def __init__(self, scope: Any) -> None:
        self.scope = scope
        self._lock = threading.Lock()
        self._socks: list[socket.socket] = []
        self.aborted = False
        self.sent = False

    def add(self, sock: socket.socket) -> None:
        with self._lock:
            if not self.aborted:
                self._socks.append(sock)
                return
        _shut(sock)
        raise _KilledBeforeSend()

    def check(self) -> None:
        if self.aborted or _refusal(self.scope) is not None:
            raise _KilledBeforeSend()

    def before_write(self) -> None:
        """The last-moment kill re-check before request bytes go out (KS-I1)."""
        if self.aborted or _refusal(self.scope) is not None:
            if not self.sent:
                raise _KilledBeforeSend()
            raise httpcore.WriteError("aborted by the kill switch")
        self.sent = True  # from here on bytes may leave: the outcome can be unknown

    def abort(self) -> str:
        """The kill path's abort; returns what was confirmed, for the kill report."""
        with self._lock:
            self.aborted = True
            socks = list(self._socks)
        shut = sum(1 for sock in socks if _shut(sock))
        if not self.sent:
            return "stopped before any request byte was sent (provably not sent)"
        if shut:
            return "aborted in flight (socket shut down); outcome IN_DOUBT; the server may have acted"
        return "abort NOT confirmed (no socket shut down); outcome IN_DOUBT; the server may have acted"


_CURRENT: contextvars.ContextVar[_RequestHandle | None] = contextvars.ContextVar(
    "sentinel_github_request", default=None
)


class _KillableStream(httpcore.NetworkStream):
    """httpcore's sync stream, with the request's kill re-check and its socket registered."""

    def __init__(self, inner: httpcore.NetworkStream, handle: _RequestHandle) -> None:
        self._inner = inner
        self._handle = handle

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return self._inner.read(max_bytes, timeout)

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        if buffer:
            self._handle.before_write()
        self._inner.write(buffer, timeout)

    def close(self) -> None:
        self._inner.close()

    def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.NetworkStream:
        # The handshake runs on a socket the kill path already holds, so a kill aborts it too.
        raw = self._inner.get_extra_info("socket")
        try:
            self._handle.check()
            tls = ssl_context.wrap_socket(
                raw, server_hostname=server_hostname, do_handshake_on_connect=False
            )
            self._handle.add(tls)
            tls.settimeout(timeout)
            tls.do_handshake()
        except _KilledBeforeSend:
            self.close()
            raise
        except TimeoutError as exc:
            self.close()
            raise httpcore.ConnectTimeout(exc) from exc
        except OSError as exc:
            self.close()
            raise httpcore.ConnectError(exc) from exc
        return _KillableStream(SyncStream(tls), self._handle)

    def get_extra_info(self, info: str) -> Any:
        return self._inner.get_extra_info(info)


class _KillableBackend(httpcore.NetworkBackend):
    """httpcore's sync backend, but every socket is registered with the request's handle
    BEFORE it connects, so a kill aborts a connect in progress as well (RT-OPS-03)."""

    def __init__(self) -> None:
        self._plain = httpcore.SyncBackend()

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.NetworkStream:
        handle = _CURRENT.get()
        if handle is None:  # outside `GithubApi._send`: httpcore's own behaviour
            return self._plain.connect_tcp(host, port, timeout, local_address, socket_options)
        handle.check()
        last: OSError | None = None
        try:
            infos = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
        except OSError as exc:
            raise httpcore.ConnectError(exc) from exc
        for family, kind, proto, _name, address in infos:
            sock = socket.socket(family, kind, proto)
            try:
                handle.add(sock)
                sock.settimeout(timeout)
                if local_address is not None:
                    sock.bind((local_address, 0))
                for option in socket_options or ():
                    sock.setsockopt(*option)
                sock.connect(address)
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except _KilledBeforeSend:
                sock.close()
                raise
            except TimeoutError as exc:
                sock.close()
                raise httpcore.ConnectTimeout(exc) from exc
            except OSError as exc:
                sock.close()
                if handle.aborted:
                    raise _KilledBeforeSend() from None
                last = exc
                continue
            return _KillableStream(SyncStream(sock), handle)
        raise httpcore.ConnectError(last or OSError("no address to connect to"))

    def connect_unix_socket(self, *args: Any, **kwargs: Any) -> httpcore.NetworkStream:
        raise httpcore.ConnectError("unix sockets are not used for the GitHub API")

    def sleep(self, seconds: float) -> None:
        self._plain.sleep(seconds)


class KillableTransport(httpx.HTTPTransport):
    """The production transport of `GithubApi`: httpx's own, with one fresh connection per
    request (no keep-alive, so a socket belongs to exactly one request) and the killable
    network backend above. Fails at construction if httpx no longer has the pool it uses."""

    def __init__(self) -> None:
        super().__init__(
            trust_env=False, retries=0, limits=httpx.Limits(max_keepalive_connections=0)
        )
        pool = getattr(self, "_pool", None)
        if not isinstance(pool, httpcore.ConnectionPool) or not hasattr(pool, "_network_backend"):
            raise RuntimeError("httpx changed: the kill path cannot hold the request sockets")
        pool._network_backend = _KillableBackend()


class GithubApi:
    """`request` is the only way out. One instance per repository and token."""

    def __init__(
        self,
        *,
        owner_repo: str,
        token: SecretStr | None,
        log_hosts: frozenset[str] = DEFAULT_LOG_HOSTS,
        transport: httpx.BaseTransport | None = None,
        timeout_s: float = 20.0,
    ) -> None:
        if _OWNER_REPO_RE.fullmatch(owner_repo) is None:
            raise ValueError("owner_repo must look like owner/repo")
        if not 0 < timeout_s <= 120:
            raise ValueError("timeout_s out of range")
        if any(not host or "/" in host or ":" in host for host in log_hosts):
            raise ValueError("log hosts are bare host names")
        self._owner_repo = owner_repo
        self._token = token
        self._log_hosts = frozenset(h.lower() for h in log_hosts)
        self._patterns = tuple(
            (method, template, _compile(template, owner_repo))
            for method, template in ALLOWED_ENDPOINTS
        )
        self._transport = transport
        self._timeout_s = float(timeout_s)
        self._client_lock = threading.Lock()
        self._owner_closed = False
        self._killable = False
        self._client = self._new_client()

    def _new_client(self) -> httpx.Client:
        transport = self._transport if self._transport is not None else KillableTransport()
        self._killable = isinstance(transport, KillableTransport)
        return httpx.Client(
            transport=transport,
            timeout=httpx.Timeout(self._timeout_s),
            follow_redirects=False,
            trust_env=False,
        )

    def _live_client(self) -> httpx.Client:
        """The client, rebuilt if a kill closed it (the next call after a run kill)."""
        with self._client_lock:
            if self._owner_closed:
                raise GithubTransientError("the API client is closed", not_sent=True)
            if self._client.is_closed:
                self._client = self._new_client()
            return self._client

    def _abort(self, client: httpx.Client) -> str:
        """The fallback abort for a transport that is not a `KillableTransport` (test doubles):
        close the client. Not confirmed for a real socket, and the report says so."""
        with contextlib.suppress(Exception):
            client.close()
        return "client closed (abort not confirmed for this transport); outcome IN_DOUBT"

    @property
    def owner_repo(self) -> str:
        return self._owner_repo

    def close(self) -> None:
        with self._client_lock:
            self._owner_closed = True
            self._client.close()

    # ------------------------------------------------------------------ the request function

    def request(
        self,
        method: str,
        path: str,
        *,
        query: Mapping[str, str | int] | None = None,
        json_body: Mapping[str, str] | None = None,
    ) -> GithubResponse:
        """The READ-ONLY request function: GET only. This is the object the intake and the
        Actions reader hold; it cannot write (P3-04r M6). The pull-request write is
        `PullRequestWriter`, which only `GithubForge` builds."""
        if method != "GET":
            raise GithubRequestRefused("this request object is read-only")
        return self._request(method, path, query=query, json_body=json_body)

    def _request(
        self,
        method: str,
        path: str,
        *,
        query: Mapping[str, str | int] | None = None,
        json_body: Mapping[str, str] | None = None,
    ) -> GithubResponse:
        """One request, at most one credential-free redirect hop for a job log, no retry."""
        template = self._match(method, path)
        params = self._check_query(query)
        payload = self._check_body(method, json_body)
        if self._token is None or not self._token.get_secret_value():
            raise GithubAuthError("no GitHub token is configured")
        url = API_ORIGIN + quote(path, safe="/")
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": USER_AGENT,
            "Authorization": f"Bearer {self._token.get_secret_value()}",
        }
        is_log = template == _LOG_TEMPLATE
        status, resp_headers, raw = self._send(
            method, url, headers=headers, params=params, payload=payload, cap=MAX_JSON_BYTES
        )
        if status in _REDIRECT_STATUSES:
            if not is_log:
                raise GithubPermanentError("unexpected redirect", status=status)
            return self._follow_log_hop(resp_headers.get("location"))
        self._raise_for_status(status, resp_headers)
        return self._response(status, resp_headers, raw, parse=not is_log)

    # ------------------------------------------------------------------ checks (local, no I/O)

    def _match(self, method: str, path: str) -> str:
        if not isinstance(method, str) or not isinstance(path, str):
            raise GithubRequestRefused("endpoint is not allowlisted")
        for allowed_method, template, pattern in self._patterns:
            if allowed_method == method and pattern.fullmatch(path) is not None:
                return template
        raise GithubRequestRefused("endpoint is not allowlisted")

    @staticmethod
    def _check_query(query: Mapping[str, str | int] | None) -> dict[str, str]:
        out: dict[str, str] = {}
        for key, value in (query or {}).items():
            text = str(value)
            if key not in _QUERY_KEYS or _QUERY_VALUE_RE.fullmatch(text) is None:
                raise GithubRequestRefused("query parameter is not allowlisted")
            out[key] = text
        return out

    @staticmethod
    def _check_body(method: str, body: Mapping[str, str] | None) -> dict[str, str] | None:
        if method != "POST":
            if body is not None:
                raise GithubRequestRefused("a read request has no body")
            return None
        if (
            body is None
            or set(body) != _POST_KEYS
            or not all(isinstance(v, str) for v in body.values())
        ):
            raise GithubRequestRefused("the pull-request body has exactly title, body, head, base")
        return dict(body)

    # ------------------------------------------------------------------ transport

    def _send(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        params: dict[str, str],
        payload: dict[str, str] | None,
        cap: int,
    ) -> tuple[int, httpx.Headers, bytes]:
        # RT-OPS-03 (KS-I1, KILL-5): re-checked immediately before the send (a stopped scope
        # sends nothing), and registered with the kill path while in flight, which aborts it.
        from sentinel.killswitch.children import current_host_scope, host_processes

        scope = current_host_scope()
        if _refusal(scope) is not None:
            raise GithubTransientError("not sent: the kill switch is engaged", not_sent=True)
        client = self._live_client()
        handle = _RequestHandle(scope)
        abort = handle.abort if self._killable else (lambda: self._abort(client))
        registry = host_processes()
        try:
            key = registry.register_abort(abort, f"GitHub API {method}", scope)
        except Exception:
            raise GithubTransientError("not sent: the kill switch is engaged", not_sent=True) from None
        var = _CURRENT.set(handle)
        try:
            answer = self._send_on(client, method, url, headers=headers, params=params,
                                   payload=payload, cap=cap)
        except _KilledBeforeSend:
            raise GithubTransientError(
                "not sent: the kill switch is engaged", not_sent=True
            ) from None
        except Exception:
            if scope.killed or handle.aborted:
                # Aborted by the kill path. Nothing left only if no request byte went out.
                raise GithubTransientError(
                    "aborted by the kill switch", not_sent=self._killable and not handle.sent
                ) from None
            raise
        finally:
            _CURRENT.reset(var)
            registry.unregister(key)
        if scope.killed or handle.aborted:
            # An answer that arrives after the kill is never acted on: the outcome is unknown
            # (a POST stays IN_DOUBT), KS-I1, KS-I3.
            raise GithubTransientError("aborted by the kill switch")
        return answer

    def _send_on(
        self,
        client: httpx.Client,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        params: dict[str, str],
        payload: dict[str, str] | None,
        cap: int,
    ) -> tuple[int, httpx.Headers, bytes]:
        try:
            request = client.build_request(
                method, url, headers=headers, params=params or None, json=payload
            )
            response = client.send(request, stream=True, follow_redirects=False)
            try:
                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > cap:
                        raise GithubPermanentError("response above its bound", status=None)
                    chunks.append(chunk)
                return response.status_code, response.headers, b"".join(chunks)
            finally:
                response.close()
        except GithubPermanentError:
            raise
        except _NOT_SENT:
            raise GithubTransientError("connection failed", not_sent=True) from None
        except httpx.TimeoutException:
            raise GithubTransientError("timeout") from None
        except httpx.HTTPError:
            raise GithubTransientError("transport error") from None
        except RuntimeError:
            # httpx refuses a send on a client the kill path closed: an unknown outcome.
            raise GithubTransientError("aborted by the kill switch") from None

    def _follow_log_hop(self, location: str | None) -> GithubResponse:
        """One credential-free hop to an allowlisted log host; a second redirect is refused."""
        if not location:
            raise GithubPermanentError("redirect without a target", status=None)
        parts = urlsplit(location)
        host = (parts.hostname or "").lower()
        try:
            port = parts.port
        except ValueError:
            port = -1
        if (
            parts.scheme != "https"
            or host not in self._log_hosts
            or parts.username is not None
            or parts.password is not None
            or port not in (None, 443)
        ):
            raise GithubRequestRefused("redirect target is not an allowlisted log host")
        status, resp_headers, raw = self._send(
            "GET",
            location,
            headers={"User-Agent": USER_AGENT},  # no Authorization
            params={},
            payload=None,
            cap=MAX_LOG_BYTES,
        )
        if status in _REDIRECT_STATUSES:
            raise GithubRequestRefused("a second redirect hop is refused")
        self._raise_for_status(status, resp_headers, credential_free=True)
        return GithubResponse(status=status, data=None, body=raw, next_page=None)

    @staticmethod
    def _retry_after(headers: httpx.Headers) -> float | None:
        value = headers.get("retry-after", "")
        return float(value) if re.fullmatch(r"[0-9]{1,6}", value) else None

    def _raise_for_status(
        self, status: int, headers: httpx.Headers, *, credential_free: bool = False
    ) -> None:
        if 200 <= status < 300:
            return
        retry_after = self._retry_after(headers)
        if status == 429 or (
            status == 403
            and (retry_after is not None or headers.get("x-ratelimit-remaining") == "0")
        ):
            raise GithubTransientError("rate limited", status=status, retry_after=retry_after)
        if status >= 500:
            raise GithubTransientError("server error", status=status)
        if status in (401, 403):
            if credential_free:
                raise GithubPermanentError("log host refused the request", status=status)
            raise GithubAuthError("GitHub refused the token or its permission", status=status)
        raise GithubPermanentError("request refused by GitHub", status=status)

    @staticmethod
    def _response(
        status: int, headers: httpx.Headers, raw: bytes, *, parse: bool
    ) -> GithubResponse:
        data: Any = None
        if parse and raw:
            try:
                data = json.loads(raw)
            except ValueError:
                raise GithubTransientError("unreadable response", status=status) from None
        link = headers.get("link", "")
        match = _LINK_NEXT_RE.search(link)
        if match is None and 'rel="next"' in link.replace("'", '"').replace(" ", ""):
            # A next page that cannot be parsed must not read as "last page" (P3-04r L1).
            raise GithubTransientError("unreadable pagination", status=status)
        next_page = int(match.group(1)) if match else None
        return GithubResponse(
            status=status, data=data, body=b"" if parse else raw, next_page=next_page
        )


class PullRequestWriter:
    """The one write: `POST /repos/{repo}/pulls`. Built only by `GithubForge` from its own
    `GithubApi`; the intake and the Actions reader never receive one (P3-04r M6)."""

    def __init__(self, api: GithubApi) -> None:
        self._api = api

    def create(self, *, title: str, body: str, head: str, base: str) -> GithubResponse:
        return self._api._request(
            "POST",
            f"/repos/{self._api.owner_repo}/pulls",
            json_body={"title": title, "body": body, "head": head, "base": base},
        )
