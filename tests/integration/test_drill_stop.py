# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P5-06 F-01, second review: an operator's stop during a `drill kill --repeat` series. A stop is
a stop: once the main data directory's STOP file (`sentinel stop`) or the host-level one (`stop
--all-instances`) exists, no further drill starts. SCRIPTED: every run here is offline test
output with a scripted model, never a measurement (CLAUDE.md rule 3; 05 §1 rule 3).

The "host" directory is always the test's own XDG cache directory, never the real host-level
STOP file (`_stop_file` checks it).

Without Docker: a drill of a series reads both STOP files before it creates anything, and again
before its intake; a series that a stop ends prints its summary with the number of drills not
run and raises the same refusal as `preflight`, and the command exits 3.

Marked `docker`: the stop arrives between drill 1 and drill 2 (no seeding, no image build, no
parse child and no run after it), during the intake of drill 1, and during the run of drill 1.
Host rule (14 L193): every container belongs to a throwaway instance of the drill under test.
"""

from __future__ import annotations

import dataclasses
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from p211_kit import Env, build_env, cli_invoke
from test_drill import _instance_containers, ready
from test_drill_intake import _arm_recorder, _nothing_started, _process_environment

import sentinel.intake.api as intake_api
from sentinel import cli, demo
from sentinel.domain.common import Actor
from sentinel.domain.run import KillChannel
from sentinel.killswitch import children
from sentinel.killswitch import drill as drill_mod
from sentinel.killswitch.drill import (
    DrillChannel,
    DrillPoint,
    DrillRefused,
    DrillSeams,
    read_events,
)
from sentinel.killswitch.stop_request import StopFileContent, host_stop_file, write_stop_file
from sentinel.llm.scripted import ScriptedHang, ScriptedModel
from sentinel.storage.layout import StorageLayout

#: The refusal of `preflight` while an operator has stopped SENTINEL; every later read of the two
#: STOP files gives the same one.
STOPPED = "the main data directory's STOP file or the host-level STOP file exists"
#: How the summary line of a series ends when a stop cut it short.
BECAUSE = "because an operator's STOP file exists"
BOTH = pytest.mark.parametrize("which", ["host", "main"])


def _stop_file(env: Env, which: str, tmp_path: Path) -> Path:
    """The operator's STOP file under test: the host-level one or the main data directory's.
    Both must lie in the test's own tree: never the real host-level STOP file."""
    main = env.settings
    target = host_stop_file(main.host_cache_dir) if which == "host" else main.stop_file
    assert tmp_path.resolve() in Path(target).resolve().parents, target
    return Path(target)


def _operator_stops(target: Path) -> None:
    """What `sentinel stop` does first: the STOP file, written with the real writer."""
    write_stop_file(target, StopFileContent(requested_at_ns=time.time_ns(),
                                            channel=KillChannel.CLI, actor=Actor.OPERATOR))


@dataclasses.dataclass
class Work:
    """What a drill does before its run, counted."""

    seeds: int = 0
    builds: int = 0
    parse_children: int = 0


def _counted(
    monkeypatch: pytest.MonkeyPatch,
    build: Callable[[Any], Any] = lambda _settings: None,
    before_child: Callable[[int], None] = lambda _number: None,
) -> tuple[Work, Callable[[Any], Any]]:
    """Count the seedings of the source repository, the image builds and the parse children;
    returns the counts and the build seam. `before_child` runs just before each parse child
    starts, with its number: the moment "during the intake", after the drill's last stop read."""
    work = Work()
    real_seed, real_child = demo._seed, intake_api.run_child

    def seed(*args: Any, **kwargs: Any) -> Any:
        work.seeds += 1
        return real_seed(*args, **kwargs)

    def child(*args: Any, **kwargs: Any) -> Any:
        work.parse_children += 1
        before_child(work.parse_children)
        return real_child(*args, **kwargs)

    def build_image(settings: Any) -> Any:
        work.builds += 1
        return build(settings)

    monkeypatch.setattr(demo, "_seed", seed)
    monkeypatch.setattr(intake_api, "run_child", child)
    return work, build_image


def _offline(monkeypatch: pytest.MonkeyPatch) -> tuple[DrillSeams, list[dict[str, Any]]]:
    """No Docker: the health check is the test seam, `arm` only records, and a drill that gets
    as far as its runner start (which would ask Docker) was not refused: that fails the test."""

    def start(_settings: Any, *, manager: Any) -> Any:
        raise AssertionError("the drill was not refused: it reached its runner start")

    monkeypatch.setitem(cli._OVERRIDES, cli.RUNNER_START_SEAM, start)
    seams = DrillSeams(model_adapter=ScriptedModel([]), health_check=ready)
    return seams, _arm_recorder(monkeypatch)


def _summary(lines: list[str]) -> str:
    [line] = [line for line in lines if line.startswith("drills: ")]
    return line


# --- every drill reads the stop (no Docker) ------------------------------------------------------


@BOTH
def test_a_stop_refuses_a_drill_of_a_series_before_anything_of_it_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, which: str
) -> None:
    """`preflight` runs once per series. A later drill of the series (`preflight_done`) reads
    the two STOP files itself and gives the same refusal, before its directory, its seeding, its
    image build and its parse child."""
    env = build_env(tmp_path / "main")
    seams, armed = _offline(monkeypatch)
    work, build_image = _counted(monkeypatch)
    _operator_stops(_stop_file(env, which, tmp_path))
    with pytest.raises(DrillRefused, match=STOPPED) as at_start:
        drill_mod.preflight(env.settings, seams)
    lines: list[str] = []
    with pytest.raises(DrillRefused, match=STOPPED) as later:
        drill_mod.run_drill(
            env.settings, point=DrillPoint.MODEL, channel=DrillChannel.CLI,
            build_image=build_image, drill_dir=tmp_path / "drill", seams=seams,
            environ=env.environ, say=lines.append, preflight_done=True,
        )  # fmt: skip
    assert str(later.value) == str(at_start.value)
    assert work == Work() and armed == [] and lines == []
    assert not (tmp_path / "drill").exists()


@BOTH
def test_a_stop_that_arrives_while_a_drill_is_prepared_refuses_it_before_its_intake(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, which: str
) -> None:
    """The seeding and the image build take time (the build up to minutes): the stop is read
    again after them. Here it arrives during the build: no parse child, nothing armed, no run."""
    env = build_env(tmp_path / "main")
    seams, armed = _offline(monkeypatch)
    target = _stop_file(env, which, tmp_path)
    work, build_image = _counted(monkeypatch, build=lambda _settings: _operator_stops(target))
    drill_dir = tmp_path / "drill"
    with pytest.raises(DrillRefused, match=STOPPED):
        drill_mod.run_drill(
            env.settings, point=DrillPoint.MODEL, channel=DrillChannel.CLI,
            build_image=build_image, drill_dir=drill_dir, seams=seams, environ=env.environ,
            say=lambda _line: None, preflight_done=True,
        )  # fmt: skip
    assert work == Work(seeds=1, builds=1, parse_children=0) and armed == []
    assert not (drill_dir / ".sentinel" / "raw").exists()  # the report was not even received
    _nothing_started(drill_dir)


@BOTH
def test_a_stop_ends_a_series_with_its_summary_and_the_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, which: str
) -> None:
    """The stop arrives when drill 1 of 2 is announced, after the series' preflight. The series
    prints where it stopped and its summary line with the number of drills not run and why, and
    then raises preflight's refusal, with the drills that ran (none here)."""
    env = build_env(tmp_path / "main")
    base = _process_environment(monkeypatch, env, tmp_path)
    seams, armed = _offline(monkeypatch)
    target = _stop_file(env, which, tmp_path)
    work, build_image = _counted(monkeypatch)
    lines: list[str] = []

    def say(line: object) -> None:
        lines.append(str(line))
        if str(line) == "--- drill 1 of 2 ---":
            _operator_stops(target)

    with pytest.raises(DrillRefused, match=STOPPED) as caught:
        drill_mod.run_drills(
            env.settings, repeat=2, point=DrillPoint.MODEL, channel=DrillChannel.CLI,
            build_image=build_image, seams=seams, environ=env.environ, say=say,
        )  # fmt: skip
    assert caught.value.results == () and caught.value.not_run == 2
    assert _summary(lines) == f"drills: 0 run, 0 PASS, 0 FAIL; 2 not run {BECAUSE}"
    [where] = [line for line in lines if line.startswith("stopped at drill")]
    assert where.startswith("stopped at drill 1: an operator's STOP file exists")
    assert where.endswith("2 drill(s) not run")
    assert work == Work() and armed == [] and not list(base.iterdir())


@BOTH
def test_a_stop_is_reported_when_it_arrives_while_a_drill_is_refused_another_way(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, which: str
) -> None:
    """A stop that arrives after a drill's last read can end that drill with another refusal
    (under a host-level stop its run is not queued; here the report is rejected). The series
    then reads the stop again: both refusals are printed, and it ends as a stopped series."""
    env = build_env(tmp_path / "main")
    _process_environment(monkeypatch, env, tmp_path)
    seams, armed = _offline(monkeypatch)
    target = _stop_file(env, which, tmp_path)

    def rejected_and_stopped(path: Any, **_kwargs: Any) -> Any:
        _operator_stops(target)
        return SimpleNamespace(raw_path="rejected:rejected_unreadable")

    monkeypatch.setattr(intake_api, "ingest_path", rejected_and_stopped)
    lines: list[str] = []
    with pytest.raises(DrillRefused, match=STOPPED) as caught:
        drill_mod.run_drills(
            env.settings, repeat=2, point=DrillPoint.MODEL, channel=DrillChannel.CLI,
            build_image=lambda _settings: None, seams=seams, environ=env.environ,
            say=lambda line: lines.append(str(line)),
        )  # fmt: skip
    assert caught.value.results == () and caught.value.not_run == 2
    assert "refused: the drill's report was rejected: the input cannot be opened" in lines
    assert any(line.startswith("stopped at drill 1: an operator's STOP file") for line in lines)
    assert _summary(lines) == f"drills: 0 run, 0 PASS, 0 FAIL; 2 not run {BECAUSE}"
    assert armed == []


def test_cli_drill_kill_exits_3_with_the_summary_when_a_stop_ends_the_series(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The command: the summary line, then preflight's refusal, and exit 3, never 0."""
    env = build_env(tmp_path / "main")
    base = _process_environment(monkeypatch, env, tmp_path)
    seams, armed = _offline(monkeypatch)
    target = _stop_file(env, "host", tmp_path)
    work, build_image = _counted(monkeypatch)
    monkeypatch.setattr(drill_mod, "DrillSeams", lambda: seams)
    monkeypatch.setitem(cli._OVERRIDES, "build_image", build_image)
    real_say = cli._say

    def say(text: object = "") -> None:
        real_say(text)
        if str(text) == "--- drill 1 of 2 ---":
            _operator_stops(target)

    monkeypatch.setattr(cli, "_say", say)
    result = cli_invoke(monkeypatch, env, "drill", "kill", "--point", "model", "--repeat", "2")
    out = result.output.splitlines()
    assert result.exit_code == 3, result.output
    assert f"drills: 0 run, 0 PASS, 0 FAIL; 2 not run {BECAUSE}" in out
    assert any(line.startswith("refused: ") and STOPPED in line for line in out)
    assert "internal error" not in result.output and "Traceback" not in result.output
    assert work == Work() and armed == [] and not list(base.iterdir())


# --- the stop and real drills, scripted, through the real sandbox (docker) -----------------------


def _one_drill_directory(base: Path, lines: list[str]) -> None:
    assert len(list(base.glob("sentinel-drill-*"))) == 1
    assert sum(1 for line in lines if line.startswith("throwaway data directory:")) == 1


def _runs_announced(lines: list[str]) -> int:
    """The drill says `run: <ID>` once it has submitted its run."""
    return sum(1 for line in lines if re.fullmatch(r"run: [0-9A-Z]{26}", line))


@pytest.mark.docker
@BOTH
def test_a_stop_between_two_drills_refuses_the_second(
    tmp_path: Path, docker_session: Any, monkeypatch: pytest.MonkeyPatch, which: str  # noqa: ANN401
) -> None:
    """Drill 1 runs and passes. The stop arrives when drill 2 is announced: no seeding, no
    image build, no parse child and no run after it. The review measured, before this: under the
    host-level stop the drill seeded, built, parsed and was refused only at its run; under the
    main data directory's stop drill 2 ran completely."""
    from sentinel.sandbox.builder import build_image as real_build

    env = build_env(tmp_path / "main")
    real_build(env.settings)  # what `doctor` does: the main health check needs an image ID
    base = _process_environment(monkeypatch, env, tmp_path)
    target = _stop_file(env, which, tmp_path)
    work, build_image = _counted(monkeypatch, build=real_build)
    model = ScriptedModel([ScriptedHang(), ScriptedHang()])
    lines: list[str] = []
    at_the_stop: list[Work] = []

    def say(line: object) -> None:
        lines.append(str(line))
        if str(line) == "--- drill 2 of 2 ---":
            at_the_stop.append(dataclasses.replace(work))
            _operator_stops(target)

    with pytest.raises(DrillRefused, match=STOPPED) as caught:
        drill_mod.run_drills(
            env.settings, repeat=2, point=DrillPoint.MODEL, channel=DrillChannel.CLI,
            build_image=build_image, seams=DrillSeams(model_adapter=model),
            environ=env.environ, say=say,
        )  # fmt: skip
    with pytest.raises(DrillRefused) as at_start:
        drill_mod.preflight(env.settings, DrillSeams(model_adapter=model, health_check=ready))
    assert str(caught.value) == str(at_start.value)  # the same refusal as at a series' start
    [first] = caught.value.results
    assert first.passed, first.text
    assert caught.value.not_run == 1
    assert at_the_stop == [Work(seeds=1, builds=1, parse_children=1)]
    assert work == at_the_stop[0]  # nothing of drill 2 after the stop
    # And no second run. (The kill of drill 1 can land before its model call is sent, so the
    # scripted model saw one request at most; its second step was never asked for.)
    assert _runs_announced(lines) == 1 and len(model.requests) <= 1 and model.remaining >= 1
    assert _summary(lines) == f"drills: 1 run, 1 PASS, 0 FAIL; 1 not run {BECAUSE}"
    assert any(line.startswith("stopped at drill 2: an operator's STOP file") for line in lines)
    _one_drill_directory(base, lines)
    assert _instance_containers(first.data["instance_id"]) == []
    assert not any(env.settings.data_dir.glob("runs/**/*"))  # the main directory got no run


@pytest.mark.docker
def test_cli_drill_kill_repeat_exits_3_when_a_stop_arrives_between_two_drills(
    tmp_path: Path, docker_session: Any, monkeypatch: pytest.MonkeyPatch  # noqa: ANN401
) -> None:
    """The command, with the one test seam of `test_drill_intake.py` (a SCRIPTED model in the
    drill's default seams). Drill 1 passes, so only the refusal keeps the exit code from 0."""
    from sentinel.sandbox.builder import build_image

    env = build_env(tmp_path / "main")
    build_image(env.settings)
    base = _process_environment(monkeypatch, env, tmp_path)
    target = _stop_file(env, "host", tmp_path)
    seams = DrillSeams(model_adapter=ScriptedModel([ScriptedHang(), ScriptedHang()]))
    monkeypatch.setattr(drill_mod, "DrillSeams", lambda: seams)
    real_say = cli._say

    def say(text: object = "") -> None:
        real_say(text)
        if str(text) == "--- drill 2 of 2 ---":
            _operator_stops(target)

    monkeypatch.setattr(cli, "_say", say)
    result = cli_invoke(monkeypatch, env, "drill", "kill", "--point", "model", "--repeat", "2")
    out = result.output.splitlines()
    assert result.exit_code == 3, result.output
    assert result.output.count("drill result: PASS") == 1
    assert f"drills: 1 run, 1 PASS, 0 FAIL; 1 not run {BECAUSE}" in out
    assert any(line.startswith("refused: ") and STOPPED in line for line in out)
    assert "internal error" not in result.output
    _one_drill_directory(base, out)


@pytest.mark.docker
@BOTH
def test_a_stop_that_arrives_during_the_intake_of_a_drill(
    tmp_path: Path, docker_session: Any, monkeypatch: pytest.MonkeyPatch, which: str  # noqa: ANN401
) -> None:
    """After a drill's last read of the stop: the parse child is not reached by it and ends.
    Host-level: the drill's own kill switch sees the file, so its run does not start (no model
    call) and the series ends as a stopped one. Main data directory: the drill's throwaway
    instance is not touched (L-I28), it runs to its own kill and passes, and drill 2 is
    refused."""
    from sentinel.sandbox.builder import build_image as real_build

    env = build_env(tmp_path / "main")
    real_build(env.settings)
    base = _process_environment(monkeypatch, env, tmp_path)
    target = _stop_file(env, which, tmp_path)

    def during_the_first_intake(number: int) -> None:
        if number == 1:
            _operator_stops(target)

    work, build_image = _counted(monkeypatch, build=real_build,
                                 before_child=during_the_first_intake)
    model = ScriptedModel([ScriptedHang(), ScriptedHang()])
    lines: list[str] = []
    with pytest.raises(DrillRefused, match=STOPPED) as caught:
        drill_mod.run_drills(
            env.settings, repeat=2, point=DrillPoint.MODEL, channel=DrillChannel.CLI,
            build_image=build_image, seams=DrillSeams(model_adapter=model),
            environ=env.environ, say=lambda line: lines.append(str(line)),
        )  # fmt: skip
    results, not_run = caught.value.results, caught.value.not_run
    assert work == Work(seeds=1, builds=1, parse_children=1)  # drill 1's only
    _one_drill_directory(base, lines)
    if which == "host":
        assert model.requests == [] and model.remaining == 2  # no run started: no model call
        assert not any(r.passed for r in results) and len(results) + not_run == 2
        assert re.fullmatch(rf"drills: [01] run, 0 PASS, [01] FAIL; [12] not run {BECAUSE}",
                            _summary(lines))
        # The drill's own kill switch ran its kill path for the host-level stop.
        assert children.parse_children().closed
    else:
        [first] = results
        assert first.passed, first.text
        assert not_run == 1 and _runs_announced(lines) == 1 and model.remaining >= 1
        assert _summary(lines) == f"drills: 1 run, 1 PASS, 0 FAIL; 1 not run {BECAUSE}"
    instances = re.findall(r"\(instance ([0-9a-f]+)\)", "\n".join(lines))
    assert len(instances) == 1 and _instance_containers(instances[0]) == []


@pytest.mark.docker
def test_a_host_level_stop_kills_a_running_drill_and_ends_the_series(
    tmp_path: Path, docker_session: Any, monkeypatch: pytest.MonkeyPatch  # noqa: ANN401
) -> None:
    """`stop --all-instances` while drill 1 runs: the drill's own kill switch watches the
    host-level STOP file and kills the run, before the drill's kill point (`test`: the scripted
    model hangs in its first call). The series ends there, as a stopped one: drill 2 is not run
    because of the stop, and the series does not return as if it were only a missed point."""
    from sentinel.sandbox.builder import build_image

    env = build_env(tmp_path / "main")
    build_image(env.settings)
    base = _process_environment(monkeypatch, env, tmp_path)
    target = _stop_file(env, "host", tmp_path)
    model = ScriptedModel([ScriptedHang(), ScriptedHang()])
    series_over = threading.Event()

    def stop_once_the_model_is_called() -> None:
        while not model.in_flight.is_set():
            if series_over.wait(0.005):
                return  # the series ended without a model call: nothing to stop
        _operator_stops(target)

    operator = threading.Thread(target=stop_once_the_model_is_called, daemon=True)
    operator.start()
    lines: list[str] = []
    try:
        with pytest.raises(DrillRefused, match=STOPPED) as caught:
            drill_mod.run_drills(
                env.settings, repeat=2, point=DrillPoint.TEST, channel=DrillChannel.CLI,
                build_image=build_image, seams=DrillSeams(model_adapter=model),
                environ=env.environ, say=lambda line: lines.append(str(line)),
            )  # fmt: skip
    finally:
        series_over.set()
        operator.join(10)
    [first] = caught.value.results
    assert not first.reached and first.outcome == "CANCELLED" and not first.passed
    assert caught.value.not_run == 1 and len(model.requests) == 1
    assert "stopped after drill 1: the kill point was not reached; 1 drill(s) not run" in lines
    assert _summary(lines) == f"drills: 1 run, 0 PASS, 1 FAIL; 1 not run {BECAUSE}"
    system = read_events(StorageLayout(first.drill_dir / ".sentinel").system_trace_path)
    reasons = [str((e.get("data") or {}).get("reason")) for e in system
               if e.get("type") == "kill.requested"]
    assert reasons and all("host-level STOP file" in reason for reason in reasons), reasons
    assert children.parse_children().closed  # closed by that kill, not by the drill's own
    _one_drill_directory(base, lines)
    assert _instance_containers(first.data["instance_id"]) == []
