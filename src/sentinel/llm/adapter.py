# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The production model adapter: the Anthropic SDK behind the one-method seam (13 §2 L39).

Sources: 12 §5, §7; REG C2, C4, C12, C14; 03 §1 item 7, §11; 04 §6; 13 §2 L34, L40.
SDK usage follows the Anthropic Python SDK documentation (client construction, `messages.stream`
with `get_final_message()`, typed errors, `request_id`).

- The key comes only from the settings object (`.env`, L34). No key: the adapter refuses to start
  and no other credential is tried (fail closed, 03 §1 item 7).
- The client gets `api_key` explicitly, the base URL of the settings (the fixed Anthropic
  endpoint unless the operator set `[llm] base_url`, L285), `max_retries=0` (our layer is the only
  retry layer, C2) and OpenTelemetry spans off, so the SDK never reads `ANTHROPIC_BASE_URL`,
  `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_PROFILE` or the `ANTHROPIC_OPEN_TELEMETRY*` variables.
- The SDK still merges `ANTHROPIC_CUSTOM_HEADERS` from the process environment into its default
  headers, and those win over the auth header. After construction the adapter therefore checks
  the effective client: base URL, retries, no other credential, only the SDK's own header names
  and our key in `Authorization`; anything else refuses to start. Messages name header names
  only, never a value.
- Every call streams (L40); the per-attempt timeout is passed explicitly. The key never appears
  in an event, a log line, an exception message or this object's repr (04 §6).
"""

from __future__ import annotations

import hmac
from collections.abc import Mapping
from typing import Any, Final
from urllib.parse import urlsplit

import anthropic
from pydantic import SecretStr

from sentinel.domain.common import Provenance
from sentinel.domain.run import CancellationToken
from sentinel.llm.request import API_BASE_URL

#: The SDK default and L40's per-attempt timeout; each call passes its role's own value.
DEFAULT_TIMEOUT_S: Final = 600.0
#: Header names the SDK itself sets on `AsyncAnthropic` (checked case-insensitively).
SDK_HEADER_NAMES: Final = frozenset(
    name.lower()
    for name in (
        "Accept",
        "Content-Type",
        "User-Agent",
        "Authorization",
        "anthropic-version",
        "X-Stainless-Lang",
        "X-Stainless-Package-Version",
        "X-Stainless-OS",
        "X-Stainless-Arch",
        "X-Stainless-Runtime",
        "X-Stainless-Runtime-Version",
        "X-Stainless-Async",
    )
)


class ApiKeyMissing(RuntimeError):
    """No `AI_API_KEY` (or `ANTHROPIC_API_KEY`) in `.env`: live model calls are refused."""


class AdapterConfigError(RuntimeError):
    """The SDK client is not configured exactly as SENTINEL requires; it is never used."""


def verify_client(
    client: anthropic.AsyncAnthropic, api_key: str, base_url: str = API_BASE_URL
) -> None:
    """Check the effective SDK client (13 §2 L34; REG C14; L285). Raises AdapterConfigError.

    `base_url` is the endpoint the settings name: the fixed Anthropic endpoint unless the
    operator set `[llm] base_url` in `sentinel.toml`. The client must use exactly that one."""
    url = client.base_url
    want = urlsplit(base_url)
    same = (
        url.scheme == want.scheme
        and url.host == want.hostname
        and _port(url.scheme, url.port) == _port(want.scheme, want.port)
        and _path(url.raw_path.split(b"?", 1)[0]) == _path(want.path.encode("ascii", "replace"))
        and not url.query
        and not url.userinfo
        and not want.query
        and want.username is None
    )
    if not same:
        raise AdapterConfigError("the SDK client does not use the endpoint of the settings")
    if client.max_retries != 0:
        raise AdapterConfigError("the SDK client must have max_retries=0 (12 §9 C2)")
    if client.auth_token is not None or client.credentials is not None:
        raise AdapterConfigError("the SDK client holds a credential other than the API key")
    headers = client.default_headers
    unexpected = sorted(name for name in headers if name.lower() not in SDK_HEADER_NAMES)
    if unexpected:
        raise AdapterConfigError(
            "unexpected default headers (ANTHROPIC_CUSTOM_HEADERS?): " + ", ".join(unexpected)
        )
    auth = [value for name, value in headers.items() if name.lower() == "authorization"]
    if len(auth) != 1 or not isinstance(auth[0], str):
        raise AdapterConfigError("the SDK client must send exactly one Authorization header")
    if not hmac.compare_digest(auth[0].encode("utf-8"), f"Bearer {api_key}".encode()):
        raise AdapterConfigError("the Authorization header is not SENTINEL's API key")


def _port(scheme: str, port: int | None) -> int | None:
    return port if port is not None else {"https": 443, "http": 80}.get(scheme)


def _path(raw: bytes) -> bytes:
    # The path as it goes on the wire, without the one trailing slash the SDK adds.
    return raw[:-1] if raw.endswith(b"/") else raw


class AnthropicAdapter:
    """`ModelAdapter` for live calls. Its provenance is always `live` (05 §1 rule 3)."""

    provenance: Final = Provenance.LIVE

    def __init__(self, api_key: SecretStr | None, base_url: str = API_BASE_URL) -> None:
        if api_key is None or not api_key.get_secret_value():
            raise ApiKeyMissing(
                "AI_API_KEY or ANTHROPIC_API_KEY is missing from .env: live model calls are "
                "refused (03 §1 item 7; 13 §2 L34)"
            )
        secret = api_key.get_secret_value()
        extra: dict[str, Any] = {}
        if base_url != API_BASE_URL:
            # L285: an endpoint the operator set. A redirect is never followed (the request
            # body would go to the redirect's target), and a plain-`http` endpoint, which can
            # only be this computer, is reached directly: a proxy named in the process
            # environment would otherwise receive the key and the request in clear text.
            extra["http_client"] = anthropic.DefaultAsyncHttpxClient(
                trust_env=urlsplit(base_url).scheme != "http", follow_redirects=False
            )
        client = anthropic.AsyncAnthropic(
            api_key=secret,
            base_url=base_url,
            max_retries=0,
            timeout=DEFAULT_TIMEOUT_S,
            open_telemetry=False,
            **extra,
        )
        verify_client(client, secret, base_url)
        self._client = client
        self._base_url = base_url
        #: The `anthropic-workspace-id` of the last response, for LIVE-01 (12 §5, §7).
        self.last_workspace_id: str | None = None

    @classmethod
    def from_settings(cls, settings: Any) -> AnthropicAdapter:
        """The only production constructor: the key from the lead's settings object (L34)."""
        llm = getattr(settings, "llm", None)
        return cls(settings.anthropic_api_key, getattr(llm, "base_url", API_BASE_URL))

    def __repr__(self) -> str:
        return f"AnthropicAdapter(base_url={self._base_url!r}, max_retries=0)"

    __str__ = __repr__

    async def send(
        self, params: Mapping[str, Any], *, cancel: CancellationToken, timeout_seconds: float
    ) -> Any:
        """Stream one request and return the SDK's final message. The client cancels the task
        running this coroutine when the run's token fires; leaving the `async with` closes the
        stream (REG C12)."""
        async with self._client.messages.stream(**params, timeout=timeout_seconds) as stream:
            message = await stream.get_final_message()
            if getattr(message, "_request_id", None) is None:
                message._request_id = stream.request_id
            self.last_workspace_id = stream.workspace_id
        return message

    async def aclose(self) -> None:
        await self._client.close()
