# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The workflow linter and the human settings checklist (P3-09; REG T-05; 15 L-H4, L-H14, L-H26).

**Fail closed by construction.** PyYAML is not in the lock, so the linter carries a small strict
parser for the subset of YAML that a sandbox-repository workflow needs: block mappings and block
sequences, plain and single-quoted scalars, double-quoted scalars WITHOUT escapes, and `|` / `>`
block scalars. Everything else is an `unreadable` finding and nothing else is checked: flow
collections (`{}`, `[]`), anchors, aliases, tags, merge keys, directives, a second document, tabs,
backslash escapes and line continuations in quoted scalars, multi-line plain scalars, complex
keys, duplicate keys, and non-plain keys. Because it never guesses, what it accepts has one
meaning in every YAML parser.

The checks run on the parsed tree (decoded keys and values, not text lines):

* top-level `permissions` is a mapping granting `contents: read`; every permission value, at the
  top and in every job, is `read` or `none`; a job without `permissions` inherits the top level;
* `on` is exactly `pull_request` and/or `push` (the key is accepted only spelled `on`; YAML 1.1
  spellings such as `On`, `true`, `yes` are findings);
* the keys at the top level, in a job and in a step are from a fixed schema; any other key (for
  example `secrets`, `container`, `services`, a job-level `uses`) is a finding;
* `runs-on` is one GitHub-hosted label; no `self-hosted`;
* no `${{ ... }}` expression that mentions `secrets` (case-insensitive), no key named `secrets`,
  anywhere, in any string, including a `run:` script and `with:` values;
* no `pull_request_target`, `workflow_run`, `self-hosted`, `write-all` in any key or value;
* every `uses:` is `owner/repo[/path]@<exactly 40 lowercase hex>`; tags and branches, the 40-zero
  placeholder of the P3-07 template, `./` and `docker://` are findings;
* every `actions/checkout` step (any spelling of the path) has `persist-credentials: false`
  directly in its own `with:` mapping.

The settings checklist covers what the agent token cannot read (Administration read). Every item
starts unattested. An item counts as "attested" only when a human wrote a name, a real date and
evidence; the report never says "verified".
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Final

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
_HOSTED_RE: Final = re.compile(r"(ubuntu|windows|macos)-[A-Za-z0-9._-]+")
_PLAIN_KEY_RE: Final = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
_BLOCK_HEADER_RE: Final = re.compile(r"[|>][+-]?[1-9]?[+-]?")
_EXPR_RE: Final = re.compile(r"\$\{\{(.*?)\}\}", re.DOTALL)
_BAD_CHARS_RE: Final = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f  ﻿]")
_FORBIDDEN_WORDS: Final = (
    ("pull_request_target", "pull_request_target is forbidden"),
    ("workflow_run", "workflow_run is forbidden"),
    ("self-hosted", "a self-hosted runner is forbidden"),
    ("write-all", "write-all is forbidden"),
)
_TOP_KEYS: Final = frozenset(
    {"name", "run-name", "on", "permissions", "env", "defaults", "concurrency", "jobs"}
)
_JOB_KEYS: Final = frozenset(
    {
        "name",
        "runs-on",
        "permissions",
        "needs",
        "if",
        "env",
        "defaults",
        "steps",
        "timeout-minutes",
        "strategy",
        "continue-on-error",
        "concurrency",
    }
)
_STEP_KEYS: Final = frozenset(
    {
        "name",
        "id",
        "if",
        "uses",
        "with",
        "run",
        "env",
        "shell",
        "working-directory",
        "continue-on-error",
        "timeout-minutes",
    }
)
_TRIGGER_KEYS: Final = frozenset({"pull_request", "push"})
_FILTER_KEYS: Final = frozenset(
    {"branches", "branches-ignore", "tags", "tags-ignore", "paths", "paths-ignore", "types"}
)
_YAML11_BOOLS: Final = frozenset({"on", "off", "true", "false", "yes", "no", "y", "n", "null", "~"})


@dataclass(frozen=True)
class Finding:
    line: int
    code: str
    message: str

    def __str__(self) -> str:
        return f"line {self.line}: {self.code}: {self.message}"


# --- the strict parser -------------------------------------------------------------------------


class _Unreadable(Exception):
    def __init__(self, line: int, message: str) -> None:
        super().__init__(message)
        self.line = line
        self.message = message


class _Map(dict[str, Any]):
    """A mapping that remembers each key's line and refuses a duplicate key."""

    def __init__(self, line: int) -> None:
        super().__init__()
        self.line = line
        self.key_lines: dict[str, int] = {}


class _Seq(list[Any]):
    def __init__(self, line: int) -> None:
        super().__init__()
        self.line = line
        self.item_lines: list[int] = []


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


class _Parser:
    def __init__(self, text: str) -> None:
        if _BAD_CHARS_RE.search(text.replace("\r\n", "\n").replace("\n", "")):
            raise _Unreadable(1, "a control or line-break character; the linter fails closed")
        if "\t" in text:
            raise _Unreadable(1, "a tab character; the linter fails closed")
        self.lines = text.replace("\r\n", "\n").split("\n")
        if any("\r" in line for line in self.lines):
            raise _Unreadable(1, "a bare carriage return; the linter fails closed")
        self.pos = 0
        self.started = False

    # -- helpers --

    def _sig(self) -> int | None:
        """Index of the next significant line (not blank, not comment-only), or None."""
        i = self.pos
        while i < len(self.lines):
            stripped = self.lines[i].strip()
            if stripped and not stripped.startswith("#"):
                content = self.lines[i]
                if _indent(content) == 0 and (content.startswith(("---", "...", "%"))):
                    if content.rstrip() == "---" and not self.started and i == self._first():
                        self.pos = i + 1
                        i = self.pos
                        continue
                    raise _Unreadable(i + 1, "a directive, a document marker or a second document")
                return i
            i += 1
        return None

    def _first(self) -> int:
        for index, line in enumerate(self.lines):
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                return index
        return len(self.lines)

    # -- scalars --

    def _scalar(self, text: str, line: int) -> str:
        """One scalar and an optional trailing comment. Raises for anything not simple."""
        text = text.strip()
        if not text:
            return ""
        first = text[0]
        if first == "'":
            out: list[str] = []
            i = 1
            while i < len(text):
                if text[i] == "'":
                    if text[i + 1 : i + 2] == "'":
                        out.append("'")
                        i += 2
                        continue
                    rest = text[i + 1 :].strip()
                    if rest and not rest.startswith("#"):
                        raise _Unreadable(line, "text after a quoted scalar")
                    return "".join(out)
                out.append(text[i])
                i += 1
            raise _Unreadable(line, "an unterminated or multi-line quoted scalar")
        if first == '"':
            end = text.find('"', 1)
            if end < 0:
                raise _Unreadable(line, "an unterminated or multi-line quoted scalar")
            body = text[1:end]
            if "\\" in body:
                raise _Unreadable(line, "a backslash escape in a double-quoted scalar")
            rest = text[end + 1 :].strip()
            if rest and not rest.startswith("#"):
                raise _Unreadable(line, "text after a quoted scalar")
            return body
        if first in "&*!|>%@`{}[]?,#":
            raise _Unreadable(line, "an anchor, alias, tag, flow collection or indicator")
        # a plain scalar: a comment starts at ' #'
        cut = re.search(r"\s#", text)
        value = (text[: cut.start()] if cut else text).rstrip()
        if ": " in value or value.endswith(":"):
            raise _Unreadable(line, "a colon in a plain scalar")
        return value

    def _key(self, content: str, line: int) -> tuple[str, str] | None:
        """(decoded key, rest after the colon) when `content` starts with `key:`, else None."""
        if content.startswith(("'", '"')):
            quote = content[0]
            i = 1
            key: list[str] = []
            while i < len(content):
                ch = content[i]
                if quote == '"' and ch == "\\":
                    raise _Unreadable(line, "a backslash escape in a key")
                if ch == quote:
                    if quote == "'" and content[i + 1 : i + 2] == "'":
                        key.append("'")
                        i += 2
                        continue
                    after = content[i + 1 :]
                    if after.startswith(":") and (len(after) == 1 or after[1] == " "):
                        return "".join(key), after[1:]
                    return None
                key.append(ch)
                i += 1
            raise _Unreadable(line, "an unterminated quoted key")
        match = _PLAIN_KEY_RE.match(content)
        if match is None:
            return None
        after = content[match.end() :]
        if after.startswith(":") and (len(after) == 1 or after[1] == " "):
            return match.group(0), after[1:]
        return None

    def _block_scalar(self, header: str, parent_indent: int, line: int) -> str:
        if not _BLOCK_HEADER_RE.fullmatch(header):
            raise _Unreadable(line, "an unsupported block scalar header")
        out: list[str] = []
        while self.pos < len(self.lines):
            raw = self.lines[self.pos]
            if raw.strip() and _indent(raw) <= parent_indent:
                break
            out.append(raw)
            self.pos += 1
        return "\n".join(out)

    # -- nodes --

    def parse(self) -> Any:
        i = self._sig()
        if i is None:
            raise _Unreadable(1, "an empty workflow")
        self.started = True
        node = self._node(0)
        j = self._sig()
        if j is not None:
            raise _Unreadable(j + 1, "unexpected indentation")
        return node

    def _node(self, min_indent: int) -> Any:
        i = self._sig()
        if i is None or _indent(self.lines[i]) < min_indent:
            return None
        ind = _indent(self.lines[i])
        content = self.lines[i].strip()
        if content == "-" or content.startswith("- "):
            return self._seq(ind)
        return self._map(ind)

    def _map(self, ind: int) -> _Map:
        first = self._sig()
        mapping = _Map((first or 0) + 1)
        while True:
            i = self._sig()
            if i is None:
                return mapping
            here = _indent(self.lines[i])
            if here < ind:
                return mapping
            if here > ind:
                raise _Unreadable(i + 1, "unexpected indentation")
            line = i + 1
            content = self.lines[i][ind:]
            if content.startswith("- "):
                return mapping
            parsed = self._key(content, line)
            if parsed is None:
                raise _Unreadable(line, "a line that is not a plain `key: value`")
            key, rest = parsed
            if key == "<<":
                raise _Unreadable(line, "a merge key")
            if key in mapping:
                raise _Unreadable(line, "a duplicate key")
            self.pos = i + 1
            mapping.key_lines[key] = line
            mapping[key] = self._value(rest, ind, line, same_indent_seq=True)

    def _value(self, rest: str, ind: int, line: int, *, same_indent_seq: bool) -> Any:
        rest = rest.strip()
        if rest.startswith("#"):
            rest = ""
        if not rest:
            j = self._sig()
            if j is None:
                return None
            nxt = _indent(self.lines[j])
            if nxt > ind:
                return self._node(ind + 1)
            if same_indent_seq and nxt == ind and self.lines[j].strip().startswith("- "):
                return self._seq(ind)
            return None
        if rest[0] in "|>":
            header = rest.split("#")[0].strip() if " #" in rest else rest
            return self._block_scalar(header, ind, line)
        value = self._scalar(rest, line)
        j = self._sig()
        if j is not None and _indent(self.lines[j]) > ind:
            raise _Unreadable(j + 1, "a multi-line plain scalar or stray indentation")
        return value

    def _seq(self, ind: int) -> _Seq:
        first = self._sig()
        seq = _Seq((first or 0) + 1)
        while True:
            i = self._sig()
            if i is None:
                return seq
            here = _indent(self.lines[i])
            raw = self.lines[i]
            if here < ind or not (raw.strip() == "-" or raw.strip().startswith("- ")):
                if here > ind:
                    raise _Unreadable(i + 1, "unexpected indentation")
                return seq
            if here > ind:
                raise _Unreadable(i + 1, "unexpected indentation")
            line = i + 1
            after = raw[ind + 1 :]
            seq.item_lines.append(line)
            if not after.strip() or after.strip().startswith("#"):
                self.pos = i + 1
                seq.append(self._value("", ind, line, same_indent_seq=False))
                continue
            offset = len(after) - len(after.lstrip(" "))
            inner = ind + 1 + offset
            body = after.lstrip(" ")
            if body[0] in "|>":
                self.pos = i + 1
                seq.append(self._block_scalar(body.split(" #")[0].strip(), ind, line))
                continue
            if body.startswith("- "):
                self.lines[i] = " " * inner + body
                seq.append(self._seq(inner))
                continue
            if self._key(body, line) is not None:
                self.lines[i] = " " * inner + body
                seq.append(self._map(inner))
                continue
            self.pos = i + 1
            seq.append(self._scalar(body, line))


# --- the checks --------------------------------------------------------------------------------


def lint_workflow(text: str) -> list[Finding]:
    try:
        tree = _Parser(text).parse()
    except _Unreadable as exc:
        return [Finding(exc.line, "unreadable", exc.message)]
    findings: list[Finding] = []

    def add(line: int, code: str, message: str) -> None:
        findings.append(Finding(line, code, message))

    if not isinstance(tree, _Map):
        return [Finding(1, "unreadable", "the workflow is not a mapping")]
    _walk_strings(tree, tree.line, add)
    _check_keys(tree, _TOP_KEYS, "top level", add)
    for key in tree:
        if key.lower() in _YAML11_BOOLS and key != "on":
            add(tree.key_lines[key], "unreadable", f"the key {key!r} is a YAML 1.1 boolean")
    _check_permissions(tree, add, top=True)
    _check_triggers(tree, add)
    jobs = tree.get("jobs")
    if not isinstance(jobs, _Map) or not jobs:
        add(tree.key_lines.get("jobs", 1), "unreadable", "jobs must be a non-empty mapping")
    else:
        for name, job in jobs.items():
            _check_job(name, job, jobs.key_lines[name], add)
    return sorted(set(findings), key=lambda f: (f.line, f.code))


def _walk_strings(node: Any, line: int, add: Any) -> None:
    """Every decoded key and every string value, anywhere, whatever the schema says."""
    if isinstance(node, _Map):
        for key, value in node.items():
            kline = node.key_lines.get(key, line)
            _check_string(key, kline, add, is_key=True)
            _walk_strings(value, kline, add)
    elif isinstance(node, _Seq):
        for index, value in enumerate(node):
            _walk_strings(value, node.item_lines[index], add)
    elif isinstance(node, str):
        _check_string(node, line, add, is_key=False)


def _check_string(text: str, line: int, add: Any, *, is_key: bool) -> None:
    lower = text.lower()
    if is_key and lower == "secrets":
        add(line, "secrets", "a key named secrets is forbidden")
    for match in _EXPR_RE.finditer(text):
        if "secrets" in match.group(1).lower():
            add(line, "secrets", "an expression that mentions secrets is forbidden")
    if "${{" in text and not _EXPR_RE.search(text) and "secrets" in lower:
        add(line, "secrets", "an unterminated expression that mentions secrets")
    for word, message in _FORBIDDEN_WORDS:
        if word in lower:
            add(line, word.replace("-", "_"), message)


def _check_keys(node: Any, allowed: frozenset[str], where: str, add: Any) -> None:
    if not isinstance(node, _Map):
        return
    for key in node:
        if key not in allowed:
            add(node.key_lines[key], "unknown_key", f"the key {key!r} is not allowed at {where}")


def _check_permissions(node: _Map, add: Any, *, top: bool) -> None:
    if "permissions" not in node:
        if top:
            add(node.line, "permissions_missing", "no top-level permissions block")
        return
    perms = node["permissions"]
    line = node.key_lines["permissions"]
    if not isinstance(perms, _Map):
        add(line, "permissions_scalar", "permissions must be an explicit mapping")
        if top:
            add(line, "permissions_contents", "the top-level permissions must grant contents: read")
        return
    for key, value in perms.items():
        if value not in ("read", "none"):
            add(
                perms.key_lines[key],
                "permissions_not_read",
                f"permission {key} is {value!r}; only read or none",
            )
    if top and perms.get("contents") != "read":
        add(line, "permissions_contents", "the top-level permissions must grant contents: read")


def _check_triggers(tree: _Map, add: Any) -> None:
    if "on" not in tree:
        add(1, "triggers", "no top-level `on:` block")
        return
    line = tree.key_lines["on"]
    trig = tree["on"]
    names: set[str] = set()
    if isinstance(trig, str):
        names = {trig}
    elif isinstance(trig, _Seq):
        if not all(isinstance(t, str) for t in trig):
            add(line, "triggers", "triggers must be plain names")
        names = {t for t in trig if isinstance(t, str)}
    elif isinstance(trig, _Map):
        names = set(trig)
        for key, value in trig.items():
            if value is not None and not isinstance(value, _Map):
                add(trig.key_lines[key], "triggers", "a trigger takes only a mapping of filters")
            elif isinstance(value, _Map):
                _check_keys(value, _FILTER_KEYS, "a trigger", add)
    else:
        add(line, "triggers", "the `on:` block is empty or unreadable")
    if not names or not names <= _TRIGGER_KEYS:
        add(line, "triggers", "only pull_request and push may trigger a workflow")


def _check_job(name: str, job: Any, line: int, add: Any) -> None:
    if not isinstance(job, _Map):
        add(line, "unreadable", f"job {name!r} is not a mapping")
        return
    _check_keys(job, _JOB_KEYS, f"job {name!r}", add)
    _check_permissions(job, add, top=False)  # absent: inherits the validated top level
    runner = job.get("runs-on")
    if not isinstance(runner, str) or _HOSTED_RE.fullmatch(runner) is None:
        add(job.key_lines.get("runs-on", line), "runner", "runs-on must be one GitHub-hosted label")
    steps = job.get("steps")
    if not isinstance(steps, _Seq) or not steps:
        add(job.key_lines.get("steps", line), "unreadable", "steps must be a non-empty list")
        return
    for index, step in enumerate(steps):
        _check_step(step, steps.item_lines[index], add)


def _check_step(step: Any, line: int, add: Any) -> None:
    if not isinstance(step, _Map):
        add(line, "unreadable", "a step is not a mapping")
        return
    _check_keys(step, _STEP_KEYS, "a step", add)
    if "uses" not in step:
        return
    uses = step["uses"]
    uline = step.key_lines["uses"]
    if not isinstance(uses, str) or "@" not in uses:
        add(uline, "uses_not_sha", "an action must be pinned to exactly 40 lowercase hex chars")
        return
    path, _, pin = uses.rpartition("@")
    if not path or "/" not in path.strip("/") or path.startswith(("./", "docker:", "/")):
        add(uline, "uses_local", "only owner/repo actions pinned to a commit SHA")
        return
    if _SHA_RE.fullmatch(pin) is None:
        add(uline, "uses_not_sha", "an action must be pinned to exactly 40 lowercase hex chars")
    elif set(pin) == {"0"}:
        add(uline, "placeholder", "the pin is the 40-zero placeholder; a human fills in the SHA")
    parts = [p for p in path.lower().split("/") if p]
    if parts[:2] == ["actions", "checkout"]:
        with_block = step.get("with")
        ok = isinstance(with_block, _Map) and with_block.get("persist-credentials") == "false"
        if not ok:
            add(uline, "checkout_credentials", "checkout must set persist-credentials: false")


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
    ChecklistItem(
        "no_environment_secrets", "No environment secrets or variables exist in the repo"
    ),
    ChecklistItem(
        "no_pr_approval", "'Allow GitHub Actions to create and approve pull requests' is off"
    ),
    ChecklistItem(
        "fork_pr_approval", "Fork pull-request workflows need approval, or are not run at all"
    ),
    ChecklistItem(
        "no_self_hosted_runners", "No self-hosted runner and no runner group is attached"
    ),
    ChecklistItem("ruleset_no_bypass", "A ruleset on main has no bypass actors"),
    ChecklistItem("ruleset_pr_required", "The ruleset on main requires a pull request"),
    ChecklistItem("ruleset_no_force_push", "The ruleset on main blocks force-push"),
    ChecklistItem("ruleset_no_deletion", "The ruleset on main blocks deletion"),
    ChecklistItem(
        "token_scope",
        "The agent token has no `workflows` permission, no Administration, and expires within 7 days",
    ),
    ChecklistItem(
        "workflow_sha_real",
        "The checkout SHA in the landed workflow is the commit of an official actions/checkout "
        "release tag, confirmed by the human (for example with `git ls-remote --tags`); the "
        "linter checks only the form",
    ),
)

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


def _real_date(value: str) -> bool:
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None:
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def parse_checklist(text: str) -> dict[str, str]:
    """`{key: "attested" | "not attested"}` for every item. An item is attested only with a
    non-empty name, a real date and non-empty evidence. There is no "verified" state."""
    state = {item.key: "not attested" for item in CHECKLIST_ITEMS}
    for line in text.splitlines():
        match = _LINE_RE.match(line.strip())
        if not match or match["key"] not in state:
            continue
        if match["who"].strip() and _real_date(match["date"].strip()) and match["ev"].strip():
            state[match["key"]] = "attested"
    return state
