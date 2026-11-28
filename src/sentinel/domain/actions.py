# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The vocabulary of gated actions: model tools and code-started actions, with the per-state
allowlist of code-started actions (13 §4 P2-02 "Shared types" row; 13 §2 L28; 03 §6).

Kept in its own module so `policy.py` can type actions without importing `tools`, `sandbox`
or `forge` (which import `policy`).
"""

from __future__ import annotations

from enum import StrEnum
from typing import TypeAlias

from sentinel.domain.run import RunState


class ToolName(StrEnum):
    """Model tools (03 §6)."""

    READ_WORK_ITEM = "read_work_item"
    REPO_LIST = "repo_list"
    REPO_READ = "repo_read"
    REPO_SEARCH = "repo_search"
    GIT_HISTORY = "git_history"
    WRITE_NEW_TEST = "write_new_test"
    EDIT_SOURCE = "edit_source"
    RUN_TESTS = "run_tests"
    FINISH_STATE = "finish_state"


class CodeAction(StrEnum):
    """Actions code starts, never the model (03 §6 code-only operations). The sandbox values
    equal `SandboxAction` minus `run_tests` (a model tool); the forge values equal `ForgeAction`
    (a test asserts both)."""

    V1_RERUN = "v1_rerun"
    V2 = "v2"
    V3_SUITE = "v3_suite"
    V4_LINT = "v4_lint"
    PREPARE_FROM_REVISION = "prepare_from_revision"
    PREPARE_FROM_TREE = "prepare_from_tree"
    RELEASE = "release"
    COMMIT = "commit"
    PUSH_BRANCH = "push_branch"
    OPEN_PR = "open_pr"
    FIND_PR = "find_pr"
    #: Compensation: a human command only, with no caller in Phase 2 (14 L86); in no state.
    DELETE_BRANCH = "delete_branch"
    CLOSE_PR = "close_pr"
    #: Workspace reads: gated, no permit (13 §2 L53; 14 L182).
    WORKSPACE_DIFF = "workspace_diff"
    READ_FILE_AT_TREE = "read_file_at_tree"
    #: Every model call: the gate's kill and budget steps, not POL-01 (13 §2 L28, L36).
    LLM_CALL = "llm.call"
    #: P3-LC (P3-03 request 4): the run manager's admission of a QUEUED run (04 POL-19), so a
    #: wait is a real `policy.decision` QUEUE with rule POL-19 (L27, L62, L63; 15 L-G8). A
    #: decision in the manager, not an effect of a forge or sandbox: no permit.
    ADMIT = "admit"
    #: P3-LC2 (P3-14's request; 15 L-G14; 13 §2 L18; 04 POL-13): write one reply draft, a local
    #: file that is never sent. A local-file effect, so it needs a gate-issued single-use permit
    #: bound to its `ReplyDraftRequest` (`evidence.py`; path and full text in the request hash),
    #: and it matches `LedgerAction.WRITE_REPLY_DRAFT`. Allowed in REPORTING and ENDED (lead
    #: decision L228): the NO_ACTION and NEEDS_INFO stops end without passing through REPORTING,
    #: and they need reply drafts. Two limits hold in both states: the gate's kill check refuses
    #: it while a kill is engaged (POL-18, as for every action), and no draft is written after
    #: the run's `trace.closed` (14 L184: the EventSink refuses every later write, so gate step 1
    #: and the writer's ledger INTENT fail closed).
    WRITE_REPLY_DRAFT = "write_reply_draft"


#: Any action the gate evaluates.
GatedAction: TypeAlias = ToolName | CodeAction

_V = CodeAction

#: Code-started actions allowed per state (13 §4 P2-02 "Shared types": code-started actions have
#: their own per-state allowlist, L28). Anything else is a POL-01 DENY of a code-started action,
#: which is a bug and ends the run ERROR (L28). Sources: 03 §4 guards and §6; 13 §2 L53, L66.
CODE_ACTIONS_BY_STATE: dict[RunState, frozenset[CodeAction]] = {
    # Admission (POL-19) is the one code action of a QUEUED run (P3-LC; 15 L-G8).
    RunState.QUEUED: frozenset({_V.ADMIT}),
    RunState.TRIAGING: frozenset({_V.LLM_CALL}),
    # The worktree, the V1 evidence tree (base + test file) and V1's re-run on it (L66). V1 also
    # reads files at the base tree to check that every symbol the test uses exists there (02 §6;
    # L212). P3-FIX-V4: V4's own lint runs on that evidence tree before the test is frozen, so a
    # test that can never pass V4 never reaches FIXING (no model-supplied argument).
    RunState.REPRODUCING: frozenset(
        {
            _V.PREPARE_FROM_REVISION,
            _V.PREPARE_FROM_TREE,
            _V.V1_RERUN,
            _V.V4_LINT,
            _V.RELEASE,
            _V.WORKSPACE_DIFF,
            _V.READ_FILE_AT_TREE,
            _V.LLM_CALL,
        }
    ),
    # The FIXING -> VERIFYING guard computes the diff from git (03 §4).
    RunState.FIXING: frozenset({_V.WORKSPACE_DIFF, _V.LLM_CALL}),
    # V2-V4 on a worktree built from the evidence tree (L66); V5 and POL-21; V6 reads (L182).
    RunState.VERIFYING: frozenset(
        {
            _V.PREPARE_FROM_TREE,
            _V.V2,
            _V.V3_SUITE,
            _V.V4_LINT,
            _V.RELEASE,
            _V.WORKSPACE_DIFF,
            _V.READ_FILE_AT_TREE,
            _V.LLM_CALL,
        }
    ),
    RunState.PROPOSING: frozenset(
        {_V.WORKSPACE_DIFF, _V.COMMIT, _V.PUSH_BRANCH, _V.OPEN_PR, _V.FIND_PR, _V.RELEASE}
    ),
    # P3-LC2 (L228): a reply draft in REPORTING, and in ENDED for the stops that end without
    # passing through REPORTING; never once the run's trace is closed (14 L184).
    RunState.REPORTING: frozenset({_V.RELEASE, _V.WRITE_REPLY_DRAFT}),
    RunState.ENDED: frozenset({_V.WRITE_REPLY_DRAFT}),
}

#: Actions whose permit is bound to the full new content (13 §2 L19).
WRITE_ACTIONS: frozenset[ToolName] = frozenset({ToolName.WRITE_NEW_TEST, ToolName.EDIT_SOURCE})

#: Actions that need a gate-issued single-use permit (13 §2 L18): the state-changing tools,
#: every sandbox and forge action, and the reply-draft write (P3-LC2). Workspace reads, model
#: calls and admission need none (L53).
PERMIT_ACTIONS: frozenset[GatedAction] = frozenset(
    {ToolName.WRITE_NEW_TEST, ToolName.EDIT_SOURCE, ToolName.RUN_TESTS}
    | (set(CodeAction) - {_V.WORKSPACE_DIFF, _V.READ_FILE_AT_TREE, _V.LLM_CALL, _V.ADMIT})
)
