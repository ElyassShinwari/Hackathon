# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Regression tests for the P3-04r findings on the issue intake (M6, M8, L1, L2, L8).
Each fails on 6ca2104. Hand-written API data; no network."""

from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from test_github_issues import (
    ISSUE,
    LABELED,
    REPO,
    FakeRequester,
    Resp,
    fake_normalise,
    label_event,
    policy,
    rig,
)

from sentinel.forge.github_api import GithubApi, GithubRequestRefused
from sentinel.intake.github_issues import GithubIssueIntake, IntakePolicy

# --- M6: the intake holds a read-only object -----------------------------------------------


def test_the_object_the_intake_holds_refuses_post(tmp_path: Path) -> None:
    sent: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request.method)
        return httpx.Response(200, json=[])

    api = GithubApi(
        owner_repo=REPO, token=SecretStr("tk-test-value"), transport=httpx.MockTransport(handler)
    )
    intake = GithubIssueIntake(
        api=api,
        repo_id="roombook",
        policy=policy(),
        settings=SimpleNamespace(data_dir=tmp_path),
        refusal_sink=lambda _r: None,
        normaliser=fake_normalise,
    )
    body = {"title": "t", "body": "b", "head": "sentinel/x", "base": "main"}
    with pytest.raises(GithubRequestRefused):
        intake._api.request("POST", f"/repos/{REPO}/pulls", json_body=body)  # type: ignore[attr-defined]
    assert sent == []
    assert not hasattr(intake._api, "create")  # type: ignore[attr-defined]


# --- M8: snapshot integrity --------------------------------------------------------------------


def two_authors(tmp_path: Path) -> Any:
    r = rig(tmp_path, authors=frozenset({"alice-example", "bob-example"}))
    second = {**copy.deepcopy(ISSUE), "number": 8, "user": {"login": "bob-example"}}
    r.api.issues.append(second)
    r.api.events[8] = [LABELED]
    return r


def test_two_issues_with_the_same_text_keep_their_own_snapshots(tmp_path: Path) -> None:
    r = two_authors(tmp_path)
    result = r.poll()
    assert [i.github.issue_number for i in result.items] == [7, 8]  # type: ignore[union-attr]
    files = sorted((r.data_dir / "raw" / "github").glob("*.json"))
    assert len(files) == 2
    stored = [json.loads(f.read_text()) for f in files]
    assert {(s["number"], s["author"]) for s in stored} == {
        (7, "alice-example"),
        (8, "bob-example"),
    }
    for f in files:  # named by the hash of the whole snapshot
        assert f.stem == hashlib.sha256(f.read_bytes()).hexdigest()


def test_a_nul_in_the_text_cannot_make_two_texts_collide(tmp_path: Path) -> None:
    a = rig(tmp_path / "a", {**ISSUE, "title": "a\x00b", "body": "c"})
    b = rig(tmp_path / "b", {**ISSUE, "title": "a", "body": "b\x00c"})
    ha = a.poll().items[0].github.body_snapshot_hash  # type: ignore[union-attr]
    hb = b.poll().items[0].github.body_snapshot_hash  # type: ignore[union-attr]
    assert ha != hb


def test_a_stored_file_with_other_bytes_fails_closed(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.poll()
    (snap,) = (r.data_dir / "raw" / "github").glob("*.json")
    good = snap.read_bytes()
    snap.write_bytes(b'{"tampered": true}')  # a partial or altered file under the final name
    sqlite3.connect(r.data_dir / "intake" / "github_issues.sqlite3").executescript(
        "DELETE FROM accepted; DELETE FROM seen;"
    )
    result = r.poll()
    assert not result.items
    assert [x.rule_id for x in result.refusals] == ["INTAKE:snapshot_conflict"]
    assert snap.read_bytes() != good  # not silently trusted, not silently overwritten
    assert not list((r.data_dir / "raw" / "github").glob(".tmp-*"))  # no temp file left


def test_no_temp_file_is_left_after_a_normal_ingest(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.poll()
    assert not list((r.data_dir / "raw" / "github").glob(".tmp-*"))


# --- L1: pagination fails closed ---------------------------------------------------------------


def test_a_next_page_that_is_not_the_following_page_fails_closed(tmp_path: Path) -> None:
    r = rig(tmp_path)

    def odd(method: str, path: str, *, query: Any = None, json_body: Any = None) -> Resp:
        if path.endswith("/events"):
            return Resp([LABELED], next_page=9)
        return Resp(r.api.issues)

    r.api.request = odd  # type: ignore[method-assign]
    result = r.poll()
    assert [x.rule_id for x in result.refusals] == ["POL-26:events_incomplete"]


# --- L2: ordering, apps, logins ----------------------------------------------------------------


def test_events_are_ordered_by_time_and_id_not_by_api_order(tmp_path: Path) -> None:
    older_unlabel = label_event(kind="unlabeled", at="2026-11-28T09:00:00Z")
    newest_label = label_event(at="2026-11-28T10:00:00Z")
    r = rig(tmp_path, events=[newest_label, older_unlabel])  # API order reversed
    assert len(r.poll().items) == 1  # the latest event by time is the maintainer's label
    r2 = rig(
        tmp_path / "b",
        events=[
            label_event(at="2026-11-28T09:00:00Z"),
            label_event(kind="unlabeled", at="2026-11-28T09:30:00Z"),
        ],
    )
    r2.api.events[7] = list(reversed(r2.api.events[7]))
    assert not r2.poll().items  # the unlabel is the latest, whatever the order


def test_same_second_events_are_ordered_by_id(tmp_path: Path) -> None:
    lab = label_event()
    unlab = label_event(kind="unlabeled")  # same second, higher id: the unlabel wins
    r = rig(tmp_path, events=[unlab, lab])
    assert not r.poll().items


def test_an_app_performed_label_is_not_a_maintainer_action(tmp_path: Path) -> None:
    app_label = {**label_event(), "performed_via_github_app": {"id": 5, "slug": "automation"}}
    r = rig(tmp_path, events=[app_label])
    result = r.poll()
    assert not result.items and [x.rule_id for x in result.refusals] == ["POL-26:label"]


def test_an_event_without_an_id_fails_closed(tmp_path: Path) -> None:
    bad = {k: v for k, v in label_event().items() if k != "id"}
    assert not rig(tmp_path, events=[bad]).poll().items


@pytest.mark.parametrize("bad", ["", "-bad", "has space", "a" * 101, "x/y", "ünï"])
def test_invalid_logins_are_refused_in_config_and_in_data(tmp_path: Path, bad: str) -> None:
    with pytest.raises(ValueError):
        IntakePolicy(maintainers=frozenset({bad}), authors=frozenset({"alice"}), label="s")
    r = rig(tmp_path, {**ISSUE, "user": {"login": bad}})
    assert not r.poll().items
    r2 = rig(tmp_path / "b", events=[label_event(actor=bad)])
    assert not r2.poll().items


# --- L8: the parse child runs outside the write transaction ------------------------------------


def test_normalising_does_not_hold_the_write_lock(tmp_path: Path) -> None:
    r = rig(tmp_path)
    seen: dict[str, bool] = {}

    def slow(*args: Any, **kwargs: Any) -> Any:
        done = threading.Event()

        def other() -> None:  # another connection writes while the parse child "runs"
            db = sqlite3.connect(r.data_dir / "intake" / "github_issues.sqlite3", timeout=0.2)
            try:
                db.execute("INSERT INTO refusal_logged VALUES ('x', 1, 'y', 'z')")
                db.commit()
                seen["wrote"] = True
            except sqlite3.OperationalError:
                seen["wrote"] = False
            finally:
                db.close()
                done.set()

        threading.Thread(target=other).start()
        done.wait(5)
        return fake_normalise(*args, **kwargs)

    r.intake._normalise = slow  # type: ignore[assignment]
    assert len(r.poll().items) == 1
    assert seen == {"wrote": True}


def test_caps_are_rechecked_inside_the_short_transaction(tmp_path: Path) -> None:
    r = rig(tmp_path, per_sender_per_hour=1)
    r.api.issues.append({**copy.deepcopy(ISSUE), "number": 9, "body": "another report"})
    r.api.events[9] = [LABELED]
    result = r.poll()
    assert len(result.items) == 1 and len(result.refusals) == 1


def test_fake_requester_still_works_as_a_reader() -> None:
    assert FakeRequester().owner_repo == REPO


# --- the typed system event ---------------------------------------------------------------------


def test_a_refusal_is_one_typed_intake_refused_system_event(tmp_path: Path) -> None:
    from sentinel.domain.events import EventScope, EventType, IntakeRefusedData
    from sentinel.intake.github_issues import system_event_sink

    class Sink:
        def __init__(self) -> None:
            self.drafts: list[Any] = []

        def write(self, draft: Any) -> Any:
            self.drafts.append(draft)

    sink = Sink()
    r = rig(tmp_path, events=[label_event(actor="alice-example")])
    r.intake._sink = system_event_sink(sink)  # type: ignore[arg-type]
    r.poll()
    r.poll()
    (draft,) = sink.drafts  # one per issue state and reason
    assert draft.scope is EventScope.SYSTEM and draft.type is EventType.INTAKE_REFUSED
    assert draft.run_id is None and draft.state is None
    data = IntakeRefusedData.model_validate(draft.data)
    assert (data.rule_id, data.issue_number, data.sender) == ("POL-26:label", 7, "alice-example")
    assert data.repository == REPO
    assert ISSUE["body"] not in json.dumps(draft.data) and ISSUE["title"] not in json.dumps(
        draft.data
    )
