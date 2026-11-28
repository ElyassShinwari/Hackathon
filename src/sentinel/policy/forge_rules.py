# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""POL-12, minimal: the forge rules checked at gate step 5 of every forge action (04 POL-12;
06 P3-12; P3-12 brief item 5; 15 L-E11, L-E12). The full version is P4-01's.

The six checks, for `commit`, `push_branch` and `open_pr`:
1. PROPOSING only (gate step 4's POL-01 refuses a forge action in any other state first; this
   check is the second layer);
2. V1-V6 evidence for the current `diff_hash`: V2-V6 carry that hash, V1's `test_file_hash` is
   V2's (V2 ran that test file on the diff tree), and V6 passed. A `not_built` V6 is refused on
   the GitHub forge always, and on the local forge from the merge of P3-06a's removal of the
   orchestrator's `not_built` record (`LOCAL_V6_NOT_BUILT_ACCEPTED`, L-E11);
3. the branch is exactly `sentinel/<this work item's ULID>`;
4. the target is the allowlisted repository the run is bound to, its trusted `repo_id` (15 L-F5,
   L-G28), and the request belongs to this run and work item;
5. never the default branch;
6. never force-push, never merge: the contract has neither capability, and a request of any
   other shape is refused.

A POL-12 DENY counts toward POL-24 whenever it denies (13 §2 L28; `pol24_counts`), and the gate
raises its `flag.raised`. When the same decision also holds a D14 ESCALATE or an ERROR, that
outcome wins (L62) and the decision is not a DENY, so nothing is counted: the run ends at once
anyway (P3-12r L4, documented). In PROPOSING the action does not run and the run ends ERROR with the
rule ID, or ESCALATED POL-24 when it is the third counted DENY (15 L-E12; the orchestrator's
existing code path). Details carry IDs and hashes only.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final

from sentinel.domain.actions import CodeAction
from sentinel.domain.common import branch_name, is_ulid
from sentinel.domain.evidence import Evidence, EvidenceKind, EvidenceStatus
from sentinel.domain.forge import CommitRequest, ForgeKind, OpenPrRequest, PushRequest
from sentinel.domain.policy import Decision, RuleOutcome
from sentinel.domain.run import RunState
from sentinel.policy.rules import rule_outcome

__all__ = [
    "FORGE_EFFECT_ACTIONS",
    "LOCAL_V6_NOT_BUILT_ACCEPTED",
    "ForgeFacts",
    "evidence_problem",
    "pol12_forge",
]

#: The forge actions with an effect that POL-12 governs (03 §9; 04 POL-12). `find_pr` is a read
#: of the forge's own record; compensation is human-only and in no state (14 L86).
FORGE_EFFECT_ACTIONS: Final = frozenset(
    {CodeAction.COMMIT, CodeAction.PUSH_BRANCH, CodeAction.OPEN_PR}
)

#: 15 L-E11: the local forge may still take the Phase 2 `v6: not_built` record until P3-06a's
#: removal of the orchestrator's record merges; P3-06a sets this to False in the same change.
#: The GitHub forge never takes it.
LOCAL_V6_NOT_BUILT_ACCEPTED: Final = True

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
    local_not_built_accepted: bool = LOCAL_V6_NOT_BUILT_ACCEPTED,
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
    if v6.status is EvidenceStatus.NOT_BUILT:
        if forge_kind is ForgeKind.LOCAL and local_not_built_accepted:
            return None
        return f"a not_built V6 record is refused on the {forge_kind.value} forge (L-E11)"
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
    if problems:
        return rule_outcome("POL-12", Decision.DENY, "; ".join(problems))
    detail = (
        f"{facts.action.value} on {facts.repo_id} ({facts.forge_kind.value} forge): PROPOSING, "
        f"V1-V6 recorded for diff {facts.diff_hash}, this run's work item and repository, "
        f"sentinel/<ULID> branch, not the default branch, no force-push or merge"
    )
    return rule_outcome("POL-12", Decision.ALLOW, detail)


def _same_evidence(carried: Sequence[Evidence], recorded: Sequence[Evidence]) -> bool:
    """The PR carries exactly the latest recorded record of each kind (H1 item 4)."""
    latest = _latest(recorded)
    by_kind = _latest(carried)
    if len(by_kind) != len(carried) or set(by_kind) != set(latest):
        return False
    return all(by_kind[kind] == latest[kind] for kind in by_kind)
