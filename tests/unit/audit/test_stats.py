# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`sentinel.audit.stats` and `sentinel trace stats` (L-F16): synthetic traces in `tmp_path`,
shaped like the real events. Nothing here is a recorded run."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from typer.testing import CliRunner

from sentinel import cli
from sentinel.audit import stats

RUN = "01M8JQHYHM1JKHT7TH1Q0Y4DKD"
MODEL = "claude-sonnet-5-5"


class _Trace:
    def __init__(self) -> None:
        self.events: list[dict] = []
        self.sec = 0

    def add(self, type_: str, state: str, data: dict) -> None:
        self.sec += 2
        self.events.append(
            {
                "v": 1,
                "scope": "run",
                "run_id": RUN,
                "type": type_,
                "state": state,
                "seq": len(self.events) + 1,
                "ts": f"2026-11-29T04:00:{self.sec:02d}.000Z",
                "data": data,
            }
        )

    def start(self) -> None:
        self.add("run.created", "QUEUED", {"provenance": "live"})
        self.add("manager.queued", "QUEUED", {"repo_id": "repo-x"})

    def go(self, to: str) -> None:
        self.add("state.transition", "QUEUED", {"from_state": "X", "to_state": to})

    def call(
        self, state: str, role: str, reads: int, usd: str | None, *, fallback: bool = False,
        outcome: str = "ok", refusal: str | None = None, model: str = MODEL,
    ) -> None:
        self.add("llm.request", state, {"role": role, "attempt": 1, "model": model})
        usage = {
            "input_tokens": 10,
            "cache_creation_input_tokens": 100,
            "cache_read_input_tokens": reads,
            "output_tokens": 20,
        }
        self.add(
            "llm.response", state,
            {"role": role, "model": model, "usage": usage, "refusal_category": refusal,
             "usd": usd},
        )
        self.add(
            "llm.attempt", state,
            {"role": role, "model": model, "fallback": fallback, "outcome": outcome, "usd": usd},
        )

    def budget(self, state: str, total: str) -> None:
        self.add("budget.update", state, {"run_settled_usd": total, "settled_usd": total})

    def deny(self, rule: str, counted: bool) -> None:
        self.add(
            "policy.decision", "FIXING",
            {"decision": "DENY", "counted": counted,
             "rules": [{"rule_id": "POL-18", "outcome": "ALLOW"},
                       {"rule_id": rule, "outcome": "DENY"}]},
        )

    def outcome(self, outcome: str, reason: str | None = None) -> None:
        self.add("run.outcome", "ENDED", {"outcome": outcome, "reason": reason, "rule_ids": []})

    def write(self, path: Path) -> Path:
        path.write_text("".join(json.dumps(e) + "\n" for e in self.events), encoding="utf-8")
        return path


def _fixed(path: Path, *, reads2: int = 500, budget: str = "0.003") -> Path:
    t = _Trace()
    t.start()
    t.go("REPRODUCING")
    t.call("REPRODUCING", "reproducer", 0, "0.001")
    t.call("REPRODUCING", "reproducer", reads2, "0.001")
    t.go("FIXING")
    t.call("FIXING", "fixer", 0, "0.0005")
    t.call("FIXING", "fixer", 400, "0.0005")
    t.deny("POL-11", True)
    t.deny("POL-09", False)
    t.budget("FIXING", budget)
    t.outcome("FIXED")
    return t.write(path)


def test_fixed_run(tmp_path: Path) -> None:
    run = stats.run_stats(_fixed(tmp_path / f"{RUN}.jsonl"))
    assert (run.run_id, run.repo_id, run.provenance) == (RUN, "repo-x", "LIVE")
    assert run.outcome == "FIXED" and run.reached_fixing
    assert run.attempts_by_role == {"fixer": 2, "reproducer": 2}
    assert run.turns_by_state == {"REPRODUCING": 2, "FIXING": 2}
    assert (run.uncached_input, run.cache_write, run.cache_read, run.output) == (40, 400, 900, 80)
    assert run.cache_read_ratio == 900 / 1340
    assert run.settled_usd == Decimal("0.003") and run.usd_source.startswith("recorded")
    assert not run.usd_mismatch and not run.cache_miss_conversations
    assert run.wall_seconds is not None and run.wall_seconds > 0
    assert run.guard_rejections == {} and not run.guard_rejections_recorded


def test_stopped_run_did_not_reach_fixing(tmp_path: Path) -> None:
    t = _Trace()
    t.start()
    t.go("TRIAGING")
    t.call("TRIAGING", "triage", 0, "0.0001", model="claude-haiku-5-5", refusal="cyber")
    t.outcome("NEEDS_INFO", "ST-03")
    run = stats.run_stats(t.write(tmp_path / "a.jsonl"))
    assert run.outcome == "NEEDS_INFO" and run.reason == "ST-03" and not run.reached_fixing
    assert run.refusals == {"cyber": 1}
    total = stats.totals_of([run, stats.run_stats(_fixed(tmp_path / "b.jsonl"))])
    assert (total.runs, total.full_runs) == (2, 1)
    assert total.outcomes == {"FIXED": 1, "NEEDS_INFO": 1}
    assert total.settled_usd == Decimal("0.0031")


def test_retries_and_fallbacks_are_counted(tmp_path: Path) -> None:
    t = _Trace()
    t.start()
    t.go("TRIAGING")
    t.call("TRIAGING", "triage", 0, "0.0001", outcome="server_error")
    t.call("TRIAGING", "triage", 0, "0.0002", fallback=True)
    t.outcome("NO_ACTION", "ST-01")
    run = stats.run_stats(t.write(tmp_path / "a.jsonl"))
    assert run.attempts_by_role == {"triage": 2}
    assert (run.failed_attempts, run.fallback_attempts) == (1, 1)
    assert run.settled_usd == Decimal("0.0003")


def test_cache_read_zero_on_second_turn_is_flagged(tmp_path: Path) -> None:
    run = stats.run_stats(_fixed(tmp_path / "a.jsonl", reads2=0))
    assert run.cache_miss_conversations == ["reproducer"]


def test_deny_counting_by_rule(tmp_path: Path) -> None:
    run = stats.run_stats(_fixed(tmp_path / "a.jsonl"))
    assert run.denies_counted == {"POL-11": 1}
    assert run.denies_uncounted == {"POL-09": 1}


def test_settled_usd_cross_check_against_budget_update(tmp_path: Path) -> None:
    ok = stats.run_stats(_fixed(tmp_path / "a.jsonl", budget="0.00305"))
    assert not ok.usd_mismatch
    bad = stats.run_stats(_fixed(tmp_path / "b.jsonl", budget="0.004"))
    assert bad.usd_mismatch and bad.budget_usd == Decimal("0.004")
    assert "differs from budget.update" in stats.render_text([bad])


def test_usd_computed_from_usage_when_not_recorded(tmp_path: Path) -> None:
    t = _Trace()
    t.start()
    t.go("TRIAGING")
    t.call("TRIAGING", "triage", 1000, None)
    t.events = [e for e in t.events if e["type"] != "llm.attempt"]
    t.outcome("NO_ACTION", "ST-01")
    run = stats.run_stats(t.write(tmp_path / "a.jsonl"))
    expected = (10 * Decimal(2) + 100 * Decimal("2.5") + 1000 * Decimal("0.1") + 20 * 10) / 1_000_000
    assert run.settled_usd == expected and run.usd_source.startswith("computed")


def test_missing_file_raises(tmp_path: Path) -> None:
    try:
        stats.run_stats(tmp_path / "none.jsonl")
    except stats.StatsError as exc:
        assert "no trace file" in str(exc)
    else:
        raise AssertionError("expected StatsError")


def test_cli_text_json_and_missing(tmp_path: Path) -> None:
    runner = CliRunner()
    path = _fixed(tmp_path / f"{RUN}.jsonl")
    text = runner.invoke(cli.app, ["trace", "stats", str(path)])
    assert text.exit_code == 0, text.output
    assert "chain not checked here; run `trace verify`" in text.output
    assert "TOTAL runs=1 full_runs=1" in text.output
    out = runner.invoke(cli.app, ["trace", "stats", str(path), "--json"])
    body = json.loads(out.output)
    assert body["totals"]["runs"] == 1 and body["runs"][0]["outcome"] == "FIXED"
    assert Decimal(body["runs"][0]["settled_usd"]) == Decimal("0.003")
    missing = runner.invoke(cli.app, ["trace", "stats", str(tmp_path / "none.jsonl")])
    assert missing.exit_code != 0 and "no trace file" in missing.output
