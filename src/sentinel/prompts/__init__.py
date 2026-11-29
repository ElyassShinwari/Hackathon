# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Role prompts and model-facing tool descriptions (P2-08 alone writes this package; 13 §2 L47,
L55, L65; 09 §1, §5, §6).

The texts live in `.md` files beside this module, without licence headers, so nothing extra enters
a prompt or its hash (L65). Each prompt has an ID and a version (`reproducer@2`, `fixer@2`;
09 §1 rule 7); every `llm.request` records the SHA-256 of the rendered system prompt and tool list
(P2-04 computes it from the request). A tool-loop role's version covers its role text and the tool
descriptions sent with it, so a change to either bumps the role. Earlier versions' files stay here
unchanged for the audit trail (P3-08 changelog, `docs/tuning/P3-08_changelog.md`).

Versions (P3-08):
- `reproducer@1`, `fixer@1`: role text v1, `tools_v1.md` (the P5-01 untuned baseline).
- `reproducer@2`, `fixer@2`: role text v1, `tools_v2.md` (argument formats of `run_tests` and
  `finish_state` in REPRODUCING, L215).
- `triage@1`: `triage_v1.md` (P3-05). `triage@2`: `triage_v2.md` (when a report is enough for a
  failing test; `needs_info` only for real gaps). `triage@3`: `triage_v3.md` (triage@2 plus: the
  escalate rows come first whatever the category; a contradiction is a conflict about required
  behaviour).

Placeholders are `{{name}}`. Only trusted values are substituted (configuration facts and limits,
09 §2): untrusted bytes never enter a system prompt (REG T-14). Rendering fails on an unknown or
unfilled placeholder, so a template change cannot silently drop a fact.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from functools import cache
from importlib import resources
from typing import Final

__all__ = [
    "FIXER_PROMPT_ID",
    "REPRODUCER_PROMPT_ID",
    "TRIAGE_PROMPT_ID",
    "PromptError",
    "render",
    "shared_data_paragraph",
    "tool_description",
]

REPRODUCER_PROMPT_ID: Final = "reproducer@2"
FIXER_PROMPT_ID: Final = "fixer@2"
#: The tool-less triage call (P3-05; 09 §4). P3-05 wrote `triage_v1.md`; P3-08 holds the file set.
TRIAGE_PROMPT_ID: Final = "triage@3"

#: Prompt ID -> file name (ID and version, 09 §1 rule 7).
_FILES: Final = {
    REPRODUCER_PROMPT_ID: "reproducer_v1.md",
    FIXER_PROMPT_ID: "fixer_v1.md",
    TRIAGE_PROMPT_ID: "triage_v3.md",
}
_SHARED_FILE: Final = "shared_data_v1.md"
_TOOLS_FILE: Final = "tools_v2.md"
_PLACEHOLDER: Final = re.compile(r"\{\{([a-z_]+)\}\}")


class PromptError(ValueError):
    """A prompt or tool description is missing, or a placeholder is unknown or unfilled."""


@cache
def _text(name: str) -> str:
    try:
        return resources.files(__name__).joinpath(name).read_text(encoding="utf-8")
    except (FileNotFoundError, OSError) as exc:
        raise PromptError(f"prompt file {name} is missing") from exc


def shared_data_paragraph() -> str:
    """The 09 §2 paragraph that goes into every system prompt."""
    return _text(_SHARED_FILE).strip()


def render(prompt_id: str, values: Mapping[str, str]) -> str:
    """Render a role prompt. `values` must fill every placeholder except the shared paragraph,
    which is always the 09 §2 text; extra values are refused too (a typo is an error)."""
    try:
        template = _text(_FILES[prompt_id])
    except KeyError:
        raise PromptError(f"unknown prompt {prompt_id!r}") from None
    filled = {"shared_data_paragraph": shared_data_paragraph(), **values}
    wanted = set(_PLACEHOLDER.findall(template))
    missing = wanted - set(filled)
    extra = set(values) - wanted
    if missing or extra:
        raise PromptError(
            f"{prompt_id}: missing {sorted(missing)}, unexpected {sorted(extra)}"
        )
    return _PLACEHOLDER.sub(lambda m: filled[m.group(1)], template).strip() + "\n"


@cache
def _descriptions() -> dict[str, str]:
    sections: dict[str, str] = {}
    key: str | None = None
    lines: list[str] = []
    for line in _text(_TOOLS_FILE).splitlines():
        if line.startswith("## "):
            if key is not None:
                sections[key] = " ".join(" ".join(lines).split())
            key, lines = line[3:].strip(), []
        elif key is not None:
            lines.append(line)
    if key is not None:
        sections[key] = " ".join(" ".join(lines).split())
    return sections


def tool_description(tool: str, state: str) -> str:
    """The model-facing description of a tool in a state (L55): a state-specific section
    (`## finish_state FIXING`) wins over the general one (`## repo_read`)."""
    sections = _descriptions()
    text = sections.get(f"{tool} {state}") or sections.get(tool)
    if not text:
        raise PromptError(f"no description for {tool} in {state}")
    return text
