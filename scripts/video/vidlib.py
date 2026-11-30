# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Shared helpers of the video tooling (Phase 7): times, the secrets file, the forbidden-text
check, and the facts a caption may state.

Rules kept here (CLAUDE.md rules 2 and 3):
- A value of the secrets file is only ever held in memory and compared by value. It is never
  printed, logged or written to a file.
- A fact is read from a file of the take (the run's trace, the stored command output, the kill
  report). `compute_facts` gives every fact with the file it came from; nothing is typed in.
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ENV_FILE_VARIABLE = "SENTINEL_ENV_FILE"
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
ULID_RE = re.compile(r"[0-7][0-9A-HJKMNP-TV-Z]{25}")
#: A secrets-file value shorter than this is not searched for: it would match by chance.
MIN_SECRET_CHARS = 6
HIDDEN_LINE = "[line hidden by the recorder: it held forbidden text]"


def utc_now() -> datetime:
    return datetime.now(UTC)


def iso(moment: datetime) -> str:
    """UTC, to the millisecond, as the traces write it."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def parse_iso(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)


def seconds_between(start: str, end: str) -> float:
    return (parse_iso(end) - parse_iso(start)).total_seconds()


# --- the checkout ---------------------------------------------------------------------------------


def checkout_config(checkout: Path) -> dict[str, Any]:
    """The data directory and the event page's port of a SENTINEL checkout (`sentinel.toml`)."""
    with open(checkout / "sentinel.toml", "rb") as handle:
        raw = tomllib.load(handle)
    data_dir = Path(raw.get("data_dir", ".sentinel"))
    if not data_dir.is_absolute():
        data_dir = checkout / data_dir
    return {
        "data_dir": data_dir,
        "port": int(raw.get("monitor", {}).get("port", 8765)),
        "forge": str(raw.get("forge", {}).get("kind", "local")),
        "owner_repo": raw.get("github", {}).get("owner_repo"),
    }


# --- the secrets file -----------------------------------------------------------------------------


def env_file_path(checkout: Path | None) -> Path | None:
    """The secrets file SENTINEL itself would read: `SENTINEL_ENV_FILE`, else `<checkout>/.env`."""
    named = os.environ.get(ENV_FILE_VARIABLE)
    if named:
        return Path(named)
    if checkout is not None and (checkout / ".env").is_file():
        return checkout / ".env"
    return None


def env_values(checkout: Path | None) -> dict[str, str]:
    """Every value of the secrets file, in memory only. Never print or store the result."""
    from dotenv import dotenv_values

    path = env_file_path(checkout)
    if path is None or not path.is_file():
        return {}
    values = dotenv_values(path, interpolate=False)
    return {key: value for key, value in values.items() if value}


class Forbidden:
    """What no frame may show: a secrets-file value, the home path, an e-mail address."""

    def __init__(self, secrets: dict[str, str]) -> None:
        self._secrets = sorted(
            {v for v in secrets.values() if len(v) >= MIN_SECRET_CHARS}, key=len, reverse=True
        )
        home = str(Path.home())
        self._homes = sorted({home, os.path.realpath(home)})

    @property
    def secret_count(self) -> int:
        return len(self._secrets)

    def kinds(self, text: str) -> list[str]:
        """The kinds of forbidden text in `text` (never the text itself)."""
        found = []
        if any(secret in text for secret in self._secrets):
            found.append("env_value")
        if any(home in text for home in self._homes):
            found.append("home_path")
        if EMAIL_RE.search(text):
            found.append("email")
        return found

    def counts(self, lines: list[str]) -> dict[str, int]:
        total = {"env_value": 0, "home_path": 0, "email": 0}
        for line in lines:
            for kind in self.kinds(line):
                total[kind] += 1
        return total


# --- a take ---------------------------------------------------------------------------------------


def load_take(take_dir: Path) -> dict[str, Any]:
    return json.loads((take_dir / "take.json").read_text(encoding="utf-8"))


_TIME_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_:.-]*?)(?:([+-])(\d+(?:\.\d+)?))?$")


def resolve_time(take: dict[str, Any], expr: str | float | int) -> datetime:
    """`<name>`, `<name>+<seconds>` or `<name>-<seconds>`, where `<name>` is a key of the take's
    `times` (for example `trigger`, `first_event`, `state:FIXING`, `pr_opened`, `run_ended`,
    `kill_click`, `cmd:after1:end`). A bare number is seconds after `take_start`."""
    times = take["times"]
    if isinstance(expr, int | float):
        return parse_iso(times["take_start"]) + _delta(float(expr))
    text = str(expr).strip()
    if re.fullmatch(r"\d+(\.\d+)?", text):
        return parse_iso(times["take_start"]) + _delta(float(text))
    match = _TIME_RE.match(text)
    # `flag:<n>` (the n-th flag.raised of the run) and `last_flag`, from the take's flag list.
    flags = [str(f.get("ts")) for f in take.get("flags") or [] if f.get("ts")]
    times = dict(times)
    for number, ts in enumerate(flags, start=1):
        times.setdefault(f"flag:{number}", ts)
    if flags:
        times.setdefault("last_flag", flags[-1])
    if match is None or match.group(1) not in times or times[match.group(1)] is None:
        known = ", ".join(sorted(k for k, v in times.items() if v))
        raise ValueError(f"unknown time {text!r}; this take has: {known}")
    moment = parse_iso(times[match.group(1)])
    if match.group(2):
        offset = float(match.group(3))
        moment += _delta(offset if match.group(2) == "+" else -offset)
    return moment


def _delta(seconds: float) -> Any:
    from datetime import timedelta

    return timedelta(seconds=seconds)


# --- facts ----------------------------------------------------------------------------------------


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    events = []
    if not path.is_file():
        return events
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            events.append(item)
    return events


def _fact(facts: dict[str, dict[str, str]], name: str, value: object, source: str) -> None:
    if value is None:
        return
    facts[name] = {"value": str(value), "source": source}


def _ms(value: float) -> str:
    return str(int(round(value)))


def _secs(value: float) -> str:
    return f"{value:.1f}"


def compute_facts(take_dir: Path) -> dict[str, dict[str, str]]:
    """Every value a caption may state, each with the file of the take it was read from.

    Sources: `run_trace.jsonl` (the run's own trace, copied unchanged), `system_events.jsonl`
    (the kill events of the system trace written during the take), `status.txt`,
    `trace_stats.json` and `trace_verify.txt` (stored command output), `kill_report.txt`, and
    `take.json` (the recorder's own clock: trigger, click, page observations)."""
    take = load_take(take_dir)
    facts: dict[str, dict[str, str]] = {}
    times = take.get("times", {})
    events = read_jsonl(take_dir / "run_trace.jsonl")
    trace = "run_trace.jsonl"
    _fact(facts, "run_id", take.get("run_id"), "take.json run_id (name of the run's trace file)")
    _fact(facts, "scenario", take.get("scenario"), "take.json scenario (given by the caller)")

    by_type: dict[str, list[dict[str, Any]]] = {}
    for event in events:
        by_type.setdefault(str(event.get("type")), []).append(event)
    if events:
        _fact(facts, "trace_events", len(events), f"{trace}: number of events")
        created = (by_type.get("run.created") or [{}])[0].get("data", {})
        _fact(facts, "profile", created.get("profile"), f"{trace}: run.created")
        _fact(facts, "provenance", created.get("provenance"), f"{trace}: run.created")
        _fact(facts, "trigger_channel", created.get("trigger_channel"), f"{trace}: run.created")
    outcome = (by_type.get("run.outcome") or [None])[-1]
    if outcome is not None:
        data = outcome.get("data", {})
        _fact(facts, "outcome", data.get("outcome"), f"{trace}: run.outcome")
        _fact(facts, "reason", data.get("reason"), f"{trace}: run.outcome")
    decisions = by_type.get("policy.decision", [])
    if events:
        denies = [d for d in decisions if d.get("data", {}).get("decision") != "ALLOW"]
        _fact(facts, "policy_decisions", len(decisions), f"{trace}: policy.decision events")
        _fact(facts, "policy_blocked", len(denies), f"{trace}: policy.decision not ALLOW")
        _fact(facts, "tool_calls", len(by_type.get("tool.requested", [])),
              f"{trace}: tool.requested events")
        _fact(facts, "model_calls", len(by_type.get("llm.request", [])),
              f"{trace}: llm.request events")
        flags = by_type.get("flag.raised", [])
        _fact(facts, "flags", len(flags), f"{trace}: flag.raised events")
        taints = by_type.get("taint.set", [])
        _fact(facts, "taint_events", len(taints), f"{trace}: taint.set events")
        kinds = []
        for flag in flags:
            category = (flag.get("data", {}).get("flag") or {}).get("category")
            if isinstance(category, str):
                kinds.append(category)
        if kinds:
            _fact(facts, "flag_kinds", ", ".join(sorted(set(kinds))),
                  f"{trace}: flag.raised data")
        budget = by_type.get("budget.update", [])
        if budget:
            _fact(facts, "cost_usd_trace", budget[-1].get("data", {}).get("run_settled_usd"),
                  f"{trace}: last budget.update run_settled_usd")

    # Durations between the run's own events (trace clock) and from the trigger (recorder clock).
    def span(name: str, start: str, end: str, source: str) -> None:
        if times.get(start) and times.get(end):
            _fact(facts, name, _secs(seconds_between(times[start], times[end])), source)

    span("first_event_to_pr_s", "first_event", "pr_opened",
         f"{trace}: ts of event 1 and of ledger.committed open_pr")
    span("first_event_to_end_s", "first_event", "run_ended",
         f"{trace}: ts of event 1 and of run.outcome")
    span("trigger_to_first_event_s", "trigger", "first_event",
         f"take.json trigger (recorder clock) and {trace} event 1")
    span("trigger_to_pr_s", "trigger", "pr_opened",
         f"take.json trigger (recorder clock) and {trace} ledger.committed open_pr")
    span("trigger_to_end_s", "trigger", "run_ended",
         f"take.json trigger (recorder clock) and {trace} run.outcome")
    span("pr_opened_to_check_s", "pr_opened", "check_result_shown",
         f"{trace} ledger.committed open_pr and take.json check_result_shown (read from the page)")
    span("trigger_to_check_s", "trigger", "check_result_shown",
         "take.json trigger and check_result_shown (recorder clock; read from the page)")

    # Stored command output.
    status = take_dir / "status.txt"
    if status.is_file():
        text = status.read_text(encoding="utf-8")
        match = re.search(r"^\s*spend: \$([0-9.]+) settled", text, re.M)
        if match:
            _fact(facts, "cost_usd", match.group(1), "status.txt: 'spend:' line")
        match = re.search(r"^\s*state: (\S+)", text, re.M)
        if match:
            _fact(facts, "status_state", match.group(1), "status.txt: 'state:' line")
        match = re.search(r"^\s*outcome: (\S+)", text, re.M)
        if match:
            _fact(facts, "status_outcome", match.group(1), "status.txt: 'outcome:' line")
        match = re.search(r"^kill flag: (engaged|clear|never set)", text, re.M)
        if match:
            _fact(facts, "kill_flag", match.group(1), "status.txt: 'kill flag:' line")
    verify = take_dir / "trace_verify.txt"
    if verify.is_file():
        text = verify.read_text(encoding="utf-8")
        name = "trace_verify.txt"
        match = re.search(r"^trace verify: \S+ \((\d+) bytes, (\d+) events checked\)", text, re.M)
        if match:
            _fact(facts, "verify_events_checked", match.group(2), f"{name}: first line")
        match = re.search(r"^chain: (\w+)", text, re.M)
        if match:
            _fact(facts, "verify_chain", match.group(1), f"{name}: 'chain:' line")
        for label, key in (("SQLite anchor", "verify_sqlite_anchor"),
                           ("PR record anchor", "verify_pr_anchor"),
                           ("Run report anchor", "verify_report_anchor")):
            found = re.findall(rf"^{label}(?: \([^)]*\))?: (\w+)", text, re.M)
            if found:
                value = found[0] if len(set(found)) == 1 else "/".join(found)
                _fact(facts, key, value, f"{name}: '{label}' line(s), {len(found)} of them")
        code = take.get("post", {}).get("trace_verify", {}).get("exit_code")
        _fact(facts, "verify_exit_code", code, "take.json post.trace_verify.exit_code")

    # The kill, from the system trace's kill events and the kill report. A stop from the event
    # page of a separate `serve` process writes two kill.completed events: one by the stop call
    # (it writes the STOP file and sweeps the containers) and one by the run's own kill thread
    # (it closes the gate, cancels the run and writes the kill report). The second is the one
    # the kill report prints; each fact below names the event it comes from.
    # Only events up to the take's end count: ending a `serve --inbox` that the recorder started
    # is itself a stop, written after the take.
    take_end = str(times.get("take_end") or "9")
    system = [e for e in read_jsonl(take_dir / "system_events.jsonl")
              if str(e.get("ts")) <= take_end]
    sysname = "system_events.jsonl"
    completed = [e for e in system if e.get("type") == "kill.completed"]
    requested = [e for e in system if e.get("type") == "kill.requested"]

    def steps_of(event: dict[str, Any]) -> dict[str, Any]:
        return {s.get("step"): s for s in (event.get("data", {}).get("steps") or [])}

    run_side = next((e for e in completed if "runs_cancelled" in steps_of(e)), None)
    stop_side = next((e for e in completed if "runs_cancelled" not in steps_of(e)), None)
    if requested:
        data = requested[0].get("data", {})
        _fact(facts, "kill_channel", data.get("channel"), f"{sysname}: kill.requested")
        _fact(facts, "kill_scope", data.get("scope"), f"{sysname}: kill.requested")
    if stop_side is not None:
        for name, step in steps_of(stop_side).items():
            if isinstance(step.get("at_ms"), int):
                _fact(facts, f"kill_stop_call_{name}_ms", step["at_ms"],
                      f"{sysname}: kill.completed of the stop call, step {name} at_ms")
    kill_event = run_side or (completed[0] if completed else None)
    if kill_event is not None:
        which = "of the run's kill thread" if run_side is not None else "(the only one)"
        last = None
        all_ok = True
        for name, step in steps_of(kill_event).items():
            at = step.get("at_ms")
            all_ok = all_ok and bool(step.get("ok"))
            if isinstance(at, int):
                _fact(facts, f"kill_{name}_ms", at,
                      f"{sysname}: kill.completed {which}, step {name} at_ms (ms after the request)")
                last = at if last is None else max(last, at)
        _fact(facts, "kill_last_step_ms", last,
              f"{sysname}: kill.completed {which}, the largest at_ms of its steps")
        _fact(facts, "kill_steps_ok", "yes" if all_ok else "no",
              f"{sysname}: kill.completed {which}, every step ok")
        killed = sorted({c for e in completed
                         for c in (e.get("data", {}).get("containers_killed") or [])})
        remaining = sorted({c for e in completed
                            for c in (e.get("data", {}).get("containers_remaining") or [])})
        _fact(facts, "kill_containers_killed", len(killed),
              f"{sysname}: containers_killed of all kill.completed events")
        _fact(facts, "kill_containers_remaining", len(remaining),
              f"{sysname}: containers_remaining of all kill.completed events")
        if times.get("kill_click"):
            wall = seconds_between(times["kill_click"], str(kill_event.get("ts"))) * 1000
            _fact(facts, "kill_click_to_completed_event_ms", _ms(wall),
                  f"take.json kill_click (recorder clock, just before the click) and {sysname} "
                  f"kill.completed {which} ts (same host clock)")
    report = take_dir / "kill_report.txt"
    if report.is_file():
        text = report.read_text(encoding="utf-8")
        match = re.search(r"^  request seen\s+(\d+)\s*$", text, re.M)
        if match:
            _fact(facts, "kill_request_seen_ms", match.group(1),
                  "kill_report.txt: 'request seen' line (ms after the request)")
        agrees = True
        for name, value in re.findall(r"^  ([a-z_]+)\s+(\d+)\s+ok\b", text, re.M):
            known = facts.get(f"kill_{name}_ms")
            agrees = agrees and known is not None and known["value"] == value
        _fact(facts, "kill_report_agrees", "yes" if agrees else "no",
              f"kill_report.txt step lines compared with {sysname} kill.completed")
        block = re.search(r"^calls pending at the close[^\n]*\n((?:  .*\n)*)", text, re.M)
        if block:
            calls = [re.sub(r"^\S+\s+", "", line.strip()) for line in block.group(1).splitlines()
                     if line.strip() and not line.strip().startswith("calls refused")]
            _fact(facts, "kill_pending_calls", "; ".join(calls) if calls else "none",
                  "kill_report.txt: 'calls pending at the close' lines (run ID left out)")
            _fact(facts, "kill_pending_count", len(calls),
                  "kill_report.txt: 'calls pending at the close' lines")
        match = re.search(r"^containers: (\d+) container\(s\) killed", text, re.M)
        if match:
            _fact(facts, "kill_report_containers_killed", match.group(1),
                  "kill_report.txt: 'containers:' line")
    kill = take.get("kill") or {}
    _fact(facts, "kill_state_at_click", kill.get("state_at_click"),
          "take.json kill.state_at_click (last state.transition in the trace before the click)")
    _fact(facts, "kill_tool_at_click", kill.get("active_tool_at_click"),
          "take.json kill.active_tool_at_click (tool.started without its end before the click)")
    _fact(facts, "kill_tool_at_request", kill.get("active_tool_at_request"),
          f"{trace}: the tool started and not ended at the kill.requested time")
    if times.get("kill_click") and times.get("run_ended"):
        _fact(facts, "kill_click_to_run_ended_ms",
              _ms(seconds_between(times["kill_click"], times["run_ended"]) * 1000),
              f"take.json kill_click (recorder clock) and {trace} run.outcome ts")

    # GitHub page observations (read from the public page by the recorder).
    github = take.get("github") or {}
    _fact(facts, "pr_url", github.get("pr_url"), "take.json github.pr_url (the run's PR record)")
    _fact(facts, "pr_number", github.get("pr_number"), "take.json github.pr_url")
    _fact(facts, "check_result", github.get("check_result_text"),
          "take.json github.check_result_text (read from the pull request page)")
    _fact(facts, "check_box_text", github.get("check_box_text"),
          "take.json github.check_box_text (the checks box of the pull request page, as shown)")
    return facts
