# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The lead's production factories (14 L142). Only the lead edits this file.

`make_event_sink(settings)` is the only production EventSink factory: P2-03's writer with
P2-06c's redactor (every `.env` value registered, `Settings.redaction_values`) and the audit key
(`Settings.audit_key`), all from the settings object (13 §2 L34, L64). Until P2-03 and P2-06c
are on `main` it raises `NotBuiltError`: never a silent no-op and never a test double. Callers
(P2-10) exit non-zero with the message.
"""

from __future__ import annotations

from sentinel.config import Settings
from sentinel.domain.events import EventSink

__all__ = ["NotBuiltError", "make_event_sink"]


class NotBuiltError(RuntimeError):
    """A production component that this factory needs is not on `main` yet."""


def make_event_sink(settings: Settings) -> EventSink:
    """The seam `sentinel.domain.seams.MakeEventSink` (14 L142)."""
    raise NotBuiltError("event sink not built yet: needs P2-03 and P2-06c")
