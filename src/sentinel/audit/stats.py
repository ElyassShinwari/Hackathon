# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Read-only metrics from run traces (L-F16, L-F35; 09 §10.1; P3-08 item 3).

Every number is derived from the events of the trace file: no model, tool, forge, network or
Docker call, and nothing is written. The hash chain is NOT checked here (`sentinel trace
verify` does that). Event names are the ones the code writes today: `llm.request`,
`llm.response`, `llm.attempt`, `budget.update`, `policy.decision`, `run.created`,
`run.outcome`, `state.transition`.

The J-03 guard rejections are not an event of their own in today's traces, so their count is
always 0 and `guard_rejections_recorded` is False; this module does not invent an event.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sentinel.llm.pricing import UsageCounts, cost_usd

CHAIN_NOTE = "chain not checked here; run `trace verify`"
#: A settled-USD difference above this between the events and the last `budget.update` is shown.
USD_TOLERANCE = Decimal("0.0001")
#: Roles whose conversation is checked for a cache hit on its 2nd turn (09 §9).
CACHED_ROLES = ("reproducer", "fixer")

_ZERO = Decimal(0)


class StatsError(Exception):
    """A trace cannot be read; the message is safe to print."""


@dataclass
class RunStats:
    run_id: str
    path: str
    repo_id: str | None = None
    provenance: str | None = None
    outcome: str | None = None
    reason: str | None = None
    reached_fixing: bool = False
    events: int = 0
    bad_lines: int = 0
    attempts_by_role: dict[str, int] = field(default_factory=dict)
    fallback_attempts: int = 0
    failed_attempts: int = 0
    turns_by_state: dict[str, int] = field(default_factory=dict)
    uncached_input: int = 0
    cache_write: int = 0
    cache_read: int = 0
    output: int = 0
    cache_read_ratio: float | None = None
    cache_miss_conversations: list[str] = field(default_factory=list)
    settled_usd: Decimal | None = None
    usd_source: str = "none"
    budget_usd: Decimal | None = None
    usd_mismatch: bool = False
    wall_seconds: float | None = None
    denies_counted: dict[str, int] = field(default_factory=dict)
    denies_uncounted: dict[str, int] = field(default_factory=dict)
    refusals: dict[str, int] = field(default_factory=dict)
    guard_rejections: dict[str, int] = field(default_factory=dict)
    guard_rejections_recorded: bool = False


def _dec(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _ts(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def read_events(path: Path) -> tuple[list[dict[str, Any]], int]:
    """The event objects of a JSONL trace and the count of lines that are not one."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise StatsError(f"no trace file at {path.name}") from None
    except OSError as exc:
        raise StatsError(f"the trace file {path.name} cannot be read ({exc.strerror})") from None
    events: list[dict[str, Any]] = []
    bad = 0
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if isinstance(obj, dict) and isinstance(obj.get("type"), str):
            events.append(obj)
        else:
            bad += 1
    return events, bad


def _data(event: dict[str, Any]) -> dict[str, Any]:
    data = event.get("data")
    return data if isinstance(data, dict) else {}


def _usage_counts(usage: dict[str, Any]) -> UsageCounts:
    return UsageCounts(
        uncached_input=_int(usage.get("input_tokens")),
        cache_write_5m=_int(usage.get("cache_creation_input_tokens")),
        cache_write_1h=0,
        cache_read=_int(usage.get("cache_read_input_tokens")),
        output=_int(usage.get("output_tokens")),
    )


def _deny_rule_ids(data: dict[str, Any]) -> list[str]:
    rules = data.get("rules")
    ids = {
        str(rule.get("rule_id"))
        for rule in (rules if isinstance(rules, list) else [])
        if isinstance(rule, dict) and rule.get("outcome") == "DENY"
    }
    return sorted(ids) or ["?"]


def run_stats(path: Path) -> RunStats:
    """The metrics of one run trace file."""
    events, bad = read_events(path)
    stats = RunStats(run_id=path.name.removesuffix(".jsonl"), path=str(path), bad_lines=bad)
    stats.events = len(events)
    attempts: Counter[str] = Counter()
    turns: Counter[str] = Counter()
    counted: Counter[str] = Counter()
    uncounted: Counter[str] = Counter()
    refusals: Counter[str] = Counter()
    attempt_usd: list[Decimal] = []
    response_usd: list[Decimal] = []
    computed_usd = _ZERO
    computable = True
    # (role, state visit) -> cache_read of each response of that conversation, in order
    conversations: dict[tuple[str, int], list[int]] = {}
    visit = 0
    first_ts: datetime | None = None
    last_ts: datetime | None = None
    for event in events:
        kind = event["type"]
        data = _data(event)
        if isinstance(event.get("run_id"), str) and event.get("scope") == "run":
            stats.run_id = event["run_id"]
        moment = _ts(event.get("ts"))
        if moment is not None:
            first_ts = moment if first_ts is None else min(first_ts, moment)
            last_ts = moment if last_ts is None else max(last_ts, moment)
        if event.get("state") == "FIXING":
            stats.reached_fixing = True
        if kind == "run.created":
            if isinstance(data.get("provenance"), str):
                stats.provenance = data["provenance"].upper()
        elif kind in ("manager.queued", "manager.admitted") and data.get("repo_id"):
            stats.repo_id = str(data["repo_id"])
        elif kind == "state.transition":
            visit += 1
            if data.get("to_state") == "FIXING":
                stats.reached_fixing = True
        elif kind == "run.outcome":
            stats.outcome = str(data["outcome"]) if data.get("outcome") else None
            stats.reason = str(data["reason"]) if data.get("reason") else None
        elif kind == "llm.request":
            turns[str(event.get("state") or "?")] += 1
        elif kind == "llm.attempt":
            attempts[str(data.get("role") or "?")] += 1
            if data.get("fallback") is True:
                stats.fallback_attempts += 1
            if data.get("outcome") not in (None, "ok"):
                stats.failed_attempts += 1
            usd = _dec(data.get("usd"))
            if usd is not None:
                attempt_usd.append(usd)
        elif kind == "llm.response":
            raw_usage = data.get("usage")
            counts = _usage_counts(raw_usage if isinstance(raw_usage, dict) else {})
            stats.uncached_input += counts.uncached_input
            stats.cache_write += counts.cache_write_5m
            stats.cache_read += counts.cache_read
            stats.output += counts.output
            role = str(data.get("role") or "?")
            conversations.setdefault((role, visit), []).append(counts.cache_read)
            if data.get("refusal_category"):
                refusals[str(data["refusal_category"])] += 1
            usd = _dec(data.get("usd"))
            if usd is not None:
                response_usd.append(usd)
            try:
                computed_usd += cost_usd(str(data.get("model")), counts)
            except (KeyError, ValueError):
                computable = False
        elif kind == "budget.update":
            budget = _dec(data.get("run_settled_usd"))
            if budget is not None:
                stats.budget_usd = budget
        elif kind == "policy.decision" and data.get("decision") == "DENY":
            target = counted if data.get("counted") is True else uncounted
            for rule_id in _deny_rule_ids(data):
                target[rule_id] += 1
    stats.attempts_by_role = dict(sorted(attempts.items()))
    stats.turns_by_state = dict(turns)
    stats.denies_counted = dict(sorted(counted.items()))
    stats.denies_uncounted = dict(sorted(uncounted.items()))
    stats.refusals = dict(sorted(refusals.items()))
    total_in = stats.uncached_input + stats.cache_write + stats.cache_read
    if total_in:
        stats.cache_read_ratio = stats.cache_read / total_in
    for (role, _), reads in sorted(conversations.items(), key=lambda kv: kv[0][1]):
        if role in CACHED_ROLES and len(reads) >= 2 and reads[1] == 0:
            stats.cache_miss_conversations.append(role)
    if attempt_usd:
        stats.settled_usd, stats.usd_source = sum(attempt_usd, _ZERO), "recorded (llm.attempt)"
    elif response_usd:
        stats.settled_usd, stats.usd_source = sum(response_usd, _ZERO), "recorded (llm.response)"
    elif computable and total_in + stats.output:
        stats.settled_usd = computed_usd
        stats.usd_source = "computed from usage (pricing.cost_usd)"
    elif not attempts and not conversations:
        stats.settled_usd, stats.usd_source = _ZERO, "no model call in the trace"
    if stats.settled_usd is not None and stats.budget_usd is not None:
        stats.usd_mismatch = abs(stats.settled_usd - stats.budget_usd) > USD_TOLERANCE
    if first_ts is not None and last_ts is not None:
        stats.wall_seconds = (last_ts - first_ts).total_seconds()
    return stats


@dataclass
class Totals:
    runs: int = 0
    full_runs: int = 0
    settled_usd: Decimal = _ZERO
    runs_without_usd: int = 0
    uncached_input: int = 0
    cache_write: int = 0
    cache_read: int = 0
    output: int = 0
    outcomes: dict[str, int] = field(default_factory=dict)
    usd_mismatches: int = 0


def totals_of(runs: list[RunStats]) -> Totals:
    total = Totals(runs=len(runs))
    outcomes: Counter[str] = Counter()
    for run in runs:
        total.full_runs += run.reached_fixing
        if run.settled_usd is None:
            total.runs_without_usd += 1
        else:
            total.settled_usd += run.settled_usd
        total.uncached_input += run.uncached_input
        total.cache_write += run.cache_write
        total.cache_read += run.cache_read
        total.output += run.output
        outcomes[run.outcome or "NONE"] += 1
        total.usd_mismatches += run.usd_mismatch
    total.outcomes = dict(sorted(outcomes.items()))
    return total


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value


def to_json(runs: list[RunStats]) -> str:
    body = {
        "note": CHAIN_NOTE,
        "runs": [_jsonable(asdict(run)) for run in runs],
        "totals": _jsonable(asdict(totals_of(runs))),
    }
    return json.dumps(body, indent=2, sort_keys=True)


def _kv(values: dict[str, int]) -> str:
    return ",".join(f"{k}:{v}" for k, v in values.items()) or "-"


def render_text(runs: list[RunStats]) -> str:
    lines = [f"trace stats ({CHAIN_NOTE})"]
    for run in runs:
        usd = f"${run.settled_usd:.6f}" if run.settled_usd is not None else "n/a"
        ratio = f"{run.cache_read_ratio:.2f}" if run.cache_read_ratio is not None else "n/a"
        wall = f"{run.wall_seconds:.1f}s" if run.wall_seconds is not None else "n/a"
        reason = f"/{run.reason}" if run.reason else ""
        lines.append(
            f"{run.run_id} {run.repo_id or '-'} {run.provenance or '?'} "
            f"{run.outcome or 'NONE'}{reason} fixing={'yes' if run.reached_fixing else 'no'} "
            f"usd={usd} ({run.usd_source}) wall={wall}"
        )
        lines.append(
            f"  attempts[{_kv(run.attempts_by_role)}] retries={run.failed_attempts} "
            f"fallbacks={run.fallback_attempts} turns[{_kv(run.turns_by_state)}]"
        )
        lines.append(
            f"  tokens in={run.uncached_input} cache_write={run.cache_write} "
            f"cache_read={run.cache_read} out={run.output} cache_ratio={ratio}"
        )
        lines.append(
            f"  deny counted[{_kv(run.denies_counted)}] uncounted[{_kv(run.denies_uncounted)}] "
            f"refusals[{_kv(run.refusals)}] "
            f"guard_rejections={sum(run.guard_rejections.values())}(not recorded in traces)"
        )
        if run.cache_miss_conversations:
            lines.append(
                f"  FLAG cache_read=0 on the 2nd turn: {', '.join(run.cache_miss_conversations)}"
            )
        if run.usd_mismatch and run.settled_usd is not None and run.budget_usd is not None:
            lines.append(
                f"  FLAG settled usd {run.settled_usd} differs from budget.update "
                f"{run.budget_usd} by more than {USD_TOLERANCE}"
            )
        if run.bad_lines:
            lines.append(f"  WARN {run.bad_lines} line(s) are not events")
    t = totals_of(runs)
    missing = f" ({t.runs_without_usd} without usd)" if t.runs_without_usd else ""
    lines.append(
        f"TOTAL runs={t.runs} full_runs={t.full_runs} usd=${t.settled_usd:.6f}{missing} "
        f"tokens in={t.uncached_input} cache_write={t.cache_write} cache_read={t.cache_read} "
        f"out={t.output} outcomes[{_kv(t.outcomes)}]"
    )
    return "\n".join(lines)
