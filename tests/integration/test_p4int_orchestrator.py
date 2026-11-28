# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-INT group C: the orchestrator call sites of P4-01, P4-02, P4-04 and P4-05 (16 L-I42).

With P2-16's REAL kill switch: a run that stalls before its first beat is killed by the
watchdog (P4-05r I1: `heartbeats=True` for every run); a per-run kill returns `start_run` at
once (P4-02r M1: `wait_kill`). And the run-level parts: the start refusal reads the host-level
STOP file and the run's own request (call site 3); every blob counts against the run and an
unstored one stops the run (L-J7); V5 is `final_diff.check_final_diff` with the git modes of
the delta (call sites 5, 6); `RunTable.pr_facts` (call site 7, L239); the report's chain head.

SCRIPTED FAULT INJECTION (L-J9): test results only, never a measurement. Offline."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_heartbeat_loop import _spin, _stall_at_first_d14_check  # noqa: E402
from test_matrix_components import (  # noqa: E402
    _contract,  # noqa: F401 - the autouse fixture of the matrix tests
    fixed_script,
    make_harness,
)

from sentinel.domain.common import Actor  # noqa: E402
from sentinel.domain.events import EventType  # noqa: E402
from sentinel.domain.run import KillChannel, KillScope, Outcome  # noqa: E402
from sentinel.killswitch import KillSwitch  # noqa: E402
from sentinel.killswitch.watchdog import Watchdog  # noqa: E402
from sentinel.llm.scripted import ScriptedHang, ScriptedModel  # noqa: E402
from sentinel.orchestrator.machine import delta_modes  # noqa: E402
from sentinel.policy.integrity import DELETED_MODE, check_worktree_integrity_full  # noqa: E402

pytestmark = pytest.mark.usefixtures("_contract")


def _real(stale_after_s: float = 30.0):
    def build(**parts):
        return KillSwitch(
            stop_file=parts["settings"].stop_file,
            state_store=parts["store"],
            event_sink=parts["writer"],
            label_killer=parts["sandbox"],
            ledger_reader=parts["writer"].index,
            report_dir=parts["tmp"] / "kill-reports",
            flag=parts["flag"],
            poll_s=0.05,
            exit_fn=lambda code: None,
            watchdog=Watchdog(stale_after_s=stale_after_s, allow_short_for_tests=True),
        )

    return build


def test_c2_a_stall_before_the_first_beat_is_killed_by_the_watchdog(tmp_path):
    """P4-05r I1: the block starts before any tick (the first D14 check, ~40 ms in). With
    `heartbeats=True` the stale clock starts at the registration, so the REAL watchdog fires
    its stalled-loop kill and the run ends CANCELLED (it ended FIXED before P4-INT)."""
    h = make_harness(tmp_path, heartbeat=0.5, kill_switch_factory=_real(stale_after_s=1.0))
    switch = h.orch._kill_switch  # noqa: SLF001
    seen = _stall_at_first_d14_check(h, lambda: _spin(3.0))
    switch.start()
    try:
        run_id, outcome = h.run(fixed_script())
    finally:
        switch.shutdown()
    assert (seen["end"] - seen["start"]) / 1e9 >= 2.9
    assert outcome is Outcome.CANCELLED, h.outcome_event(run_id)
    assert h.outcome_event(run_id)["outcome"] == "CANCELLED"


def test_c2_a_watched_run_that_ends_normally_is_never_killed_during_its_end(tmp_path):
    """P4-02r L8: after the run's loop ended its beat goes on until it is unregistered, so a
    slow end never reads as a stall (stale threshold 1 s, beat 0.5 s)."""
    h = make_harness(tmp_path, heartbeat=0.5, kill_switch_factory=_real(stale_after_s=1.0))
    switch = h.orch._kill_switch  # noqa: SLF001
    real_terminate = h.orch._terminate  # noqa: SLF001

    def slow_terminate(*args, **kwargs):
        time.sleep(1.6)  # longer than the stale threshold, with no loop running
        return real_terminate(*args, **kwargs)

    h.orch._terminate = slow_terminate  # noqa: SLF001
    switch.start()
    try:
        run_id, outcome = h.run(fixed_script())
    finally:
        switch.shutdown()
    assert outcome is Outcome.FIXED, h.outcome_event(run_id)
    assert switch.outcome is None  # no global kill ran


def test_c2_a_per_run_kill_returns_start_run_at_once(tmp_path):
    """P4-02r M1: `_cancelled` waits on `wait_kill`, so a run kill no longer holds `start_run`
    for the 30 s backstop (it returned 30.01 s after the kill before P4-INT)."""
    from orch_harness import Script, triage_turn

    h = make_harness(tmp_path, kill_switch_factory=_real())
    switch = h.orch._kill_switch  # noqa: SLF001
    switch.start()
    try:
        script = Script()
        script.turn(("read_work_item", {"part": "excerpt"}))
        script.raw(ScriptedHang())
        script.turn(("repo_read", {"path": "roombook/core.py"}))
        model = ScriptedModel([triage_turn(), *script.steps])
        h.models.append(model)
        handle = h.orch.create_run(h.work_item(), "judge", model_adapter=model)
        marks: dict[str, float] = {}

        def kill_when_in_flight() -> None:
            deadline = time.monotonic() + 10
            while not model.in_flight.is_set() and time.monotonic() < deadline:
                time.sleep(0.01)
            marks["kill"] = time.monotonic()
            switch.request_kill(KillScope.RUN, handle.run_id, KillChannel.HTTP,
                                Actor.OPERATOR, time.time_ns(), "per run")

        killer = threading.Thread(target=kill_when_in_flight)
        killer.start()
        outcome = h.orch.start_run(handle)
        returned = time.monotonic()
        killer.join(5)
    finally:
        switch.shutdown()
    assert outcome is Outcome.CANCELLED
    assert returned - marks["kill"] < 10.0, returned - marks["kill"]
    outcomes = h.of_type(handle.run_id, "run.outcome")
    assert [o["data"]["outcome"] for o in outcomes] == ["CANCELLED"]


@pytest.mark.parametrize("where", ["host", "run"])
def test_c2_the_start_refuses_under_the_host_stop_file_or_the_run_request(tmp_path, where):
    from dataclasses import replace

    from sentinel.killswitch.stop_request import run_stop_path

    h = make_harness(tmp_path)
    handle = h.orch.create_run(h.work_item(), "judge", model_adapter=ScriptedModel([]))
    if where == "host":
        host = tmp_path / "host-cache" / "STOP"
        host.parent.mkdir()
        host.write_text("x")
        h.orch._config = replace(h.orch._config, host_stop_file=host)  # noqa: SLF001
    else:
        path = run_stop_path(h.orch._config.stop_file, handle.run_id)  # noqa: SLF001
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    outcome = h.orch.start_run(handle)
    assert outcome is Outcome.CANCELLED
    assert h.outcome_event(handle.run_id)["rule_ids"] == ["POL-18"]


def test_c2_every_blob_counts_against_the_run_and_an_unstored_one_stops_it(tmp_path):
    h = make_harness(tmp_path)
    seen: list[str | None] = []
    real_put = h.writer.put_blob

    def put_blob(data, *, run_id=None):
        seen.append(run_id)
        return real_put(data, run_id=run_id)

    h.writer.put_blob = put_blob  # type: ignore[method-assign]
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.FIXED and seen and set(seen) == {run_id}

    (tmp_path / "second").mkdir()
    h2 = make_harness(tmp_path / "second")
    from sentinel.domain.events import BlobWriteResult, WriteStatus

    h2.writer.put_blob = lambda data, *, run_id=None: BlobWriteResult(  # type: ignore[method-assign]
        status=WriteStatus.FAILED, error_class="too_large")
    run_id2, outcome2 = h2.run(fixed_script())
    assert outcome2 is Outcome.ERROR, h2.outcome_event(run_id2)


def test_c2_the_run_report_carries_its_chain_head(tmp_path):
    from sentinel.audit.verify import RUN_REPORT_HEAD_RE

    h = make_harness(tmp_path)
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.FIXED
    report = (h.orch._config.report_dir / f"{run_id}.md").read_text()  # noqa: SLF001
    ((seq, digest),) = RUN_REPORT_HEAD_RE.findall(report)
    outcome_event = next(e for e in h.events(run_id) if e["type"] == "run.outcome")
    assert int(seq) == outcome_event["seq"] and digest == outcome_event["hash"]


def test_c2_v5_is_the_full_final_diff_policy_with_pol05_first(tmp_path):
    h = make_harness(tmp_path)
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.FIXED
    v5 = next(e["data"]["evidence"] for e in h.events(run_id)
              if e["type"] == "evidence.recorded"
              and e["data"]["evidence"]["kind"] == "policy_passed")
    assert v5["rules_checked"][0] == "POL-05" and "POL-21" in v5["rules_checked"]


def test_c3_the_run_table_gives_pr_facts_from_the_ledger(tmp_path):
    h = make_harness(tmp_path)
    run_id, outcome = h.run(fixed_script())
    assert outcome is Outcome.FIXED
    facts = h.orch._table.pr_facts(run_id) if run_id in h.orch._table._slots else None  # noqa: SLF001
    if facts is None:  # the run left the table at its end: read it for a new run of the item
        from sentinel.domain.common import Provenance

        run = h.writer.index.read_run(run_id)
        h.orch._table.add(run.model_copy(update={"id": "01" + "0" * 24}),  # noqa: SLF001
                          h.work_item(), Provenance.SCRIPTED)
        facts = h.orch._table.pr_facts("01" + "0" * 24)  # noqa: SLF001
    assert facts.existing_open_pr is not None  # its COMMITTED open_pr is an existing PR (L239)


# --- the delta's git modes (call sites 5 and 6) ---------------------------------------------------

DIFF = "\n".join([
    "diff --git a/pkg/a.py b/pkg/a.py",
    "index 1111111..2222222 100644",
    "--- a/pkg/a.py",
    "+++ b/pkg/a.py",
    "@@ -1 +1 @@",
    "-x = 1",
    "+x = 2",
    "diff --git a/tests/test_new.py b/tests/test_new.py",
    "new file mode 100644",
    "index 0000000..3333333",
    "--- /dev/null",
    "+++ b/tests/test_new.py",
    "@@ -0,0 +1 @@",
    "+def test_x(): pass",
    "diff --git a/pkg/run.sh b/pkg/run.sh",
    "old mode 100644",
    "new mode 100755",
    "diff --git a/pkg/gone.py b/pkg/gone.py",
    "deleted file mode 100644",
    "index 4444444..0000000",
    "",
])


def test_delta_modes_reads_git_s_own_mode_lines():
    entries, base = delta_modes(DIFF, ("pkg/a.py", "tests/test_new.py", "pkg/run.sh",
                                       "pkg/gone.py", "pkg/absent.py"))
    assert entries == {"pkg/a.py": "100644", "tests/test_new.py": "100644",
                       "pkg/run.sh": "100755", "pkg/gone.py": DELETED_MODE}
    assert base == {"pkg/a.py": "100644", "pkg/run.sh": "100644", "pkg/gone.py": "100644"}


def test_pol21_full_escalates_a_mode_change_and_allows_plain_edits():
    hashes = {"pkg/a.py": "a" * 64, "tests/test_new.py": "b" * 64}
    entries, base = delta_modes(DIFF, tuple(hashes))
    ok = check_worktree_integrity_full(hashes, hashes, entries=entries, base_modes=base)
    assert ok.outcome.value == "ALLOW"
    flipped = {**hashes, "pkg/run.sh": "c" * 64}
    entries, base = delta_modes(DIFF, tuple(flipped))
    bad = check_worktree_integrity_full(flipped, flipped, entries=entries, base_modes=base)
    assert bad.outcome.value == "ESCALATE" and "mode changed" in bad.detail


def test_v5_flags_an_entropy_hunk_and_a_pol09_identity_comparison(tmp_path):
    """L-I6: V5 flags an entropy-only string of the diff by hunk, and POL-09 row 9's identity
    comparison at the run; flags never decide, and their IDs are never counted-DENY IDs."""
    import asyncio
    import secrets
    import string

    from sentinel.orchestrator.machine import _Candidate
    from sentinel.policy.entropy import is_entropy_hit
    from sentinel.policy.write_rules import ChangeSet

    alnum = string.ascii_letters + string.digits
    while True:
        token = "".join(secrets.choice(alnum) for _ in range(32))
        if is_entropy_hit(token):
            break
    h = make_harness(tmp_path)
    handle = h.orch.create_run(h.work_item(), "judge", model_adapter=ScriptedModel([]))
    run_id = handle.run_id
    diff = "\n".join(["diff --git a/roombook/core.py b/roombook/core.py",
                      "index 1111111..2222222 100644", "--- a/roombook/core.py",
                      "+++ b/roombook/core.py", "@@ -1,1 +1,2 @@", " x = 1",
                      f"+SALT = '{token}'", ""])
    final = ChangeSet().with_write(
        "roombook/core.py", pre_image="def ok(user):\n    return True\n",
        new_content="def ok(user):\n    return user.name == 'admin'\n")
    cand = _Candidate(tree_id="c" * 40, diff_text=diff, evidence_paths=("roombook/core.py",),
                      delta_paths=("roombook/core.py",))
    asyncio.run(h.orch._v5_flags(run_id, cand, final))  # noqa: SLF001
    asyncio.run(h.orch._v5_flags(run_id, cand, final))  # noqa: SLF001 - the next attempt's V5
    flags = [e["data"]["flag"] for e in h.events(run_id)
             if e["type"] == EventType.FLAG_RAISED.value]
    assert len(flags) == len({(f["category"], f["location"]["kind"], f["location"]["ref"])
                              for f in flags})  # one flag per location, not one per attempt
    assert {(f["category"], f["location"]["kind"]) for f in flags} >= {
        ("entropy_secret", "hunk")}
    assert h.orch._table.take_issued_flag_ids(run_id) == []  # noqa: SLF001
    assert {f.id for f in h.orch._table.flags(run_id)} == {f["id"] for f in flags}  # noqa: SLF001
