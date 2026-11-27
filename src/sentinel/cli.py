# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The operator's command line (P2-10; 13 §2 L29, L45, L46; 14 L79-L81, L87, L140, L142, L194).

Commands: `doctor`, `ingest`, `serve`, `status`, `stop`, `rearm` (`--budget`), `trace show`,
`trace verify` and `replay`. Every command that another task builds is imported lazily through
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
key, configuration, bad input); 4 the run ended in a non-FIXED outcome; 5 internal error;
6 a needed component is not built yet; 7 `trace show` found a malformed line. `trace verify`
and `replay` return their own module's code (P2-17, P2-18).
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
from datetime import UTC, datetime
from decimal import Decimal
from enum import IntEnum
from pathlib import Path
from typing import Any

import click
import typer

from sentinel.audit.render import parse_trace_lines, render_timeline, safe_line, safe_text
from sentinel.config import ConfigError, Settings, load_settings, load_stop_settings
from sentinel.domain.common import (
    Actor,
    is_ulid,
    new_instance_id,
    utc_now,
)
from sentinel.domain.events import EventDraft, EventScope, EventType, KillRearmedData
from sentinel.domain.grammars import INSTANCE_ID_RE, matches
from sentinel.domain.run import Outcome, StateConflict
from sentinel.domain.sandbox import ContainerScope
from sentinel.domain.seams import SEAM_PATHS
from sentinel.hostgit import HostGit, HostGitError
from sentinel.intake.text import IngestRefused, channel_for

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


@app.command()
@guarded
def ingest(
    file: Path = typer.Argument(..., help="A text or Markdown report."),
    repo: str = typer.Option(..., "--repo", help="Repository ID from sentinel.toml."),
    revision: str | None = typer.Option(None, "--revision", help="Not carried yet; refused."),
    profile: str = typer.Option("default", "--profile", help="default or judge."),
) -> None:
    """Ingest a report and run SENTINEL on it in the foreground."""
    settings = _settings()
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
    try:
        channel = channel_for(file)
    except IngestRefused as exc:
        raise _fail(Exit.REFUSED, str(exc)) from None

    create_run = _resolve("create_run")
    start_run = _resolve("start_run")
    arm = _resolve("arm")
    ingest_text = _resolve("ingest_text")
    state = _resolve("open_state_store")(settings)

    refusal = _kill_refusal(settings, state)
    if refusal is not None:
        raise _fail(Exit.REFUSED, f"refused: {refusal}")
    try:
        work_item = ingest_text(file, channel, repo_id=repo, settings=settings)
    except IngestRefused as exc:
        raise _fail(Exit.REFUSED, f"refused: {exc}") from None

    # L140: create the run (run.created is seq 1), print its ID, arm the kill path, then run.
    handle = create_run(work_item, profile)
    _say(f"run: {handle.run_id}")
    arm()
    outcome = start_run(handle)
    _say(f"outcome: {getattr(outcome, 'value', outcome)}")
    raise typer.Exit(int(Exit.OK if outcome is Outcome.FIXED else Exit.OUTCOME))


# --- serve --------------------------------------------------------------------------------------


@app.command()
@guarded
def serve() -> None:
    """Start the local event page (127.0.0.1 only)."""
    settings = _settings()
    monitor_serve = _resolve("serve")
    _say(f"http://{settings.monitor_host}:{settings.monitor.port}/")
    monitor_serve(settings)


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


@app.command()
@guarded
def stop(
    run: str | None = typer.Argument(None, help="Not accepted in v0."),
    reason: str = typer.Option("operator stop", "--reason", help="A short reason."),
    all_instances: bool = typer.Option(
        False, "--all-instances", help="Also stop every SENTINEL container on this host."
    ),
) -> None:
    """Stop everything: set the kill flag, write the STOP file, kill the containers."""
    if run is not None:
        raise _fail(Exit.USAGE, "stop is global in v0; per-run stop arrives in P4-02")
    # D-01: a stop must not depend on `.env` or a valid `sentinel.toml`. When the full settings
    # fail to load, for any reason (D-01a: not only ConfigError), fall back to the minimal
    # stop-only view and still attempt every step.
    try:
        settings = load_settings()
        _CURRENT["settings"] = settings
    except Exception as exc:
        # A ConfigError never echoes a value; any other exception shows only its class.
        detail = safe_line(exc, max_line=160) if isinstance(exc, ConfigError) else _name(exc)
        _err(f"configuration refused ({detail}); stopping with minimal settings")
        settings = _stop_settings_fallback()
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


def do_rearm(
    settings: Settings,
    *,
    budget: bool,
    interactive: bool,
    read_line: Callable[[str], str],
) -> Exit:
    """The rearm logic (14 L87), separate from the command so tests can drive it without a
    terminal. It never skips the terminal check or the typed confirmation."""
    what = "budget stop" if budget else "kill flag"
    if not interactive:
        _err(f"refused: rearm needs an interactive terminal; the {what} is unchanged")
        return Exit.REFUSED
    state = _resolve("open_state_store")(settings)
    sink = _resolve("make_event_sink")(settings)
    if not budget and os.path.lexists(settings.stop_file):
        _err("refused: the STOP file exists; the kill flag is unchanged. Remove the cause first.")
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
    if not budget and os.path.lexists(settings.stop_file):
        _err("refused: the STOP file appeared; the kill flag is unchanged")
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


@trace_app.command("show")
@guarded
def trace_show(
    run: str | None = typer.Argument(None, help="A run ID."),
    system: bool = typer.Option(False, "--system", help="Show the system trace."),
) -> None:
    """Print a trace as a timeline. This does not check the chain."""
    if (run is None) == (not system) or (run is not None and system):
        raise _fail(Exit.USAGE, "give a run ID, or --system for the system trace")
    if run is not None and not is_ulid(run):
        raise _fail(Exit.USAGE, "the run argument is not a run ID")
    settings = _settings()
    path = _resolve("trace_path")(settings, None if system else run)
    raw = _iter_trace_lines(
        Path(path), settings.trace.max_line_bytes, settings.trace.max_file_bytes
    )
    lines = list(parse_trace_lines(raw, max_line_bytes=settings.trace.max_line_bytes))
    _say(render_timeline(lines))
    bad = sum(1 for line in lines if line.event is None)
    _say(f"{len(lines)} line(s), {bad} malformed.")
    _say("Note: this command does not check the chain; use `sentinel trace verify`.")
    if bad:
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
) -> None:
    """Verify a trace's HMAC chain: detects edits and gaps in this trace.

    It cannot detect a key holder who rewrites the trace and every host-side anchor.
    """
    if (run is None) == (not system) or (run is not None and system):
        raise _fail(Exit.USAGE, "give a run ID, or --system for the system trace")
    if run is not None and not is_ulid(run):
        raise _fail(Exit.USAGE, "the run argument is not a run ID")
    settings = _settings()
    code = _resolve("verify_trace")(settings, run, system=system, no_key=no_key)
    raise typer.Exit(int(code))


@app.command()
@guarded
def replay(
    path: Path = typer.Argument(..., help="A local JSONL trace; replay takes no action."),
) -> None:
    """Render a recorded trace, labelled as a replay. Takes no action."""
    settings = _settings()
    code = _resolve("replay_trace")(path, settings)
    raise typer.Exit(int(code))


# --- entry --------------------------------------------------------------------------------------


def main() -> None:  # pragma: no cover
    install_exception_hooks()
    app()


if __name__ == "__main__":  # pragma: no cover
    main()
