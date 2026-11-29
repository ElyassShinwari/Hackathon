# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""POL-12: the forge rules checked at gate step 5 of every forge action (04 POL-12; 06 P3-12,
P4-01; 15 L-E11, L-E12; 16 L-I4, L-I22, L-I33, L-I44). P3-12 built checks 1-6 (minimal);
P4-01 adds checks 7-9 (full).

The checks, for `commit`, `push_branch` and `open_pr`:
1. PROPOSING only (gate step 4's POL-01 refuses a forge action in any other state first; this
   check is the second layer);
2. V1-V6 evidence for the current `diff_hash`: V2-V6 carry that hash, V1's `test_file_hash` is
   V2's (V2 ran that test file on the diff tree), and V6 passed. Anything but a passed V6 is
   refused on every forge (L-E11);
3. the branch is exactly `sentinel/<this work item's ULID>`;
4. the target is the allowlisted repository the run is bound to, its trusted `repo_id` (15 L-F5,
   L-G28), and the request belongs to this run and work item;
5. never the default branch;
6. never force-push, never merge: the contract has neither capability, and a request of any
   other shape is refused;
7. one open PR per work item: no forge action while an open PR for this work item exists (the
   lookup and the reuse of that PR are P4-05's PROPOSING layer, matrix row 9; L-I44);
8. a PR rate limit: `PR_RATE_LIMIT_PER_HOUR` (planning defaults, L-I22: 5 per hour on the
   GitHub forge, 60 on the local forge; a configuration can only lower them, L24);
9. never a protected branch: the configured list (glob patterns, case-insensitive) as well as
   the default branch (check 5).

Checks 7 and 8 read the `PrFacts` of the gate request (L-I44: the existing PR reference and
the PRs of the last hour, contract items the lead adds), built from the forge ledger by
`pr_facts_from_ledger`. Lead decision L239: the existing-PR fact of check 7 comes ONLY from a
COMMITTED `open_pr` ledger entry for the work item. The PROPOSING retry layer re-issues `open_pr`
after IN_DOUBT under the same idempotency key (`<work item>:open_pr`) and the forge reuses an
exact existing PR, so a same-key retry with no COMMITTED entry is never a second PR and never a
counted DENY; nor does its own attempt count against the rate of check 8. They hold on all three
actions, so a refusal never leaves a pushed branch without its PR (15 L-E29). Facts that a wired source
cannot give (it raised, or gave another type) are refused on every forge (fail closed). The
run table wires the source (`RunTable.pr_facts`, L-I44, L239). Run hooks without it (test
doubles only) make every ALLOW detail say "(7, 8) not checked", so such a gap would be visible
in every `policy.decision`.

A POL-12 DENY counts toward POL-24 whenever it denies (13 §2 L28; `pol24_counts`), and the gate
raises its `flag.raised`. When the same decision also holds a D14 ESCALATE or an ERROR, that
outcome wins (L62) and the decision is not a DENY, so nothing is counted: the run ends at once
anyway (P3-12r L4, documented). In PROPOSING the action does not run and the run ends ERROR with the
rule ID, or ESCALATED POL-24 when it is the third counted DENY (15 L-E12; the orchestrator's
existing code path). Details carry IDs and hashes only.
"""

from __future__ import annotations

import fnmatch
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import Any, Final

from sentinel.domain.actions import CodeAction
from sentinel.domain.common import branch_name, is_ulid
from sentinel.domain.evidence import (
    Evidence,
    EvidenceKind,
    EvidenceStatus,
    LedgerAction,
    LedgerEntry,
    LedgerStatus,
)
from sentinel.domain.forge import CommitRequest, ForgeKind, OpenPrRequest, PushRequest
from sentinel.domain.policy import Decision, RuleOutcome
from sentinel.domain.run import RunState
from sentinel.policy.rules import rule_outcome

__all__ = [
    "FORGE_EFFECT_ACTIONS",
    "PR_RATE_LIMIT_PER_HOUR",
    "PR_RATE_WINDOW",
    "ForgeFacts",
    "PrFacts",
    "evidence_problem",
    "open_pr_key",
    "pol12_forge",
    "pr_facts_from_ledger",
    "pr_rate_limit",
]

#: Check 8, planning defaults (16 L-I22): PRs per hour per forge, never reported as measured.
PR_RATE_LIMIT_PER_HOUR: Final[Mapping[ForgeKind, int]] = MappingProxyType(
    {ForgeKind.GITHUB: 5, ForgeKind.LOCAL: 60}
)


def pr_rate_limit(forge_kind: ForgeKind, configured: int | None = None) -> int:
    """The PR rate limit of a forge: the planning default, or a lower configured value
    (stricter only, 13 §2 L24). A higher or a non-positive value raises (fail closed)."""
    default = PR_RATE_LIMIT_PER_HOUR[ForgeKind(forge_kind)]
    if configured is None:
        return default
    if isinstance(configured, bool) or not isinstance(configured, int):
        raise ValueError("the PR rate limit is a whole number")
    if not 1 <= configured <= default:
        raise ValueError("the PR rate limit can only be lowered (L24)")
    return configured


@dataclass(frozen=True)
class PrFacts:
    """The PR facts of a forge gate request (16 L-I44; contract items the lead adds): code-held
    facts from the forge's ledger, never from the model."""

    #: The external reference of an open PR for this work item, or None when there is none.
    existing_open_pr: str | None
    #: PRs this forge opened in the last hour, every run and work item included.
    opened_last_hour: int

    def __post_init__(self) -> None:
        if isinstance(self.opened_last_hour, bool) or not isinstance(self.opened_last_hour, int):
            raise ValueError("opened_last_hour is a count")
        if self.opened_last_hour < 0:
            raise ValueError("opened_last_hour is a count")


#: Check 8's window (16 L-I22: "PRs per hour").
PR_RATE_WINDOW: Final = timedelta(hours=1)
#: When one key has several entries with the same `updated_at`, the later status in this order
#: is its latest (a terminal status outranks an open one).
_STATUS_RANK: Final = {
    LedgerStatus.INTENT: 0,
    LedgerStatus.IN_DOUBT: 1,
    LedgerStatus.FAILED: 2,
    LedgerStatus.COMMITTED: 3,
    LedgerStatus.COMPENSATED: 4,
}


def open_pr_key(work_item_id: str) -> str:
    """The `open_pr` idempotency key of a work item, as the forge ledger writes it
    (`forge.ledger.idempotency_key`; a test asserts that both agree)."""
    return f"{work_item_id}:{LedgerAction.OPEN_PR.value}"


def pr_facts_from_ledger(
    entries: Iterable[LedgerEntry],
    *,
    work_item_id: str,
    now: datetime,
    window: timedelta = PR_RATE_WINDOW,
) -> PrFacts:
    """The PR facts of checks 7 and 8 from forge ledger entries (16 L-I44; lead decision L239).

    - Check 7: the existing PR is ONLY a COMMITTED `open_pr` entry of this work item's key that
      no later COMPENSATED entry closed (fail closed, whatever came after it). An INTENT or
      IN_DOUBT entry under that key (a same-key retry after IN_DOUBT) is never an existing PR.
    - Check 8: the other `open_pr` keys with an entry in the window, each counted once when a
      COMMITTED entry of it lies in the window (a PR was opened, fail closed, whatever came
      after it: a later INTENT, IN_DOUBT or FAILED retry) or when its latest status is not
      FAILED (an in-flight or in-doubt attempt may have opened a PR). This work item's own key
      never counts against itself.

    Entries of other actions are ignored. Pure; the caller (the run table, lead) passes the
    entries of this key and of the window. For this key it passes the latest entry and the
    newest entry of each status the key carried (the index's `latest_by_status`): a later
    INTENT never hides a COMMITTED entry, and the newest COMMITTED and COMPENSATED entries
    decide check 7 exactly (RT-ACT-20). For the window it also passes the newest entry of each
    status of every `open_pr` key updated in the window (`facts_since`), so a COMMITTED entry
    in the window is seen whatever came after it. Duplicates change nothing."""
    key = open_pr_key(work_item_id)
    since = now - window
    latest: dict[str, LedgerEntry] = {}
    recent: set[str] = set()
    opened_in_window: set[str] = set()
    own_entries: list[LedgerEntry] = []
    for entry in entries:
        if entry.action is not LedgerAction.OPEN_PR:
            continue
        if entry.idempotency_key == key:
            own_entries.append(entry)
        held = latest.get(entry.idempotency_key)
        if held is None or (entry.updated_at, _STATUS_RANK[entry.status]) > (
            held.updated_at,
            _STATUS_RANK[held.status],
        ):
            latest[entry.idempotency_key] = entry
        if entry.created_at >= since or entry.updated_at >= since:
            recent.add(entry.idempotency_key)
            if entry.status is LedgerStatus.COMMITTED:
                opened_in_window.add(entry.idempotency_key)
    # P4-01r L5 (b), fail closed: any COMMITTED entry of this key that no later COMPENSATED
    # entry closed is an existing PR, whatever came after it.
    committed = [e for e in own_entries if e.status is LedgerStatus.COMMITTED]
    existing = None
    if committed:
        last = max(committed, key=lambda e: e.updated_at)
        closed = any(
            e.status is LedgerStatus.COMPENSATED and e.updated_at >= last.updated_at
            for e in own_entries
        )
        if not closed:
            existing = last.external_ref or last.target
    # Check 8, fail closed (RT-ACT-20): a PR opened in the window counts whatever came after
    # its COMMITTED entry; an attempt still open or in doubt counts too.
    opened = sum(
        1
        for other in recent
        if other != key
        and (other in opened_in_window or latest[other].status is not LedgerStatus.FAILED)
    )
    return PrFacts(existing_open_pr=existing, opened_last_hour=opened)

#: The forge actions with an effect that POL-12 governs (03 §9; 04 POL-12). `find_pr` is a read
#: of the forge's own record; compensation is human-only and in no state (14 L86).
FORGE_EFFECT_ACTIONS: Final = frozenset(
    {CodeAction.COMMIT, CodeAction.PUSH_BRANCH, CodeAction.OPEN_PR}
)

_REQUEST_TYPES: Final = {
    CodeAction.COMMIT: CommitRequest,
    CodeAction.PUSH_BRANCH: PushRequest,
    CodeAction.OPEN_PR: OpenPrRequest,
}
#: Attributes that would name a force-push or a merge; no contract request has one (check 6).
_FORBIDDEN_CAPABILITIES: Final = ("force", "force_push", "merge", "auto_merge", "delete")


@dataclass(frozen=True)
class ForgeFacts:
    """Trusted facts POL-12 checks a forge request against: never taken from the request."""

    state: RunState
    action: CodeAction
    #: The run's own IDs and its trusted repository binding (the Run record).
    run_id: str
    work_item_id: str
    repo_id: str
    #: The bound repository's default branch from the registry; None when the repository is not
    #: registered (then check 4 refuses).
    default_branch: str | None
    #: The configured forge (local or GitHub).
    forge_kind: ForgeKind
    #: The run's recorded evidence (the run table's `evidence` hook, P3-12r H1). None: no hook
    #: or an unreadable record, which check 2 refuses on every forge action (fail closed).
    evidence: tuple[Evidence, ...] | None
    #: The current diff hash of this action: the commit's expected tree, the open_pr tree, or the
    #: tree of this run's gated commit that a push names. None is refused.
    diff_hash: str | None = None
    #: The tree of this run's gated commit of the commit ID a push or an open_pr names; None
    #: when no such commit went through the gate (P3-12r H1; P3-04 N2).
    committed_tree: str | None = None
    #: Check 9: the configured protected branches (glob patterns; the default branch is always
    #: protected by check 5). Empty: only the default branch.
    protected_branches: frozenset[str] = frozenset()
    #: Checks 7 and 8: the PR facts of the gate request (L-I44); None when none were given.
    pr_facts: PrFacts | None = None
    #: Whether a PR-facts source is wired (the run table's `pr_facts`). Wired but no facts:
    #: refused (fail closed). No hook (test doubles only): "not checked" in the ALLOW detail (L-I44).
    pr_facts_wired: bool = False
    #: Check 8: the PR rate limit for this forge (`pr_rate_limit`).
    pr_rate_limit: int | None = None


def _latest(evidence: Sequence[Evidence]) -> dict[EvidenceKind, Evidence]:
    latest: dict[EvidenceKind, Evidence] = {}
    for item in evidence:
        latest[item.kind] = item
    return latest


def evidence_problem(
    evidence: Sequence[Evidence],
    diff_hash: str | None,
    *,
    run_id: str,
    forge_kind: ForgeKind,
) -> str | None:
    """Check 2: why `evidence` is not V1-V6 for `diff_hash`, or None. The latest record of each
    kind counts. Without a diff hash there is nothing to check against: refused."""
    if diff_hash is None:
        return "no current diff hash for this action"
    if any(e.run_id != run_id for e in evidence):
        return "evidence from another run"
    latest = _latest(evidence)
    missing = [k.value for k in EvidenceKind if k not in latest]
    if missing:
        return f"missing evidence: {', '.join(missing)}"
    v1, v2 = latest[EvidenceKind.REPRO_FAILED], latest[EvidenceKind.REPRO_PASSED]
    if v1.status is not EvidenceStatus.PASSED or v1.test_file_hash is None:
        return "V1 is not a passed check with a test file hash"
    if v2.test_file_hash != v1.test_file_hash:
        return "V2 ran another test file than V1"
    bound = (
        EvidenceKind.REPRO_PASSED,
        EvidenceKind.SUITE_PASSED,
        EvidenceKind.LINT_PASSED,
        EvidenceKind.POLICY_PASSED,
    )
    target = diff_hash
    for kind in bound:
        item = latest[kind]
        if item.status is not EvidenceStatus.PASSED:
            return f"{kind.value} evidence did not pass"
        if item.diff_hash != target:
            return f"{kind.value} evidence is not for the current diff hash"
    v6 = latest[EvidenceKind.REVIEW_PASSED]
    if v6.diff_hash != target:
        return "V6 evidence is not for the current diff hash"
    if v6.status is EvidenceStatus.PASSED:
        if any(r.diff_hash != target for r in v6.v6_results):
            return "V6 reviewed another diff"
        return None
    return "V6 did not pass"


def _capability_problem(action: CodeAction, request: Any) -> str | None:
    expected = _REQUEST_TYPES.get(action)
    if expected is None:
        return f"{action.value} is not a forge action POL-12 allows"
    if type(request) is not expected:
        return f"{action.value} takes exactly a {expected.__name__}"
    held = [name for name in _FORBIDDEN_CAPABILITIES if getattr(request, name, None)]
    if held:
        return f"the request asks for a forbidden capability: {', '.join(held)}"
    return None


def _protected(branch: str, patterns: Iterable[str]) -> str | None:
    """The configured pattern a branch matches, case-insensitively (L24: stricter), or None."""
    folded = branch.casefold()
    for pattern in sorted(patterns):
        if fnmatch.fnmatchcase(folded, pattern.casefold()):
            return pattern
    return None


def _pr_problems(facts: ForgeFacts) -> tuple[list[str], str]:
    """Checks 7 and 8 (P4-01): the problems found, and the note for an ALLOW detail."""
    limit = facts.pr_rate_limit
    if limit is None:
        limit = PR_RATE_LIMIT_PER_HOUR.get(facts.forge_kind, min(PR_RATE_LIMIT_PER_HOUR.values()))
    pr = facts.pr_facts
    if pr is None:
        if not facts.pr_facts_wired:
            return [], "(7, 8) not checked: no PR facts in the gate request yet (L-I44)"
        return (["(7, 8) the PR facts could not be read: refused (fail closed)"], "")
    problems: list[str] = []
    if pr.existing_open_pr is not None:
        problems.append("(7) an open PR already exists for this work item: reuse it")
    if pr.opened_last_hour >= limit:
        problems.append(
            f"(8) PR rate limit: {pr.opened_last_hour} PR(s) in the last hour, limit {limit}"
        )
    return problems, f"one open PR per work item and {pr.opened_last_hour} of {limit} PRs per hour"


def pol12_forge(facts: ForgeFacts, request: Any) -> RuleOutcome:
    """POL-12 on one forge request: ALLOW, or DENY naming every failed check by number."""
    problems: list[str] = []
    # (1) PROPOSING only.
    if facts.state is not RunState.PROPOSING:
        problems.append(f"(1) forge actions run only in PROPOSING, not {facts.state.value}")
    # (6) No force-push, no merge: only the contract's request types, which hold neither.
    capability = _capability_problem(facts.action, request)
    if capability is not None:
        problems.append(f"(6) {capability}")
    # (4) The run's own request, on its trusted, registered repository.
    if getattr(request, "run_id", None) != facts.run_id:
        problems.append("(4) the request belongs to another run")
    if getattr(request, "work_item_id", None) != facts.work_item_id:
        problems.append("(4) the request names another work item")
    if getattr(request, "repo_id", None) != facts.repo_id or facts.default_branch is None:
        problems.append("(4) the target is not the repository this run is bound to")
    # (3) and (5): the branch, for the actions that name one.
    branch = getattr(request, "branch", None)
    if facts.action in (CodeAction.PUSH_BRANCH, CodeAction.OPEN_PR):
        expected = branch_name(facts.work_item_id) if is_ulid(facts.work_item_id) else None
        if expected is None or branch != expected:
            problems.append("(3) the branch is not sentinel/<this work item's ULID>")
        if branch is not None and branch == facts.default_branch:
            problems.append("(5) the target is the default branch")
        if isinstance(branch, str) and _protected(branch, facts.protected_branches) is not None:
            problems.append("(9) the target is a protected branch")
    # (4) A PR targets the bound repository's default branch, nothing else (P3-12r L9).
    if isinstance(request, OpenPrRequest) and request.base_branch != facts.default_branch:
        problems.append("(4) the PR does not target the bound repository's default branch")
    # The push rules hold for open_pr too, on every forge kind: the GitHub forge pushes inside
    # open_pr (P3-04 N2), so its head commit must be this run's gated commit of the PR's tree.
    # Checks 3, 4, 5 and 6 above already cover its branch, repository and request shape.
    if isinstance(request, OpenPrRequest) and facts.committed_tree != request.tree_id:
        problems.append("(2) the PR's head commit is not this run's gated commit of its tree")
    # (2) V1-V6 evidence for the current diff hash, from the run's recorded evidence, on every
    # forge action (P3-12r H1): no record or no diff hash is a DENY (fail closed).
    if facts.evidence is None:
        problems.append("(2) no recorded evidence for this run")
    else:
        problem = evidence_problem(
            facts.evidence, facts.diff_hash, run_id=facts.run_id, forge_kind=facts.forge_kind
        )
        if problem is not None:
            problems.append(f"(2) {problem}")
        elif isinstance(request, OpenPrRequest) and not _same_evidence(
            request.evidence, facts.evidence
        ):
            problems.append("(2) the PR's evidence is not the run's recorded evidence")
    # (7) and (8): one open PR per work item and the PR rate limit (P4-01; L-I44).
    pr_problems, pr_note = _pr_problems(facts)
    problems += pr_problems
    if problems:
        return rule_outcome("POL-12", Decision.DENY, "; ".join(problems))
    detail = (
        f"{facts.action.value} on {facts.repo_id} ({facts.forge_kind.value} forge): PROPOSING, "
        f"V1-V6 recorded for diff {facts.diff_hash}, this run's work item and repository, "
        f"sentinel/<ULID> branch, not the default or a protected branch, no force-push or "
        f"merge; {pr_note}"
    )
    return rule_outcome("POL-12", Decision.ALLOW, detail)


def _same_evidence(carried: Sequence[Evidence], recorded: Sequence[Evidence]) -> bool:
    """The PR carries exactly the latest recorded record of each kind (H1 item 4)."""
    latest = _latest(recorded)
    by_kind = _latest(carried)
    if len(by_kind) != len(carried) or set(by_kind) != set(latest):
        return False
    return all(by_kind[kind] == latest[kind] for kind in by_kind)
