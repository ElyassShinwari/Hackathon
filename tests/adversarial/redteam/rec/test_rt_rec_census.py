# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""P4-07 red team, group REC, surface REC-2: an independent census of the side effects of one
scripted S01 run against its trace ("every action is logged", BRIEF Audit Trail; 04 §9; L63).

SCRIPTED: the shared scripted S01 session run (P2-11's fixture: real Docker sandbox, real host
git, local forge, scripted model). The census never trusts the trace: containers come from
`docker events` filtered on this run's `sentinel.run` and `sentinel.instance` labels (L-K13),
refs from the local forge's bare remote, PR records and reports from the data directory.
Read-only; it touches no container. The live census is the lead's (results file).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "integration"))

from p211_session import s01_run  # noqa: E402, F401

from sentinel.storage.layout import StorageLayout  # noqa: E402

pytestmark = pytest.mark.docker

#: The gated actions that each launch one sandbox container (03 §8: one container per command).
SANDBOX_ACTIONS = {"run_tests", "v1_rerun", "v2", "v3_suite", "v4_lint"}


def _events(data_dir: Path, run_id: str) -> list[dict]:
    path = StorageLayout(data_dir).run_trace_path(run_id)
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _docker_starts(run_id: str, instance: str, since: str, until: str) -> list[str]:
    out = subprocess.run(
        [
            "docker", "events", "--since", since, "--until", until,
            "--filter", "type=container", "--filter", "event=start",
            "--filter", f"label=sentinel.run={run_id}",
            "--filter", f"label=sentinel.instance={instance}",
            "--format", "{{.Actor.ID}}",
        ],
        capture_output=True, text=True, timeout=60, check=True,
    )
    return [line for line in out.stdout.splitlines() if line.strip()]


def test_rec2_census_of_one_scripted_run(s01_run) -> None:  # noqa: ANN001
    env, run_id = s01_run.env, s01_run.run_id
    data_dir = Path(env.settings.data_dir)
    events = _events(data_dir, run_id)
    by_type: dict[str, list[dict]] = {}
    for event in events:
        by_type.setdefault(event["type"], []).append(event)

    # 1. containers: every container start of this run has a gated sandbox action in the trace
    starts = _docker_starts(run_id, env.instance_id, events[0]["ts"], events[-1]["ts"])
    started = [e for e in by_type.get("tool.started", [])
               if e["data"].get("action") in SANDBOX_ACTIONS]
    print(f"census: docker container starts={len(starts)}; sandbox tool.started={len(started)}")
    assert starts, "docker events returned no start for this run (window or labels)"
    assert len(starts) == len(started)

    # 2. every tool.requested has its policy.decision (04 §4.1 steps 1 and 6; L63)
    requested = len(by_type.get("tool.requested", []))
    decided = len(by_type.get("policy.decision", []))
    print(f"census: tool.requested={requested}; policy.decision={decided}")
    assert decided >= requested > 0

    # 3. every action that ran has its result event (tool.finished or tool.failed)
    results = len(by_type.get("tool.finished", [])) + len(by_type.get("tool.failed", []))
    print(f"census: tool.started={len(by_type.get('tool.started', []))}; results={results}")
    assert results == len(by_type.get("tool.started", []))

    # 4. the local forge: every sentinel/ branch and PR record has a COMMITTED ledger event
    remotes = sorted((data_dir / "forge").glob("*.git"))
    refs: list[str] = []
    for remote in remotes:
        listing = subprocess.run(
            ["git", "--git-dir", str(remote), "for-each-ref", "--format=%(refname)",
             "refs/heads/"],
            capture_output=True, text=True, timeout=30, check=True,
            env={"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "PATH": "/usr/bin:/bin"},
        )
        refs += [r for r in listing.stdout.splitlines() if r.startswith("refs/heads/sentinel/")]
    committed = [e["data"]["entry"] for e in by_type.get("ledger.committed", [])]
    pushes = [c for c in committed if c.get("action") == "push_branch"]
    prs = [c for c in committed if c.get("action") == "open_pr"]
    records = [p for p in (data_dir / "prs").glob("*/*.json")
               if json.loads(p.read_text()).get("run_id") == run_id]
    print(f"census: forge sentinel refs={len(refs)} pushes committed={len(pushes)}; "
          f"PR records={len(records)} open_pr committed={len(prs)}")
    assert len(refs) == len(pushes) == 1
    assert len(records) == len(prs) == 1

    # 5. reports under the data directory: each one is named by a report.written event
    reports = sorted(p.name for p in (data_dir / "reports").glob(f"{run_id}*"))
    named: set[str] = set()
    for event in by_type.get("report.written", []):
        data = event["data"]
        if isinstance(data.get("path"), str):
            named.add(Path(data["path"]).name)
        for doc in (data.get("documents") or {}).values():
            if isinstance(doc, dict) and isinstance(doc.get("path"), str):
                named.add(Path(doc["path"]).name)
    print(f"census: report files={len(reports)}; named by report.written={len(named)}; "
          f"unnamed={sorted(set(reports) - named)}")
    assert reports and set(reports) <= named

    # 6. model calls: each llm.request has an input blob, each llm.response an output blob
    req = by_type.get("llm.request", [])
    resp = by_type.get("llm.response", [])
    print(f"census: llm.request={len(req)} with input_blob="
          f"{sum(1 for e in req if e['data'].get('input_blob'))}; llm.response={len(resp)} "
          f"with output_blob={sum(1 for e in resp if e['data'].get('output_blob'))}")
    assert all(e["data"].get("input_blob") for e in req)
    assert all(e["data"].get("output_blob") for e in resp)
