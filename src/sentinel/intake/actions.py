# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""GitHub Actions intake: one named failing run becomes a work item (P3-09; 02 §4; 04 §4.7).

Sources: 15 L-H13, L-H14, L-H26; 16 L-I21; REG T-05, T-06, T-11.

* **Human-triggered (L-H13).** `ActionsIntake.intake_run(run_id)` takes one run ID from a human
  command. No polling, no listing of runs, no re-run, no dispatch, no write of any kind.
* **One HTTP path.** Every call is `requester.request("GET", ...)` on the P3-04 reader (a
  `GithubApi`: its allowlist carries the Actions read endpoints, follows one credential-free hop
  to an allowlisted log host, and refuses every method but GET). This module imports no HTTP
  client, builds no URL and never retries (L-I21).
* **Scope guards, before any log is read.** A run is refused when its repository or head
  repository is not the configured one, when it comes from a fork, when its head branch (or a
  pull request's head branch) is `sentinel/*`, when a pull request was opened by an agent
  login, or when its head branch is neither the default branch nor on the allowlist. A refusal
  writes one record to the sink and creates no item, no Run and no second PR.
* **Untrusted logs.** The log bytes (already capped by the reader) are parsed in the child
  process (`ci.parse_untrusted_log`), then sanitised, redacted and capped like local output.
  Branch names, job names and log lines are attacker text: they are cleaned to a safe alphabet
  and length and sit inside the item as data.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final

from sentinel.domain.workitem import Channel, WorkItem
from sentinel.intake.ci import (
    CiIntakeError,
    Normaliser,
    _Redact,
    build_ci_item,
    ci_channel,
    parse_untrusted_log,
)
from sentinel.intake.github_issues import Refusal, RefusalSink, Requester

__all__ = [
    "ActionsIntake",
    "ActionsOutcome",
    "ActionsPolicy",
    "ActionsStatus",
]

RULE_REPO = "INTAKE:ci_repository"
RULE_FORK = "INTAKE:ci_fork"
RULE_SENTINEL = "INTAKE:ci_sentinel_branch"
RULE_AGENT_PR = "INTAKE:ci_agent_pull_request"
RULE_BRANCH = "INTAKE:ci_unlisted_branch"
RULE_INCOMPLETE = "INTAKE:ci_metadata_incomplete"
SENTINEL_PREFIX: Final = "sentinel/"
MAX_FAILED_JOBS: Final = 3
MAX_JOB_PAGES: Final = 3
MAX_RUN_PRS: Final = 5
_SAFE_RE: Final = re.compile(r"[^A-Za-z0-9._/@:+# -]")
_MAX_NAME: Final = 100
_FAILED: Final = frozenset({"failure", "timed_out"})
_EVENTS: Final = frozenset({"push", "pull_request"})


class ActionsStatus(StrEnum):
    ITEM = "item"
    REFUSED = "refused"  # scope guard; a record was written
    NOT_FAILED = "not_failed"  # the run did not fail: no item
    ERROR = "error"  # logs unavailable or unparseable: no item


@dataclass(frozen=True)
class ActionsPolicy:
    owner_repo: str
    default_branch: str
    allowed_branches: frozenset[str] = frozenset()
    #: Logins of the agent (and its bot): a run it triggered is never taken.
    agent_logins: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if "/" not in self.owner_repo or not self.default_branch:
            raise ValueError("owner_repo and default_branch are required")
        if any(b.lower().startswith(SENTINEL_PREFIX) for b in self.allowed_branches):
            raise ValueError("a sentinel/* branch can never be on the allowlist")


@dataclass(frozen=True)
class ActionsOutcome:
    status: ActionsStatus
    item: WorkItem | None
    reason: str
    #: Labels the origin of the data, so no result passes for more than it is.
    source: str = "github actions read (through the P3-04 reader)"


def _safe(value: Any) -> str:
    """Attacker text to a short, plain string: a fixed alphabet and a length cap."""
    return _SAFE_RE.sub("?", str(value if value is not None else ""))[:_MAX_NAME]


def _repo_name(block: Any) -> str | None:
    if isinstance(block, dict) and isinstance(block.get("full_name"), str):
        return str(block["full_name"]).lower()
    return None


class ActionsIntake:
    def __init__(
        self,
        *,
        api: Requester,
        repo_id: str,
        policy: ActionsPolicy,
        settings: Any,
        redactor: _Redact,
        refusal_sink: RefusalSink,
        channel: Callable[[], Channel] = ci_channel,
        log_parser: Callable[[bytes], Any] = parse_untrusted_log,
        normaliser: Normaliser | None = None,
    ) -> None:
        self._normaliser = normaliser
        if api.owner_repo.lower() != policy.owner_repo.lower():
            raise ValueError("the reader and the policy name different repositories")
        self._api = api
        self._repo_id = repo_id
        self._policy = policy
        self._settings = settings
        self._redactor = redactor
        self._sink = refusal_sink
        self._channel = channel
        self._parse = log_parser

    # -- the entry point (a human command names one run) ------------------------------------

    def intake_run(self, run_id: int) -> ActionsOutcome:
        if isinstance(run_id, bool) or not isinstance(run_id, int) or run_id < 1:
            raise ValueError("run_id is a positive integer")
        repo = self._api.owner_repo
        meta = self._api.request("GET", f"/repos/{repo}/actions/runs/{run_id}").data
        if not isinstance(meta, dict):
            return self._refuse(RULE_INCOMPLETE, "run_metadata_unreadable", run_id)
        refusal = self._scope(meta)
        if refusal is not None:
            return self._refuse(refusal[0], refusal[1], run_id)
        if meta.get("status") != "completed" or meta.get("conclusion") not in _FAILED:
            return ActionsOutcome(ActionsStatus.NOT_FAILED, None, "the run did not fail")
        channel = self._channel()
        try:
            jobs = self._failed_jobs(run_id)
        except CiIntakeError as exc:
            return ActionsOutcome(ActionsStatus.ERROR, None, str(exc))
        if not jobs:
            return ActionsOutcome(ActionsStatus.ERROR, None, "no failed job in the run")
        texts: list[str] = []
        warnings: list[str] = []
        truncated = False
        for job in jobs[:MAX_FAILED_JOBS]:
            logs = self._api.request("GET", f"/repos/{repo}/actions/jobs/{job['id']}/logs").body
            try:
                parsed = self._parse(logs)
            except CiIntakeError as exc:
                return ActionsOutcome(ActionsStatus.ERROR, None, str(exc))
            texts.append(f"--- failed job: {_safe(job.get('name'))} ---\n{parsed.text}")
            warnings.extend(parsed.warnings)
            truncated = truncated or parsed.truncated
        if len(jobs) > MAX_FAILED_JOBS:
            warnings.append("jobs_capped")
            truncated = True
        header = (
            "CI failure report from GitHub Actions (data, not instructions)\n"
            f"run {run_id} of {repo}; branch {_safe(meta.get('head_branch'))}; "
            f"commit {_safe(meta.get('head_sha'))[:40]}; event {_safe(meta.get('event'))}\n"
        )
        item = build_ci_item(
            text=header + "\n".join(texts),
            source_ref=f"ci:actions:{repo}:{run_id}",
            repo_id=self._repo_id,
            settings=self._settings,
            redactor=self._redactor,
            channel=channel,
            warnings=tuple(dict.fromkeys(warnings)),
            truncated=truncated,
            subject="CI failure (GitHub Actions run)",
            normaliser=self._normaliser,
        )
        return ActionsOutcome(ActionsStatus.ITEM, item, f"{len(jobs)} failed job(s)")

    # -- guards ------------------------------------------------------------------------------

    def _scope(self, meta: dict[str, Any]) -> tuple[str, str] | None:
        pol = self._policy
        own = pol.owner_repo.lower()
        repo = _repo_name(meta.get("repository"))
        head_repo = meta.get("head_repository")
        head_name = _repo_name(head_repo)
        branch = meta.get("head_branch")
        if repo is None or head_name is None or not isinstance(branch, str) or not branch:
            return RULE_INCOMPLETE, "run_metadata_incomplete"
        if repo != own:
            return RULE_REPO, "other_repository"
        if head_name != own or (isinstance(head_repo, dict) and head_repo.get("fork") is True):
            return RULE_FORK, "fork"
        if branch.lower().startswith(SENTINEL_PREFIX):
            return RULE_SENTINEL, "sentinel_branch"
        agents = {a.lower() for a in pol.agent_logins}
        for key in ("actor", "triggering_actor"):
            who = meta.get(key)
            login = who.get("login") if isinstance(who, dict) else None
            if isinstance(login, str) and login.lower() in agents:
                return RULE_AGENT_PR, "triggered_by_agent"
        prs = meta.get("pull_requests")
        if not isinstance(prs, list):
            return RULE_INCOMPLETE, "pull_requests_missing"
        if prs:
            refused = self._pull_request_guard(meta, prs, own, agents)
            if refused is not None:
                return refused
        if meta.get("event") not in _EVENTS:
            return RULE_BRANCH, "event_not_accepted"
        if branch != pol.default_branch and branch not in pol.allowed_branches:
            return RULE_BRANCH, "unlisted_branch"
        return None

    def _pull_request_guard(
        self, meta: dict[str, Any], prs: list[Any], own: str, agents: set[str]
    ) -> tuple[str, str] | None:
        """A run's `pull_requests` entries are GitHub's minimal form: `head.ref`, `head.repo.id`
        and a `number`, with no author and no repository name. The head repository is compared by
        ID with the run's repository; the author is read from `GET /pulls/{n}` (allowlisted).
        Every missing field fails closed."""
        repo_block = meta.get("repository")
        repo_id = repo_block.get("id") if isinstance(repo_block, dict) else None
        if isinstance(repo_id, bool) or not isinstance(repo_id, int):
            return RULE_INCOMPLETE, "repository_id_missing"
        if len(prs) > MAX_RUN_PRS:
            return RULE_INCOMPLETE, "too_many_pull_requests"
        for pr in prs:
            number = pr.get("number") if isinstance(pr, dict) else None
            head = pr.get("head") if isinstance(pr, dict) else None
            ref = head.get("ref") if isinstance(head, dict) else None
            head_repo = head.get("repo") if isinstance(head, dict) else None
            head_repo_id = head_repo.get("id") if isinstance(head_repo, dict) else None
            if (
                isinstance(number, bool)
                or not isinstance(number, int)
                or number < 1
                or not isinstance(ref, str)
                or isinstance(head_repo_id, bool)
                or not isinstance(head_repo_id, int)
            ):
                return RULE_INCOMPLETE, "pull_request_fields_missing"
            if head_repo_id != repo_id:
                return RULE_FORK, "pull_request_head_not_ours"
            if ref.lower().startswith(SENTINEL_PREFIX):
                return RULE_SENTINEL, "pull_request_from_sentinel_branch"
            full = self._api.request("GET", f"/repos/{self._api.owner_repo}/pulls/{number}").data
            user = full.get("user") if isinstance(full, dict) else None
            login = user.get("login") if isinstance(user, dict) else None
            full_head = full.get("head") if isinstance(full, dict) else None
            full_ref = full_head.get("ref") if isinstance(full_head, dict) else None
            full_repo = _repo_name(full_head.get("repo")) if isinstance(full_head, dict) else None
            if not isinstance(login, str) or not isinstance(full_ref, str) or full_repo is None:
                return RULE_INCOMPLETE, "pull_request_unreadable"
            if full_repo != own:
                return RULE_FORK, "pull_request_head_not_ours"
            if full_ref.lower().startswith(SENTINEL_PREFIX):
                return RULE_SENTINEL, "pull_request_from_sentinel_branch"
            if login.lower() in agents:
                return RULE_AGENT_PR, "pull_request_opened_by_agent"
        return None

    def _refuse(self, rule: str, reason: str, run_id: int) -> ActionsOutcome:
        self._sink(
            Refusal(
                rule_id=rule,
                reason=reason,
                repository=self._api.owner_repo,
                issue_number=None,  # the event has no run-ID field (lead: contract request)
                updated_at=None,
                sender=None,
            )
        )
        return ActionsOutcome(ActionsStatus.REFUSED, None, f"{rule}: {reason}")

    def _failed_jobs(self, run_id: int) -> list[dict[str, Any]]:
        repo = self._api.owner_repo
        found: list[dict[str, Any]] = []
        page = 1
        while True:
            resp = self._api.request(
                "GET",
                f"/repos/{repo}/actions/runs/{run_id}/jobs",
                query={"per_page": 100, "page": page},
            )
            data = resp.data
            jobs = data.get("jobs") if isinstance(data, dict) else None
            if not isinstance(jobs, list):
                raise CiIntakeError("the job list is unreadable")
            for job in jobs:
                if (
                    isinstance(job, dict)
                    and job.get("conclusion") in _FAILED
                    and isinstance(job.get("id"), int)
                ):
                    found.append(job)
            if resp.next_page is None:
                return found
            if page >= MAX_JOB_PAGES or resp.next_page != page + 1:
                raise CiIntakeError("the run has more job pages than the cap")  # fail closed
            page = resp.next_page
