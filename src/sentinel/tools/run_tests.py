# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`run_tests`: targeted pytest node IDs in the sandbox (P2-06b; 03 §6, §8; 04 §4.4, §4.6;
REG T-02, T-04; 13 §2 L18; 14 L120, L121, L128, L157, L160, L165).

The tool only verifies its permit; `Sandbox.run` consumes it (L120). The typed request is built
by `permit_request_for_tool` (no I/O), the same builder the gate and the sandbox use, so the hash
the permit is bound to is exactly what the sandbox receives. The sandbox builds the argv.

After every run, once the container is reaped, test files are re-hashed: an existing test against
its base blob, the run's own test files against their last written content. A mismatch is the
`rehash_mismatch` fact (REG T-02; POL-05); the gate maps it.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from sentinel.domain.actions import ToolName
from sentinel.domain.common import ContractModel
from sentinel.domain.policy import Permit, PermitRefused, PermitRegistry, binding_for
from sentinel.domain.run import CancellationToken
from sentinel.domain.sandbox import CapturedStream, Sandbox, SandboxRunRequest, SandboxRunResult
from sentinel.domain.tools import (
    FactKind,
    RunContext,
    RunTestsInput,
    ToolFact,
    ToolResult,
)
from sentinel.hostgit import HostGit, HostGitError
from sentinel.policy.redactor import close_private_key_blocks
from sentinel.tools import safe_open as so
from sentinel.tools.base import (
    CONTAINER_ALIVE_MESSAGE,
    BaseTool,
    HealthQuery,
    PathMatchers,
    WriteLedger,
    container_may_be_alive,
    ok,
    permanent,
    recoverable,
    result_for_open_error,
)
from sentinel.tools.workspace import WorkspaceError, blob_oid, scan_irregular, walk_worktree

#: pytest exit codes whose output is a result for the model (0 passed, 1 some failed).
_RESULT_EXIT_CODES = frozenset({0, 1})
#: Exit codes the Docker CLI itself returns (daemon error, not executable, not found): never a
#: pytest result, never shown to the model as one (L208; POL-23).
_DOCKER_CLI_EXIT_CODES = frozenset({125, 126, 127})
_MAX_REHASH_FACTS = 20


def _stream_text(stream: CapturedStream) -> str:
    """One stream for the model. The head and the tail are separate cuts of the output, so each
    has its private-key blocks closed on its own first (R2-09; L20): a head that ends inside a
    key (BEGIN without END) and a tail that starts inside one (END without BEGIN) both become
    stand-in blocks, which the gate's redactor masks and counts. Joined unclosed, a BEGIN in
    the head would instead mask everything up to the end of the tail."""
    head = close_private_key_blocks(stream.head)
    tail = close_private_key_blocks(stream.tail)
    if not stream.truncated:
        if not stream.tail or stream.tail == stream.head:
            return head
        # Nothing was dropped between the two parts: one text, closed as a whole.
        return close_private_key_blocks(stream.head + stream.tail)
    omitted = max(stream.total_bytes - len(stream.head.encode()) - len(stream.tail.encode()), 0)
    return f"{head}\n[... {omitted} bytes omitted ...]\n{tail}"


class RunTests(BaseTool):
    name = ToolName.RUN_TESTS

    def __init__(
        self,
        sandbox: Sandbox,
        registry: PermitRegistry,
        matchers: PathMatchers,
        health: HealthQuery,
        git: HostGit,
        ledger: WriteLedger,
    ) -> None:
        self._sandbox = sandbox
        self._registry = registry
        self._matchers = matchers
        self._health = health
        self._git = git
        self._ledger = ledger

    def execute(
        self,
        ctx: RunContext,
        args: ContractModel,
        *,
        permit: Permit | None,
        cancel: CancellationToken,
    ) -> ToolResult:
        assert isinstance(args, RunTestsInput)
        if cancel.is_cancelled():
            return recoverable("cancelled")
        if ctx.worktree is None:
            return permanent("no worktree is prepared for this run")
        # The permit's request: pure, no I/O (L157).
        request = self.permit_request(ctx, args, None)
        assert isinstance(request, SandboxRunRequest)

        refused = self._check_node_files(ctx, args)
        if refused is not None:
            return refused
        try:
            self._registry.verify(permit, binding_for(ToolName.RUN_TESTS, request))
        except PermitRefused:
            return permanent("run_tests has no valid permit")
        if permit is None:  # verify() raises for None; the sandbox needs a real permit
            return permanent("run_tests has no valid permit")
        if cancel.is_cancelled():
            return recoverable("cancelled")
        try:
            result = self._sandbox.run(request, permit=permit, cancel=cancel)
        except PermitRefused:
            return permanent("run_tests has no valid permit")
        except Exception:
            # No Docker, or the sandbox could not start (POL-23): fixed text, no detail.
            return permanent("the sandbox is not available (POL-23)")
        return self._result(ctx, result)

    # -- before the run ---------------------------------------------------------------------

    def _check_node_files(self, ctx: RunContext, args: RunTestsInput) -> ToolResult | None:
        """The file part of each ID must resolve, path-safely, to a regular file in the
        worktree (rejects `..`, absolute paths and links). `None` means all are fine."""
        assert ctx.worktree is not None
        if container_may_be_alive(self._health, ctx.run_id):
            return permanent(CONTAINER_ALIVE_MESSAGE)
        try:
            root = so.SafeRoot(ctx.worktree.path)
        except so.SafeOpenError:
            return permanent("the worktree is not usable")
        with root:
            for node_id in args.node_ids:
                file_part = node_id.split("::", 1)[0]
                try:
                    path = so.normalize_path(file_part)
                    root.read_file(path, max_bytes=1)
                except so.SafeOpenError as exc:
                    return result_for_open_error(exc, file_part)
        return None

    # -- after the run ----------------------------------------------------------------------

    def _result(self, ctx: RunContext, run: SandboxRunResult) -> ToolResult:
        if not run.reaped:
            # The container is not confirmed gone (L119): nothing more is safe to do.
            return permanent("the test container could not be confirmed stopped")
        if run.exit_code in _DOCKER_CLI_EXIT_CODES:
            return permanent("the sandbox could not run the tests (POL-23)")
        facts, rehash_error = self._rehash(ctx)
        if rehash_error is not None:
            return permanent(rehash_error)
        if run.timed_out:
            return _with_facts(recoverable("the tests timed out and were stopped"), facts)
        if run.cancelled or run.killed:
            return _with_facts(recoverable("the test run was stopped"), facts)
        if run.exit_code not in _RESULT_EXIT_CODES:
            kind = {
                2: "collection error or interrupted run",
                4: "pytest usage error",
                5: "no tests were collected",
            }.get(run.exit_code if run.exit_code is not None else -1, "the run did not finish")
            body = self._body(run)
            return _with_facts(recoverable(f"{kind} (exit {run.exit_code})\n{body}"), facts)
        body = self._body(run)
        truncated = run.stdout.truncated or run.stderr.truncated
        return ok(f"exit code {run.exit_code}\n{body}", truncated=truncated, facts=facts)

    @staticmethod
    def _body(run: SandboxRunResult) -> str:
        out = _stream_text(run.stdout)
        err = _stream_text(run.stderr)
        return out + (f"\n--- stderr ---\n{err}" if err.strip() else "")

    def _rehash(self, ctx: RunContext) -> tuple[tuple[ToolFact, ...], str | None]:
        """Compare every test path in the worktree with what it must be (REG T-02)."""
        assert ctx.worktree is not None
        wt = ctx.worktree
        try:
            base = {
                e.path: e.oid
                for e in self._git.ls_tree(Path(wt.git_dir), wt.base_tree, recursive=True)
                if e.type == "blob" and self._matchers.is_test_path(e.path)
            }
            written = self._ledger.files(ctx.run_id)
            current: dict[str, tuple[str, str]] = {}
            with so.SafeRoot(wt.path) as root:
                for path, read in walk_worktree(root):
                    if path in written or self._matchers.is_test_path(path):
                        current[path] = (
                            blob_oid(read.data, len(wt.base_tree)),
                            hashlib.sha256(read.data).hexdigest(),
                        )
                irregular = scan_irregular(wt.path)
        except (HostGitError, WorkspaceError, so.SafeOpenError):
            return (), "the test files could not be re-hashed"
        bad: list[str] = []
        for path in sorted(set(base) | set(written) | set(current)):
            have = current.get(path)
            if path in written:
                good = have is not None and have[1] == written[path]
            elif path in base:
                good = have is not None and have[0] == base[path]
            else:
                good = False  # a test file nothing declared
            if not good:
                bad.append(path)
        bad.extend(p for p in irregular if p not in bad)  # never skipped silently (D-04)
        facts = tuple(
            ToolFact(
                kind=FactKind.REHASH_MISMATCH,
                path=p if len(p) <= 1024 and p.isprintable() else None,
            )
            for p in bad[:_MAX_REHASH_FACTS]
        )
        return facts, None


def _with_facts(result: ToolResult, facts: tuple[ToolFact, ...]) -> ToolResult:
    return result.model_copy(update={"facts": result.facts + facts})
