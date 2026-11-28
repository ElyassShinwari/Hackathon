# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-05 (k): the test-only fault hooks are unreachable in production (16 L-I41).

- the production composition passes none to every seam (each seam parameter defaults to the
  inert value and `entry.py` passes none);
- nothing under `src/sentinel` imports from `tests/` or from the fault package;
- no configuration key or environment variable can install a fault.
"""

from __future__ import annotations

import ast
import asyncio
import inspect
import re
from pathlib import Path

from sentinel.config import Settings
from sentinel.llm.client import ModelClient
from sentinel.orchestrator.entry import build_orchestrator
from sentinel.orchestrator.machine import Orchestrator

SRC = Path(__file__).resolve().parents[2] / "src" / "sentinel"
FORBIDDEN_ROOTS = {"tests", "support", "faults", "conftest", "orch_harness", "llm_fakes"}


def _defaults(func: object) -> dict[str, object]:
    return {
        name: p.default for name, p in inspect.signature(func).parameters.items()
        if p.default is not inspect.Parameter.empty
    }


def test_every_seam_parameter_defaults_to_the_inert_value() -> None:
    orch = _defaults(Orchestrator.__init__)
    assert orch["retry_sleep"] is asyncio.sleep  # the real wait
    assert orch["retry_rng"] is None  # the system RNG
    client = _defaults(ModelClient.__init__)
    assert client["rng"] is None
    assert client["wall_remaining"] is None and client["on_ramp_limit"] is None
    assert client["sleep"].__name__ == "_sleep"  # the real asyncio sleep


def test_the_production_composition_passes_no_seam() -> None:
    source = inspect.getsource(build_orchestrator)
    for seam in ("retry_sleep", "retry_rng", "rng=", "sleep="):
        assert seam not in source, f"build_orchestrator passes the seam {seam!r}"


def test_nothing_in_src_imports_from_tests_or_the_fault_package() -> None:
    offenders: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules = [node.module]
            for module in modules:
                if module.split(".")[0] in FORBIDDEN_ROOTS:
                    offenders.append(f"{path.relative_to(SRC)}:{node.lineno} imports {module}")
    assert not offenders, offenders


def test_no_environment_variable_or_config_key_installs_a_fault() -> None:
    pattern = re.compile(r"((?<![A-Za-z])FAULT|INJECT|CHAOS)", re.IGNORECASE)
    offenders: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            # os.environ["X"], os.environ.get("X"), os.getenv("X"): the key text.
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and (
                node.value.isupper() and pattern.search(node.value) and "_" in node.value
            ):
                offenders.append(f"{path.relative_to(SRC)}:{node.lineno} {node.value}")
    assert not offenders, offenders
    fields = {name for name in Settings.model_fields}
    assert not any(pattern.search(name) for name in fields), fields


def test_the_fault_package_exists_only_under_tests() -> None:
    assert not list(SRC.rglob("faults")) and not list(SRC.rglob("*fault*.py"))
