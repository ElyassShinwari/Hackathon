# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-15: `sentinel demo` with the SCRIPTED model through the real sandbox, ingest, manager and
orchestrator, in a fresh data directory, to a local-forge PR. SCRIPTED: offline test output,
labelled as such; it never stands in for a live run (05 §1 rule 3)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from p211_kit import V6_PASS, build_env, containers_left, s01_triage_turn, s01_turns, sweep_instance

from sentinel import demo
from sentinel.domain.run import Outcome
from sentinel.llm.scripted import ScriptedModel, ScriptedTurn
from sentinel.sandbox.builder import build_image

pytestmark = pytest.mark.docker


def test_scripted_demo_ends_fixed_with_a_local_pr_in_a_fresh_directory(
    tmp_path: Path, docker_session  # noqa: ANN001
) -> None:
    env = build_env(tmp_path / "main")
    lines: list[str] = []
    # The .eml has other segment IDs than report.txt: the claim is in s6 and the quoted s8.
    answer = json.loads(s01_triage_turn().content[0]["text"])
    answer["claim_segments"] = ["s6", "s8"]
    triage = ScriptedTurn(content=({"type": "text", "text": json.dumps(answer)},),
                          stop_reason="end_turn")
    model = ScriptedModel([triage, *s01_turns()[1:], V6_PASS, V6_PASS])
    demo_dir = tmp_path / "fresh"
    try:
        result = demo.run_demo(env.settings, demo_dir=demo_dir, model_adapter=model,
                               environ=env.environ, say=lines.append,
                               build_image=build_image)
    finally:
        sweep_instance(env)
    assert result.outcome is Outcome.FIXED
    assert result.scripted is True
    assert result.demo_dir == demo_dir
    assert (demo_dir / ".sentinel").is_dir()
    assert not any(env.settings.data_dir.glob("prs/**/*.json"))  # the main directory is untouched
    assert result.pr_record is not None
    record = json.loads(result.pr_record.read_text(encoding="utf-8"))
    assert record["forge"] == "local" and record["run_id"] == result.run_id
    text = "\n".join(str(x) for x in lines)
    assert "SCRIPTED" in text and "LIVE model" not in text
    assert "outcome: FIXED" in text and str(result.pr_record) in text
    assert "trace verify" in text and "trace show" in text and "cost:" in text
    assert "chain check (run now): verified" in text
    assert containers_left(env, result.run_id) == []
