# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The read tools `repo_list`, `repo_read` and `repo_search` (P2-06b; 03 §6).

Every file access goes through `safe_open.SafeRoot` (03 §16; 04 POL-02; REG T-12). Tools report
facts only (14 L160): POL-02 at open and POL-03 on `repo_read` are countable; a search that
skips a file reports nothing. No file tool runs while the run's container is alive or its state
is unknown (04 POL-02; L119, L165).
"""

from __future__ import annotations

import time

from sentinel.config import ToolSettings
from sentinel.domain.actions import ToolName
from sentinel.domain.common import ContractModel
from sentinel.domain.policy import Permit
from sentinel.domain.run import CancellationToken
from sentinel.domain.tools import (
    RepoListInput,
    RepoReadInput,
    RepoSearchInput,
    RunContext,
    ToolResult,
)
from sentinel.policy.redactor import PRIVATE_KEY_STANDIN, close_private_key_blocks
from sentinel.tools import safe_open as so
from sentinel.tools.base import (
    CONTAINER_ALIVE_MESSAGE,
    BaseTool,
    HealthQuery,
    PathMatchers,
    container_may_be_alive,
    cut_at_line_break,
    forbidden,
    ok,
    permanent,
    recoverable,
    result_for_open_error,
)

#: A read looks at this many times the output cap, so a later line range can be reached; the
#: output itself is cut at `repo_read_max_bytes` (L128).
READ_BOUND_FACTOR = 4
#: Files one search scans, at most (no configuration key; proposed in the PR description).
MAX_SEARCH_FILES = 20_000
#: A matching line is shortened to this many characters.
MAX_HIT_LINE_CHARS = 300
_SEARCH_DEPTH = 32


class _FileTool(BaseTool):
    def __init__(self, tools: ToolSettings, matchers: PathMatchers, health: HealthQuery) -> None:
        self._cfg = tools
        self._matchers = matchers
        self._health = health

    def _guard_and_root(self, ctx: RunContext) -> tuple[so.SafeRoot | None, ToolResult | None]:
        if ctx.worktree is None:
            return None, permanent("no worktree is prepared for this run")
        if container_may_be_alive(self._health, ctx.run_id):
            return None, permanent(CONTAINER_ALIVE_MESSAGE)
        try:
            return so.SafeRoot(ctx.worktree.path), None
        except so.SafeOpenError:
            return None, permanent("the worktree is not usable")  # a code bug (L28)


def _is_binary(data: bytes) -> bool:
    return b"\x00" in data


class RepoList(_FileTool):
    name = ToolName.REPO_LIST

    def execute(
        self,
        ctx: RunContext,
        args: ContractModel,
        *,
        permit: Permit | None,
        cancel: CancellationToken,
    ) -> ToolResult:
        assert isinstance(args, RepoListInput)
        if cancel.is_cancelled():
            return recoverable("cancelled")
        root, refusal = self._guard_and_root(ctx)
        if refusal is not None or root is None:
            return refusal or permanent("no worktree")
        with root:
            try:
                path = so.normalize_path(args.path)
                listing = root.list_dir(path, max_entries=self._cfg.repo_list_max_entries)
            except so.SafeOpenError as exc:
                return result_for_open_error(exc, args.path)
        lines = []
        for entry in listing.entries:
            if not entry.addressable:
                continue
            suffix = {
                so.EntryKind.DIRECTORY: "/",
                so.EntryKind.SYMLINK: "@",
                so.EntryKind.OTHER: "?",
            }.get(entry.kind, "")
            lines.append(f"{entry.name}{suffix}")
        return ok("\n".join(lines), truncated=listing.truncated)


class RepoRead(_FileTool):
    name = ToolName.REPO_READ

    def execute(
        self,
        ctx: RunContext,
        args: ContractModel,
        *,
        permit: Permit | None,
        cancel: CancellationToken,
    ) -> ToolResult:
        assert isinstance(args, RepoReadInput)
        if cancel.is_cancelled():
            return recoverable("cancelled")
        root, refusal = self._guard_and_root(ctx)
        if refusal is not None or root is None:
            return refusal or permanent("no worktree")
        with root:
            try:
                path = so.normalize_path(args.path)
                # POL-03 is checked before any read; a secret file is never opened (04 POL-03).
                if path and self._matchers.is_secret_path(path):
                    return forbidden("POL-03", path, "refused: the file is not readable")
                bound = self._cfg.repo_read_max_bytes * READ_BOUND_FACTOR
                read = root.read_file(path, max_bytes=bound)
            except so.SafeOpenError as exc:
                return result_for_open_error(exc, args.path)
        if _is_binary(read.data):
            return recoverable("binary file")
        # Redact before cutting (R2-09; L20): private-key blocks are closed on the whole text
        # read, line for line, so no page, whatever `start_line` and `end_line` the model
        # chose, starts or ends inside an unmasked key. The gate's redactor then masks the
        # stand-ins and records the taint fact for a page that overlaps a key.
        lines = close_private_key_blocks(read.data.decode("utf-8", "replace")).split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        start = args.start_line or 1
        end = args.end_line if args.end_line is not None else len(lines)
        truncated = False
        if end - start + 1 > self._cfg.repo_read_max_lines:
            end = start + self._cfg.repo_read_max_lines - 1
            truncated = True
        if end < len(lines) and args.end_line is None:
            truncated = True
        if read.truncated and end >= len(lines):
            truncated = True  # the read bound cut the file
        chosen = lines[start - 1 : end]
        text = "\n".join(chosen)
        if chosen:
            text += "\n"
        text, cut = cut_at_line_break(text, self._cfg.repo_read_max_bytes)
        truncated = truncated or cut
        if start > len(lines) and not read.truncated:
            return recoverable(f"the file has {len(lines)} lines")
        return ok(text, truncated=truncated)


class RepoSearch(_FileTool):
    """A literal substring search, per line with `str.find`; no regular expression (L162).

    Private-key blocks are closed on each file's whole text before it is split into lines
    (R2-09; L20), so the query is matched against, and a hit shows, the closed lines only: key
    text is neither searchable nor shown, and a hit on a key line carries a whole stand-in,
    which the gate's redactor masks and counts as the taint fact."""

    name = ToolName.REPO_SEARCH

    def execute(
        self,
        ctx: RunContext,
        args: ContractModel,
        *,
        permit: Permit | None,
        cancel: CancellationToken,
    ) -> ToolResult:
        assert isinstance(args, RepoSearchInput)
        if cancel.is_cancelled():
            return recoverable("cancelled")
        root, refusal = self._guard_and_root(ctx)
        if refusal is not None or root is None:
            return refusal or permanent("no worktree")
        deadline = time.monotonic() + self._cfg.repo_search_timeout_s
        hits: list[str] = []
        truncated = False
        with root:
            try:
                start = so.normalize_path(args.path or "")
                try:
                    listed = root.list_files(
                        start, max_files=MAX_SEARCH_FILES, max_depth=_SEARCH_DEPTH, cancel=cancel
                    )
                    candidates, truncated = listed.paths, listed.truncated
                except so.NotADirectory:
                    candidates = (start,)
            except so.SafeOpenError as exc:
                return result_for_open_error(exc, args.path or "")
            for path in candidates:
                if cancel.is_cancelled():
                    return recoverable("cancelled")
                if time.monotonic() > deadline:
                    truncated = True
                    break
                if self._matchers.is_secret_path(path):
                    continue  # skipped, no fact (L160)
                try:
                    read = root.read_file(path, max_bytes=self._cfg.repo_search_max_file_bytes)
                except so.OperationCancelled:
                    return recoverable("cancelled")
                except so.SafeOpenError:
                    continue  # a walked file that is now unsafe or gone: skip, no fact (L160)
                if _is_binary(read.data):
                    continue
                if read.truncated:
                    truncated = True
                text = close_private_key_blocks(read.data.decode("utf-8", "replace"))
                for number, line in enumerate(text.split("\n"), 1):
                    if line.find(args.query) >= 0:
                        if len(line) <= MAX_HIT_LINE_CHARS:
                            shown = line
                        elif PRIVATE_KEY_STANDIN in line:
                            # Never cut through a stand-in: half of one would read as an
                            # unclosed block and mask every later hit.
                            shown = PRIVATE_KEY_STANDIN + "..."
                        else:
                            shown = line[:MAX_HIT_LINE_CHARS] + "..."
                        hits.append(f"{path}:{number}: {shown}")
                        if len(hits) >= self._cfg.repo_search_max_hits:
                            return ok("\n".join(hits), truncated=True)
        return ok("\n".join(hits) if hits else "no matches", truncated=truncated)
