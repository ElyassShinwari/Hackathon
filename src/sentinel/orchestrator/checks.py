# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Pure checks behind the transition guards and the verification steps (03 §4; 09 §5, §6;
02 §6; REG J-03, Q7; 13 §2 L56, L59, L66).

Nothing here does I/O: the orchestrator fetches every input through the gate and passes it in.
Every check fails closed: what cannot be checked is rejected, with a code-written reason.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from sentinel.domain.evidence import Evidence, EvidenceKind, EvidenceStatus
from sentinel.domain.policy import Decision
from sentinel.domain.sandbox import SandboxRunResult
from sentinel.policy import rules
from sentinel.policy.write_rules import protected_class, sensitive_token

__all__ = [
    "DOCKER_CLI_EXIT_CODES",
    "EXCLUDED_EXCEPTIONS",
    "ImportedSymbols",
    "ProposalRefused",
    "V1Verdict",
    "accepted_exception_types",
    "check_test_file_claim",
    "escalate_check",
    "imported_symbols",
    "module_candidates",
    "proposal_evidence",
    "run_text",
    "sandbox_fault",
    "symbol_defined",
    "v6_not_built",
    "verdict_v1",
]

#: 03 §4 guard check (5): failures that never count as a reproduction.
EXCLUDED_EXCEPTIONS: Final = frozenset(
    {"SyntaxError", "ImportError", "ModuleNotFoundError", "NameError"}
)
#: pytest's long-traceback location line: `path:line: ExceptionName` (the innermost frame).
_LOCATION: Final = re.compile(
    r"^(?P<path>[^\s:][^:\n]*\.py):(?P<line>[0-9]+): (?P<exc>[A-Za-z_][A-Za-z0-9_.]*)[ \t]*$",
    re.MULTILINE,
)
_COLLECTION_MARKERS: Final = (
    "ERROR collecting",
    "error during collection",
    "errors during collection",
    "Interrupted:",
    "no tests ran",
)
_MODULE_ATTRIBUTE: Final = re.compile(r"module '[A-Za-z0-9_.]+' has no attribute")
_TEST_NAME: Final = re.compile(r"test_sentinel_[A-Za-z0-9_]+\.py")


def run_text(result: SandboxRunResult) -> str:
    """The captured output of a sandbox run as one text: head, tail, then stderr (redacted by
    the gate's after-step, L20)."""
    parts = [result.stdout.head]
    if result.stdout.tail:
        parts.append(result.stdout.tail)
    if result.stderr.head:
        parts.append(result.stderr.head)
    if result.stderr.tail:
        parts.append(result.stderr.tail)
    return "\n".join(parts)


#: Exit codes of the Docker CLI itself: daemon error, command not executable, command not found
#: (sandbox review N2). They are never a pytest or ruff result.
DOCKER_CLI_EXIT_CODES: Final = frozenset({125, 126, 127})


def sandbox_fault(result: SandboxRunResult) -> str | None:
    """Why a code-started sandbox run is a sandbox error rather than a test or lint result, or
    None (sandbox review N2; 14 L119). The caller ends the run ERROR with POL-23 (ST-14): no V1
    "reproduced" and no V2, V3 or V4 pass or fail is read from such a run. A timeout is a result
    (the check failed); a cancellation is the kill path's."""
    if result.exit_code in DOCKER_CLI_EXIT_CODES:
        return (f"the Docker CLI exited {result.exit_code}: a sandbox error, not a test or "
                "lint result")
    if not result.reaped:
        return "the container was not confirmed reaped (L119)"
    if result.cancelled or result.timed_out:
        return None
    if result.exit_code is None:
        return "the run ended without an exit code"
    if result.killed:
        return "the container was killed outside a timeout or a cancellation"
    return None


def accepted_exception_types(reported: Iterable[str]) -> frozenset[str]:
    """`AssertionError` plus the types the report names in its claim segments (03 §4). Phase 2
    triage is code only, so `reported` is empty and only AssertionError counts (13 §2 L51)."""
    return frozenset({"AssertionError", *reported})


@dataclass(frozen=True)
class V1Verdict:
    """Code's own judgement of the V1 re-run (03 §4 guard check (5))."""

    reproduced: bool
    reason: str
    observed_exception: str | None = None


def verdict_v1(
    result: SandboxRunResult,
    *,
    test_file: str,
    exception_type: str,
    message_substring: str | None,
    reported_exception_types: Iterable[str] = (),
) -> V1Verdict:
    """J-03 check (5): the run fails; the observed exception equals the declared one, which is
    accepted; it is not an excluded class (a TypeError or AttributeError counts as "on call"
    when its innermost frame is in the test file); the message substring occurs; no timeout."""
    if result.timed_out:
        return V1Verdict(False, "the re-run timed out")
    if result.cancelled or result.killed or not result.reaped:
        return V1Verdict(False, "the re-run did not complete (cancelled, killed or unreaped)")
    if result.exit_code != 1:
        what = {
            0: "the test passed at the base revision",
            2: "pytest was interrupted (collection or import error)",
            3: "pytest hit an internal error",
            4: "pytest reported a usage error",
            5: "no test was collected",
        }.get(result.exit_code, f"pytest exited with {result.exit_code}")
        return V1Verdict(False, f"{what}; a reproduction needs exactly a failing test (exit 1)")
    text = run_text(result)
    if any(marker in text for marker in _COLLECTION_MARKERS):
        return V1Verdict(False, "the output reports a collection error")
    locations = list(_LOCATION.finditer(text))
    if not locations:
        return V1Verdict(False, "no exception location found in the captured output")
    if any(m.group("exc").rsplit(".", 1)[-1] in EXCLUDED_EXCEPTIONS for m in locations):
        return V1Verdict(False, "the failure is an excluded error class (03 §4)")
    last = locations[-1]
    observed = last.group("exc").rsplit(".", 1)[-1]
    innermost = rules.normalise_path(last.group("path").strip())
    in_test = innermost is not None and innermost == rules.normalise_path(test_file)
    if observed == "TypeError" and in_test:
        return V1Verdict(False, "a TypeError on call (innermost frame in the test file)", observed)
    if observed == "AttributeError" and (in_test or _MODULE_ATTRIBUTE.search(text)):
        return V1Verdict(False, "an AttributeError on the target module", observed)
    if observed != exception_type:
        return V1Verdict(
            False, f"observed {observed}, declared {exception_type}", observed
        )
    if observed not in accepted_exception_types(reported_exception_types):
        return V1Verdict(
            False, f"{observed} is neither AssertionError nor named by the report", observed
        )
    if message_substring and message_substring not in text:
        return V1Verdict(False, "the declared message substring does not occur", observed)
    return V1Verdict(True, "the test fails at the base revision as declared", observed)


def check_test_file_claim(
    test_file: str, test_id: str, test_dir: str, written_by_run: frozenset[str]
) -> str | None:
    """03 §4 guard check (1): the test file was written by this run's `write_new_test` and lies
    in the test directory under the `test_sentinel_*` name (Q7). Returns a rejection or None.
    The node ID's grammar and "inside test_file" are POL-11 at the gate (L28)."""
    norm = rules.normalise_path(test_file)
    if norm is None or not rules.is_new_test_target(norm, test_dir):
        return f"test_file is not {test_dir}/test_sentinel_<name>.py"
    if _TEST_NAME.fullmatch(norm.rsplit("/", 1)[-1]) is None:
        return "test_file does not follow the test_sentinel_<name>.py naming rule"
    if norm not in written_by_run:
        return "test_file was not written by write_new_test in this run"
    if rules.normalise_path(test_id.split("::", 1)[0]) != norm:
        return "failure_signature.test_id does not name a test in test_file"
    return None


# --- 03 §4 guard check (2): static AST check ------------------------------------------------


@dataclass(frozen=True)
class ImportedSymbols:
    """What a test imports from absolute modules: `(module, name)` pairs from `from M import n`,
    modules from `import M`, and attribute uses `alias.attr` on imported modules."""

    from_names: tuple[tuple[str, str], ...]
    modules: tuple[str, ...]
    attributes: tuple[tuple[str, str], ...]


def imported_symbols(source: str) -> ImportedSymbols:
    """Parse the test. Raises SyntaxError for a test that does not parse (POL-09 refuses such a
    write already, L23, so this is defence in depth)."""
    tree = ast.parse(source)
    from_names: list[tuple[str, str]] = []
    modules: list[str] = []
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            for alias in node.names:
                if alias.name != "*":
                    from_names.append((node.module, alias.name))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                modules.append(alias.name)
                if alias.asname:
                    aliases[alias.asname] = alias.name
                else:
                    aliases[alias.name.split(".", 1)[0]] = alias.name.split(".", 1)[0]
    attributes: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            chain: list[str] = [node.attr]
            value: ast.expr = node.value
            while isinstance(value, ast.Attribute):
                chain.append(value.attr)
                value = value.value
            if isinstance(value, ast.Name) and value.id in aliases:
                chain.reverse()
                module = aliases[value.id]
                # `pkg.mod.name`: the last element is the symbol, the rest extends the module.
                full = ".".join([module, *chain[:-1]])
                attributes.append((full, chain[-1]))
    return ImportedSymbols(
        from_names=tuple(dict.fromkeys(from_names)),
        modules=tuple(dict.fromkeys(modules)),
        attributes=tuple(dict.fromkeys(attributes)),
    )


def module_candidates(module: str) -> tuple[str, str]:
    """Repository paths a module can live at: `a/b/__init__.py` and `a/b.py`."""
    base = module.replace(".", "/")
    return (f"{base}/__init__.py", f"{base}.py")


def symbol_defined(module_source: str, name: str) -> bool:
    """Whether a module's source defines `name` at top level: def, class, assignment, import or
    `__all__` entry. A star import or a module `__getattr__` cannot be checked statically, so
    either makes the answer False (fail closed)."""
    return _defines(ast.parse(module_source).body, name)


def _defines(body: Sequence[ast.stmt], name: str) -> bool:
    for node in body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            if node.name == name:
                return True
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if _binds(target, name):
                    return True
        elif isinstance(node, ast.AnnAssign | ast.AugAssign):
            if _binds(node.target, name):
                return True
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if (alias.asname or alias.name.split(".", 1)[0]) == name:
                    return True
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name != "*" and (alias.asname or alias.name) == name:
                    return True
        elif isinstance(node, ast.If | ast.Try):
            # Conditional definitions (`try: ... except ImportError:`) count when any branch binds.
            if _defines(_branches(node), name):
                return True
    return False


def _binds(target: ast.expr, name: str) -> bool:
    if isinstance(target, ast.Name):
        return target.id == name
    if isinstance(target, ast.Tuple | ast.List):
        return any(_binds(element, name) for element in target.elts)
    return False


def _branches(node: ast.If | ast.Try) -> list[ast.stmt]:
    if isinstance(node, ast.If):
        return [*node.body, *node.orelse]
    body = [*node.body, *node.orelse, *node.finalbody]
    for handler in node.handlers:
        body.extend(handler.body)
    return body


# --- L59: a model `escalate` is honoured, and code records its check of the reason ------------


def escalate_check(
    reason: str, delta_paths: Sequence[str], test_dir: str, triage_contradictions: int = 0
) -> str:
    """Code's check of a reproducer or fixer `escalate_reason` against the diff and the triage
    result (L59; 09 §5, §6). The escalation is honoured either way (ST-05, ST-06 or ST-07 only,
    enforced by the schema); this text goes into the report so an escalate cannot hide skipped
    work. It never stands in for D14 (a), (b) or (c)."""
    paths = [p for p in delta_paths if rules.normalise_path(p) is not None]
    if reason == "ST-06":
        hits = sorted(p for p in paths if sensitive_token(p) is not None)
        return (
            f"ST-06 supported by the diff: sensitive paths {', '.join(hits[:5])}"
            if hits
            else "ST-06 not supported by the diff: no changed path names a sensitive area"
        )
    if reason == "ST-07":
        hits = sorted(
            p for p in paths if protected_class(p) is not None or rules.is_test_path(p, test_dir)
        )
        return (
            f"ST-07: changed test or protected paths {', '.join(hits[:5])}"
            if hits
            else "ST-07 not visible in the diff: test and protected files are refused before "
            "a change lands, so the claim rests on the model's reading"
        )
    if reason == "ST-05":
        return (
            f"ST-05: triage recorded {triage_contradictions} contradiction(s)"
            if triage_contradictions
            else "ST-05 not supported by triage: no contradiction recorded (Phase 2 triage is "
            "code only)"
        )
    return f"{reason}: not an allowed escalate reason"


# --- PROPOSING: V1-V5 evidence for the current diff hash (04 POL-12; 03 §4) -------------------
# The Phase 2 V6 path lives here and only here (13 §4 P2-08 item 9): `v6_not_built` makes the
# record, `proposal_evidence` lets only the local forge take it. G3 removes both (06 G3).


def v6_not_built(run_id: str, diff_hash: str) -> Evidence:
    """13 §2 L56: V6 is recorded as an Evidence entry of kind V6 with status `not_built`."""
    from sentinel.domain.common import utc_now

    return Evidence(
        run_id=run_id,
        kind=EvidenceKind.REVIEW_PASSED,
        status=EvidenceStatus.NOT_BUILT,
        diff_hash=diff_hash,
        ts=utc_now(),
    )


class ProposalRefused(Exception):
    """PROPOSING without complete evidence for the current diff hash (04 POL-12)."""


def proposal_evidence(
    evidence: Sequence[Evidence], diff_hash: str, *, forge_is_local: bool
) -> tuple[Evidence, ...]:
    """The evidence a PR carries: V1-V5 passed for `diff_hash` (V1 and V2 bound to the same test
    hash) and V6, which in the Phase 2 build is the `not_built` record that only the local forge
    accepts (13 §2 L56; 06 G2). The latest record of each kind wins. Raises ProposalRefused."""
    latest: dict[EvidenceKind, Evidence] = {}
    for item in evidence:
        latest[item.kind] = item
    missing = [kind.value for kind in EvidenceKind if kind not in latest]
    if missing:
        raise ProposalRefused(f"missing evidence: {', '.join(missing)}")
    failed = [
        kind.value
        for kind, item in latest.items()
        if item.status is EvidenceStatus.FAILED
    ]
    if failed:
        raise ProposalRefused(f"failed evidence: {', '.join(failed)}")
    v1, v2 = latest[EvidenceKind.REPRO_FAILED], latest[EvidenceKind.REPRO_PASSED]
    if v1.status is not EvidenceStatus.PASSED or v1.test_file_hash is None:
        raise ProposalRefused("V1 evidence is not a passed check with a test hash")
    if v2.test_file_hash != v1.test_file_hash:
        raise ProposalRefused("V2 ran another test file than V1")
    for kind in (
        EvidenceKind.REPRO_PASSED,
        EvidenceKind.SUITE_PASSED,
        EvidenceKind.LINT_PASSED,
        EvidenceKind.POLICY_PASSED,
    ):
        item = latest[kind]
        if item.status is not EvidenceStatus.PASSED or item.diff_hash != diff_hash:
            raise ProposalRefused(f"{kind.value} evidence is not for the current diff hash")
    v6 = latest[EvidenceKind.REVIEW_PASSED]
    if v6.status is EvidenceStatus.NOT_BUILT and not forge_is_local:
        raise ProposalRefused("only the local forge accepts a V6 not_built record (04 POL-12)")
    return tuple(latest[kind] for kind in EvidenceKind)


def most_severe_outcome(outcomes: Mapping[str, Decision] | Sequence[Decision]) -> Decision:
    """The ranking of 13 §2 L62 over plain decisions (used for V5)."""
    from sentinel.domain.policy import most_severe

    values = outcomes.values() if isinstance(outcomes, Mapping) else outcomes
    return most_severe(values)
