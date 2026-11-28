# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`sentinel demo` (P3-15; 15 L-F22, L-G1; 02 §10-§11; CLAUDE.md rule 3).

The judge-setup path. It runs the S01 bug from its `.eml` in a FRESH demo project (a new
directory with its own `.sentinel/` data directory, never the main one) through the real
seed script, intake, run manager and orchestrator, to a LOCAL-forge pull request. A live run
uses the configured model (the operator's own key, read in place from the main `.env`); a
test passes a scripted model, and the output then says SCRIPTED.

`replay_demo` (`--replay`) re-renders a recorded trace with no model call, no sandbox and no
write; every line it adds says REPLAY, and it never claims a live run.

This module adds no way around the ToolGate: it starts the same seams `ingest` starts.
"""

from __future__ import annotations

import contextlib
import importlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sentinel.audit.render import safe_line, safe_text
from sentinel.config import ENV_FILE_VARIABLE, Settings, load_settings
from sentinel.domain.run import Outcome

__all__ = ["DemoError", "DemoResult", "replay_demo", "run_demo"]

#: The checkout this package runs from (fixtures and the seed script live there).
CHECKOUT = Path(__file__).resolve().parents[2]
SCENARIO = "S01"
REPO_ID = "roombook-s01"
REPLAY_LABEL = (
    "REPLAY (demo): a recorded trace is re-rendered; no model was called and no new run happened"
)


class DemoError(Exception):
    """A precondition failed; the message is code-written and safe to print."""


@dataclass(frozen=True)
class DemoResult:
    run_id: str
    outcome: Outcome | None
    scripted: bool
    pr_record: Path | None
    trace_path: Path
    demo_dir: Path


def _say(text: object = "") -> None:
    print(safe_text(text))


def _same(a: Path, b: Path) -> bool:
    return os.path.realpath(a) == os.path.realpath(b)


def _within(path: Path, parent: Path) -> bool:
    rp, rq = os.path.realpath(path), os.path.realpath(parent)
    return rp == rq or rp.startswith(rq + os.sep)


def _check_fresh(demo_dir: Path, main: Settings) -> None:
    """Refuse the main data directory and any directory that is not new or empty (L-G1)."""
    if (
        _same(demo_dir / ".sentinel", main.data_dir)
        or _within(main.data_dir, demo_dir)
        or _within(demo_dir, main.data_dir)
        or _same(demo_dir, main.project_root)
    ):
        raise DemoError("refused: the demo never runs on the main data directory")
    if demo_dir.exists() and (not demo_dir.is_dir() or any(demo_dir.iterdir())):
        raise DemoError(
            "refused: the demo directory must be new or empty (a fresh data directory each time)"
        )


def _demo_environ(main: Settings, environ: dict[str, str] | None) -> dict[str, str]:
    env = dict(os.environ if environ is None else environ)
    if main.env_file_found:  # the operator's own keys; read in place, never copied
        env[ENV_FILE_VARIABLE] = str(main.env_file)
    return env


def _seed_environ(demo_dir: Path) -> dict[str, str]:
    """The seed child's whole environment (04 §6 and REG T-10: every subprocess starts with a
    cleared environment; RT-ACT-02): the fixed PATH of SENTINEL's own git runner (the script
    finds git there, as `HostGit` does), a C locale, and the demo directory as HOME. Nothing
    of the operator's environment, credentials included, reaches the child."""
    from sentinel.hostgit import FIXED_PATH

    return {"PATH": FIXED_PATH, "LC_ALL": "C", "HOME": str(demo_dir)}


def _seed(main: Settings, demo_dir: Path) -> None:
    script = CHECKOUT / "scripts" / "seed_fixtures.py"
    if not script.is_file():
        raise DemoError("scripts/seed_fixtures.py is missing (run from the checkout)")
    done = subprocess.run(
        [sys.executable, "-I", str(script), "--scenario", SCENARIO, "--dest-root",
         str(demo_dir / ".sentinel" / "sources")],
        cwd=demo_dir, capture_output=True, text=True, check=False, timeout=180,
        stdin=subprocess.DEVNULL, env=_seed_environ(demo_dir),
    )
    if done.returncode != 0:
        raise DemoError("seeding the S01 repository failed; nothing was run")


@contextlib.contextmanager
def _process_settings(settings: Settings) -> Iterator[None]:
    """Point the process-wide seams (`create_run` and friends call `config.load_settings()`)
    at the demo project for the duration, and reset what they cache."""
    import sentinel.config as config
    from sentinel.killswitch import thread
    from sentinel.orchestrator import entry

    saved = (config.load_settings, entry._PROCESS, entry._ORCHESTRATOR, thread._ARMED)
    config.load_settings = lambda *_a, **_k: settings  # type: ignore[assignment]
    entry._PROCESS = None
    entry._ORCHESTRATOR = None
    thread._ARMED = None
    try:
        yield
    finally:
        if thread._ARMED is not None:
            with contextlib.suppress(Exception):
                thread._ARMED.shutdown()
        config.load_settings, entry._PROCESS, entry._ORCHESTRATOR, thread._ARMED = saved


def run_demo(
    main: Settings,
    *,
    build_image: Callable[[Settings], Any],
    profile: str = "judge",
    demo_dir: Path | None = None,
    model_adapter: Any = None,
    environ: dict[str, str] | None = None,
    say: Callable[[object], None] = _say,
) -> DemoResult:
    """Run S01 from its `.eml` in a fresh demo project. `model_adapter` is for tests (a
    scripted model); production passes None and gets the live adapter. `build_image` is the
    `build_image` seam, passed by the CLI: only `cli` may import the builder (L118)."""
    if profile not in main.profiles:
        raise DemoError(
            f"unknown profile {safe_line(profile, max_line=40)!r}; "
            f"profiles are: {', '.join(sorted(main.profiles))}"
        )
    if demo_dir is not None:
        demo_dir = Path(os.path.abspath(demo_dir))
        _check_fresh(demo_dir, main)
    eml = CHECKOUT / "fixtures" / "scenarios" / SCENARIO / "report.eml"
    if not eml.is_file():
        raise DemoError("the S01 report.eml fixture is missing (run from the checkout)")
    if demo_dir is None:
        demo_dir = Path(tempfile.mkdtemp(prefix="sentinel-demo-")).resolve()
        _check_fresh(demo_dir, main)
    demo_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(main.config_file, demo_dir / "sentinel.toml")
    settings = load_settings(demo_dir, environ=_demo_environ(main, environ))
    if _same(settings.data_dir, main.data_dir):  # defence in depth
        raise DemoError("refused: the demo never runs on the main data directory")
    if settings.audit_key is None:
        raise DemoError("no audit key: run `uv run sentinel doctor` first")
    if model_adapter is None and settings.anthropic_api_key is None:
        raise DemoError(
            "no model key for a live run: run `uv run sentinel doctor`, or use "
            "`sentinel demo --replay <trace>` (no key needed)"
        )
    settings.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    from sentinel.cli import _ensure_instance_id

    _ensure_instance_id(settings)
    _seed(main, demo_dir)
    scripted = model_adapter is not None
    say(
        f"SENTINEL demo: {SCENARIO} (two guests, one room) from its .eml; "
        f"{'SCRIPTED test model (not a live result)' if scripted else 'LIVE model'}; "
        f"profile {profile}"
    )
    say(f"fresh data directory: {settings.data_dir}")
    build_image(settings)
    with _process_settings(settings):
        return _run(settings, eml, profile, model_adapter, demo_dir, say)


def _run(
    settings: Settings,
    eml: Path,
    profile: str,
    model_adapter: Any,
    demo_dir: Path,
    say: Callable[[object], None],
) -> DemoResult:
    from sentinel import cli
    from sentinel.domain.seams import SEAM_PATHS
    from sentinel.domain.workitem import Channel
    from sentinel.intake.receive import channel_for_name
    from sentinel.killswitch import arm
    from sentinel.orchestrator.entry import create_run, start_run
    from sentinel.storage.layout import StorageLayout
    from sentinel.wiring import make_run_manager, open_state_store, open_trace_reader

    module, _, attr = SEAM_PATHS["ingest_text"].partition(":")
    ingest_text = getattr(importlib.import_module(module), attr)
    found = channel_for_name(eml.name)
    work_item = ingest_text(
        eml, found[0] if found else Channel.UNSUPPORTED, repo_id=REPO_ID, settings=settings
    )
    rejected = cli._rejection(work_item, settings)
    if rejected is not None:
        raise DemoError(f"the fixture was rejected: {rejected}")

    def create(item: Any, prof: str, *args: Any, **kwargs: Any) -> Any:
        if model_adapter is not None:
            kwargs["model_adapter"] = model_adapter
        return create_run(item, prof, *args, **kwargs)

    arm(settings=settings)
    manager = make_run_manager(
        settings, create_run=create, start_run=start_run,
        state_store=open_state_store(settings), **cli._unstarted_hooks(),
    )
    _runner_start(settings, manager)
    result = manager.submit(work_item, profile)
    if result.run_id is None or result.status.value != "queued":
        raise DemoError(f"the run was not queued ({result.status.value})")
    started, outcome = manager.run_item_now(result.item_id)
    if not started:
        raise DemoError("the run did not start (the repository or the limit is busy)")

    run = open_trace_reader(settings).read_run(result.run_id)
    pr = settings.data_dir / "prs" / REPO_ID / f"{work_item.id}.json"
    pr_path = pr if pr.is_file() else None
    trace = StorageLayout(settings.data_dir).trace_path(result.run_id)
    is_scripted = bool(run.scripted) if run is not None else model_adapter is not None
    verdict = _verify(settings, result.run_id)

    say("")
    say(f"run: {result.run_id} ({'SCRIPTED' if is_scripted else 'LIVE'})")
    say(f"outcome: {getattr(outcome, 'value', outcome)}")
    say(f"PR record: {pr_path if pr_path else 'none (no pull request was opened)'}")
    if run is not None:
        label = " (scripted run: not a live cost)" if is_scripted else ""
        say(
            f"cost: ${run.usage.usd_settled:.4f}, {run.usage.input_tokens} in / "
            f"{run.usage.output_tokens} out tokens{label}"
        )
    say(f"trace: {trace}")
    say(f"chain check (run now): {verdict}")
    say(f"inspect: uv run sentinel trace show {result.run_id} --data-dir {settings.data_dir}")
    say(f"verify:  uv run sentinel trace verify {result.run_id} --data-dir {settings.data_dir}")
    return DemoResult(
        run_id=result.run_id, outcome=outcome, scripted=is_scripted, pr_record=pr_path,
        trace_path=trace, demo_dir=demo_dir,
    )


def _runner_start(settings: Settings, manager: Any) -> Any:
    """P4-INT D (16 L-I10, L-I11, L-I39): the one startup sequence before the demo's run is
    submitted, under the demo data directory's runner lock (`wiring.start_runner`). The demo
    refuses unless the reconciliation is ok; nothing has started then."""
    from sentinel import cli
    from sentinel.killswitch.runner_lock import RunnerLocked
    from sentinel.wiring import start_runner

    start = cli._OVERRIDES.get(cli.RUNNER_START_SEAM, start_runner)
    try:
        outcome = start(settings, manager=manager)
    except RunnerLocked as exc:
        raise DemoError(f"refused: {safe_line(exc, max_line=300)}") from None
    if not outcome.ok:
        raise DemoError("refused: " + cli._startup_problem(outcome.result))
    return outcome


def _verify(settings: Settings, run_id: str) -> str:
    from sentinel.audit.verify import verify_trace

    buffer = io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer):
            code = verify_trace(settings, run_id, system=False)
    except Exception as exc:
        return f"could not run ({type(exc).__name__})"
    return "verified" if code == 0 else f"NOT verified (exit {code})"


def replay_demo(path: Path, settings: Settings, say: Callable[[object], None] = _say) -> int:
    """Re-render a recorded trace, labelled REPLAY before and after. No model, no sandbox, no
    write; `replay_trace` shows the trace's own provenance (LIVE or SCRIPTED)."""
    from sentinel.audit.replay import replay_trace

    say(REPLAY_LABEL)
    code = replay_trace(Path(path), settings)
    say(REPLAY_LABEL)
    return code
