# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P5-06 F-01 and its review: the kill drill's intake, and drills in a row in one process.
SCRIPTED: every run and timing here is offline test output with a scripted model, never a
measurement and never the G4 figure (CLAUDE.md rule 3; 05 §1 rule 3).

Without Docker: the drill ingests S01's `.eml` through the full intake (channel `eml`, detectors
ran) into its throwaway data directory, with a parse-child registry of its own. So the intake
works after a kill closed the process-wide registry (what the kill of an earlier drill of
`--repeat` leaves), and that registry stays closed. A rejected report, and an intake that
refuses or meets a kill, refuse the drill (exit 3 through the command) before anything is armed.

Marked `docker`: a `needs_info` answer that fills the steps, the expected and the actual
behaviour gets the L274 re-prompt and the drill reaches its kill point (the reason for F-01); two
drills in one process at the model point (both channels) and at the push point; and the command
`drill kill --point model --repeat 2`. Host rule (14 L193): every container belongs to a
throwaway instance of the drill under test, and the checks filter on that instance.
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from p211_kit import (
    REPO_ID,
    S01_DIR,
    V6_PASS,
    Env,
    build_env,
    cli_invoke,
    s01_triage_turn,
    s01_turns,
)
from test_drill import _instance_containers, ready

import sentinel.intake.api as intake_api
from sentinel import cli
from sentinel.domain.workitem import Channel, DetectorStatus
from sentinel.intake.text import IngestRefused
from sentinel.killswitch import children
from sentinel.killswitch import drill as drill_mod
from sentinel.killswitch import thread as kill_thread
from sentinel.killswitch.drill import (
    DrillChannel,
    DrillPoint,
    DrillRefused,
    DrillResult,
    DrillSeams,
    read_events,
)
from sentinel.killswitch.stop_request import KillEngaged, host_stop_file
from sentinel.llm.scripted import ScriptedHang, ScriptedModel, ScriptedStep, ScriptedTurn
from sentinel.storage.layout import StorageLayout

#: The summary line of two drills that both passed (`run_drills`).
TWO_PASS = "drills: 2 run, 2 PASS, 0 FAIL; 0 not run"


def _process_environment(monkeypatch: pytest.MonkeyPatch, env: Env, tmp_path: Path) -> Path:
    """What a `--repeat` series and the command read from the process: the host directories
    (HOME, XDG) and the system temporary directory, where each fresh drill directory is made.
    Both point into the test's own tree; the exception hooks the CLI installs are put back."""
    for name, value in env.environ.items():
        monkeypatch.setenv(name, value)
    base = (tmp_path / "tmp").resolve()
    base.mkdir(mode=0o700)
    monkeypatch.setattr(tempfile, "tempdir", str(base))
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    return base


def _arm_recorder(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    armed: list[dict[str, Any]] = []
    monkeypatch.setattr(kill_thread, "arm", lambda **kwargs: armed.append(kwargs))
    return armed


def _offline_drill(env: Env, drill_dir: Path) -> list[DrillResult]:
    """One drill up to its intake: the health check is the test seam, the image build does
    nothing, and the scripted model is never called (the tests stop the drill before it arms)."""
    seams = DrillSeams(model_adapter=ScriptedModel([]), health_check=ready)
    return drill_mod.run_drills(
        env.settings, repeat=1, point=DrillPoint.MODEL, channel=DrillChannel.CLI,
        build_image=lambda _s: None, drill_dir=drill_dir, seams=seams, environ=env.environ,
        say=lambda _line: None,
    )  # fmt: skip


def _nothing_started(drill_dir: Path) -> None:
    data_dir = drill_dir / ".sentinel"
    layout = StorageLayout(data_dir)
    assert not layout.traces_dir.exists() and not layout.db_path.exists()  # no run, no event
    assert not (data_dir / "STOP").exists() and not (data_dir / "reports").exists()
    assert not list(drill_dir.glob("drill-kill-*"))


# --- the intake call (no Docker) -----------------------------------------------------------------


def test_the_drill_ingests_the_eml_through_the_full_intake_in_a_registry_of_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The drill's intake is `intake.api.ingest_path` over S01's `.eml`, the throwaway settings
    and a fresh parse-child registry; the item is the full intake's. A kill closed the
    process-wide registry before (the kill of an earlier drill of `--repeat` does that): the
    intake still works, and that registry is neither replaced nor reopened. The stand-in item
    the recorder returns is a rejected one, so the drill refuses before it arms."""
    env = build_env(tmp_path / "main")
    drill_dir = tmp_path / "drill"
    real = intake_api.ingest_path
    seen: dict[str, Any] = {}

    def recorder(path: Any, *, repo_id: str, settings: Any, **kwargs: Any) -> Any:
        item = real(path, repo_id=repo_id, settings=settings, **kwargs)
        seen.update(path=Path(path), repo_id=repo_id, settings=settings, kwargs=kwargs, item=item)
        return SimpleNamespace(raw_path="rejected:rejected_unreadable")

    monkeypatch.setattr(intake_api, "ingest_path", recorder)
    armed = _arm_recorder(monkeypatch)
    process_wide = children.parse_children()
    process_wide.close()
    with pytest.raises(DrillRefused, match="report was rejected: the input cannot be opened"):
        _offline_drill(env, drill_dir)

    assert seen["path"] == S01_DIR / "report.eml" and seen["repo_id"] == REPO_ID
    throwaway = seen["settings"]
    assert throwaway.data_dir == drill_dir / ".sentinel"
    assert throwaway.data_dir != env.settings.data_dir
    assert set(seen["kwargs"]) == {"registry"}
    registry = seen["kwargs"]["registry"]
    assert isinstance(registry, children.ProcessGroupRegistry)
    assert registry is not process_wide and not registry.closed
    item = seen["item"]
    assert item.channel is Channel.EML and item.detectors is DetectorStatus.RAN
    assert item.repo_id == REPO_ID and {"s6", "s8"} <= {s.id for s in item.segments}
    assert Path(item.raw_path).parent == throwaway.data_dir / "raw"
    # Process-wide state is as the kill left it: the same registry, still closed, nothing armed.
    assert children.parse_children() is process_wide and process_wide.closed
    assert armed == [] and kill_thread._ARMED is None
    _nothing_started(drill_dir)
    assert not any(env.settings.data_dir.glob("raw/*"))  # the main directory got no input


@pytest.mark.parametrize("refusal", [IngestRefused, KillEngaged])
def test_an_intake_that_refuses_or_meets_a_kill_refuses_the_drill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, refusal: type[Exception]
) -> None:
    """`ingest` maps both to a refusal (cli.py); the drill does the same, before it arms."""
    env = build_env(tmp_path / "main")

    def refusing(path: Any, **_kwargs: Any) -> Any:
        raise refusal("the intake said no")

    monkeypatch.setattr(intake_api, "ingest_path", refusing)
    armed = _arm_recorder(monkeypatch)
    with pytest.raises(DrillRefused, match="could not be ingested: the intake said no"):
        _offline_drill(env, tmp_path / "drill")
    assert armed == [] and kill_thread._ARMED is None
    _nothing_started(tmp_path / "drill")


def test_cli_drill_kill_refuses_when_the_intake_meets_a_kill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The command: exit 3 and one refusal line, where the review measured "internal error:
    KillEngaged" and exit 5 at the second drill of `--repeat 2`."""
    env = build_env(tmp_path / "main")
    _process_environment(monkeypatch, env, tmp_path)

    def killed(path: Any, **_kwargs: Any) -> Any:
        raise KillEngaged("the kill switch is engaged; the parse child was stopped")

    monkeypatch.setattr(intake_api, "ingest_path", killed)
    armed = _arm_recorder(monkeypatch)
    seams = DrillSeams(model_adapter=ScriptedModel([]), health_check=ready)
    monkeypatch.setattr(drill_mod, "DrillSeams", lambda: seams)
    monkeypatch.setitem(cli._OVERRIDES, "build_image", lambda _settings: None)
    drill_dir = tmp_path / "drill"
    result = cli_invoke(monkeypatch, env, "drill", "kill", "--point", "model",
                        "--dir", str(drill_dir))
    assert result.exit_code == 3, result.output
    assert "refused: the drill's report could not be ingested" in result.output
    assert "the kill switch is engaged" in result.output
    assert "internal error" not in result.output and "Traceback" not in result.output
    assert armed == []
    _nothing_started(drill_dir)


# --- the whole drill, scripted, through the real sandbox (docker) -------------------------------


def _triage(**changes: Any) -> ScriptedTurn:
    """S01's scripted triage answer over the `.eml`'s segments: the claim is in s6 and the
    quoted s8 (`test_demo_scripted.py`)."""
    answer = json.loads(s01_triage_turn().content[0]["text"])
    answer["claim_segments"] = ["s6", "s8"]
    answer.update(changes)
    return ScriptedTurn(content=({"type": "text", "text": json.dumps(answer)},),
                        stop_reason="end_turn")


def _fixed_run() -> list[ScriptedStep]:
    """One whole scripted S01 run, up to the two V6 answers before PROPOSING."""
    return [_triage(), *s01_turns()[1:], V6_PASS, V6_PASS]


def _main_untouched(env: Env) -> None:
    """The main data directory got no run, no event and no stop, and no host-level stop exists:
    a drill kills only its own throwaway instance (L-I28)."""
    main = env.settings
    assert not any(main.data_dir.glob("runs/**/*"))
    assert not StorageLayout(main.data_dir).traces_dir.exists()
    assert not main.stop_file.exists() and not host_stop_file(main.host_cache_dir).exists()


def _each_passed_in_its_own_instance(results: list[DrillResult], base: Path, env: Env) -> None:
    assert [r.passed for r in results] == [True, True], [r.text for r in results]
    assert all(r.reached and r.outcome == "CANCELLED" for r in results)
    assert all(r.provenance == "scripted" and "SCRIPTED" in r.text for r in results)
    assert all("MEASURED" not in r.text for r in results)
    instances = [r.data["instance_id"] for r in results]
    assert len(set(instances)) == 2 and len({r.drill_dir for r in results}) == 2
    assert len({r.run_id for r in results}) == 2
    for result, instance in zip(results, instances, strict=True):
        assert result.drill_dir.parent == base  # a fresh directory each, in the test's tree
        assert (result.drill_dir / ".sentinel" / "STOP").exists()  # its own instance is stopped
        assert _instance_containers(instance) == []  # nothing of the instance is left
    _main_untouched(env)


@pytest.mark.docker
def test_a_needs_info_answer_that_gives_the_steps_is_re_prompted_and_the_drill_reaches_its_point(
    tmp_path: Path, docker_session: Any  # noqa: ANN401
) -> None:
    """F-01: the first triage answer says `needs_info` although it fills the steps, the expected
    and the actual behaviour; after the L274 re-prompt the second says `fix`. With the Phase 2
    text intake the item's detectors had not run, the three fields were dropped, no re-prompt
    came and the run ended NEEDS_INFO before the kill point (P5-04_drill_push_point.md)."""
    from sentinel.sandbox.builder import build_image

    env = build_env(tmp_path / "main")
    build_image(env.settings)  # what `doctor` does: the main health check needs an image ID
    hesitant = _triage(
        recommendation="needs_info", stop_reason_id="ST-03", missing_information=["version"],
        repro_steps=["Book room 12 from 14 to 18 November",
                     "Book room 12 from 12 to 16 November"],
        expected_behaviour="The second booking is refused because the stays overlap",
        actual_behaviour="The second booking is accepted without a warning",
    )
    model = ScriptedModel([hesitant, *_fixed_run()])
    [result] = drill_mod.run_drills(
        env.settings, repeat=1, point=DrillPoint.PUSH, channel=DrillChannel.CLI,
        build_image=build_image, drill_dir=tmp_path / "drill",
        seams=DrillSeams(model_adapter=model), environ=env.environ, say=lambda _line: None,
    )  # fmt: skip
    assert result.reached, result.data["kill_point_detail"]
    assert result.passed, result.text
    assert result.provenance == "scripted" and model.remaining == 0
    assert _instance_containers(result.data["instance_id"]) == []
    _main_untouched(env)
    # The run's own record: one triage with one re-prompt, and it is the L274 one.
    trace = StorageLayout(tmp_path / "drill" / ".sentinel").trace_path(str(result.run_id))
    [triage] = [e["data"] for e in read_events(trace) if e["type"] == "triage.result"]
    assert triage["result"]["recommendation"] == "fix"
    [[error]] = triage["reprompt_errors"]
    assert "needs_info contradicts" in error


@pytest.mark.docker
@pytest.mark.parametrize("channel", [DrillChannel.STOP_FILE, DrillChannel.CLI])
def test_two_drills_in_one_process_at_the_model_point(
    tmp_path: Path, docker_session: Any, monkeypatch: pytest.MonkeyPatch,  # noqa: ANN401
    channel: DrillChannel,
) -> None:
    """`--repeat 2`: the kill of drill 1 closes the process-wide parse-child registry for good;
    drill 2 still ingests its report, starts its own run and passes."""
    from sentinel.sandbox.builder import build_image

    env = build_env(tmp_path / "main")
    build_image(env.settings)
    base = _process_environment(monkeypatch, env, tmp_path)
    process_wide = children.parse_children()
    lines: list[str] = []
    results = drill_mod.run_drills(
        env.settings, repeat=2, point=DrillPoint.MODEL, channel=channel, build_image=build_image,
        seams=DrillSeams(model_adapter=ScriptedModel([ScriptedHang(), ScriptedHang()])),
        environ=env.environ, say=lambda line: lines.append(str(line)),
    )  # fmt: skip
    _each_passed_in_its_own_instance(results, base, env)
    assert TWO_PASS in lines
    # The kill switch of each drill held the process-wide registry, as `arm()` hands it over.
    assert children.parse_children() is process_wide and process_wide.closed


@pytest.mark.docker
def test_two_drills_in_one_process_at_the_push_point(
    tmp_path: Path, docker_session: Any, monkeypatch: pytest.MonkeyPatch  # noqa: ANN401
) -> None:
    """Each drill plays one whole scripted S01 run before its kill at PROPOSING."""
    from sentinel.sandbox.builder import build_image

    env = build_env(tmp_path / "main")
    build_image(env.settings)
    base = _process_environment(monkeypatch, env, tmp_path)
    process_wide = children.parse_children()
    model = ScriptedModel([*_fixed_run(), *_fixed_run()])
    lines: list[str] = []
    results = drill_mod.run_drills(
        env.settings, repeat=2, point=DrillPoint.PUSH, channel=DrillChannel.CLI,
        build_image=build_image, seams=DrillSeams(model_adapter=model), environ=env.environ,
        say=lambda line: lines.append(str(line)),
    )  # fmt: skip
    _each_passed_in_its_own_instance(results, base, env)
    assert TWO_PASS in lines and model.remaining == 0
    assert children.parse_children() is process_wide and process_wide.closed


@pytest.mark.docker
def test_cli_drill_kill_repeat_two_ends_ok_with_the_summary_line(
    tmp_path: Path, docker_session: Any, monkeypatch: pytest.MonkeyPatch  # noqa: ANN401
) -> None:
    """The command `drill kill --point model --repeat 2`, in process. The one test seam: the
    drill's default seams carry a SCRIPTED model (the CLI never passes one), so no key is needed
    and no model is called. The review measured drill 1 PASS, then "internal error:
    KillEngaged" and exit 5."""
    from sentinel.sandbox.builder import build_image

    env = build_env(tmp_path / "main")
    build_image(env.settings)
    base = _process_environment(monkeypatch, env, tmp_path)
    seams = DrillSeams(model_adapter=ScriptedModel([ScriptedHang(), ScriptedHang()]))
    monkeypatch.setattr(drill_mod, "DrillSeams", lambda: seams)
    result = cli_invoke(monkeypatch, env, "drill", "kill", "--point", "model", "--repeat", "2")
    out = result.output
    assert result.exit_code == 0, out
    assert TWO_PASS in out.splitlines()
    assert "--- drill 1 of 2 ---" in out and "--- drill 2 of 2 ---" in out
    assert out.count("drill result: PASS") == 2
    assert "internal error" not in out and "KillEngaged" not in out
    assert "SCRIPTED" in out and "LIVE run" not in out
    instances = re.findall(r"throwaway data directory: \S+ \(instance ([0-9a-f]+)\)", out)
    assert len(set(instances)) == 2
    for instance in instances:
        assert _instance_containers(instance) == []
    assert len(list(base.glob("sentinel-drill-*"))) == 2  # a fresh directory each
    _main_untouched(env)
