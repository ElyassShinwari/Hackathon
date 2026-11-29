# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Policy engine v1: evaluates gate step 5 and builds every `PolicyDecision`.

Sources: 03 §3.1, §6; 04 §4.1, §4.2, §4.4; REG §3, §7a P1, D14b; 13 §2 L19, L21, L24, L27, L28,
L32, L57, L62, L63; 14 L133, L159, L160, L189.

- Rules are the pure functions of `rules.py`; the write-policy pack (POL-06...09, P2-06c, L57)
  plugs in through `WritePolicy`, a required constructor argument (no default: without it no
  write can be checked, so no gate can be built).
- `decide()` is the only place a `PolicyDecision` is built. The decision is the most severe rule
  outcome (L62); `counted` and `code_derived_deny` come from the contract's own `pol24_counts`
  and `is_code_derived_deny` (L28), so the engine cannot count differently from the contract.
  `model_supplied` is always copied from the GateRequest, never defaulted (D14b, L27, L28).
- A model-requested DENY whose deciding rules can count (POL-02, 03, 04/05/06, 11) but whose
  request carries no model-supplied value would silently escape the count. Only a gate bug can
  produce it, so `decide()` refuses to build one (`UncountableDenyError`) and the gate ends the
  run ERROR instead.
- P4-01 (guardrails v2): `code_action_rules()` gives POL-13 (the capability rule for
  code-started action kinds, 16 L-I30) and POL-20 (the approval hook, off by default, L-I8) for
  gate step 5 of every code action; `argument_rules()` lists POL-20 for model tools only when it
  is enabled; `proposal_rules()` adds POL-12's full checks 7-9 (one open PR per work item, the
  PR rate limit, protected branches; L-I44, L-I22).
"""

from __future__ import annotations

import threading
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Protocol

from sentinel.domain.actions import ToolName
from sentinel.domain.common import Requester
from sentinel.domain.forge import CommitRequest, ForgeKind, OpenPrRequest
from sentinel.domain.policy import (
    Decision,
    GateRequest,
    GateStage,
    PolicyDecision,
    RuleOutcome,
    is_code_derived_deny,
    most_severe,
    pol24_counts,
)
from sentinel.domain.registry import RepoEntry
from sentinel.domain.tools import EditSourceInput, FactKind, PreparedWrite, RunContext, ToolFact
from sentinel.policy import d14_gate, forge_rules, rules
from sentinel.policy.approval import ApprovalConfig, pol20_approval
from sentinel.policy.no_messages import pol13_capability
from sentinel.policy.write_rules import DEFAULT_LIMITS, ChangeSet, DiffLimits, extra_patterns
from sentinel.policy.write_rules import check_write as pack_check_write

__all__ = [
    "COUNTABLE_IF_MODEL_VALUE",
    "WRITE_RULES_REQUIRED",
    "ChangeSetWritePolicy",
    "PolicyEngine",
    "UncountableDenyError",
    "WriteCheck",
    "WritePolicy",
    "decide",
    "short_reason",
]

#: Rules that count when the denied action carries a model-supplied value (13 §2 L28).
COUNTABLE_IF_MODEL_VALUE: Final = frozenset(
    {"POL-02", "POL-03", "POL-04", "POL-05", "POL-06", "POL-11"}
)
#: The write rules every write is checked against before it lands (REG §7a P1; L32).
WRITE_RULES_REQUIRED: Final = ("POL-06", "POL-07", "POL-08", "POL-09")
_FULL_REASON_MAX: Final = 4000


class UncountableDenyError(RuntimeError):
    """A model-requested DENY by a countable rule with an empty `model_supplied`: a gate bug."""


@dataclass(frozen=True)
class WriteCheck:
    """Everything the write-policy pack gets for one write, at gate step 5 (L19, L159)."""

    ctx: RunContext
    action: ToolName
    #: The normalised worktree-relative path (L24).
    path: str
    prepared: PreparedWrite
    #: The text the new content was built from (`PreparedWrite.pre_image`, L205); None for a new
    #: file. Never logged and never sent to the model.
    pre_image: str | None
    #: For `edit_source`: the replaced and the replacing text; None for `write_new_test`.
    old_text: str | None
    new_text: str | None


class WritePolicy(Protocol):
    """P2-06c's write-policy pack behind one call (13 §2 L57): POL-06, POL-07, POL-08 and POL-09
    on the would-be content of every `write_new_test` and `edit_source`, before it lands and so
    before the next `run_tests` (REG §7a P1; L19, L32). It returns one outcome per rule it
    evaluated, ALLOW included (L27). The lead wires P2-06c's pure functions into it."""

    def check_write(self, check: WriteCheck) -> Sequence[RuleOutcome]: ...

    def record_write(self, check: WriteCheck) -> None:
        """Called by the gate once the checked write has landed (the tool returned OK)."""
        ...


class ChangeSetWritePolicy:
    """The `WritePolicy` over P2-06c's write rules (`policy.write_rules.check_write`, L57).

    One `ChangeSet` per run against the base revision: at gate step 5 the candidate (the change
    set as it would be after this write) is checked; it is kept only once the write has landed,
    as P2-06c's `ChangeSet` asks. The first write to a path records its pre-image
    (`PreparedWrite.pre_image`, L205) as the base. POL-08 counts every changed path (P2-06c's
    strictest default; P2-08 may scope it to the evidence paths later, L66)."""

    def __init__(
        self,
        limits: DiffLimits = DEFAULT_LIMITS,
        *,
        extra_protected: Iterable[str] = (),
        extra_sensitive: Iterable[str] = (),
    ) -> None:
        self._limits = limits
        #: POL-06 and POL-07 additions from the configuration (L24: they only add; P4-01).
        self._extra_protected = extra_patterns(extra_protected)
        self._extra_sensitive = extra_patterns(extra_sensitive)
        self._lock = threading.Lock()
        self._runs: dict[str, ChangeSet] = {}

    @classmethod
    def from_settings(cls, settings: Any) -> ChangeSetWritePolicy:
        """POL-08 limits from `policy.diff_max_files` and `diff_max_changed_lines` (L24), and
        the POL-06 and POL-07 additions `policy.protected_paths_extra` and
        `policy.sensitive_globs_extra` once the lead adds those keys (absent: none)."""
        policy = getattr(settings, "policy", None)
        return cls(
            DiffLimits.from_settings(settings),
            extra_protected=getattr(policy, "protected_paths_extra", ()) or (),
            extra_sensitive=getattr(policy, "sensitive_globs_extra", ()) or (),
        )

    @property
    def extra_protected(self) -> tuple[str, ...]:
        return self._extra_protected

    @property
    def extra_sensitive(self) -> tuple[str, ...]:
        return self._extra_sensitive

    def _candidate(self, check: WriteCheck) -> ChangeSet:
        with self._lock:
            current = self._runs.get(check.ctx.run_id, ChangeSet())
        return current.with_write(
            check.path, pre_image=check.pre_image, new_content=check.prepared.new_content
        )

    def check_write(self, check: WriteCheck) -> Sequence[RuleOutcome]:
        from sentinel.policy.code_patterns import own_top_packages

        # L260: the target repository's own top-level packages, from the run's worktree (None
        # before it exists or when it cannot be listed: every name is then the repository's).
        worktree = check.ctx.worktree
        return pack_check_write(
            self._candidate(check),
            check.path,
            self._limits,
            extra_protected=self._extra_protected,
            extra_sensitive=self._extra_sensitive,
            own_packages=own_top_packages(None if worktree is None else worktree.path),
        )

    def record_write(self, check: WriteCheck) -> None:
        candidate = self._candidate(check)
        with self._lock:
            self._runs[check.ctx.run_id] = candidate

    def change_set(self, run_id: str) -> ChangeSet:
        """The run's tool-made change set (for V5 and POL-21, P2-08)."""
        with self._lock:
            return self._runs.get(run_id, ChangeSet())


def short_reason(decision: Decision, deciding: frozenset[str]) -> str:
    """The one line the model sees: fixed text per rule, never an argument (REG T-13)."""
    if decision is Decision.ALLOW:
        return "allowed"
    for rule_id in sorted(deciding):
        text = rules.SHORT_REASONS.get(rule_id)
        if text is not None:
            return text
    return "refused by policy"


def _full_reason(stage: GateStage, outcomes: Sequence[RuleOutcome], note: str) -> str:
    parts = [f"stage {stage.value}"]
    parts += [f"{o.rule_id} {o.outcome.value}: {o.detail}" for o in outcomes]
    if note:
        parts.append(note)
    text = " | ".join(parts)
    return text if len(text) <= _FULL_REASON_MAX else text[: _FULL_REASON_MAX - 3] + "..."


def decide(
    request: GateRequest,
    stage: GateStage,
    outcomes: Sequence[RuleOutcome],
    note: str = "",
) -> PolicyDecision:
    """Build the decision for `request` from every rule evaluated (L27), most severe first
    (L62). Counting follows the contract's functions exactly (L28)."""
    if not outcomes:
        raise ValueError("a decision needs at least one evaluated rule")
    decision = most_severe(o.outcome for o in outcomes)
    deciding = frozenset(o.rule_id for o in outcomes if o.outcome is decision)
    if (
        decision is Decision.DENY
        and request.requester is Requester.MODEL
        and deciding & COUNTABLE_IF_MODEL_VALUE
        and not request.model_supplied
    ):
        raise UncountableDenyError(
            "a model-requested DENY by a countable rule must carry a model-supplied value (L28)"
        )
    args = (decision, request.requester, request.model_supplied, deciding)
    return PolicyDecision(
        decision=decision,
        stage=stage,
        run_id=request.run_id,
        state=request.state,
        requester=request.requester,
        action=request.action,
        model_supplied=request.model_supplied,
        rules=tuple(outcomes),
        full_reason=_full_reason(stage, outcomes, note),
        short_reason=short_reason(decision, deciding),
        counted=pol24_counts(*args),
        code_derived_deny=is_code_derived_deny(*args),
    )


class PolicyEngine:
    """Step 5 of the gate for model tools and code-started actions (13 §4 P2-06a item 4)."""

    def __init__(
        self,
        *,
        repos: Mapping[str, RepoEntry],
        write_policy: WritePolicy,
        forge_kind: ForgeKind,
        protected_branches: Iterable[str] = (),
        pr_rate_limit: int | None = None,
        approval: ApprovalConfig | None = None,
    ) -> None:
        if write_policy is None:
            raise ValueError("the write-policy pack is a required argument (L57)")
        self._repos = dict(repos)
        self._write_policy = write_policy
        #: The configured forge (`settings.forge.kind`), required with no default (P3-12r M2):
        #: POL-12 refuses a `not_built` V6 on the GitHub forge always (15 L-E11).
        self._forge_kind = ForgeKind(forge_kind)
        #: POL-12 check 9: configured protected branches, added to the default branch (L24:
        #: a configuration can only add). Config key requested from the lead.
        patterns = tuple(protected_branches)
        if any(not isinstance(b, str) or not b.strip() for b in patterns):
            raise ValueError("a protected branch is a non-empty pattern")
        self._protected_branches = frozenset(patterns)
        #: POL-12 check 8: the planning default per forge, or a lower configured value.
        self._pr_rate_limit = forge_rules.pr_rate_limit(self._forge_kind, pr_rate_limit)
        #: POL-20: None or an empty set keeps it off (L-I8); then it is never evaluated.
        if approval is not None and not isinstance(approval, ApprovalConfig):
            raise ValueError("approval takes an ApprovalConfig")
        self._approval = approval

    @property
    def forge_kind(self) -> ForgeKind:
        return self._forge_kind

    @property
    def approval(self) -> ApprovalConfig | None:
        return self._approval

    def approval_rules(self, action: object) -> list[RuleOutcome]:
        """POL-20 for one action kind: nothing when the hook is off (the default, L-I8), so a
        disabled POL-20 is never listed as evaluated; otherwise REQUIRE_APPROVAL for a
        configured kind and ALLOW for the others."""
        found = pol20_approval(action, self._approval)
        return [] if found is None else [found]

    def code_action_rules(
        self, request: GateRequest, prior: Sequence[RuleOutcome] = ()
    ) -> list[RuleOutcome]:
        """Gate step 5 for every code-started action (P4-01): POL-13, the capability rule for
        code-started action kinds (16 L-I30; a DENY is a code defect, the run ends ERROR with
        POL-13 and nothing is counted, L28), then POL-20 when it is enabled (L-I8) and every
        other step-5 outcome (`prior`, which the gate passes last) allows (P4-01r L6). A model
        call never reaches POL-13: an unknown or messaging tool is POL-01's at step 4."""
        if request.requester is not Requester.CODE:
            raise ValueError("code_action_rules is for code-started actions only (L-I30)")
        capability = pol13_capability(request.action)
        outcomes = [capability]
        if capability.outcome is Decision.ALLOW and all(
            o.outcome is Decision.ALLOW for o in prior
        ):
            outcomes.extend(self.approval_rules(request.action))
        return outcomes

    def _pr_facts(self, hooks: Any, run_id: str) -> tuple[forge_rules.PrFacts | None, bool]:
        """POL-12 checks 7 and 8 read the PR facts of the run (L-I44) through the run table's
        `pr_facts(run_id)` hook (`RunTable.pr_facts`, L239): (facts, wired). Wired but raising
        or giving another type is (None, True), which POL-12 refuses (fail closed); no hook
        (test doubles only) is (None, False), "not checked"."""
        source = getattr(hooks, "pr_facts", None)
        if not callable(source):
            return None, False
        try:
            found = source(run_id)
        except Exception:
            return None, True
        return (found if isinstance(found, forge_rules.PrFacts) else None), True

    def path_matchers(self) -> rules.PolicyPathMatchers:
        """The adapter the repo tools take (`tools.base.PathMatchers`, P2-06b; 14 L135): the
        gate's own matchers, with every configured test directory as a test path."""
        return rules.PolicyPathMatchers(entry.test_dir for entry in self._repos.values())

    @staticmethod
    def fact_rules(facts: Iterable[ToolFact]) -> list[RuleOutcome]:
        """The decision for the facts a tool reports (14 L160; L19; L202): only an explicit
        request with a forbidden target is a decision, a DENY of the fact's rule (POL-02 at
        open, POL-03 on a read, POL-04/05/06 on a write), counted per L28 by `decide()`. Every
        other fact (`hunk_withheld`, `rehash_mismatch`, truncation) decides nothing here."""
        return [
            rules.rule_outcome(
                fact.rule_id or "POL-02",
                Decision.DENY,
                f"forbidden target reported by the tool: {fact.path!r}",
            )
            for fact in facts
            if fact.kind is FactKind.FORBIDDEN_TARGET
        ]

    def proposal_rules(
        self,
        request: GateRequest,
        typed: Any,
        hooks: Any,
        *,
        committed_tree: str | None = None,
    ) -> list[RuleOutcome]:
        """Gate step 5 of a forge action (P3-12; 03 §3.1 step 5 "the D14 gate for external
        actions"; 15 L-E10): POL-12 on the typed request, then the binding D14 re-check, POL-14,
        POL-24 and POL-15, from the run table's code-held facts (`hooks`). Facts that cannot be
        read make every rule ERROR: no external action runs (fail closed).

        POL-12 (2) reads the run's recorded evidence through `hooks.evidence(run_id)` on every
        forge action (P3-12r H1); without it, or without evidence for the current diff hash,
        it denies. The current diff hash is the commit's expected tree, the open_pr tree, or for
        a push the tree of this run's gated commit of that commit ID (`committed_tree`, which
        the gate recorded; None: not made through the gate, refused). An open_pr is held to the
        same push rules on every forge kind, because the GitHub forge pushes inside it (P3-04
        N2): its commit must be this run's gated commit of the PR's tree."""
        try:
            run = hooks.run(request.run_id)
            if run.id != request.run_id:
                raise ValueError("the run table returned another run")
        except Exception as exc:
            why = f"run facts unreadable ({type(exc).__name__}): fail closed"
            return [
                rules.rule_outcome(rule_id, Decision.ERROR, why)
                for rule_id in ("POL-12", *d14_gate.D14_RULES)
            ]
        try:
            evidence: tuple[Any, ...] | None = tuple(hooks.evidence(request.run_id))
        except Exception:
            evidence = None  # no hook or an unreadable record: no evidence (fail closed)
        if isinstance(typed, OpenPrRequest):
            diff_hash: str | None = typed.tree_id
        elif isinstance(typed, CommitRequest):
            diff_hash = typed.expected_tree
        else:
            diff_hash = committed_tree
        entry = self._repos.get(run.repo_id)
        pr_facts, pr_wired = self._pr_facts(hooks, request.run_id)
        facts = forge_rules.ForgeFacts(
            state=run.state,
            action=request.action,  # type: ignore[arg-type]
            run_id=run.id,
            work_item_id=run.work_item_id,
            repo_id=run.repo_id,
            default_branch=None if entry is None else entry.default_branch,
            forge_kind=self._forge_kind,
            evidence=evidence,
            diff_hash=diff_hash,
            committed_tree=committed_tree,
            protected_branches=self._protected_branches,
            pr_facts=pr_facts,
            pr_facts_wired=pr_wired,
            pr_rate_limit=self._pr_rate_limit,
        )
        outcomes = [forge_rules.pol12_forge(facts, typed)]
        if run.state is not request.state:
            outcomes.append(
                rules.rule_outcome(
                    "POL-12", Decision.DENY, "(1) the run table's state differs from the request"
                )
            )
        try:
            outcomes += d14_gate.d14_outcomes(d14_gate.d14_facts_from_hooks(hooks, request.run_id))
        except Exception as exc:
            why = f"D14 facts unreadable ({type(exc).__name__}): fail closed"
            outcomes += [rules.rule_outcome(r, Decision.ERROR, why) for r in d14_gate.D14_RULES]
        return outcomes

    def test_dir(self, repo_id: str) -> str:
        """The repository's configured test directory (04 POL-04; 03 §11). An unknown
        repository is a wiring bug: refused, never defaulted."""
        try:
            return self._repos[repo_id].test_dir
        except KeyError:
            raise ValueError(f"unknown repository {repo_id!r}") from None

    # --- model tool calls ------------------------------------------------------------------

    def argument_rules(
        self, ctx: RunContext, tool: ToolName, arguments: Mapping[str, Any]
    ) -> list[RuleOutcome]:
        """POL-11 on the raw arguments, then POL-02, POL-03, POL-04 and POL-05 on every path the
        call names, from the raw values, so a malformed call cannot dodge a path rule."""
        outcomes = [rules.pol11_model_arguments(ctx.state, tool, arguments)]
        test_dir = self.test_dir(ctx.repo_id)
        for field, path in _named_paths(tool, arguments):
            outcomes.append(rules.pol02_path(path, field))
            outcomes.append(rules.pol03_secret_path(path, field))
        path = arguments.get("path")
        if isinstance(path, str):
            if tool is ToolName.WRITE_NEW_TEST:
                outcomes.append(rules.pol04_new_test_target(path, test_dir))
            elif tool is ToolName.EDIT_SOURCE:
                outcomes.append(rules.pol04_edit_target(path, test_dir))
                outcomes.append(rules.pol05_edit_target(path, test_dir))
        if tool not in (ToolName.WRITE_NEW_TEST, ToolName.EDIT_SOURCE) and all(
            o.outcome is Decision.ALLOW for o in outcomes
        ):
            # P4-01r L6: REQUIRE_APPROVAL outranks DENY (L62), so POL-20 is evaluated only
            # when the other rules allow; a forbidden argument is decided and counted first.
            # A write tool gets POL-20 after its write rules (`write_rules`, re-check RL6).
            outcomes.extend(self.approval_rules(tool))
        return outcomes

    def write_rules(
        self,
        ctx: RunContext,
        tool: ToolName,
        args: Any,
        prepared: PreparedWrite,
        *,
        created_by_run: bool,
    ) -> tuple[list[RuleOutcome], WriteCheck]:
        """The would-be content rules of a write (L19): POL-04's prepared part (REG Q7;
        14 L133), POL-05's skip markers, then the write-policy pack (POL-06...09). The
        pre-image is the text `prepare` built the content from (L205); the gate has checked it
        against its hash. It is never logged and never sent to the model."""
        norm = rules.normalise_path(prepared.path) or prepared.path
        old_text = new_text = None
        if tool is ToolName.EDIT_SOURCE and isinstance(args, EditSourceInput):
            old_text, new_text = args.old_text, args.new_text
        outcomes = [
            rules.pol04_prepared_write(tool, norm, prepared.pre_image_sha256, created_by_run),
            rules.pol05_skip_markers(prepared.new_content, prepared.pre_image, path=norm),
        ]
        check = WriteCheck(
            ctx=ctx,
            action=tool,
            path=norm,
            prepared=prepared,
            pre_image=prepared.pre_image,
            old_text=old_text,
            new_text=new_text,
        )
        outcomes.extend(self._write_pack(check))
        if all(o.outcome is Decision.ALLOW for o in outcomes):
            # Re-check RL6: POL-20 last, so a counted write DENY is never hidden by it.
            outcomes.extend(self.approval_rules(tool))
        return outcomes, check

    def record_write(self, check: WriteCheck) -> None:
        """Forward a landed write to the write policy (the gate calls it after the tool's OK)."""
        self._write_policy.record_write(check)

    def _write_pack(self, check: WriteCheck) -> list[RuleOutcome]:
        """Call the pack; fail closed. A rule the pack did not evaluate, or a pack that raises,
        is an ERROR for that rule: never an ALLOW by omission (03 §1 principle 7)."""
        try:
            returned = list(self._write_policy.check_write(check))
        except Exception as exc:  # fail closed on any pack failure
            return [
                rules.rule_outcome(
                    rule_id, Decision.ERROR, f"write-policy pack failed: {type(exc).__name__}"
                )
                for rule_id in WRITE_RULES_REQUIRED
            ]
        outcomes = [o for o in returned if isinstance(o, RuleOutcome)]
        if len(outcomes) != len(returned):
            outcomes.append(
                rules.rule_outcome(
                    "POL-09", Decision.ERROR, "write-policy pack returned a non-outcome"
                )
            )
        seen = {o.rule_id for o in outcomes}
        for rule_id in WRITE_RULES_REQUIRED:
            if rule_id not in seen:
                outcomes.append(
                    rules.rule_outcome(
                        rule_id, Decision.ERROR, "write rule not evaluated (fail closed)"
                    )
                )
        return outcomes


def _named_paths(tool: ToolName, arguments: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Every worktree path a model call names, for POL-02 and POL-03: the `path` argument of
    the file tools and the file part of each `run_tests` node ID."""
    found: list[tuple[str, str]] = []
    path = arguments.get("path")
    if isinstance(path, str) and tool in rules.FILE_TOOLS:
        found.append(("path", path))
    if tool is ToolName.RUN_TESTS:
        node_ids = arguments.get("node_ids")
        if isinstance(node_ids, (list, tuple)):
            for node_id in node_ids:
                if isinstance(node_id, str):
                    found.append(("node_ids", node_id.split("::", 1)[0]))
    return found
