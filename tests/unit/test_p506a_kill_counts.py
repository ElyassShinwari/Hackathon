# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""RT-AUD-03 (P5-06a-kill): two kill paths that sweep one container count it once (KS-I6).

Live evidence (run 01M8HRXZ72JAGES39M2XWDAJFE; the G8 `stop --all-instances` window): the
route's cross-process stop and the run's kill thread each wrote `kill.completed` with
"1 container(s) killed" for one container. A sweep now counts only what its own
`docker rm --force` printed; a container another path removed first is "already gone".
Scripted, with a runner double of the Docker CLI: never a G4 figure (05 §1 rule 3).
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Sequence
from pathlib import Path

import pytest

from sentinel.domain.common import Actor
from sentinel.domain.events import EventType, KillCompletedData, KillStepTiming
from sentinel.domain.policy import RefuseAllPermitRegistry
from sentinel.domain.run import KillChannel, KillFlag, KillScope
from sentinel.domain.sandbox import ContainerScope, LabelKillReport
from sentinel.domain.seams import StopReport
from sentinel.killswitch.channels import _took_effect
from sentinel.killswitch.kill_path import (
    ALREADY_GONE,
    STEP_NAMES,
    Dependencies,
    KillRequest,
    container_counts,
    kill_completed_draft,
    merge_sweeps,
)
from sentinel.killswitch.stop_request import execute_run_stop, execute_stop
from sentinel.sandbox.collaborators import DockerCallResult
from sentinel.sandbox.docker_sandbox import DockerSandbox
from sentinel.sandbox.labels import LabelSweeper
from support.faults.kill_fakes import KillRig

DONE_S = 10.0
INSTANCE = "0123456789abcdef0123456789abcdef"  # the KillRig's instance
LONG_RUN = "01M8HRXZ72JAGES39M2XWDAJFE"


@pytest.fixture(autouse=True)
def _short_label_kill_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    from sentinel.killswitch import kill_path

    monkeypatch.setattr(kill_path, "LABEL_KILL_DEADLINE_S", 0.2)


# --- The runner double: one daemon, one view per kill path ---------------------------------------


class Daemon:
    """The containers of one Docker daemon, shared by the kill paths' runner views."""

    def __init__(self) -> None:
        self.containers: dict[str, tuple[str, dict[str, str]]] = {}
        self.lock = threading.Lock()
        self.refuse: set[str] = set()  # IDs whose removal fails and leaves them in place

    def add(self, name: str, labels: dict[str, str]) -> str:
        container_id = secrets.token_hex(32)
        with self.lock:
            self.containers[container_id] = (name, labels)
        return container_id

    def snapshot(self) -> dict[str, tuple[str, dict[str, str]]]:
        with self.lock:
            return dict(self.containers)


def _matches(labels: dict[str, str], filters: Sequence[str]) -> bool:
    for value in filters:
        key, eq, want = value.removeprefix("label=").partition("=")
        if key not in labels or (eq and labels[key] != want):
            return False
    return True


class View:
    """One kill path's `DockerRunner` on the shared daemon.

    - `stale`: its first `ps` answers what the daemon held when the race began, so it lists a
      container the other path removes before this path's `rm` lands (the live interleaving).
    - `failure`: how its `rm --force` fails for a container the daemon no longer holds, as
      Docker's CLI does: "in_progress" (409 "removal ... already in progress", exit 1) or
      "no_such" ("No such container" on stderr only; exit 0 under --force).
    - `no_answer`: its `rm` removes what it names but gives no answer (the runner's timeout).
    - `extra_stdout`: lines added to the `rm` output (a foreign ID, an omission marker).
    """

    def __init__(
        self,
        daemon: Daemon,
        *,
        stale: dict[str, tuple[str, dict[str, str]]] | None = None,
        failure: str = "in_progress",
        no_answer: bool = False,
        extra_stdout: bytes = b"",
    ) -> None:
        self.daemon = daemon
        self.stale = stale
        self.failure = failure
        self.no_answer = no_answer
        self.extra_stdout = extra_stdout
        self.rm_calls: list[list[str]] = []

    def call(self, args: Sequence[str], *, timeout: float) -> DockerCallResult:
        args = list(args)
        if args[0] == "ps":
            filters = [args[i + 1] for i, a in enumerate(args) if a == "--filter"]
            if self.stale is not None:
                source, self.stale = self.stale, None
            else:
                source = self.daemon.snapshot()
            lines = [
                f"{cid}\t{name}" for cid, (name, lab) in source.items() if _matches(lab, filters)
            ]
            return DockerCallResult(0, ("\n".join(lines) + "\n").encode(), b"")
        if args[:2] == ["rm", "--force"]:
            return self._rm(args[2:])
        return DockerCallResult(1, b"", b"unknown fake command")

    def _rm(self, ids: list[str]) -> DockerCallResult:
        self.rm_calls.append(ids)
        removed, missing = [], []
        with self.daemon.lock:
            for cid in ids:
                if cid in self.daemon.containers and cid not in self.daemon.refuse:
                    del self.daemon.containers[cid]
                    removed.append(cid)
                elif cid not in self.daemon.containers:
                    missing.append(cid)
        if self.no_answer:
            return DockerCallResult(None, b"", b"DockerTimeout", timed_out=True)
        out = "".join(f"{cid}\n" for cid in removed).encode() + self.extra_stdout
        refused = [cid for cid in ids if cid in self.daemon.refuse]
        if self.failure == "no_such":
            err = "".join(f"Error response from daemon: No such container: {c}\n" for c in missing)
            code = 1 if refused else 0
        else:
            err = "".join(
                f"Error response from daemon: removal of container {c} is already in progress\n"
                for c in missing
            )
            code = 1 if (missing or refused) else 0
        return DockerCallResult(code, out, err.encode())

    def start(self, args: Sequence[str], *, timeout_s: float) -> object:
        raise AssertionError("a kill never starts a container (L18)")


def _sandbox(tmp_path: Path, name: str, view: View) -> DockerSandbox:
    """The real permit-exempt `kill_by_label` (P2-05a) over a view of the daemon."""
    from conftest import make_sandbox_settings, write_instance_id

    settings = make_sandbox_settings(tmp_path / name, docker_call_timeout_s=1.0)
    write_instance_id(settings, INSTANCE)
    return DockerSandbox(
        settings,
        permits=RefuseAllPermitRegistry(),  # exempt methods only
        kill_flag=KillFlag(),
        runner=view,  # type: ignore[arg-type]
        worktrees=object(),  # type: ignore[arg-type]  # never reached by exempt methods
    )


def _completed(rig: KillRig) -> dict[str, tuple[str, KillCompletedData]]:
    """origin -> (summary, data) of each kill.completed in the system trace."""
    found: dict[str, tuple[str, KillCompletedData]] = {}
    for draft in rig.sink.of_type(EventType.KILL_COMPLETED):
        origin = draft.summary.removeprefix("kill completed (").partition(")")[0]
        assert origin not in found, f"two kill.completed from {origin}"
        found[origin] = (draft.summary, KillCompletedData.model_validate(draft.data))
    return found


def _killed_count(summary: str) -> int:
    return int(summary.split(" container(s) killed")[0].rsplit("; ", 1)[-1])


# --- The finding: two kill paths, one container ----------------------------------------------------


@pytest.mark.parametrize("failure", ["in_progress", "no_such"])
@pytest.mark.parametrize("first", ["stop", "kill thread"])
@pytest.mark.parametrize("scope", ["run", "global"])
def test_two_kill_paths_report_one_container_once(
    tmp_path: Path, scope: str, first: str, failure: str
) -> None:
    """The route's cross-process stop (`execute_run_stop`, or `execute_stop` for a global
    stop) and the kill thread both sweep one container; the second sweep's `rm --force` fails
    for the container the first removed. Across the two `kill.completed` records it is
    counted, and named in `containers_killed`, exactly once; the other says "already gone"."""
    rig = KillRig(tmp_path)
    run = rig.add_run()
    daemon = Daemon()
    name = f"sentinel-{run.run_id.lower()}-0011aabb"
    daemon.add(name, {"sentinel.run": run.run_id, "sentinel.instance": INSTANCE})
    race_start = daemon.snapshot()  # the second path listed it before the first one's rm
    stale = {"stale": race_start, "failure": failure}
    stop_view = View(daemon, **stale) if first == "kill thread" else View(daemon)  # type: ignore[arg-type]
    thread_view = View(daemon, **stale) if first == "stop" else View(daemon)  # type: ignore[arg-type]
    rig.switch._path._label_killer = _sandbox(tmp_path, "thread", thread_view)  # type: ignore[assignment]
    deps = Dependencies(
        state_store=rig.store,
        event_sink=rig.sink,
        label_killer=_sandbox(tmp_path, "stop", stop_view),
        ledger_reader=rig.ledger,
    )

    def stop() -> StopReport:
        if scope == "run":
            return execute_run_stop(
                run.run_id, "stop", Actor.OPERATOR, stop_file=rig.stop_file, deps=deps,
                channel=KillChannel.DASHBOARD,
            )  # fmt: skip
        return execute_stop(
            "stop", Actor.OPERATOR, ContainerScope.INSTANCE, stop_file=rig.stop_file, deps=deps,
            channel=KillChannel.DASHBOARD,
        )  # fmt: skip

    def kill_thread():  # noqa: ANN202
        rig.switch.start()
        if scope == "run":
            rig.switch.request_kill(
                KillScope.RUN, run.run_id, KillChannel.CLI, Actor.OPERATOR, time.time_ns(), "k"
            )
            done = rig.switch.wait_run_done(run.run_id, DONE_S)
        else:
            rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "k")
            done = rig.switch.wait_done(DONE_S)
        rig.switch.shutdown()  # the later path's request file wakes no second kill here
        assert done is not None and done.ok, done and done.failures
        return done

    try:
        if first == "stop":
            report, outcome = stop(), kill_thread()
        else:
            outcome = kill_thread()
            report = stop()
    finally:
        rig.switch.shutdown()

    # KS-I2: the container is gone; both paths swept, and neither has one remaining.
    assert daemon.snapshot() == {}
    assert stop_view.rm_calls and thread_view.rm_calls, "both kill paths swept"
    assert not report.containers.remaining and not report.errors, report.errors
    records = _completed(rig)
    assert set(records) == {"stop command", "kill thread"}
    assert all(not data.containers_remaining for _, data in records.values())
    # RT-AUD-03: counted once in total, and named once, by the path whose rm removed it.
    assert sum(_killed_count(summary) for summary, _ in records.values()) == 1
    named = [c for _, data in records.values() for c in data.containers_killed]
    assert named == [name]
    winner, loser = (
        ("stop command", "kill thread") if first == "stop" else ("kill thread", "stop command")
    )
    assert "1 container(s) killed" in records[winner][0]
    assert ALREADY_GONE not in records[winner][0]
    assert f"0 container(s) killed; 1 {ALREADY_GONE}" in records[loser][0]
    assert records[loser][1].containers_killed == ()
    # The stop's own report and the kill thread's report say the same.
    stop_gone = (name,) if first == "kill thread" else ()
    assert report.containers.already_gone == stop_gone
    assert report.containers.killed == (() if stop_gone else (name,))
    thread_gone = outcome.containers.already_gone
    assert thread_gone == ((name,) if first == "stop" else ())
    assert f"containers {ALREADY_GONE}: {name if thread_gone else 'none'}" in outcome.report_text
    detail = outcome.steps["containers_killed"].detail
    assert detail.startswith(
        "0 container(s) killed; 1 " if thread_gone else "1 container(s) killed;"
    )


# --- The sweep's attribution --------------------------------------------------------------------


def _sweep(view: View) -> LabelKillReport:
    return LabelSweeper(view, call_timeout_s=1.0).sweep(  # type: ignore[arg-type]
        ContainerScope.RUN, [f"label=sentinel.run={LONG_RUN}"], deadline_s=0.5
    )


@pytest.mark.parametrize("failure", ["in_progress", "no_such"])
def test_a_batch_splits_into_this_paths_kills_and_another_paths(failure: str) -> None:
    daemon = Daemon()
    labels = {"sentinel.run": LONG_RUN}
    ours = daemon.add("ours", labels)
    theirs = daemon.add("theirs", labels)
    race_start = daemon.snapshot()
    with daemon.lock:
        del daemon.containers[theirs]  # the other path's rm landed after this listing
    report = _sweep(View(daemon, stale=race_start, failure=failure))
    assert report.killed == ("ours",) and report.already_gone == ("theirs",)
    assert report.remaining == () and ours not in daemon.snapshot()


def test_an_rm_that_gave_no_answer_counts_what_it_named_as_killed_here() -> None:
    """A timed-out `rm` may have removed what it named: never "another kill path" without
    evidence, so no container is left unclaimed by every path."""
    daemon = Daemon()
    daemon.add("slow", {"sentinel.run": LONG_RUN})
    report = _sweep(View(daemon, no_answer=True))
    assert report.killed == ("slow",) and report.already_gone == () and report.remaining == ()


@pytest.mark.parametrize(
    "extra",
    [
        b"0" * 64 + b"\n",  # an ID this rm was not given
        b"\n[sentinel: 12 bytes omitted]\n",  # the bounded-output marker
        b"  \r\n",
    ],
)
def test_output_that_names_no_listed_container_is_never_claimed(extra: bytes) -> None:
    daemon = Daemon()
    labels = {"sentinel.run": LONG_RUN}
    gone = daemon.add("gone", labels)
    race_start = daemon.snapshot()
    with daemon.lock:
        del daemon.containers[gone]
    report = _sweep(View(daemon, stale=race_start, extra_stdout=extra))
    assert report.killed == () and report.already_gone == ("gone",)


def test_a_container_that_stays_is_remaining_only() -> None:
    """The remaining-containers check is unchanged (KS-I2): a container this sweep could not
    remove is neither killed nor already gone."""
    daemon = Daemon()
    stuck = daemon.add("stuck", {"sentinel.run": LONG_RUN})
    daemon.refuse.add(stuck)
    report = _sweep(View(daemon))
    assert report.remaining == ("stuck",) and report.killed == () and report.already_gone == ()


def test_printed_ids_with_a_carriage_return_still_count() -> None:
    daemon = Daemon()
    daemon.add("crlf", {"sentinel.run": LONG_RUN})

    class CrLf(View):
        def _rm(self, ids: list[str]) -> DockerCallResult:
            result = super()._rm(ids)
            return DockerCallResult(result.returncode, result.stdout.replace(b"\n", b"\r\n"), b"")

    assert _sweep(CrLf(daemon)).killed == ("crlf",)


# --- The kill paths' retries and wording ------------------------------------------------------------


class _TwoSweeps:
    """A label killer whose first sweep leaves one container listed and whose second removes
    it: the kill's report keeps the first sweep's kill as well."""

    def __init__(self) -> None:
        self.calls = 0

    def kill_by_label(self, scope: ContainerScope, run_id: str | None = None) -> LabelKillReport:
        self.calls += 1
        if self.calls == 1:
            return LabelKillReport(
                scope=scope, killed=("a",), remaining=("b",), already_gone=("c",),
                duration_seconds=0.01,
            )  # fmt: skip
        return LabelKillReport(scope=scope, killed=("b",), duration_seconds=0.01)


def test_the_kill_path_keeps_every_sweeps_kills(tmp_path: Path) -> None:
    rig = KillRig(tmp_path)
    killer = _TwoSweeps()
    rig.switch._path._label_killer = killer  # type: ignore[assignment]
    rig.add_run()
    try:
        rig.switch.start()
        rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "k")
        outcome = rig.switch.wait_done(DONE_S)
    finally:
        rig.switch.shutdown()
    assert outcome is not None and outcome.ok, outcome and outcome.failures
    assert killer.calls == 2
    assert outcome.containers is not None
    assert outcome.containers.killed == ("a", "b") and outcome.containers.already_gone == ("c",)
    (summary, data) = _completed(rig)["kill thread"]
    assert f"2 container(s) killed; 1 {ALREADY_GONE}" in summary
    assert data.containers_killed == ("a", "b") and data.containers_remaining == ()


def test_the_stop_keeps_every_sweeps_kills(tmp_path: Path) -> None:
    rig = KillRig(tmp_path)
    deps = Dependencies(
        state_store=rig.store, event_sink=rig.sink, label_killer=_TwoSweeps(),
        ledger_reader=rig.ledger,
    )  # fmt: skip
    report = execute_stop(
        "stop", Actor.OPERATOR, ContainerScope.INSTANCE, stop_file=rig.stop_file, deps=deps
    )
    assert report.containers.killed == ("a", "b") and report.containers.remaining == ()
    (summary, _) = _completed(rig)["stop command"]
    assert f"2 container(s) killed; 1 {ALREADY_GONE}" in summary


def test_merge_never_counts_one_container_as_both() -> None:
    first = LabelKillReport(
        scope=ContainerScope.RUN, killed=("x",), remaining=("y",), duration_seconds=0.1
    )
    second = LabelKillReport(
        scope=ContainerScope.RUN, already_gone=("x", "y"), duration_seconds=0.2
    )
    merged = merge_sweeps(first, second)
    assert merged.killed == ("x",) and merged.already_gone == ("y",) and merged.remaining == ()
    assert merged.duration_seconds == pytest.approx(0.3)
    assert merge_sweeps(None, second) is second


def test_the_counts_phrase() -> None:
    plain = LabelKillReport(scope=ContainerScope.RUN, killed=("a",), duration_seconds=0)
    assert container_counts(plain) == "1 container(s) killed"  # the KS-I6 phrase, unchanged
    assert container_counts(None) == "0 container(s) killed"
    both = LabelKillReport(
        scope=ContainerScope.RUN, killed=("a",), already_gone=("b", "c"), duration_seconds=0
    )
    assert container_counts(both) == f"1 container(s) killed; 2 {ALREADY_GONE}"
    assert container_counts(both, short=True) == "1 container(s) killed; 2 already gone"


def test_the_summary_keeps_every_failed_step_beside_the_already_gone_count() -> None:
    request = KillRequest(
        channel=KillChannel.STOP_FILE, actor=Actor.OPERATOR, reason="x", requested_at_ns=1,
        time_source="t", scope=KillScope.RUN, run_id=LONG_RUN, containers=ContainerScope.RUN,
    )  # fmt: skip
    steps = tuple(KillStepTiming(step=s, ok=False) for s in STEP_NAMES)  # type: ignore[arg-type]
    containers = LabelKillReport(
        scope=ContainerScope.RUN, killed=(), already_gone=("b",), duration_seconds=0
    )
    draft = kill_completed_draft(
        steps=steps, containers=containers, measured_how="m", origin="kill thread",
        request=request, instance_id=INSTANCE,
    )  # fmt: skip
    assert len(draft.summary) <= 300
    assert draft.summary.endswith("; failed steps: " + ", ".join(STEP_NAMES))
    assert "0 container(s) killed; 1 already gone" in draft.summary
    short = kill_completed_draft(
        steps=steps[:1], containers=containers, measured_how="m", origin="kill thread",
        request=request, instance_id=INSTANCE,
    )  # fmt: skip
    assert f"0 container(s) killed; 1 {ALREADY_GONE}; failed steps: gate_closed" in short.summary


def test_took_effect_says_what_this_stop_killed_and_what_was_already_gone() -> None:
    from datetime import UTC, datetime

    def stop_report(killed: tuple[str, ...], gone: tuple[str, ...]) -> StopReport:
        return StopReport(
            requested_at=datetime.now(UTC), flag_persisted=False, stop_file_written=True,
            containers=LabelKillReport(
                scope=ContainerScope.RUN, killed=killed, already_gone=gone, duration_seconds=0
            ),
        )  # fmt: skip

    assert _took_effect(stop_report((), ("b",))) == (
        f"the STOP file or per-run request was written; 0 container(s) killed; 1 {ALREADY_GONE}"
    )
    assert _took_effect(stop_report(("a",), ())).endswith("; 1 container(s) killed")
    assert _took_effect(stop_report((), ())) == "the STOP file or per-run request was written"
