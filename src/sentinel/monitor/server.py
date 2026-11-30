# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`monitor.serve(settings)`: uvicorn on 127.0.0.1 only (14 L104, L166).

The host is a constant in this file; only the port comes from the settings. The access log is
off, so no request line (and no query string) is ever logged; the warning level keeps the rest
of uvicorn quiet. No proxy header is trusted.
"""

from __future__ import annotations

import sys
from pathlib import Path

import uvicorn

from sentinel.config import Settings
from sentinel.monitor.app import MonitorConfigError, create_app

LOOPBACK = "127.0.0.1"
REFUSED_EXIT = 3  # `cli.Exit.REFUSED`


def build_server(settings: Settings, *, submit_dir: Path | None = None) -> uvicorn.Server:
    """`submit_dir` (L288): the inbox this `serve` watches, for the page's "New run" box."""
    if settings.monitor_host != LOOPBACK or settings.monitor.host != LOOPBACK:
        raise MonitorConfigError("the monitor binds 127.0.0.1 only (14 L104)")
    config = uvicorn.Config(
        create_app(settings, submit_dir=submit_dir),
        host=LOOPBACK,
        port=settings.monitor.port,
        access_log=False,
        log_level="warning",
        server_header=False,
        proxy_headers=False,
        ws="none",
        lifespan="off",
    )
    return uvicorn.Server(config)


def serve(settings: Settings) -> None:
    """Run the event page until interrupted.

    A refusal to start (no token, wrong host) prints its message, which names `sentinel doctor`,
    and exits with the CLI's REFUSED code 3. The CLI's own guard would otherwise withhold it.
    """
    try:
        built = build_server(settings)
    except MonitorConfigError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        raise SystemExit(REFUSED_EXIT) from None
    built.run()
