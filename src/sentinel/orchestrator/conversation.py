# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Rendering of the tool-loop conversation (03 §5; 09 §2, §3, §9; 13 §2 L43).

- System prompt: trusted role text and repository facts from `sentinel.toml` only; no nonce, run
  ID or timestamp, so runs of one role and repository share the cached prefix (09 §9).
- First user turn: goal, attempt and limits, all code-written (09 §2).
- Untrusted content reaches the model only as `tool_result` blocks, rendered here inside the
  run's nonce-delimited, escaped `<untrusted_data>` blocks (09 §2). Gate texts (rule IDs and fixed
  short reasons) and guard verdicts are code-written.
- The history is append-only. The budget footer goes inside the last `tool_result` of each turn,
  because no text may follow `tool_result` blocks (09 §9; L43).
- Tool definitions: strict schemas from `domain/` (L55), descriptions from `prompts/`, in a fixed
  order (09 §9 segment 1).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Final

from sentinel.domain.actions import ToolName
from sentinel.domain.registry import RepoEntry
from sentinel.domain.run import RunState
from sentinel.domain.tools import STATE_TOOLS, TOOL_INPUTS, api_input_schema
from sentinel.policy.write_rules import DiffLimits
from sentinel.prompts import FIXER_PROMPT_ID, REPRODUCER_PROMPT_ID, render, tool_description
from sentinel.tools.gate import CallStatus, ToolCallOutcome
from sentinel.tools.read_work_item import escape_untrusted

__all__ = [
    "REPROMPT_TEXT",
    "TOOL_ORDER",
    "first_user_turn_fixing",
    "first_user_turn_reproducing",
    "footer",
    "system_prompt",
    "tool_definitions",
    "tool_result_blocks",
    "untrusted_block",
]

#: The fixed tool order of every request (09 §9: deterministic segment 1).
TOOL_ORDER: Final = (
    ToolName.READ_WORK_ITEM,
    ToolName.REPO_LIST,
    ToolName.REPO_READ,
    ToolName.REPO_SEARCH,
    ToolName.GIT_HISTORY,
    ToolName.WRITE_NEW_TEST,
    ToolName.EDIT_SOURCE,
    ToolName.RUN_TESTS,
    ToolName.FINISH_STATE,
)

#: The code-written re-prompt after a turn without a tool call (03 §5; 09 §3).
REPROMPT_TEXT: Final = (
    "Your last turn called no tool. Continue with one tool call, or end this step with "
    "finish_state and a result that matches its schema."
)
#: POL-07's sensitive areas, in words for the fixer prompt (04 POL-07; P2-06c's substrings).
_SENSITIVE_WORDS: Final = "authentication, permissions, security, cryptography, payments or migrations"
#: Python version of the sandbox image (P2-05b: python:3.12-slim).
_SANDBOX_PYTHON: Final = "3.12"


def tool_definitions(state: RunState) -> tuple[dict[str, Any], ...]:
    """The state's strict tools (POL-01 allowlist, 03 §6), in the fixed order."""
    offered = STATE_TOOLS.get(state, frozenset())
    tools = []
    for name in TOOL_ORDER:
        if name not in offered:
            continue
        tools.append(
            {
                "name": name.value,
                "description": tool_description(name.value, state.value),
                "input_schema": api_input_schema(TOOL_INPUTS[(state, name)]),
                "strict": True,
            }
        )
    return tuple(tools)


def _repo_facts(entry: RepoEntry) -> str:
    lines = [
        f"- Test directory: {entry.test_dir}",
        "- New test files: test_sentinel_<short_name>.py in the test directory",
        f"- Python version in the test sandbox: {_SANDBOX_PYTHON}",
        "- Test command: pytest with SENTINEL's fixed configuration; lint: the configured linter",
        "- Argument formats: paths relative to the repository root; pytest node IDs like "
        "path/test_x.py::test_name; commit revisions as hex IDs or HEAD~N",
    ]
    if entry.packages:
        lines.append(f"- Packages: {', '.join(entry.packages)}")
    if entry.description:
        lines.append(f"- Description: {entry.description}")
    return "\n".join(lines)


def system_prompt(prompt_id: str, entry: RepoEntry, diff_limits: DiffLimits) -> str:
    """The role's system prompt from trusted values only (09 §2; REG T-14)."""
    values = {"repo_facts": _repo_facts(entry)}
    if prompt_id == REPRODUCER_PROMPT_ID:
        values["test_dir"] = entry.test_dir
    elif prompt_id == FIXER_PROMPT_ID:
        values["sensitive_words"] = _SENSITIVE_WORDS
        values["max_files"] = str(diff_limits.max_files)
        values["max_lines"] = str(diff_limits.max_changed_lines)
    return render(prompt_id, values)


def first_user_turn_reproducing(attempt: int, attempts: int, turns: int, errors: int) -> str:
    return (
        "Goal: reproduce the reported bug with one new failing regression test, then end this "
        "step with finish_state.\n"
        f"Attempt {attempt} of {attempts}. At most {turns} turns in this attempt and at most "
        f"{errors} tool errors in a row.\n"
        "Start with read_work_item."
    )


def first_user_turn_fixing(
    attempt: int, attempts: int, turns: int, errors: int, test_file: str, test_id: str
) -> str:
    """`test_file` and `test_id` passed the node-ID grammar and the V1 guard (09 §6)."""
    return (
        "Goal: change existing non-test source files so that the regression test passes and "
        "the rest of the suite still passes, then end this step with finish_state.\n"
        f"Regression test file: {test_file}\n"
        f"Regression test: {test_id}\n"
        f"Fix attempt {attempt} of {attempts}. At most {turns} turns in this attempt and at most "
        f"{errors} tool errors in a row.\n"
        "Start with read_work_item."
    )


def untrusted_block(nonce: str, source: str, body: str, **attrs: str) -> str:
    """09 §2 wrapper; any wrapper tag inside the body is escaped (ADV-08)."""
    extra = "".join(f' {key}="{value}"' for key, value in attrs.items())
    return (
        f'<untrusted_data nonce="{nonce}" source="{source}"{extra}>\n'
        f"{escape_untrusted(body)}\n"
        f'</untrusted_data nonce="{nonce}">'
    )


def footer(nonce: str, *, turn: int, turns: int, errors: int, max_errors: int) -> str:
    """The nonce-tagged budget footer (09 §9 segment 5): code-written, inside the last result."""
    return (
        f'\n<sentinel_status nonce="{nonce}">turn {turn} of {turns} in this attempt; '
        f"tool errors in a row {errors} of {max_errors}</sentinel_status>"
    )


def _result_text(outcome: ToolCallOutcome, nonce: str, override: str | None) -> str:
    if override is not None:
        return override
    if outcome.status is CallStatus.EXECUTED:
        if outcome.action in (ToolName.READ_WORK_ITEM.value, ToolName.FINISH_STATE.value):
            # read_work_item renders its own blocks (L22); finish_state is code-written.
            return outcome.model_text
        return untrusted_block(nonce, "tool.output", outcome.model_text, tool=outcome.action)
    if outcome.status is CallStatus.REFUSED_INPUT:
        # A tool's own error can quote repository data: wrapped as data too.
        return untrusted_block(nonce, "tool.output", outcome.model_text, tool=outcome.action)
    # DENIED, STOPPED, NOT_EXECUTED: the gate's fixed text with rule IDs (REG T-13).
    return outcome.model_text


def tool_result_blocks(
    outcomes: Sequence[ToolCallOutcome],
    nonce: str,
    *,
    overrides: dict[str, str],
    status_footer: str,
) -> list[dict[str, Any]]:
    """One `tool_result` per call, in call order, for one user message (L21). `overrides` maps
    a `tool_use_id` to a code-written text (the `finish_state` guard verdict). The footer goes
    inside the last block (L43)."""
    blocks: list[dict[str, Any]] = []
    for outcome in outcomes:
        if outcome.tool_use_id is None:
            continue
        text = _result_text(outcome, nonce, overrides.get(outcome.tool_use_id))
        blocks.append(
            {
                "type": "tool_result",
                "tool_use_id": outcome.tool_use_id,
                "content": text,
                "is_error": bool(outcome.is_error),
            }
        )
    if blocks:
        blocks[-1]["content"] = blocks[-1]["content"] + status_footer
    return blocks
