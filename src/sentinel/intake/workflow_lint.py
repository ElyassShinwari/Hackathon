# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The workflow linter and the human settings checklist (P3-09; REG T-05; 15 L-H4, L-H14, L-H26).

The linter reads a GitHub Actions workflow file as text, with no YAML library (no new
dependency), and fails closed: anything it cannot read with certainty is a finding. It checks
the sandbox repository's workflow files so that the agent's own PRs never run Actions with a
write token or a secret:

* the top-level `permissions:` block exists and grants `contents: read` and nothing but `read`
  or `none`; no `write`, `write-all` or `read-all` anywhere in a permissions block;
* triggers are only `pull_request` and `push`; no `pull_request_target`, no `workflow_run`;
* no reference to `secrets`; no `self-hosted` runner (`runs-on` is a GitHub-hosted label);
* every `uses:` is pinned to a full commit SHA: exactly 40 lowercase hex characters. The marked
  placeholder of the P3-07 template (40 zeros) is rejected: a
  human fills the real SHA in. Local (`./`) and `docker://` actions are rejected;
* every `actions/checkout` step sets `persist-credentials: false`;
* YAML features that hide meaning (anchors, aliases, tags, merge keys, tabs, a second document)
  are findings.

The settings checklist covers what the agent token cannot read (Administration read). Every
item starts "NOT ATTESTED". An item counts as "attested" only when a human wrote their name and
a date; the report never says "verified".
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final

__all__ = [
    "CHECKLIST_ITEMS",
    "ChecklistItem",
    "Finding",
    "lint_workflow",
    "lint_workflow_file",
    "parse_checklist",
    "render_checklist",
]

_SHA_RE: Final = re.compile(r"[0-9a-f]{40}")
_USES_RE: Final = re.compile(r"^(?P<indent>\s*)(?:-\s+)?uses\s*:\s*(?P<value>.*?)\s*$")
_KEY_RE: Final = re.compile(
    r"^(?P<indent>\s*)(?:-\s+)*[\"']?(?P<key>[A-Za-z_][\w-]*)[\"']?\s*:(?P<rest>.*)$"
)
_HOSTED_RE: Final = re.compile(r"(ubuntu|windows|macos)-[A-Za-z0-9._-]+")
_ALLOWED_TRIGGERS: Final = frozenset({"pull_request", "push"})
_FORBIDDEN_WORDS: Final = (
    ("pull_request_target", "pull_request_target is forbidden"),
    ("workflow_run", "workflow_run is forbidden"),
    ("self-hosted", "a self-hosted runner is forbidden"),
    ("write-all", "write-all is forbidden"),
    ("secrets", "a reference to secrets is forbidden"),
)


@dataclass(frozen=True)
class Finding:
    line: int
    code: str
    message: str

    def __str__(self) -> str:
        return f"line {self.line}: {self.code}: {self.message}"


def _strip_comment(line: str) -> str:
    out: list[str] = []
    quote = ""
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            break
        out.append(ch)
    return "".join(out).rstrip()


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _block(lines: list[str], start: int) -> list[tuple[int, str]]:
    """The lines (index, text) indented deeper than line `start`, until the block ends."""
    base = _indent(lines[start])
    out: list[tuple[int, str]] = []
    for i in range(start + 1, len(lines)):
        text = lines[i]
        if not text.strip():
            continue
        if _indent(text) <= base:
            break
        out.append((i, text))
    return out


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def lint_workflow(text: str) -> list[Finding]:
    findings: list[Finding] = []

    def add(i: int, code: str, message: str) -> None:
        findings.append(Finding(i + 1, code, message))

    lines = [_strip_comment(line) for line in text.split("\n")]
    for i, line in enumerate(lines):
        if "\t" in line:
            add(i, "unreadable", "a tab character; the linter fails closed")
        if line.strip() == "---" and any(x.strip() for x in lines[:i]):
            add(i, "unreadable", "more than one YAML document")
        if re.search(r"(^|[\s:\[{,])[&*][A-Za-z0-9_-]+|(^|\s)!\S|<<\s*:", line):
            add(i, "unreadable", "an anchor, alias, tag or merge key; the linter fails closed")
        for word, message in _FORBIDDEN_WORDS:
            if re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", line):
                add(i, word.replace("-", "_"), message)

    _check_permissions(lines, add)
    _check_triggers(lines, add)
    _check_runners(lines, add)
    _check_uses(lines, add)
    return sorted(set(findings), key=lambda f: (f.line, f.code))


def _check_permissions(lines: list[str], add) -> None:  # type: ignore[no-untyped-def]
    top: int | None = None
    for i, line in enumerate(lines):
        match = _KEY_RE.match(line)
        if match and match["key"] == "permissions":
            if _indent(line) == 0:
                top = i
            _check_one_permissions(lines, i, match["rest"], add)
    if top is None:
        add(0, "permissions_missing", "no top-level permissions block")
        return
    rest = _KEY_RE.match(lines[top])["rest"].strip()  # type: ignore[index]
    pairs = _permission_pairs(lines, top, rest)
    if pairs.get("contents") != "read":
        add(top, "permissions_contents", "the top-level permissions must grant contents: read")


def _permission_pairs(lines: list[str], i: int, rest: str) -> dict[str, str]:
    pairs: dict[str, str] = {}
    rest = rest.strip()
    if rest.startswith("{") and rest.endswith("}"):
        for part in rest[1:-1].split(","):
            key, _, value = part.partition(":")
            if key.strip():
                pairs[_unquote(key)] = _unquote(value)
        return pairs
    if rest:
        return pairs  # a scalar such as read-all or write-all: no contents key
    for _, text in _block(lines, i):
        match = _KEY_RE.match(text)
        if match:
            pairs[match["key"]] = _unquote(match["rest"])
    return pairs


def _check_one_permissions(lines: list[str], i: int, rest: str, add) -> None:  # type: ignore[no-untyped-def]
    if rest.strip() and not rest.strip().startswith("{"):
        add(i, "permissions_scalar", "permissions must be an explicit mapping")
        return
    for key, value in _permission_pairs(lines, i, rest).items():
        if value not in ("read", "none"):
            add(i, "permissions_not_read", f"permission {key} is {value!r}; only read or none")


def _check_triggers(lines: list[str], add) -> None:  # type: ignore[no-untyped-def]
    found = False
    for i, line in enumerate(lines):
        match = _KEY_RE.match(line)
        if not match or _indent(line) != 0 or match["key"] not in ("on", "true"):
            continue
        found = True
        rest = match["rest"].strip()
        names: set[str] = set()
        if rest.startswith("[") and rest.endswith("]"):
            names = {_unquote(p) for p in rest[1:-1].split(",") if p.strip()}
        elif rest.startswith("{") and rest.endswith("}"):
            names = {_unquote(p.partition(":")[0]) for p in rest[1:-1].split(",") if p.strip()}
        elif rest:
            names = {_unquote(rest)}
        else:
            base = min((_indent(t) for _, t in _block(lines, i)), default=0)
            for _, text in _block(lines, i):
                key = _KEY_RE.match(text)
                if key and _indent(text) == base:
                    names.add(key["key"])
        if not names or not names <= _ALLOWED_TRIGGERS:
            add(i, "triggers", "only pull_request and push may trigger a workflow")
    if not found:
        add(0, "triggers", "no top-level `on:` block")


def _check_runners(lines: list[str], add) -> None:  # type: ignore[no-untyped-def]
    for i, line in enumerate(lines):
        match = _KEY_RE.match(line)
        if match and match["key"] == "runs-on":
            value = _unquote(match["rest"])
            if _HOSTED_RE.fullmatch(value) is None:
                add(i, "runner", "runs-on must be one GitHub-hosted label")


def _check_uses(lines: list[str], add) -> None:  # type: ignore[no-untyped-def]
    for i, line in enumerate(lines):
        match = _USES_RE.match(line)
        if not match:
            continue
        value = _unquote(match["value"])
        name, _, pin = value.partition("@")
        if not name or "/" not in name or name.startswith(("./", "docker:")):
            add(i, "uses_local", "only owner/repo actions pinned to a commit SHA")
            continue
        if _SHA_RE.fullmatch(pin) is None:
            add(i, "uses_not_sha", "an action must be pinned to exactly 40 lowercase hex chars")
        elif set(pin) == {"0"}:
            add(i, "placeholder", "the pin is the 40-zero placeholder; a human fills in the SHA")
        if name.lower() == "actions/checkout":
            step = _step_lines(lines, i)
            if not any(
                re.fullmatch(r"\s*[\"']?persist-credentials[\"']?\s*:\s*[\"']?false[\"']?\s*", s)
                for s in step
            ):
                add(i, "checkout_credentials", "checkout must set persist-credentials: false")


def _step_lines(lines: list[str], i: int) -> list[str]:
    """The lines of the step that holds line `i`: from its `- ` line to the next sibling."""
    start = i
    while start > 0 and not re.match(r"^\s*-\s", lines[start]):
        start -= 1
    base = _indent(lines[start])
    out = [lines[start]]
    for j in range(start + 1, len(lines)):
        text = lines[j]
        if text.strip() and _indent(text) <= base:
            break
        out.append(text)
    return out


def lint_workflow_file(path: Path) -> list[Finding]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return [Finding(0, "unreadable", "the file cannot be read as UTF-8")]
    return lint_workflow(text)


# --- the human settings checklist ----------------------------------------------------------------


@dataclass(frozen=True)
class ChecklistItem:
    key: str
    text: str


#: What the agent token cannot read (Administration read). A human checks each with their own
#: credentials (screenshot or API dump) and signs it. Nothing here is checked by the agent.
CHECKLIST_ITEMS: Final[tuple[ChecklistItem, ...]] = (
    ChecklistItem("workflow_permissions", "Default workflow permissions are read-only"),
    ChecklistItem("no_secrets", "No repository secrets and no organisation secrets reach the repo"),
    ChecklistItem("ruleset_no_bypass", "A ruleset on main has no bypass actors"),
    ChecklistItem("ruleset_pr_required", "The ruleset on main requires a pull request"),
    ChecklistItem("ruleset_no_force_push", "The ruleset on main blocks force-push"),
    ChecklistItem("ruleset_no_deletion", "The ruleset on main blocks deletion"),
    ChecklistItem("workflow_sha_filled", "The landed workflow file has a real 40-hex checkout SHA"),
)

_DATE_RE: Final = re.compile(r"\d{4}-\d{2}-\d{2}")
_LINE_RE: Final = re.compile(
    r"^\[(?P<key>[a-z_]+)\] attested-by: (?P<who>.*?) \| date: (?P<date>.*?) \| evidence: (?P<ev>.*)$"
)


def render_checklist() -> str:
    """The checklist as text for the human to fill in. Every line starts unattested."""
    out = [
        "T-05 settings checklist (sandbox repository). Filled in by a human with their own",
        "credentials. 'attested' means a human signed it; the agent verifies none of it.",
        "Fill in: attested-by: <your name> | date: YYYY-MM-DD | evidence: <screenshot or dump>",
        "",
    ]
    for item in CHECKLIST_ITEMS:
        out.append(f"# {item.text}")
        out.append(f"[{item.key}] attested-by:  | date:  | evidence: ")
    return "\n".join(out) + "\n"


def parse_checklist(text: str) -> dict[str, str]:
    """`{key: "attested" | "not attested"}` for every item. An item is attested only with a
    non-empty name, a valid date and non-empty evidence. There is no "verified" state."""
    state = {item.key: "not attested" for item in CHECKLIST_ITEMS}
    for line in text.splitlines():
        match = _LINE_RE.match(line.strip())
        if not match or match["key"] not in state:
            continue
        if (
            match["who"].strip()
            and _DATE_RE.fullmatch(match["date"].strip())
            and match["ev"].strip()
        ):
            state[match["key"]] = "attested"
    return state
