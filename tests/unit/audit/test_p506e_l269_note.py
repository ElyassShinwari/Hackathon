# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P5-06e (P5-06cr L3): when gitleaks flags only the audit key's `key_fingerprint`, the refusal
adds one line naming decision L269, never the value; any other hit adds nothing."""

from __future__ import annotations

from sentinel.audit import export_gate
from sentinel.audit.export_gate import ExportFinding, _Item

FP = "0123456789abcdef"


def _trace(fp: str) -> _Item:
    item = _Item(1, b"", kind="trace")
    item.events = [{"type": "run.created", "data": {"key_fingerprint": fp}},
                   {"type": "run.state", "data": {}}]
    return item


def _hit(line: int | None, rule: str = "gitleaks:generic-api-key") -> ExportFinding:
    return ExportFinding(rule, 1, "0" * 64, line)


def test_only_the_fingerprint_hit_adds_the_note() -> None:
    assert export_gate._only_fingerprint_hits([_hit(1)], [_trace(FP)], FP)  # noqa: SLF001
    assert "L269" in export_gate._L269_RULE  # noqa: SLF001


def test_another_hit_or_line_or_rule_adds_nothing() -> None:
    items = [_trace(FP)]
    only = export_gate._only_fingerprint_hits  # noqa: SLF001
    assert not only([_hit(2)], items, FP)  # not the run.created line
    assert not only([_hit(1), _hit(2)], items, FP)
    assert not only([_hit(1, "value:registered-at-masked-position")], items, FP)
    assert not only([_hit(None)], items, FP)
    assert not only([_hit(1)], [_trace("f" * 16)], FP)  # not this installation's fingerprint
    assert not only([], items, FP) and not only([_hit(1)], items, None)
