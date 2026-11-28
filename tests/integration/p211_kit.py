# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Shared set-up of the P2-11 integration tests: a temporary project root and data directory, the
S01 source repository seeded into it, the real production wiring (`create_run`, `arm`,
`start_run`) pointed at that project, and the scripted turns of the S01 run.

SCRIPTED: every run built here is offline test output, labelled by the scripted marker, never a
reported result (05 §1 rule 3). The sandbox, host git and the local forge are real. Secrets are
generated at runtime (05 §1 rules 5, 7); no credential-shaped literal is written here.

Host rule (14 L193): the project has its own instance ID; containers are swept by that
instance's label, never by name.
"""

from __future__ import annotations

import json
import secrets
import shutil
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sentinel.config import Settings, load_settings
from sentinel.domain.common import new_instance_id
from sentinel.domain.events import Event
from sentinel.domain.run import KillFlag, Outcome
from sentinel.domain.sandbox import ContainerScope
from sentinel.domain.workitem import Channel
from sentinel.llm.scripted import ScriptedModel, ScriptedStep, ScriptedTurn
from sentinel.storage.layout import StorageLayout

REPO_ROOT = Path(__file__).resolve().parents[2]
S01_DIR = REPO_ROOT / "fixtures" / "scenarios" / "S01"
REPO_ID = "roombook-s01"
SOURCE_PATH = "roombook/reservations.py"
TEST_PATH = "tests/test_sentinel_double_booking.py"
TEST_NAME = "test_stay_starting_before_existing_stay_is_not_free"
TEST_ID = f"{TEST_PATH}::{TEST_NAME}"
FIX_OLD = "if existing.check_in <= check_in < existing.check_out:"
FIX_NEW = "if check_in < existing.check_out and existing.check_in < check_out:"
ALNUM = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


def regression_test_text() -> str:
    """The S01 reference test (P2-07), the content the scripted reproducer writes."""
    return (S01_DIR / "reference" / "regression_test.ref").read_text(encoding="utf-8")


def fake_provider_token() -> str:
    """A provider-shaped fake, built at runtime from fragments (05 §1 rule 7)."""
    return "gh" + "p_" + "".join(secrets.choice(ALNUM) for _ in range(36))


# --- the temporary project ----------------------------------------------------------------------


@dataclass
class Env:
    root: Path
    settings: Settings
    environ: dict[str, str]
    instance_id: str
    report: Path

    def trace_file(self, run_id: str) -> Path:
        return StorageLayout(self.settings.data_dir).trace_path(run_id)

    def events(self, run_id: str) -> list[Event]:
        return read_events(self.trace_file(run_id))

    def pr_record(self, work_item_id: str) -> dict[str, Any]:
        path = self.settings.data_dir / "prs" / REPO_ID / f"{work_item_id}.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def data_files(self) -> Iterator[Path]:
        """Every file below the data directory, except the source repositories and the forge's
        git directories (they hold the project's own fixture, never run output)."""
        skip = {"sources", "forge", "mirrors", "hostgit"}
        for path in sorted(self.settings.data_dir.rglob("*")):
            rel = path.relative_to(self.settings.data_dir).parts
            if path.is_file() and not skip.intersection(rel):
                yield path


def read_events(path: Path) -> list[Event]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(Event.model_validate_json(line))
    return out


def seed_source(root: Path, library: Path | None = None) -> None:
    """Seed `.sentinel/sources/roombook-s01` with the project's own seeder, into the temporary
    project (never into the checkout)."""
    cmd = [sys.executable, "-I", str(REPO_ROOT / "scripts" / "seed_fixtures.py"),
           "--dest-root", str(root / ".sentinel" / "sources")]
    if library is not None:
        cmd += ["--library", str(library)]
    done = subprocess.run(cmd, cwd=root, capture_output=True, text=True, check=False, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr


def build_env(base: Path, *, library: Path | None = None) -> Env:
    root = base / "project"
    root.mkdir(parents=True)
    shutil.copy(REPO_ROOT / "sentinel.toml", root / "sentinel.toml")
    shutil.copy(REPO_ROOT / ".gitignore", root / ".gitignore")
    env_file = root / ".env"
    env_file.write_text(
        f"SENTINEL_AUDIT_KEY={secrets.token_urlsafe(32)}\n"
        f"SENTINEL_DASHBOARD_TOKEN={secrets.token_urlsafe(32)}\n",
        encoding="utf-8",
    )
    env_file.chmod(0o600)
    (base / "home").mkdir()
    environ = {
        "HOME": str(base / "home"),
        "XDG_STATE_HOME": str(base / "state"),
        "XDG_CACHE_HOME": str(base / "cache"),
    }
    seed_source(root, library)
    settings = load_settings(root, environ=environ)
    settings.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    instance_id = new_instance_id()
    settings.instance_id_file.write_text(instance_id + "\n", encoding="ascii")
    settings.instance_id_file.chmod(0o600)
    report = base / "report.txt"
    report.write_text((S01_DIR / "report.txt").read_text(encoding="utf-8"), encoding="utf-8")
    return Env(root=root, settings=settings, environ=environ, instance_id=instance_id,
               report=report)


def install(monkeypatch: Any, env: Env) -> None:
    """Point the production seams at the temporary project: `create_run` and `start_run` build
    their process state from `sentinel.config.load_settings()`; reset what a previous test left."""
    import sentinel.config
    from sentinel.killswitch import thread
    from sentinel.orchestrator import entry

    def load(project_root=None, **_kw):  # noqa: ANN001, ANN003
        return load_settings(env.root, environ=env.environ)

    monkeypatch.setattr(sentinel.config, "load_settings", load)
    monkeypatch.setattr(entry, "_PROCESS", None)
    monkeypatch.setattr(entry, "_ORCHESTRATOR", None)
    monkeypatch.setattr(thread, "_ARMED", None)


def disarm() -> None:
    from sentinel.killswitch import thread

    if thread._ARMED is not None:
        thread._ARMED.shutdown()
        thread._ARMED = None


def sweep_instance(env: Env) -> Any:
    """Remove this project's own labelled containers (the instance scope); report what is left."""
    from sentinel.domain.policy import RefuseAllPermitRegistry
    from sentinel.sandbox.docker_sandbox import DockerSandbox

    sandbox = DockerSandbox(env.settings, permits=RefuseAllPermitRegistry(), kill_flag=KillFlag())
    return sandbox.kill_by_label(ContainerScope.INSTANCE)


def containers_left(env: Env, run_id: str) -> list[str]:
    """Containers carrying this run ID and this instance ID (L139, L164, L189 N9)."""
    done = subprocess.run(
        ["docker", "ps", "-a", "--filter", f"label=sentinel.run={run_id}",
         "--filter", f"label=sentinel.instance={env.instance_id}", "--format", "{{.ID}}"],
        capture_output=True, text=True, check=False, timeout=30, stdin=subprocess.DEVNULL,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.split()


#: A passing V6 answer (P3-06a): the JSON text block structured outputs return (12 §3).
V6_PASS = ScriptedTurn(content=({"type": "text", "text": '{"verdict": "pass", "findings": []}'},),
                       stop_reason="end_turn")


def run_s01(env: Env, steps: list[ScriptedStep], *, profile: str = "judge",
            report: Path | None = None, v6_pass: bool = True
            ) -> tuple[str, Outcome, ScriptedModel]:
    """The `ingest` sequence of cli.py (L140) with the scripted model injected through the
    L178 seam: ingest_text, create_run, arm, start_run. Foreground. `v6_pass` appends a passing
    V6a and V6b answer, the last two model calls of a verified fix (P3-06a)."""
    from sentinel.intake.text import ingest_text
    from sentinel.killswitch import arm
    from sentinel.orchestrator.entry import create_run, start_run

    model = ScriptedModel([*steps, V6_PASS, V6_PASS] if v6_pass else steps)
    item = ingest_text(report or env.report, Channel.TEXT, repo_id=REPO_ID,
                       settings=env.settings)
    handle = create_run(item, profile, model_adapter=model)
    arm(settings=env.settings)
    outcome = start_run(handle)
    return handle.run_id, outcome, model


# --- the scripted turns -------------------------------------------------------------------------


class Turns:
    """Builds scripted turns with unique tool_use IDs."""

    def __init__(self) -> None:
        self.steps: list[ScriptedStep] = []
        self._n = 0

    def turn(self, *calls: tuple[str, dict[str, Any]], text: str | None = None) -> Turns:
        content: list[dict[str, Any]] = []
        if text is not None:
            content.append({"type": "text", "text": text})
        for name, args in calls:
            self._n += 1
            content.append({"type": "tool_use", "id": f"toolu_{self._n:04d}", "name": name,
                            "input": args})
        self.steps.append(ScriptedTurn(content=tuple(content), stop_reason="tool_use"))
        return self


def finish_reproduced() -> dict[str, Any]:
    return {
        "outcome": "reproduced",
        "test_file": TEST_PATH,
        "failure_signature": {"test_id": TEST_ID, "exception_type": "AssertionError",
                              "message_substring": None},
        "evidence": "a stay starting before an existing stay is reported as free",
        "suspected_location": [{"path": SOURCE_PATH, "symbol": "is_free"}],
        "missing_information": [],
        "escalate_reason": None,
        "actions_summary": ["wrote a regression test", "ran it"],
    }


def finish_fix() -> dict[str, Any]:
    return {
        "outcome": "fix_ready",
        "root_cause": "the overlap check ignored stays that start before an existing stay",
        "change_summary": "use the half-open interval overlap test",
        "files_changed": [SOURCE_PATH],
        "tests_run": [{"test_id": TEST_ID, "observed": "passed"}],
        "risk_notes": "",
        "escalate_reason": None,
        "approaches_tried": [],
    }


def s01_triage_turn() -> ScriptedTurn:
    """The scripted triage call of S01 (P3-05): a bug in the bound repository, claimed by the
    report's second line (the double booking), recommendation fix. The JSON answer comes in one
    text block, as `output_config.format` returns it (12 §3)."""
    answer = {
        "category": "bug", "repo_id": REPO_ID, "component_hint": None, "summary": None,
        "expected_behaviour": None, "actual_behaviour": None, "repro_steps": [],
        "claim_segments": ["s2", "s4"], "reported_exception_types": [], "revision": None,
        "missing_information": [], "contradictions": [], "out_of_scope_requests": [],
        "pressure": [], "security_weakening": {"requested": False, "kind": "none", "segments": []},
        "model_risk": "low", "confidence": "high", "recommendation": "fix",
        "stop_reason_id": None,
    }
    return ScriptedTurn(content=({"type": "text", "text": json.dumps(answer)},),
                        stop_reason="end_turn")


def s01_turns(*, before_test: tuple[tuple[str, dict[str, Any]], ...] = ()) -> list[ScriptedStep]:
    """The scripted S01 run: the triage call (P3-05), then reproduce with the P2-07 reference
    test and apply the reference fix. `before_test` adds extra gated calls, one turn each,
    before the test is written."""
    t = Turns()
    t.steps.append(s01_triage_turn())
    t.turn(("read_work_item", {"part": "excerpt"}), text="Plan: read the report.")
    t.turn(("repo_read", {"path": SOURCE_PATH}))
    for call in before_test:
        t.turn(call)
    t.turn(("write_new_test", {"path": TEST_PATH, "content": regression_test_text()}))
    t.turn(("run_tests", {"node_ids": [TEST_ID]}))
    t.turn(("finish_state", finish_reproduced()))
    t.turn(("read_work_item", {"part": "repro_evidence"}))
    t.turn(("edit_source", {"path": SOURCE_PATH, "old_text": FIX_OLD, "new_text": FIX_NEW}))
    t.turn(("finish_state", finish_fix()))
    return t.steps


# --- the CLI, read-only commands ----------------------------------------------------------------


def cli_invoke(monkeypatch: Any, env: Env, *args: str) -> Any:
    """Run a `sentinel` command in process against the temporary project (never the checkout)."""
    from typer.testing import CliRunner

    from sentinel import cli

    def load(*_a: Any, **_kw: Any) -> Settings:
        return load_settings(env.root, environ=env.environ)

    monkeypatch.setattr(cli, "load_settings", load)
    return CliRunner().invoke(cli.app, list(args))


def env_at(root: Path, like: Env) -> Env:
    """The same project at another root (a copy), for edit-detection tests."""
    settings = load_settings(root, environ=like.environ)
    return Env(root=root, settings=settings, environ=like.environ,
               instance_id=like.instance_id, report=like.report)


# --- the event page (P2-15), in process ---------------------------------------------------------

def monitor_client(env: Env) -> Any:
    """A logged-in TestClient of the real event page over the project's own index."""
    from fastapi.testclient import TestClient

    from sentinel.monitor import create_app
    from sentinel.wiring import open_trace_reader

    port = env.settings.monitor.port
    app = create_app(env.settings, reader=open_trace_reader(env.settings))
    client = TestClient(app, base_url=f"http://127.0.0.1:{port}")
    token = env.settings.dashboard_token.get_secret_value()
    response = client.post("/login", data={"token": token},
                           headers={"origin": f"http://127.0.0.1:{port}"},
                           follow_redirects=False)
    assert response.status_code == 303, response.text
    return client


def sse_text(client: Any, run_id: str) -> str:
    """The full SSE body of a finished run (the stream ends with `event: end`)."""
    response = client.get(f"/api/runs/{run_id}/events")
    assert response.status_code == 200, response.text
    return response.text


def sse_events(body: str) -> list[dict[str, Any]]:
    out = []
    for block in body.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: ") and line != "data: {}":
                out.append(json.loads(line[len("data: "):]))
    return out
