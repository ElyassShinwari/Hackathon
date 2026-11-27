# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The write tools `write_new_test` and `edit_source` (P2-06b; 03 §6, §8; 04 §4.6, POL-02,
POL-04; REG T-12, Q7, Q8; 13 §2 L19; 14 L120, L133, L159, L160, L165).

`prepare` (gate step 5) reads path-safely and returns the full new content and the pre-image
hash; it has no side effect and takes no permit. `execute` rebuilds the same write from the
current file, then consumes the permit through the registry (the tool performs the write; L120)
immediately before `SafeRoot.replace_file`. The permit binds run, action, path, the hash of the
full new content and the pre-image hash, so a changed file, other content, another path, another
run, a used or a missing permit is refused before any write (L19, L165).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from sentinel.config import ToolSettings
from sentinel.domain.actions import ToolName
from sentinel.domain.common import ContractModel
from sentinel.domain.policy import Permit, PermitRefused, PermitRegistry, binding_for
from sentinel.domain.run import CancellationToken
from sentinel.domain.tools import (
    EditSourceInput,
    PreparedWrite,
    RunContext,
    ToolResult,
    WriteNewTestInput,
)
from sentinel.hostgit import HostGit, HostGitError
from sentinel.tools import safe_open as so
from sentinel.tools.base import (
    CONTAINER_ALIVE_MESSAGE,
    BaseTool,
    HealthQuery,
    PathMatchers,
    PrepareRefused,
    WriteLedger,
    container_may_be_alive,
    forbidden,
    ok,
    permanent,
    recoverable,
    result_for_open_error,
)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class _Plan:
    prepared: PreparedWrite
    data: bytes


class _WriteTool(BaseTool):
    def __init__(
        self,
        tools: ToolSettings,
        matchers: PathMatchers,
        health: HealthQuery,
        registry: PermitRegistry,
        ledger: WriteLedger | None = None,
    ) -> None:
        self._cfg = tools
        self._matchers = matchers
        self._health = health
        self._registry = registry
        self.ledger = ledger if ledger is not None else WriteLedger()

    # Subclasses build the plan: path-safe, no side effect. They raise PrepareRefused.
    def _plan(self, ctx: RunContext, args: ContractModel, root: so.SafeRoot) -> _Plan:
        raise NotImplementedError

    def _root(self, ctx: RunContext) -> so.SafeRoot:
        if ctx.worktree is None:
            raise PrepareRefused(permanent("no worktree is prepared for this run"))
        if container_may_be_alive(self._health, ctx.run_id):
            raise PrepareRefused(permanent(CONTAINER_ALIVE_MESSAGE))
        try:
            return so.SafeRoot(ctx.worktree.path)
        except so.SafeOpenError:
            raise PrepareRefused(permanent("the worktree is not usable")) from None

    def _check_caps(self, ctx: RunContext, data: bytes) -> None:
        if len(data) > self._cfg.write_max_bytes:
            raise PrepareRefused(recoverable("the content is over the per-write size cap"))
        if self.ledger.bytes_written(ctx.run_id) + len(data) > self._cfg.run_write_max_bytes:
            raise PrepareRefused(recoverable("the per-run write cap is reached"))

    def prepare(self, ctx: RunContext, args: ContractModel) -> PreparedWrite:
        with self._root(ctx) as root:
            return self._plan(ctx, args, root).prepared

    def execute(
        self,
        ctx: RunContext,
        args: ContractModel,
        *,
        permit: Permit | None,
        cancel: CancellationToken,
    ) -> ToolResult:
        if cancel.is_cancelled():
            return recoverable("cancelled")
        try:
            root = self._root(ctx)
        except PrepareRefused as refused:
            return refused.result
        with root:
            try:
                plan = self._plan(ctx, args, root)
            except PrepareRefused as refused:
                return refused.result
            prepared = plan.prepared
            request = self.permit_request(ctx, args, prepared)
            assert request is not None
            binding = binding_for(
                self.name,
                request,
                content_sha256=prepared.new_content_sha256,
                pre_image_sha256=prepared.pre_image_sha256,
            )
            # The token is checked right before the permit is spent, and again inside
            # `replace_file` right before the write lands.
            if cancel.is_cancelled():
                return recoverable("cancelled")
            try:
                self._registry.consume(permit, binding)
            except PermitRefused:
                return recoverable(
                    "the write is refused: no valid permit for the current file state; "
                    "request it again"
                )
            try:
                written = root.replace_file(
                    prepared.path,
                    plan.data,
                    expected_preimage_sha256=prepared.pre_image_sha256,
                    max_bytes=self._cfg.write_max_bytes,
                    cancel=cancel,
                )
            except so.PreimageMismatch:
                return recoverable("the file changed since it was prepared: nothing was written")
            except so.PathNotFound:
                return forbidden("POL-04", prepared.path, "refused: the path does not exist")
            except so.SafeOpenError as exc:
                return result_for_open_error(exc, prepared.path)
        self.ledger.record(ctx.run_id, prepared.path, written.size, written.sha256)
        return ok(f"wrote {written.size} bytes to {prepared.path}")


class WriteNewTest(_WriteTool):
    """Create `test_sentinel_*.py` directly in the configured test directory, or overwrite a
    file this run created earlier. Anything else is a POL-04 fact for the gate (L160)."""

    name = ToolName.WRITE_NEW_TEST

    def __init__(
        self,
        tools: ToolSettings,
        matchers: PathMatchers,
        health: HealthQuery,
        registry: PermitRegistry,
        git: HostGit,
        test_dir: str,
        ledger: WriteLedger | None = None,
    ) -> None:
        super().__init__(tools, matchers, health, registry, ledger)
        self._git = git
        self._test_dir = test_dir

    def _plan(self, ctx: RunContext, args: ContractModel, root: so.SafeRoot) -> _Plan:
        assert isinstance(args, WriteNewTestInput) and ctx.worktree is not None
        data = args.content.encode("utf-8")
        self._check_caps(ctx, data)
        try:
            path = so.normalize_path(args.path)
        except so.UnsafePath as exc:
            raise PrepareRefused(result_for_open_error(exc, args.path)) from None
        if not path or not self._matchers.is_new_test_path(path, self._test_dir):
            raise PrepareRefused(forbidden("POL-04", path, "refused: not a new test file path"))
        # "Created by this run" is read from git: the file must be absent at the base revision.
        try:
            at_base = self._git.ls_tree(
                _git_dir(ctx), ctx.worktree.base_tree, [path], recursive=False
            )
        except HostGitError:
            raise PrepareRefused(permanent("git history is not available")) from None
        if any(entry.path == path for entry in at_base):
            raise PrepareRefused(forbidden("POL-04", path, "refused: the file exists at base"))
        try:
            root.list_dir(path.rpartition("/")[0], max_entries=1)
        except (so.PathNotFound, so.NotADirectory):
            # No directory is ever created (POL-04).
            raise PrepareRefused(
                forbidden("POL-04", path, "refused: would create a directory")
            ) from None
        except so.SafeOpenError as exc:
            raise PrepareRefused(result_for_open_error(exc, path)) from None
        try:
            existing = root.read_file_whole(path, max_bytes=self._cfg.write_max_bytes)
            pre_image = existing.sha256
            try:
                pre_image_text: str | None = existing.data.decode("utf-8")
            except UnicodeDecodeError:
                raise PrepareRefused(recoverable("the existing file is not UTF-8 text")) from None
        except so.PathNotFound:
            pre_image = None
            pre_image_text = None
        except so.FileTooLarge:
            raise PrepareRefused(recoverable("the existing file is over the size cap")) from None
        except so.SafeOpenError as exc:
            raise PrepareRefused(result_for_open_error(exc, path)) from None
        return _Plan(
            PreparedWrite(
                path=path,
                new_content=args.content,
                new_content_sha256=_sha256(data),
                pre_image_sha256=pre_image,
                pre_image=pre_image_text,
            ),
            data,
        )


class EditSource(_WriteTool):
    """Replace exact text that occurs exactly once in an existing file. It never creates a
    file; a missing path is a POL-04 fact (L133), not a "not found" error."""

    name = ToolName.EDIT_SOURCE

    def _plan(self, ctx: RunContext, args: ContractModel, root: so.SafeRoot) -> _Plan:
        assert isinstance(args, EditSourceInput)
        try:
            path = so.normalize_path(args.path)
        except so.UnsafePath as exc:
            raise PrepareRefused(result_for_open_error(exc, args.path)) from None
        if not path:
            raise PrepareRefused(recoverable("a file path is required"))
        if self._matchers.is_secret_path(path):
            # Never read a POL-03 file, not even to edit it (04 POL-03).
            raise PrepareRefused(forbidden("POL-03", path, "refused: the file is not readable"))
        try:
            current = root.read_file_whole(path, max_bytes=self._cfg.write_max_bytes)
        except so.PathNotFound:
            raise PrepareRefused(
                forbidden("POL-04", path, "refused: editing may modify existing files only")
            ) from None
        except so.FileTooLarge:
            raise PrepareRefused(recoverable("the file is over the edit size cap")) from None
        except so.SafeOpenError as exc:
            raise PrepareRefused(result_for_open_error(exc, path)) from None
        try:
            text = current.data.decode("utf-8")
        except UnicodeDecodeError:
            raise PrepareRefused(recoverable("the file is not UTF-8 text")) from None
        count = text.count(args.old_text)
        if count == 0:
            raise PrepareRefused(recoverable("old_text was not found in the file"))
        if count > 1:
            raise PrepareRefused(
                recoverable(
                    f"old_text occurs {count} times; include more context to make it unique"
                )
            )
        new_text = text.replace(args.old_text, args.new_text, 1)
        data = new_text.encode("utf-8")
        self._check_caps(ctx, data)
        assert current.sha256 is not None
        return _Plan(
            PreparedWrite(
                path=path,
                new_content=new_text,
                new_content_sha256=_sha256(data),
                pre_image_sha256=current.sha256,
                pre_image=text,
            ),
            data,
        )


def _git_dir(ctx: RunContext) -> Path:
    assert ctx.worktree is not None
    return Path(ctx.worktree.git_dir)
