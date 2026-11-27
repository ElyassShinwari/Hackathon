# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`sentinel trace verify`: check the HMAC chain of one trace (P2-17; 04 §9; 13 §2 L34, L68;
14 L81, L82, L83, L90; 16 L-I24).

What it does: reads one trace file read-only and, event by event, checks the Event model, that
`seq` follows its predecessor, that `prev_hash` is the predecessor's hash (the genesis hash for
the first event), and that the HMAC recomputes under the audit key (P2-03's `Chain`; no second
canonicalisation). Failures are classed: `edit`, `gap`, `reorder`, `duplicate`, `chain_break`,
`bad_key`, `torn_line`, `torn_tail`, `malformed`, `invalid`, `closing`. After a failure the check
resynchronises on the event's own `seq` and `hash`, so the report says how many later events are
also affected. It then compares the head with each anchor that exists (SQLite row, local PR
record; the run report has no recorded head in v0) and prints MATCH, MISMATCH, ABSENT or REBUILT.

The claim is "detects edits and gaps in this trace". It never repairs, rebuilds the SQLite file,
or writes an event.

Honest limits (04 §9 Claim):

- Someone who holds the audit key and rewrites the trace and every host-side anchor is not
  detected. The PR body on GitHub is the one anchor off the host (P3-04).
- Truncating the tail leaves a valid chain: it is detected only through an anchor. A trace with no
  anchor is verified for chain and gaps only, and the output says so.
- A REBUILT anchor was derived from the same JSONL file, so it is not independent evidence.

Exit codes: 0 chain intact and no anchor MISMATCH; 1 a defect was detected; 2 verification could
not run (no usable key, missing, unreadable or oversized file).
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from pydantic import ValidationError

from sentinel.audit.chain import Chain, ChainKeyError
from sentinel.audit.render import safe_line
from sentinel.config import Settings
from sentinel.domain.events import Event, EventType, TraceTornTailData
from sentinel.domain.forge import PrRecord
from sentinel.storage.layout import StorageLayout
from sentinel.wiring import trace_path

__all__ = ["verify_trace"]

EXIT_OK: Final = 0
EXIT_DEFECT: Final = 1
EXIT_CANNOT_RUN: Final = 2

_MAX_FINDINGS_SHOWN: Final = 20
_MAX_PR_RECORD_BYTES: Final = 1024 * 1024
_HASH_PREFIX: Final = 12

CLAIM: Final = "trace verify detects edits and gaps in this trace"
LIMITS: Final = (
    "limits: this check cannot detect someone who holds the audit key and rewrites the trace and "
    "every host-side anchor; the PR body on GitHub is the one anchor off this host"
)


def _short(value: str | None) -> str:
    return "none" if not value else value[:_HASH_PREFIX]


@dataclass
class _Finding:
    cls: str
    seq: int | None
    line: int | None
    message: str


@dataclass
class _Line:
    number: int
    offset: int
    raw: dict[str, Any] | None = None
    event: Event | None = None
    defect: str | None = None


@dataclass
class _Report:
    findings: list[_Finding] = field(default_factory=list)
    anchors: list[tuple[str, str, str]] = field(default_factory=list)  # (name, status, detail)
    events: int = 0
    last_seq: int | None = None
    last_hash: str | None = None
    outcome: str | None = None
    pr_present: bool = False

    def add(self, cls: str, seq: int | None, line: int | None, message: str) -> None:
        self.findings.append(_Finding(cls, seq, line, message))


def _say(text: str) -> None:
    print(safe_line(text, max_line=300))


def _read_lines(path: Path, max_line_bytes: int) -> tuple[list[_Line], int | None, int]:
    """(lines, torn tail offset or None, torn tail byte count). Streams the file; the torn tail
    is a final run of bytes with no newline, kept out of `lines`."""
    lines: list[_Line] = []
    torn_offset: int | None = None
    torn_bytes = 0
    offset = 0
    with open(path, "rb") as handle:
        for number, raw in enumerate(handle, start=1):
            if not raw.endswith(b"\n"):
                torn_offset, torn_bytes = offset, len(raw)
                break
            line = _Line(number, offset)
            offset += len(raw)
            body = raw[:-1].rstrip(b"\r")
            if len(raw) > max_line_bytes:
                line.defect = f"line is {len(raw)} bytes, over the {max_line_bytes} cap"
            elif not body.strip():
                line.defect = "empty line"
            else:
                try:
                    parsed = json.loads(body)
                except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
                    line.defect = "not valid JSON"
                else:
                    if not isinstance(parsed, dict):
                        line.defect = "not a JSON object"
                    else:
                        line.raw = parsed
                        try:
                            line.event = Event.model_validate(parsed)
                        except (ValidationError, ValueError, TypeError) as exc:
                            where = (
                                ".".join(str(p) for p in exc.errors()[0]["loc"])
                                if isinstance(exc, ValidationError) and exc.errors()
                                else "event"
                            )
                            line.defect = f"not a valid event (first problem at {where})"
            lines.append(line)
    return lines, torn_offset, torn_bytes


def _check_chain(
    lines: list[_Line],
    chain: Chain,
    trace_id: str,
    torn_offset: int | None,
    torn_bytes: int,
    report: _Report,
) -> list[tuple[_Line, Event]]:
    """Run every chain check; return the structurally valid (line, event) pairs in file order."""
    valid = [(ln, ln.event) for ln in lines if ln.event is not None and ln.raw is not None]
    seq_positions: dict[int, list[int]] = {}
    for position, (_, event) in enumerate(valid):
        seq_positions.setdefault(event.seq, []).append(position)

    # Lines that are not events: a torn line (named by a following marker, or line 1) or other.
    marker_lines: dict[int, int] = {}
    for _, event in valid:
        if event.type is EventType.TRACE_TORN_TAIL:
            try:
                data = TraceTornTailData.model_validate(event.data)
            except ValidationError:
                report.add("invalid", event.seq, None, "trace.torn_tail data is not valid")
                continue
            marker_lines[data.torn_line_number] = event.seq
    for ln in lines:
        if ln.defect is None:
            continue
        if ln.number in marker_lines:
            report.add(
                "torn_line",
                None,
                ln.number,
                f"line {ln.number} (byte {ln.offset}) is a torn line kept in place; "
                f"trace.torn_tail at seq {marker_lines[ln.number]} marks it",
            )
        elif ln.number == 1:
            report.add(
                "torn_line",
                None,
                1,
                f"line 1 (byte 0) is not a valid event ({ln.defect}); a torn first line "
                "carries no marker",
            )
        else:
            cls = "invalid" if ln.raw is not None else "malformed"
            report.add(cls, None, ln.number, f"line {ln.number} (byte {ln.offset}): {ln.defect}")
    known_defect_lines = {ln.number for ln in lines if ln.defect is not None}
    for number, seq in marker_lines.items():
        if number not in known_defect_lines:
            report.add(
                "invalid",
                seq,
                None,
                f"trace.torn_tail at seq {seq} names line {number}, which is not a torn line",
            )
    if torn_offset is not None:
        report.add(
            "torn_tail",
            None,
            None,
            f"the file ends in a torn last line ({torn_bytes} bytes from byte {torn_offset}); "
            "it was never acknowledged and is left in place",
        )

    # HMAC and key evidence.
    hmac_ok = [chain.verify_fields(ev_line.raw or {}) for ev_line, _ in valid]
    fingerprint_match: bool | None = None
    for _ev_line, event in valid:
        if event.type is EventType.RUN_CREATED:
            claimed = event.data.get("key_fingerprint")
            if isinstance(claimed, str):
                fingerprint_match = claimed == chain.fingerprint()
            break
    all_fail = bool(valid) and not any(hmac_ok)
    wrong_key = fingerprint_match is False or (
        all_fail and fingerprint_match is None and len(valid) >= 2
    )
    if wrong_key and valid:
        first = valid[0][1]
        why = (
            "the key fingerprint in run.created differs from this key's"
            if fingerprint_match is False
            else "no event's HMAC recomputes"
        )
        report.add(
            "bad_key",
            first.seq,
            valid[0][0].number,
            f"wrong audit key for this trace ({why}); chain not verified",
        )

    expected_seq = 1
    prev_hash = chain.genesis(trace_id)
    for position, (ev_line, event) in enumerate(valid):
        raw = ev_line.raw or {}
        problems: list[tuple[str, str]] = []
        if event.seq != expected_seq:
            if event.seq in {e.seq for _, e in valid[:position]}:
                problems.append(("duplicate", f"seq {event.seq} appears more than once"))
            elif event.seq > expected_seq and any(
                p > position for p in seq_positions.get(expected_seq, [])
            ):
                problems.append(
                    ("reorder", f"seq {event.seq} came where seq {expected_seq} was expected")
                )
            elif event.seq > expected_seq:
                problems.append(
                    (
                        "gap",
                        f"seq {expected_seq}..{event.seq - 1} missing before seq {event.seq}",
                    )
                )
            else:
                problems.append(
                    ("reorder", f"seq {event.seq} came where seq {expected_seq} was expected")
                )
        if event.prev_hash != prev_hash and not (wrong_key and position == 0):
            if not problems:
                problems.append(
                    (
                        "chain_break",
                        f"prev_hash {_short(event.prev_hash)} is not the preceding hash "
                        f"{_short(prev_hash)}",
                    )
                )
        if not hmac_ok[position] and not wrong_key:
            problems.append(
                (
                    "edit",
                    f"HMAC does not recompute (stored {_short(event.hash)}); "
                    "the event was changed or was not written under this key",
                )
            )
        for cls, message in problems:
            report.add(cls, event.seq, ev_line.number, f"{event.type.value}: {message}")
        expected_seq = event.seq + 1
        prev_hash = str(raw.get("hash", event.hash))
        report.events += 1
        report.last_seq, report.last_hash = event.seq, event.hash
        if event.type is EventType.RUN_OUTCOME:
            outcome = event.data.get("outcome")
            report.outcome = outcome if isinstance(outcome, str) else report.outcome

    _check_closing(valid, report)
    return valid


def _check_closing(valid: list[tuple[_Line, Event]], report: _Report) -> None:
    for position, (ev_line, event) in enumerate(valid):
        if event.type is not EventType.TRACE_CLOSED:
            continue
        if position != len(valid) - 1:
            report.add(
                "closing",
                event.seq,
                ev_line.number,
                "events follow trace.closed",
            )
        final_seq = event.data.get("final_seq")
        if final_seq != event.seq - 1:
            report.add(
                "closing",
                event.seq,
                ev_line.number,
                f"trace.closed records final_seq {final_seq} but is seq {event.seq}",
            )


# --- anchors ------------------------------------------------------------------------------------


def _fetch_anchor(layout: StorageLayout, trace_id: str) -> tuple[tuple[Any, ...] | None, str]:
    """(row, why-absent). Read-only; never creates or repairs the database."""
    db_path = layout.db_path
    if not db_path.exists():
        return None, "no index database"
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
        try:
            row = conn.execute(
                "SELECT seq, hash, final, rebuilt FROM traces WHERE trace_id = ?", (trace_id,)
            ).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None, "the index database could not be read"
    if row is None:
        return None, "no row for this trace"
    return tuple(row), ""


def _sqlite_anchor(
    row: tuple[Any, ...] | None, why: str, report: _Report, hash_at: dict[int, str]
) -> None:
    name = "SQLite anchor"
    if row is None:
        report.anchors.append((name, "ABSENT", why))
        return
    seq, head_hash, _final, rebuilt = row
    last_seq, last_hash = report.last_seq or 0, report.last_hash
    detail = (
        f"anchor seq {seq} hash {_short(head_hash)}; file seq {last_seq} hash {_short(last_hash)}"
    )
    if seq == last_seq and head_hash == last_hash:
        status = "REBUILT" if rebuilt else "MATCH"
        report.anchors.append(
            (
                name,
                status,
                detail + (" (derived from this file, not independent)" if rebuilt else ""),
            )
        )
    elif seq > last_seq:
        report.anchors.append(
            (name, "MISMATCH", detail + "; the file is shorter than the anchor (events missing)")
        )
        report.add("anchor", None, None, "SQLite anchor is ahead of the file: tail truncated")
    elif hash_at.get(seq) == head_hash:
        status = "REBUILT" if rebuilt else "MATCH"
        report.anchors.append(
            (name, status, detail + f"; the index lags the file by {last_seq - seq} event(s)")
        )
    else:
        report.anchors.append((name, "MISMATCH", detail))
        report.add("anchor", None, None, "SQLite anchor does not match the event at its seq")


def _pr_anchors(settings: Settings, run_id: str, hash_at: dict[int, str], report: _Report) -> None:
    name = "PR record anchor"
    records_dir = Path(settings.data_dir) / "prs"
    found = 0
    try:
        candidates = sorted(records_dir.glob("*/*.json")) if records_dir.is_dir() else []
    except OSError:
        candidates = []
    for path in candidates:
        try:
            if path.stat().st_size > _MAX_PR_RECORD_BYTES:
                continue
            text = path.read_text(encoding="utf-8")
            doc = json.loads(text)
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict) or doc.get("run_id") != run_id:
            continue
        found += 1
        label = f"{name} ({safe_line(path.name, max_line=60)})"
        try:
            record = PrRecord.model_validate(doc)
        except (ValidationError, ValueError):
            report.anchors.append((label, "MISMATCH", "the record is not a valid PR record"))
            report.add("anchor", None, None, "a PR record for this run is not valid")
            continue
        head = record.chain_head
        if hash_at.get(head.seq) is not None and head.hash == hash_at[head.seq]:
            report.anchors.append(
                (label, "MATCH", f"head seq {head.seq} hash {_short(head.hash)} is in the trace")
            )
        else:
            report.anchors.append(
                (
                    label,
                    "MISMATCH",
                    f"head seq {head.seq} hash {_short(head.hash)} is not an event of this trace",
                )
            )
            report.add("anchor", None, None, "PR record head matches no event of this trace")
    report.pr_present = found > 0
    if not found:
        report.anchors.append((name, "ABSENT", "no PR record for this run"))


# --- entry --------------------------------------------------------------------------------------


def verify_trace(settings: Settings, run_id: str | None, *, system: bool) -> int:
    """Verify one trace; print the result; return the exit code (see the module docstring)."""
    if system == (run_id is not None):
        _say("error: give a run ID, or --system for the system trace")
        return EXIT_CANNOT_RUN
    try:
        chain = Chain(settings.audit_key)
    except ChainKeyError:
        _say("cannot verify: no audit key of at least 32 bytes in the settings")
        return EXIT_CANNOT_RUN
    path = trace_path(settings, None if system else run_id)
    trace_id = "system" if system else str(run_id)
    max_file = settings.trace.max_file_bytes
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        _say(f"cannot verify: no trace file for {safe_line(trace_id, max_line=60)}")
        return EXIT_CANNOT_RUN
    except OSError:
        _say("cannot verify: the trace file cannot be read")
        return EXIT_CANNOT_RUN
    if size > max_file:
        _say(f"cannot verify: the trace file is {size} bytes, over the {max_file} cap")
        return EXIT_CANNOT_RUN

    report = _Report()
    layout = StorageLayout(Path(settings.data_dir))
    # The index row is read before the file: events written in between make the index lag
    # the file (accepted), never run ahead of it.
    anchor_row, anchor_why = _fetch_anchor(layout, trace_id)
    try:
        lines, torn_offset, torn_bytes = _read_lines(path, settings.trace.max_line_bytes)
    except OSError:
        _say("cannot verify: the trace file cannot be read")
        return EXIT_CANNOT_RUN
    valid = _check_chain(lines, chain, trace_id, torn_offset, torn_bytes, report)
    hash_at = {event.seq: event.hash for _, event in valid}
    _sqlite_anchor(anchor_row, anchor_why, report, hash_at)
    if system:
        report.anchors.append(("PR record anchor", "ABSENT", "not applicable to the system trace"))
    else:
        _pr_anchors(settings, str(run_id), hash_at, report)
    report.anchors.append(("Run report anchor", "ABSENT", "no report head is recorded in v0"))

    fixed = report.outcome == "FIXED" and not system
    pr_status = next((s for n, s, _ in report.anchors if n.startswith("PR record")), "ABSENT")
    if fixed and not report.pr_present:
        report.add("anchor", None, None, "FIXED run with no PR record anchor (L90)")

    _print(report, path, trace_id, size, fixed, pr_status)
    return (
        EXIT_DEFECT
        if report.findings or any(s == "MISMATCH" for _, s, _ in report.anchors)
        else EXIT_OK
    )


def _print(
    report: _Report, path: Path, trace_id: str, size: int, fixed: bool, pr_status: str
) -> None:
    _say(f"trace verify: {trace_id} ({size} bytes, {report.events} events checked)")
    _say(f"claim: {CLAIM}")
    if not any(f.cls != "anchor" for f in report.findings):
        _say("chain: intact (every seq, prev_hash and HMAC checks)")
    if report.findings:
        first = report.findings[0]
        where = f"seq {first.seq}" if first.seq is not None else f"line {first.line}"
        _say(f"FAILED: {len(report.findings)} problem(s); the first is at {where} ({first.cls})")
        for finding in report.findings[:_MAX_FINDINGS_SHOWN]:
            tag = f"seq {finding.seq}" if finding.seq is not None else "file"
            _say(f"  [{finding.cls}] {tag}: {finding.message}")
        if len(report.findings) > _MAX_FINDINGS_SHOWN:
            _say(f"  ... and {len(report.findings) - _MAX_FINDINGS_SHOWN} more")
        affected = {f.seq for f in report.findings if f.seq is not None}
        if affected:
            _say(f"  events with a problem: {len(affected)} (seq {min(affected)}..{max(affected)})")
    for name, status, detail in report.anchors:
        _say(f"{name}: {status} - {detail}")
    absent = [n for n, s, _ in report.anchors if s == "ABSENT"]
    if absent:
        _say("NOTE not anchored: " + "; ".join(absent) + ".")
    independent = [s for _, s, _ in report.anchors if s == "MATCH"]
    if not independent:
        _say(
            "NOTE no closed head anchor matched: verified for chain and gaps only; "
            "a truncated tail would not be seen."
        )
    if fixed and pr_status == "ABSENT":
        _say("NOTE FIXED run without a PR record anchor.")
    _say(LIMITS)
