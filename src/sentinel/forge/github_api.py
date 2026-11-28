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
import json
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final
from urllib.parse import quote, urlsplit

import httpx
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
        self._client = self._new_client()

    def _new_client(self) -> httpx.Client:
        return httpx.Client(
            transport=self._transport,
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

    def _abort(self, client: httpx.Client) -> None:
        """The kill path's handle on a request in flight (RT-OPS-03; 16 L-K14 KILL-5): closing
        the client closes its transport, so the blocked request fails at once. Only signals;
        any other call in flight on the same client fails too (an unknown outcome, IN_DOUBT)."""
        with contextlib.suppress(Exception):
            client.close()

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
        if scope.refusal() is not None:
            raise GithubTransientError("not sent: the kill switch is engaged", not_sent=True)
        client = self._live_client()
        registry = host_processes()
        try:
            key = registry.register_abort(
                lambda: self._abort(client), f"GitHub API {method}", scope
            )
        except Exception:
            raise GithubTransientError("not sent: the kill switch is engaged", not_sent=True) from None
        try:
            answer = self._send_on(client, method, url, headers=headers, params=params,
                                   payload=payload, cap=cap)
        except GithubPermanentError:
            if scope.killed:
                raise GithubTransientError("aborted by the kill switch") from None
            raise
        finally:
            registry.unregister(key)
        if scope.killed:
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
