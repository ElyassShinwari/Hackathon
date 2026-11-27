# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`git_history`: list recent commits or show one, through host git only (P2-06b; 03 §6;
04 §4.4, POL-03, POL-22; REG T-04, T-20; 14 L132, L160).

Every git call goes through `sentinel.hostgit`. The revision is checked against the `domain/`
grammar (done by the input model) and resolved by code to a reachable commit; a blob or a tree
is never shown. A hunk of a POL-03 path, on either side of a rename or copy, is replaced by a
fixed marker and reported as the taint fact `hunk_withheld` (never countable; L160).

Private keys (R2-09; L20: redact before cutting). A hunk is a cut of a file, and a commit that
edits the middle of a key yields a hunk without either armour line. So before a patch is shown,
both versions of the file are read and their private-key blocks closed line for line
(`close_private_key_blocks`), and every hunk line is replaced by the same line of the closed
version. No hunk line then holds key material, and the gate's redactor masks the stand-ins and
records the taint fact exactly when the hunk overlaps key lines, as for a `repo_read` page.
A patch that cannot be mapped onto the two versions (a merge's combined diff, a line that does
not match) is not shown at all (fail closed); nothing is exposed, so it reports no fact.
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
from sentinel.policy.redactor import close_private_key_blocks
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
UNCHECKED_MARKER = "[withheld: the change to this path could not be checked]"
_HUNK_HEADER = re.compile(r"@@ -([0-9]+)(?:,([0-9]+))? \+([0-9]+)(?:,([0-9]+))? @@")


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
        trees = (self._tree(git_dir, f"{commit}~1"), self._tree(git_dir, commit))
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
                closed = self._close_keys(
                    git_dir, trees, change.path, patch.decode("utf-8", "replace")
                )
                if closed is None:
                    chunk = f"{change.status}\t{change.path}\n{UNCHECKED_MARKER}\n"
                else:
                    chunk = closed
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


    # -- private keys in hunks (R2-09) -----------------------------------------------------

    def _tree(self, git_dir: Path, rev: str) -> str | None:
        try:
            return self._git.resolve_tree(git_dir, rev)
        except (GitTimeout, GitOutputLimit):
            raise
        except HostGitError:
            return None  # a root commit has no parent

    def _side(self, git_dir: Path, tree: str | None, path: str) -> str | None:
        """The file's text in `tree`, or "" when it is not there (or is not a regular file: a
        link or a submodule has no content to show). None when it cannot be read."""
        if tree is None:
            return ""
        try:
            data = self._git.read_file_at_tree(git_dir, tree, path)
        except (GitNotFound, GitRefused):
            return ""
        except HostGitError:
            return None
        return data.decode("utf-8", "replace")

    def _close_keys(
        self, git_dir: Path, trees: tuple[str | None, str | None], path: str, patch: str
    ) -> str | None:
        """`patch` with every line of a private-key block replaced by its closed form. None:
        the patch could not be checked against the two versions of the file, so nothing of it
        is shown (and no fact is reported: nothing was exposed)."""
        old = self._side(git_dir, trees[0], path)
        new = self._side(git_dir, trees[1], path)
        if new is None or old is None:
            return None
        return _map_hunks(patch, old, new)


def _map_hunks(patch: str, old: str, new: str) -> str | None:
    """Replace every hunk line of a two-way unified diff by the same line of the closed old or
    new text. None when the patch does not map onto the two texts line for line (a merge's
    combined diff, a rename shown against another path, a line that does not match)."""
    sides = {
        "-": (old.split("\n"), close_private_key_blocks(old).split("\n")),
        "+": (new.split("\n"), close_private_key_blocks(new).split("\n")),
    }
    out: list[str] = []
    at = {"-": 0, "+": 0}
    left = {"-": 0, "+": 0}
    for line in patch.split("\n"):
        if line.startswith("\\"):
            out.append(line)  # "\ No newline at end of file"
            continue
        if not left["-"] and not left["+"]:
            header = _HUNK_HEADER.match(line)
            if header is not None:
                at = {"-": int(header.group(1)), "+": int(header.group(3))}
                left = {"-": int(header.group(2) or "1"), "+": int(header.group(4) or "1")}
                # The text after the second `@@` is a line of the file picked by git: dropped.
                out.append(header.group(0))
            elif line.startswith("@@"):
                return None  # a combined diff (`@@@`)
            else:
                # File header lines. Armour quoted in one is closed like any other text.
                out.append(close_private_key_blocks(line))
            continue
        mark, text = line[:1], line[1:]
        if mark not in ("-", "+", " "):
            return None
        shown = text
        for side in ("-", "+") if mark == " " else (mark,):
            raw, closed = sides[side]
            index = at[side] - 1
            if left[side] <= 0 or not 0 <= index < len(raw) or raw[index] != text:
                return None
            if closed[index] != text:
                shown = closed[index]
            at[side] += 1
            left[side] -= 1
        out.append(mark + shown)
    if left["-"] or left["+"]:
        return None  # the patch text ends inside a hunk
    return "\n".join(out)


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
