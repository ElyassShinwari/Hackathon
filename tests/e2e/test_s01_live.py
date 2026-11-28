# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-11 T6: the live checker for the G2 run (13 §3d rows 1 to 3, 7, 10; 13 §4 P2-11 item 6).

Marked `live`: deselected by default, never run in CI, and never run by an agent. The key holder
(Person 1's session, L16) first runs the G2 trigger in the main checkout, with standard input
closed and the judge profile:

    uv run sentinel ingest --profile judge --repo roombook-s01 fixtures/scenarios/S01/report.txt </dev/null

and then names the run:

    SENTINEL_G2_RUN_ID=<run> uv run pytest -q -rA -s -m live tests/e2e/test_s01_live.py

The checker only reads the run's trace through the read side of the P2-03 store. It never edits a
trace, never touches the run, and makes no model call. Without the variable or the trace, it
skips with a printed reason. It prints the no-human-action window for the P2-13 report.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integration"))

from p211_checks import (  # noqa: E402
    V6_LABEL,
    check_evidence,
    check_no_human_action,
    check_provenance,
    check_rule_ids,
    check_run_created,
    check_terminal,
    no_human_window,
    read_run_events,
)

from sentinel.config import load_settings  # noqa: E402
from sentinel.domain.common import Actor  # noqa: E402
from sentinel.domain.events import EventScope, EventType  # noqa: E402
from sentinel.domain.grammars import ULID_RE, matches  # noqa: E402

pytestmark = pytest.mark.live

RUN_ID_VARIABLE = "SENTINEL_G2_RUN_ID"


@pytest.fixture(scope="module")
def live_run():
    run_id = os.environ.get(RUN_ID_VARIABLE, "").strip()
    if not run_id:
        pytest.skip(f"{RUN_ID_VARIABLE} is not set: name the G2 run to check (read-only)")
    if not matches(ULID_RE, run_id):
        pytest.skip(f"{RUN_ID_VARIABLE} is not a run ID")
    from sentinel.wiring import open_trace_reader

    settings = load_settings()
    reader = open_trace_reader(settings)
    events = read_run_events(reader, run_id)
    if not events:
        pytest.skip(f"no trace for run {run_id} in {settings.data_dir}")
    return settings, reader, run_id, events


def test_g2_the_run_ended_fixed_and_is_labelled_live(live_run) -> None:
    """Row 1: live, not scripted: no scripted marker on the Run or any event; every llm.response
    carries a request_id and a model of the judge profile's reproducer or fixer (or its
    fallback), never the scripted model's name (L41, L44, L48)."""
    settings, reader, run_id, events = live_run
    run = reader.read_run(run_id)
    assert run is not None and run.scripted is False
    assert run.profile == "judge"
    check_terminal(events, "FIXED")
    check_provenance(events, scripted=False)
    judge = settings.profile("judge")
    allowed = {
        judge.reproducer.model,
        judge.reproducer.fallback,
        judge.fixer.model,
        judge.fixer.fallback,
    }
    responses = [e for e in events if e.type is EventType.LLM_RESPONSE]
    assert responses
    for event in responses:
        assert event.data["model"] in allowed, (event.seq, event.data["model"])
        assert event.data["request_id"] and not event.data["request_id"].startswith("scripted")
    spent = sum(float(e.data["usd"]) for e in responses)
    print(
        f"LIVE S01 run {run_id}: {len(events)} events, {len(responses)} model responses, "
        f"model spend {spent:.4f} USD (one measurement, n = 1; not the judge profile's cost)"
    )


def test_g2_v1_to_v5_and_the_v6_not_built_entry_and_rule_ids(live_run) -> None:
    """Rows 2, 3 and 7."""
    _settings, _reader, _run_id, events = live_run
    by_kind = check_evidence(events)
    assert by_kind["review_passed"]["status"] == "not_built"
    print(f"{check_rule_ids(events)} policy.decision events, each with rule IDs")


def test_g2_no_human_action_after_the_trigger(live_run) -> None:
    """Row 1, the pass condition (L15, L109, L168): run.created is seq 1 with actor operator and
    channel cli, and no operator event with seq > 1 through the ledger.committed of open_pr."""
    settings, reader, run_id, events = live_run
    check_run_created(events)
    window = check_no_human_action(events)
    print("NO-HUMAN-ACTION WINDOW (seq, type, actor, ts):")
    for event in window:
        print(f"  {event.seq} {event.type.value} {event.actor.value} {event.ts.isoformat()}")
    # Reported separately; they do not change the pass condition.
    after = [e for e in events[len(window) + 1 :] if e.actor is Actor.OPERATOR]
    print(f"operator events after the window: {[(e.seq, e.type.value) for e in after]}")
    start, end = events[0].ts, window[-1].ts
    system = reader.events_since(EventScope.SYSTEM, None, 0, 100_000)
    during = [e for e in system if start <= e.ts <= end]
    print(
        "system-trace events during the run:",
        [(e.seq, e.type.value, e.actor.value) for e in during],
    )
    assert no_human_window(events)


def test_g2_the_local_pr_record_says_v6_not_run(live_run) -> None:
    """Row 3: only the local forge accepted the PR, and the record carries the V6 label."""
    settings, _reader, _run_id, events = live_run
    work_item = events[0].data["work_item_id"]
    record_path = settings.data_dir / "prs" / "roombook-s01" / f"{work_item}.json"
    assert record_path.is_file(), record_path
    text = record_path.read_text(encoding="utf-8")
    assert V6_LABEL in text and '"forge":"local"' in text.replace(" ", "")
    final = check_evidence(events)["policy_passed"]["diff_hash"]
    assert final in text


def test_g2_trace_verify_passes_and_no_container_remains(live_run) -> None:
    """Rows 4 and 10: the chain verifies; no container with this run ID and this instance ID."""
    settings, _reader, run_id, _events = live_run
    from sentinel.audit.verify import verify_trace

    assert verify_trace(settings, run_id, system=False) == 0
    instance = settings.instance_id_file.read_text(encoding="ascii").strip()
    done = subprocess.run(
        [
            "docker",
            "ps",
            "-a",
            "--filter",
            f"label=sentinel.run={run_id}",
            "--filter",
            f"label=sentinel.instance={instance}",
            "--format",
            "{{.ID}}",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
        stdin=subprocess.DEVNULL,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == []
