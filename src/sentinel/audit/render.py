# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The one terminal-safe renderer (03 §12 Terminal; REG T-21; 05 §5a TERM-01).

Every string that came from outside (report text, event summaries and data, reasons, trace
content) passes `safe_text` before it reaches a terminal. It strips C0 and C1 control
characters (keeping newline and tab), bidirectional overrides and other invisible formatting
characters, replaces lone surrogates, and caps line length. Nothing here uses Rich markup, so
text such as `[bold red]` is printed literally. `trace show`, `trace verify` and `replay` share
this module (P2-17 and P2-18 reuse it).
"""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from sentinel.domain.events import Event, EventType
from sentinel.domain.evidence import CHECK_OF_KIND, EvidenceKind, EvidenceStatus
from sentinel.domain.policy import PolicyDecision

__all__ = [
    "DEFAULT_MAX_LINE",
    "TraceLine",
    "parse_trace_lines",
    "render_event",
    "render_timeline",
    "safe_line",
    "safe_text",
]

DEFAULT_MAX_LINE = 200

#: Characters that can reorder or hide text on screen, beyond the control categories.
_BIDI_AND_INVISIBLE = frozenset(
    [chr(c) for c in range(0x202A, 0x202F)]  # embeddings and overrides
    + [chr(c) for c in range(0x2066, 0x206A)]  # isolates
    + [chr(c) for c in range(0x200B, 0x2010)]  # zero-width space, joiners, marks
    + [" ", " ", "﻿", "؜", "⁠"]
)

_KEEP = frozenset("\n\t")


def _clean_char(ch: str) -> str:
    if ch in _KEEP:
        return ch
    category = unicodedata.category(ch)
    if ch in _BIDI_AND_INVISIBLE or category == "Cf":  # shown escaped, never raw (D-08)
        return f"\\u{ord(ch):04x}" if ord(ch) <= 0xFFFF else f"\\U{ord(ch):08x}"
    if category == "Cc":  # C0, DEL and C1
        return ""
    if category == "Cs":  # a lone surrogate cannot be encoded
        return "�"
    return ch


def _cap(line: str, max_line: int) -> str:
    if len(line) <= max_line:
        return line
    extra = len(line) - max_line
    return f"{line[:max_line]}...[+{extra} chars]"


def safe_text(value: object, *, max_line: int = DEFAULT_MAX_LINE) -> str:
    """Terminal-safe text: controls stripped (newline and tab kept), each line capped."""
    text = value if isinstance(value, str) else str(value)
    cleaned = "".join(_clean_char(ch) for ch in text)
    return "\n".join(_cap(line, max_line) for line in cleaned.split("\n"))


def safe_line(value: object, *, max_line: int = DEFAULT_MAX_LINE) -> str:
    """Like `safe_text`, but a single line: newlines and tabs become one space."""
    text = value if isinstance(value, str) else str(value)
    text = text.replace("\n", " ").replace("\t", " ")
    return safe_text(text, max_line=max_line)


# --- Trace lines --------------------------------------------------------------------------------


@dataclass(frozen=True)
class TraceLine:
    """One line of a JSONL trace: a validated event, or a defect that is reported, never
    skipped (brief item 4; L27)."""

    number: int
    event: Event | None = None
    #: A short, safe description of why the line is not a valid event.
    defect: str | None = None


def parse_trace_lines(lines: Iterable[bytes | str], *, max_line_bytes: int) -> Iterator[TraceLine]:
    """Validate every line against the Event model. A malformed line yields a defect."""
    for number, raw in enumerate(lines, start=1):
        size = len(raw)
        text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
        text = text.rstrip("\r\n")
        if size > max_line_bytes:
            yield TraceLine(number, defect=f"line is {size} bytes, over the {max_line_bytes} cap")
            continue
        if not text.strip():
            yield TraceLine(number, defect="empty line")
            continue
        try:
            yield TraceLine(number, event=Event.model_validate(json.loads(text)))
        except json.JSONDecodeError as exc:
            yield TraceLine(number, defect=f"not valid JSON ({exc.msg} at column {exc.colno})")
        except ValidationError as exc:
            where = ".".join(str(p) for p in exc.errors()[0]["loc"]) or "event"
            yield TraceLine(
                number,
                defect=f"not a valid event ({exc.error_count()} error(s), first at {where})",
            )
        except (ValueError, TypeError) as exc:
            yield TraceLine(number, defect=f"not a valid event ({type(exc).__name__})")


# --- Event rendering ----------------------------------------------------------------------------


def _kv(indent: str, key: str, value: object) -> str:
    return f"{indent}{key}: {safe_line(value)}"


def _policy_lines(event: Event, indent: str) -> list[str]:
    try:
        decision = PolicyDecision.model_validate(event.data)
    except ValidationError:
        return [f"{indent}(policy.decision payload does not validate; raw data follows)"] + (
            _generic_lines(event.data, indent)
        )
    out = [
        _kv(indent, "decision", decision.decision.value),
        _kv(indent, "stage", decision.stage.value),
        _kv(indent, "requester", decision.requester.value),
        _kv(indent, "action", getattr(decision.action, "value", decision.action)),
        _kv(indent, "model_supplied", ",".join(sorted(decision.model_supplied)) or "-"),
        f"{indent}rules evaluated ({len(decision.rules)}):",
    ]
    for rule in decision.rules:
        detail = f" - {safe_line(rule.detail)}" if rule.detail else ""
        out.append(f"{indent}  {safe_line(rule.rule_id)} {rule.outcome.value}{detail}")
    out.append(_kv(indent, "short_reason", decision.short_reason))
    out.append(_kv(indent, "full_reason", decision.full_reason))
    out.append(_kv(indent, "counted", decision.counted))
    out.append(_kv(indent, "code_derived_deny", decision.code_derived_deny))
    return out


def _evidence_lines(event: Event, indent: str) -> list[str]:
    evidence = event.data.get("evidence")
    if not isinstance(evidence, dict):
        return _generic_lines(event.data, indent)
    try:
        kind = EvidenceKind(evidence.get("kind"))
        status = EvidenceStatus(evidence.get("status"))
    except ValueError:
        return _generic_lines(event.data, indent)
    check = CHECK_OF_KIND[kind]
    line = f"{indent}{check} {kind.value}: {status.value}"
    if kind is EvidenceKind.REVIEW_PASSED and status is EvidenceStatus.NOT_BUILT:
        line = f"{indent}v6: not_built"
    out = [line]
    for key in ("exit_code", "rules_checked", "v6_status", "diff_hash", "output_ref"):
        if evidence.get(key) not in (None, [], ()):
            out.append(_kv(indent + "  ", key, evidence[key]))
    return out


def _generic_lines(data: Any, indent: str, depth: int = 0) -> list[str]:
    if not isinstance(data, dict):
        return [f"{indent}{safe_line(data)}"]
    out: list[str] = []
    for key, value in data.items():
        if isinstance(value, dict) and depth < 3:
            out.append(f"{indent}{safe_line(key)}:")
            out.extend(_generic_lines(value, indent + "  ", depth + 1))
        else:
            out.append(_kv(indent, safe_line(key), json.dumps(value, ensure_ascii=True)))
    return out


def render_event(event: Event, *, detail: bool = True) -> str:
    """One event as a header line plus, with `detail`, its payload."""
    state = event.state.value if event.state is not None else "-"
    head = (
        f"#{event.seq} {event.ts.strftime('%H:%M:%S.')}{event.ts.microsecond // 1000:03d} "
        f"{event.type.value} [{event.actor.value}] {state}: {safe_line(event.summary)}"
    )
    if not detail:
        return head
    indent = "    "
    if event.type is EventType.POLICY_DECISION:
        body = _policy_lines(event, indent)
    elif event.type is EventType.EVIDENCE_RECORDED:
        body = _evidence_lines(event, indent)
    else:
        body = _generic_lines(event.data, indent)
    return "\n".join([head, *body])


def render_timeline(lines: Sequence[TraceLine]) -> str:
    """The timeline of a trace: every event, and every defect flagged in place."""
    out: list[str] = []
    for line in lines:
        if line.event is not None:
            out.append(render_event(line.event))
        else:
            out.append(f"!! line {line.number}: MALFORMED: {safe_line(line.defect)}")
    return "\n".join(out)
