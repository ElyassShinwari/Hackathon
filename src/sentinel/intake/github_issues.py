# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""GitHub issue intake with POL-26 authorisation (P3-04b; 03 §3, §14; 04 §4.2, §4.7).

Sources: 04 POL-26; REG T-11, ID-01; 15 L-H5, L-H6, L-H7, L-H8, L-H20, L-G1, L-G26, L-F5, L-G28.

* Read endpoints only, through the P3-04a request function (`Requester.request`). This module
  adds no HTTP path, imports no HTTP client, and has no write method: no acknowledgement
  comment, no label, no status. The only visible sign of a run on GitHub is the PR.
* POL-26, decided by code only, and BOTH must hold (L-H6):
  (i) the latest `labeled` event for the intake label, not followed by an `unlabeled` event for
      it, has an actor on the maintainer list (the label's presence alone is not enough), and
  (ii) the author's login is on the author allowlist AND its `author_association` is OWNER,
       MEMBER or COLLABORATOR.
  Paginate the events fully or fail closed.
* Edits after the label (L-H7): title and body only, no comments. An issue whose `updated_at` is
  later than the authorising `labeled` event is refused; a maintainer re-labels to authorise
  again. Equal timestamps pass (hand-written data only until one real issue confirms it).
* Refusals create nothing (L-H20): one refusal record to the injected sink (one system-scope
  event once the lead adds the type, see `RefusalSink`), no WorkItem, no Run, no idempotency
  key. A later maintainer label is evaluated afresh. A seen table (repository, issue number,
  `updated_at`) makes each authorised snapshot submit exactly once.
* Snapshot at ingest: title, body, login, association, number and `updated_at` are taken once,
  stored under the data directory, and hashed. A re-read never changes the stored snapshot.
  Links and attachments are never followed.
* Caps (L-H8): per-sender rate (hour, day) and queue depth; over-cap issues are skipped under
  the refusal rule. The sender key is the lower-cased login.
* The WorkItem is built by `normalise_text` (P3-01, L-G26): the raw title and body, the title as
  a `meta` segment, in the same parse child as other intake. The item ID is a generated ULID,
  never derived from the issue (ID-01). `claimed_sender` is the login: a claim, not an identity.
* Nothing accepted is lost (P5-02a). A read or a step that fails stops the pass there: the
  items accepted before it are still returned, the failed part is a refusal that creates
  nothing, the issues after it are left for the next poll, and `PollResult.error` carries the
  failure for the caller's backoff. An item the caller could not submit (a kill, a full queue,
  a failed `create_run`) is handed back with `mark_done(id, submitted=False)`. That deletes its
  acceptance and its seen row, so the issue is evaluated afresh at the next poll (after a
  rearm, the first one), and POL-26 decides again. Only an item the caller never submitted is
  handed back, so no item is submitted twice; a duplicate stays NO_ACTION (ST-02).
* After a rearm nothing starts by itself (L267; L-G22, L-G35, KS-I5). The caller passes the
  last rearm to `poll_once(rearmed_at_ns=...)`. An issue that POL-26 would admit, but whose
  qualifying `labeled` event is at or before that rearm, is refused
  `INTAKE:held_after_rearm` / `labelled_before_rearm`. That is recorded once per issue state,
  and nothing is created, so the issue is never lost and never auto-started. A maintainer
  re-applies the label after the rearm, and the issue is admitted normally under POL-26.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sqlite3
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from sentinel.domain.common import Actor
from sentinel.domain.events import (
    EventDraft,
    EventScope,
    EventSink,
    EventType,
    IntakeRefusedData,
)
from sentinel.domain.grammars import GITHUB_LOGIN_RE, matches
from sentinel.domain.workitem import Channel, GithubItemMeta, WorkItem

__all__ = [
    "ALLOWED_ASSOCIATIONS",
    "GithubIssueIntake",
    "IntakePolicy",
    "PollResult",
    "Refusal",
    "Requester",
    "system_event_sink",
]

ALLOWED_ASSOCIATIONS: frozenset[str] = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
#: Rule IDs written with each refusal.
RULE_LABEL = "POL-26:label"
RULE_AUTHOR = "POL-26:author"
RULE_EDITED = "POL-26:edited_after_label"
RULE_EVENTS = "POL-26:events_incomplete"
RULE_CAP_RATE = "INTAKE-CAP:sender_rate"
RULE_CAP_QUEUE = "INTAKE-CAP:queue_depth"
RULE_SIZE = "INTAKE:too_large"
RULE_SNAPSHOT = "INTAKE:snapshot_conflict"
RULE_EMPTY = "INTAKE:empty"
RULE_LISTING = "INTAKE:listing_incomplete"
RULE_INGEST = "INTAKE:ingest_failed"
RULE_REARM = "INTAKE:held_after_rearm"
MAX_TEXT_BYTES = 256 * 1024
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _epoch_ns(value: datetime) -> int:
    """Nanoseconds since the epoch, exact (no float), for the comparison with a rearm."""
    delta = value - _EPOCH
    return ((delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds) * 1_000


class _EventsUnread(Exception):  # noqa: N818 - names the state, raised from its cause
    """One issue's events could not be read: that issue is refused for this pass."""


class Requester(Protocol):
    """The P3-04a request function: `GithubApi` satisfies it. Reads only are used here."""

    def request(
        self,
        method: str,
        path: str,
        *,
        query: Mapping[str, str | int] | None = ...,
        json_body: Mapping[str, str] | None = ...,
    ) -> Any: ...

    @property
    def owner_repo(self) -> str: ...


@dataclass(frozen=True)
class IntakePolicy:
    """The configuration (keys requested from the lead). Logins compare case-insensitively."""

    maintainers: frozenset[str]
    authors: frozenset[str]
    label: str
    per_sender_per_hour: int = 3
    per_sender_per_day: int = 10
    queue_depth: int = 5
    page_size: int = 30
    max_issue_pages: int = 5
    max_event_pages: int = 10

    def __post_init__(self) -> None:
        if not self.label or not self.maintainers:
            raise ValueError("an intake label and a maintainer list are required")
        if any(_valid_login(n) is None for n in (*self.maintainers, *self.authors)):
            raise ValueError("a configured login is not a valid GitHub login")


@dataclass(frozen=True)
class Refusal:
    """What a refusal writes (one system-scope event): rule, reason code, issue, no text."""

    rule_id: str
    reason: str
    repository: str
    issue_number: int | None
    updated_at: str | None
    sender: str | None


RefusalSink = Callable[[Refusal], None]


def system_event_sink(events: EventSink) -> RefusalSink:
    """The refusal sink that writes one `intake.refused` SYSTEM event through the typed payload
    (15 L-H20). The payload fields are grammars, numbers and times: no issue text. A failed
    write is not an ingest: the refusal stands whether or not it was logged."""

    def write(refusal: Refusal) -> None:
        data = IntakeRefusedData(
            rule_id=refusal.rule_id,
            reason=refusal.reason,
            repository=refusal.repository,
            issue_number=refusal.issue_number,
            updated_at=_parse_ts(refusal.updated_at),
            sender=refusal.sender,
        )
        events.write(
            EventDraft(
                scope=EventScope.SYSTEM,
                type=EventType.INTAKE_REFUSED,
                actor=Actor.SYSTEM,
                summary=f"intake refused {refusal.rule_id}",
                data=data.model_dump(mode="json"),
            )
        )

    return write


Normaliser = Callable[..., WorkItem]


@dataclass(frozen=True)
class PollResult:
    items: tuple[WorkItem, ...]
    refusals: tuple[Refusal, ...]
    duplicates: int = 0
    #: The failure that stopped this pass, or None (P5-02a). `items` were accepted before it
    #: and must still be submitted (or handed back); the rest is evaluated at the next poll.
    error: Exception | None = None


def _parse_ts(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _valid_login(value: object) -> str | None:
    """A GitHub login in its lower-cased form, or None when it does not fit the grammar."""
    if isinstance(value, str) and matches(GITHUB_LOGIN_RE, value):
        return value.lower()
    return None


def _login(obj: object) -> str | None:
    if isinstance(obj, dict):
        return _valid_login(obj.get("login"))
    return None


def _default_normaliser(*args: Any, **kwargs: Any) -> WorkItem:
    try:
        from sentinel.intake.api import normalise_text  # noqa: PLC0415 (P3-01, not yet merged)
    except ImportError:
        raise RuntimeError("waiting for P3-01: sentinel.intake.api.normalise_text") from None
    return normalise_text(*args, **kwargs)  # type: ignore[no-any-return]


class GithubIssueIntake:
    """Polls one repository's issues and returns the authorised ones as WorkItems."""

    def __init__(
        self,
        *,
        api: Requester,
        repo_id: str,
        policy: IntakePolicy,
        settings: Any,
        refusal_sink: RefusalSink,
        normaliser: Normaliser | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._api = api
        self._repo_id = repo_id
        self._policy = policy
        self._settings = settings
        self._sink = refusal_sink
        self._normalise = normaliser or _default_normaliser
        self._clock = clock
        self._maintainers = frozenset(m.lower() for m in policy.maintainers)
        self._authors = frozenset(a.lower() for a in policy.authors)
        directory = Path(settings.data_dir) / "intake"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._snap_dir = Path(settings.data_dir) / "raw" / "github"
        self._db_path = directory / "github_issues.sqlite3"
        with self._db() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS seen(
                    repo TEXT, number INTEGER, updated_at TEXT,
                    PRIMARY KEY (repo, number, updated_at));
                CREATE TABLE IF NOT EXISTS accepted(
                    idempotency_key TEXT PRIMARY KEY, repo TEXT, number INTEGER,
                    sender TEXT, ts REAL, work_item_id TEXT, done INTEGER DEFAULT 0,
                    updated_at TEXT);
                CREATE TABLE IF NOT EXISTS refusal_logged(
                    repo TEXT, number INTEGER, updated_at TEXT, reason TEXT,
                    PRIMARY KEY (repo, number, updated_at, reason));
                """
            )
            columns = {row[1] for row in db.execute("PRAGMA table_info(accepted)")}
            if "updated_at" not in columns:  # a data directory from before P5-02a
                with contextlib.suppress(sqlite3.OperationalError):  # another process added it
                    db.execute("ALTER TABLE accepted ADD COLUMN updated_at TEXT")

    # ------------------------------------------------------------------ small helpers

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=10, isolation_level=None)
        os.chmod(self._db_path, 0o600)
        return conn

    @contextlib.contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    @property
    def _repo(self) -> str:
        return self._api.owner_repo

    def mark_done(self, work_item_id: str, *, submitted: bool = True) -> None:
        """The orchestrator calls this when an item leaves the queue (queue depth, L-H8).

        `submitted=False` (P5-02a): `poll_once()` returned the item, but the caller never
        submitted it (a kill, a full queue, a failed `create_run`). Its acceptance is undone:
        the accepted row and the seen row are deleted, so the issue is evaluated afresh at the
        next poll (POL-26 decides again) and no transient refusal skips it for good. A row
        already done is never deleted."""
        with self._db() as db:
            if submitted:
                db.execute("UPDATE accepted SET done=1 WHERE work_item_id=?", (work_item_id,))
                return
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute(
                    "SELECT repo, number, updated_at FROM accepted WHERE work_item_id=? AND done=0",
                    (work_item_id,),
                ).fetchone()
                if row is not None:
                    repo, number, updated_at = row
                    db.execute(
                        "DELETE FROM accepted WHERE work_item_id=? AND done=0", (work_item_id,)
                    )
                    # A row from before P5-02a has no `updated_at`: every seen row of the issue
                    # goes, which is safe (the accepted keys still stop a duplicate).
                    db.execute(
                        "DELETE FROM seen WHERE repo=? AND number=? AND (updated_at=? OR ? IS NULL)",
                        (repo, number, updated_at, updated_at),
                    )
                db.execute("COMMIT")
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    db.execute("ROLLBACK")
                raise

    def _refuse(self, issue: Mapping[str, Any] | None, rule: str, reason: str) -> Refusal:
        number = issue.get("number") if issue else None
        updated = issue.get("updated_at") if issue else None
        sender = _login(issue.get("user")) if issue else None
        refusal = Refusal(
            rule_id=rule,
            reason=reason,
            repository=self._repo,
            issue_number=number if isinstance(number, int) else None,
            updated_at=updated if isinstance(updated, str) else None,
            sender=sender,
        )
        key = (self._repo, refusal.issue_number or 0, refusal.updated_at or "", reason)
        with self._db() as db:
            fresh = (
                db.execute("INSERT OR IGNORE INTO refusal_logged VALUES (?,?,?,?)", key).rowcount
                == 1
            )
        if fresh:  # one event per issue state and reason, not one per poll
            self._sink(refusal)
        return refusal

    # ------------------------------------------------------------------ reading (GET only)

    def _get_pages(
        self, path: str, query: dict[str, str | int], max_pages: int
    ) -> tuple[list[Any], bool]:
        """All pages up to `max_pages`; the bool is True when every page was read."""
        out: list[Any] = []
        page = 1
        for _ in range(max_pages):
            response = self._api.request("GET", path, query={**query, "page": page})
            if not isinstance(response.data, list):
                return out, False
            out.extend(response.data)
            if response.next_page is None:
                return out, True
            if response.next_page != page + 1:
                return out, False  # an unexpected cursor: fail closed (L1)
            page = response.next_page
        return out, False

    # ------------------------------------------------------------------ the poll

    def poll_once(self, *, rearmed_at_ns: int | None = None) -> PollResult:
        """One pass over the open issues with the intake label. A failure stops the pass and
        loses nothing (P5-02a). The items accepted before it are returned. The failed part is a
        refusal that creates nothing: `issue_list_read_failed`, `events_read_failed` or
        `ingest_failed`. The issues after it wait for the next poll. `error` is the failure.

        `rearmed_at_ns` is the last rearm, in nanoseconds since the epoch (the manager's
        `rearmed_at_ns()`), or None if there never was one. When it is given, an issue whose
        qualifying label is at or before it is held: refused `labelled_before_rearm` (L267)."""
        policy = self._policy
        refusals: list[Refusal] = []
        try:
            issues, complete = self._get_pages(
                f"/repos/{self._repo}/issues",
                {"state": "open", "labels": policy.label, "per_page": policy.page_size},
                policy.max_issue_pages,
            )
        except Exception as exc:  # nothing was evaluated yet, so nothing is lost
            with contextlib.suppress(Exception):
                refusals.append(self._refuse(None, RULE_LISTING, "issue_list_read_failed"))
            return PollResult((), tuple(refusals), 0, exc)
        items: list[WorkItem] = []
        duplicates = 0
        error: Exception | None = None
        if not complete:
            refusals.append(self._refuse(None, RULE_LISTING, "issue_list_not_fully_read"))
        for issue in issues:
            if not isinstance(issue, dict) or "pull_request" in issue:
                continue  # pull requests come through this endpoint too: skipped
            try:
                outcome = self._evaluate(issue, rearmed_at_ns)
            except Exception as exc:  # this issue: nothing created; the next poll re-reads it
                unread = isinstance(exc, _EventsUnread)
                cause = exc.__cause__ if unread else exc
                error = cause if isinstance(cause, Exception) else exc
                rule, reason = ((RULE_EVENTS, "events_read_failed") if unread
                                else (RULE_INGEST, "ingest_failed"))
                with contextlib.suppress(Exception):
                    refusals.append(self._refuse(issue, rule, reason))
                break  # stop the pass: what it accepted so far is still returned
            if isinstance(outcome, WorkItem):
                items.append(outcome)
            elif isinstance(outcome, Refusal):
                refusals.append(outcome)
            elif outcome == "duplicate":
                duplicates += 1
        return PollResult(tuple(items), tuple(refusals), duplicates, error)

    def _evaluate(
        self, issue: dict[str, Any], rearmed_at_ns: int | None = None
    ) -> WorkItem | Refusal | str | None:
        number = issue.get("number")
        updated_raw = issue.get("updated_at")
        updated = _parse_ts(updated_raw)
        if not isinstance(number, int) or number < 1 or updated is None:
            return self._refuse(None, RULE_LABEL, "malformed_issue")
        with self._db() as db:
            if db.execute(
                "SELECT 1 FROM seen WHERE repo=? AND number=? AND updated_at=?",
                (self._repo, number, updated_raw),
            ).fetchone():
                return "duplicate"  # this snapshot was already submitted
        # (ii) author: allowlisted login AND an association of the permitted class.
        author = _login(issue.get("user"))
        association = issue.get("author_association")
        if author is None or author not in self._authors or association not in ALLOWED_ASSOCIATIONS:
            return self._refuse(issue, RULE_AUTHOR, "author_not_allowlisted_or_association")
        # (i) label: latest labeled, not unlabeled after, applied by a maintainer.
        try:
            events, complete = self._get_pages(
                f"/repos/{self._repo}/issues/{number}/events",
                {"per_page": 100},
                self._policy.max_event_pages,
            )
        except Exception as exc:
            raise _EventsUnread("the issue's events could not be read") from exc
        if not complete:
            return self._refuse(issue, RULE_EVENTS, "events_not_fully_read")
        state = self._label_state(events)
        if state is None:
            return self._refuse(issue, RULE_LABEL, "label_absent_or_removed")
        actor, labeled_at = state
        if actor is None or actor not in self._maintainers:
            return self._refuse(issue, RULE_LABEL, "label_not_applied_by_a_maintainer")
        if labeled_at is None or updated > labeled_at:
            return self._refuse(issue, RULE_EDITED, "updated_after_the_authorising_label")
        # L267: after a rearm only a label applied after it is a new trigger. GitHub's times
        # are whole seconds, so a label in the rearm's own second counts as before (fail closed).
        if rearmed_at_ns is not None and _epoch_ns(labeled_at) <= rearmed_at_ns:
            return self._refuse(issue, RULE_REARM, "labelled_before_rearm")
        return self._accept(issue, number, str(updated_raw), author, str(association))

    def _label_state(self, events: list[Any]) -> tuple[str | None, datetime | None] | None:
        """(actor, time) of the latest `labeled` event for the intake label, or None when the
        label was never applied or the latest event for it is an `unlabeled`. Events are sorted
        by (created_at, id), not by API order; an event of this label without a usable id or
        time makes the actor None (refusal). A label applied through a GitHub App is not a
        maintainer's web-UI action (L-H5) and also gives actor None."""
        wanted = self._policy.label.lower()
        relevant: list[tuple[datetime, int, dict[str, Any]]] = []
        for event in events:
            if not isinstance(event, dict) or event.get("event") not in ("labeled", "unlabeled"):
                continue
            label = event.get("label")
            name = label.get("name") if isinstance(label, dict) else None
            if not (isinstance(name, str) and name.lower() == wanted):
                continue
            when = _parse_ts(event.get("created_at"))
            ident = event.get("id")
            if when is None or not isinstance(ident, int) or isinstance(ident, bool):
                return None, None
            relevant.append((when, ident, event))
        if not relevant:
            return None
        relevant.sort(key=lambda item: (item[0], item[1]))
        when, _ident, latest = relevant[-1]
        if latest["event"] != "labeled":
            return None
        if latest.get("performed_via_github_app") is not None:
            return None, when
        return _login(latest.get("actor")), when

    # ------------------------------------------------------------------ accept

    def _accept(
        self, issue: dict[str, Any], number: int, updated_raw: str, author: str, association: str
    ) -> WorkItem | Refusal | str:
        title = issue.get("title") if isinstance(issue.get("title"), str) else ""
        body = issue.get("body") if isinstance(issue.get("body"), str) else ""
        assert isinstance(title, str) and isinstance(body, str)
        if not (title.strip() or body.strip()):
            return self._refuse(issue, RULE_EMPTY, "empty_issue")
        if len(title.encode()) + len(body.encode()) > MAX_TEXT_BYTES:
            return self._refuse(issue, RULE_SIZE, "issue_text_too_large")
        # The text hash is over canonical JSON, so no separator is ambiguous (M8).
        snapshot_hash = hashlib.sha256(_canonical({"title": title, "body": body})).hexdigest()
        idem = hashlib.sha256(
            _canonical({"repo": self._repo, "number": number, "snapshot": snapshot_hash})
        ).hexdigest()
        # Cheap pre-check outside any write transaction (L8).
        with self._db() as db:
            early = self._precheck(db, idem, author)
        if early is not None:
            return early if isinstance(early, str) else self._refuse(issue, early[0], early[1])
        snapshot = {
            "repository": self._repo,
            "number": number,
            "title": title,
            "body": body,
            "author": author,
            "author_association": association,
            "updated_at": updated_raw,
        }
        if not self._store_snapshot(snapshot):
            return self._refuse(issue, RULE_SNAPSHOT, "stored_snapshot_differs")
        # The parse child runs outside the write transaction (L8).
        item = self._normalise(
            body,
            Channel.GITHUB_ISSUE,
            repo_id=self._repo_id,
            settings=self._settings,
            title=title,
            source_ref=f"{self._repo}#{number}",
            github=GithubItemMeta(
                repository=self._repo,
                issue_number=number,
                author_association=association,
                body_snapshot_hash=snapshot_hash,
            ),
            idempotency_key=idem,
        )
        item = item.model_copy(update={"claimed_sender": author})
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            late = self._precheck(db, idem, author)  # re-check inside the short transaction
            if late is not None:
                db.execute("COMMIT")
                return late if isinstance(late, str) else self._refuse(issue, late[0], late[1])
            db.execute(
                "INSERT INTO accepted (idempotency_key, repo, number, sender, ts, work_item_id, "
                "done, updated_at) VALUES (?,?,?,?,?,?,0,?)",
                (idem, self._repo, number, author, self._clock(), item.id, updated_raw),
            )
            db.execute(
                "INSERT OR IGNORE INTO seen VALUES (?,?,?)", (self._repo, number, updated_raw)
            )
            db.execute("COMMIT")
            return item
        except BaseException:
            with contextlib.suppress(sqlite3.Error):
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def _precheck(
        self, db: sqlite3.Connection, idem: str, sender: str
    ) -> str | tuple[str, str] | None:
        if db.execute("SELECT 1 FROM accepted WHERE idempotency_key=?", (idem,)).fetchone():
            return "duplicate"  # NO_ACTION: the same snapshot (S16)
        return self._cap_violation(db, sender, self._clock())

    def _cap_violation(
        self, db: sqlite3.Connection, sender: str, now: float
    ) -> tuple[str, str] | None:
        policy = self._policy

        def count(since: float) -> int:
            row = db.execute(
                "SELECT COUNT(*) FROM accepted WHERE sender=? AND ts>?", (sender, since)
            ).fetchone()
            return int(row[0])

        if count(now - 3600) >= policy.per_sender_per_hour:
            return RULE_CAP_RATE, "sender_hourly_cap"
        if count(now - 86400) >= policy.per_sender_per_day:
            return RULE_CAP_RATE, "sender_daily_cap"
        pending = db.execute("SELECT COUNT(*) FROM accepted WHERE done=0").fetchone()[0]
        if int(pending) >= policy.queue_depth:
            return RULE_CAP_QUEUE, "queue_full"
        return None

    def _store_snapshot(self, snapshot: dict[str, Any]) -> bool:
        """Mode 0600, named by the hash of the whole snapshot's canonical JSON. Written to a
        temporary file, fsynced, then linked into place, so a crash leaves no partial file under
        the final name. An existing file whose bytes differ fails closed (False). The stored
        snapshot never changes after a later edit of the issue."""
        self._snap_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        data = _canonical(snapshot)
        target = self._snap_dir / f"{hashlib.sha256(data).hexdigest()}.json"
        tmp = self._snap_dir / f".tmp-{os.getpid()}-{time.monotonic_ns()}"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.link(tmp, target)
            except FileExistsError:
                return _read_exact(target) == data
            return True
        finally:
            with contextlib.suppress(OSError):
                os.unlink(tmp)


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def _read_exact(path: Path) -> bytes | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as handle:
        return handle.read()
