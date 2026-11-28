# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The thin kill route (16 L-J3): it only calls the public kill API of `killswitch/`.

All kill logic, ordering and reports belong to `killswitch/` (P4-02). This module holds the
request parsing and one adapter; the Host, Origin, cookie and custom-header checks are in
`security.py`. There is no rearm and no approve route (04 §7, §10).

The API is `request_kill(scope, run_id, channel, actor, received_at)` (L-I50). Until P4-02
lands it, the adapter writes the STOP file with the dashboard or http channel for a global
scope (the gate signal every run's kill thread already watches), and answers 501 for a per-run
scope. `killswitch/` is loaded inside the call, so `monitor/` imports none of it at load time.
"""

from __future__ import annotations

import importlib
import json
from collections.abc import Callable
from datetime import datetime
from typing import Any

from sentinel.domain.common import Actor
from sentinel.domain.grammars import ULID_RE, matches
from sentinel.domain.run import KillChannel, KillScope

KILL_BODY_MAX = 4096
CLIENT_HEADER = "x-sentinel-client"
CHANNELS = {"dashboard": KillChannel.DASHBOARD, "http": KillChannel.HTTP}

#: `request_kill(scope, run_id, channel, actor, received_at)`; the test seam.
KillApi = Callable[[KillScope, "str | None", KillChannel, Actor, datetime], Any]


class KillUnavailable(RuntimeError):
    """The kill API cannot take this request (no per-run kill yet)."""


def parse_kill_body(body: bytes) -> tuple[KillScope, str | None] | None:
    """`{"scope": "run"|"global", "run_id": <ULID>}`; anything else is refused."""
    if len(body) > KILL_BODY_MAX:
        return None
    try:
        doc = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(doc, dict) or set(doc) - {"scope", "run_id"}:
        return None
    scope, run_id = doc.get("scope"), doc.get("run_id")
    if scope == "global" and run_id is None:
        return KillScope.GLOBAL, None
    if scope == "run" and isinstance(run_id, str) and matches(ULID_RE, run_id):
        return KillScope.RUN, run_id
    return None


def default_kill_api(settings: Any) -> KillApi:
    def call(
        scope: KillScope,
        run_id: str | None,
        channel: KillChannel,
        actor: Actor,
        received_at: datetime,
    ) -> Any:
        module = importlib.import_module("sentinel.killswitch")
        api = getattr(module, "request_kill", None)
        if api is not None:
            return api(scope, run_id, channel, actor, received_at)
        if scope is KillScope.RUN:
            raise KillUnavailable("per-run kill needs the P4-02 kill API")
        stop = importlib.import_module("sentinel.killswitch.stop_request")
        stop.write_stop_file(
            settings.stop_file,
            stop.StopFileContent(
                requested_at_ns=int(received_at.timestamp() * 1_000_000_000),
                channel=channel,
                actor=actor,
            ),
        )
        return None

    return call
