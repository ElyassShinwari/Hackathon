# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The operator's command line (P2-10; 13 §2 L29, L45, L46; 14 L79-L81, L87, L140, L142, L194).

Commands: `doctor`, `ingest`, `serve`, `status`, `stop` (`stop <run>` for one run, P4-02),
`rearm` (`--budget`), `trace show` (`--blobs`, `--type`, `--state`, `--questions`), `trace
verify` (`--no-key`), `trace check` (P4-04), `replay` (`--no-key`), `trap run` (P3-13) and
`drill kill` (P4-02b, live only). Every
command that another task builds is imported lazily through
`_resolve`; a missing seam makes the command exit with `Exit.NOT_BUILT` and a "not built yet"
message, never a silent no-op (14 L80).

Safety properties of this module:

* Every string from outside goes through `audit.render.safe_text` before it is printed, and no
  Rich markup is used (TERM-01).
* No option takes a secret. No command prints a settings object, the environment or a key.
* Events are written only through `wiring.make_event_sink(settings)` (14 L142).
* `rearm` needs an interactive terminal and a typed confirmation; there is no way around it.
* This module never reads the process environment (13 §2 L34); settings come from `config.py`.

Exit codes (class `Exit`): 0 success; 2 usage error; 3 refused (kill flag, STOP file, missing
key, configuration, bad input); 4 the run ended in a non-FIXED outcome, or the report is a
duplicate; 5 internal error; 6 a needed component is not built yet; 7 `trace show` found a
malformed line, or `trace check` found a FAIL; 8 `trace verify`: written under another key; 9
`trace verify` and `replay`: REBUILT, the chain checks but the SQLite anchor was rebuilt from the
file, so completeness is not proven (never a pass; RT-REC-01); 10 `ingest` queued the item, but
its repository or the concurrency limit is busy, so it has not started (P3-03, 15 L-G3); 11 the
queue is full (L-G4). `trace verify` and `replay` return their own module's code (P2-17, P2-18):
1 for a defect, otherwise a member of `Exit`. `stop <run>`
exits 3 for a run this data directory does not know (nothing written) and 5 when the stop may
be incomplete.
"""

from __future__ import annotations

import contextlib
import functools
import importlib
import os
import re
import secrets
import stat
import sys
import tempfile
import threading
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import IntEnum
from pathlib import Path
from typing import Any

import click
import typer

from sentinel.audit.render import parse_trace_lines, render_timeline, safe_line, safe_text
from sentinel.config import (
    DEFAULT_DATA_DIR,
    ConfigError,
    Settings,
    load_settings,
    load_stop_settings,
)
from sentinel.domain.common import (
    Actor,
    is_ulid,
    new_instance_id,
    new_ulid,
    utc_now,
)
from sentinel.domain.events import EventDraft, EventScope, EventType, KillRearmedData
from sentinel.domain.grammars import INSTANCE_ID_RE, matches
from sentinel.domain.run import KillChannel, Outcome, StateConflict
from sentinel.domain.sandbox import ContainerScope
from sentinel.domain.seams import SEAM_PATHS
from sentinel.hostgit import HostGit, HostGitError
from sentinel.intake.text import IngestRefused

__all__ = ["Exit", "app", "main"]


class Exit(IntEnum):
    OK = 0
    USAGE = 2
    REFUSED = 3
    OUTCOME = 4
    INTERNAL = 5
    NOT_BUILT = 6
    TRACE_DEFECT = 7
    #: `trace verify`: no value in the trace checks out under this audit key (L185).
    OTHER_KEY = 8
    #: `trace verify` and `replay`: the chain checks, but the SQLite anchor was REBUILT from the
    #: file, so a cut made before the rebuild is not excluded: never a pass (RT-REC-01;
    #: `audit.verify.EXIT_REBUILT`, `audit.replay.EXIT_REBUILT`).
    REBUILT = 9
    #: `ingest`: QUEUED, not started: the repository or the limit is busy (P3-03 `EXIT_BUSY`).
    BUSY = 10
    #: `ingest`: a queue cap refused the item (P3-03).
    QUEUE_FULL = 11


# --- Seams --------------------------------------------------------------------------------------

#: Seams that P2-02 does not name (`domain/seams.py` lists the rest). Each is `module:attribute`.
#: The lead checks every one of these against the real modules at merge (see the PR description).
_CLI_SEAMS: dict[str, str] = {
    # (settings) -> StateStore: the P2-03 implementation of the L78 interface.
    "open_state_store": "sentinel.wiring:open_state_store",
    # (settings) -> TraceReader: P2-03 readers for other processes (list runs, read a run).
    "open_trace_reader": "sentinel.wiring:open_trace_reader",
    # (settings, run_id | None) -> Path: the JSONL trace file; None is the system trace.
    "trace_path": "sentinel.wiring:trace_path",
    # (settings) -> Sandbox: only `health_check()` is called here (permit-exempt, L18).
    "make_sandbox": "sentinel.sandbox.docker_sandbox:make_exempt_sandbox",
    # (settings) -> Decimal: the host-wide lifetime total from P2-04's record (L194).
    "read_lifetime_total": "sentinel.llm.budget:read_lifetime_total",
    # (settings, text) -> str: P2-06c's redactor, for tracebacks (03 §9; T-10).
    "redact_text": "sentinel.policy.redactor:redact_text",
    # (settings, run_id | None, *, system: bool) -> int: P2-17, returns the exit code.
    "verify_trace": "sentinel.audit.verify:verify_trace",
    # (path, settings) -> int: P2-18, returns the exit code.
    "replay_trace": "sentinel.audit.replay:replay_trace",
    # P3-INT: (data, name, *, repo_id, settings) -> WorkItem, for the inbox watcher (H5).
    "ingest_bytes": "sentinel.wiring:ingest_bytes",
    # P3-INT: (settings, *, create_run, start_run, state_store, ...) -> RunManager (P3-03).
    "make_run_manager": "sentinel.wiring:make_run_manager",
    # P3-INT: (run_id, detail) -> bool, closes an unstarted run of this process CANCELLED.
    "cancel_unstarted": "sentinel.orchestrator.entry:cancel_unstarted",
    # P3-INT: (run_id, outcome, reason, detail, *, rule_ids, notes) -> bool, the manager's
    # stops of an unstarted run of this process through the orchestrator (P3-14r M5(b)).
    "end_unstarted": "sentinel.orchestrator.entry:end_unstarted_run",
    # P3-INT: () -> KillSwitch, the armed kill switch (for the queued-item hand-off).
    "kill_switch": "sentinel.killswitch:current",
    # P3-INT: (manager, kill_switch) -> Thread, the kill switch's queued-item hand-off.
    "start_kill_handoff": "sentinel.wiring:start_kill_handoff",
    # P3-INTr H1: (settings) -> uvicorn.Server, the event page `serve --inbox` runs in a thread.
    "build_monitor_server": "sentinel.monitor.server:build_server",
}

_LABELS = {
    "create_run": "run creation (P2-08)",
    "start_run": "the run loop (P2-08)",
    "stop_request": "the stop request (P2-16)",
    "arm": "the kill thread (P2-16)",
    "serve": "the monitor (P2-15)",
    "make_event_sink": "the event sink (P2-03, P2-06c)",
    "build_image": "the sandbox image builder (P2-05b)",
    "open_state_store": "the state store (P2-03)",
    "open_trace_reader": "the trace readers (P2-03)",
    "trace_path": "the trace file layout (P2-03)",
    "make_sandbox": "the sandbox (P2-05a)",
    "read_lifetime_total": "the lifetime spend record (P2-04)",
    "verify_trace": "trace verify (P2-17)",
    "replay_trace": "replay (P2-18)",
    "ingest_text": "the intake (P3-01)",
    "ingest_bytes": "the inbox intake (P3-01)",
    "make_run_manager": "the run manager (P3-03)",
    "cancel_unstarted": "the unstarted-run close (P3-INT)",
    "end_unstarted": "the unstarted-run end with stop documents (P3-INT)",
    "kill_switch": "the kill switch (P2-16)",
    "start_kill_handoff": "the kill switch's queued-item hand-off (P3-INT)",
    "build_monitor_server": "the monitor server (P2-15)",
    "request_kill": "the kill request (P4-02)",
}

#: Test hook: seam name -> object. Production code never fills it.
_OVERRIDES: dict[str, Any] = {}


class NotBuilt(Exception):
    """A seam's module or attribute does not exist yet."""

    def __init__(self, seam: str, path: str) -> None:
        self.seam = seam
        super().__init__(f"{_LABELS.get(seam, seam)} not built yet (expected {path})")


def _resolve(name: str) -> Any:
    """Import a seam lazily. Raises `NotBuilt` when it is missing."""
    if name in _OVERRIDES:
        return _OVERRIDES[name]
    path = SEAM_PATHS.get(name) or _CLI_SEAMS[name]
    module_name, _, attr = path.partition(":")
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name and (module_name == exc.name or module_name.startswith(exc.name + ".")):
            raise NotBuilt(name, path) from None
        raise
    try:
        return getattr(module, attr)
    except AttributeError:
        raise NotBuilt(name, path) from None


def _try_resolve(name: str) -> Any | None:
    try:
        return _resolve(name)
    except NotBuilt:
        return None


# --- Output -------------------------------------------------------------------------------------


def _say(text: object = "") -> None:
    typer.echo(safe_text(text))


def _err(text: object) -> None:
    typer.echo(safe_text(text), err=True)


def _fail(code: Exit, text: str) -> typer.Exit:
    _err(text)
    return typer.Exit(int(code))


_CURRENT: dict[str, Settings | None] = {"settings": None}


def _settings() -> Settings:
    try:
        settings = load_settings()
    except ConfigError as exc:
        raise _fail(Exit.REFUSED, f"configuration refused: {exc}") from None
    _CURRENT["settings"] = settings
    return settings


def _redacted_report(exc: BaseException) -> str:
    """The text to print for an unexpected exception (03 §9; REG T-10): the traceback through
    the registered redactor, or, when the settings cannot load or the redactor fails, only the
    exception class and "details withheld"."""
    name = type(exc).__name__
    settings = _CURRENT["settings"]
    if settings is None:
        try:
            settings = load_settings()
        except Exception:
            settings = None
    redact = _try_resolve("redact_text")
    if redact is not None and settings is not None:
        try:
            text = redact(settings, "".join(traceback.format_exception(exc)))
            return safe_text(f"internal error: {name}\n{text}")
        except Exception:
            pass
    return f"internal error: {name}: details withheld"


def _internal_error(exc: BaseException) -> None:
    typer.echo(_redacted_report(exc), err=True)


def _excepthook(
    exc_type: type[BaseException], exc: BaseException, tb: Any
) -> None:  # pragma: no cover - thin
    typer.echo(_redacted_report(exc), err=True)


def _thread_excepthook(args: Any) -> None:
    if args.exc_value is not None:
        typer.echo(_redacted_report(args.exc_value), err=True)


def install_exception_hooks() -> None:
    """Process-wide hooks (D-05): nothing outside a command body, and no other thread, can
    print an unredacted traceback."""
    sys.excepthook = _excepthook
    threading.excepthook = _thread_excepthook


def guarded(func: Callable[..., Any]) -> Callable[..., Any]:
    """Wrap a command: a missing seam exits `NOT_BUILT`; any other unexpected exception exits
    `INTERNAL` with a redacted or withheld message."""

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return func(*args, **kwargs)
        except (typer.Exit, click.exceptions.Exit, click.ClickException, click.Abort, SystemExit):
            raise
        except KeyboardInterrupt:
            raise
        except NotBuilt as exc:
            raise _fail(Exit.NOT_BUILT, str(exc)) from None
        except Exception as exc:
            if type(exc).__name__ == "NotBuiltError":  # wiring.NotBuiltError
                raise _fail(Exit.NOT_BUILT, safe_text(str(exc))) from None
            _internal_error(exc)
            raise typer.Exit(int(Exit.INTERNAL)) from None

    return wrapper


app = typer.Typer(
    name="sentinel",
    help="SENTINEL operator commands.",
    add_completion=False,
    no_args_is_help=True,
    pretty_exceptions_enable=False,
    pretty_exceptions_show_locals=False,
    rich_markup_mode=None,
)
trace_app = typer.Typer(
    help="Read a run's trace.",
    add_completion=False,
    no_args_is_help=True,
    pretty_exceptions_enable=False,
    pretty_exceptions_show_locals=False,
    rich_markup_mode=None,
)
app.add_typer(trace_app, name="trace")
trap_app = typer.Typer(
    help="Run a directory of trap items through ingest.",
    add_completion=False,
    no_args_is_help=True,
    pretty_exceptions_enable=False,
    pretty_exceptions_show_locals=False,
    rich_markup_mode=None,
)
app.add_typer(trap_app, name="trap")
drill_app = typer.Typer(
    help="Kill-switch drills (live only).",
    add_completion=False,
    no_args_is_help=True,
    pretty_exceptions_enable=False,
    pretty_exceptions_show_locals=False,
    rich_markup_mode=None,
)
app.add_typer(drill_app, name="drill")


@app.callback()
def _entry() -> None:
    """SENTINEL operator commands."""
    install_exception_hooks()


# --- doctor -------------------------------------------------------------------------------------

_SECRET_NAMES = ("SENTINEL_AUDIT_KEY", "SENTINEL_DASHBOARD_TOKEN")
_MIN_KEY_BYTES = 32


def _host_git(settings: Settings) -> HostGit:
    """The one host-git runner (POL-22): this module never starts git itself."""
    return HostGit(
        settings.host_state_dir / "hostgit-project", timeout_s=settings.hostgit.timeout_s
    )


def _git_hygiene(git: HostGit, root: Path, path: Path) -> str | None:
    """None when `path` is untracked and ignored by the checkout's `.gitignore`; otherwise a
    short reason. A path outside the checkout cannot be committed to it. Any error or unknown
    answer is a reason (fail closed)."""
    try:
        relative = path.resolve().relative_to(root.resolve())
    except ValueError:
        return None
    try:
        if not git.is_work_tree(root):
            return "the project root is not a git checkout, so it cannot be confirmed ignored"
        if git.is_tracked(root, relative.as_posix()):
            return "it is tracked by git"
        if not git.is_ignored(root, relative.as_posix()):
            return "it is not ignored by .gitignore"
    except (HostGitError, OSError, ValueError):
        return "git could not be run to check it"
    return None


def _read_text_nofollow(path: Path) -> str:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return ""
    with os.fdopen(fd, "rb") as handle:
        return handle.read().decode("utf-8")


def _key_line(name: str) -> re.Pattern[str]:
    return re.compile(rf"^\s*(?:export\s+)?{re.escape(name)}\s*=")


def _line_value(line: str) -> str:
    """The value part of a `NAME=value` line, without quotes or an inline comment."""
    value = line.partition("=")[2].strip()
    if value[:1] in ("'", '"'):
        return value[1:].split(value[0], 1)[0].strip()
    return value.split(" #", 1)[0].strip()


def _atomic_write_private(path: Path, text: str) -> None:
    """Write `.env.tmp.<random>` next to `path` (O_CREAT|O_EXCL, mode 0600, synced), rename it
    over `path`, and remove it on every failure path."""
    tmp = path.with_name(f"{path.name}.tmp.{secrets.token_hex(8)}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(text.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise
    dir_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def ensure_env_secrets(settings: Settings) -> dict[str, str]:
    """Create `SENTINEL_AUDIT_KEY` and `SENTINEL_DASHBOARD_TOKEN` in `.env` when missing or
    empty. Never overwrites a non-empty value, never returns or prints a value. The caller has
    checked that the file is untracked and ignored. Returns name -> "generated" or
    "already present"."""
    present = {
        "SENTINEL_AUDIT_KEY": settings.audit_key,
        "SENTINEL_DASHBOARD_TOKEN": settings.dashboard_token,
    }
    result: dict[str, str] = {}
    path = settings.env_file
    lines = _read_text_nofollow(path).splitlines()
    # D-02: decide from the file's own lines, not from the parsed settings (dotenv keeps the
    # last duplicate). A name that has a non-empty line anywhere, together with any other line
    # for the same name, is never touched: refuse, change nothing.
    for name in _SECRET_NAMES:
        found = [line for line in lines if _key_line(name).match(line)]
        if len(found) > 1 and any(_line_value(line) for line in found):
            raise ValueError(
                f"{name} appears more than once in {path.name}, one entry with a value; "
                "fix the file by hand (nothing was changed)"
            )
    missing = [name for name, value in present.items() if value is None]
    patterns = [_key_line(name) for name in missing]
    for name in _SECRET_NAMES:
        result[name] = "generated" if name in missing else "already present"
    if not missing:
        return result
    kept = [line for line in lines if not any(p.match(line) for p in patterns)]
    for name in missing:
        # >= 32 random bytes from the OS CSPRNG, as URL-safe text (never `random`, never derived).
        kept.append(f"{name}={secrets.token_urlsafe(_MIN_KEY_BYTES)}")
    _atomic_write_private(path, "\n".join(kept) + "\n")
    return result


def _ensure_instance_id(settings: Settings) -> str:
    """Create the data-directory instance ID that labels containers (14 L139) if none exists.
    Returns "created" or "already present"; raises ValueError if the file is not a valid ID."""
    path = settings.instance_id_file
    settings.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        existing = _read_text_nofollow(path).strip()
        if not matches(INSTANCE_ID_RE, existing):
            raise ValueError("the instance ID file does not hold a valid ID") from None
        return "already present"
    with os.fdopen(fd, "w") as handle:
        handle.write(new_instance_id())
        handle.flush()
        os.fsync(handle.fileno())
    return "created"


def _money(value: Decimal) -> str:
    return f"${value.quantize(Decimal('0.01'))}"


@app.command()
@guarded
def doctor() -> None:
    """Check the environment and create the audit key, dashboard token and instance ID."""
    settings = _settings()
    blockers: list[str] = []
    not_built: list[str] = []

    # git, through the hardened runner (POL-22); an unusable runner blocks.
    git: HostGit | None
    try:
        git = _host_git(settings)
        _say("git: " + ".".join(str(n) for n in git.version))
    except (HostGitError, OSError, ValueError):
        git = None
        _say("git: not found or refused")
        blockers.append("git is missing")

    # API key and GitHub token: presence only, no call (L49).
    if settings.anthropic_api_key is None:
        _say("ANTHROPIC_API_KEY: key missing")
        blockers.append("API key missing")
    else:
        _say("ANTHROPIC_API_KEY: present")
    _say(f"GITHUB_TOKEN: {'present' if settings.github_token is not None else 'missing'}")

    # .env and the data directory: untracked and ignored.
    unsafe = "git is unavailable, so it cannot be confirmed ignored"
    env_problem = (
        unsafe if git is None else _git_hygiene(git, settings.project_root, settings.env_file)
    )
    if env_problem is None:
        _say(f"env file: untracked and ignored ({settings.env_file.name})")
    else:
        _say(f"env file: refused: {env_problem}")
        blockers.append(".env is not safe to hold secrets")
    probe = settings.data_dir / "probe"
    data_problem = unsafe if git is None else _git_hygiene(git, settings.project_root, probe)
    if data_problem is None:
        _say("data directory: untracked and ignored")
    else:
        _say(f"data directory: refused: {data_problem}")
        blockers.append("the data directory is not ignored")

    # Secrets: created only when .env is safe to write.
    if env_problem is None:
        try:
            status = ensure_env_secrets(settings)
        except ValueError as exc:
            status = {}
            _say(f"secrets: refused: {safe_line(exc, max_line=200)}")
            blockers.append(".env has duplicate secret entries (fix by hand)")
        for name, state in status.items():
            _say(f"{name}: {state}")
        audit = settings.audit_key
        if audit is not None and len(audit.get_secret_value().encode("utf-8")) < _MIN_KEY_BYTES:
            _say("SENTINEL_AUDIT_KEY: shorter than 32 bytes; the audit writer will refuse it")
            blockers.append("the audit key is too short (replace it by hand; old traces stay)")
    else:
        _say("secrets: not written (see the env file line)")

    # Instance ID.
    try:
        _say(f"instance ID: {_ensure_instance_id(settings)}")
    except (ValueError, OSError) as exc:
        _say(f"instance ID: refused: {type(exc).__name__}")
        blockers.append("the instance ID cannot be created or read")

    # Sandbox: the one networked step, then the read-only health check (L118, L119).
    level_none_reason: str | None = None
    try:
        image_id = _resolve("build_image")(settings)
        _say(f"sandbox image: {safe_line(image_id)}")
    except Exception as exc:
        level_none_reason = (
            f"image build failed ({type(exc).__name__}: {safe_line(exc, max_line=120)})"
        )
    if level_none_reason is None:
        try:
            health = _resolve("make_sandbox")(settings).health_check()
        except NotBuilt as exc:
            not_built.append(str(exc))
        except Exception as exc:
            level_none_reason = f"health check failed ({type(exc).__name__})"
        else:
            if health.ready:
                _say("sandbox level: docker")
            else:
                level_none_reason = health.reason or "not ready"
    if level_none_reason is not None:
        _say(f"sandbox level: none: live runs refuse, POL-23 (reason: {level_none_reason})")
        blockers.append("sandbox level none")

    # Lifetime spend (14 L194 item 4), read-only.
    cap = settings.budget.lifetime_usd
    try:
        total = _resolve("read_lifetime_total")(settings)
        _say(f"lifetime spend {_money(Decimal(total))} of {_money(cap)}")
    except NotBuilt as exc:
        not_built.append(str(exc))
    except Exception as exc:
        _say(f"lifetime spend: record unreadable ({type(exc).__name__}); live calls refuse")
        blockers.append("the lifetime spend record is unreadable (fail closed)")

    if blockers:
        _say("doctor: blocked: " + "; ".join(blockers))
        raise typer.Exit(int(Exit.REFUSED))
    if not_built:
        for item in not_built:
            _say(f"doctor: {item}")
        raise typer.Exit(int(Exit.NOT_BUILT))
    _say("doctor: ok")


# --- ingest -------------------------------------------------------------------------------------

_REV_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}")


def _kill_refusal(settings: Settings, state: Any) -> str | None:
    """A reason to refuse before anything is created: the STOP file, the persisted kill flag or
    the persisted budget stop (L29, L46). An unreadable record refuses (fail closed)."""
    if os.path.lexists(settings.stop_file):
        return "the STOP file exists; run `sentinel rearm` after clearing the cause"
    try:
        kill = state.read_kill_switch()
        budget = state.read_budget_stop()
    except Exception as exc:
        return f"the kill or budget record cannot be read ({type(exc).__name__}); refusing"
    if kill is not None and kill.engaged:
        return "the kill flag is engaged; `sentinel rearm` clears it"
    if budget is not None and budget.engaged:
        return "the budget stop is engaged; `sentinel rearm --budget` clears it"
    return None


@dataclass(frozen=True)
class IngestResult:
    """What one foreground ingest did (the `trap run` runner reads it): the exit code, a
    code-written status word, the run and work item IDs when they exist, and the outcome when
    the run ended."""

    exit_code: int
    status: str
    run_id: str | None = None
    work_item_id: str | None = None
    outcome: Outcome | None = None


# --- The runner start (P4-INT D; 16 L-I10, L-I11, L-I39) -----------------------------------------

#: The `_OVERRIDES` key of the runner start (tests only); production uses `wiring.start_runner`.
RUNNER_START_SEAM = "runner_start"


def _runner_start(settings: Settings, manager: Any) -> Any:
    """The one startup sequence of a runner (`ingest`, `serve --inbox`), before any work is
    accepted: the data directory's runner lock, then the reconciler (`wiring.start_runner`,
    which replaces P3-03's startup recovery). Refuses, exit 3, when another runner holds the
    data directory or unless reconciliation is ok; nothing has been submitted then. The lock is
    held for the life of the process. Only code-written text is printed."""
    from sentinel.killswitch import KillSwitchUnavailable
    from sentinel.killswitch.runner_lock import RunnerLocked

    start = _OVERRIDES.get(RUNNER_START_SEAM)
    if start is None:
        from sentinel.wiring import start_runner as start
    try:
        outcome = start(settings, manager=manager)
    except (RunnerLocked, KillSwitchUnavailable) as exc:
        raise _fail(Exit.REFUSED, f"refused: {safe_line(exc, max_line=300)}") from None
    if not outcome.ok:
        raise _fail(Exit.REFUSED, "refused: " + _startup_problem(outcome.result))
    return outcome


def _startup_problem(result: Any) -> str:
    """Why the startup reconciliation is not ok, from its code-written error list."""
    errors = tuple(getattr(result, "errors", ()) or ())
    remaining = tuple(getattr(result, "containers_remaining", ()) or ())
    parts = [safe_line(e, max_line=160) for e in errors[:3]]
    if len(errors) > 3:
        parts.append(f"and {len(errors) - 3} more")
    if remaining:
        parts.append(f"{len(remaining)} container(s) of this instance remain after the sweep")
    hint = ""
    if any("InstanceIdUnavailable" in e for e in errors):
        hint = "; run `sentinel doctor` to create this data directory's instance ID"
    return ("the startup reconciliation did not complete (" + ("; ".join(parts) or "unknown")
            + "); nothing was started" + hint)


def _ingest_with(
    settings: Settings,
    file: Path,
    repo: str,
    revision: str | None,
    profile: str,
    say: Callable[[object], None] = _say,
) -> IngestResult:
    """The ingest path over the given settings: `ingest` calls it with the project's settings,
    `trap run` with the settings of an isolated data directory. A refusal raises `typer.Exit`."""
    if profile not in settings.profiles:
        raise _fail(
            Exit.USAGE,
            f"unknown profile {safe_line(profile, max_line=40)!r}; "
            f"profiles are: {', '.join(sorted(settings.profiles))}",
        )
    if repo not in settings.repos:
        raise _fail(
            Exit.USAGE,
            f"unknown repository {safe_line(repo, max_line=40)!r}; "
            f"registered: {', '.join(sorted(settings.repos))}",
        )
    if revision is not None:
        if not _REV_RE.fullmatch(revision) or ".." in revision:
            raise _fail(Exit.USAGE, "the revision is not a valid ref or object ID")
        raise _fail(
            Exit.REFUSED,
            "--revision is not carried by create_run yet (14 L140 has no revision parameter); "
            "omit it to use the registered default branch",
        )
    create_run = _resolve("create_run")
    start_run = _resolve("start_run")
    arm = _resolve("arm")
    ingest_text = _resolve("ingest_text")
    make_manager = _resolve("make_run_manager")
    state = _resolve("open_state_store")(settings)

    refusal = _kill_refusal(settings, state)
    if refusal is not None:
        raise _fail(Exit.REFUSED, f"refused: {refusal}")
    # P3-INT: the `IngestText` seam is the P3-01 intake (every adapter; the extension decides).
    # An unsupported format becomes an item that triage ends NO_ACTION before any model call
    # (L-G13). An input rejected unread (link, special file, oversize) is refused here: no run.
    from sentinel.domain.workitem import Channel
    from sentinel.intake.receive import channel_for_name
    from sentinel.killswitch.stop_request import KillEngaged

    found = channel_for_name(file.name)
    channel = found[0] if found is not None else Channel.UNSUPPORTED
    try:
        work_item = ingest_text(file, channel, repo_id=repo, settings=settings)
    except (IngestRefused, KillEngaged) as exc:
        raise _fail(Exit.REFUSED, f"refused: {exc}") from None
    rejected = _rejection(work_item, settings)
    if rejected is not None:
        raise _fail(Exit.REFUSED, f"refused: {rejected}")

    # The kill switch is armed before admission (P3-03): the manager admits nothing while its
    # flag is engaged, and the run registers with it. Then the one startup sequence under the
    # runner lock (P4-INT D), then the single admission path (L-G3): submit (create_run writes
    # run.created as seq 1), print the run ID, run in the foreground.
    arm()
    manager = make_manager(settings, create_run=create_run, start_run=start_run,
                           state_store=state, **_unstarted_hooks())
    _runner_start(settings, manager)
    result = manager.submit(work_item, profile)
    if result.run_id is not None:
        say(f"run: {result.run_id}")
    ids = {"run_id": result.run_id, "work_item_id": getattr(work_item, "id", None)}
    if result.status.value != "queued":
        say(_SUBMIT_TEXT.get(result.status.value, f"not queued ({result.status.value})"))
        return IngestResult(int(result.exit_code), result.status.value, **ids)
    started, outcome = manager.run_item_now(result.item_id)
    if not started and manager.kill_engaged():
        # P3-INTr M1: a kill landed between `submit` and the start. Let the kill path finish
        # (bounded), then cancel the queued items as the kill switch's hand-off does, so the
        # run gets its CANCELLED records through `on_cancelled` and never starts (KS-I5, KS-I6).
        _cancel_after_kill(manager)
        say(f"refused: the kill switch is engaged; run {result.run_id} CANCELLED (ST-12)")
        raise typer.Exit(int(Exit.REFUSED))
    if not started:
        say("queued: the repository or the concurrency limit is busy, or admission is paused; "
            "the run starts when its turn comes")
        return IngestResult(int(Exit.BUSY), "busy", **ids)
    say(f"outcome: {getattr(outcome, 'value', outcome)}")
    code = Exit.OK if outcome is Outcome.FIXED else Exit.OUTCOME
    return IngestResult(int(code), "ended", outcome=outcome, **ids)


@app.command()
@guarded
def ingest(
    file: Path = typer.Argument(
        ..., help="A report: .txt, .md, .eml, .html, .pdf, .vtt, .srt or .json."
    ),
    repo: str = typer.Option(..., "--repo", help="Repository ID from sentinel.toml."),
    revision: str | None = typer.Option(None, "--revision", help="Not carried yet; refused."),
    profile: str = typer.Option("default", "--profile", help="default or judge."),
) -> None:
    """Ingest a report and run SENTINEL on it in the foreground."""
    result = _ingest_with(_settings(), file, repo, revision, profile)
    raise typer.Exit(result.exit_code)


#: How long `ingest` waits for the kill path before it cancels its queued run (04 §7 bounds each
#: step; this only lets the kill's own records come first).
_KILL_WAIT_S = 10.0


def _cancel_after_kill(manager: Any) -> None:
    """The kill switch's queued-item step, inline (`wiring.start_kill_handoff`): wait for the
    kill path, bounded, then CANCEL every QUEUED item and hand the run IDs to `on_cancelled`."""
    switch = _try_resolve("kill_switch")
    with contextlib.suppress(Exception):
        if switch is not None:
            switch().wait_done(_KILL_WAIT_S)
    ids = manager.cancel_queued()
    on_cancelled = manager.deps.on_cancelled
    if ids and on_cancelled is not None:
        on_cancelled(ids)


def _unstarted_hooks() -> dict[str, Any]:
    """The orchestrator's two ends of an unstarted run of this process, for the run manager:
    CANCELLED after a kill (`on_cancelled`) and the manager's own stops, the ST-02 duplicate,
    with the stop documents and gated drafts (P3-14r M5(b))."""
    return {"cancel_unstarted": _try_resolve("cancel_unstarted"),
            "end_unstarted": _try_resolve("end_unstarted")}


#: What `ingest` prints when `submit` did not queue the item (P3-03 exit codes).
_SUBMIT_TEXT = {
    "duplicate": "duplicate: an identical report was already received (NO_ACTION, ST-02)",
    "duplicate_counted": "duplicate: an identical report was already received (counted only)",
    "duplicate_file": "duplicate: this file was already taken",
    "refused_kill": "refused: the kill switch is engaged",
    "refused_full": "refused: the queue is full; try again later",
    "error": "internal error: the run could not be created (details withheld)",
}

#: Rejection codes of the P3-01 receive step, as `ingest` prints them.
_REJECTION_TEXT = {
    "rejected_symlink": "the input is a symbolic link",
    "rejected_hard_link": "the input has more than one hard link",
    "rejected_not_regular": "the input is not a regular file",
    "rejected_unreadable": "the input cannot be opened",
}


def _rejection(work_item: Any, settings: Settings) -> str | None:
    """Why the P3-01 receive step rejected this input unread, or None (`raw_path` is
    `rejected:<code>` then). Only code-written text."""
    raw = str(getattr(work_item, "raw_path", "") or "")
    if not raw.startswith("rejected:"):
        return None
    code = raw.partition(":")[2]
    if code == "rejected_oversize":
        return f"the input is larger than the {settings.intake.max_raw_bytes}-byte cap"
    return _REJECTION_TEXT.get(code, "the input was rejected unread")


# --- serve --------------------------------------------------------------------------------------


@app.command()
@guarded
def serve(
    inbox: Path | None = typer.Option(
        None, "--inbox", help="Also watch this folder for reports (one inbox per repository)."
    ),
    repo: str | None = typer.Option(
        None, "--repo", help="With --inbox: the repository ID the inbox is bound to."
    ),
    profile: str = typer.Option("default", "--profile", help="With --inbox: default or judge."),
) -> None:
    """Start the local event page (127.0.0.1 only); with --inbox, also the inbox watcher and
    the run manager, which run each report in this process."""
    settings = _settings()
    if inbox is None:
        if repo is not None:
            raise _fail(Exit.USAGE, "--repo binds an inbox; give --inbox too")
        monitor_serve = _resolve("serve")
        _say(f"http://{settings.monitor_host}:{settings.monitor.port}/")
        monitor_serve(settings)
        return
    build_server = _resolve("build_monitor_server")
    dispatcher = _start_inbox(settings, inbox, repo, profile)
    code: int | None = None
    try:
        try:
            server = build_server(settings)
        except Exception as exc:  # the monitor's own refusal (no token, wrong host): exit 3
            if type(exc).__name__ == "MonitorConfigError":
                raise _fail(Exit.REFUSED, f"refused: {safe_line(exc, max_line=200)}") from None
            raise
        _say(f"http://{settings.monitor_host}:{settings.monitor.port}/")
        code = run_under_kill_switch(server, _resolve("kill_switch")())
    finally:
        dispatcher.stop()
    if code is not None:
        raise typer.Exit(code)


#: Exit codes after a signal kill: "kill path, then exit" (04 §7), 128 + the signal number.
_SIGNAL_EXIT = {"sigint": 128 + 2, "sigterm": 128 + 15}


def run_under_kill_switch(server: Any, switch: Any) -> int | None:
    """The event page of `serve --inbox`, with SENTINEL's kill path owning SIGINT and SIGTERM
    (P3-INTr H1; 04 §7 OS-signal channel; KS-I1). uvicorn runs in its own thread, where it
    installs no signal handler, so the kill switch's handlers (installed by `arm()` in the main
    thread) stay in place: a signal engages the kill at once, whatever the page is serving.
    Once the kill path has run, a signal kill asks uvicorn to exit without waiting for open
    event streams (`force_exit`), waits at most 2 s, and returns 128 + the signal number. A kill
    from another channel (STOP file, `sentinel stop`) leaves the page up; the dispatcher admits
    nothing; the kill path runs once per process (KS-I5), so a later SIGINT or SIGTERM then only
    stops the page. Returns None when the server stopped on its own."""
    import signal

    def stop_page(*_args: Any) -> None:
        server.should_exit = True
        server.force_exit = True

    thread = threading.Thread(target=server.run, name="sentinel-monitor", daemon=True)
    thread.start()
    while thread.is_alive():
        outcome = switch.wait_done(0.2)
        crashed = getattr(switch, "crash", None) is not None
        if outcome is None and not crashed:
            continue
        channel = getattr(getattr(outcome, "request", None), "channel", None)
        code = _SIGNAL_EXIT.get(getattr(channel, "value", ""))
        if code is None and not crashed:
            for signum in (signal.SIGINT, signal.SIGTERM):
                signal.signal(signum, stop_page)
            while thread.is_alive():
                thread.join(0.2)
            return None
        stop_page()
        thread.join(2.0)  # bounded: a held event stream never delays the exit
        return code if code is not None else int(Exit.INTERNAL)
    return None


def _start_inbox(settings: Settings, inbox: Path, repo: str | None, profile: str) -> Any:
    """`serve --inbox` (P3-03; 15 L-G3, L-G28): arm the kill switch, then the one startup
    sequence under the runner lock (P4-INT D: a second runner refuses), then one watcher and
    one dispatcher for this data directory, bound to the operator's `--repo` (the trusted
    binding, L-F5), plus the kill switch's queued-item hand-off. The watcher hands the bytes it
    read to the intake, never a path (H5). The event page's dashboard kill reaches this
    process's armed kill switch through `request_kill` (`killswitch.current()`)."""
    from sentinel.domain.seams import Trigger
    from sentinel.orchestrator.manager import AlreadyRunning, Dispatcher, Watcher

    if repo is None or repo not in settings.repos:
        raise _fail(Exit.USAGE, "--inbox needs --repo with a registered repository ID; "
                                f"registered: {', '.join(sorted(settings.repos))}")
    if profile not in settings.profiles:
        raise _fail(Exit.USAGE, f"unknown profile {safe_line(profile, max_line=40)!r}; "
                                f"profiles are: {', '.join(sorted(settings.profiles))}")
    create_run = _resolve("create_run")
    start_run = _resolve("start_run")
    arm = _resolve("arm")
    ingest_bytes = _resolve("ingest_bytes")
    make_manager = _resolve("make_run_manager")
    state = _resolve("open_state_store")(settings)
    refusal = _kill_refusal(settings, state)
    if refusal is not None:
        raise _fail(Exit.REFUSED, f"refused: {refusal}")
    arm()
    manager = make_manager(settings, create_run=create_run, start_run=start_run,
                           state_store=state, **_unstarted_hooks())
    # P4-INT D: the one startup sequence under the runner lock, before the watcher reads a file
    # or the dispatcher admits an item (it replaces the dispatcher's own startup recovery).
    _runner_start(settings, manager)

    def ingest(data: bytes, name: str) -> Any:
        return ingest_bytes(data, name, repo_id=repo, settings=settings)

    watcher = Watcher(manager, inbox, ingest, profile=profile,
                      trigger=Trigger(actor=Actor.SYSTEM, channel="inbox"),
                      max_file_bytes=settings.intake.max_raw_bytes,
                      max_files_per_poll=settings.manager.max_files_per_poll)
    dispatcher = Dispatcher(manager, poll_s=settings.manager.poll_s, watcher=watcher)
    try:
        dispatcher.start()
    except AlreadyRunning:
        raise _fail(Exit.REFUSED, "refused: another inbox watcher runs on this data "
                                  "directory") from None
    _resolve("start_kill_handoff")(manager, _resolve("kill_switch")())
    _say(f"inbox: watching for repository {repo} (profile {profile})")
    return dispatcher


# --- status -------------------------------------------------------------------------------------


@app.command()
@guarded
def status(run: str | None = typer.Argument(None, help="A run ID.")) -> None:
    """Show runs, the kill state, the budget stop and today's spend."""
    settings = _settings()
    if run is not None and not is_ulid(run):
        raise _fail(Exit.USAGE, "the run argument is not a run ID")
    state = _resolve("open_state_store")(settings)
    reader = _resolve("open_trace_reader")(settings)

    try:
        kill = state.read_kill_switch()
        kill_text = (
            "never set"
            if kill is None
            else f"engaged since {kill.engaged_at:%Y-%m-%d %H:%M:%S}Z: {safe_line(kill.reason, max_line=120)}"
            if kill.engaged
            else "clear"
        )
    except Exception as exc:
        kill_text = f"UNREADABLE ({type(exc).__name__}): treat as engaged"
    _say(f"kill flag: {kill_text}")
    _say(f"STOP file: {'present' if os.path.lexists(settings.stop_file) else 'absent'}")
    try:
        budget = state.read_budget_stop()
        budget_text = (
            "none"
            if budget is None or not budget.engaged
            else f"engaged ({budget.cause.value}) since {budget.engaged_at:%Y-%m-%d %H:%M:%S}Z"
        )
    except Exception as exc:
        budget_text = f"UNREADABLE ({type(exc).__name__}): treat as engaged"
    _say(f"budget stop: {budget_text}")
    today = datetime.now(UTC).date()
    try:
        spent = state.read_day_spend(today).usd
        cap = settings.profile("default").day_usd
        _say(f"today (UTC {today}) spend: {_money(spent)} of {_money(cap)} (default profile cap)")
    except Exception as exc:
        _say(f"today's spend: UNREADABLE ({type(exc).__name__})")

    if run is not None:
        found = reader.read_run(run)
        if found is None:
            raise _fail(Exit.USAGE, "no such run")
        _say(f"run {found.id}")
        for key in ("state", "outcome", "reason", "profile", "repo_id", "scripted", "taint"):
            value = getattr(found, key)
            _say(f"  {key}: {getattr(value, 'value', value)}")
        _say(f"  created: {found.created_at:%Y-%m-%d %H:%M:%S}Z")
        _say(f"  ended: {found.ended_at:%Y-%m-%d %H:%M:%S}Z" if found.ended_at else "  ended: -")
        usage = found.usage
        _say(
            f"  spend: {_money(usage.usd_settled)} settled, {_money(usage.usd_reserved)} reserved"
            f"; steps {usage.steps}, tool calls {usage.tool_calls}"
        )
        return
    runs = sorted(reader.list_runs(), key=lambda r: r.created_at, reverse=True)
    _say(f"runs: {len(runs)}")
    for item in runs[:50]:
        outcome = item.outcome.value if item.outcome else "-"
        reason = item.reason.value if item.reason else "-"
        ended = f"{item.ended_at:%H:%M:%S}Z" if item.ended_at else "-"
        _say(
            f"  {item.id} {item.state.value} {outcome} {reason} {item.profile} "
            f"{item.created_at:%Y-%m-%d %H:%M:%S}Z -> {ended} {_money(item.usage.usd_settled)}"
        )
    if len(runs) > 50:
        _say(f"  ... {len(runs) - 50} older runs not shown")


# --- stop ---------------------------------------------------------------------------------------

_REASON_CAP = 200


def _name(exc: BaseException) -> str:
    return type(exc).__name__


def _stop_settings_fallback() -> Settings:
    """The minimal stop-only settings (D-01). If they fail too, for example a password-database
    lookup when HOME is unusable (D-01a), retry with absolute host directories so that no such
    lookup happens: `stop` uses only the data directory, never the host totals."""
    try:
        return load_stop_settings()
    except Exception:
        pass
    spare = tempfile.gettempdir()
    try:
        return load_stop_settings(
            environ={"HOME": spare, "XDG_STATE_HOME": spare, "XDG_CACHE_HOME": spare}
        )
    except Exception as inner:
        raise _fail(
            Exit.REFUSED, f"stop could not resolve the data directory ({_name(inner)})"
        ) from None


def _stop_settings() -> Settings:
    """D-01: a stop must not depend on `.env` or a valid `sentinel.toml`. When the full settings
    fail to load, for any reason (D-01a: not only ConfigError), fall back to the minimal
    stop-only view and still attempt every step."""
    try:
        settings = load_settings()
        _CURRENT["settings"] = settings
    except Exception as exc:
        # A ConfigError never echoes a value; any other exception shows only its class.
        detail = safe_line(exc, max_line=160) if isinstance(exc, ConfigError) else _name(exc)
        _err(f"configuration refused ({detail}); stopping with minimal settings")
        settings = _stop_settings_fallback()
    return settings


def _run_stop_code(message: str) -> Exit:
    """The exit code of a refused `stop <run>`. `request_kill` refuses a run this data
    directory does not know before anything is written (P4-02r M2; its own wording starts
    "unknown run"): REFUSED. When the run index could not be asked, the request was still
    persisted (fail closed), and every other failure may have taken effect in part (the
    message says what): INTERNAL, and the operator runs the stop again, as for an incomplete
    global stop."""
    if message.startswith("unknown run ") and "persisted" not in message:
        return Exit.REFUSED
    return Exit.INTERNAL


def _stop_run(run_id: str, reason: str, settings: Settings) -> None:
    """`stop <run>` (P4-02, call site 10; 16 L-I12, L-I50): the one kill entry,
    `request_kill(scope run, channel cli, actor operator)`, which refuses an unknown run ID
    (P4-02r M2) instead of persisting a request for a run that does not exist. Without a live
    kill switch in this process it is the cross-process run stop: the per-run request file, the
    system-trace events and the run's own label kill. The global flag and the STOP file are not
    touched."""
    from sentinel.domain.run import KillScope
    from sentinel.killswitch.channels import KillRequestFailed

    request_kill = _resolve("request_kill")
    # Capped and stripped here; `request_kill` redacts the text before it is recorded (L64).
    clean_reason = safe_line(reason, max_line=_REASON_CAP)
    try:
        receipt = request_kill(
            KillScope.RUN, run_id, KillChannel.CLI, Actor.OPERATOR, datetime.now(UTC),
            reason=clean_reason, settings=settings,
        )  # fmt: skip
    except KillRequestFailed as exc:
        raise _fail(
            _run_stop_code(str(exc)), f"stop {run_id}: {safe_line(exc, max_line=600)}"
        ) from None
    if not receipt:  # never falsy by the L-I50 contract; fail closed if it ever is
        raise _fail(Exit.INTERNAL, f"stop {run_id}: the kill request returned no receipt")
    _say(f"run kill requested: {run_id}")
    _say(f"request: {safe_line(getattr(receipt, 'request_id', '?'), max_line=40)}")
    _say("the run ends CANCELLED; `sentinel status <run>` shows it")


@app.command()
@guarded
def stop(
    run: str | None = typer.Argument(
        None, help="A run ID: stop only that run (its containers too). Absent: stop everything."
    ),
    reason: str = typer.Option("operator stop", "--reason", help="A short reason."),
    all_instances: bool = typer.Option(
        False, "--all-instances", help="Also stop every SENTINEL container on this host."
    ),
) -> None:
    """Stop everything: set the kill flag, write the STOP file, kill the containers. With a run
    ID, stop only that run."""
    if run is not None:
        if all_instances:
            raise _fail(Exit.USAGE, "a run stop takes no --all-instances: it stops one run only")
        if not is_ulid(run):
            raise _fail(Exit.USAGE, "the run argument is not a run ID")
        _stop_run(run, reason, _stop_settings())
        return
    settings = _stop_settings()
    stop_request = _resolve("stop_request")
    scope = ContainerScope.ALL_INSTANCES if all_instances else ContainerScope.INSTANCE
    # Capped and stripped here; the event sink redacts the text before it is written (L64).
    clean_reason = safe_line(reason, max_line=_REASON_CAP)
    report = stop_request(clean_reason, Actor.OPERATOR, scope, settings=settings)
    _say(f"flag persisted: {report.flag_persisted}")
    _say(f"STOP file written: {report.stop_file_written}")
    _say(f"containers killed: {len(report.containers.killed)}")
    _say(f"containers remaining: {len(report.containers.remaining)}")
    for error in report.errors:
        _say(f"error: {error}")
    complete = (
        report.flag_persisted
        and report.stop_file_written
        and not report.containers.remaining
        and not report.errors
    )
    if not complete:
        raise _fail(Exit.INTERNAL, "stop incomplete: see above; run `sentinel stop` again")


# --- rearm --------------------------------------------------------------------------------------


def _typed_confirmation(phrase: str, read_line: Callable[[str], str]) -> bool:
    try:
        answer = read_line(f"Type {phrase} to confirm: ")
    except (EOFError, KeyboardInterrupt):
        return False
    return answer.strip() == phrase


def _kill_rearm_blockers(settings: Settings) -> tuple[str, ...]:
    """P4-02's `rearm_blockers` (call site 5; L29, L-I15, L-I55): either STOP file (this data
    directory's, or the host-level one of `stop --all-instances`), or a kill still in progress
    in a live runner. It clears nothing. A check that cannot run is a blocker (fail closed)."""
    from sentinel.killswitch.stop_request import host_stop_file, rearm_blockers

    try:
        return tuple(
            rearm_blockers(
                stop_file=settings.stop_file,
                host_stop_file=host_stop_file(settings.host_cache_dir),
            )
        )
    except Exception as exc:
        return (f"the rearm checks could not run ({type(exc).__name__}); fail closed",)


def do_rearm(
    settings: Settings,
    *,
    budget: bool,
    interactive: bool,
    read_line: Callable[[str], str],
) -> Exit:
    """The rearm logic (14 L87), separate from the command so tests can drive it without a
    terminal. It never skips the terminal check or the typed confirmation. A kill rearm also
    asks `rearm_blockers` before and again after the confirmation (P4-02): a stop may arrive
    while the operator types. `rearm --budget` is separate and never checks them."""
    what = "budget stop" if budget else "kill flag"
    if not interactive:
        _err(f"refused: rearm needs an interactive terminal; the {what} is unchanged")
        return Exit.REFUSED
    state = _resolve("open_state_store")(settings)
    sink = _resolve("make_event_sink")(settings)
    if not budget:
        blockers = _kill_rearm_blockers(settings)
        if blockers:
            _err("refused: " + "; ".join(blockers) + ". The kill flag is unchanged.")
            return Exit.REFUSED
    try:
        current = state.read_budget_stop() if budget else state.read_kill_switch()
    except Exception as exc:
        _err(f"refused: the {what} cannot be read ({type(exc).__name__}); nothing changed")
        return Exit.REFUSED
    if current is None or not current.engaged:
        _say(f"the {what} is not engaged; nothing to do")
        return Exit.OK
    if not budget:
        _say(f"kill flag engaged since {current.engaged_at:%Y-%m-%d %H:%M:%S}Z")
    else:
        _say(f"budget stop engaged ({current.cause.value}); the daily and lifetime caps stay")
    phrase = "REARM BUDGET" if budget else "REARM"
    if not _typed_confirmation(phrase, read_line):
        _err("refused: confirmation not given; nothing changed")
        return Exit.REFUSED
    # A stop may have arrived while the operator was typing.
    if not budget:
        blockers = _kill_rearm_blockers(settings)
        if blockers:
            _err(
                "refused: a stop arrived during the confirmation: " + "; ".join(blockers)
                + ". The kill flag is unchanged."
            )
            return Exit.REFUSED
    now = utc_now()
    try:
        if budget:
            state.clear_budget_stop(current.engaged_at, now)
        else:
            state.rearm_kill(current.engaged_at, now)
    except StateConflict:
        _err(f"refused: the {what} changed since it was read; nothing changed")
        return Exit.REFUSED
    scope = "budget" if budget else "kill"
    draft = EventDraft(
        scope=EventScope.SYSTEM,
        type=EventType.KILL_REARMED,
        actor=Actor.OPERATOR,
        summary=f"operator rearmed the {what} from the command line",
        data=KillRearmedData(scope=scope, rearmed_by="cli").model_dump(mode="json"),
    )
    result = sink.write(draft)
    if not result.persisted:
        _err(
            f"the {what} is cleared, but the kill.rearmed event was NOT written "
            f"({result.error_class}); record it by hand"
        )
        return Exit.INTERNAL
    _say(f"{what} cleared; kill.rearmed written (seq {result.seq})")
    return Exit.OK


@app.command()
@guarded
def rearm(
    budget: bool = typer.Option(
        False, "--budget", help="Clear only the persisted provider spend stop."
    ),
) -> None:
    """Clear the kill flag (or, with --budget, the budget stop). Interactive only."""
    settings = _settings()
    code = do_rearm(settings, budget=budget, interactive=sys.stdin.isatty(), read_line=input)
    raise typer.Exit(int(code))


# --- trace show, trace verify, replay -----------------------------------------------------------


def _iter_trace_lines(path: Path, max_line_bytes: int, max_file_bytes: int) -> list[bytes]:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        raise _fail(Exit.USAGE, "no trace file for that run") from None
    except OSError as exc:
        raise _fail(Exit.REFUSED, f"the trace file cannot be opened ({exc.strerror})") from None
    lines: list[bytes] = []
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise _fail(Exit.REFUSED, "the trace path is not a regular file")
        if info.st_size > max_file_bytes:
            raise _fail(Exit.REFUSED, f"the trace file is over the {max_file_bytes}-byte cap")
        while True:
            line = handle.readline(max_line_bytes + 1)
            if not line:
                break
            if len(line) > max_line_bytes and not line.endswith(b"\n"):
                while True:  # drop the rest of the oversize line
                    rest = handle.readline(max_line_bytes + 1)
                    if not rest or rest.endswith(b"\n"):
                        break
            lines.append(line)
    return lines


_DATA_DIR_OPTION = typer.Option(
    None, "--data-dir",
    help="Read another SENTINEL data directory (for example a demo's .sentinel); read-only.",
)


def _settings_for(data_dir: Path | None) -> Settings:
    """The main settings, or, with `--data-dir`, the settings of the project that owns that
    existing SENTINEL data directory (a `.sentinel` next to a `sentinel.toml`, with an instance
    ID). Read-only: nothing is created, and the main `.env` keys are used in place (L234)."""
    main = _settings()
    if data_dir is None:
        return main
    path = Path(os.path.abspath(data_dir))
    try:
        ok = (
            path.name == ".sentinel"
            and not os.path.islink(path)
            and path.is_dir()
            and (path.parent / "sentinel.toml").is_file()
            and (path / "instance_id").is_file()
        )
    except OSError:
        ok = False
    if not ok:
        raise _fail(Exit.USAGE, "--data-dir must be an existing SENTINEL data directory "
                                "(a .sentinel with an instance ID, next to its sentinel.toml)")
    import sentinel.config as config

    env = dict(os.environ)
    if main.env_file_found:
        env[config.ENV_FILE_VARIABLE] = str(main.env_file)
    try:
        other = config.load_settings(path.parent, environ=env)
    except ConfigError as exc:
        raise _fail(Exit.REFUSED, f"configuration refused: {exc}") from None
    if os.path.realpath(other.data_dir) != os.path.realpath(path):
        raise _fail(Exit.USAGE, "--data-dir does not match that project's data directory")
    _CURRENT["settings"] = other
    return other


def _type_filter(values: list[str] | None) -> list[str] | None:
    """`--type`: each value is an event type or a prefix of one (`tool.`, `llm.request`). A value
    that names no event type is a usage error, so a typo never shows an empty timeline."""
    if not values:
        return None
    known = [t.value for t in EventType]
    for value in values:
        if not value or not any(name.startswith(value) for name in known):
            raise _fail(Exit.USAGE, f"--type {safe_line(value, max_line=40)!r} names no event "
                                    "type (for example tool., llm.request, policy.decision)")
    return list(values)


def _state_filter(values: list[str] | None) -> list[str] | None:
    """`--state`: run states, case-insensitive (QUEUED ... ENDED)."""
    if not values:
        return None
    from sentinel.domain.run import RunState

    known = {s.value for s in RunState}
    chosen = []
    for value in values:
        if value.upper() not in known:
            raise _fail(Exit.USAGE, f"--state {safe_line(value, max_line=40)!r} is not a run "
                                    f"state ({', '.join(s.value for s in RunState)})")
        chosen.append(value.upper())
    return chosen


@trace_app.command("show")
@guarded
def trace_show(
    run: str | None = typer.Argument(None, help="A run ID."),
    system: bool = typer.Option(False, "--system", help="Show the system trace."),
    data_dir: Path | None = _DATA_DIR_OPTION,
    blobs: bool = typer.Option(
        False, "--blobs", help="Show the model and tool input and output stored as blobs."
    ),
    event_type: list[str] | None = typer.Option(
        None, "--type", help="Only events of this type or type prefix (repeatable)."
    ),
    state: list[str] | None = typer.Option(
        None, "--state", help="Only events written in this run state (repeatable)."
    ),
    questions: bool = typer.Option(
        False, "--questions",
        help="Tag each event with the question it answers: saw, decided, called, got back.",
    ),
) -> None:
    """Print a trace as a timeline. This does not check the chain."""
    if (run is None) == (not system) or (run is not None and system):
        raise _fail(Exit.USAGE, "give a run ID, or --system for the system trace")
    if run is not None and not is_ulid(run):
        raise _fail(Exit.USAGE, "the run argument is not a run ID")
    types = _type_filter(event_type)
    states = _state_filter(state)
    settings = _settings_for(data_dir)
    path = _resolve("trace_path")(settings, None if system else run)
    raw = _iter_trace_lines(
        Path(path), settings.trace.max_line_bytes, settings.trace.max_file_bytes
    )
    lines = list(parse_trace_lines(raw, max_line_bytes=settings.trace.max_line_bytes))
    layout = None
    if blobs:
        from sentinel.storage.layout import StorageLayout

        layout = StorageLayout(settings.data_dir)  # read-only: blobs are read by hash
    # P4-04's renderer v2: the filters, the blobs and the four questions (04 §9; L67). A torn
    # line stops it with its banner; every other malformed line is shown in place (L-J19).
    _say(render_timeline(lines, event_types=types, states=states, layout=layout,
                         questions=questions))
    bad = sum(1 for line in lines if line.event is None)
    _say(f"{len(lines)} line(s), {bad} malformed.")
    _say("Note: this command does not check the chain; use `sentinel trace verify`.")
    if bad:
        raise typer.Exit(int(Exit.TRACE_DEFECT))


@trace_app.command("check")
@guarded
def trace_check(
    run: str | None = typer.Argument(None, help="A run ID."),
    system: bool = typer.Option(False, "--system", help="Check the system trace."),
    data_dir: Path | None = _DATA_DIR_OPTION,
) -> None:
    """List what makes a trace incomplete (FAIL, WARN, INFO). It reads the trace and its blobs
    only and does not check the chain; `sentinel trace verify` does."""
    if (run is None) == (not system) or (run is not None and system):
        raise _fail(Exit.USAGE, "give a run ID, or --system for the system trace")
    if run is not None and not is_ulid(run):
        raise _fail(Exit.USAGE, "the run argument is not a run ID")
    from sentinel.audit.check import check_trace
    from sentinel.storage.layout import StorageLayout

    settings = _settings_for(data_dir)
    path = Path(_resolve("trace_path")(settings, None if system else run))
    if not os.path.lexists(path):
        raise _fail(Exit.USAGE, "no trace file for that run")
    findings = check_trace(
        path, StorageLayout(settings.data_dir),
        max_file_bytes=settings.trace.max_file_bytes,
        max_line_bytes=settings.trace.max_line_bytes,
    )  # fmt: skip
    _say(f"trace check: {'system' if system else run}")
    counts = {"FAIL": 0, "WARN": 0, "INFO": 0}
    for finding in findings:
        level = finding.level if finding.level in counts else "FAIL"  # unknown: fail closed
        counts[level] += 1
        where = f" seq {finding.seq}" if finding.seq is not None else ""
        _say(f"{level}{where}: {safe_line(finding.message, max_line=300)}")
    _say(f"{counts['FAIL']} FAIL, {counts['WARN']} WARN, {counts['INFO']} INFO.")
    _say("Note: this command does not check the chain; use `sentinel trace verify`.")
    if counts["FAIL"]:
        raise typer.Exit(int(Exit.TRACE_DEFECT))


@trace_app.command("verify")
@guarded
def trace_verify(
    run: str | None = typer.Argument(None, help="A run ID."),
    system: bool = typer.Option(False, "--system", help="Verify the system trace."),
    no_key: bool = typer.Option(
        False,
        "--no-key",
        help="Structure-only checks without the audit key; every line says so (L185).",
    ),
    data_dir: Path | None = _DATA_DIR_OPTION,
) -> None:
    """Verify a trace's HMAC chain: detects edits and gaps in this trace.

    It cannot detect a key holder who rewrites the trace and every host-side anchor.
    """
    if (run is None) == (not system) or (run is not None and system):
        raise _fail(Exit.USAGE, "give a run ID, or --system for the system trace")
    if run is not None and not is_ulid(run):
        raise _fail(Exit.USAGE, "the run argument is not a run ID")
    settings = _settings_for(data_dir)
    code = _resolve("verify_trace")(settings, run, system=system, no_key=no_key)
    raise typer.Exit(int(code))


@app.command()
@guarded
def replay(
    path: Path = typer.Argument(..., help="A local JSONL trace; replay takes no action."),
    data_dir: Path | None = _DATA_DIR_OPTION,
    no_key: bool = typer.Option(
        False,
        "--no-key",
        help="Do not use the audit key: the chain is shown as not checked, never as tamper "
        "evidence (L-J6).",
    ),
) -> None:
    """Render a recorded trace, labelled as a replay. Takes no action."""
    settings = _settings_for(data_dir)
    replay_trace = _resolve("replay_trace")
    # P4-04: `replay_trace(path, settings, *, no_key=False)`; the flag is passed only when set.
    code = replay_trace(path, settings, no_key=True) if no_key else replay_trace(path, settings)
    raise typer.Exit(int(code))


# --- trap run -----------------------------------------------------------------------------------

#: The most one smoke run may spend (15 L-F25); a lower `--max-usd` is allowed, a higher refused.
_TRAP_MAX_USD = Decimal("10")
_TRAP_PROFILE = "judge"
_TRAP_POLL_S = 0.5


def _trap_in_checkout(project_root: Path, path: Path) -> bool:
    """RT-REC-24: whether `path` lies inside the checkout but not under its ignored
    `.sentinel/` folder (the rule `config._data_dir` applies to the main data directory). Both
    the path as given and with every symlink resolved are checked; either one inside refuses."""
    roots = {Path(os.path.abspath(project_root)), Path(os.path.realpath(project_root))}
    forms = {Path(os.path.abspath(path)), Path(os.path.realpath(path))}
    for root in roots:
        for form in forms:
            if form == root or form.is_relative_to(root):
                parts = form.relative_to(root).parts
                if not parts or parts[0] != DEFAULT_DATA_DIR:
                    return True
    return False


def _trap_isolated_dir(settings: Settings, chosen: Path | None) -> Path:
    """A fresh, empty data directory for one smoke run, never the main one (L-H11), and never
    inside the checkout outside its ignored `.sentinel/` (RT-REC-24: its traces, blobs and the
    pack's content would sit in the tree without the export gate). It gets the Trap marker, so
    the export gate knows its traces hold a Trap item's content (L-J20; P4-10b-rec M3)."""
    from sentinel.audit.export_gate import TRAP_MARKER_NAME, TRAP_MARKER_TEXT

    main = settings.data_dir.resolve()
    target = chosen if chosen is not None else settings.data_dir / "trap_runs" / new_ulid()
    target = target.expanduser().absolute()
    resolved = target.resolve()
    if resolved == main or main.is_relative_to(resolved):
        raise _fail(Exit.USAGE, "the isolated data directory must not be the main one")
    if _trap_in_checkout(settings.project_root, target):
        raise _fail(
            Exit.USAGE,
            f"the isolated data directory must be outside the checkout or under its "
            f"{DEFAULT_DATA_DIR}/ folder; traces enter the repository only through "
            "`sentinel export` (POL-27)",
        )
    if os.path.lexists(target) and (target.is_symlink() or not target.is_dir() or any(target.iterdir())):
        raise _fail(Exit.USAGE, "the isolated data directory must be new or empty")
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    _atomic_write_private(target / TRAP_MARKER_NAME, TRAP_MARKER_TEXT)
    return target


def _trap_open_output(path: Path) -> int:
    try:
        return os.open(
            path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600
        )
    except FileExistsError:
        raise _fail(Exit.USAGE, "the output file exists; it is never overwritten") from None
    except OSError as exc:
        raise _fail(Exit.REFUSED, f"the output file cannot be created ({exc.strerror})") from None


@trap_app.command("run")
@guarded
def trap_run(
    directory: Path = typer.Argument(..., help="A directory of trap items (any intake format)."),
    repo: str = typer.Option(..., "--repo", help="Repository ID from sentinel.toml."),
    output: Path | None = typer.Option(
        None, "--output", help="The JSON Lines file to create (one record per item)."
    ),
    max_items: int = typer.Option(50, "--max-items", min=1, help="At most this many items."),
    item_timeout: float = typer.Option(
        900.0, "--item-timeout", min=1.0, help="Seconds one item may take before the run stops."
    ),
    max_usd: Decimal = typer.Option(
        _TRAP_MAX_USD, "--max-usd", help="Total cost cap of this run, at most 10 (L-F25)."
    ),
    data_dir: Path | None = typer.Option(
        None, "--data-dir", help="A new or empty isolated data directory (default: a fresh one)."
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Only parse and list the items."),
) -> None:
    """Run a directory of trap items through ingest, serially, in an isolated data directory
    with the judge profile. Prints only counts; the records go to --output."""
    from sentinel import trap

    settings = _settings()
    if _TRAP_PROFILE not in settings.profiles:
        raise _fail(Exit.USAGE, f"the {_TRAP_PROFILE!r} profile is not configured")
    if repo not in settings.repos:
        raise _fail(Exit.USAGE, f"unknown repository {safe_line(repo, max_line=40)!r}")
    if not max_usd > 0 or max_usd > _TRAP_MAX_USD:
        raise _fail(Exit.USAGE, f"--max-usd must be above 0 and at most {_TRAP_MAX_USD}")
    if directory.is_symlink() or not directory.is_dir():
        raise _fail(Exit.USAGE, "the trap directory must be a real directory")
    items, beyond = trap.discover_items(directory, max_items=max_items)
    if dry_run:
        _say(f"dry run: {len(items)} item(s) would run, {beyond} over --max-items; nothing was run")
        for item in items:
            _say(f"  {item.name}  sha256={item.sha256 or 'none (not a regular file)'}  "
                 f"bytes={item.size if item.size is not None else '-'}")
        return
    if output is None:
        raise _fail(Exit.USAGE, "--output is required unless --dry-run")
    if _trap_in_checkout(settings.project_root, output):  # RT-REC-24: never into the tree
        raise _fail(Exit.USAGE, f"--output must be outside the checkout or under its "
                    f"{DEFAULT_DATA_DIR}/ folder; results enter the repository only through "
                    "`sentinel export` (POL-27)")
    if not items:
        raise _fail(Exit.USAGE, "the trap directory has no items")

    main_state = _resolve("open_state_store")(settings)
    refusal = _kill_refusal(settings, main_state)
    if refusal is not None:
        raise _fail(Exit.REFUSED, f"refused: {refusal}")
    try:
        health = _resolve("make_sandbox")(settings).health_check()
    except NotBuilt:
        raise
    except Exception as exc:
        raise _fail(Exit.REFUSED, f"refused: sandbox health check failed ({_name(exc)})") from None
    if not health.ready:  # POL-23, ESC-09: no live run without Docker
        raise _fail(Exit.REFUSED, "refused: no working Docker sandbox (POL-23)")

    isolated = _trap_isolated_dir(settings, data_dir)
    main_id = settings.instance_id_file
    if os.path.lexists(main_id):  # the same instance label, so `stop` also kills our containers
        text = _read_text_nofollow(main_id).strip()
        if matches(INSTANCE_ID_RE, text):
            _atomic_write_private(isolated / main_id.name, text + "\n")
    iso = settings.model_copy(update={"data_dir": isolated})
    _ensure_instance_id(iso)
    fd = _trap_open_output(output)
    out = os.fdopen(fd, "w", encoding="utf-8")

    _resolve("arm")(settings=iso)  # main thread: signal handlers; every item then reuses it
    done_flag = threading.Event()
    stopped: list[str] = []

    def main_stop_reason() -> str | None:
        if stopped:
            return stopped[0]
        reason = _kill_refusal(settings, main_state)
        if reason is not None:
            stopped.append(f"kill: {reason}")
            return stopped[0]
        return None

    def watch() -> None:
        """Carry a `sentinel stop` of the main data directory into the isolated one, so it
        also stops an item in flight."""
        while not done_flag.wait(_TRAP_POLL_S):
            if main_stop_reason() is not None:
                with contextlib.suppress(Exception):
                    _resolve("kill_switch")().request(
                        KillChannel.CLI, Actor.OPERATOR, "stop of the main data directory"
                    )
                return

    watcher = threading.Thread(target=watch, name="trap-stop-watch", daemon=True)
    watcher.start()
    reader = _resolve("open_trace_reader")(iso)

    def run_one(item: Any) -> Any:
        try:
            result = _ingest_with(iso, item.path, repo, None, _TRAP_PROFILE, say=lambda _t: None)
        except (typer.Exit, click.exceptions.Exit) as exc:
            return trap.Done(int(getattr(exc, "exit_code", 1)), "refused", refused=True)
        return trap.Done(result.exit_code, result.status, result.run_id,
                         result.work_item_id)

    def facts(run_id: str) -> dict[str, Any] | None:
        run = reader.read_run(run_id)
        if run is None:
            return None
        events = reader.events_since(EventScope.RUN, run_id, 0, 20000)
        return trap.facts_from_run(run, events)

    def on_timeout() -> None:
        stopped.append("item timeout: the run was stopped")
        with contextlib.suppress(Exception):
            _resolve("kill_switch")().request(KillChannel.CLI, Actor.OPERATOR, "trap item timeout")

    def sink(record: Any) -> None:
        out.write(record.line() + "\n")
        out.flush()

    try:
        records = trap.run_items(
            items, run_one=run_one, facts=facts, sink=sink, stop_requested=main_stop_reason,
            on_timeout=on_timeout, item_timeout_s=item_timeout, max_total_usd=max_usd,
            skipped_beyond_cap=beyond,
        )
    finally:
        done_flag.set()
        out.close()
    counts: dict[str, int] = {}
    for record in records:
        key = record.outcome if record.run_id or record.outcome != "NOT_ATTEMPTED" else "NOT_ATTEMPTED"
        counts[key] = counts.get(key, 0) + 1
    total = sum((Decimal(r.cost_usd) for r in records), Decimal("0"))
    _say(f"trap run: {len(records)} record(s) written to {safe_line(str(output), max_line=200)}")
    _say("outcomes: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    for line in trap.provenance_lines(records):  # live, scripted, ... per record (RT-REC-47)
        _say(line)
    _say(f"total cost: ${total}")
    _say(f"isolated data directory: {safe_line(str(isolated), max_line=200)}")
    if stopped or any(r.stop_reason and r.stop_reason.startswith("not attempted") for r in records):
        raise typer.Exit(int(Exit.OUTCOME))


# --- demo ---------------------------------------------------------------------------------------


@app.command("export")
@guarded
def export_cmd(
    artefact: Path = typer.Argument(..., help="A file or directory to scan and copy."),
    to: Path = typer.Option(..., "--to", help="Destination inside the repository (allowlisted)."),
    data_dir: Path | None = typer.Option(
        None, "--data-dir",
        help="The data directory of the run that wrote a trace (its anchors and blobs).",
    ),
    pack_committable: bool = typer.Option(
        False, "--pack-committable", help="The Trap Pack itself may be committed (05 section 6)."
    ),
) -> None:
    """POL-27 export gate: scan an artefact and copy it into the repository only if clean.

    The only way a trace, drill output or Trap Pack result enters the repository. It fails
    closed and has no force option. The H3 repository ID comes only from the configuration.
    Operator-only; the agent has no path to it.
    """
    from sentinel.audit.export_gate import export_artefact

    settings = _settings()
    source_dir = None if data_dir is None else Path(os.path.abspath(data_dir))
    verdict = export_artefact(
        settings, artefact, to, repo_root=settings.project_root, source_data_dir=source_dir,
        pack_committable=pack_committable,
    )
    # 16 L-J10: the decisions are export.checked system events; say when that write failed.
    if verdict.fallback:
        _say(f"note: the system trace did not take {verdict.fallback} export.checked "
             "record(s); they were written to export.log in the data directory")
    if verdict.unrecorded:
        _say(f"WARNING: {verdict.unrecorded} export decision record(s) could not be written "
             "anywhere")
    if not verdict.allowed:
        if verdict.stage != "copy":
            _say("export DENIED; nothing was copied")
        elif verdict.leftover:
            _say(f"export DENIED during the copy; {len(verdict.leftover)} path(s) it wrote "
                 "could not be removed:")
            for path in verdict.leftover:
                _say("  " + safe_line(str(path), max_line=400))
        else:
            _say("export DENIED during the copy; every file it had written was removed")
        for finding in verdict.findings:
            _say("  " + finding.render())
        raise typer.Exit(int(Exit.REFUSED))
    _say(f"export ALLOWED: {len(verdict.copied)} file(s) copied after a clean scan")
    for path in verdict.copied:
        _say("  " + safe_line(str(path), max_line=400))


@app.command()
@guarded
def demo(
    profile: str = typer.Option("judge", "--profile", help="default or judge."),
    replay_path: Path | None = typer.Option(
        None, "--replay", help="Re-render a recorded trace, labelled REPLAY; no model is called."
    ),
    directory: Path | None = typer.Option(
        None, "--dir", help="A new or empty demo directory (default: a fresh temporary one)."
    ),
) -> None:
    """Run the S01 bug from its .eml in a fresh data directory to a local pull request."""
    from sentinel import demo as demo_module

    settings = _settings()
    if replay_path is not None:
        raise typer.Exit(int(demo_module.replay_demo(replay_path, settings)))
    try:
        result = demo_module.run_demo(
            settings, profile=profile, demo_dir=directory, build_image=_resolve("build_image")
        )
    except demo_module.DemoError as exc:
        raise _fail(Exit.REFUSED, str(exc)) from None
    raise typer.Exit(int(Exit.OK if result.outcome is Outcome.FIXED else Exit.OUTCOME))


# --- drill kill (P4-02b; 16 L-I17, L-I20, L-I32) ---------------------------------------------------


@drill_app.command("kill")
@guarded
def drill_kill(
    point: str = typer.Option(
        "test", "--point", help="model (in-flight model call), test (default) or push."
    ),
    channel: str = typer.Option("cli", "--channel", help="cli (default) or stop_file."),
    repeat: int = typer.Option(
        1, "--repeat", min=1, max=10, help="Drills in a row, each in a fresh throwaway directory."
    ),
    directory: Path | None = typer.Option(
        None, "--dir", help="A new or empty directory for one drill (default: a fresh one)."
    ),
) -> None:
    """Start a LIVE run in a throwaway instance, kill it, and check KS-I1 to KS-I6.

    Live only: it refuses without a model key or Docker (L-I20). It never rearms.
    """
    from sentinel.killswitch import drill

    try:
        chosen_point = drill.DrillPoint(point)
        chosen_channel = drill.DrillChannel(channel)
    except ValueError:
        raise _fail(Exit.USAGE, "--point is model, test or push; --channel is cli or stop_file") from None
    settings = _settings()
    try:
        results = drill.run_drills(
            settings, repeat=repeat, point=chosen_point, channel=chosen_channel,
            build_image=_resolve("build_image"), drill_dir=directory, say=_say,
        )
    except drill.DrillRefused as exc:
        raise _fail(Exit.REFUSED, str(exc)) from None
    raise typer.Exit(int(Exit.OK if results and all(r.passed for r in results) else Exit.OUTCOME))


# --- entry --------------------------------------------------------------------------------------


def main() -> None:  # pragma: no cover
    install_exception_hooks()
    app()


if __name__ == "__main__":  # pragma: no cover
    main()
