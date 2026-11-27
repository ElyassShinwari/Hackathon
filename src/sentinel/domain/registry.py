# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The shape of one repository-registry entry, `[repos.<repo_id>]` in `sentinel.toml`.

Sources: 03 §11; 09 §4 (repository facts in the triage prompt); 14 L92, L125, L170.
The lead's `config.py` loads the table into this model; only the lead edits `sentinel.toml`
(13 §2 L25). The mirror path is P2-05's own and not configurable (L170).
"""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from sentinel.domain.common import ContractModel
from sentinel.domain.grammars import PY_IDENTIFIER_RE, matches


def default_source(repo_id: str) -> str:
    """Default source repository, relative to the project root (14 L170)."""
    return f".sentinel/sources/{repo_id}/"


class RepoEntry(ContractModel):
    """One `[repos.<repo_id>]` table. The `repo_id` is the table key."""

    #: The source repository the seeder writes and the mirror clones from over `file` (L125,
    #: L170). Default: `.sentinel/sources/<repo_id>/`, filled in by `config.py`.
    source: str = Field(min_length=1, max_length=4096)
    default_branch: str = Field(min_length=1, max_length=255)
    #: Fixed argv lists, never a shell string (04 POL-11). The sandbox adds the fixed flags
    #: itself (14 L121).
    test_command: tuple[str, ...] = Field(min_length=1)
    lint_command: tuple[str, ...] = Field(min_length=1)
    #: The configured test directory for `write_new_test` (04 POL-04; 03 §11).
    test_dir: str = Field(default="tests", min_length=1, max_length=255)
    #: Trusted repository facts for the triage prompt (09 §4): never read from repository text.
    description: str = Field(default="", max_length=200)
    packages: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _shape(self) -> Self:
        for argv in (self.test_command, self.lint_command):
            if any(not arg or "\x00" in arg or "\n" in arg for arg in argv):
                raise ValueError("commands are argv lists of non-empty, single-line strings")
        if self.test_dir.startswith(("/", "-")) or ".." in self.test_dir.split("/"):
            raise ValueError("test_dir is a relative path inside the repository")
        if any(not matches(PY_IDENTIFIER_RE, part) for p in self.packages for part in p.split(".")):
            raise ValueError("packages are dotted Python names")
        if "\n" in self.description:
            raise ValueError("description is one line")
        return self
