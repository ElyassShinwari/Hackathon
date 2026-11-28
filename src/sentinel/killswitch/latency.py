# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The kill-latency table, built from kill records (P4-02b; 04 §7; 05 §5 K03; 02 §9; REG J-21;
16 L-I19, L-I45; L-K16).

A sample is one kill: the per-step timings of its `kill.completed` event (system trace) joined
with the "request seen" line of its plain-text kill report (P4-02a's format, `render_report`),
which is the one step `kill.completed` does not carry. The join is by value: the report's
printed steps must equal the event's, or the pair is refused (a disagreement is a defect, never
averaged away).

Rules (CLAUDE.md rule 3; 05 §1 rule 3; L-I19):
- Every row says its provenance, `live` or `scripted`. A sample is `scripted` when its caller
  says so or when its kill report names a scripted run; it is never upgraded to `live`.
- Rows give n, p50 and p95 by the nearest-rank method, with the method named; with n < 20 the
  p95 is the largest value, and the table says so (percentiles only where n supports them).
- How each step was measured is a column: request -> seen on the host's wall clock (it can span
  two processes on one host), seen -> each later step on the kill thread's monotonic clock.
- This module writes no target. Targets stay in 04 §7, and the Docker target is written by the
  lead next to measured numbers (L-I19).
- The host is described by its OS, kernel release, machine, CPU count and load average; the host
  name is left out, so an exported table names no machine or person.
"""

from __future__ import annotations

import math
import os
import platform
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from sentinel.killswitch.kill_path import STEP_NAMES

#: The table's steps, in kill-path order: "seen" from the report, the rest from kill.completed.
TABLE_STEPS: Final = ("request_seen", *STEP_NAMES)
#: Below this n the nearest-rank p95 is the largest value; the table says so (L-K16).
P95_MIN_N: Final = 20
WALL_CLOCK: Final = "host wall clock (request -> seen; may span two processes on one host)"
MONOTONIC_CLOCK: Final = "request -> seen on the wall clock, then the kill thread's monotonic clock"

_SEEN_RE = re.compile(r"^  request seen\s+(\d+)\s*$")
_STEP_RE = re.compile(r"^  ([a-z_]+)\s+(-|\d+)\s+(ok|FAILED)\b")
_CHANNEL_RE = re.compile(r"^channel: ([a-z_]+); actor: ([a-z]+); scope: (.+); containers: ([a-z_]+)$")
_BACKEND_RE = re.compile(r"^backend: ([a-z]+); instance: (\S+)$")
_REQUESTED_RE = re.compile(r"^requested at: (\S+) \(from (.+)\)$")
_MEASURED_RE = re.compile(r"^measured how: (.+)$")


class LatencyRecordError(ValueError):
    """A kill report that cannot be read as P4-02a's format, or that disagrees with its
    `kill.completed` event."""


@dataclass(frozen=True)
class ReportFacts:
    """What one plain-text kill report says (P4-02a `render_report`)."""

    channel: str
    scope: str
    backend: str
    instance_id: str
    requested_at: str
    time_source: str
    measured_how: str
    seen_ms: int
    #: Step -> (ms after the request or None, ok), for the steps the report prints.
    steps: Mapping[str, tuple[int | None, bool]]

    @property
    def names_scripted_run(self) -> bool:
        return "scripted" in self.measured_how.rsplit("runs:", 1)[-1]


@dataclass(frozen=True)
class KillSample:
    """One kill's latencies, ms after the request; None = the step did not complete."""

    channel: str
    scope: str
    backend: str
    provenance: str
    steps: Mapping[str, int | None]
    ok: Mapping[str, bool]
    requested_at: str
    time_source: str
    measured_how: str
    #: Where the sample came from (for example "kill report kill-....txt + kill.completed").
    source: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "channel": self.channel,
            "scope": self.scope,
            "backend": self.backend,
            "provenance": self.provenance,
            "requested_at": self.requested_at,
            "time_source": self.time_source,
            "measured_how": self.measured_how,
            "source": self.source,
            "steps_ms": {name: self.steps.get(name) for name in TABLE_STEPS},
            "steps_ok": {name: self.ok.get(name, False) for name in TABLE_STEPS},
        }


def parse_kill_report(text: str) -> ReportFacts:
    """Read P4-02a's plain-text kill report. Raises LatencyRecordError on anything else."""
    found: dict[str, Any] = {}
    steps: dict[str, tuple[int | None, bool]] = {}
    in_latency = False
    for line in text.splitlines():
        if line.startswith("latency per step"):
            in_latency = True
            continue
        if in_latency:
            if not line.startswith("  "):
                in_latency = False
            elif (m := _SEEN_RE.match(line)) is not None:
                found["seen"] = int(m.group(1))
            elif (m := _STEP_RE.match(line)) is not None and m.group(1) in STEP_NAMES:
                at = None if m.group(2) == "-" else int(m.group(2))
                steps[m.group(1)] = (at, m.group(3) == "ok")
            continue
        for key, pattern in (
            ("channel", _CHANNEL_RE),
            ("backend", _BACKEND_RE),
            ("requested", _REQUESTED_RE),
            ("measured", _MEASURED_RE),
        ):
            if key not in found and (m := pattern.match(line)) is not None:
                found[key] = m
    missing = [k for k in ("channel", "backend", "requested", "measured", "seen") if k not in found]
    if missing or not text.startswith("SENTINEL kill report"):
        raise LatencyRecordError(f"not a SENTINEL kill report (missing: {', '.join(missing)})")
    scope_text = found["channel"].group(3)
    return ReportFacts(
        channel=found["channel"].group(1),
        scope="run" if scope_text.startswith("run ") else "global",
        backend=found["backend"].group(1),
        instance_id=found["backend"].group(2),
        requested_at=found["requested"].group(1),
        time_source=found["requested"].group(2),
        measured_how=found["measured"].group(1),
        seen_ms=found["seen"],
        steps=steps,
    )


def completed_steps(completed_data: Mapping[str, Any]) -> dict[str, tuple[int | None, bool]]:
    """Step -> (at_ms, ok) of a `kill.completed` event's `data` (KillCompletedData)."""
    out: dict[str, tuple[int | None, bool]] = {}
    for step in completed_data.get("steps") or ():
        if isinstance(step, Mapping) and step.get("step") in STEP_NAMES:
            at = step.get("at_ms")
            out[str(step["step"])] = (at if isinstance(at, int) else None, bool(step.get("ok")))
    return out


def matches_completed(facts: ReportFacts, completed_data: Mapping[str, Any]) -> bool:
    """True when every step the report prints has the same value in the event."""
    event = completed_steps(completed_data)
    return bool(facts.steps) and all(event.get(name) == value for name, value in facts.steps.items())


def sample_from_records(
    report_text: str,
    completed_data: Mapping[str, Any],
    *,
    provenance: str,
    source: str = "",
) -> KillSample:
    """Join one kill report with its `kill.completed` event. `provenance` is the caller's label
    (`live` only for a live run); a report that names a scripted run makes it `scripted`."""
    if provenance not in ("live", "scripted"):
        raise LatencyRecordError("provenance is live or scripted")
    facts = parse_kill_report(report_text)
    if not matches_completed(facts, completed_data):
        raise LatencyRecordError("the kill report and kill.completed disagree on a step")
    event = completed_steps(completed_data)
    steps: dict[str, int | None] = {"request_seen": facts.seen_ms}
    ok: dict[str, bool] = {"request_seen": True}
    for name in STEP_NAMES:
        at, passed = event.get(name, (None, False))
        steps[name], ok[name] = at, passed
    label = "scripted" if facts.names_scripted_run or provenance == "scripted" else "live"
    return KillSample(
        channel=facts.channel,
        scope=facts.scope,
        backend=str(completed_data.get("backend") or facts.backend),
        provenance=label,
        steps=steps,
        ok=ok,
        requested_at=facts.requested_at,
        time_source=facts.time_source,
        measured_how=facts.measured_how,
        source=source,
    )


def find_completed(
    report_text: str, completed_events: Iterable[Mapping[str, Any]]
) -> Mapping[str, Any] | None:
    """The `data` of the `kill.completed` event whose steps equal the report's, or None."""
    facts = parse_kill_report(report_text)
    for data in completed_events:
        if matches_completed(facts, data):
            return data
    return None


# --- The table ------------------------------------------------------------------------------------


def nearest_rank(values: Sequence[int], q: float) -> int:
    """The nearest-rank percentile: the smallest value with at least q of the values at or below
    it. Needs at least one value."""
    if not values:
        raise ValueError("a percentile needs at least one value")
    ordered = sorted(values)
    rank = max(1, math.ceil(q * len(ordered)))
    return ordered[rank - 1]


def host_facts() -> dict[str, Any]:
    """The host without its name: OS, kernel release, machine, CPUs and the load average."""
    try:
        load = [round(x, 2) for x in os.getloadavg()]
    except OSError:
        load = []
    return {
        "os": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "cpus": os.cpu_count(),
        "load_avg_1_5_15": load,
    }


def host_line(host: Mapping[str, Any]) -> str:
    load = host.get("load_avg_1_5_15") or []
    load_text = "/".join(str(x) for x in load) if load else "unknown"
    return (
        f"{host.get('os')} {host.get('release')} {host.get('machine')}, "
        f"{host.get('cpus')} CPUs, load {load_text}"
    )


@dataclass(frozen=True)
class LatencyRow:
    channel: str
    step: str
    n: int
    p50: int | None
    p95: int | None
    backend: str
    provenance: str
    clock: str
    #: Kills where this step did not complete (they are not in n).
    not_completed: int = 0


@dataclass(frozen=True)
class LatencyTable:
    rows: tuple[LatencyRow, ...]
    date: str
    host: Mapping[str, Any]
    method: str = field(
        default=f"nearest rank; with n < {P95_MIN_N} the p95 is the largest value"
    )

    @property
    def provenances(self) -> tuple[str, ...]:
        return tuple(sorted({r.provenance for r in self.rows}))

    def label(self) -> str:
        if not self.rows:
            return "no kill measured"
        if self.provenances == ("live",):
            return "MEASURED (live runs)"
        return "SCRIPTED: not a live measurement (CLAUDE.md rule 3; 05 §1 rule 3)"

    def as_dict(self) -> dict[str, Any]:
        return {
            "label": self.label(),
            "date": self.date,
            "host": dict(self.host),
            "method": self.method,
            "targets": "none written here (04 §7 targets; the Docker target is set by the lead "
            "from K03, L-I19)",
            "rows": [
                {
                    "channel": r.channel,
                    "step": r.step,
                    "n": r.n,
                    "p50_ms": r.p50,
                    "p95_ms": r.p95,
                    "not_completed": r.not_completed,
                    "backend": r.backend,
                    "provenance": r.provenance,
                    "clock": r.clock,
                }
                for r in self.rows
            ],
        }

    def render(self) -> str:
        lines = [
            f"kill latency table: {self.label()}",
            f"date: {self.date}; host: {host_line(self.host)}",
            f"method: {self.method}; ms after the request; no target is written here (L-I19)",
            f"{'channel':<10} {'step':<18} {'n':>3} {'p50':>6} {'p95':>6} {'backend':<7} "
            f"{'provenance':<9} clock",
        ]
        for r in self.rows:
            p50 = "-" if r.p50 is None else str(r.p50)
            p95 = "-" if r.p95 is None else str(r.p95)
            extra = f" ({r.not_completed} not completed)" if r.not_completed else ""
            lines.append(
                f"{r.channel:<10} {r.step:<18} {r.n:>3} {p50:>6} {p95:>6} {r.backend:<7} "
                f"{r.provenance:<9} {r.clock}{extra}"
            )
        return "\n".join(lines) + "\n"


def build_table(samples: Iterable[KillSample], *, date: str, host: Mapping[str, Any]) -> LatencyTable:
    """One row per (channel, backend, provenance, step); scripted and live never share a row."""
    groups: dict[tuple[str, str, str], list[KillSample]] = {}
    for sample in samples:
        groups.setdefault((sample.channel, sample.backend, sample.provenance), []).append(sample)
    rows: list[LatencyRow] = []
    for (channel, backend, provenance), group in sorted(groups.items()):
        for step in TABLE_STEPS:
            values = [s.steps[step] for s in group if s.steps.get(step) is not None and s.ok.get(step)]
            done = [v for v in values if v is not None]
            rows.append(
                LatencyRow(
                    channel=channel,
                    step=step,
                    n=len(done),
                    p50=nearest_rank(done, 0.50) if done else None,
                    p95=nearest_rank(done, 0.95) if done else None,
                    backend=backend,
                    provenance=provenance,
                    clock=WALL_CLOCK if step == "request_seen" else MONOTONIC_CLOCK,
                    not_completed=len(group) - len(done),
                )
            )
    return LatencyTable(rows=tuple(rows), date=date, host=dict(host))
