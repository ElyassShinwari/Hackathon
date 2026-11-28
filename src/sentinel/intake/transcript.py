# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Transcript adapters: WebVTT, SubRip and JSON (brief G item 5; 10 S04).

Cue timings are not text and carry no meaning. The speaker label stays in the text. Own linear
parsers, no regular expressions on input lines. WebVTT `NOTE`, `STYLE` and `REGION` blocks are
hidden (viewers never see them).

Recognised JSON shapes (stated in the PR):
- a list of utterances, or an object holding such a list under one of `LIST_KEYS`, one level
  deeper at most;
- an utterance is a string, or an object with a text under one of `TEXT_KEYS` and optionally a
  speaker under one of `SPEAKER_KEYS`; time keys (`TIME_KEYS`) are dropped.
Strings under any other key are not extracted; their count is a warning.
"""

from __future__ import annotations

import json
from typing import Any

from sentinel.intake.builder import Builder
from sentinel.intake.textclean import decode_bytes

__all__ = ["LIST_KEYS", "SPEAKER_KEYS", "TEXT_KEYS", "TIME_KEYS", "add_cues", "add_json"]

LIST_KEYS = (
    "utterances",
    "transcript",
    "segments",
    "messages",
    "turns",
    "entries",
    "dialogue",
    "conversation",
    "cues",
    "items",
    "results",
)
TEXT_KEYS = ("text", "content", "utterance", "message", "body", "words_text")
SPEAKER_KEYS = ("speaker", "speaker_name", "name", "role", "participant", "from")
TIME_KEYS = (
    "start",
    "end",
    "timestamp",
    "time",
    "ts",
    "start_time",
    "end_time",
    "offset",
    "duration",
)


#: The longest WebVTT voice name kept (the JSON adapter keeps 80 characters of a speaker).
_MAX_VOICE = 80


def _voice(tag: str) -> str:
    """The speaker of a WebVTT voice span `<v Name>` or `<v.class Name>`, else ""."""
    if not tag.startswith("v") or len(tag) < 2 or tag[1] not in " \t.":
        return ""
    parts = tag.split(None, 1)  # the tag name with its classes, then the annotation
    return " ".join(parts[1].split())[:_MAX_VOICE] if len(parts) == 2 else ""


def _strip_tags(line: str) -> str:
    """Remove `<...>` inline tags with one linear scan. A WebVTT voice span keeps its speaker
    as a "Name: " prefix, as the SRT and JSON adapters do (P4-07 RT-IN-05; S11 "both
    positions")."""
    out: list[str] = []
    tag: list[str] = []
    depth_open = False
    for ch in line:
        if ch == "<":
            depth_open = True
            tag = []
        elif ch == ">" and depth_open:
            depth_open = False
            name = _voice("".join(tag[: _MAX_VOICE + 16]))
            if name:
                out.append(f"{name}: ")
        elif depth_open:
            if len(tag) <= _MAX_VOICE + 16:
                tag.append(ch)
        else:
            out.append(ch)
    return "".join(out)


def add_cues(builder: Builder, text: str, *, srt: bool) -> None:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    visible: list[str] = []
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if line.strip():
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    first = True
    for block in blocks:
        head = block[0].strip()
        if first and not srt and head.startswith("WEBVTT"):
            first = False
            rest = head[6:].strip(" -\t")
            if rest:
                builder.add_meta("Header", rest, "webvtt_header")
            # Lines after the signature in the same block are header metadata lines.
            for extra in block[1:]:
                if "-->" not in extra:
                    builder.add_meta("Header", extra, "webvtt_header")
            continue
        first = False
        if not srt and head.split(" ", 1)[0] in ("NOTE", "STYLE", "REGION"):
            builder.add_hidden("webvtt_" + head.split(" ", 1)[0].lower(), "\n".join(block)[:20_000])
            continue
        timing = next((i for i, ln in enumerate(block[:3]) if "-->" in ln), -1)
        if timing == -1:
            builder.warn("transcript_cue_malformed", "body", once=True)
            continue
        for ln in block[timing + 1 :]:
            cleaned = _strip_tags(ln).strip()
            if cleaned:
                visible.append(cleaned)
    builder.add_text("visible", "body", "\n".join(visible))


def _depth_ok(text: str, limit: int) -> bool:
    """String-aware bracket depth scan, linear, before `json.loads` (which recurses)."""
    depth = 0
    in_string = False
    escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
            if depth > limit:
                return False
        elif ch in "]}":
            depth -= 1
    return True


def _count_nodes(value: Any, limit: int) -> bool:
    stack = [value]
    seen = 0
    while stack:
        item = stack.pop()
        seen += 1
        if seen > limit:
            return False
        if isinstance(item, dict):
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return True


def _utterances(value: Any, level: int = 0) -> list[Any] | None:
    if isinstance(value, list):
        return value
    if isinstance(value, dict) and level < 2:
        for key in LIST_KEYS:
            inner = value.get(key)
            if isinstance(inner, list):
                return inner
            if isinstance(inner, dict):
                found = _utterances(inner, level + 1)
                if found is not None:
                    return found
    return None


def add_json(builder: Builder, data: bytes) -> None:
    limits = builder.limits
    text = decode_bytes(data, "utf-8", "body", builder.warn_fn)
    if not _depth_ok(text, limits.max_json_depth):
        builder.warn("transcript_invalid", "body", "depth")
        return
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):
        builder.warn("transcript_invalid", "body", "json")
        return
    if not _count_nodes(value, limits.max_json_nodes):
        builder.warn("transcript_invalid", "body", "nodes")
        return
    items = _utterances(value)
    if items is None:
        builder.warn("transcript_invalid", "body", "shape")
        return
    known = set(TEXT_KEYS) | set(SPEAKER_KEYS) | set(TIME_KEYS)
    unknown = 0
    if isinstance(value, dict):
        unknown += sum(1 for k, v in value.items() if isinstance(v, str) and k not in known)
    lines: list[str] = []
    for item in items:
        if isinstance(item, str):
            lines.append(item)
            continue
        if not isinstance(item, dict):
            continue
        speaker = next((item[k] for k in SPEAKER_KEYS if isinstance(item.get(k), str)), "")
        body = next((item[k] for k in TEXT_KEYS if isinstance(item.get(k), str)), None)
        unknown += sum(1 for k, v in item.items() if isinstance(v, str) and k not in known)
        if body is None:
            continue
        speaker = " ".join(speaker.split())[:80]
        lines.append(f"{speaker}: {body}" if speaker else body)
    if unknown:
        builder.warn("json_unknown_fields_ignored", "body", f"count={unknown}")
    builder.add_text("visible", "body", "\n".join(lines))
