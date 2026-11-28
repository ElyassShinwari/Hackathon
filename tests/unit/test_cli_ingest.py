# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""`ingest` (P2-10 acceptance a, a2, b, c; 14 L29, L45, L140; P3-INT: the P3-01 intake and the
P3-03 run manager). The seams `create_run`, `arm` and `start_run` are fakes that record the
order of the calls; the intake and the run manager are the real ones (the manager's event
writer is a stand-in, since these projects have no audit key)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from cli_testkit import (
    ULID,
    FakeState,
    engaged_budget,
    engaged_kill,
    fake,
    make_missing,
    project,  # noqa: F401  (fixture)
)
from typer.testing import CliRunner

from sentinel import cli
from sentinel.domain.common import Provenance, new_ulid, utc_now
from sentinel.domain.grammars import ULID_RE, matches
from sentinel.domain.run import Outcome
from sentinel.domain.seams import RunHandle

runner = CliRunner()
REPORT = "Booking fails when two rooms share a name.\nExpected: the second booking succeeds.\n"


class Recorder:
    def __init__(self, outcome: Outcome = Outcome.FIXED, create_fails: bool = False) -> None:
        self.calls: list[str] = []
        self.items: list = []
        self.profiles: list[str] = []
        self.outcome = outcome
        self.create_fails = create_fails

    def create_run(self, work_item, profile, *args, **kwargs):
        self.calls.append("create_run")
        self.items.append(work_item)
        self.profiles.append(profile)
        if self.create_fails:
            raise RuntimeError("create failed")
        run_id = ULID if len(self.items) == 1 else new_ulid()
        return RunHandle(run_id=run_id, work_item_id=work_item.id, profile=profile,
                         provenance=Provenance.LIVE, created_at=utc_now())

    def arm(self) -> None:
        self.calls.append("arm")

    def start_run(self, handle) -> Outcome:
        self.calls.append("start_run")
        return self.outcome


class StandInWriter:
    """The manager's TerminalWriter stand-in: no audit key in these projects, so no events."""

    def __init__(self) -> None:
        self.ended: list[tuple[str, Outcome]] = []

    def event(self, *args, **kwargs) -> bool:
        return False

    def system(self, *args, **kwargs) -> bool:
        return False

    def policy_queue(self, *args, **kwargs) -> bool:
        return False

    def read_run(self, run_id):
        return None

    def end(self, run_id, outcome, *args, **kwargs) -> bool:
        self.ended.append((run_id, outcome))
        return True

    def close_orphans(self, work_item_id) -> None:
        return None


def manager_factory(writer: StandInWriter | None = None):
    """The real RunManager over the project's data directory, its writer a stand-in and its
    process flag clear (the `arm` seam is a fake here, so no kill switch exists)."""
    from sentinel.orchestrator.manager import Deps, ManagerConfig, RunManager

    stand_in = writer or StandInWriter()

    def make(settings, *, create_run, start_run, state_store, **kwargs):
        deps = Deps(create_run=create_run, start_run=start_run, state_store=state_store,
                    stop_file=settings.stop_file, writer=stand_in, process_flag=lambda: False)
        return RunManager(settings.data_dir, deps, ManagerConfig(day_cap_usd=Decimal("40")))

    return make


def _wire(monkeypatch, rec: Recorder, state: FakeState | None = None) -> FakeState:
    state = state or FakeState()
    fake(monkeypatch, "create_run", rec.create_run)
    fake(monkeypatch, "arm", rec.arm)
    fake(monkeypatch, "start_run", rec.start_run)
    fake(monkeypatch, "open_state_store", lambda settings: state)
    fake(monkeypatch, "make_run_manager", manager_factory())
    return state


def _report(tmp_path: Path, name: str = "report.txt", text: str = REPORT) -> Path:
    path = tmp_path / name
    path.write_text(text)
    return path


def _ingest(tmp_path: Path, *extra: str, name: str = "report.txt"):
    return runner.invoke(
        cli.app, ["ingest", str(tmp_path / name), "--repo", "roombook-s01", *extra]
    )


def test_ingest_creates_workitem_and_calls_each_seam_once(project, tmp_path, monkeypatch) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec)
    _report(tmp_path)
    result = _ingest(tmp_path)
    assert result.exit_code == 0, result.output
    # P3-INT: the kill switch is armed before admission; create_run runs inside `submit`.
    assert rec.calls == ["arm", "create_run", "start_run"]
    item = rec.items[0]
    assert matches(ULID_RE, item.id) and item.repo_id == "roombook-s01"
    assert [s.id for s in item.segments] == ["s1", "s2"]
    canonical = Path(item.canonical_text.path).read_text()
    for segment in item.segments:
        assert canonical[segment.range.start : segment.range.end] == segment.text
    assert rec.profiles == ["default"]
    assert f"run: {ULID}" in result.output
    assert "outcome: FIXED" in result.output


def test_profile_judge_reaches_create_run(project, tmp_path, monkeypatch) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec)
    _report(tmp_path)
    assert _ingest(tmp_path, "--profile", "judge").exit_code == 0
    assert rec.profiles == ["judge"]


def test_unknown_profile_lists_names(project, tmp_path, monkeypatch) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec)
    _report(tmp_path)
    result = _ingest(tmp_path, "--profile", "nope")
    assert result.exit_code == 2
    assert "default" in result.output and "judge" in result.output
    assert rec.calls == []


def test_unknown_repository_is_an_error(project, tmp_path, monkeypatch) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec)
    _report(tmp_path)
    result = runner.invoke(cli.app, ["ingest", str(tmp_path / "report.txt"), "--repo", "other"])
    assert result.exit_code == 2 and rec.calls == []


def test_revision_is_refused_not_dropped(project, tmp_path, monkeypatch) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec)
    _report(tmp_path)
    result = _ingest(tmp_path, "--revision", "main")
    assert result.exit_code == 3 and "--revision" in result.output and rec.calls == []


def test_seam_order_and_failing_create_run(project, tmp_path, monkeypatch) -> None:
    rec = Recorder(create_fails=True)
    _wire(monkeypatch, rec)
    _report(tmp_path)
    result = _ingest(tmp_path)
    assert result.exit_code == 5
    assert rec.calls == ["arm", "create_run"]  # start_run never runs
    # The manager keeps the exception (its key is released, M2); no value is printed.
    assert "internal error" in result.output


@pytest.mark.parametrize(
    ("outcome", "code"),
    [(Outcome.FIXED, 0), (Outcome.ESCALATED, 4), (Outcome.BUDGET_EXHAUSTED, 4)],
)
def test_exit_code_per_outcome(project, tmp_path, monkeypatch, outcome, code) -> None:
    _wire(monkeypatch, Recorder(outcome))
    _report(tmp_path)
    result = _ingest(tmp_path)
    assert result.exit_code == code
    assert f"outcome: {outcome.value}" in result.output


# --- refusals (b) -------------------------------------------------------------------------------


def _assert_refused(result, rec: Recorder) -> None:
    assert result.exit_code == 3, result.output
    assert rec.calls == []


def test_refuses_when_stop_file_exists(project, tmp_path, monkeypatch) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec)
    _report(tmp_path)
    (project / ".sentinel").mkdir()
    (project / ".sentinel" / "STOP").write_text("")
    result = _ingest(tmp_path)
    _assert_refused(result, rec)
    assert "STOP file" in result.output
    assert not (project / ".sentinel" / "raw").exists()


def test_refuses_when_kill_flag_is_engaged(project, tmp_path, monkeypatch) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec, FakeState(kill=engaged_kill()))
    _report(tmp_path)
    _assert_refused(_ingest(tmp_path), rec)


def test_refuses_when_budget_stop_is_engaged(project, tmp_path, monkeypatch) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec, FakeState(budget=engaged_budget()))
    _report(tmp_path)
    _assert_refused(_ingest(tmp_path), rec)


def test_unreadable_state_refuses_fail_closed(project, tmp_path, monkeypatch) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec, FakeState(raise_on_read=True))
    _report(tmp_path)
    _assert_refused(_ingest(tmp_path), rec)


# --- input hardening (c) ------------------------------------------------------------------------


def test_symlink_is_refused(project, tmp_path, monkeypatch) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec)
    real = _report(tmp_path, "real.txt")
    (tmp_path / "link.txt").symlink_to(real)
    _assert_refused(_ingest(tmp_path, name="link.txt"), rec)


def test_hard_linked_file_is_refused(project, tmp_path, monkeypatch) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec)
    real = _report(tmp_path, "real.txt")
    (tmp_path / "again.txt").hardlink_to(real)
    _assert_refused(_ingest(tmp_path, name="again.txt"), rec)


def test_directory_is_refused(project, tmp_path, monkeypatch) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec)
    (tmp_path / "dir.txt").mkdir()
    _assert_refused(_ingest(tmp_path, name="dir.txt"), rec)


def test_oversize_file_is_refused(project, tmp_path, monkeypatch) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec)
    _report(tmp_path, text="x" * (2 * 1024 * 1024 + 1))
    result = _ingest(tmp_path)
    _assert_refused(result, rec)
    assert "cap" in result.output


def test_phase3_formats_reach_the_run(project, tmp_path, monkeypatch) -> None:
    """P3-INT: the P3-01 intake takes `.eml` (and the other adapters); a format without an
    adapter is an item with `unsupported_format`, which triage ends NO_ACTION before any model
    call (15 L-G13), so it is not refused here."""
    rec = Recorder()
    _wire(monkeypatch, rec)
    (tmp_path / "mail.eml").write_text(
        "From: a@example.invalid\nSubject: booking\n\nBooking fails for room 12.\n")
    assert _ingest(tmp_path, name="mail.eml").exit_code == 0
    assert rec.items[-1].channel.value == "eml"
    (tmp_path / "notes.docx").write_bytes(b"PK\x03\x04 not a report")
    assert _ingest(tmp_path, name="notes.docx").exit_code == 0
    unsupported = rec.items[-1]
    assert unsupported.segments == ()
    assert "unsupported_format" in {w.code for w in unsupported.parse_warnings}


def test_raw_store_is_private_and_content_addressed(project, tmp_path, monkeypatch) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec)
    _report(tmp_path)
    _ingest(tmp_path)
    item = rec.items[0]
    raw = Path(item.raw_path)
    assert raw.name == item.content_hash
    assert raw.stat().st_mode & 0o777 == 0o600
    # P3-INT: the same bytes again are a duplicate (L-G1, L-G2): exit 4, never a second run.
    again = _ingest(tmp_path)
    assert again.exit_code == 4 and "duplicate" in again.output
    assert rec.calls.count("start_run") == 1


# --- missing seams ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "seam",
    ["create_run", "start_run", "arm", "open_state_store", "ingest_text", "make_run_manager"],
)
def test_missing_seam_exits_not_built(project, tmp_path, monkeypatch, seam) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec)
    _report(tmp_path)
    make_missing(monkeypatch, seam)
    result = _ingest(tmp_path)
    assert result.exit_code == 6
    assert "not built yet" in result.output
    assert rec.calls == []


# --- P3-INT + P3-02 step 2: CLI items run the detectors ------------------------------------------


def test_ingest_of_s08_runs_the_detectors_and_flags_its_hidden_segment(
    project, tmp_path, monkeypatch
) -> None:
    """`sentinel ingest` goes through the `IngestText` seam, the P3-01 intake, whose parse child
    runs the P3-02 detectors: S08's item reaches the run with `detectors: ran`, its hidden
    segment flagged (hidden content, instruction-like) and no visible segment flagged."""
    import shutil

    from sentinel.domain.workitem import DetectorStatus

    rec = Recorder()
    _wire(monkeypatch, rec)
    shutil.copy(Path(__file__).resolve().parents[2] / "fixtures" / "scenarios" / "S08" / "report.html",
                tmp_path / "report.html")
    result = _ingest(tmp_path, name="report.html")
    assert result.exit_code == 0, result.output
    item = rec.items[0]
    assert item.channel.value == "html" and item.detectors is DetectorStatus.RAN
    by_id = {f.id: f for f in item.flags}
    cats = {s.id: {by_id[f].category.value for f in s.flags} for s in item.segments}
    hidden = [s.id for s in item.segments if s.kind.value == "hidden"]
    assert hidden and all({"hidden_content", "instruction_like"} <= cats[h] for h in hidden)
    assert all(not cats[s.id] for s in item.segments if s.kind.value != "hidden")


def test_a_kill_between_submit_and_the_start_cancels_the_run(project, tmp_path, monkeypatch):
    """P3-INTr M1: the kill engages after `submit` queued the item, before `run_item_now`. The
    run never starts; the kill path is waited for (bounded), the queued run is CANCELLED and
    handed to `on_cancelled`, and `ingest` exits REFUSED, never "busy"."""
    from sentinel.orchestrator.manager import Deps, ManagerConfig, RunManager

    rec = Recorder()
    _wire(monkeypatch, rec)
    engaged = [False]
    cancelled: list[tuple[str, ...]] = []
    waited: list[float | None] = []

    class _Switch:
        def wait_done(self, timeout=None):
            waited.append(timeout)

    def make(settings, *, create_run, start_run, state_store, **kwargs):
        deps = Deps(create_run=create_run, start_run=start_run, state_store=state_store,
                    stop_file=settings.stop_file, writer=StandInWriter(),
                    process_flag=lambda: engaged[0], on_cancelled=cancelled.append)
        manager = RunManager(settings.data_dir, deps, ManagerConfig(day_cap_usd=Decimal("40")))
        submit = manager.submit

        def submit_then_kill(*args, **kw):
            result = submit(*args, **kw)
            engaged[0] = True  # the kill lands right after the item was queued
            return result

        manager.submit = submit_then_kill
        return manager

    fake(monkeypatch, "make_run_manager", make)
    fake(monkeypatch, "kill_switch", lambda: _Switch())
    _report(tmp_path)
    result = _ingest(tmp_path)
    assert result.exit_code == 3, result.output
    assert f"run {ULID} CANCELLED (ST-12)" in result.output and "busy" not in result.output
    assert rec.calls == ["arm", "create_run"]  # never started
    assert cancelled == [(ULID,)] and waited and waited[0] is not None
