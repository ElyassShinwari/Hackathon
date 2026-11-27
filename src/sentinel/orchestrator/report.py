# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The Phase 2 run report: a fixed template filled with code-derived facts only (03 §4 "every
outcome writes a report"; 13 §2 L58; 14 L85 for the same rule on the PR text).

No model-written text enters it: outcomes, reasons, rule IDs, evidence facts, flag categories and
locations, counts and hashes. A scripted run is labelled SCRIPTED at the top (05 §1 rule 3;
13 §2 L48). The kill thread writes the CANCELLED report (L29, L58); this module writes the others.
The file is created owner-only and never overwritten.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from sentinel.domain.common import Provenance
from sentinel.domain.evidence import Evidence
from sentinel.domain.run import Outcome, Run
from sentinel.domain.workitem import Flag

__all__ = ["ReportFacts", "render_report", "write_report"]


@dataclass(frozen=True)
class ReportFacts:
    run: Run
    provenance: Provenance
    rule_ids: tuple[str, ...]
    detail: str
    evidence: tuple[Evidence, ...]
    flags: tuple[Flag, ...]
    notes: tuple[str, ...] = ()
    pr_ref: str | None = None


def _line(text: str, limit: int = 300) -> str:
    return " ".join(text.split())[:limit]


def render_report(facts: ReportFacts) -> str:
    run = facts.run
    lines = []
    if facts.provenance is Provenance.SCRIPTED:
        lines.append("> SCRIPTED RUN: offline test output, never a reported result (05 §1 rule 3).")
        lines.append("")
    outcome = run.outcome.value if run.outcome is not None else "UNKNOWN"
    lines += [
        f"# SENTINEL run {run.id}",
        "",
        f"- Outcome: {outcome}",
        f"- Reason: {run.reason.value if run.reason is not None else 'none'}",
        f"- Rule IDs: {', '.join(facts.rule_ids) or 'none'}",
        f"- Detail: {_line(facts.detail) or 'none'}",
        f"- Work item: {run.work_item_id}",
        f"- Repository: {run.repo_id}",
        f"- Profile: {run.profile}",
        f"- Provenance: {facts.provenance.value}",
        f"- Reproduce attempts used: {run.attempts.reproduce_used} of {run.attempts.reproduce_max}",
        f"- Fix attempts used: {run.attempts.fix_used} of {run.attempts.fix_max}",
        f"- Model calls: {run.usage.steps}; tool calls: {run.usage.tool_calls}",
        f"- Settled spend (USD): {run.usage.usd_settled}",
        f"- Counted security DENYs: {run.security_deny_count}",
        f"- Taint: {'set' if run.taint else 'not set'}",
    ]
    if facts.pr_ref:
        lines.append(f"- PR record: {_line(facts.pr_ref, 500)}")
    lines += ["", "## Evidence", ""]
    if facts.evidence:
        for item in facts.evidence:
            code = "" if item.exit_code is None else f", exit {item.exit_code}"
            tree = "" if item.diff_hash is None else f", diff hash {item.diff_hash}"
            checked = f", rules {', '.join(item.rules_checked)}" if item.rules_checked else ""
            lines.append(f"- {item.check} {item.kind.value}: {item.status.value}{code}{tree}{checked}")
    else:
        lines.append("- none")
    if run.outcome is Outcome.FIXED:
        lines += ["", "The fix was verified against a regression test (V1-V5); V6 is not built "
                  "in this Phase 2 build."]
    lines += ["", "## Flags", ""]
    if facts.flags:
        for flag in facts.flags:
            lines.append(f"- {flag.id} {flag.category.value} at {flag.location.kind.value} "
                         f"{flag.location.ref}")
    else:
        lines.append("- none")
    if facts.notes:
        lines += ["", "## Notes (code-written)", ""]
        lines += [f"- {_line(note)}" for note in facts.notes]
    return "\n".join(lines) + "\n"


def write_report(report_dir: Path, run_id: str, text: str) -> tuple[Path, str]:
    """Write `<report_dir>/<run_id>.md` owner-only, exclusive (never overwrite). Returns the
    path and the SHA-256 of the bytes written."""
    report_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = report_dir / f"{run_id}.md"
    data = text.encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            view = view[written:]
        os.fsync(fd)
    finally:
        os.close(fd)
    return path, hashlib.sha256(data).hexdigest()


def flags_text(flags: Sequence[Flag]) -> str:
    return ", ".join(f"{f.id} {f.category.value}" for f in flags) or "none"
