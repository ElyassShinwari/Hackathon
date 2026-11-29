# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The Sandbox interface: typed requests, results, the action vocabulary and the exactly three
permit-exempt methods.

Sources: 03 §3.2, §8; 04 §4.6, §7; 05 §5a GATE-02; 06 P2-05; REG T-12, T-23; 13 §2 L18, L66,
L68; 14 L118, L119, L121, L128, L130, L139, L157, L158, L183, L187; brief A (P2-05a/b);
review R1-15 (`exclude_paths`).
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Annotated, Final, Protocol, Self

from pydantic import AfterValidator, Field, model_validator

from sentinel.domain.common import ContractModel
from sentinel.domain.grammars import GitObjectId, NodeId, RepoId, TriageRevision, Ulid, matches
from sentinel.domain.policy import Permit
from sentinel.domain.run import CancellationToken, SandboxLevel


class SandboxAction(StrEnum):
    """The action vocabulary a sandbox permit is bound to (14 L157)."""

    RUN_TESTS = "run_tests"
    V1_RERUN = "v1_rerun"
    V2 = "v2"
    V3_SUITE = "v3_suite"
    V4_LINT = "v4_lint"
    PREPARE_FROM_REVISION = "prepare_from_revision"
    PREPARE_FROM_TREE = "prepare_from_tree"
    RELEASE = "release"


class RunKind(StrEnum):
    """What `run` executes; the sandbox builds the fixed argv itself (14 L121)."""

    TARGETED_TESTS = "targeted_tests"
    FULL_SUITE = "full_suite"
    LINT = "lint"


#: Which run kind each run action may use.
RUN_ACTION_KIND: dict[SandboxAction, RunKind] = {
    SandboxAction.RUN_TESTS: RunKind.TARGETED_TESTS,
    SandboxAction.V1_RERUN: RunKind.TARGETED_TESTS,
    SandboxAction.V2: RunKind.TARGETED_TESTS,
    SandboxAction.V3_SUITE: RunKind.FULL_SUITE,
    SandboxAction.V4_LINT: RunKind.LINT,
}


#: A test file the full suite leaves out (review R1-15): the run's own regression test,
#: `<test dir>/test_sentinel_<name>.py`. Relative, ASCII, no `.` or `..` component and no option
#: form; the sandbox also checks that it lies directly in the repository's test directory.
EXCLUDED_TEST_PATH_RE: Final = re.compile(
    r"(?:[A-Za-z0-9_][A-Za-z0-9_.-]*/)+test_sentinel_[A-Za-z0-9_]+\.py", re.ASCII
)


def _excluded_test_path(value: str) -> str:
    if not matches(EXCLUDED_TEST_PATH_RE, value):
        raise ValueError("an excluded path is <test dir>/test_sentinel_<name>.py")
    return value


#: See `EXCLUDED_TEST_PATH_RE`.
ExcludedTestPath = Annotated[str, AfterValidator(_excluded_test_path)]


class WorktreeHandle(ContractModel):
    """A prepared worktree (14 L158): a plain directory with no `.git`, mounted read-only.

    `checked_out_tree` is the tree actually materialised: the base tree for
    `prepare_from_revision`, the evidence tree for `prepare_from_tree` (13 §2 L66).
    """

    run_id: Ulid
    #: Which `[repos.<repo_id>]` commands the sandbox uses (14 L121); covered by the permit hash.
    repo_id: RepoId
    path: str = Field(min_length=1, max_length=4096)
    git_dir: str = Field(min_length=1, max_length=4096)
    base_commit: GitObjectId
    base_tree: GitObjectId
    checked_out_tree: GitObjectId


class PrepareFromRevisionRequest(ContractModel):
    """Check out a revision from the local mirror (14 L125). The revision is a code-chosen
    full object ID or a triage value that passed the 04 §4.4 grammar. None means the
    repository's configured default branch, resolved by code (L205)."""

    run_id: Ulid
    repo_id: RepoId
    revision: GitObjectId | TriageRevision | None = None


class PrepareFromTreeRequest(ContractModel):
    """Materialise a tree id from the run's git directory, so V1's re-run and V2-V4 run on
    exactly what will be committed (13 §2 L66)."""

    run_id: Ulid
    repo_id: RepoId
    base: WorktreeHandle
    tree_id: GitObjectId

    @model_validator(mode="after")
    def _same_run(self) -> Self:
        if self.base.run_id != self.run_id or self.base.repo_id != self.repo_id:
            raise ValueError("the base handle belongs to another run or repository")
        return self


class SandboxRunRequest(ContractModel):
    """The canonical typed request whose hash a permit is bound to (14 L121, L157). Built
    without I/O before the gate request."""

    run_id: Ulid
    action: SandboxAction
    kind: RunKind
    worktree: WorktreeHandle
    #: Node IDs for targeted tests only; re-checked by the sandbox as defence in depth.
    node_ids: tuple[NodeId, ...] = ()
    #: The full suite only (V3; review R1-15): the run's validated regression test, which code
    #: takes from the accepted `finish_state` and never from a model string. V2 runs that test
    #: alone; V3 runs the repository's suite without it, so code the test runs cannot change
    #: the state the suite sees. The sandbox builds the fixed `--ignore=` argument itself
    #: (14 L121); the permit hash covers this field like every other (L157).
    exclude_paths: tuple[ExcludedTestPath, ...] = Field(default=(), max_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if RUN_ACTION_KIND.get(self.action) is not self.kind:
            raise ValueError("action and kind do not match")
        if (self.kind is RunKind.TARGETED_TESTS) != bool(self.node_ids):
            raise ValueError("node IDs are given exactly for targeted tests")
        if self.exclude_paths and self.kind is not RunKind.FULL_SUITE:
            raise ValueError("excluded paths are given only for the full suite")
        if self.worktree.run_id != self.run_id:
            raise ValueError("the worktree belongs to another run")
        return self


class ReleaseRequest(ContractModel):
    run_id: Ulid
    worktree: WorktreeHandle
    #: The run failed: keep the worktree when `sandbox.keep_worktree_on_failure` is set (03 §8;
    #: L205). Release still drops write access; it never deletes a kept worktree later.
    failed: bool = False

    @model_validator(mode="after")
    def _same_run(self) -> Self:
        if self.worktree.run_id != self.run_id:
            raise ValueError("the worktree belongs to another run")
        return self


class CapturedStream(ContractModel):
    """Head and tail of one output stream, bounded in memory, cut at line breaks (14 L128)."""

    head: str
    tail: str
    total_bytes: int = Field(ge=0)
    truncated: bool
    #: Output that was not valid UTF-8 is kept safely and marked (05 §4 row 11).
    non_utf8: bool = False


class SandboxRunResult(ContractModel):
    """Facts, not decisions: the sandbox writes no events and decides no outcome (brief A)."""

    run_id: Ulid
    action: SandboxAction
    exit_code: int | None
    timed_out: bool
    cancelled: bool
    killed: bool
    #: False means the run counts as having a live container until reaping is confirmed (L119).
    reaped: bool
    stdout: CapturedStream
    stderr: CapturedStream
    duration_seconds: float = Field(ge=0)
    container_name: str = Field(min_length=1, max_length=128)


class HealthReport(ContractModel):
    """The read-only health check (POL-23; 14 L80, L119)."""

    level: SandboxLevel
    ready: bool
    #: Why the sandbox is not ready, for `doctor` to print.
    reason: str | None = Field(default=None, max_length=300)
    image_id: str | None = Field(default=None, max_length=128)
    run_id: Ulid | None = None
    #: For a given run: whether it has a live or unreaped container. An unknown state answers
    #: True ("alive"): fail closed (L119). None when no run was asked about.
    run_container_alive: bool | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.ready != (self.level is SandboxLevel.DOCKER):
            raise ValueError("ready exactly when the level is docker")
        if self.ready == (self.reason is not None):
            raise ValueError("a reason is given exactly when not ready")
        if (self.run_id is None) != (self.run_container_alive is None):
            raise ValueError("run_container_alive answers a run query and only that")
        return self


class ContainerScope(StrEnum):
    """Kill-by-label scope (14 L139): one run, this instance, or every SENTINEL container on the
    host (`sentinel stop --all-instances`)."""

    RUN = "run"
    INSTANCE = "instance"
    ALL_INSTANCES = "all_instances"


class LabelKillReport(ContractModel):
    """What a label sweep killed, what remains, and how long it took (04 §7 steps 4 and 7)."""

    scope: ContainerScope
    #: The containers this sweep removed: its own `docker rm --force` confirmed each one
    #: (RT-AUD-03). Two kill paths never both list one container here.
    killed: tuple[str, ...] = ()
    remaining: tuple[str, ...] = ()
    duration_seconds: float = Field(ge=0)
    #: Listed by this sweep and gone by its end, but removed by someone else: this sweep's
    #: `rm --force` answered for them without removing them (RT-AUD-03; lead, P5-06a). Who
    #: removed them is not known here.
    already_gone: tuple[str, ...] = ()


class Sandbox(Protocol):
    """Docker only (D13). Synchronous; callers on the event loop run it in a worker thread so the
    2 s heartbeat never stalls (04 §8).

    Action methods take a permit and a cancellation token. Each runs, before any I/O: consume
    the permit through the registry (bound to run, action and `request_hash(request)`), then
    the health check (POL-23), then the kill flag and the token (brief A preamble; L120,
    L157). The permit registry and the kill flag are constructor arguments of the
    implementation. Collaborators (the Docker runner, the worktree manager, the registry) are
    private attributes: the public surface is exactly these seven methods (GATE-02 walks it
    with `common.public_surface`). `run_id` strings reaching the exempt methods come from
    another process for `stop`, so implementations check them against `ULID_RE`.

    Exactly three methods take no permit; they only stop or inspect (13 §2 L18).
    """

    # Action methods: a gate-issued single-use permit each (GATE-02).
    def prepare_from_revision(
        self, request: PrepareFromRevisionRequest, *, permit: Permit, cancel: CancellationToken
    ) -> WorktreeHandle: ...

    def prepare_from_tree(
        self, request: PrepareFromTreeRequest, *, permit: Permit, cancel: CancellationToken
    ) -> WorktreeHandle: ...

    def run(
        self, request: SandboxRunRequest, *, permit: Permit, cancel: CancellationToken
    ) -> SandboxRunResult:
        """Returns only after the container is reaped, or records `reaped=False` (L119)."""
        ...

    def release(
        self, request: ReleaseRequest, *, permit: Permit, cancel: CancellationToken
    ) -> None: ...

    # Permit-exempt methods (13 §2 L18): stop or inspect only, never start, exec or write.
    def kill_by_label(self, scope: ContainerScope, run_id: str | None = None) -> LabelKillReport:
        """Idempotent, synchronous, thread-safe, bounded; callable from the kill thread and
        from another process without the event loop or the EventSink (brief A)."""
        ...

    def reap_startup(self) -> LabelKillReport:
        """The same sweep for this instance, before work is accepted (03 §3.2)."""
        ...

    def health_check(self, run_id: str | None = None) -> HealthReport: ...


#: The only permit-exempt Sandbox methods. GATE-02 asserts this exact set (13 §2 L18).
SANDBOX_PERMIT_EXEMPT_METHODS: frozenset[str] = frozenset(
    {"kill_by_label", "reap_startup", "health_check"}
)

#: Sandbox methods that need a permit (14 L158).
SANDBOX_ACTION_METHODS: frozenset[str] = frozenset(
    {"prepare_from_revision", "prepare_from_tree", "run", "release"}
)
