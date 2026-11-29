# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""P5-06g: clearer operator messages (findings F-10, F-16, F-17, F-19; judge notes JS-13, JS-14).
Only words and code-written result lines; no refusal, exit code or count changes."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from cli_testkit import (
    FakeState,
    fake,
    project,  # noqa: F401  (fixture)
    ready_sandbox,
    write_env,
)
from test_cli_ingest import Recorder, _ingest, _report, _wire
from typer.testing import CliRunner

from sentinel import cli
from sentinel.domain.run import Outcome, ReasonCode

runner = CliRunner()
SECRET_FREE_HOSTILE = "ZEBRA-FREE-TEXT-MARKER"


# --- F-16 / JS-13: ingest says where the results are ----------------------------------------


def _wire_results(monkeypatch, external_ref: str = "prs/roombook-s01/item.json"):
    reason = next(iter(ReasonCode))
    run = SimpleNamespace(
        reason=reason,
        usage=SimpleNamespace(usd_settled=Decimal("0.1234"), input_tokens=11, output_tokens=7),
    )
    entry = SimpleNamespace(
        action=SimpleNamespace(value="open_pr"), status=SimpleNamespace(value="COMMITTED"),
        external_ref=external_ref,
    )
    reader = SimpleNamespace(
        read_run=lambda rid: run, entries_for_run=lambda rid: (entry,)
    )
    fake(monkeypatch, "open_trace_reader", lambda settings: reader)
    return reason


def test_ingest_prints_where_the_results_are(project: Path, tmp_path, monkeypatch) -> None:
    rec = Recorder(Outcome.FIXED)
    _wire(monkeypatch, rec)
    reason = _wire_results(monkeypatch)
    _report(tmp_path, text=f"Booking fails.\n{SECRET_FREE_HOSTILE}\n")

    # Create the files after the run ID is known: the Recorder uses the fixed test ULID.
    from cli_testkit import ULID

    data = project / ".sentinel"
    (data / "reports").mkdir(parents=True)
    (data / "reports" / f"{ULID}.md").write_text(f"report {SECRET_FREE_HOSTILE}")
    (data / "reports" / f"{ULID}.reply_draft.md").write_text(f"draft {SECRET_FREE_HOSTILE}")
    from sentinel.storage.layout import StorageLayout

    trace = StorageLayout(data).trace_path(ULID)
    trace.parent.mkdir(parents=True, exist_ok=True)
    trace.write_text("{}")

    result = _ingest(tmp_path)
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert f"run: {ULID}" in lines
    assert "results (paths are relative to the project root):" in lines
    assert "outcome: FIXED" in lines
    assert lines.index("outcome: FIXED") < lines.index(f"stop reason: {reason.value}")
    assert f"report: .sentinel/reports/{ULID}.md" in lines
    assert f"reply draft: .sentinel/reports/{ULID}.reply_draft.md" in lines
    assert "PR record: .sentinel/prs/roombook-s01/item.json" in lines
    assert "cost: $0.1234, 11 in / 7 out tokens" in lines
    assert any(line.startswith("trace: .sentinel/") and ULID in line for line in lines)
    assert not any(line.startswith("clarification draft:") for line in lines)
    assert SECRET_FREE_HOSTILE not in result.output
    assert "Booking fails" not in result.output
    assert all(len(line) <= 700 for line in lines)


def test_ingest_leaves_out_lines_it_cannot_source(project: Path, tmp_path, monkeypatch) -> None:
    _wire(monkeypatch, Recorder(Outcome.NO_ACTION))

    def broken(settings):
        raise RuntimeError("no index")

    fake(monkeypatch, "open_trace_reader", broken)
    _report(tmp_path)
    result = _ingest(tmp_path)
    assert result.exit_code == 4, result.output  # NO_ACTION: the outcome exit code
    assert "outcome: NO_ACTION" in result.output
    for label in ("stop reason:", "report:", "cost:", "PR record:", "trace:"):
        assert label not in result.output


# --- F-17 / JS-14: the day cap label ----------------------------------------------------------


def test_status_names_the_host_wide_day_cap(project: Path, monkeypatch) -> None:
    toml = project / "sentinel.toml"
    text = toml.read_text()
    # The default profile's cap below judge's: the number must be the highest, not the default's.
    text = text.replace("run_usd = 2.00\nday_usd = 40.00", "run_usd = 2.00\nday_usd = 10.00", 1)
    text = text.replace("run_usd = 1.50\nday_usd = 15.00", "run_usd = 1.50\nday_usd = 25.00", 1)
    toml.write_text(text)
    fake(monkeypatch, "open_state_store", lambda settings: FakeState(spend=Decimal("1.5")))
    fake(monkeypatch, "open_trace_reader",
         lambda settings: SimpleNamespace(list_runs=lambda: (), read_run=lambda rid: None))
    result = runner.invoke(cli.app, ["status"])
    assert result.exit_code == 0, result.output
    assert "of $25.00 (spend in this data directory; host-wide day cap: the highest profile cap)" \
        in result.output
    assert "$10.00" not in result.output
    assert "default profile cap" not in result.output


# --- F-10: the run report's tool-call count is named for what it is ----------------------------


def test_run_report_file_names_the_count_as_model_requested(tmp_path) -> None:
    """A scripted triage stop: the report file says `asked by the model: 0` while the trace holds
    the `write_reply_draft` call the code itself asked for."""
    import sys

    sys.path.insert(0, str(Path(__file__).parent / "orchestrator"))
    from orch_harness import Script, make_harness, triage_answer, triage_turn

    h = make_harness(tmp_path)
    h.orch._draft_permits = h.issuer.registry  # noqa: SLF001 - the reply draft is written too
    run_id, outcome = h.run(
        Script(), triage=[triage_turn(triage_answer(category="spam", claim_segments=[]))])
    assert outcome is Outcome.NO_ACTION
    text = h.report_file(run_id).read_text("utf-8")
    assert "tool calls asked by the model: 0" in text
    assert "; tool calls: " not in text
    assert any(e["type"].startswith("ledger.") and e["data"]["entry"]["action"] == "write_reply_draft"
               for e in h.events(run_id))


def test_status_of_one_run_says_tool_calls_asked_by_the_model(project: Path, monkeypatch) -> None:
    from cli_testkit import ULID
    from test_cli_read import _run, _wire_status

    _wire_status(monkeypatch, FakeState(), (_run(),))
    result = runner.invoke(cli.app, ["status", ULID])
    assert result.exit_code == 0, result.output
    assert "tool calls asked by the model 0" in result.output


# --- F-19: doctor warns about a bare GitHub registration --------------------------------------


def _github_project(root: Path, extra_repo_lines: str = "", kind: str = "github") -> None:
    toml = root / "sentinel.toml"
    text = toml.read_text()
    text = text.replace('kind = "local"', f'kind = "{kind}"', 1)
    text = text.replace(
        "[github]\n", '[github]\nrepo_id = "roombook-s01"\nowner_repo = "example/sandbox"\n', 1)
    text = text.replace(
        '[repos.roombook-s01]\n', "[repos.roombook-s01]\n" + extra_repo_lines, 1)
    toml.write_text(text)


def _doctor(project: Path, monkeypatch):
    fake(monkeypatch, "build_image", lambda settings: "sha256:x")
    fake(monkeypatch, "make_sandbox", lambda settings: ready_sandbox())
    fake(monkeypatch, "read_lifetime_total", lambda settings: "3.4")
    write_env(project, "")
    return runner.invoke(cli.app, ["doctor"])


def test_doctor_warns_when_the_github_repo_is_bare(project: Path, monkeypatch) -> None:
    _github_project(project)
    result = _doctor(project, monkeypatch)
    warn = [ln for ln in result.output.splitlines() if ln.startswith("warning: repos.roombook-s01")]
    assert len(warn) == 1, result.output
    assert "description" in warn[0] and "packages" in warn[0]
    assert "not our software" in warn[0] and "2026-11-29" in warn[0]
    assert len(warn[0]) <= 700


def test_doctor_does_not_warn_with_description_or_packages_or_local_forge(
    project: Path, monkeypatch
) -> None:
    _github_project(project, 'description = "Room booking library"\n')
    assert "warning: repos." not in _doctor(project, monkeypatch).output


def test_doctor_does_not_warn_with_packages(project: Path, monkeypatch) -> None:
    _github_project(project, 'packages = ["roombook"]\n')
    assert "warning: repos." not in _doctor(project, monkeypatch).output


def test_doctor_does_not_warn_on_the_local_forge(project: Path, monkeypatch) -> None:
    # [github] repo_id is set to a bare repository, but the forge is local: no warning.
    _github_project(project, kind="local")
    assert "warning: repos." not in _doctor(project, monkeypatch).output


def _doctor_ok(project: Path, monkeypatch):
    from cli_testkit import placeholder

    fake(monkeypatch, "build_image", lambda settings: "sha256:x")
    fake(monkeypatch, "make_sandbox", lambda settings: ready_sandbox())
    fake(monkeypatch, "read_lifetime_total", lambda settings: "3.4")
    write_env(project, f"ANTHROPIC_API_KEY={placeholder()}\n")
    return runner.invoke(cli.app, ["doctor"])


def test_doctor_warning_keeps_the_exit_code(project: Path, monkeypatch) -> None:
    plain = _doctor_ok(project, monkeypatch)
    assert plain.exit_code == 0 and "doctor: ok" in plain.output, plain.output
    assert "warning: repos." not in plain.output
    _github_project(project)
    warned = _doctor_ok(project, monkeypatch)
    assert "warning: repos.roombook-s01" in warned.output
    # Only the memfd line may be absent on a Python without it; the warning adds no blocker.
    if "doctor: blocked" not in warned.output:
        assert warned.exit_code == 0 and "doctor: ok" in warned.output, warned.output
    assert "warning" not in "".join(
        ln for ln in warned.output.splitlines() if ln.startswith("doctor:"))


# --- F-16 follow-ups: the PR lines per forge, hostile references, a source that raises ---------


def test_ingest_prints_the_pr_record_and_verified_url_on_github(
    project: Path, tmp_path, monkeypatch
) -> None:
    import json

    _github_project(project, 'description = "Room booking library"\n')
    rec =Recorder(Outcome.FIXED)
    _wire(monkeypatch, rec)
    record = project / ".sentinel" / "prs" / "roombook-s01" / "item.json"
    record.parent.mkdir(parents=True)
    _wire_results(monkeypatch)
    _report(tmp_path)
    record.write_text('{"external_ref": "https://github.com/example/sandbox/pull/7"}')
    out = _ingest(tmp_path).output.splitlines()
    assert "PR record: .sentinel/prs/roombook-s01/item.json" in out
    assert "PR: https://github.com/example/sandbox/pull/7" in out
    bad_refs = ("https://github.com/other/repo/pull/7",
                "https://github.com/example/sandbox/pull/7/../x",
                "prs/roombook-s01/item.json", "https://github.com/example/sandbox/pull/7\nPR: x")
    for number, bad in enumerate(bad_refs):
        record.write_text(json.dumps({"external_ref": bad}))
        _report(tmp_path, f"r{number}.txt", f"Another report {number}.\n")
        out = _ingest(tmp_path, name=f"r{number}.txt").output.splitlines()
        assert "PR record: .sentinel/prs/roombook-s01/item.json" in out, bad
        assert not any(line.startswith("PR: ") for line in out), bad


def test_ingest_never_prints_a_pr_reference_with_control_characters(
    project: Path, tmp_path, monkeypatch
) -> None:
    _wire(monkeypatch, Recorder(Outcome.FIXED))
    _wire_results(monkeypatch, "prs/x/y.json\x1b[31m\noutcome: FIXED")
    _report(tmp_path)
    result = _ingest(tmp_path)
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert sum(line.startswith("outcome:") for line in lines) == 1
    assert "\x1b" not in result.output
    assert not any(line.startswith("PR") for line in lines)


def test_ingest_result_lines_never_change_the_exit_code(
    project: Path, tmp_path, monkeypatch
) -> None:
    from cli_testkit import ULID

    _wire(monkeypatch, Recorder(Outcome.FIXED))
    _wire_results(monkeypatch)
    _report(tmp_path)
    reports = project / ".sentinel" / "reports"
    reports.mkdir(parents=True)
    (reports / f"{ULID}.md").write_text("x")
    reports.chmod(0)  # a directory that cannot be searched: `is_file` raises PermissionError
    try:
        result = _ingest(tmp_path)
    finally:
        reports.chmod(0o700)
    lines = result.output.splitlines()
    assert result.exit_code == 0, result.output
    assert f"run: {ULID}" in lines and "outcome: FIXED" in lines
    assert "internal error" not in result.output and "Traceback" not in result.output
