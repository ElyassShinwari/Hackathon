# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The read-only live event page (P2-15): `serve` and `create_app` (14 L80, L166)."""

from sentinel.monitor.app import MonitorConfigError, create_app
from sentinel.monitor.server import serve

__all__ = ["MonitorConfigError", "create_app", "serve"]
