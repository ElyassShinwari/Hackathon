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
    whole_lines,
)

#: A read looks at this many times the output cap, so a later line range can be reached; the
#: output itself is cut at `repo_read_max_bytes` (L128).
READ_BOUND_FACTOR = 4
#: Files one search scans, at most (no configuration key; proposed in the PR description).
MAX_SEARCH_FILES = 20_000
#: A matching line is shown whole up to this many characters. A longer one is never cut (a cut
#: before the gate's redaction could split a token, RT-ACT-01; 14 L128): only its number and
#: length are shown, and `repo_read` shows it whole.
MAX_HIT_LINE_CHARS = 2_000
#: The whole search result, at most (whole hits only; well below the redactor's input cap).
MAX_SEARCH_RESULT_CHARS = 256 * 1024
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
                # One page more than the bound, so the line the bound cuts can be completed: a
                # line longer than a page is never shown anyway (RT-ACT-01; L128).
                read = root.read_file(path, max_bytes=bound + self._cfg.repo_read_max_bytes)
            except so.SafeOpenError as exc:
                return result_for_open_error(exc, args.path)
        # Whole lines only (L128; RT-ACT-01): the bound never splits a line, so a token on the
        # line it cuts reaches the gate's redactor whole (masked, taint set) or not at all.
        data, dropped = whole_lines(read.data, bound, read.truncated)
        if _is_binary(data):
            return recoverable("binary file")
        # Redact before cutting (R2-09; L20): private-key blocks are closed on the whole text
        # read, line for line, so no page, whatever `start_line` and `end_line` the model
        # chose, starts or ends inside an unmasked key. The gate's redactor then masks the
        # stand-ins and records the taint fact for a page that overlaps a key.
        lines = close_private_key_blocks(data.decode("utf-8", "replace")).split("\n")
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
        if dropped and end >= len(lines):
            truncated = True  # the read bound cut the file
        chosen = lines[start - 1 : end]
        text = "\n".join(chosen)
        if chosen:
            text += "\n"
        # The page bound drops a partial line too (L128): a line longer than a page is not
        # shown at all, never in part.
        text, cut = cut_at_line_break(text, self._cfg.repo_read_max_bytes)
        truncated = truncated or cut
        if start > len(lines) and not dropped:
            return recoverable(f"the file has {len(lines)} lines")
        if chosen and not text:
            return recoverable(
                f"line {start} is longer than {self._cfg.repo_read_max_bytes} bytes and is not "
                "shown"
            )
        return ok(text, truncated=truncated)


class RepoSearch(_FileTool):
    """A literal substring search, per line with `str.find`; no regular expression (L162).

    Private-key blocks are closed on each file's whole text before it is split into lines
    (R2-09; L20), so the query is matched against, and a hit shows, the closed lines only: key
    text is neither searchable nor shown, and a hit on a key line carries a whole stand-in,
    which the gate's redactor masks and counts as the taint fact.

    A hit shows its whole line, never a cut of it (RT-ACT-01; 14 L128; L20 "redact, then cap"):
    the gate's redactor, which runs after the tool, then masks every token on it whole and
    records the taint fact. A line over `MAX_HIT_LINE_CHARS` shows only its length."""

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
        used = 0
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
                bound = self._cfg.repo_search_max_file_bytes
                try:
                    # A little more than the bound, so the line it cuts can be completed.
                    read = root.read_file(path, max_bytes=bound + _LINE_COMPLETION_BYTES)
                except so.OperationCancelled:
                    return recoverable("cancelled")
                except so.SafeOpenError:
                    continue  # a walked file that is now unsafe or gone: skip, no fact (L160)
                # Whole lines only (L128; RT-ACT-01): a partial last line is dropped, never cut.
                data, dropped = whole_lines(read.data, bound, read.truncated)
                if _is_binary(data):
                    continue
                if dropped:
                    truncated = True
                text = close_private_key_blocks(data.decode("utf-8", "replace"))
                for number, line in enumerate(text.split("\n"), 1):
                    if line.find(args.query) >= 0:
                        hit = f"{path}:{number}: {_shown(line)}"
                        if used + len(hit) + 1 > MAX_SEARCH_RESULT_CHARS:
                            return ok("\n".join(hits), truncated=True)
                        hits.append(hit)
                        used += len(hit) + 1
                        if len(hits) >= self._cfg.repo_search_max_hits:
                            return ok("\n".join(hits), truncated=True)
        return ok("\n".join(hits) if hits else "no matches", truncated=truncated)


#: Bytes read past `repo_search_max_file_bytes` to complete the line it cuts: enough for a
#: hit line that can be shown (UTF-8 is at most 4 bytes per character).
_LINE_COMPLETION_BYTES = 4 * MAX_HIT_LINE_CHARS + 1


def _shown(line: str) -> str:
    """A hit line as the model sees it: the whole line, or for a longer one its length only, so
    no cut ever splits a token before the gate's redaction (RT-ACT-01; L20 "redact, then cap").
    A long line with a private-key stand-in shows the stand-in alone, never half of one, so the
    gate's redactor masks it and reports the taint fact (R2-09)."""
    if len(line) <= MAX_HIT_LINE_CHARS:
        return line
    if PRIVATE_KEY_STANDIN in line:
        return PRIVATE_KEY_STANDIN + " [rest of a long line not shown]"
    return f"[a line of {len(line)} characters, not shown here: read it with repo_read]"
