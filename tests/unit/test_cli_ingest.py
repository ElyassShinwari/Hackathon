# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""`ingest` (P2-10 acceptance a, a2, b, c; 14 L29, L45, L140). The seams `create_run`,
`arm` and `start_run` are fakes that record the order of the calls."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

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
from sentinel.domain.grammars import ULID_RE, matches
from sentinel.domain.run import Outcome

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
        return SimpleNamespace(run_id=ULID)

    def arm(self) -> None:
        self.calls.append("arm")

    def start_run(self, handle) -> Outcome:
        self.calls.append("start_run")
        return self.outcome


def _wire(monkeypatch, rec: Recorder, state: FakeState | None = None) -> FakeState:
    state = state or FakeState()
    fake(monkeypatch, "create_run", rec.create_run)
    fake(monkeypatch, "arm", rec.arm)
    fake(monkeypatch, "start_run", rec.start_run)
    fake(monkeypatch, "open_state_store", lambda settings: state)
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
    assert rec.calls == ["create_run", "arm", "start_run"]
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
    assert rec.calls == ["create_run"]  # arm and start_run never run
    assert "internal error" in result.output  # a redacted traceback is shown (D-05)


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


def test_other_formats_are_refused(project, tmp_path, monkeypatch) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec)
    _report(tmp_path, "mail.eml")
    result = _ingest(tmp_path, name="mail.eml")
    _assert_refused(result, rec)
    assert "Phase 3" in result.output


def test_raw_store_is_private_and_content_addressed(project, tmp_path, monkeypatch) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec)
    _report(tmp_path)
    _ingest(tmp_path)
    item = rec.items[0]
    raw = Path(item.raw_path)
    assert raw.name == item.content_hash
    assert raw.stat().st_mode & 0o777 == 0o600
    # The same report again is "already stored", not an error.
    assert _ingest(tmp_path).exit_code == 0


# --- missing seams ------------------------------------------------------------------------------


@pytest.mark.parametrize("seam", ["create_run", "start_run", "arm", "open_state_store"])
def test_missing_seam_exits_not_built(project, tmp_path, monkeypatch, seam) -> None:
    rec = Recorder()
    _wire(monkeypatch, rec)
    _report(tmp_path)
    make_missing(monkeypatch, seam)
    result = _ingest(tmp_path)
    assert result.exit_code == 6
    assert "not built yet" in result.output
    assert rec.calls == []
