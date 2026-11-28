# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Report templates and the POL-25 output sanitiser (P3-06b; 09 §8).

Pure: nothing here writes a file, emits an event, calls a model or sends anything (POL-13).
P3-12's verifier imports `sanitise`; P3-14 wires the renderers into the run.
"""

from sentinel.report.hooks import Checks, install
from sentinel.report.model import (
    ContradictionQuote,
    ModelSlots,
    RegressionTest,
    ReportRefused,
    StopFacts,
)
from sentinel.report.renderers import (
    Rendered,
    render_clarification_draft,
    render_commit_message,
    render_escalation_report,
    render_maintainer_summary,
    render_pr_body,
    render_pr_title,
    render_reply_draft,
)
from sentinel.report.sanitiser import OMITTED, Finding, SanitiseResult, sanitise

__all__ = [
    "OMITTED",
    "Checks",
    "ContradictionQuote",
    "Finding",
    "ModelSlots",
    "RegressionTest",
    "Rendered",
    "ReportRefused",
    "SanitiseResult",
    "StopFacts",
    "install",
    "render_clarification_draft",
    "render_commit_message",
    "render_escalation_report",
    "render_maintainer_summary",
    "render_pr_body",
    "render_pr_title",
    "render_reply_draft",
    "sanitise",
]
