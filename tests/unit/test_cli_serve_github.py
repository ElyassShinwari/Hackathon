# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""`serve --github` (P5-02a; Person 2's Q3; the G3 item "the GitHub poll loop (H3)"): the same
startup as `serve --inbox` (kill switch armed first, the runner start, one dispatcher, the event
page), with a poller over the REAL `wiring.make_github_issue_intake()`: the real POL-26 policy
from `[github.intake]`, the real GET-only reader and the real `GithubApi`, over an
`httpx.MockTransport`. No network and no GitHub call: every answer below is hand-written, with
fictional names. `create_run`, `start_run` and `arm` are fakes; the run manager is the real
`RunManager` over the project's data directory."""

from __future__ import annotations

import copy
import re
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest
from cli_testkit import (
    FakeSink,
    FakeState,
    engaged_kill,
    fake,
    placeholder,
    project,  # noqa: F401  (fixture)
    write_env,
)
from test_cli_ingest import Recorder, StandInWriter
from typer.testing import CliRunner

from sentinel import cli, wiring
from sentinel.domain.events import EventScope, EventType
from sentinel.domain.run import KillChannel, KillFlag, Outcome
from sentinel.forge.github_api import GithubApi

runner = CliRunner()
OWNER_REPO = "example-org/roombook-sandbox"
REPO_ID = "roombook-s01"
#: Hand-written in GitHub's documented REST shape; NOT recorded from GitHub.
ISSUE: dict[str, Any] = {
    "number": 7,
    "title": "Double booking when two guests reserve the same room",
    "body": "Booking the same room for overlapping nights succeeds twice.",
    "state": "open",
    "user": {"login": "alice-example"},
    "author_association": "MEMBER",
    "created_at": "2026-11-28T09:00:00Z",
    "updated_at": "2026-11-28T10:00:00Z",
    "labels": [{"name": "sentinel"}],
}
LABELED: dict[str, Any] = {
    "id": 1001,
    "event": "labeled",
    "actor": {"login": "maya-maintainer"},
    "label": {"name": "sentinel"},
    "created_at": "2026-11-28T10:00:00Z",
}


# --- fakes ---------------------------------------------------------------------------------------


@dataclass
class Seen:
    method: str
    path: str
    authorised: bool
    engaged: bool  # the kill flag's state when the request reached the transport


@dataclass
class FakeGithub:
    """The `httpx.MockTransport` handler: serves the issue list and each issue's events."""

    issues: list[dict[str, Any]] = field(default_factory=lambda: [copy.deepcopy(ISSUE)])
    events: dict[int, list[dict[str, Any]]] = field(
        default_factory=lambda: {7: [copy.deepcopy(LABELED)]})
    flag: KillFlag | None = None
    list_status: int = 200
    on_list: Any = None  # called while the issue list is being answered
    on_events: Any = None  # called while an issue's events are being answered
    #: Issue number -> how many pages its events take; the last page carries them (Link next).
    event_pages: dict[int, int] = field(default_factory=dict)
    #: (path, page) answered 503 once, then normally.
    fail_once: set[tuple[str, int]] = field(default_factory=set)
    seen: list[Seen] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        page = int(request.url.params.get("page", "1"))
        self.seen.append(Seen(request.method, path, "authorization" in request.headers,
                              bool(self.flag is not None and self.flag.is_engaged())))
        if (path, page) in self.fail_once:
            self.fail_once.discard((path, page))
            return httpx.Response(503, json={"message": "unavailable"})
        if path == f"/repos/{OWNER_REPO}/issues":
            if self.on_list is not None:
                self.on_list()
            if self.list_status != 200:
                return httpx.Response(self.list_status, json={"message": "unavailable"})
            return httpx.Response(200, json=self.issues)
        match = re.fullmatch(rf"/repos/{OWNER_REPO}/issues/(\d+)/events", path)
        if match:
            if self.on_events is not None:
                self.on_events()
            number = int(match.group(1))
            pages = self.event_pages.get(number, 1)
            if page < pages:
                link = f'<https://api.github.com{path}?per_page=100&page={page + 1}>; rel="next"'
                return httpx.Response(200, json=[], headers={"link": link})
            return httpx.Response(200, json=self.events.get(number, []))
        return httpx.Response(404, json={"message": "Not Found"})


class Switch:
    """The armed kill switch as `serve` sees it: a real `KillFlag`, no kill path of its own."""

    crash = None

    def __init__(self) -> None:
        self.flag = KillFlag()

    def wait_done(self, timeout: float | None = None) -> None:
        time.sleep(min(timeout or 0.0, 0.05))
        return None


class Probe(cli.GithubPoller):
    """The real poller, with an event per finished poll so a test can wait for it."""

    instances: list[Probe] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.polled = threading.Event()
        Probe.instances.append(self)

    def poll_and_submit(self) -> int:
        try:
            return super().poll_and_submit()
        finally:
            self.polled.set()


@dataclass
class Rig:
    root: Any
    gh: FakeGithub
    rec: Recorder
    switch: Switch
    sink: FakeSink
    writer: StandInWriter
    token: str
    order: list[str]
    managers: list[Any]
    state: FakeState


def _configure(root, *, kind: str = "github", maintainers: str = '["maya-maintainer"]',
               authors: str = '["alice-example"]', poll_s: str | None = None,
               token: str | None = None) -> None:
    config = (root / "sentinel.toml").read_text(encoding="utf-8")
    config = config.replace('kind = "local"', f'kind = "{kind}"', 1)
    config = config.replace(
        "[github]\n", f'[github]\nrepo_id = "{REPO_ID}"\nowner_repo = "{OWNER_REPO}"\n', 1)
    config = config.replace("maintainers = []", f"maintainers = {maintainers}", 1)
    config = config.replace("authors = []", f"authors = {authors}", 1)
    if poll_s is not None:
        config = config.replace("poll_s = 60 ", f"poll_s = {poll_s} ", 1)
    (root / "sentinel.toml").write_text(config, encoding="utf-8")
    if token is not None:
        write_env(root, f"GITHUB_TOKEN={token}\n")


def _manager_factory(writer: StandInWriter, switch: Switch, managers: list[Any]):
    """The real RunManager, as `wiring.make_run_manager` builds it in the parts that matter
    here: the `on_finished` hooks (the intake's `mark_done`) run when `start_run` returns, and
    the process flag is the switch's flag."""
    from sentinel.orchestrator.manager import Deps, ManagerConfig, RunManager

    def make(settings, *, create_run, start_run, state_store, on_finished=(), **_kwargs):
        finished = tuple(on_finished)

        def start(handle):
            try:
                return start_run(handle)
            finally:
                for hook in finished:
                    hook(handle.work_item_id)

        deps = Deps(create_run=create_run, start_run=start, state_store=state_store,
                    stop_file=settings.stop_file, writer=writer,
                    process_flag=switch.flag.is_engaged)
        manager = RunManager(settings.data_dir, deps, ManagerConfig(day_cap_usd=Decimal("40")))
        managers.append(manager)
        return manager

    return make


def _rig(project, monkeypatch, *, state: FakeState | None = None, **config: Any) -> Rig:
    token = placeholder()
    _configure(project, token=token, **config)
    rec, switch, sink, writer = Recorder(), Switch(), FakeSink(), StandInWriter()
    gh = FakeGithub(flag=switch.flag)
    order: list[str] = []
    managers: list[Any] = []

    def handler(request):
        order.append("GET")
        return gh(request)

    def api(settings):  # the real GithubApi; only the transport is a fake
        return GithubApi(owner_repo=settings.github.owner_repo, token=settings.github_token,
                         transport=httpx.MockTransport(handler), timeout_s=5)

    monkeypatch.setattr(wiring, "_github_api", api)
    # `GithubApi` refuses to send once the ARMED switch's flag is set (KS-I1): the fake switch
    # stands in for the armed one there too.
    from sentinel.killswitch import thread as kill_thread

    monkeypatch.setattr(kill_thread, "_ARMED", switch)
    monkeypatch.setattr(cli, "GithubPoller", Probe)
    Probe.instances = []
    store = state if state is not None else FakeState()
    fake(monkeypatch, "create_run", rec.create_run)
    fake(monkeypatch, "start_run", rec.start_run)
    fake(monkeypatch, "arm", lambda: order.append("arm"))
    fake(monkeypatch, "open_state_store", lambda settings: store)
    fake(monkeypatch, "make_event_sink", lambda settings: sink)
    fake(monkeypatch, "make_run_manager", _manager_factory(writer, switch, managers))
    fake(monkeypatch, "kill_switch", lambda: switch)
    fake(monkeypatch, "start_kill_handoff", lambda manager, sw: order.append("handoff"))
    return Rig(project, gh, rec, switch, sink, writer, token, order, managers, store)


def _restart(r: Rig, monkeypatch) -> None:
    """A new `serve` process: a fresh kill switch whose flag is clear (KS-I5: a process never
    clears its own flag; after `rearm` the operator starts a new one)."""
    from sentinel.killswitch import thread as kill_thread

    switch = Switch()
    r.switch = switch
    r.gh.flag = switch.flag
    monkeypatch.setattr(kill_thread, "_ARMED", switch)
    fake(monkeypatch, "kill_switch", lambda: switch)
    fake(monkeypatch, "make_run_manager", _manager_factory(r.writer, switch, r.managers))


#: A kill engaged before the label, and its rearm after it (hand-written times).
KILLED_AT = datetime(2026, 11, 28, 9, 30, tzinfo=UTC)
REARMED_AT = datetime(2026, 11, 28, 10, 30, tzinfo=UTC)


#: A maintainer re-applies the label after the rearm (remove, then add): a new trigger (L267).
RELABELLED_AT = "2026-11-28T10:41:00Z"


def _relabel(r: Rig, number: int = 7) -> None:
    r.gh.issues = [{**copy.deepcopy(ISSUE), "number": number, "updated_at": RELABELLED_AT}]
    r.gh.events = {number: [
        copy.deepcopy(LABELED),
        {**copy.deepcopy(LABELED), "id": 1002, "event": "unlabeled",
         "created_at": "2026-11-28T10:40:00Z"},
        {**copy.deepcopy(LABELED), "id": 1003, "created_at": RELABELLED_AT},
    ]}


def _held(r: Rig) -> list[tuple[str, str, int]]:
    return [(d.data["rule_id"], d.data["reason"], d.data["issue_number"])
            for d in r.sink.drafts if d.type is EventType.INTAKE_REFUSED
            and d.data["rule_id"] == "INTAKE:held_after_rearm"]


def _engage(state: FakeState) -> None:
    state.kill = engaged_kill().model_copy(update={"engaged_at": KILLED_AT})


def _rearm(state: FakeState) -> None:
    assert state.kill is not None
    state.kill = state.kill.model_copy(
        update={"engaged": False, "rearmed_at": REARMED_AT, "rearmed_by": KillChannel.CLI})


def _server(until, *, deadline_s: float = 20.0):
    """The event page: returns once `until()` holds (or at the deadline)."""

    class _Server:
        should_exit = force_exit = False

        def run(self) -> None:
            deadline = time.monotonic() + deadline_s
            while time.monotonic() < deadline and not until():
                time.sleep(0.02)

    return lambda settings: _Server()


def _polled() -> bool:
    return bool(Probe.instances) and Probe.instances[-1].polled.is_set()


def _serve(*extra: str):
    return runner.invoke(cli.app, ["serve", "--github", *extra])


def _intake_rows(root) -> list[tuple[int, int]]:
    db = sqlite3.connect(root / ".sentinel" / "intake" / "github_issues.sqlite3")
    try:
        return db.execute("SELECT number, done FROM accepted ORDER BY ts").fetchall()
    finally:
        db.close()


# --- an admitted issue becomes one run ------------------------------------------------------------


def test_an_admitted_labelled_issue_becomes_one_run_submission(project, monkeypatch):
    r = _rig(project, monkeypatch)
    fake(monkeypatch, "build_monitor_server", _server(lambda: "start_run" in r.rec.calls))
    result = _serve("--profile", "judge")
    assert result.exit_code == 0, result.output
    assert r.rec.calls == ["create_run", "start_run"]
    (item,) = r.rec.items
    assert item.channel.value == "github_issue" and item.repo_id == REPO_ID  # config binding
    assert item.github is not None and item.github.issue_number == 7
    assert item.claimed_sender == "alice-example" and r.rec.profiles == ["judge"]
    # Armed before the first request; read endpoints only, each with the token header.
    assert r.order[0] == "arm" and r.order.index("arm") < r.order.index("GET")
    assert [(s.method, s.path) for s in r.gh.seen] == [
        ("GET", f"/repos/{OWNER_REPO}/issues"), ("GET", f"/repos/{OWNER_REPO}/issues/7/events")]
    assert all(s.authorised and not s.engaged for s in r.gh.seen)
    # The trigger is the daemon's (system, github_issue); the intake's queue slot was freed.
    stored = r.managers[0].store.get(item.id)
    assert (stored.trigger_actor, stored.trigger_chan) == ("system", "github_issue")
    assert _intake_rows(project) == [(7, 1)]
    assert f"github: polling {OWNER_REPO} every 60 s for repository {REPO_ID}" in result.output
    assert "github: issue 7 queued as run" in result.output
    assert r.token not in result.output
    (probe,) = Probe.instances
    assert probe.polls == 1 and not probe.is_alive() and probe.ended_by == "stop"
    # The dispatcher stopped and released the runner lock.
    r.managers[0].acquire_runner_lock()
    r.managers[0].release_runner_lock()


# --- duplicates -----------------------------------------------------------------------------------


def test_a_duplicate_is_no_action_and_never_a_second_run(project, monkeypatch):
    r = _rig(project, monkeypatch)
    fake(monkeypatch, "build_monitor_server",
         _server(lambda: _polled() and "start_run" in r.rec.calls))
    assert _serve().exit_code == 0
    assert r.rec.calls == ["create_run", "start_run"]

    # The same snapshot again (a restart): the intake's seen table, nothing submitted.
    fake(monkeypatch, "build_monitor_server", _server(_polled))
    again = _serve()
    assert again.exit_code == 0, again.output
    assert r.rec.calls == ["create_run", "start_run"]
    assert "0 queued, 0 not admitted, 0 refused, 1 already seen" in again.output

    # The intake's state lost: the manager's idempotency key still holds (ST-02): one
    # NO_ACTION record and no `start_run`.
    (project / ".sentinel" / "intake" / "github_issues.sqlite3").unlink()
    third = _serve()
    assert third.exit_code == 0, third.output
    assert r.rec.calls == ["create_run", "start_run", "create_run"]
    assert r.writer.ended[-1][1] is Outcome.NO_ACTION
    assert "github: issue 7: duplicate (NO_ACTION, ST-02)" in third.output
    assert _intake_rows(project) == [(7, 1)]  # its queue slot was freed at once


# --- refusals ------------------------------------------------------------------------------------


def test_a_refused_issue_gives_intake_refused_and_no_run(project, monkeypatch):
    r = _rig(project, monkeypatch)
    stranger = {**copy.deepcopy(ISSUE), "number": 8, "user": {"login": "mallory-stranger"}}
    unlabelled = {**copy.deepcopy(ISSUE), "number": 9}
    r.gh.issues = [stranger, unlabelled]
    r.gh.events = {9: [{**copy.deepcopy(LABELED), "actor": {"login": "eve-example"}}]}
    fake(monkeypatch, "build_monitor_server", _server(_polled))
    result = _serve()
    assert result.exit_code == 0, result.output
    assert r.rec.calls == []
    refused = [d for d in r.sink.drafts if d.type is EventType.INTAKE_REFUSED]
    assert {(d.data["rule_id"], d.data["issue_number"]) for d in refused} == {
        ("POL-26:author", 8), ("POL-26:label", 9)}
    assert all(d.scope is EventScope.SYSTEM for d in refused)
    assert "0 queued, 0 not admitted, 2 refused, 0 already seen" in result.output


def test_a_queue_refusal_by_the_manager_is_an_intake_refused_event(project, monkeypatch):
    r = _rig(project, monkeypatch)
    from sentinel.orchestrator.manager import RunManager, SubmitResult, SubmitStatus

    monkeypatch.setattr(RunManager, "submit", lambda self, *a, **k: SubmitResult(
        SubmitStatus.REFUSED_FULL, refused_by="total"))
    fake(monkeypatch, "build_monitor_server", _server(_polled))
    result = _serve()
    assert result.exit_code == 0, result.output
    assert r.rec.calls == []
    (draft,) = [d for d in r.sink.drafts if d.type is EventType.INTAKE_REFUSED]
    assert (draft.data["rule_id"], draft.data["reason"]) == ("INTAKE:not_admitted",
                                                            "refused_full_total")
    assert draft.data["issue_number"] == 7 and draft.data["sender"] == "alice-example"
    # Handed back: no slot is leaked, and the issue is evaluated afresh at the next poll.
    assert _intake_rows(project) == []
    assert "it is evaluated again at the next poll" in result.output


# --- the kill -------------------------------------------------------------------------------------


def test_a_kill_during_a_poll_sends_no_further_get_and_ends_the_poller(project, monkeypatch):
    r = _rig(project, monkeypatch)
    r.gh.on_list = r.switch.flag.engage  # the gate closes while the issue list is answered
    fake(monkeypatch, "build_monitor_server", _server(
        lambda: bool(Probe.instances) and not Probe.instances[-1].is_alive()))
    started = time.monotonic()
    result = _serve()
    assert result.exit_code == 0, result.output
    (probe,) = Probe.instances
    assert probe.ended_by == "kill" and probe.polls == 1
    assert time.monotonic() - started < 10  # far below poll_s = 60: the kill woke the thread
    # Only the request that was already on its way; none after the gate closed.
    assert [(s.path, s.engaged) for s in r.gh.seen] == [(f"/repos/{OWNER_REPO}/issues", False)]
    assert r.rec.calls == []  # nothing admitted
    assert "poll failed" not in result.output  # the kill's own refusal is not a poll error
    assert "github: the kill switch is engaged; the issue poller stopped" in result.output


def test_an_issue_caught_by_the_kill_is_held_after_the_rearm_until_a_new_label(
    project, monkeypatch
):
    """The gate closes while the last answer is on its way. The intake still returns the item,
    but `submit` refuses it under the kill, so nothing is created (KS-I1). The item is handed
    back, not lost. After the rearm it does not start by itself: its label predates the rearm
    (L267). It is held with one event until a maintainer re-applies the label, and then it
    runs once."""
    r = _rig(project, monkeypatch)
    r.gh.on_events = lambda: (r.switch.flag.engage(), _engage(r.state))
    fake(monkeypatch, "build_monitor_server", _server(
        lambda: bool(Probe.instances) and not Probe.instances[-1].is_alive()))
    result = _serve()
    assert result.exit_code == 0, result.output
    assert r.rec.calls == []  # no `create_run`, no run
    (probe,) = Probe.instances
    assert probe.ended_by == "kill" and probe.queued == 0
    (draft,) = [d for d in r.sink.drafts if d.type is EventType.INTAKE_REFUSED]
    assert (draft.data["rule_id"], draft.data["reason"]) == ("INTAKE:not_admitted",
                                                            "refused_kill")
    assert _intake_rows(project) == []  # handed back, not marked seen
    assert [s.engaged for s in r.gh.seen] == [False, False]

    r.gh.on_events = None
    assert _serve().exit_code == int(cli.Exit.REFUSED)  # still killed: refused, no request
    assert len(r.gh.seen) == 2
    _rearm(r.state)
    _restart(r, monkeypatch)
    fake(monkeypatch, "build_monitor_server", _server(_polled))
    after = _serve()
    assert after.exit_code == 0, after.output
    assert r.rec.calls == []  # nothing starts by itself after the rearm (L267)
    assert _held(r) == [("INTAKE:held_after_rearm", "labelled_before_rearm", 7)]
    assert "issue 7 was labelled before the last rearm" in after.output

    _relabel(r)  # the maintainer re-applies the label after the rearm
    fake(monkeypatch, "build_monitor_server", _server(lambda: "start_run" in r.rec.calls))
    relabelled = _serve()
    assert relabelled.exit_code == 0, relabelled.output
    assert r.rec.calls == ["create_run", "start_run"]  # exactly one run
    assert r.rec.items[0].github.issue_number == 7 and _intake_rows(project) == [(7, 1)]


@pytest.mark.parametrize(("during_the_kill", "refused"), [
    ("labelled_by_a_maintainer", "INTAKE:held_after_rearm"),
    ("labelled_by_someone_else", "POL-26:label"),
    ("label_removed", None),
])
def test_a_label_during_the_kill_does_not_start_after_the_rearm_until_re_applied(
    project, monkeypatch, during_the_kill, refused
):
    """The lead's sequence (L267): a kill, a label while it is engaged, a rearm, a poll. That
    gives the refusal event and no run. Nothing is read during the kill. A re-label by the
    maintainer, then a poll, gives one run. POL-26 still decides first: a stranger's label is
    POL-26's refusal, and a removed label lists nothing."""
    state = FakeState()
    _engage(state)
    r = _rig(project, monkeypatch, state=state)
    if during_the_kill == "labelled_by_someone_else":
        r.gh.events = {7: [{**copy.deepcopy(LABELED), "actor": {"login": "eve-example"}}]}
    elif during_the_kill == "label_removed":
        r.gh.issues = []  # the listing filters on the label
    fake(monkeypatch, "build_monitor_server", _server(lambda: True))
    killed = _serve()
    assert killed.exit_code == int(cli.Exit.REFUSED) and r.gh.seen == [] and r.order == []
    _rearm(state)
    _restart(r, monkeypatch)
    fake(monkeypatch, "build_monitor_server", _server(_polled))
    first = _serve()
    assert first.exit_code == 0, first.output
    assert r.rec.calls == []  # no run
    rules = [d.data["rule_id"] for d in r.sink.drafts if d.type is EventType.INTAKE_REFUSED]
    assert rules == ([refused] if refused else [])
    again = _serve()  # recorded once per issue: a later poll adds no second event
    assert again.exit_code == 0 and r.rec.calls == []
    assert [d.data["rule_id"] for d in r.sink.drafts
            if d.type is EventType.INTAKE_REFUSED] == rules

    _relabel(r)  # the maintainer re-applies the label after the rearm
    fake(monkeypatch, "build_monitor_server", _server(lambda: "start_run" in r.rec.calls))
    relabelled = _serve()
    assert relabelled.exit_code == 0, relabelled.output
    assert r.rec.calls == ["create_run", "start_run"]  # one run, admitted under POL-26


def test_a_failed_second_page_loses_nothing_and_the_next_poll_recovers(project, monkeypatch):
    """The second page of issue 9's events answers 503 once. Issue 7, accepted before it, still
    runs; issue 9 is refused for that pass (nothing created) and the next poll, here after a
    restart, admits it. Each issue runs exactly once."""
    r = _rig(project, monkeypatch)
    r.gh.issues = [copy.deepcopy(ISSUE), {**copy.deepcopy(ISSUE), "number": 9}]
    r.gh.events = {7: [copy.deepcopy(LABELED)], 9: [copy.deepcopy(LABELED)]}
    r.gh.event_pages = {9: 2}
    r.gh.fail_once = {(f"/repos/{OWNER_REPO}/issues/9/events", 2)}
    fake(monkeypatch, "build_monitor_server",
         _server(lambda: _polled() and "start_run" in r.rec.calls))
    first = _serve()
    assert first.exit_code == 0, first.output
    assert [i.github.issue_number for i in r.rec.items] == [7]
    assert "github: poll failed (GithubTransientError, status 503); next poll in 60 s" in (
        first.output)
    refused = [d.data for d in r.sink.drafts if d.type is EventType.INTAKE_REFUSED]
    assert ("POL-26:events_incomplete", "events_read_failed", 9) in {
        (d["rule_id"], d["reason"], d["issue_number"]) for d in refused}

    fake(monkeypatch, "build_monitor_server",
         _server(lambda: _polled() and r.rec.calls.count("start_run") == 2))
    second = _serve()
    assert second.exit_code == 0, second.output
    assert [i.github.issue_number for i in r.rec.items] == [7, 9]
    assert r.rec.calls == ["create_run", "start_run", "create_run", "start_run"]
    assert "1 already seen" in second.output  # issue 7 is never submitted twice


def test_a_kill_between_polls_ends_the_thread_at_once(project, monkeypatch):
    r = _rig(project, monkeypatch)
    timings: dict[str, float] = {}

    def until() -> bool:
        if _polled() and "engaged" not in timings and "start_run" in r.rec.calls:
            timings["engaged"] = time.monotonic()
            r.switch.flag.engage()
        if "engaged" in timings and not Probe.instances[-1].is_alive():
            timings["ended"] = time.monotonic()
            return True
        return False

    fake(monkeypatch, "build_monitor_server", _server(until))
    result = _serve()
    assert result.exit_code == 0, result.output
    assert timings["ended"] - timings["engaged"] < 2.0  # woken by the flag, not by poll_s (60)
    (probe,) = Probe.instances
    assert probe.ended_by == "kill" and probe.polls == 1
    assert not any(s.engaged for s in r.gh.seen)


def test_a_second_runner_on_the_data_directory_is_refused_before_any_request(project,
                                                                             monkeypatch):
    from cli_testkit import FakeRunnerStart

    from sentinel.killswitch.runner_lock import RunnerLocked

    r = _rig(project, monkeypatch)
    fake(monkeypatch, cli.RUNNER_START_SEAM, FakeRunnerStart(raises=RunnerLocked(
        "another SENTINEL runner holds this data directory: one runner per data directory")))
    fake(monkeypatch, "build_monitor_server", _server(lambda: True))
    result = _serve()
    assert result.exit_code == int(cli.Exit.REFUSED), result.output
    assert "one runner per data directory" in result.output
    assert r.order == ["arm"] and r.gh.seen == [] and Probe.instances == []


def test_serve_github_refuses_under_a_persisted_kill_before_any_request(project, monkeypatch):
    r = _rig(project, monkeypatch, state=FakeState(kill=engaged_kill()))
    fake(monkeypatch, "build_monitor_server", _server(lambda: True))
    result = _serve()
    assert result.exit_code == int(cli.Exit.REFUSED), result.output
    assert "kill flag is engaged" in result.output
    assert r.order == [] and r.gh.seen == [] and Probe.instances == []


# --- a failed poll -------------------------------------------------------------------------------


def test_a_failed_poll_is_logged_without_the_token_and_retried_later(project, monkeypatch):
    r = _rig(project, monkeypatch)
    r.gh.list_status = 503
    fake(monkeypatch, "build_monitor_server", _server(_polled))
    result = _serve()
    assert result.exit_code == 0, result.output
    assert "github: poll failed (GithubTransientError, status 503); next poll in 60 s" in (
        result.output)
    assert r.token not in result.output and "unavailable" not in result.output
    refused = [(d.data["rule_id"], d.data["reason"]) for d in r.sink.drafts
               if d.type is EventType.INTAKE_REFUSED]
    assert refused == [("INTAKE:listing_incomplete", "issue_list_read_failed"),
                       ("INTAKE:poll_failed", "github_transient_error")]
    (probe,) = Probe.instances
    assert probe.polls == 1 and probe.failures == 1  # one GET, then the wait: no tight loop
    assert len(r.gh.seen) == 1


# --- configuration refusals -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("config", "named"),
    [
        ({"kind": "local"}, 'forge.kind is not "github"'),
        ({"maintainers": "[]"}, "github.intake.maintainers"),
        ({"authors": "[]"}, "github.intake.authors"),
        ({"poll_s": "29"}, "github.intake.poll_s"),
    ],
)
def test_a_bad_github_configuration_refuses_before_anything(project, monkeypatch, config, named):
    r = _rig(project, monkeypatch, **config)
    fake(monkeypatch, "build_monitor_server", _server(lambda: True))
    result = _serve()
    assert result.exit_code == int(cli.Exit.REFUSED), result.output
    assert named in result.output
    assert r.order == [] and r.gh.seen == [] and r.managers == [] and Probe.instances == []
    assert r.token not in result.output


def test_no_token_refuses_and_names_the_setting(project, monkeypatch):
    r = _rig(project, monkeypatch)
    (project / ".env").unlink()
    fake(monkeypatch, "build_monitor_server", _server(lambda: True))
    result = _serve()
    assert result.exit_code == int(cli.Exit.REFUSED), result.output
    assert "GITHUB_TOKEN" in result.output and r.order == [] and r.gh.seen == []


def test_the_event_pages_refusal_comes_before_anything_is_armed_or_sent(project, monkeypatch):
    """Review LOW-6: the page is built before `arm()`, the first poll and the first admission,
    so its refusal (no token, wrong host) can never follow a GitHub request or a run."""
    from sentinel.monitor.app import MonitorConfigError

    r = _rig(project, monkeypatch)

    def refuse(settings):
        raise MonitorConfigError("no dashboard token; run `sentinel doctor`")

    fake(monkeypatch, "build_monitor_server", refuse)
    result = _serve()
    assert result.exit_code == int(cli.Exit.REFUSED), result.output
    assert "no dashboard token" in result.output
    assert r.order == [] and r.gh.seen == [] and r.managers == [] and Probe.instances == []


def test_a_missing_audit_key_refuses_before_anything(project, monkeypatch):
    from sentinel.audit.chain import ChainKeyError

    r = _rig(project, monkeypatch)

    def no_key(settings):
        raise ChainKeyError("no audit key")

    fake(monkeypatch, "make_event_sink", no_key)
    fake(monkeypatch, "build_monitor_server", _server(lambda: True))
    result = _serve()
    assert result.exit_code == int(cli.Exit.REFUSED), result.output
    assert "sentinel doctor" in result.output
    assert r.order == [] and r.gh.seen == [] and Probe.instances == []


def test_a_poll_interval_below_30_s_is_refused_even_past_the_loader(project, monkeypatch):
    r = _rig(project, monkeypatch)
    loaded = cli.load_settings()
    intake = loaded.github.intake.model_copy(update={"poll_s": 5.0})  # no validation here
    settings = loaded.model_copy(update={"github": loaded.github.model_copy(
        update={"intake": intake})})
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    fake(monkeypatch, "build_monitor_server", _server(lambda: True))
    result = _serve()
    assert result.exit_code == int(cli.Exit.REFUSED), result.output
    assert "github.intake.poll_s must be at least 30 seconds" in result.output
    assert r.order == [] and r.gh.seen == []
    with pytest.raises(ValueError, match="at least 30"):
        cli.GithubPoller(object(), object(), profile="default", poll_s=29.9, kill_flag=KillFlag())


# --- usage ---------------------------------------------------------------------------------------


def test_github_and_inbox_are_exclusive_and_repo_is_refused(project, monkeypatch, tmp_path):
    r = _rig(project, monkeypatch)
    fake(monkeypatch, "build_monitor_server", _server(lambda: True))
    both = runner.invoke(cli.app, ["serve", "--github", "--inbox", str(tmp_path / "inbox"),
                                   "--repo", REPO_ID])
    assert both.exit_code == int(cli.Exit.USAGE) and "exclusive" in both.output
    with_repo = _serve("--repo", REPO_ID)
    assert with_repo.exit_code == int(cli.Exit.USAGE) and "github.repo_id" in with_repo.output
    unknown = _serve("--profile", "nope")
    assert unknown.exit_code == int(cli.Exit.USAGE)
    assert r.order == [] and r.gh.seen == [] and not (tmp_path / "inbox").exists()
