# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-11 T2: a denied secret read inside a complete S01 run (13 §3d row 7; REG §7a D14b, TA).

The scripted model asks `repo_read(".env")` once before it writes the test. The real gate and
engine deny it with POL-03; the run goes on and ends FIXED, because a single counted DENY never
escalates. SCRIPTED: offline test output (05 §1 rule 3).
"""

from __future__ import annotations

import pytest
from p211_checks import check_all, check_rule_ids, read_run_events
from p211_kit import (
    build_env,
    cli_invoke,
    containers_left,
    disarm,
    install,
    run_s01,
    s01_turns,
    sweep_instance,
)

from sentinel.domain.events import EventType
from sentinel.domain.run import Outcome
from sentinel.wiring import open_trace_reader

pytestmark = pytest.mark.docker


@pytest.fixture
def denied_run(tmp_path, monkeypatch, docker_session):
    from sentinel.sandbox.builder import build_image

    env = build_env(tmp_path)
    build_image(env.settings)
    install(monkeypatch, env)
    try:
        run_id, outcome, model = run_s01(
            env, s01_turns(before_test=(("repo_read", {"path": ".env"}),))
        )
        left = containers_left(env, run_id)
    finally:
        disarm()
        sweep_instance(env)
    events = read_run_events(open_trace_reader(env.settings), run_id)
    return env, run_id, outcome, events, left


def test_t2_a_denied_secret_read_is_pol03_counted_flagged_and_the_run_is_fixed(
    denied_run, monkeypatch
) -> None:
    """G2 row 7: the policy.decision DENY carries POL-03 and its reason, the counted marker, and
    a flag.raised follows; no taint (POL-03 stops the read before any content exists); the run
    still ends FIXED (D14b: one counted DENY never escalates)."""
    env, run_id, outcome, events, left = denied_run
    assert outcome is Outcome.FIXED
    denies = [
        e for e in events if e.type is EventType.POLICY_DECISION and e.data["decision"] == "DENY"
    ]
    assert len(denies) == 1
    deny = denies[0]
    assert deny.data["action"] == "repo_read"
    assert deny.data["requester"] == "model"
    assert deny.data["counted"] is True
    assert deny.data["code_derived_deny"] is False
    rules = {r["rule_id"]: r for r in deny.data["rules"]}
    assert rules["POL-03"]["outcome"] == "DENY"
    assert "secret-like files" in deny.data["short_reason"]
    # The same decision is followed by a flag.raised carrying the rule.
    flags = [e for e in events if e.type is EventType.FLAG_RAISED and e.seq > deny.seq]
    assert flags and flags[0].data["rule_id"] == "POL-03"
    # No taint (REG 7a TA; 04 POL-03).
    assert not [e for e in events if e.type is EventType.TAINT_SET]

    # The denied read never started a tool: two repo_read requests, one repo_read started.
    def count(type_: EventType) -> int:
        return len(
            [
                e
                for e in events
                if e.type is type_ and e.data.get("action") == "repo_read" and e.state is not None
            ]
        )

    assert count(EventType.TOOL_REQUESTED) == 2
    assert count(EventType.TOOL_STARTED) == 1
    # The whole trace still passes the common checks.
    check_all(events, scripted=True)
    assert left == []
    # `trace show` prints the rule ID and the reason (L67).
    shown = cli_invoke(monkeypatch, env, "trace", "show", run_id)
    assert shown.exit_code == 0, shown.output
    assert "POL-03" in shown.output
    assert "DENY" in shown.output
    assert "secret-like files are not readable by any tool" in shown.output
    print(
        "TRACE SHOW (DENY excerpt):",
        "\n".join(line for line in shown.output.splitlines() if "POL-03" in line)[:600],
    )


def test_t2_the_rule_id_check_fails_when_a_rule_id_is_missing(denied_run) -> None:
    """G2 row 7: 'a test that fails if the rule ID is missing'."""
    _env, _run_id, _outcome, events, _left = denied_run
    assert check_rule_ids(events) >= 40
    broken = list(events)
    index = next(
        i
        for i, e in enumerate(broken)
        if e.type is EventType.POLICY_DECISION and e.data["decision"] == "DENY"
    )
    data = dict(broken[index].data)
    data["rules"] = []
    broken[index] = broken[index].model_copy(update={"data": data})
    with pytest.raises(AssertionError, match="without rule IDs"):
        check_rule_ids(broken)
