# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The thin kill route (16 L-J3): it only calls the public kill API of `killswitch/`.

All kill logic, ordering and reports belong to `killswitch/` (P4-02). This module holds the
request parsing and one adapter; the Host, Origin, cookie and custom-header checks are in
`security.py`. There is no rearm and no approve route (04 §7, §10).

The API is `request_kill(scope, run_id, channel, actor, received_at)` (L-I50), resolved once
through `SEAM_PATHS["request_kill"]`. There is no fallback: while the seam does not resolve, the
route answers 501 for both scopes.
"""

from __future__ import annotations

import importlib
import json
import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

from sentinel.domain.common import Actor
from sentinel.domain.grammars import ULID_RE, matches
from sentinel.domain.run import KillChannel, KillScope

logger = logging.getLogger("sentinel.monitor")

KILL_BODY_MAX = 4096
CLIENT_HEADER = "x-sentinel-client"
CHANNELS = {"dashboard": KillChannel.DASHBOARD, "http": KillChannel.HTTP}

#: `request_kill(scope, run_id, channel, actor, received_at)`; the test seam.
KillApi = Callable[[KillScope, "str | None", KillChannel, Actor, datetime], Any]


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


def resolve_kill_api() -> KillApi | None:
    """The kill API through its seam, once (14 L80). None while the seam does not resolve: both
    scopes then answer 501 and the page says to use `sentinel stop`."""
    from sentinel.domain.seams import SEAM_PATHS

    target = SEAM_PATHS.get("request_kill")
    if target is None:
        return None
    module_name, _, attribute = target.partition(":")
    try:
        api = getattr(importlib.import_module(module_name), attribute)
    except (ImportError, AttributeError) as exc:
        # The seam is pinned but broken: say so once at start, still answer 501 at the click.
        logger.error("kill API seam %s does not resolve: %s", target, type(exc).__name__)
        return None
    return api if callable(api) else None
