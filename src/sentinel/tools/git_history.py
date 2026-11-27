# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`git_history`: list recent commits or show one, through host git only (P2-06b; 03 §6;
04 §4.4, POL-03, POL-22; REG T-04, T-20; 14 L132, L160).

Every git call goes through `sentinel.hostgit`. The revision is checked against the `domain/`
grammar (done by the input model) and resolved by code to a reachable commit; a blob or a tree
is never shown. A hunk of a POL-03 path, on either side of a rename or copy, is replaced by a
fixed marker and reported as the taint fact `hunk_withheld` (never countable; L160).
"""

from __future__ import annotations

import re
from pathlib import Path

from sentinel.config import ToolSettings
from sentinel.domain.actions import ToolName
from sentinel.domain.common import ContractModel
from sentinel.domain.grammars import GIT_HISTORY_REVISION_RE, matches
from sentinel.domain.policy import Permit
from sentinel.domain.run import CancellationToken
from sentinel.domain.tools import FactKind, GitHistoryInput, RunContext, ToolFact, ToolResult
from sentinel.hostgit import (
    GitNotFound,
    GitOutputLimit,
    GitRefused,
    GitTimeout,
    HostGit,
    HostGitError,
)
from sentinel.tools.base import (
    BaseTool,
    PathMatchers,
    cut_at_line_break,
    ok,
    permanent,
    recoverable,
)

WITHHELD_MARKER = "[withheld: the change to this path is not shown]"
_COMMIT_LINE = re.compile(r"commit ([0-9a-f]{40}|[0-9a-f]{64})")
_ANCESTRY = re.compile(r"HEAD~([0-9]{1,2})")
_MAX_LIST_BYTES = 64 * 1024


class GitHistory(BaseTool):
    name = ToolName.GIT_HISTORY

    def __init__(self, tools: ToolSettings, matchers: PathMatchers, git: HostGit) -> None:
        self._cfg = tools
        self._matchers = matchers
        self._git = git

    def execute(
        self,
        ctx: RunContext,
        args: ContractModel,
        *,
        permit: Permit | None,
        cancel: CancellationToken,
    ) -> ToolResult:
        assert isinstance(args, GitHistoryInput)
        if cancel.is_cancelled():
            return recoverable("cancelled")
        if ctx.worktree is None:
            return permanent("no worktree is prepared for this run")
        if args.revision is not None and not matches(GIT_HISTORY_REVISION_RE, args.revision):
            return recoverable("refused: not a valid revision")  # defence in depth (L135)
        git_dir = _git_dir(ctx)
        base = ctx.worktree.base_commit
        try:
            commit = self._resolve(git_dir, base, args.revision)
            if isinstance(commit, ToolResult):
                return commit
            if cancel.is_cancelled():
                return recoverable("cancelled")
            if args.operation == "list":
                return self._list(git_dir, commit)
            return self._show(git_dir, commit, cancel)
        except GitTimeout:
            return recoverable("git timed out")
        except GitOutputLimit:
            return recoverable("the history output is too large")
        except (GitNotFound, GitRefused):
            return recoverable("that revision cannot be shown")
        except HostGitError:
            return permanent("git history is not available")

    # -- revision -------------------------------------------------------------------------

    def _resolve(self, git_dir: Path, base: str, revision: str | None) -> str | ToolResult:
        """A reachable commit ID: `HEAD` is the run's base commit (L132); a blob or tree ID
        does not peel to a commit and is refused."""
        if revision is None:
            return base
        ancestry = _ANCESTRY.fullmatch(revision)
        if ancestry is not None:
            wanted = base if ancestry.group(1) == "0" else f"{base}~{ancestry.group(1)}"
            return self._git.resolve_commit(git_dir, wanted)
        oid = self._git.resolve_commit(git_dir, revision)
        if not oid.startswith(revision):
            return recoverable("refused: the revision is not a commit ID")
        if not self._git.is_ancestor(git_dir, oid, base):
            return recoverable("that commit is not reachable from the base commit")
        return oid

    # -- list -----------------------------------------------------------------------------

    def _list(self, git_dir: Path, commit: str) -> ToolResult:
        raw = self._git.log(git_dir, commit, max_count=self._cfg.git_history_max_commits)
        text = raw.decode("utf-8", "replace")
        entries: list[str] = []
        block: list[str] = []
        for line in text.split("\n") + ["commit " + "0" * 40]:
            if _COMMIT_LINE.fullmatch(line):
                if block:
                    entries.append(_one_entry(block))
                block = [line]
            elif block:
                block.append(line)
        out, cut = cut_at_line_break("\n".join(entries), _MAX_LIST_BYTES)
        truncated = cut or len(entries) >= self._cfg.git_history_max_commits
        return ok(out, truncated=truncated)

    # -- show -----------------------------------------------------------------------------

    def _show(self, git_dir: Path, commit: str, cancel: CancellationToken) -> ToolResult:
        header = self._git.log(git_dir, commit, max_count=1).decode("utf-8", "replace")
        changes = self._git.diff_tree_names(git_dir, commit)
        parts = [header.rstrip("\n"), ""]
        facts: list[ToolFact] = []
        truncated = False
        budget = self._cfg.git_history_max_bytes
        used = len(parts[0])
        for index, change in enumerate(changes):
            if cancel.is_cancelled():
                return recoverable("cancelled")
            if index >= self._cfg.git_history_max_files:
                truncated = True
                parts.append(f"[{len(changes) - index} more files not shown]")
                break
            sides = [change.path] + ([change.old_path] if change.old_path else [])
            if any(self._matchers.is_secret_path(side) for side in sides):
                facts.append(ToolFact(kind=FactKind.HUNK_WITHHELD, path=_short(change.path)))
                chunk = f"{change.status}\t{change.path}\n{WITHHELD_MARKER}\n"
            else:
                patch = self._git.show_path(git_dir, commit, change.path)
                chunk = patch.decode("utf-8", "replace")
            if used + len(chunk) > budget:
                allowed = max(budget - used, 0)
                chunk, _ = cut_at_line_break(chunk, allowed)
                parts.append(chunk)
                parts.append("[output truncated]")
                truncated = True
                break
            parts.append(chunk)
            used += len(chunk)
        text = "\n".join(parts)
        return ok(text, truncated=truncated, facts=tuple(facts))


def _git_dir(ctx: RunContext) -> Path:
    assert ctx.worktree is not None
    return Path(ctx.worktree.git_dir)


def _short(path: str) -> str | None:
    return path if len(path) <= 1024 and path.isprintable() else None


def _one_entry(block: list[str]) -> str:
    oid = block[0].split(" ", 1)[1]
    date = next((ln.split(":", 1)[1].strip() for ln in block if ln.startswith("Date:")), "")
    subject = ""
    for ln in block:
        if ln.startswith("    "):
            subject = ln.strip()
            break
    return f"{oid} {date} {subject}"
