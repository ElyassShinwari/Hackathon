# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The one nesting limit of the write side (F-25): whatever the EventWriter accepts, `trace
verify`, `replay` and the export gate can read.

The readers parse every trace line with `safeio.strict_loads`, which refuses JSON whose brackets
nest deeper than the reader's limit: 32 levels in `verify` and `replay`, 64 in the export gate.
The event object is level 1 and its `data` object level 2. Before F-25 the write side had no
limit: model arguments that nested deeper than 30 levels were written in `tool.requested`, and
the run's own trace no longer verified or replayed; from a line of about 200 levels the writer
could not read its own last line again, and every later write to that trace failed.

Two users, one limit:

- the EventWriter refuses (`too_deep`) an event whose line would nest deeper than
  `MAX_EVENT_LINE_DEPTH`; nothing is appended and the caller fails closed, as for `too_large`;
- the ToolGate records a code-written marker in place of model arguments that nest deeper than
  `MAX_DATA_FIELD_DEPTH`, so the request is still logged and the call is still refused.

The limit is `replay`'s own constant, imported, not a second number. `verify` cannot be imported
here (it imports `wiring`, which imports the writer) and the export gate imports `verify`;
`tests/unit/test_f25_event_depth.py` fails when this limit is not the lowest of the three.

Standard library and `replay`'s constant only; nothing here can act.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Final

from sentinel.audit.replay import MAX_JSON_DEPTH as _READER_LINE_DEPTH

__all__ = [
    "EVENT_ENVELOPE_LEVELS",
    "MAX_DATA_FIELD_DEPTH",
    "MAX_EVENT_LINE_DEPTH",
    "nests_within",
]

#: The deepest bracket nesting of one event line that every reader accepts.
MAX_EVENT_LINE_DEPTH: Final = _READER_LINE_DEPTH
#: The levels around a field of an event's `data`: the event object and the `data` object.
EVENT_ENVELOPE_LEVELS: Final = 2
#: The deepest nesting of one field of `data` (for `tool.requested`, the `arguments` object
#: itself is level 1) whose event line every reader accepts.
MAX_DATA_FIELD_DEPTH: Final = MAX_EVENT_LINE_DEPTH - EVENT_ENVELOPE_LEVELS


def nests_within(value: object, max_depth: int) -> bool:
    """Whether `value`, written as JSON, nests at most `max_depth` levels.

    Every dict and every list (a tuple is written as a list) is one level, which is how
    `safeio.depth_ok` counts the brackets of the written text; a scalar is level 0. No
    recursion, and it stops at the first container that is too deep."""
    stack: list[tuple[object, int]] = [(value, 1)]
    while stack:
        item, level = stack.pop()
        if isinstance(item, dict):
            children: Iterable[object] = item.values()
        elif isinstance(item, list | tuple):
            children = item
        else:
            continue
        if level > max_depth:
            return False
        stack.extend(
            (child, level + 1) for child in children if isinstance(child, dict | list | tuple)
        )
    return True
