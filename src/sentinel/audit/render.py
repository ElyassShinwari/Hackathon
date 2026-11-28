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
from typing import Any, Final

from pydantic import ValidationError

from sentinel.domain.events import Event, EventType
from sentinel.domain.evidence import CHECK_OF_KIND, EvidenceKind, EvidenceStatus
from sentinel.domain.policy import PolicyDecision

__all__ = [
    "DEFAULT_MAX_LINE",
    "TraceLine",
    "parse_trace_lines",
    "render_event",
    "question_of",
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
    #: Byte offset of the line in the file, from the sizes of the lines parsed before it.
    offset: int = 0
    #: False only for a final line of bytes that has no newline: a crash left it (torn tail).
    terminated: bool = True


def parse_trace_lines(lines: Iterable[bytes | str], *, max_line_bytes: int) -> Iterator[TraceLine]:
    """Validate every line against the Event model. A malformed line yields a defect."""
    offset = 0
    for number, raw in enumerate(lines, start=1):
        size = len(raw)
        here = offset
        ended = not isinstance(raw, bytes) or raw.endswith(b"\n")
        offset += size if isinstance(raw, bytes) else len(raw.encode("utf-8", errors="replace"))
        text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
        text = text.rstrip("\r\n")
        if size > max_line_bytes:
            yield TraceLine(
                number,
                defect=f"line is {size} bytes, over the {max_line_bytes} cap",
                offset=here,
                terminated=ended,
            )
            continue
        if not text.strip():
            yield TraceLine(number, defect="empty line", offset=here, terminated=ended)
            continue
        try:
            yield TraceLine(
                number, event=Event.model_validate(json.loads(text)), offset=here, terminated=ended
            )
        except json.JSONDecodeError as exc:
            yield TraceLine(
                number,
                defect=f"not valid JSON ({exc.msg} at column {exc.colno})",
                offset=here,
                terminated=ended,
            )
        except ValidationError as exc:
            where = ".".join(str(p) for p in exc.errors()[0]["loc"]) or "event"
            yield TraceLine(
                number,
                defect=f"not a valid event ({exc.error_count()} error(s), first at {where})",
                offset=here,
                terminated=ended,
            )
        except (ValueError, TypeError) as exc:
            yield TraceLine(
                number,
                defect=f"not a valid event ({type(exc).__name__})",
                offset=here,
                terminated=ended,
            )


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


#: The organizers' four questions (04 section 9; L67): what it saw, decided, called, got back.
_QUESTIONS: dict[str, tuple[str, ...]] = {
    "saw": ("intake.",),
    "decided": ("triage.result", "plan.updated", "state.transition", "policy.decision", "flag."),
    "called": ("tool.requested", "tool.started", "llm.request"),
    "got back": ("tool.finished", "tool.failed", "llm.response", "llm.attempt"),
}
_MAX_BLOB_LINES = 400


def question_of(event: Event) -> str | None:
    """Which of the four questions an event answers, or None."""
    for name, prefixes in _QUESTIONS.items():
        if any(event.type.value.startswith(prefix) for prefix in prefixes):
            return name
    return None


def _blob_lines(event: Event, layout: Any) -> list[str]:
    """Dereference the event's blob references by hash. A reference that is not exactly 64
    lowercase hex, or whose blob is missing, altered or a symlink, is shown as a defect."""
    from sentinel.audit.blobs import BlobRefused, blob_refs, read_blob

    out: list[str] = []
    for key, ref in blob_refs(event.data):
        if ref is None:
            continue
        try:
            text = read_blob(layout, str(ref)).decode("utf-8", errors="replace")
        except BlobRefused as exc:
            out.append(f"    [{safe_line(key)}: BLOB NOT SHOWN: {safe_line(exc)}]")
            continue
        out.append(f"    [{safe_line(key)} {safe_line(str(ref)[:12])}... {len(text)} chars]")
        shown = text.splitlines()
        out.extend("      | " + safe_line(line, max_line=400) for line in shown[:_MAX_BLOB_LINES])
        if len(shown) > _MAX_BLOB_LINES:
            out.append(f"      | ... {len(shown) - _MAX_BLOB_LINES} more line(s) not shown")
    return out


def _torn_at(lines: Sequence[TraceLine], index: int) -> bool:
    """A defect line is a torn line when it is the last one, or the next event is the
    `trace.torn_tail` marker that names it (14 L183; 16 L-I24)."""
    line = lines[index]
    if line.event is not None:
        return False
    if index == len(lines) - 1:
        return not line.terminated
    nxt = lines[index + 1].event
    return (
        nxt is not None
        and nxt.type is EventType.TRACE_TORN_TAIL
        and nxt.data.get("torn_line_number") == line.number
    )


def render_timeline(
    lines: Sequence[TraceLine],
    *,
    event_types: Sequence[str] | None = None,
    states: Sequence[str] | None = None,
    layout: Any = None,
    questions: bool = False,
) -> str:
    """The timeline of a trace: every event, and every defect flagged in place.

    `event_types` keeps events whose type equals or starts with one of the given names;
    `states` keeps events in those run states; `layout` (a `StorageLayout`) dereferences model
    I/O blobs by hash (`--blobs`); `questions` tags each event with the question it answers.
    A torn line stops the rendering with a TORN LINE banner: nothing past it is shown (L-J19).
    It builds no tool, sandbox, forge or model object (REPLAY-01)."""
    out: list[str] = []
    label = _provenance_label(lines)
    if label is not None:
        out.append(label)
    shown = 0
    for index, line in enumerate(lines):
        if line.event is None:
            if _torn_at(lines, index):
                out.append(
                    f"!! TORN LINE at byte {line.offset} (line {line.number}): "
                    f"{safe_line(line.defect)}; nothing from it on is shown"
                )
                break
            out.append(f"!! line {line.number}: MALFORMED: {safe_line(line.defect)}")
            continue
        event = line.event
        if event_types is not None and not any(
            event.type.value == t or event.type.value.startswith(t) for t in event_types
        ):
            continue
        if states is not None and (event.state is None or event.state.value not in states):
            continue
        text = render_event(event)
        if questions:
            tag = question_of(event)
            if tag is not None:
                head, _, rest = text.partition("\n")
                text = f"{head}  <{tag}>" + ("\n" + rest if rest else "")
        if layout is not None:
            blob = _blob_lines(event, layout)
            if blob:
                text += "\n" + "\n".join(blob)
        out.append(text)
        shown += 1
    if event_types is not None or states is not None:
        out.append(f"-- filtered: {shown} event(s) shown")
    return "\n".join(out)


#: The provenance labels of a run trace's timeline (05 section 1 rule 3; 13 L48; RT-REC-45).
SCRIPTED_LABEL: Final = "== SCRIPTED trace (offline test model): not a live result =="
LIVE_LABEL: Final = "== LIVE trace (recorded from a live run) =="
UNKNOWN_LABEL: Final = "== PROVENANCE UNKNOWN: this run trace is not marked live or scripted =="


def _provenance_label(lines: Sequence[TraceLine]) -> str | None:
    """The first line of a run trace's timeline, from its `run.created` provenance
    (as replay shows it); None for a trace that does not start with a run event (the system
    trace has no provenance of its own)."""
    first = next((line.event for line in lines if line.event is not None), None)
    if first is None or first.run_id is None:
        return None
    if first.type is EventType.RUN_CREATED:
        value = first.data.get("provenance")
        if value == "scripted":
            return SCRIPTED_LABEL
        if value == "live":
            return LIVE_LABEL
    return UNKNOWN_LABEL
