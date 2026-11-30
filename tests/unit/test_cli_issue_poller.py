# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`cli.GithubPoller`, the loop of `serve --github` (P5-02a), with fakes for the intake and the
run manager: bounded backoff after a failed poll (never a tight loop), no poll while a kill is
engaged, a kill or a stop ending the wait, and the items the manager did not queue (their
intake slot freed, a typed `intake.refused` event, a duplicate left to the manager's ST-02).
No network and no GitHub call."""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest
from cli_testkit import placeholder

from sentinel import cli
from sentinel.domain.run import KillFlag
from sentinel.forge.github_api import GithubAuthError, GithubTransientError
from sentinel.intake.github_issues import PollResult, Refusal
from sentinel.orchestrator.manager import SubmitResult, SubmitStatus

REPO = "example-org/roombook-sandbox"


@dataclass
class Partial:
    """A pass that stopped at a failure: what it accepted before it, and the failure."""

    items: tuple[Any, ...]
    error: Exception


@dataclass
class Held:
    """A pass whose issues the intake holds after the rearm (L267)."""

    numbers: tuple[int, ...]


@dataclass
class FakeIntake:
    """`poll_once()` answers from a script: an exception to raise, a `Partial`, a `Held`, or
    items. It records the rearm cutoff each poll was given."""

    script: list[Any] = field(default_factory=list)
    done: list[str] = field(default_factory=list)
    released: list[str] = field(default_factory=list)  # handed back: `submitted=False`
    cutoffs: list[Any] = field(default_factory=list)
    fail_hand_backs: int = 0  # the next N hand-backs raise
    polls: int = 0
    on_poll: Any = None

    def poll_once(self, *, rearmed_at_ns: int | None = None) -> PollResult:
        self.polls += 1
        self.cutoffs.append(rearmed_at_ns)
        if self.on_poll is not None:
            self.on_poll()
        step = self.script.pop(0) if self.script else ()
        if isinstance(step, BaseException):
            raise step
        if isinstance(step, Partial):
            return PollResult(step.items, (), 0, step.error)
        if isinstance(step, Held):
            return PollResult((), tuple(Refusal(
                rule_id="INTAKE:held_after_rearm", reason="labelled_before_rearm",
                repository=REPO, issue_number=n, updated_at=None, sender="alice-example")
                for n in step.numbers))
        return PollResult(tuple(step), ())

    def mark_done(self, work_item_id: str, *, submitted: bool = True) -> None:
        if not submitted and self.fail_hand_backs > 0:
            self.fail_hand_backs -= 1
            raise OSError("database is locked")
        (self.done if submitted else self.released).append(work_item_id)


@dataclass
class FakeManager:
    answers: list[Any] = field(default_factory=list)
    engaged: bool = False
    submitted: list[Any] = field(default_factory=list)
    rearmed: Any = None  # what `rearmed_at_ns()` answers; an exception is raised

    def kill_engaged(self) -> bool:
        if isinstance(self.engaged, BaseException):
            raise self.engaged
        return self.engaged

    def rearmed_at_ns(self) -> int | None:
        if isinstance(self.rearmed, BaseException):
            raise self.rearmed
        return self.rearmed

    def submit(self, item: Any, profile: str, trigger: Any) -> SubmitResult:
        self.submitted.append((item.id, profile, trigger.channel))
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


def item(number: int) -> Any:
    return SimpleNamespace(id=f"item-{number}", claimed_sender="alice-example",
                           github=SimpleNamespace(issue_number=number))


class Waits:
    """The injected wait: records each delay; ends the loop after `stop_after` waits."""

    def __init__(self, stop_after: int) -> None:
        self.delays: list[float] = []
        self.stop_after = stop_after

    def __call__(self, seconds: float) -> bool:
        self.delays.append(seconds)
        return len(self.delays) >= self.stop_after


def poller(intake: Any, manager: Any, *, poll_s: float = 60.0, flag: KillFlag | None = None,
           wait: Any = None, refusals: list[Refusal] | None = None,
           lines: list[str] | None = None) -> cli.GithubPoller:
    return cli.GithubPoller(
        manager, intake, profile="judge", poll_s=poll_s, kill_flag=flag or KillFlag(),
        repository=REPO, refusal_sink=(refusals.append if refusals is not None else None),
        say=(lines.append if lines is not None else lambda _t: None),
        err=(lines.append if lines is not None else lambda _t: None), wait=wait)


def run_loop(p: cli.GithubPoller, timeout: float = 10.0) -> None:
    p.start()
    deadline = time.monotonic() + timeout
    while p.is_alive() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not p.is_alive(), "the poller did not end"


# --- a failed poll: bounded backoff, never a tight loop ----------------------------------------


def test_failed_polls_back_off_doubling_up_to_the_cap_then_reset_on_success() -> None:
    intake = FakeIntake([GithubTransientError("x", status=503)] * 7 + [()])
    waits = Waits(stop_after=9)
    p = poller(intake, FakeManager(), wait=waits)
    run_loop(p)
    assert waits.delays == [60, 120, 240, 480, 900, 900, 900, 60, 60]
    assert intake.polls == len(waits.delays) == p.polls  # one wait after every poll
    assert p.failures == 7 and p.ended_by == "stop"


@pytest.mark.parametrize("poll_s", [30.0, 60.0, 3600.0])
def test_no_delay_is_ever_below_poll_s_or_above_the_cap(poll_s: float) -> None:
    intake = FakeIntake([GithubAuthError("bad token", status=401)] * 40)
    waits = Waits(stop_after=40)
    run_loop(poller(intake, FakeManager(), poll_s=poll_s, wait=waits))
    cap = max(poll_s, cli.GITHUB_MAX_BACKOFF_S)
    assert all(poll_s <= d <= cap for d in waits.delays)
    assert waits.delays == sorted(waits.delays) and waits.delays[-1] == cap


def test_a_retry_after_is_never_cut_short() -> None:
    """Review LOW-1: the 900 s cap bounds only the poller's own doubling; a stated retry-after
    is always waited out in full."""
    p = poller(FakeIntake(), FakeManager())
    assert p.backoff(1, GithubTransientError("x", retry_after=600.0)) == 600
    assert p.backoff(1, GithubTransientError("x", retry_after=7200.0)) == 7200  # not cut
    assert p.backoff(1, GithubTransientError("x", retry_after=5.0)) == 60  # never below poll_s
    assert p.backoff(1, GithubTransientError("x", retry_after=math.nan)) == 60
    assert p.backoff(2, SimpleNamespace(retry_after=True)) == 120  # a bool is not a number
    assert p.backoff(10, GithubTransientError("x", retry_after=60.0)) == 900
    assert p.backoff(10**6) == 900  # no overflow


def test_a_retry_after_above_an_hour_stops_the_poller_and_says_so() -> None:
    intake = FakeIntake([GithubTransientError("rate limited", status=403, retry_after=7200.0)])
    waits = Waits(stop_after=5)
    lines: list[str] = []
    p = poller(intake, FakeManager(), wait=waits, lines=lines)
    run_loop(p)
    assert p.ended_by == "rate_limited" and intake.polls == 1 and waits.delays == []
    assert any("GitHub asks to wait 7200 s, more than 3600 s: the issue poller stopped" in ln
               for ln in lines)


# --- L267: the rearm cutoff ----------------------------------------------------------------------


def test_each_poll_passes_the_last_rearm_to_the_intake() -> None:
    intake = FakeIntake()
    poller(intake, FakeManager(rearmed=1_764_325_800_000_999_999)).poll_and_submit()
    assert intake.cutoffs == [1_764_325_800_000_999_999]
    poller(intake, FakeManager()).poll_and_submit()  # never rearmed
    assert intake.cutoffs[-1] is None


def test_an_unreadable_rearm_record_sends_no_request() -> None:
    intake = FakeIntake()
    p = poller(intake, FakeManager(rearmed=OSError("unreadable")))
    with pytest.raises(OSError):
        p.poll_and_submit()
    assert intake.polls == 0  # fail closed: no GET without knowing the cutoff


def test_a_held_issue_is_announced_once() -> None:
    lines: list[str] = []
    p = poller(FakeIntake([Held((7,)), Held((7, 9))]), FakeManager(), lines=lines)
    p.poll_and_submit()
    p.poll_and_submit()
    announced = [ln for ln in lines if "labelled before the last rearm" in ln]
    assert [ln.split()[2] for ln in announced] == ["7", "9"]  # one line per issue


# --- the review's cheap LOWs ---------------------------------------------------------------------


def test_a_stop_during_the_poll_hands_items_back_instead_of_submitting() -> None:
    """Review LOW-2: nothing is admitted once `serve` is stopping (the dispatcher may be gone)."""
    manager = FakeManager()
    intake = FakeIntake([(item(7), item(9))])
    p = poller(intake, manager)
    intake.on_poll = p._stop.set  # the stop lands while the poll is on its way
    assert p.poll_and_submit() == 0
    assert manager.submitted == [] and intake.released == ["item-7", "item-9"]


def test_a_failed_hand_back_is_reported_and_retried_before_the_next_poll() -> None:
    """Review LOW-3: never silent, and the issue is still evaluated afresh in the end."""
    manager = FakeManager(answers=[SubmitResult(SubmitStatus.REFUSED_FULL, refused_by="total")])
    intake = FakeIntake([(item(7),), ()], fail_hand_backs=1)
    refusals: list[Refusal] = []
    lines: list[str] = []
    p = poller(intake, manager, refusals=refusals, lines=lines)
    p.poll_and_submit()
    assert intake.released == [] and any("could not be handed back (OSError)" in ln
                                          for ln in lines)
    assert ("INTAKE:handback_failed", "oserror") in {(r.rule_id, r.reason) for r in refusals}
    p.poll_and_submit()  # retried first
    assert intake.released == ["item-7"]


def test_a_repeated_refusal_is_logged_once_per_snapshot_and_reason() -> None:
    """Review LOW-4: a refusal that repeats every poll is one event, not one per poll."""
    same = item(7)
    manager = FakeManager(answers=[SubmitResult(SubmitStatus.REFUSED_FULL, refused_by="total")
                                   for _ in range(3)])
    refusals: list[Refusal] = []
    p = poller(FakeIntake([(same,), (same,), (same,)]), manager, refusals=refusals)
    for _ in range(3):
        p.poll_and_submit()
    assert len(manager.submitted) == 3  # still tried each poll
    assert [(r.rule_id, r.reason) for r in refusals] == [("INTAKE:not_admitted",
                                                          "refused_full_total")]


def test_a_failing_streak_is_one_event_and_the_error_text_is_never_shown() -> None:
    marker = placeholder()  # stands in for anything secret an exception might carry
    errors = [GithubTransientError(f"boom {marker}", status=502)] * 3
    intake = FakeIntake([*errors, (), GithubTransientError(marker)])
    refusals: list[Refusal] = []
    lines: list[str] = []
    run_loop(poller(intake, FakeManager(), wait=Waits(stop_after=5), refusals=refusals,
                    lines=lines))
    assert [(r.rule_id, r.reason) for r in refusals] == [
        ("INTAKE:poll_failed", "github_transient_error")] * 2  # one per streak
    assert all(r.repository == REPO and r.issue_number is None for r in refusals)
    failed = [ln for ln in lines if "poll failed" in ln]
    assert failed[0] == "github: poll failed (GithubTransientError, status 502); next poll in 60 s"
    assert len(failed) == 4 and not any(marker in ln for ln in lines)


# --- the kill ------------------------------------------------------------------------------------


def test_nothing_is_polled_while_the_in_memory_flag_is_engaged() -> None:
    flag = KillFlag()
    flag.engage()
    intake = FakeIntake()
    p = poller(intake, FakeManager(), flag=flag, wait=Waits(stop_after=1))
    assert p.poll_and_submit() == 0
    run_loop(p)
    assert intake.polls == 0 and p.polls == 0 and p.ended_by == "kill"


@pytest.mark.parametrize("engaged", [True, RuntimeError("unreadable")])
def test_nothing_is_polled_while_the_managers_gate_is_closed(engaged: Any) -> None:
    """The STOP file or the persisted kill record, before the kill thread mirrors them into the
    in-memory flag; an unreadable gate counts as engaged (fail closed)."""
    intake = FakeIntake()
    p = poller(intake, FakeManager(engaged=engaged), wait=Waits(stop_after=1))
    run_loop(p)
    assert intake.polls == 0 and p.ended_by == "kill"


def test_a_kill_wakes_the_wait_at_once_and_no_poll_follows() -> None:
    flag = KillFlag()
    intake = FakeIntake()
    p = poller(intake, FakeManager(), poll_s=30.0, flag=flag)  # the real wait
    p.start()
    deadline = time.monotonic() + 5
    while intake.polls < 1 and time.monotonic() < deadline:
        time.sleep(0.01)
    time.sleep(0.05)
    engaged = time.monotonic()
    flag.engage()  # no stop request: the flag alone must end the thread
    while p.is_alive() and time.monotonic() - engaged < 5:
        time.sleep(0.005)
    assert not p.is_alive() and time.monotonic() - engaged < 2.0  # not poll_s (30 s)
    assert intake.polls == 1 and p.ended_by == "kill"


def test_a_stop_request_ends_the_wait_within_a_slice() -> None:
    intake = FakeIntake()
    p = poller(intake, FakeManager(), poll_s=30.0)
    p.start()
    deadline = time.monotonic() + 5
    while intake.polls < 1 and time.monotonic() < deadline:
        time.sleep(0.01)
    asked = time.monotonic()
    p.stop(timeout=5)
    assert not p.is_alive() and time.monotonic() - asked < 2.0  # within slices, not poll_s
    assert intake.polls == 1 and p.ended_by == "stop"


def test_a_kill_that_lands_during_the_poll_admits_nothing() -> None:
    flag = KillFlag()
    manager = FakeManager()

    def refuse_under_kill(item: Any, profile: str, trigger: Any) -> SubmitResult:
        manager.submitted.append(item.id)
        if flag.is_engaged():
            return SubmitResult(SubmitStatus.REFUSED_KILL)
        return SubmitResult(SubmitStatus.QUEUED, item_id=item.id, run_id="r")

    manager.submit = refuse_under_kill  # type: ignore[method-assign]
    intake = FakeIntake([(item(7), item(9))], on_poll=flag.engage)
    refusals: list[Refusal] = []
    p = poller(intake, manager, flag=flag, refusals=refusals, wait=Waits(stop_after=5))
    run_loop(p)
    assert p.queued == 0 and p.ended_by == "kill" and intake.polls == 1
    # Nothing was recorded for them: handed back, evaluated again after the rearm, not lost.
    assert intake.released == ["item-7", "item-9"] and intake.done == []
    assert [(r.rule_id, r.reason, r.issue_number) for r in refusals] == [
        ("INTAKE:not_admitted", "refused_kill", 7), ("INTAKE:not_admitted", "refused_kill", 9)]


def test_a_pass_that_stopped_at_a_failure_still_submits_what_it_accepted() -> None:
    manager = FakeManager(answers=[SubmitResult(SubmitStatus.QUEUED, item_id="item-7",
                                                run_id="run-7")])
    intake = FakeIntake([Partial((item(7),), GithubTransientError("x", status=503)), ()])
    waits = Waits(stop_after=2)
    p = poller(intake, manager, wait=waits)
    run_loop(p)
    assert [s[0] for s in manager.submitted] == ["item-7"]  # submitted, then the backoff
    assert p.queued == 1 and p.failures == 1 and waits.delays == [60, 60]
    assert intake.released == [] and intake.done == []  # queued: its run frees the slot later


def test_a_run_the_kill_cancelled_after_creation_keeps_its_acceptance() -> None:
    """`submit` created the run, then the kill cancelled it (REFUSED_KILL with a run ID): the
    manager recorded it, so it is not handed back; a re-submit would be a duplicate (L-G2)."""
    manager = FakeManager(answers=[SubmitResult(SubmitStatus.REFUSED_KILL, item_id="item-7",
                                                run_id="run-7")])
    intake = FakeIntake([(item(7),)])
    p = poller(intake, manager)
    assert p.poll_and_submit() == 0
    assert intake.done == ["item-7"] and intake.released == []


@pytest.mark.parametrize(("known", "handed_back"), [("QUEUED", False), (None, True)])
def test_a_submit_that_raised_is_handed_back_only_if_the_manager_never_saw_it(
    known: str | None, handed_back: bool
) -> None:
    manager = FakeManager(answers=[RuntimeError("database is locked")])
    manager.state_of = lambda item_id: known  # type: ignore[attr-defined]
    intake = FakeIntake([(item(7),)])
    poller(intake, manager).poll_and_submit()
    assert (intake.released, intake.done) == ((["item-7"], []) if handed_back
                                              else ([], ["item-7"]))


# --- what the manager does not queue --------------------------------------------------------------


def test_items_the_manager_recorded_nothing_for_are_handed_back() -> None:
    answers = [
        SubmitResult(SubmitStatus.QUEUED, item_id="item-1", run_id="run-1"),
        SubmitResult(SubmitStatus.DUPLICATE, item_id="item-2", run_id="run-2", dup_of="item-0"),
        SubmitResult(SubmitStatus.REFUSED_FULL, refused_by="sender"),
        SubmitResult(SubmitStatus.ERROR, item_id="item-4"),
        RuntimeError("create_run blew up"),
    ]
    manager = FakeManager(answers=answers)
    intake = FakeIntake([tuple(item(n) for n in range(1, 6))])
    refusals: list[Refusal] = []
    lines: list[str] = []
    p = poller(intake, manager, refusals=refusals, lines=lines)
    assert p.poll_and_submit() == 1
    assert manager.submitted == [(f"item-{n}", "judge", "github_issue") for n in range(1, 6)]
    assert intake.done == ["item-2"]  # the duplicate: NO_ACTION, recorded (ST-02)
    assert intake.released == ["item-3", "item-4", "item-5"]  # nothing recorded: handed back
    assert [(r.reason, r.issue_number, r.sender) for r in refusals] == [
        ("refused_full_sender", 3, "alice-example"), ("error", 4, "alice-example"),
        ("error", 5, "alice-example")]
    assert {r.rule_id for r in refusals} == {"INTAKE:not_admitted"}
    assert "github: issue 1 queued as run run-1" in lines
    assert "github: issue 2: duplicate (NO_ACTION, ST-02)" in lines
    assert lines[-1] == "github: poll: 1 queued, 4 not admitted, 0 refused, 0 already seen"


def test_the_trigger_is_the_daemons_and_the_thread_is_a_named_daemon() -> None:
    p = poller(FakeIntake(), FakeManager())
    assert (p.trigger.actor.value, p.trigger.channel) == ("system", "github_issue")
    assert p._thread.daemon and p._thread.name == "sentinel-github-poll"
    assert isinstance(p._stop, threading.Event)


def test_a_closed_output_never_stops_a_submission() -> None:
    def broken(_text: object) -> None:
        raise BrokenPipeError("stdout is gone")

    answers = [SubmitResult(SubmitStatus.QUEUED, item_id=f"item-{n}", run_id=f"run-{n}")
               for n in (1, 2)]
    manager = FakeManager(answers=answers)
    p = cli.GithubPoller(manager, FakeIntake([(item(1), item(2))]), profile="judge",
                         poll_s=60.0, kill_flag=KillFlag(), say=broken, err=broken)
    assert p.poll_and_submit() == 2 and [s[0] for s in manager.submitted] == ["item-1", "item-2"]


# --- F-27: a failing streak names its cause and its end ------------------------------------------


def test_the_end_of_a_failing_streak_is_said_even_when_the_good_poll_has_nothing_to_report(
) -> None:
    """F-27 (2026-11-30): three polls failed while the host's network was down; the next poll
    succeeded with no open labelled issue, so it printed nothing, and the log read as if the
    poller never recovered. The first good poll after a streak now says so, once."""
    errors = [GithubTransientError("connection failed", not_sent=True)] * 3
    intake = FakeIntake([*errors, (), ()])  # the good polls find nothing at all
    waits = Waits(stop_after=5)
    lines: list[str] = []
    run_loop(poller(intake, FakeManager(), poll_s=30.0, wait=waits, lines=lines))
    assert waits.delays == [30, 60, 120, 30, 30]
    assert lines == [
        "github: poll failed (GithubTransientError); next poll in 30 s; cause: connection failed",
        "github: poll failed (GithubTransientError); next poll in 60 s; cause: connection failed",
        "github: poll failed (GithubTransientError); next poll in 120 s; cause: connection failed",
        "github: poll succeeded again after 3 failed poll(s)",
    ]


def test_a_good_poll_without_a_failure_before_it_says_nothing() -> None:
    lines: list[str] = []
    run_loop(poller(FakeIntake([(), (), ()]), FakeManager(), wait=Waits(stop_after=3),
                    lines=lines))
    assert lines == []


def test_the_cause_is_shown_only_when_it_is_one_of_the_fixed_messages() -> None:
    marker = placeholder()  # stands in for anything secret an exception might carry
    for text in sorted(cli._POLL_ERROR_TEXTS):
        assert cli._error_cause(GithubTransientError(text)) == f"; cause: {text}"
    for text in (marker, f"timeout {marker}", "timeout ", "Timeout", "", "server error\n"):
        assert cli._error_cause(GithubTransientError(text)) == ""
        assert cli._error_cause(OSError(text)) == ""

    class Unprintable(Exception):
        def __str__(self) -> str:
            raise RuntimeError(marker)

    assert cli._error_cause(Unprintable()) == ""
    lines: list[str] = []
    intake = FakeIntake([GithubTransientError("server error", status=502),
                         GithubTransientError("rate limited", status=403, retry_after=7200.0)])
    run_loop(poller(intake, FakeManager(), wait=Waits(stop_after=5), lines=lines))
    assert lines[0] == ("github: poll failed (GithubTransientError, status 502); next poll in "
                        "60 s; cause: server error")
    assert lines[1].startswith("github: poll failed (GithubTransientError, status 403); GitHub "
                               "asks to wait 7200 s")
    assert lines[1].endswith("again after that time; cause: rate limited")


def test_every_message_the_github_client_raises_is_in_the_fixed_list() -> None:
    """The list in `cli` and the messages in `forge.github_api` cannot drift apart unseen: a
    new message there is shown only after it was added here, by hand."""
    import ast
    from pathlib import Path

    from sentinel.forge import github_api

    raised: set[str] = set()
    for node in ast.walk(ast.parse(Path(github_api.__file__).read_text(encoding="utf-8"))):
        if (isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call)
                and isinstance(node.exc.func, ast.Name)
                and node.exc.func.id in ("GithubTransientError", "GithubPermanentError",
                                         "GithubAuthError")):
            first = node.exc.args[0]
            assert isinstance(first, ast.Constant) and isinstance(first.value, str)
            raised.add(first.value)
    assert raised == cli._POLL_ERROR_TEXTS
    assert all(len(text) <= 60 and text.isprintable() for text in raised)
