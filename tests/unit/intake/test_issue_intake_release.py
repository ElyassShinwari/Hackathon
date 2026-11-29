# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P5-02a, the lead's item (2) in the GitHub issue intake: a failed read never loses what the pass
already accepted, and an item the caller could not submit is handed back
(`mark_done(id, submitted=False)`), so the issue is evaluated afresh at the next poll. The real
`GithubApi` runs over an `httpx.MockTransport` that fails a second page once, then recovers.
HAND-WRITTEN answers in GitHub's documented shape, fictional names; no network."""

from __future__ import annotations

import copy
import re
import secrets
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
from pydantic import SecretStr
from test_github_issues import ISSUE, LABELED, fake_normalise, policy

from sentinel.forge.github_api import GithubApi, GithubTransientError
from sentinel.intake.github_issues import GithubIssueIntake, Refusal

REPO = "example-org/roombook-sandbox"
BASE = f"https://api.github.com/repos/{REPO}"


def issue(number: int, **over: Any) -> dict[str, Any]:
    return {**copy.deepcopy(ISSUE), "number": number, **over}


class Transport:
    """Serves the issue list and each issue's events, page by page (Link headers). `fail`
    names (path, page) pairs that answer 503 once; every request is recorded."""

    def __init__(self, issues: list[dict[str, Any]], *, list_pages: int = 1,
                 event_pages: dict[int, int] | None = None) -> None:
        self.issues = issues
        self.list_pages = list_pages
        self.event_pages = event_pages or {}
        self.fail: set[tuple[str, int]] = set()
        self.seen: list[tuple[str, int]] = []
        self.label_actor = "maya-maintainer"
        #: (removed at, re-applied at): the label taken off and put back on (a re-label).
        self.relabel: tuple[str, str] | None = None

    def _events(self) -> list[dict[str, Any]]:
        actor = {"login": self.label_actor}
        events = [{**copy.deepcopy(LABELED), "actor": actor}]
        if self.relabel is not None:
            removed, added = self.relabel
            events += [
                {**copy.deepcopy(LABELED), "id": 1002, "event": "unlabeled",
                 "created_at": removed, "actor": actor},
                {**copy.deepcopy(LABELED), "id": 1003, "created_at": added, "actor": actor},
            ]
        return events

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        page = int(request.url.params.get("page", "1"))
        self.seen.append((path, page))
        if (path, page) in self.fail:
            self.fail.discard((path, page))
            return httpx.Response(503, json={"message": "unavailable"})
        if path == f"/repos/{REPO}/issues":
            return self._paged(path, page, self.list_pages, self.issues)
        number = int(re.fullmatch(rf"/repos/{REPO}/issues/(\d+)/events", path).group(1))
        return self._paged(path, page, self.event_pages.get(number, 1), self._events())

    @staticmethod
    def _paged(path: str, page: int, pages: int, last: list[Any]) -> httpx.Response:
        """Pages before the last carry nothing that decides (an empty list); the last carries
        `last`. Every page but the last links to the next one."""
        headers = {}
        if page < pages:
            headers["link"] = f'<https://api.github.com{path}?page={page + 1}>; rel="next"'
        if pages > 1 and path.endswith("/issues"):
            # The listing spreads the issues over its pages: one issue per page.
            data = last[page - 1:page]
        else:
            data = last if page == pages else []
        return httpx.Response(200, json=data, headers=headers)


def intake_over(tmp_path: Path, transport: Transport, refusals: list[Refusal],
                **kw: Any) -> GithubIssueIntake:
    token = SecretStr("placeholder-" + secrets.token_hex(12))  # generated, never a literal
    api = GithubApi(owner_repo=REPO, token=token, transport=httpx.MockTransport(transport))
    return GithubIssueIntake(api=api, repo_id="roombook-s01", policy=kw.pop("policy", policy()),
                             settings=SimpleNamespace(data_dir=tmp_path),
                             refusal_sink=refusals.append,
                             normaliser=kw.pop("normaliser", fake_normalise), **kw)


def rows(tmp_path: Path, table: str) -> list[tuple[Any, ...]]:
    db = sqlite3.connect(tmp_path / "intake" / "github_issues.sqlite3")
    try:
        if table == "accepted":
            return db.execute("SELECT number, done FROM accepted ORDER BY number").fetchall()
        return db.execute("SELECT number, updated_at FROM seen ORDER BY number").fetchall()
    finally:
        db.close()


# --- a failed second page, then recovery ------------------------------------------------------


def test_a_failed_second_events_page_keeps_what_the_pass_accepted(tmp_path: Path) -> None:
    transport = Transport([issue(7), issue(9)], event_pages={9: 2})
    transport.fail.add((f"/repos/{REPO}/issues/9/events", 2))
    refusals: list[Refusal] = []
    intake = intake_over(tmp_path, transport, refusals)

    first = intake.poll_once()
    assert [i.github.issue_number for i in first.items] == [7]  # accepted before: returned
    assert isinstance(first.error, GithubTransientError) and first.error.status == 503
    assert [(r.rule_id, r.reason, r.issue_number) for r in first.refusals] == [
        ("POL-26:events_incomplete", "events_read_failed", 9)]
    assert rows(tmp_path, "accepted") == [(7, 0)]  # nothing created for #9
    assert [n for n, _ in rows(tmp_path, "seen")] == [7]

    second = intake.poll_once()  # the transport recovered
    assert [i.github.issue_number for i in second.items] == [9]
    assert second.duplicates == 1 and second.error is None  # #7 is never returned twice
    assert rows(tmp_path, "accepted") == [(7, 0), (9, 0)]


def test_a_failed_second_listing_page_loses_nothing_and_the_next_poll_recovers(
    tmp_path: Path,
) -> None:
    transport = Transport([issue(7), issue(9)], list_pages=2)
    transport.fail.add((f"/repos/{REPO}/issues", 2))
    refusals: list[Refusal] = []
    intake = intake_over(tmp_path, transport, refusals)

    first = intake.poll_once()
    assert first.items == () and isinstance(first.error, GithubTransientError)
    assert [(r.rule_id, r.reason) for r in first.refusals] == [
        ("INTAKE:listing_incomplete", "issue_list_read_failed")]
    assert rows(tmp_path, "accepted") == [] and rows(tmp_path, "seen") == []
    assert all(not p.endswith("/events") for p, _ in transport.seen)  # nothing evaluated

    second = intake.poll_once()
    assert sorted(i.github.issue_number for i in second.items) == [7, 9]
    assert second.error is None and not second.refusals


def test_a_failed_step_after_an_accepted_issue_keeps_the_accepted_one(tmp_path: Path) -> None:
    calls: list[int] = []

    def flaky(text: str, channel: Any, **kw: Any) -> Any:
        calls.append(kw["github"].issue_number)
        if kw["github"].issue_number == 9 and calls.count(9) == 1:
            raise OSError("the parse child could not start")
        return fake_normalise(text, channel, **kw)

    refusals: list[Refusal] = []
    intake = intake_over(tmp_path, Transport([issue(7), issue(9)]), refusals, normaliser=flaky)
    first = intake.poll_once()
    assert [i.github.issue_number for i in first.items] == [7]
    assert isinstance(first.error, OSError)
    assert [(r.rule_id, r.reason) for r in first.refusals] == [
        ("INTAKE:ingest_failed", "ingest_failed")]
    assert rows(tmp_path, "accepted") == [(7, 0)]
    second = intake.poll_once()
    assert [i.github.issue_number for i in second.items] == [9] and second.duplicates == 1


# --- handing back an item that was never submitted ---------------------------------------------


def test_an_item_handed_back_is_evaluated_afresh_at_the_next_poll(tmp_path: Path) -> None:
    refusals: list[Refusal] = []
    intake = intake_over(tmp_path, Transport([issue(7)]), refusals)
    (item,) = intake.poll_once().items
    assert intake.poll_once().duplicates == 1  # not handed back: a duplicate

    intake.mark_done(item.id, submitted=False)  # e.g. the manager refused it under a kill
    assert rows(tmp_path, "accepted") == [] and rows(tmp_path, "seen") == []
    (again,) = intake.poll_once().items  # POL-26 decided again: still labelled, still allowed
    assert again.id != item.id and again.idempotency_key == item.idempotency_key
    assert rows(tmp_path, "accepted") == [(7, 0)]


def test_a_done_item_is_never_handed_back(tmp_path: Path) -> None:
    intake = intake_over(tmp_path, Transport([issue(7)]), [])
    (item,) = intake.poll_once().items
    intake.mark_done(item.id)  # it ran
    intake.mark_done(item.id, submitted=False)  # a late or wrong hand-back changes nothing
    assert rows(tmp_path, "accepted") == [(7, 1)]
    assert intake.poll_once().duplicates == 1
    intake.mark_done("01JDQ8Z5V3W6X7Y8Z9ABCDEFGH", submitted=False)  # unknown: no effect


def test_a_handed_back_item_frees_its_sender_cap(tmp_path: Path) -> None:
    """The caps count accepted items (L-H8): a hand-back is no acceptance, so it frees them."""
    intake = intake_over(tmp_path, Transport([issue(7), issue(8), issue(9)]), [],
                         policy=policy(per_sender_per_hour=1))
    first = intake.poll_once()
    assert [i.github.issue_number for i in first.items] == [7]
    intake.mark_done(first.items[0].id, submitted=False)
    second = intake.poll_once()
    assert [i.github.issue_number for i in second.items] == [7]  # one per hour, as before


# --- L267: after a rearm only a label applied after it is a trigger ----------------------------


def _ns(text: str) -> int:
    """A cutoff as the manager's `rearmed_at_ns()` gives it: the rearm's millisecond, last ns."""
    from datetime import datetime

    moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return int(moment.timestamp() * 1000) * 1_000_000 + 999_999


def test_a_label_from_before_the_rearm_is_held_once_and_creates_nothing(tmp_path: Path) -> None:
    refusals: list[Refusal] = []
    intake = intake_over(tmp_path, Transport([issue(7)]), refusals)  # labelled 10:00:00Z
    for _ in range(2):
        result = intake.poll_once(rearmed_at_ns=_ns("2026-11-28T10:30:00Z"))
        assert result.items == ()
        assert [(r.rule_id, r.reason, r.issue_number) for r in result.refusals] == [
            ("INTAKE:held_after_rearm", "labelled_before_rearm", 7)]
    assert len(refusals) == 1  # recorded once per issue (state)
    assert rows(tmp_path, "accepted") == [] and rows(tmp_path, "seen") == []  # never lost


def test_a_label_in_the_rearms_own_second_counts_as_before(tmp_path: Path) -> None:
    """GitHub's times are whole seconds: 10:00:00Z may be 10:00:00.9, so a rearm at
    10:00:00.5 holds it (fail closed)."""
    intake = intake_over(tmp_path, Transport([issue(7)]), [])
    held = intake.poll_once(rearmed_at_ns=_ns("2026-11-28T10:00:00.500Z"))
    assert [r.reason for r in held.refusals] == ["labelled_before_rearm"]


def test_a_label_after_the_rearm_or_no_rearm_admits_under_pol26(tmp_path: Path) -> None:
    intake = intake_over(tmp_path / "after", Transport([issue(7)]), [])
    assert len(intake.poll_once(rearmed_at_ns=_ns("2026-11-28T09:59:59Z")).items) == 1
    never = intake_over(tmp_path / "never", Transport([issue(7)]), [])
    assert len(never.poll_once(rearmed_at_ns=None).items) == 1


def test_pol26_still_decides_before_the_rearm_rule(tmp_path: Path) -> None:
    stranger = Transport([issue(7)])
    stranger.label_actor = "eve-example"
    refusals: list[Refusal] = []
    intake = intake_over(tmp_path, stranger, refusals)
    result = intake.poll_once(rearmed_at_ns=_ns("2026-11-28T10:30:00Z"))
    assert [(r.rule_id, r.reason) for r in result.refusals] == [
        ("POL-26:label", "label_not_applied_by_a_maintainer")]


def test_a_re_applied_label_after_the_rearm_is_admitted(tmp_path: Path) -> None:
    cutoff = _ns("2026-11-28T10:30:00Z")
    transport = Transport([issue(7)])
    intake = intake_over(tmp_path, transport, [])
    assert intake.poll_once(rearmed_at_ns=cutoff).items == ()
    transport.issues = [issue(7, updated_at="2026-11-28T10:41:00Z")]
    transport.relabel = ("2026-11-28T10:40:00Z", "2026-11-28T10:41:00Z")
    (item,) = intake.poll_once(rearmed_at_ns=cutoff).items
    assert item.github.issue_number == 7


def test_a_data_directory_from_before_the_change_is_migrated(tmp_path: Path) -> None:
    (tmp_path / "intake").mkdir()
    db = sqlite3.connect(tmp_path / "intake" / "github_issues.sqlite3")
    db.executescript(
        """
        CREATE TABLE seen(repo TEXT, number INTEGER, updated_at TEXT,
                          PRIMARY KEY (repo, number, updated_at));
        CREATE TABLE accepted(idempotency_key TEXT PRIMARY KEY, repo TEXT, number INTEGER,
                              sender TEXT, ts REAL, work_item_id TEXT, done INTEGER DEFAULT 0);
        """
    )
    db.execute("INSERT INTO seen VALUES (?, 7, '2026-11-28T10:00:00Z')", (REPO,))
    db.execute("INSERT INTO accepted VALUES ('k', ?, 7, 'alice-example', 1.0, 'old-item', 0)",
               (REPO,))
    db.commit()
    db.close()
    intake = intake_over(tmp_path, Transport([issue(7)]), [])
    assert intake.poll_once().duplicates == 1  # the old seen row still counts
    intake.mark_done("old-item", submitted=False)  # an old row has no updated_at
    assert rows(tmp_path, "accepted") == [] and rows(tmp_path, "seen") == []
    assert len(intake.poll_once().items) == 1
