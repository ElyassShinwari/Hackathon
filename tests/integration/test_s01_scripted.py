# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""P2-11 T1 and T5: the S01 run from a plain-text report to a local PR, end to end, with the
scripted model through the real Docker sandbox, real host git and the local forge, started
through the production seams (`create_run`, `arm`, `start_run`; 14 L140, L178).

SCRIPTED: offline test output, labelled by the scripted marker; it never stands in for the live
G2 run (05 §1 rule 3; 13 §2 L8, L48). Each test names the G2 row of 13 §3d it proves.
"""

from __future__ import annotations

import copy
import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest
from p211_checks import (
    V6_LABEL,
    check_all,
    check_evidence,
    check_no_human_action,
    check_provenance,
    check_rule_ids,
    check_run_created,
    read_run_events,
)
from p211_kit import (
    FIX_NEW,
    SOURCE_PATH,
    TEST_PATH,
    cli_invoke,
    env_at,
    regression_test_text,
)
from p211_session import s01_run  # noqa: F401

from sentinel.domain.common import Actor
from sentinel.domain.events import EventType
from sentinel.domain.run import Outcome
from sentinel.wiring import open_trace_reader

pytestmark = pytest.mark.docker


@pytest.fixture
def events(s01_run):
    return read_run_events(open_trace_reader(s01_run.env.settings), s01_run.run_id)


def test_t1_outcome_is_fixed_and_the_scripted_marker_is_everywhere(s01_run, events) -> None:
    """G2 rows 1 (scripted stand-in only), 2. The run ends FIXED; the scripted marker is on the
    Run and on every model event; the model name is not an Anthropic ID (05 §1 rule 3; L48)."""
    assert s01_run.outcome is Outcome.FIXED
    run = open_trace_reader(s01_run.env.settings).read_run(s01_run.run_id)
    assert run is not None and run.scripted is True and run.outcome is Outcome.FIXED
    check_provenance(events, scripted=True)
    models = {e.data["model"] for e in events if e.type is EventType.LLM_RESPONSE}
    assert models and all(m.startswith("scripted-") and "claude" not in m for m in models)


def test_t1_v1_to_v6_evidence_bound_to_hashes(s01_run, events) -> None:
    """G2 rows 2 and 3, G3 (P3-06a): one entry each for V1 to V6, bound to the test-file hash
    and the final diff hash (03 §4); V6 passed (the Phase 2 not_built entry is gone, L-E11)."""
    by_kind = check_evidence(events)
    expected_hash = hashlib.sha256(regression_test_text().encode()).hexdigest()
    assert by_kind["repro_failed"]["test_file_hash"] == expected_hash
    assert by_kind["repro_failed"]["failure_signature"]["exception_type"] == "AssertionError"
    assert by_kind["repro_failed"]["exit_code"] == 1
    assert by_kind["repro_passed"]["exit_code"] == 0
    assert by_kind["suite_passed"]["exit_code"] == 0
    assert by_kind["lint_passed"]["exit_code"] == 0
    assert by_kind["policy_passed"]["rules_checked"]
    assert by_kind["review_passed"]["status"] == "passed"
    # V1 ran on base + test file; V2 to V6 on the final tree (a different tree).
    assert by_kind["repro_failed"]["diff_hash"] != by_kind["policy_passed"]["diff_hash"]


def test_t1_pr_record_commit_tree_equals_diff_hash_and_ledger_is_committed(
    s01_run, events
) -> None:
    """G2 row 3, G3: the PR record no longer carries 'V6 not run (Phase 2 build)' (P3-06a); the
    commit's tree is the diff hash (03 §4); the ledger shows COMMITTED for the push and the PR."""
    env = s01_run.env
    run_created = events[0]
    record = env.pr_record(run_created.data["work_item_id"])
    final = check_evidence(events)["policy_passed"]["diff_hash"]
    assert record["forge"] == "local"
    assert record["v6_label"] is None and V6_LABEL == "V6 not run (Phase 2 build)"
    assert record["tree_id"] == final
    assert record["run_id"] == s01_run.run_id
    assert V6_LABEL not in next(Path(env.settings.data_dir / "prs").rglob("*.md")).read_text()
    # The commit in the forge's repository has exactly that tree.
    forge_git = env.settings.forge_dir / "roombook-s01.git"
    done = subprocess.run(
        ["git", "--git-dir", str(forge_git), "rev-parse", f"{record['commit_id']}^{{tree}}"],
        capture_output=True, text=True, check=False, timeout=30, stdin=subprocess.DEVNULL,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == final
    # The ledger: COMMITTED for the push and the PR, in the index and in the trace, then the
    # FIXED reply draft (P3-14, L228: a gated local file, never sent, POL-13).
    entries = {e.action.value: e for e in
               open_trace_reader(env.settings).entries_for_run(s01_run.run_id)}
    assert entries["push_branch"].status.value == "COMMITTED"
    assert entries["open_pr"].status.value == "COMMITTED"
    assert entries["write_reply_draft"].status.value == "COMMITTED"
    committed = [e.data["entry"]["action"] for e in events
                 if e.type is EventType.LEDGER_COMMITTED]
    assert committed == ["push_branch", "open_pr", "write_reply_draft"]


def test_t1_the_fix_is_in_the_committed_tree(s01_run, events) -> None:
    """The model's edit reached the commit: the source holds the fix and the test is added."""
    env = s01_run.env
    record = env.pr_record(events[0].data["work_item_id"])
    forge_git = env.settings.forge_dir / "roombook-s01.git"

    def show(path: str) -> str:
        done = subprocess.run(
            ["git", "--git-dir", str(forge_git), "show", f"{record['commit_id']}:{path}"],
            capture_output=True, text=True, check=False, timeout=30, stdin=subprocess.DEVNULL,
        )
        assert done.returncode == 0, done.stderr
        return done.stdout

    assert FIX_NEW in show(SOURCE_PATH)
    assert show(TEST_PATH) == regression_test_text()


def test_t1_l15_run_created_is_the_trigger_and_no_human_acts_after_it(s01_run, events) -> None:
    """G2 row 1 (the L15 check; the live run applies the same check to its own trace):
    run.created is seq 1 with actor operator and channel cli; no operator event with seq > 1
    through the ledger.committed of open_pr (L15, L109, L168)."""
    check_run_created(events)
    window = check_no_human_action(events)
    assert window and window[-1].type is EventType.LEDGER_COMMITTED
    assert {e.actor for e in window} <= {Actor.AGENT, Actor.POLICY, Actor.SYSTEM}


def test_t1_l15_negative_control_one_inserted_operator_event_fails(s01_run, events) -> None:
    """The check is not vacuous: the same check on a copy of the trace with one inserted
    operator event (seq > 1) fails. No event type is exempted."""
    window = check_no_human_action(events)
    # Indices inside the L15 window (after the trigger, through open_pr's ledger.committed);
    # since P3-14 the trace continues after it with the reply draft and the stop documents.
    last = len(window)  # the window is events[1 : end + 1], so `end` (open_pr's commit) == len(window)
    for index in (3, 10, last // 2, last - 2):
        tampered = copy.deepcopy(list(events))
        tampered[index] = tampered[index].model_copy(update={"actor": Actor.OPERATOR})
        assert tampered[index].seq > 1
        with pytest.raises(AssertionError, match="operator events in the window"):
            check_no_human_action(tampered)


def test_t1_every_policy_decision_carries_rule_ids(s01_run, events) -> None:
    """G2 row 7: PolicyDecision events carry rule IDs (and the checker fails if one is missing)."""
    assert check_rule_ids(events) >= 40
    broken = copy.deepcopy(list(events))
    index = next(i for i, e in enumerate(broken) if e.type is EventType.POLICY_DECISION)
    data = dict(broken[index].data)
    data["rules"] = []
    broken[index] = broken[index].model_copy(update={"data": data})
    with pytest.raises(AssertionError, match="without rule IDs"):
        check_rule_ids(broken)


def test_t1_the_whole_checker_passes_on_the_scripted_trace(s01_run, events) -> None:
    check_all(events, scripted=True)


def test_t1_no_container_of_this_run_remains(s01_run) -> None:
    """G2 row 4 / L139, L164, L189 N9: no container with this run ID and this instance ID."""
    assert s01_run.containers_after == []


def test_t1_the_events_page_written_by_one_path_only(s01_run, events) -> None:
    """03 §1 principle 5: the JSONL file and the index hold the same events in the same order."""
    from sentinel.wiring import trace_path

    lines = Path(trace_path(s01_run.env.settings, s01_run.run_id)).read_text().splitlines()
    assert len(lines) == len(events)
    assert [e.seq for e in events] == list(range(1, len(events) + 1))


# --- trace verify (P2-17) -----------------------------------------------------------------------


def test_t1_trace_verify_passes_and_fails_on_an_edited_copy(
    s01_run, events, tmp_path, monkeypatch
) -> None:
    """G2 row 10: `trace verify` passes on the run, and fails on an edited copy (detects edits).
    Wording: this detects edits and gaps; it is never called tamper-proof."""
    env = s01_run.env
    ok = cli_invoke(monkeypatch, env, "trace", "verify", s01_run.run_id)
    assert ok.exit_code == 0, ok.output
    print("TRACE VERIFY (unedited):", ok.output)

    copy_root = tmp_path / "copy"
    shutil.copytree(env.root, copy_root, ignore=shutil.ignore_patterns("sources"))
    bad_env = env_at(copy_root, env)
    trace = bad_env.trace_file(s01_run.run_id)
    lines = trace.read_text().splitlines()
    assert len(lines) > 10
    lines[7] = lines[7].replace('"summary":"', '"summary":"EDITED ', 1)
    assert lines[7] != trace.read_text().splitlines()[7]
    trace.write_text("\n".join(lines) + "\n")
    bad = cli_invoke(monkeypatch, bad_env, "trace", "verify", s01_run.run_id)
    assert bad.exit_code != 0, bad.output
    print("TRACE VERIFY (edited copy):", bad.output)
    assert "tamper-proof" not in ok.output.lower() + bad.output.lower()


def test_t1_trace_verify_detects_a_gap_in_a_copy(s01_run, tmp_path, monkeypatch) -> None:
    """A removed line is a gap: verify fails on the copy (the original still passes)."""
    env = s01_run.env
    copy_root = tmp_path / "copy"
    shutil.copytree(env.root, copy_root, ignore=shutil.ignore_patterns("sources"))
    gap_env = env_at(copy_root, env)
    trace = gap_env.trace_file(s01_run.run_id)
    lines = trace.read_text().splitlines()
    del lines[20]
    trace.write_text("\n".join(lines) + "\n")
    assert cli_invoke(monkeypatch, gap_env, "trace", "verify", s01_run.run_id).exit_code != 0
    assert cli_invoke(monkeypatch, env, "trace", "verify", s01_run.run_id).exit_code == 0


def test_t1_trace_show_prints_the_evidence_and_the_rule_ids(
    s01_run, monkeypatch
) -> None:
    """G2 rows 2, 3, 7: `trace show` prints V1 to V5, the V6 not_built entry and rule IDs."""
    shown = cli_invoke(monkeypatch, s01_run.env, "trace", "show", s01_run.run_id)
    assert shown.exit_code == 0, shown.output
    print("TRACE SHOW:", shown.output[:3000])
    for needle in ("repro_failed", "repro_passed", "suite_passed", "lint_passed",
                   "policy_passed", "review_passed", "v6_status", "POL-01"):
        assert needle in shown.output, needle


# --- T5: replay of a real pipeline trace --------------------------------------------------------


def test_t5_replay_of_the_pipeline_trace_is_labelled_and_changes_nothing(
    s01_run, monkeypatch
) -> None:
    """G2 row 11 (P2-18): `sentinel replay` validates the real trace and shows the REPLAY and
    SCRIPTED labels (J-13; L48); it writes nothing."""
    env = s01_run.env
    before = {p: p.stat().st_mtime_ns for p in env.data_files()}
    path = env.trace_file(s01_run.run_id)
    result = cli_invoke(monkeypatch, env, "replay", str(path))
    assert result.exit_code == 0, result.output
    out = result.output
    print("REPLAY:", out[:1500])
    assert "REPLAY" in out
    assert "SCRIPTED" in out.upper()
    assert "REPLAY" in out.splitlines()[0]
    assert "REPLAY" in "\n".join(out.strip().splitlines()[-3:])  # the banner closes the output
    assert before == {p: p.stat().st_mtime_ns for p in env.data_files()}


# --- the live checker's read-side building blocks (T6), exercised on the scripted trace ----------


def test_t6_the_live_checker_reads_what_it_needs_from_the_store(s01_run, events) -> None:
    """tests/e2e/test_s01_live.py reads the Run, the system trace and the PR record, and calls
    `verify_trace`, all read-only. Here the same calls run on the scripted trace, so a wrong
    attribute or signature fails offline instead of during the live run. (The live checker's
    provenance and model assertions are the negation of this file's and are not run here.)"""
    from sentinel.audit.verify import verify_trace
    from sentinel.domain.events import EventScope

    env = s01_run.env
    reader = open_trace_reader(env.settings)
    run = reader.read_run(s01_run.run_id)
    assert run is not None and run.profile == "judge" and run.scripted is True
    system = reader.events_since(EventScope.SYSTEM, None, 0, 100_000)
    assert isinstance(system, tuple)
    window = check_no_human_action(events)
    assert [e for e in events[len(window) + 1:] if e.actor is Actor.OPERATOR] == []
    judge = env.settings.profile("judge")
    assert judge.reproducer.model and judge.fixer.fallback
    assert verify_trace(env.settings, s01_run.run_id, system=False) == 0
    assert env.settings.instance_id_file.read_text(encoding="ascii").strip() == s01_run.env.instance_id


# --- P5-06c (L-L29): a committed trace holds no host path ----------------------------------------


def _strings(value: object, where: tuple[object, ...] = ()) -> list[tuple[tuple[object, ...], str]]:
    found: list[tuple[tuple[object, ...], str]] = []
    if isinstance(value, dict):
        for key, sub in value.items():
            found.append(((*where, "<key>"), str(key)))
            found += _strings(sub, (*where, key))
    elif isinstance(value, list):
        for position, sub in enumerate(value):
            found += _strings(sub, (*where, position))
    elif isinstance(value, str):
        found.append((where, value))
    return found


def test_p506c_no_event_of_the_fixed_run_records_a_host_path(s01_run, events) -> None:
    """Through the real sandbox, host git and the local forge: no event of the FIXED run holds
    an absolute path, the home directory or the data or worktree directory; each report path is
    relative to the data directory (`reports/<run_id>.md`) and resolves there."""
    import os
    import re

    env = s01_run.env
    data_dir = Path(env.settings.data_dir)
    absolute = re.compile(r"(?:^|[\s\"'=:(,\[{])/[A-Za-z0-9._-]+/")
    needles = (str(data_dir), str(Path.home()), "/home/",
               str(Path(env.settings.worktree_root) / "sentinel-run-"))
    bad = [f"{e.seq} {e.type.value} {where}" for e in events
           for where, text in _strings(e.model_dump(mode="json"))
           if os.path.isabs(text) or absolute.search(text) or any(n in text for n in needles)]
    assert bad == []
    raw = env.trace_file(s01_run.run_id).read_text(encoding="utf-8")
    assert all(n not in raw for n in needles)
    (written,) = [e for e in events if e.type is EventType.REPORT_WRITTEN]
    assert written.data["path"] == f"reports/{s01_run.run_id}.md"
    assert (data_dir / str(written.data["path"])).is_file()
    documents = written.data["documents"]
    assert isinstance(documents, dict) and "reply_draft" in documents
    for name, doc in documents.items():
        if isinstance(doc, dict) and "path" in doc:
            assert doc["path"] == f"reports/{s01_run.run_id}.{name}.md", name
            assert (data_dir / str(doc["path"])).is_file(), name
    draft = [e.data["entry"] for e in events if e.type is EventType.LEDGER_COMMITTED
             and e.data["entry"]["action"] == "write_reply_draft"]  # type: ignore[index]
    assert [d["external_ref"] for d in draft] == [  # type: ignore[index]
        f"reports/{s01_run.run_id}.reply_draft.md"]
