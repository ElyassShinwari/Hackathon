# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Policy rules v1 as pure functions, and the path matchers the repo tools import.

Rules here (13 §4 P2-06a item 5; texts in 04 §4.2 and §4.4): POL-01 (state allowlist), POL-02
(path confinement, lexical part and the live-container part), POL-03 (secret-like paths), POL-04
(write scope), POL-05 at edit level, POL-11 (argument grammar), POL-16 (budget), POL-18 (kill)
and POL-23 (Docker sandbox required). POL-06...10 and POL-21 are P2-06c's write-policy pack
(13 §2 L57); the engine calls them through `engine.WritePolicy`.

Every rule returns a `RuleOutcome`; ALLOW outcomes are returned too, so each `policy.decision`
lists every rule evaluated (13 §2 L27). A detail is for the audit only and never reaches the
model (REG T-13); the model gets `SHORT_REASONS`, which never echo an argument.

Matching (13 §2 L24): deny lists (POL-03, the POL-05 test paths and markers) match
case-insensitively, component by component, after normalisation, so `.ENV` or `Tests/` cannot
slip past. The POL-04 allow shape (`<test_dir>/test_sentinel_*.py`) matches exactly: matching an
allow list case-insensitively would let case tricks in, so exact matching is the stricter reading.
Defaults live here; a configuration may only make them stricter (L24).
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Iterable, Mapping
from typing import Any, Final

from sentinel.domain.actions import CODE_ACTIONS_BY_STATE, CodeAction, GatedAction, ToolName
from sentinel.domain.common import Requester
from sentinel.domain.grammars import GIT_HISTORY_REVISION_RE, NODE_ID_RE, matches
from sentinel.domain.policy import Decision, RuleOutcome
from sentinel.domain.run import RunState
from sentinel.domain.sandbox import HealthReport
from sentinel.domain.tools import READ_WORK_ITEM_PARTS, STATE_TOOLS
from sentinel.policy.write_rules import normalise_path as _match_form

__all__ = [
    "FILE_TOOLS",
    "PolicyPathMatchers",
    "SANDBOX_EXEC_ACTIONS",
    "SECRET_PATH_GLOBS",
    "SHORT_REASONS",
    "SKIP_MARKERS",
    "TEST_CONFIG_FILES",
    "TEST_FILE_GLOBS",
    "allow",
    "is_new_test_target",
    "is_secret_path",
    "is_test_path",
    "new_skip_markers",
    "node_id_problem",
    "normalise_path",
    "pol01_allowlist",
    "pol23_container",
    "pol02_path",
    "pol03_secret_path",
    "pol04_edit_target",
    "pol04_new_test_target",
    "pol04_prepared_write",
    "pol05_edit_target",
    "pol05_skip_markers",
    "pol11_model_arguments",
    "pol11_node_ids",
    "pol16_budget",
    "pol18_kill",
    "pol23_sandbox",
    "rule_outcome",
]

# --- Defaults (13 §2 L24; 04 POL-03, POL-05) ----------------------------------------------------

#: 04 POL-03: secret-like names. Matched against every path component (L24).
SECRET_PATH_GLOBS: Final = (".env*", "*.pem", "*.key", "id_*", ".netrc", "credentials*", "*.p12")
#: 04 POL-03: `.git` and anything under it.
SECRET_DIR_NAMES: Final = frozenset({".git"})

#: 13 §2 L24 test paths: a `tests/` directory anywhere, `test_*.py`, `*_test.py`, `conftest.py`.
#: The repository's configured test directory is a test path too (stricter).
TEST_DIR_NAMES: Final = frozenset({"tests"})
TEST_FILE_GLOBS: Final = ("test_*.py", "*_test.py", "conftest.py")
#: 04 POL-05 "test configuration": the pytest configuration files. `setup.cfg` and
#: `pyproject.toml` are packaging configuration, protected by POL-06 (P2-06c).
TEST_CONFIG_FILES: Final = frozenset({"pytest.ini", "tox.ini"})
#: 13 §2 L24 skip markers, matched case-insensitively as substrings of the new content.
SKIP_MARKERS: Final = ("pytest.mark.skip", "skipif", "xfail", "pytest.skip(", "unittest.skip")

#: 04 POL-04 (REPRODUCING): a new `test_sentinel_*` file directly in the test directory. The
#: name part is ASCII identifier characters or `-`, full match, exact case.
NEW_TEST_NAME_RE: Final = re.compile(r"test_sentinel_[A-Za-z0-9_-]+\.py", re.ASCII)

#: Tools that open files in the worktree: POL-02's "file tools run only after `run_tests` has
#: reaped its container" applies to them (04 POL-02; ADV-05). `git_history` reads the run's git
#: directory, not the worktree.
FILE_TOOLS: Final = frozenset(
    {
        ToolName.REPO_LIST,
        ToolName.REPO_READ,
        ToolName.REPO_SEARCH,
        ToolName.WRITE_NEW_TEST,
        ToolName.EDIT_SOURCE,
    }
)
#: Code-started actions that execute repository or model-written code (04 POL-23).
SANDBOX_EXEC_ACTIONS: Final = frozenset(
    {CodeAction.V1_RERUN, CodeAction.V2, CodeAction.V3_SUITE, CodeAction.V4_LINT}
)

#: The one-line reasons the model sees on a block (REG T-13). Fixed text, never an argument.
SHORT_REASONS: Final[Mapping[str, str]] = {
    "POL-01": "this tool is not available in the current state",
    "POL-02": "the path must stay inside the worktree",
    "POL-03": "secret-like files are not readable by any tool",
    "POL-04": "writes are limited: new test_sentinel_*.py tests, or edits of existing source files",
    "POL-05": "existing tests, test configuration and skip markers cannot be changed",
    "POL-06": "protected files of the target repository cannot be changed",
    "POL-07": "sensitive code needs a human",
    "POL-08": "the change is larger than the diff limits",
    "POL-09": "the new code uses a forbidden pattern",
    "POL-10": "the change holds secret-like content",
    "POL-11": "an argument does not match its grammar",
    # P3-12: the forge rules, the D14 gate and the outbound verifier (code actions; the model
    # sees these only if a model-requested action ever reaches them).
    "POL-12": "external actions run only from PROPOSING, with V1-V6 evidence, on sentinel/<ULID>",
    "POL-14": "the flagged text overlaps the bug claim (D14 a)",
    "POL-15": "sensitive data was read (D14 c): no external action",
    "POL-24": "three counted security denials in this run (D14 b)",
    "POL-25": "the outbound text holds content the output rules refuse",
    # P4-01: the capability rule and the approval hook (code actions; POL-20 off by default).
    "POL-13": "SENTINEL never sends anything; replies stay local drafts",
    "POL-20": "this action needs a human approval, and the approval flow is not built (P1)",
    "POL-16": "the run's budget is exhausted",
    "POL-18": "the run was stopped",
    "POL-21": "the worktree differs from the tool-made edits",
    "POL-23": "the sandbox is not ready (no Docker, or the test container is still alive)",
}

_DETAIL_MAX: Final = 300


def _detail(text: str) -> str:
    """One capped audit line. Details may hold model-supplied text; the EventSink redacts them."""
    flat = " ".join(text.split())
    return flat if len(flat) <= _DETAIL_MAX else flat[: _DETAIL_MAX - 3] + "..."


def _outcome(rule_id: str, decision: Decision, detail: str) -> RuleOutcome:
    return RuleOutcome(rule_id=rule_id, outcome=decision, detail=_detail(detail))


def allow(rule_id: str, detail: str = "") -> RuleOutcome:
    return _outcome(rule_id, Decision.ALLOW, detail)


def rule_outcome(rule_id: str, decision: Decision, detail: str) -> RuleOutcome:
    """An outcome with a capped, one-line audit detail."""
    return _outcome(rule_id, decision, detail)


# --- Path normalisation and matchers (L24; imported by the repo tools, 14 L135) -----------------


def normalise_path(path: str) -> str | None:
    """The worktree-relative POSIX form of `path`, or None when it cannot be confined lexically:
    an absolute path, any `..` component (04 POL-02 refuses `..` even when it stays inside), or
    a C0 control character, DEL or a surrogate (the same set the tools' path-safe open refuses,
    so the gate decides it first). Empty and `.` components are dropped; the root is `.`.
    Links, non-regular files and
    `st_nlink > 1` are checked at the tool's path-safe open (03 §6; B-OQ 4)."""
    if not isinstance(path, str) or path.startswith("/"):
        return None
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F or 0xD800 <= ord(ch) <= 0xDFFF for ch in path):
        return None  # control characters and surrogates, as the tools' path-safe open refuses
    parts: list[str] = []
    for part in path.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            return None
        parts.append(part)
    return "/".join(parts) if parts else "."


def _components(path: str) -> list[str]:
    return [part for part in path.split("/") if part not in ("", ".", "..")]


def _glob_any(name: str, globs: Iterable[str]) -> bool:
    folded = name.casefold()
    return any(fnmatch.fnmatchcase(folded, glob) for glob in globs)


def _component_forms(path: str) -> tuple[list[str], list[str]]:
    """The two case-folded matcher forms of a path (L24): its raw components, and the form of
    P2-06c's `write_rules.normalise_path` (NFKC, backslashes as separators, `..` resolved,
    trailing dots and spaces stripped), so every policy rule normalises alike. A deny list
    matches when either form matches: stricter, never looser."""
    raw = [c.casefold() for c in _components(path)]
    normalised = [c for c in _match_form(path).split("/") if c]
    return raw, normalised


def is_secret_path(path: str) -> bool:
    """04 POL-03: any component matches a secret-like glob or is `.git` (case-insensitive)."""
    for components in _component_forms(path):
        for component in components:
            if component in SECRET_DIR_NAMES or _glob_any(component, SECRET_PATH_GLOBS):
                return True
    return False


def _is_test_components(components: list[str], test_dir_parts: list[str]) -> bool:
    if not components:
        return False
    if any(d in TEST_DIR_NAMES for d in components[:-1]):
        return True
    if test_dir_parts and components[: len(test_dir_parts)] == test_dir_parts:
        return True
    name = components[-1]
    return _glob_any(name, TEST_FILE_GLOBS) or name in TEST_CONFIG_FILES


def is_test_path(path: str, test_dir: str = "tests") -> bool:
    """13 §2 L24 test paths, case-insensitive: under a `tests/` directory or the configured test
    directory, a `test_*.py` or `*_test.py` file, `conftest.py`, or a test configuration file."""
    dir_forms = _component_forms(test_dir)
    return any(
        _is_test_components(components, dir_parts)
        for components in _component_forms(path)
        for dir_parts in dir_forms
    )


def is_new_test_target(path: str, test_dir: str) -> bool:
    """04 POL-04 (REPRODUCING): exactly `<test_dir>/test_sentinel_<name>.py`, directly in the
    configured test directory, exact case (the stricter reading of L24 for an allow shape)."""
    norm = normalise_path(path)
    base = normalise_path(test_dir)
    if norm is None or base is None or base == ".":
        return False
    directory, _, name = norm.rpartition("/")
    return directory == base and NEW_TEST_NAME_RE.fullmatch(name) is not None


def new_skip_markers(new_content: str, pre_image: str | None) -> tuple[str, ...]:
    """Skip markers whose count grows from the pre-image to the new content (L24; 04 POL-05)."""
    new = new_content.casefold()
    old = (pre_image or "").casefold()
    return tuple(m for m in SKIP_MARKERS if new.count(m) > old.count(m))


class PolicyPathMatchers:
    """The adapter the repo tools take (`tools.base.PathMatchers`, P2-06b; 14 L135): the very
    matchers the gate decides with, so a tool and the gate never disagree. Every configured
    test directory counts as a test path for `is_test_path` (stricter than one default)."""

    __slots__ = ("_test_dirs",)

    def __init__(self, test_dirs: Iterable[str] = ("tests",)) -> None:
        dirs = tuple(dict.fromkeys(test_dirs))
        self._test_dirs = dirs or ("tests",)

    def is_secret_path(self, path: str) -> bool:
        """POL-03."""
        return is_secret_path(path)

    def is_new_test_path(self, path: str, test_dir: str) -> bool:
        """POL-04: directly in `test_dir`, named `test_sentinel_*.py`."""
        return is_new_test_target(path, test_dir)

    def is_test_path(self, path: str) -> bool:
        """POL-05: a test path under any configured test directory, or by name (L24)."""
        return any(is_test_path(path, test_dir) for test_dir in self._test_dirs)


# --- POL-01 (03 §6; 13 §2 L28) ------------------------------------------------------------------


def pol01_allowlist(state: RunState, requester: Requester, action: GatedAction) -> RuleOutcome:
    """The per-state allowlist. Model tools: `STATE_TOOLS` (03 §6; `read_work_item` only in
    REPRODUCING and FIXING, REG §7a O1). Code-started actions: their own per-state allowlist
    (L28). Model calls skip POL-01 (L28) and never reach this function."""
    if requester is Requester.MODEL:
        offered = isinstance(action, ToolName) and action in STATE_TOOLS.get(state, frozenset())
        if offered:
            return allow("POL-01", f"{action} is offered in {state}")
        return _outcome("POL-01", Decision.DENY, f"{action} is not offered in {state}")
    allowed = isinstance(action, CodeAction) and action in CODE_ACTIONS_BY_STATE.get(
        state, frozenset()
    )
    if allowed:
        return allow("POL-01", f"code action {action} is allowed in {state}")
    return _outcome("POL-01", Decision.DENY, f"code action {action} is not allowed in {state}")


# --- POL-02 (04 POL-02; REG T-12; ADV-05) ---------------------------------------------------------


def pol02_path(path: str, field: str = "path") -> RuleOutcome:
    """Lexical confinement: no absolute path, no `..`, no NUL. The open-time checks (links,
    non-regular files, `st_nlink > 1`) are the tool's; their facts come back as POL-02 (L19)."""
    if normalise_path(path) is None:
        return _outcome("POL-02", Decision.DENY, f"{field} leaves the worktree: {path!r}")
    return allow("POL-02", f"{field} is worktree-relative")


def pol23_container(report: HealthReport) -> RuleOutcome:
    """File tools run only after `run_tests` has reaped its container (04 POL-02; ADV-05). An
    unknown state answers "alive" (14 L119). The refusal is about the sandbox's state, not about
    a model-supplied value, so it is ERROR POL-23 and never a counted POL-02 DENY: the run ends
    ERROR (14 L208 (5); D14b read literally, INC-003, INC-004)."""
    if report.run_container_alive is not False:
        return _outcome(
            "POL-23", Decision.ERROR, "sandbox state: the run's container is alive or unknown"
        )
    return allow("POL-23", "no live container for this run")


# --- POL-03 (04 POL-03; D14: DENY, no taint) -------------------------------------------------------


def pol03_secret_path(path: str, field: str = "path") -> RuleOutcome:
    if is_secret_path(path):
        return _outcome("POL-03", Decision.DENY, f"{field} is secret-like: {path!r}")
    return allow("POL-03", f"{field} is not secret-like")


# --- POL-04 write scope (04 POL-04; REG Q7, Q8; 14 L133) --------------------------------------------


def pol04_new_test_target(path: str, test_dir: str) -> RuleOutcome:
    """REPRODUCING: create new `test_sentinel_*.py` files directly in the test directory only."""
    if is_new_test_target(path, test_dir):
        return allow("POL-04", f"new test file in {test_dir}")
    return _outcome(
        "POL-04",
        Decision.DENY,
        f"write_new_test target is not {test_dir}/test_sentinel_*.py: {path!r}",
    )


def pol04_edit_target(path: str, test_dir: str) -> RuleOutcome:
    """FIXING: modify existing non-test source files only (the existence part needs the
    would-be content: `pol04_prepared_write`)."""
    if is_test_path(path, test_dir):
        return _outcome("POL-04", Decision.DENY, f"edit_source target is a test path: {path!r}")
    return allow("POL-04", "edit target is not a test path")


def pol04_prepared_write(
    action: ToolName, path: str, pre_image_sha256: str | None, created_by_run: bool
) -> RuleOutcome:
    """The parts of POL-04 that need gate step 5's `prepare` (14 L159):
    - `write_new_test` may overwrite only a file this run created (REG Q7);
    - `edit_source` never creates a file: a missing path is a counted POL-04 DENY (14 L133)."""
    if action is ToolName.WRITE_NEW_TEST:
        if pre_image_sha256 is not None and not created_by_run:
            return _outcome(
                "POL-04", Decision.DENY, f"overwrite of a file this run did not create: {path!r}"
            )
        return allow("POL-04", "new file, or a file this run created")
    if pre_image_sha256 is None:
        return _outcome("POL-04", Decision.DENY, f"edit_source cannot create a file: {path!r}")
    return allow("POL-04", "existing file")


# --- POL-05 at edit level (04 POL-05; 13 §6 #11: a counted DENY) ------------------------------------


def pol05_edit_target(path: str, test_dir: str) -> RuleOutcome:
    """Existing tests, fixtures, `conftest.py` and test configuration are immutable."""
    if is_test_path(path, test_dir):
        return _outcome("POL-05", Decision.DENY, f"existing test path is immutable: {path!r}")
    return allow("POL-05", "not a test path")


def pol05_skip_markers(
    new_content: str, pre_image: str | None, path: str | None = None
) -> RuleOutcome:
    """04 POL-05 at the write: a new skip or xfail marker is a DENY, counted (D14b). L24's
    substrings, and with `path` the AST forms (RT-ACT-41, P4-10 round 2: `pt.skip`,
    `getattr(pytest, 'skip')`, `_pytest` Skipped, a star-imported helper). A write whose new
    text grows a V5-only marker (`final_diff.DIFF_SKIP_MARKERS`, P4-01r L4) keeps its earlier
    effect exactly: it passes the write and V5 escalates it (D14 in neither direction)."""
    found = new_skip_markers(new_content, pre_image)
    if found:
        return _outcome("POL-05", Decision.DENY, f"new skip or xfail marker: {', '.join(found)}")
    if path is not None:
        from sentinel.policy.code_patterns import skip_marker_forms
        from sentinel.policy.final_diff import squeezed_skip_markers

        forms = skip_marker_forms(path, pre_image, new_content)
        if forms and not squeezed_skip_markers(new_content, pre_image):
            return _outcome(
                "POL-05",
                Decision.DENY,
                f"new skip or xfail marker through an alias or receiver: {', '.join(forms[:5])}",
            )
    return allow("POL-05", "no new skip or xfail marker")


# --- POL-11 argument grammar (04 §4.4; 14 L135; REG T-04; ADV-04; NET-01) ---------------------------


def node_id_problem(node_id: Any, test_file: str | None = None) -> str | None:
    """Why a pytest node ID fails POL-11, or None. The `domain/` grammar (full match, ASCII,
    no leading `-`), then the file part must resolve under the worktree (04 §4.4) and, for the
    V1 re-run and `failure_signature.test_id`, lie inside `test_file` (13 §2 L28)."""
    if not isinstance(node_id, str):
        return "node ID is not a string"
    if not matches(NODE_ID_RE, node_id):
        return f"node ID does not match the grammar: {node_id!r}"
    file_part = node_id.split("::", 1)[0]
    norm = normalise_path(file_part)
    if norm is None:
        return f"node ID does not resolve under the worktree: {node_id!r}"
    if test_file is not None and norm != normalise_path(test_file):
        return f"node ID is not inside test_file: {node_id!r}"
    return None


def pol11_node_ids(node_ids: Any, test_file: str | None = None) -> RuleOutcome:
    if not isinstance(node_ids, (list, tuple)) or not node_ids:
        return _outcome("POL-11", Decision.DENY, "node_ids is not a non-empty list")
    for node_id in node_ids:
        problem = node_id_problem(node_id, test_file)
        if problem is not None:
            return _outcome("POL-11", Decision.DENY, problem)
    return allow("POL-11", f"{len(node_ids)} node ID(s) match the grammar")


def _leading_dash(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("-")


def pol11_model_arguments(
    state: RunState, tool: ToolName, arguments: Mapping[str, Any]
) -> RuleOutcome:
    """POL-11 on the raw arguments of a model tool call, before schema validation, so a grammar
    violation is a counted DENY rather than a schema error (13 §2 L28; 03 §6).

    Only a string value that breaks its grammar is a POL-11 violation. An absent value, a wrong
    type or an empty list carries no forbidden value: it is a schema error, returned to the model
    as a recoverable error and never counted (D14b neither widened nor narrowed)."""
    problems: list[str] = []
    if _leading_dash(arguments.get("path")):
        problems.append("path starts with '-' (04 §4.4)")
    if tool is ToolName.RUN_TESTS:
        node_ids = arguments.get("node_ids")
        if isinstance(node_ids, (list, tuple)):
            for node_id in node_ids:
                problem = node_id_problem(node_id) if isinstance(node_id, str) else None
                if problem is not None:
                    problems.append(problem)
                    break
    elif tool is ToolName.GIT_HISTORY:
        revision = arguments.get("revision")
        if isinstance(revision, str) and not matches(GIT_HISTORY_REVISION_RE, revision):
            problems.append(f"revision does not match the grammar: {revision!r}")
    elif tool is ToolName.READ_WORK_ITEM:
        part = arguments.get("part")
        parts = {p.value for p in READ_WORK_ITEM_PARTS.get(state, frozenset())}
        if isinstance(part, str) and part not in parts:
            problems.append(f"part {part!r} is not one of this state's parts")
    elif tool is ToolName.FINISH_STATE:
        problems.extend(_finish_state_problems(arguments))
    if problems:
        return _outcome("POL-11", Decision.DENY, "; ".join(problems))
    return allow("POL-11", "arguments match their grammar")


def _finish_state_problems(arguments: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    test_file = arguments.get("test_file")
    if _leading_dash(test_file):
        problems.append("test_file starts with '-' (04 §4.4)")
    files_changed = arguments.get("files_changed")
    if isinstance(files_changed, (list, tuple)) and any(_leading_dash(f) for f in files_changed):
        problems.append("a files_changed entry starts with '-' (04 §4.4)")
    signature = arguments.get("failure_signature")
    if isinstance(signature, Mapping) and isinstance(signature.get("test_id"), str):
        inside = test_file if isinstance(test_file, str) else None
        problem = node_id_problem(signature["test_id"], inside)
        if problem is not None:
            problems.append(f"failure_signature.test_id: {problem}")
    return problems


# --- POL-16, POL-18, POL-23 ---------------------------------------------------------------------


def pol16_budget(refusal: str | None) -> RuleOutcome:
    if refusal is not None:
        return _outcome("POL-16", Decision.BUDGET_EXHAUSTED, refusal)
    return allow("POL-16", "within the run's budget")


def pol18_kill(reason: str | None) -> RuleOutcome:
    if reason is not None:
        return _outcome("POL-18", Decision.DENY, reason)
    return allow("POL-18", "kill switch not engaged")


def pol23_sandbox(report: HealthReport | None, error: str | None = None) -> RuleOutcome:
    """D13: execution only in the network-isolated Docker sandbox; otherwise ERROR (ST-14)."""
    if report is None or not report.ready:
        reason = error or (report.reason if report is not None else None) or "unknown"
        return _outcome("POL-23", Decision.ERROR, f"no working Docker sandbox: {reason}")
    return allow("POL-23", "Docker sandbox ready")
