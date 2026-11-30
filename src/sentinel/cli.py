# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The operator's command line (P2-10; 13 §2 L29, L45, L46; 14 L79-L81, L87, L140, L142, L194).

Commands: `doctor`, `ingest`, `serve` (`--inbox`; `--github`, P5-02a), `status`, `stop`
(`stop <run>` for one run, P4-02), `rearm` (`--budget`), `trace show` (`--blobs`, `--type`,
`--state`, `--questions`), `trace verify` (`--no-key`), `trace check` (P4-04), `replay`
(`--no-key`), `trap run` (P3-13) and `drill kill` (P4-02b, live only). Every command that
another task builds is imported lazily through `_resolve`; a missing seam makes the command
exit with `Exit.NOT_BUILT` and a "not built yet" message, never a silent no-op (14 L80).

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
import inspect
import json
import math
import os
import re
import secrets
import stat
import sys
import tempfile
import threading
import time
import traceback
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import IntEnum
from pathlib import Path
from typing import Any, Final

import click
import typer

from sentinel.audit.render import parse_trace_lines, render_timeline, safe_line, safe_text
from sentinel.config import (
    AI_KEY_NAME,
    DEFAULT_DATA_DIR,
    DEFAULT_LLM_BASE_URL,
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
from sentinel.domain.grammars import INSTANCE_ID_RE, REPO_ID_RE, matches
from sentinel.domain.registry import default_source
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
    # P5-02a: (settings, *, events) -> GithubIssueIntake, the issue intake `serve --github` polls.
    "make_github_issue_intake": "sentinel.wiring:make_github_issue_intake",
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
    "make_github_issue_intake": "the GitHub issue intake (P3-04b)",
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


#: The cap of one printed line. The CLI's own texts, which end in their advice, must never be cut
#: in the middle of it (P5-06e, README bug 12); text from outside is capped by `safe_line` first.
_LINE_CAP: Final = 700

_ABS_PATH_RE: Final = re.compile(r"(?<![\w.~/-])/(?:[^/\s:;,'\")(]+/)+")


def _short_paths(text: object) -> str:
    """A message with each absolute path cut to its last component, so a long temporary or home
    directory does not push the message's own words out of the line (P5-06e)."""
    return _ABS_PATH_RE.sub(".../", str(text))


def _say(text: object = "") -> None:
    typer.echo(safe_text(text, max_line=_LINE_CAP))


def _err(text: object) -> None:
    typer.echo(safe_text(text, max_line=_LINE_CAP), err=True)


def _fail(code: Exit, text: str) -> typer.Exit:
    _err(text)
    return typer.Exit(int(code))


_CURRENT: dict[str, Settings | None] = {"settings": None}


def _settings() -> Settings:
    try:
        settings = load_settings()
    except ConfigError as exc:
        raise _fail(Exit.REFUSED, f"configuration refused: {_short_paths(exc)}") from None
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
#: `_MIN_KEY_BYTES` random bytes as URL-safe text: the length of the token `doctor` creates
#: (`secrets.token_urlsafe(32)`, 43 characters). L258's guessing bound is the token's entropy.
_MIN_TOKEN_CHARS = math.ceil(_MIN_KEY_BYTES * 8 / 6)
#: The event page refuses a shorter dashboard token (`monitor.app.create_app`).
_PAGE_MIN_TOKEN_CHARS = 16


def _memfd_problem() -> str | None:
    """None when this Python can create the in-memory descriptor that the GitHub push hands
    its token over (`HostGit.push_with_askpass`, REG T-10). Some CPython 3.12 builds lack
    `os.memfd_create` (docs/PERSON2_STATUS.md F2), and a kernel or sandbox can refuse it; the
    push then fails as refused. The probe creates one empty descriptor and closes it."""
    create = getattr(os, "memfd_create", None)
    if create is None:
        return "missing from this Python build"
    try:
        fd = create("sentinel-doctor-probe")
    except OSError as exc:
        return f"refused by the system ({type(exc).__name__})"
    os.close(fd)
    return None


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
    # L285: the key's name in `.env` is `AI_API_KEY`; `ANTHROPIC_API_KEY` is still read.
    if settings.anthropic_api_key is None:
        _say("AI_API_KEY: key missing (the older name ANTHROPIC_API_KEY is read too)")
        blockers.append("API key missing")
    else:
        _say("AI_API_KEY: present")
    if settings.llm.base_url != DEFAULT_LLM_BASE_URL or settings.llm.models:
        # An endpoint or models other than the built-in ones: say so, where the key will go.
        _say(
            f"model endpoint: {settings.llm.base_url} (set in sentinel.toml; "
            f"{len(settings.llm.models)} declared model(s)); not the measured configuration"
        )
    _say(f"GITHUB_TOKEN: {'present' if settings.github_token is not None else 'missing'}")
    # F2: the GitHub forge's push needs `os.memfd_create`; the local forge never uses it.
    if settings.forge.kind == "github":
        memfd = _memfd_problem()
        if memfd is None:
            _say("os.memfd_create (the GitHub push's token channel): available")
        else:
            _say(f"os.memfd_create (the GitHub push's token channel): {memfd}; the GitHub "
                 "push needs a CPython build with os.memfd_create (for example 3.12.14)")
            blockers.append("forge.kind = \"github\" needs a CPython build with "
                            "os.memfd_create (for example 3.12.14)")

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
        # L258: the login's guessing bound is the token's entropy. Neither the value nor its
        # length is printed. A value generated just now is not in `settings` (and is 43 long).
        token = settings.dashboard_token
        chars = len(token.get_secret_value()) if token is not None else _MIN_TOKEN_CHARS
        if chars < _PAGE_MIN_TOKEN_CHARS:
            _say(f"SENTINEL_DASHBOARD_TOKEN: shorter than {_PAGE_MIN_TOKEN_CHARS} characters; "
                 "the event page will refuse it")
            blockers.append("the dashboard token is too short (replace it by hand)")
        elif chars < _MIN_TOKEN_CHARS:
            _say(f"SENTINEL_DASHBOARD_TOKEN: warning: shorter than {_MIN_TOKEN_CHARS} characters "
                 f"({_MIN_KEY_BYTES} random bytes); the login's guessing bound is its entropy "
                 "(L258): replace it with a random value (delete its line, then run doctor)")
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
    if _docker_daemon_unreachable(settings):  # P5-06e: no build attempt without a daemon
        level_none_reason = _NO_DAEMON_ADVICE
    else:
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

    _warn_bare_github_repo(settings)

    if blockers:
        _say("doctor: blocked: " + "; ".join(blockers))
        raise typer.Exit(int(Exit.REFUSED))
    if not_built:
        for item in not_built:
            _say(f"doctor: {item}")
        raise typer.Exit(int(Exit.NOT_BUILT))
    _say("doctor: ok")


def _warn_bare_github_repo(settings: Settings) -> None:
    """F-19: warn when the GitHub repository is registered with neither a description nor
    packages. Triage is told only the repository ID, description and packages. Never a blocker."""
    if settings.forge.kind != "github":
        return
    repo_id = settings.github.repo_id
    repo = settings.repos.get(repo_id) if repo_id is not None else None
    if repo is None or getattr(repo, "description", None) or getattr(repo, "packages", None):
        return
    _say(f"warning: repos.{safe_line(repo_id, max_line=60)} has no description and no packages; "
         "triage is told only the repository ID, description and packages, and with a bare ID "
         "it stopped two correct reports as \"not our software\" in live runs on 2026-11-29; "
         f"set description or packages under [repos.{safe_line(repo_id, max_line=60)}] "
         "in sentinel.toml")


_NO_DAEMON_ADVICE: Final = (
    "Docker daemon not reachable: start Docker (or let this user use its socket), "
    "then run doctor again"
)


def _docker_daemon_unreachable(settings: Settings) -> bool:
    """Whether the read-only health check says the daemon does not answer. Any other answer,
    or a check that cannot run, leaves the build to decide as before (P5-06e, bug 5)."""
    from sentinel.sandbox.health import REASON_DAEMON_UNREACHABLE

    try:
        health = _resolve("make_sandbox")(settings).health_check()
    except Exception:
        return False
    return (not health.ready) and str(health.reason or "").startswith(REASON_DAEMON_UNREACHABLE)


# --- ingest -------------------------------------------------------------------------------------

_REV_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}")


def _global_kill(settings: Settings, state: Any) -> Any:
    """Every source of a global kill, read together (`global_kill_state`, P4-02r K2): this data
    directory's STOP file, the host-level one (`stop --all-instances`), the kill markers and
    the SQLite record, so a kill whose SQLite write lags or failed is never read as clear.
    Never raises; a source that cannot be read counts as engaged (fail closed)."""
    from sentinel.killswitch.stop_request import (
        GlobalKillState,
        global_kill_state,
        host_stop_file,
    )

    try:
        return global_kill_state(stop_file=settings.stop_file, state_store=state,
                                 host_stop_file=host_stop_file(settings.host_cache_dir))
    except Exception as exc:  # the reader never raises; if it ever does, engaged
        return GlobalKillState((f"the kill state cannot be read ({type(exc).__name__})",),
                               False, None)


def _markers_listable(settings: Settings) -> bool:
    """Whether the kill-marker directory can be listed (absent counts as listable)."""
    from sentinel.killswitch.reconciler import kill_markers

    try:
        kill_markers(settings.stop_file.parent)
    except Exception:
        return False
    return True


_STOP_REASONS: Final = ("the STOP file exists", "the host-level STOP file exists")


def _kill_hint(kill: Any) -> str:
    """The next step for an operator whose start was refused (P5-06br M1): the start-first
    advice only when a dead process's marker is the ONLY source, since that start is exactly
    what this function lets through and what finishes the kill (L-I15). With a STOP file, the
    file comes first (L29); with an engaged record, `rearm` first (a dead runner's marker does
    not block it), and the next start then finishes that kill."""
    reasons = tuple(kill.reasons)
    if any(r.startswith(_STOP_REASONS) for r in reasons):
        return ("remove the STOP file once the cause is cleared (L29), then run `sentinel rearm`"
                + ("; the next start then finishes the kill a dead process left (L-I15)"
                   if kill.marker_pending else ""))
    if kill.marker_pending and len(reasons) == 1:
        return ("the next `sentinel ingest` or `sentinel serve --inbox/--github` start finishes "
                "a kill a dead process left (L-I15); then `sentinel rearm`")
    if kill.marker_pending:
        return ("run `sentinel rearm` (a dead runner's marker does not block it); the next "
                "`sentinel ingest` or `sentinel serve --inbox/--github` start then finishes that "
                "kill (L-I15)")
    return "run `sentinel rearm` after clearing the cause"


def _kill_refusal(
    settings: Settings, state: Any, *, startup_follows: bool = False
) -> str | None:
    """A reason to refuse before anything is created: any source of a global kill
    (`_global_kill`: either STOP file, a global kill marker, the persisted record; P4-02r K2)
    or the persisted budget stop (L29, L46). An unreadable source refuses (fail closed).

    `startup_follows`: the caller runs the runner start next (`ingest`, `serve --inbox`,
    `serve --github`). A global kill marker that is the only source is then left to that
    start, which is what finishes a kill a dead process left (L-I15): it refuses while a live
    runner holds the data directory, engages the record again unless a rearm came after that
    kill (N1), and the manager admits nothing while the marker or that record holds. Refused
    here, such a kill would never be finished, and `rearm` would wait for it for good."""
    kill = _global_kill(settings, state)
    leave_to_startup = (
        startup_follows and kill.marker_pending and len(kill.reasons) == 1
        and _markers_listable(settings)
    )
    if kill.engaged and not leave_to_startup:
        return "the kill flag is engaged: " + "; ".join(kill.reasons) + "; " + _kill_hint(kill)
    try:
        budget = state.read_budget_stop()
    except Exception as exc:
        return f"the budget record cannot be read ({type(exc).__name__}); refusing"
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


_REAP_FAILED: Final = "startup reaping failed: ReapUnconfirmed"


def _reap_cause(error: str) -> str:
    """Name the cause of an unconfirmed startup reaping: the Docker daemon did not answer
    (P5-06e, README bug 6). The refusal itself is unchanged."""
    if _REAP_FAILED in error:
        return ("no working Docker sandbox: the Docker daemon did not answer; start Docker "
                "(or let this user use its socket), then try again (" + error + ")")
    return error


def _startup_problem(result: Any) -> str:
    """Why the startup reconciliation is not ok, from its code-written error list."""
    errors = tuple(getattr(result, "errors", ()) or ())
    remaining = tuple(getattr(result, "containers_remaining", ()) or ())
    parts = [safe_line(_reap_cause(e), max_line=300) for e in errors[:3]]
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

    refusal = _kill_refusal(settings, state, startup_follows=True)  # the runner start follows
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
    settings = _settings()
    result = _ingest_with(settings, file, repo, revision, profile)
    if result.status == "ended" and result.run_id is not None:
        with contextlib.suppress(Exception):  # the result lines never change the exit code
            _say_results(settings, result)
    raise typer.Exit(result.exit_code)


# --- setup: the guided first set-up (decision L286) ----------------------------------------------

#: A model API key as `setup` accepts it: printable ASCII without a space, a quote, `#`, a
#: backslash or a backquote, so that the line it writes into `.env` reads back as it was typed.
_SETUP_KEY_RE: Final = re.compile(r"[!$-&(-\[\]-_a-~]{8,512}")


def store_model_key(settings: Settings, value: str) -> None:
    """Write `AI_API_KEY=<value>` into `.env` (mode 0600, written whole and renamed). Never
    replaces a key that already has a value under either name, never prints the value. The
    caller has checked that the file is untracked and ignored. Raises ValueError with a text
    that holds no part of the value."""
    if not _SETUP_KEY_RE.fullmatch(value):
        raise ValueError(
            "that does not look like an API key (8 to 512 characters, no space, quote, #, "
            "backslash or backquote); nothing was changed"
        )
    path = settings.env_file
    lines = _read_text_nofollow(path).splitlines()
    for name in (AI_KEY_NAME, "ANTHROPIC_API_KEY"):
        if any(_key_line(name).match(line) and _line_value(line) for line in lines):
            raise ValueError(f"{name} already has a value in {path.name}; nothing was changed")
    kept = [line for line in lines if not _key_line(AI_KEY_NAME).match(line)]
    kept.append(f"{AI_KEY_NAME}={value}")
    _atomic_write_private(path, "\n".join(kept) + "\n")


def _remove_new_tree(path: Path) -> None:
    """Remove a folder that `register_repository` itself created a moment ago."""
    for folder, dirs, files in os.walk(path, topdown=False):
        for name in files:
            with contextlib.suppress(OSError):
                os.unlink(os.path.join(folder, name))
        for name in dirs:
            with contextlib.suppress(OSError):
                os.rmdir(os.path.join(folder, name))
    with contextlib.suppress(OSError):
        os.rmdir(path)


def _toml_string(value: str) -> str:
    # A JSON string is a valid TOML basic string for every text `setup` accepts; the settings
    # are loaded again after the write, and a file that does not load is put back.
    return json.dumps(value, ensure_ascii=False)


#: `owner/name` on GitHub, and the link form of the same.
_GITHUB_NAME_RE: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
_GITHUB_LINK_RE: Final = re.compile(
    r"https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9][A-Za-z0-9._-]{0,99}?)(?:\.git)?/?"
)
#: A file `setup` leaves in a copy it made: where the copy came from (a path or a github.com
#: URL). Only a copy with this file, naming the same origin, is ever used again or refreshed.
_SETUP_ORIGIN_FILE: Final = "sentinel-setup-origin"


def repository_origin(answer: str) -> Path | str:
    """What the operator named: a folder that exists (a `Path`), or a public GitHub repository
    as its link or its `owner/name` (the https URL, a `str`). A folder that exists wins over
    the short name. Raises ValueError for anything else."""
    text = answer.strip()
    if not text:
        raise ValueError("no repository was named")
    link = _GITHUB_LINK_RE.fullmatch(text)
    if link is not None:
        return f"https://github.com/{link.group(1)}.git"
    folder = Path(text).expanduser()
    if folder.is_dir():
        return folder.resolve()
    if _GITHUB_NAME_RE.fullmatch(text) and not text.startswith((".", "/", "~")):
        name = text[:-4] if text.endswith(".git") else text
        return f"https://github.com/{name}.git"
    if "://" in text or text.startswith("git@"):
        raise ValueError(
            "only a folder on this computer or a public github.com repository "
            "(https://github.com/owner/name, or owner/name) can be named"
        )
    raise ValueError("that is not a folder on this computer and not a GitHub owner/name")


def _origin_text(origin: Path | str) -> str:
    return origin if isinstance(origin, str) else str(origin)


def suggested_id(origin: Path | str) -> str:
    """An ID from the repository's own name, in the ID grammar."""
    if isinstance(origin, str):
        name = origin.rsplit("/", 1)[-1].removesuffix(".git")
    else:
        name = origin.name
    return re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-_")[:64] or "myproject"


def suggested_packages(settings: Settings, repo_id: str, branch: str) -> list[str]:
    """Top-level Python packages in the copy (folders with `__init__.py`, also under `src/`),
    without its tests: a suggestion the operator confirms or changes."""
    dest = settings.project_root / default_source(repo_id).rstrip("/")
    try:
        entries = _host_git(settings).ls_tree(dest, f"refs/heads/{branch}")
    except (HostGitError, OSError, ValueError):
        return []
    found: list[str] = []
    for entry in entries:
        parts = entry.path.split("/")
        if parts[-1] != "__init__.py" or len(parts) not in (2, 3):
            continue
        if len(parts) == 3 and parts[0] != "src":
            continue
        name = parts[-2]
        if name.isidentifier() and not name.startswith(("test", "_")) and name not in found:
            found.append(name)
    return sorted(found)


def copy_repository(settings: Settings, origin: Path | str, repo_id: str) -> str:
    """Copy the operator's repository as a bare git clone to the source folder SENTINEL reads
    (`.sentinel/sources/<id>/`) and return its branch. A folder is copied over the `file`
    protocol, a github.com repository over `https` without any credential; both through
    `sentinel.hostgit`, which checks every object on the way in (POL-22, L171). If anything
    fails the new folder is removed. Raises ValueError with the reason."""
    if not matches(REPO_ID_RE, repo_id):
        raise ValueError(
            "the ID must be 1 to 64 characters: lower-case letters, digits, - and _, "
            "starting with a letter or digit"
        )
    if repo_id in settings.repos:
        raise ValueError(f"the ID {repo_id} is already registered in sentinel.toml")
    relative = default_source(repo_id).rstrip("/")
    dest = settings.project_root / relative
    if os.path.lexists(dest):
        raise ValueError(f"{relative} exists already; remove it or choose another ID")
    try:
        git = _host_git(settings)
        is_checkout = not isinstance(origin, Path) or git.is_work_tree(origin)
    except (HostGitError, OSError, ValueError):
        raise ValueError("git could not be run on that folder") from None
    if not is_checkout:
        raise ValueError("that folder is not a git repository (a folder with its own .git)")
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        if isinstance(origin, Path):
            git.clone_bare(origin, dest)
        else:
            git.clone_bare_github(origin, dest)
        head = (dest / "HEAD").read_text(encoding="utf-8").strip()
        named = re.fullmatch(r"ref: refs/heads/(\S{1,255})", head)
        if named is None:
            raise ValueError("the repository has no branch checked out (detached HEAD)")
        branch = named.group(1)
        git.resolve_commit(dest, f"refs/heads/{branch}")
        (dest / _SETUP_ORIGIN_FILE).write_text(_origin_text(origin) + "\n", encoding="utf-8")
    except (HostGitError, OSError) as exc:
        _remove_new_tree(dest)
        hint = " from GitHub (is it public, and is the network up?)" if isinstance(origin, str) else ""
        raise ValueError(
            f"copying that repository with git failed{hint} ({type(exc).__name__})"
        ) from None
    except BaseException:
        # A refusal of ours, Ctrl-C or anything else: the half-made copy does not stay.
        _remove_new_tree(dest)
        raise
    return branch


def write_repository_table(
    settings: Settings,
    repo_id: str,
    branch: str,
    *,
    description: str,
    packages: Sequence[str],
    test_command: str,
) -> None:
    """Add the `[repos.<id>]` table of a copy to `sentinel.toml` and load the settings again.
    If they do not load, the file is put back and the copy is removed. Raises ValueError."""
    relative = default_source(repo_id).rstrip("/")
    dest = settings.project_root / relative
    table = [
        "",
        f"[repos.{repo_id}]  # added by `sentinel setup`",
        f"source = {_toml_string(relative)}",
        f"default_branch = {_toml_string(branch)}",
        f"test_command = {_toml_string(test_command)}",
        'lint_command = "ruff check --no-cache ."',
        f"description = {_toml_string(description)}",
        "packages = [" + ", ".join(_toml_string(name) for name in packages) + "]",
        "",
    ]
    config = settings.config_file
    original = config.read_bytes()
    mode = stat.S_IMODE(config.stat().st_mode)
    tmp = config.with_name(f"{config.name}.tmp.{secrets.token_hex(8)}")
    try:
        tmp.write_bytes(original.rstrip(b"\n") + b"\n" + "\n".join(table).encode("utf-8"))
        os.chmod(tmp, mode)
        os.replace(tmp, config)
        try:
            entry = load_settings().repos.get(repo_id)
        except ConfigError as exc:
            raise ValueError(f"sentinel.toml refused the entry: {_short_paths(exc)}") from None
        if entry is None:
            raise ValueError("the entry was not read back from sentinel.toml")
    except BaseException:
        try:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp)
            # Put back by rename, as it was written: that works for a read-only file too.
            back = config.with_name(f"{config.name}.tmp.{secrets.token_hex(8)}")
            back.write_bytes(original)
            os.chmod(back, mode)
            os.replace(back, config)
        finally:
            _remove_new_tree(dest)
        raise


def register_repository(
    settings: Settings,
    repository: Path | str,
    repo_id: str,
    *,
    description: str,
    packages: Sequence[str],
    test_command: str,
) -> str:
    """Copy the operator's repository and register it (`copy_repository`, then
    `write_repository_table`). Returns the default branch. Raises ValueError with the reason."""
    origin: Path | str = repository
    if isinstance(repository, Path):
        folder = repository.expanduser()
        if not folder.is_dir():
            raise ValueError("that path is not a folder")
        origin = folder.resolve()
    branch = copy_repository(settings, origin, repo_id)
    write_repository_table(settings, repo_id, branch, description=description,
                           packages=packages, test_command=test_command)  # fmt: skip
    return branch


def reuse_repository(settings: Settings, origin: Path | str, repo_id: str) -> str | None:
    """A repository `setup` registered before from this same origin: bring its copy up to date
    (a folder; a GitHub copy stays as it was fetched) and say what was done, so that the same
    line can be run again for a new report. None when `repo_id` is not such a copy."""
    if repo_id not in settings.repos:
        return None
    dest = settings.project_root / default_source(repo_id).rstrip("/")
    if os.path.realpath(settings.repo_source(repo_id)) != os.path.realpath(dest):
        return None  # the entry reads another folder than the one `setup` makes: not ours
    try:
        recorded = (dest / _SETUP_ORIGIN_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if recorded != _origin_text(origin):
        return None
    if isinstance(origin, str):
        return "its copy is as it was fetched from GitHub"
    branch = settings.repo(repo_id).default_branch
    try:
        git = _host_git(settings)
        git.fetch_mirror(dest, origin)
    except (HostGitError, OSError, ValueError) as exc:
        raise ValueError(
            f"its copy could not be brought up to date ({type(exc).__name__})"
        ) from None
    try:
        git.resolve_commit(dest, f"refs/heads/{branch}")
    except (HostGitError, OSError, ValueError):
        # The fetch prunes: a branch renamed or deleted in the folder is gone from the copy.
        raise ValueError(
            f"{repo_id} is registered with the branch {branch}, which is no longer in your "
            "folder; nothing is run. Restore the branch, or register the folder under a new ID"
        ) from None
    return "its copy is brought up to date with your folder"


def _setup_key_step(settings: Settings) -> None:
    if settings.anthropic_api_key is not None:
        _say("1. API key: already in " + settings.env_file.name)
        return
    try:
        git: HostGit | None = _host_git(settings)
    except (HostGitError, OSError, ValueError):
        git = None
    problem = (
        "git is unavailable, so it cannot be confirmed ignored"
        if git is None
        else _git_hygiene(git, settings.project_root, settings.env_file)
    )
    if problem is not None:
        _say(f"1. API key: not asked for, because {settings.env_file.name} is not safe: {problem}")
        return
    _say("1. API key. It is stored in " + settings.env_file.name + " (never committed, never shown).")
    _say("   For the default set-up this is an Anthropic API key. Leave it empty to skip.")
    value = typer.prompt("   Paste the key (typing is hidden)", default="", hide_input=True,
                         show_default=False).strip()  # fmt: skip
    if not value:
        _say("   skipped: live runs will be refused until a key is in " + settings.env_file.name)
        return
    try:
        store_model_key(settings, value)
    except ValueError as exc:
        _say(f"   not stored: {safe_line(exc, max_line=200)}")  # our own texts: no value in them
        return
    except Exception as exc:  # noqa: BLE001 - its text could hold what was typed: name only
        _say(f"   not stored ({type(exc).__name__}); nothing was changed")
        return
    _say("   stored.")


def _setup_repository_step(settings: Settings, given: Mapping[str, Any]) -> str | None:
    """Register a repository. A value given as an option is not asked for; when the repository
    was given as an option, nothing is asked and what is missing takes its default."""
    _say()
    _say("3. A repository to fix bugs in: a folder on this computer, or a public GitHub")
    _say("   repository as its link or its owner/name. It must be a Python project tested with")
    _say("   pytest whose tests need no package beyond pytest (nothing is installed in the")
    _say("   sandbox).")
    quiet = given.get("repository") is not None

    def ask(key: str, text: str, default: str) -> str:
        value = given.get(key)
        if value is not None:
            return str(value).strip()
        if quiet:
            return default
        return typer.prompt(text, default=default, show_default=bool(default)).strip()

    answer = ask("repository", "   The repository (empty to skip)", "")
    if not answer:
        return None
    try:
        origin = repository_origin(answer)
        repo_id = ask("repo_id", "   A short ID for it", suggested_id(origin))
        again = reuse_repository(settings, origin, repo_id)
        if again is not None:
            _say(f"   {repo_id} is registered already; {again}.")
            return repo_id
        if isinstance(origin, str):
            _say(f"   no folder of that name here: fetching {origin}")
            _say("   (no login is used; a private repository cannot be fetched)...")
        branch = copy_repository(settings, origin, repo_id)
    except ValueError as exc:
        _say(f"   not registered: {safe_line(exc, max_line=300)}")
        return None
    try:
        description = ask("description", "   One line that says what the software is", "")
        found = suggested_packages(settings, repo_id, branch)
        names = ask("packages", "   Its Python packages, separated by commas", ", ".join(found))
        packages = [name.strip() for name in names.split(",") if name.strip()]
        test_command = ask("test_command", "   Its test command", "pytest")
    except BaseException:
        # Stopped at a question (Ctrl-C, Ctrl-D): the copy made above does not stay, so that
        # the next `sentinel setup` can use the same ID.
        _remove_new_tree(settings.project_root / default_source(repo_id).rstrip("/"))
        raise
    try:
        write_repository_table(settings, repo_id, branch, description=description,
                               packages=packages, test_command=test_command)  # fmt: skip
    except ValueError as exc:
        _say(f"   not registered: {safe_line(exc, max_line=300)}")
        return None
    _say(f"   registered as {repo_id} (branch {branch}); its table is at the end of sentinel.toml.")
    _say("   SENTINEL works on its own copy under .sentinel/sources/ and never on your folder.")
    return repo_id


def _doctor_exit_code() -> int:
    try:
        doctor()
    except typer.Exit as done:
        return int(done.exit_code or 0)
    return 0


@app.command()
@guarded
def setup(
    repository: str | None = typer.Option(
        None,
        "--repository",
        help="The repository (step 3): a folder, a github.com link, or owner/name.",
    ),
    repo_id: str | None = typer.Option(None, "--id", help="Its ID (default: the folder's name)."),
    description: str | None = typer.Option(
        None, "--description", help="One line that says what the software is."
    ),
    packages: str | None = typer.Option(
        None, "--packages", help="Its Python packages, separated by commas."
    ),
    test_command: str | None = typer.Option(None, "--test-command", help="Default: pytest."),
    report: Path | None = typer.Option(None, "--report", help="A bug report to run (step 4)."),
    repo: str | None = typer.Option(
        None, "--repo", help="A registered ID to run --report on, when no --repository is given."
    ),
    run: bool = typer.Option(
        False, "--run", help="Start the live run of --report without asking (it costs money)."
    ),
) -> None:
    """Guided set-up: the API key, the checks of `doctor`, a repository, a first report.

    Without options it asks one question after the other. With options everything can be given
    in one line; the API key is never an option (it would be readable in the process list and
    the shell history) and is asked for with hidden typing when `.env` holds none."""
    given = {
        "repository": repository,
        "repo_id": repo_id,
        "description": description,
        "packages": packages,
        "test_command": test_command,
        "report": None if report is None else str(report),
        "repo": repo,
        "run": run,
    }
    try:
        _setup_steps(given)
    except typer.Abort:
        # Ctrl-C, Ctrl-D or the end of the input at a question: stop where it is.
        _say()
        _say("set-up stopped. What was stored up to here stays; run `sentinel setup` again.")
        raise typer.Exit(Exit.USAGE) from None


def _setup_steps(given: Mapping[str, Any]) -> None:
    _say("SENTINEL set-up. Each step can be skipped. Nothing is sent to a model until a live run")
    _say("is started in step 4. Step 2 may download the sandbox's base image, and step 3 fetches")
    _say("a repository only when you name one on GitHub.")
    _say()
    _setup_key_step(_settings())
    _say()
    _say("2. Checks (the same as `sentinel doctor`):")
    code = _doctor_exit_code()
    settings = _settings()
    repo_id = _setup_repository_step(settings, given)
    if repo_id is not None:
        settings = _settings()
    elif given.get("repository") is not None:
        raise typer.Exit(Exit.USAGE)  # the repository given as an option was not registered
    _say()
    if code != 0:
        _say("4. A first report: not offered, because the checks above did not end `ok`.")
        _say("   Fix what they name and run `sentinel setup` again.")
        raise typer.Exit(code)
    _say("4. A first bug report (.txt, .md, .eml, .html, .pdf, .vtt, .srt or .json).")
    report = given.get("report")
    if report is None:
        report = typer.prompt("   Path of the report (empty to skip)", default="",
                              show_default=False).strip()  # fmt: skip
    if not report:
        _say(f"   skipped. Later: sentinel ingest <report> --repo {repo_id or '<ID>'} --profile judge")
        _say("   To watch a run in the browser: sentinel serve (it prints its address; the")
        _say("   login is the SENTINEL_DASHBOARD_TOKEN value in " + settings.env_file.name + ").")
        raise typer.Exit(0)
    target = repo_id or given.get("repo")
    if target is None:
        target = typer.prompt("   Repository ID from sentinel.toml").strip()
    caps = settings.profile("judge")
    if not given.get("run") and not typer.confirm(
        f"   This starts a live run with model calls (profile judge: at most "
        f"{_money(caps.run_usd)} for the run). Start now?", default=False,
    ):  # fmt: skip
        _say(f"   not started. Later: sentinel ingest {report} --repo {target} --profile judge")
        raise typer.Exit(0)
    _say(f"   starting the run on {target} (profile judge, at most {_money(caps.run_usd)}).")
    result = _ingest_with(settings, Path(report).expanduser(), target, None, "judge")
    if result.status == "ended" and result.run_id is not None:
        with contextlib.suppress(Exception):  # the result lines never change the exit code
            _say_results(settings, result)
    raise typer.Exit(result.exit_code)


#: The drafts a stop can leave beside the run report, in the order `ingest` names them.
_DRAFT_LABELS: Final = (
    ("reply_draft", "reply draft"),
    ("clarification_draft", "clarification draft"),
    ("escalation_draft", "escalation draft"),
)


def _shown_path(settings: Settings, path: Path) -> str:
    """A path for a result line: relative to the project root when it lies inside it."""
    try:
        return path.relative_to(settings.project_root).as_posix()
    except ValueError:
        return str(path)


_PR_REF_RE: Final = re.compile(r"prs/[A-Za-z0-9._-]{1,64}/[A-Za-z0-9._-]{1,64}\.json")
_PR_URL_RE: Final = re.compile(
    r"https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100})/pull/[1-9][0-9]{0,9}"
)


def _say_pr_lines(settings: Settings, ref: str) -> None:
    """`PR record: <path>` for both forges (the ledger's reference is the record's relative
    path). On GitHub also `PR: <url>`, only when the record's `external_ref` fully matches the
    pull-request URL pattern of the configured `github.owner_repo` (as `GithubForge` checks)."""
    if _PR_REF_RE.fullmatch(ref) is None or ".." in ref.split("/"):
        return
    record = settings.data_dir / ref
    _say(f"PR record: {_shown_path(settings, record)}")
    if settings.forge.kind != "github" or settings.github.owner_repo is None:
        return
    try:
        url = json.loads(record.read_text(encoding="utf-8")).get("external_ref")
    except (OSError, ValueError, AttributeError):
        return
    if not isinstance(url, str):
        return
    match = _PR_URL_RE.fullmatch(url)
    if match is not None and match.group(1).lower() == settings.github.owner_repo.lower():
        _say(f"PR: {url}")


def _say_results(settings: Settings, result: IngestResult) -> None:
    """After `outcome:`, where the results are (README, JS-13; the wording of `demo`). Only
    code-written values: enum values, paths, IDs, numbers. Never report, draft or model text.
    A line whose source cannot be read is left out; this never changes the exit code."""
    run_id = str(result.run_id)
    _say("results (paths are relative to the project root):")
    try:
        reader = _resolve("open_trace_reader")(settings)
        run = reader.read_run(run_id)
    except Exception:
        reader, run = None, None
    if run is not None and run.reason is not None:
        _say(f"stop reason: {run.reason.value}")
    reports = settings.data_dir / "reports"
    report = reports / f"{run_id}.md"
    if report.is_file():
        _say(f"report: {_shown_path(settings, report)}")
    for name, label in _DRAFT_LABELS:
        draft = reports / f"{run_id}.{name}.md"
        if draft.is_file():
            _say(f"{label}: {_shown_path(settings, draft)}")
    try:
        entries = reader.entries_for_run(run_id) if reader is not None else ()
    except Exception:
        entries = ()
    opened = [e for e in entries
              if e.action.value == "open_pr" and e.status.value == "COMMITTED" and e.external_ref]
    if opened:
        _say_pr_lines(settings, str(opened[-1].external_ref))
    if run is not None:
        _say(f"cost: ${run.usage.usd_settled:.4f}, {run.usage.input_tokens} in / "
             f"{run.usage.output_tokens} out tokens")
    from sentinel.storage.layout import StorageLayout

    trace = StorageLayout(settings.data_dir).trace_path(run_id)
    if trace.is_file():
        _say(f"trace: {_shown_path(settings, trace)}")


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
    profile: str = typer.Option(
        "default", "--profile", help="With --inbox or --github: default or judge."
    ),
    github: bool = typer.Option(
        False, "--github",
        help="Also poll the configured GitHub repository's labelled issues ([github] and "
             "[github.intake] in sentinel.toml); not together with --inbox.",
    ),
) -> None:
    """Start the local event page (127.0.0.1 only); with --inbox or --github, also that intake
    and the run manager, which run each report in this process."""
    settings = _settings()
    if github and inbox is not None:
        raise _fail(Exit.USAGE, "--inbox and --github are exclusive: one intake per process "
                                "(one runner per data directory)")
    if github and repo is not None:
        raise _fail(Exit.USAGE, "--repo binds an inbox; --github serves github.repo_id from "
                                "sentinel.toml")
    if inbox is None and not github and repo is not None:
        raise _fail(Exit.USAGE, "--repo binds an inbox; give --inbox too")
    settings = _ensure_page_login(settings)
    settings = _with_free_port(settings)
    if inbox is None and not github:
        monitor_serve = _resolve("serve")
        _say(f"http://{settings.monitor_host}:{settings.monitor.port}/")
        monitor_serve(settings)
        return
    build_server = _resolve("build_monitor_server")
    server: Any = None
    if github:  # review LOW-6: every refusal before anything is armed, polled or admitted
        _github_preflight(settings, profile)
        server = _monitor_server(build_server, settings)
    if inbox is None:
        dispatcher: Any = _start_github(settings, profile)
    else:
        dispatcher = _start_inbox(settings, inbox, repo, profile)
    code: int | None = None
    try:
        if server is None:
            server = _monitor_server(build_server, settings, submit_dir=inbox)
        _say(f"http://{settings.monitor_host}:{settings.monitor.port}/")
        code = run_under_kill_switch(server, _resolve("kill_switch")())
    finally:
        dispatcher.stop()
    if code is not None:
        raise typer.Exit(code)


def _ensure_page_login(settings: Settings) -> Settings:
    """Decision L293: `serve` on a fresh checkout creates the page's login token itself, so
    that the page starts without `sentinel doctor` having run first. It does exactly what
    `doctor` does for the two generated values: only when `.env` is untracked and ignored, with
    the same writer, never replacing a value and never printing one. When `.env` is not safe
    to write, nothing is created and the page refuses to start as before, naming `doctor`.
    The login itself is unchanged: the page still asks for the token."""
    if settings.dashboard_token is not None:
        return settings
    try:
        git: HostGit | None = _host_git(settings)
    except (HostGitError, OSError, ValueError):
        git = None
    if git is None or _git_hygiene(git, settings.project_root, settings.env_file) is not None:
        return settings
    try:
        ensure_env_secrets(settings)
    except (ValueError, OSError):
        return settings
    _say(
        f"created the page's login in {settings.env_file.name}: log in with the value of "
        "SENTINEL_DASHBOARD_TOKEN from that file"
    )
    return _settings()


#: How many ports after the configured one `serve` tries when that one is taken (L292).
_PORT_TRIES: Final = 20


def _port_free(host: str, port: int) -> bool:
    """Whether nothing listens on the page's port. The probe itself lives in
    `sentinel.monitor.portprobe` (POL-13: this module imports no network library); it binds
    127.0.0.1 only, which is the only host the page can have."""
    from sentinel.monitor.portprobe import LOOPBACK, port_free  # noqa: PLC0415

    return host == LOOPBACK and port_free(port)


def _with_free_port(settings: Settings) -> Settings:
    """Decision L292: when the configured port of the event page is taken, the page moves to
    the next free port (at most `_PORT_TRIES` higher, never beyond 65535) and says so. Still
    127.0.0.1 only; the page's own Host and Origin checks follow the port it really uses,
    because they are built from these settings. `sentinel.toml` is not changed."""
    wanted = settings.monitor.port
    for port in range(wanted, min(wanted + _PORT_TRIES, 65535) + 1):
        if not _port_free(settings.monitor_host, port):
            continue
        if port == wanted:
            return settings
        _say(f"port {wanted} is in use: the event page is on port {port} instead")
        monitor = settings.monitor.model_copy(update={"port": port})
        return settings.model_copy(update={"monitor": monitor})
    raise _fail(
        Exit.REFUSED,
        f"refused: ports {wanted} to {min(wanted + _PORT_TRIES, 65535)} are all in use; set "
        "another [monitor] port in sentinel.toml",
    )


def _monitor_server(
    build_server: Any, settings: Settings, *, submit_dir: Path | None = None
) -> Any:
    """The event page's server, not started. Its own refusal (no token, wrong host): exit 3.
    `submit_dir` (L288): the watched inbox, so that the page can offer its "New run" box."""
    try:
        takes_inbox = False
        if submit_dir is not None:
            # A server builder registered by a test or an older seam may take the settings only.
            with contextlib.suppress(TypeError, ValueError):
                takes_inbox = "submit_dir" in inspect.signature(build_server).parameters
        if takes_inbox and submit_dir is not None:
            return build_server(settings, submit_dir=submit_dir.resolve())
        return build_server(settings)
    except Exception as exc:
        if type(exc).__name__ == "MonitorConfigError":
            raise _fail(Exit.REFUSED, f"refused: {safe_line(exc, max_line=200)}") from None
        raise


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
    refusal = _kill_refusal(settings, state, startup_follows=True)  # the runner start follows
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


# --- serve --github (P5-02a; Person 2's Q3; the G3 open item "the GitHub poll loop (H3)") -------

#: The fastest `serve --github` polls GitHub: `[github.intake] poll_s` may not go below this.
#: The configuration loader refuses a lower value already; it is checked again here and in
#: `GithubPoller`, so a settings object built another way cannot poll faster.
GITHUB_MIN_POLL_S = 30.0
#: The longest wait after consecutive failed polls (bounded backoff; never below `poll_s`).
GITHUB_MAX_BACKOFF_S = 900.0
#: How often the poller's wait looks at a stop request; the kill flag wakes it at once.
_GITHUB_WAIT_SLICE_S = 0.25
#: The longest retry-after the poller waits out. GitHub asking for more stops the poller, with
#: a line: it never retries inside GitHub's stated window (review LOW-1; rule 6).
GITHUB_MAX_RETRY_AFTER_S = 3600.0
#: The trigger channel of a run the GitHub poller submitted (daemon intake: actor system).
GITHUB_TRIGGER_CHANNEL = "github_issue"
#: The `intake.refused` rules the poller writes; the intake writes POL-26, its caps and L267.
RULE_NOT_ADMITTED = "INTAKE:not_admitted"
RULE_POLL_FAILED = "INTAKE:poll_failed"
RULE_HANDBACK_FAILED = "INTAKE:handback_failed"
_TOKEN_RE = re.compile(r"[a-z][a-z0-9_]{0,47}")
_SUBMIT_DUPLICATES = frozenset({"duplicate", "duplicate_counted", "duplicate_file"})
#: Bounds the poller's own memory of what it already announced or logged.
_SEEN_MAX = 10_000
#: F-27: the fixed, code-written messages of `forge.github_api`'s errors. A failed poll's line
#: shows the error's message only when it is exactly one of these, so the operator sees the
#: cause and no other text (a header, a body, a URL, the token) can ever reach the line.
_POLL_ERROR_TEXTS = frozenset({
    "the API client is closed",
    "not sent: the kill switch is engaged",
    "aborted by the kill switch",
    "connection failed",
    "timeout",
    "transport error",
    "rate limited",
    "server error",
    "unreadable response",
    "unreadable pagination",
    "no GitHub token is configured",
    "GitHub refused the token or its permission",
    "unexpected redirect",
    "response above its bound",
    "redirect without a target",
    "log host refused the request",
    "request refused by GitHub",
})


def _error_cause(exc: BaseException) -> str:
    """`; cause: <message>` when the error's message is exactly one of the fixed strings above;
    else the empty string. Never raises (an error whose `str()` fails shows nothing)."""
    try:
        text = str(exc)
    except Exception:
        return ""
    return f"; cause: {text}" if text in _POLL_ERROR_TEXTS else ""


def _error_token(exc: BaseException) -> str:
    """The exception's class as a snake_case token: code-written, never its message."""
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", type(exc).__name__).lower()
    return name if _TOKEN_RE.fullmatch(name) else "poll_error"


def _retry_after(exc: BaseException | None) -> float | None:
    """A retry-after GitHub sent with the error (`GithubTransientError.retry_after`), or None."""
    value = getattr(exc, "retry_after", None)
    if isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value):
        return max(0.0, float(value))
    return None


def _github_refusal(settings: Settings) -> str | None:
    """Why `serve --github` may not start, naming the setting; None when it may. No I/O and
    no request: it runs before anything is armed, created or sent (fail closed). The text is
    code-written; the token is only tested for presence, never shown."""
    from sentinel.wiring import github_unusable

    reason = github_unusable(settings)
    if reason is not None:
        return (f"GitHub is not used: {reason} (`serve --github` needs forge.kind = \"github\", "
                "github.repo_id, github.owner_repo and GITHUB_TOKEN in .env)")
    intake = settings.github.intake
    if not intake.maintainers:
        return ("github.intake.maintainers is empty: no maintainer's label can authorise an "
                "issue (POL-26)")
    if not intake.authors:
        return "github.intake.authors is empty: no author is allowlisted (POL-26)"
    poll_s = float(intake.poll_s)
    if not math.isfinite(poll_s) or poll_s < GITHUB_MIN_POLL_S:
        return f"github.intake.poll_s must be at least {GITHUB_MIN_POLL_S:g} seconds"
    return None


def _github_preflight(settings: Settings, profile: str) -> None:
    """The checks of `serve --github` that need no I/O: the profile (exit 2) and the GitHub
    configuration (exit 3, naming the setting)."""
    if profile not in settings.profiles:
        raise _fail(Exit.USAGE, f"unknown profile {safe_line(profile, max_line=40)!r}; "
                                f"profiles are: {', '.join(sorted(settings.profiles))}")
    problem = _github_refusal(settings)
    if problem is not None:
        raise _fail(Exit.REFUSED, f"refused: {problem}")


class GithubPoller:
    """The GitHub issue trigger of `serve --github`: one daemon thread that calls the issue
    intake's `poll_once()` at most once per `poll_s` and hands every WorkItem it returns to the
    run manager's single admission path, `submit` (L-G3); the dispatcher admits and runs them.

    No admission rule is added or bypassed. POL-26 (the maintainer's `labeled` event and the
    author allowlist), the per-sender caps, the queue depth and the seen table are the
    intake's (P3-04b, L-H5 to L-H8, L-H20); the queue caps, the kill gate and the idempotency
    key (ST-02: a duplicate ends NO_ACTION, never a second run) are the manager's. Each refusal
    is a typed `intake.refused` SYSTEM event: the intake writes its own, and this class writes
    `INTAKE:not_admitted` (the manager did not queue an item the intake let through; unless
    the manager recorded it, it is handed back and evaluated afresh at the next poll) and
    `INTAKE:poll_failed` (once per error episode).

    Kill (04 §7; L-G22; KS-I1): while a kill is engaged nothing is polled and nothing is
    submitted. The gate is read immediately before every poll (the in-memory flag, then the
    manager's check: process flag, STOP file, persisted record; unreadable counts as engaged),
    and the wait between polls wakes at once when the flag engages, so the thread ends at kill
    step 1. A request already in flight is the kill path's: step 4 aborts it, and `GithubApi`
    sends nothing once the armed flag is set. After a rearm nothing starts by itself (L267):
    each poll passes the last rearm to the intake. An issue whose qualifying label predates
    that rearm is held, with one `INTAKE:held_after_rearm` event and one line, until a
    maintainer re-applies the label. A failed poll is logged and retried at the next interval,
    with bounded backoff: never below `poll_s`, doubling up to `max_backoff_s`, and never less
    than GitHub's retry-after; a retry-after above an hour stops the poller. Never a tight
    loop. Output is code-written: an error shows its class and status only, never its text,
    so no token or header can reach it."""

    def __init__(
        self,
        manager: Any,
        intake: Any,
        *,
        profile: str,
        poll_s: float,
        kill_flag: Any,
        repository: str | None = None,
        refusal_sink: Callable[[Any], None] | None = None,
        trigger: Any = None,
        max_backoff_s: float = GITHUB_MAX_BACKOFF_S,
        say: Callable[[object], None] = _say,
        err: Callable[[object], None] = _err,
        wait: Callable[[float], bool] | None = None,
    ) -> None:
        from sentinel.domain.seams import Trigger

        poll_s = float(poll_s)
        if not math.isfinite(poll_s) or poll_s < GITHUB_MIN_POLL_S:
            raise ValueError(f"github.intake.poll_s must be at least {GITHUB_MIN_POLL_S:g} s")
        self.manager = manager
        self.intake = intake
        self.profile = profile
        self.poll_s = poll_s
        self.max_backoff_s = max(poll_s, float(max_backoff_s))
        self.trigger = trigger if trigger is not None else Trigger(
            actor=Actor.SYSTEM, channel=GITHUB_TRIGGER_CHANNEL)
        self._flag = kill_flag
        self._repository = repository
        self._sink = refusal_sink
        self._say = say
        self._err = err
        self._wait = wait if wait is not None else self._sleep
        self._stop = threading.Event()
        self._episode: str | None = None  # the error class of the current failing streak
        self._held: set[object] = set()  # issues announced as held after the rearm (L267)
        self._logged: set[tuple[str, str]] = set()  # (key, reason) of not-admitted events
        self._pending_hand_backs: list[str] = []  # hand-backs that failed, retried (LOW-3)
        self._thread = threading.Thread(target=self._loop, name="sentinel-github-poll",
                                        daemon=True)
        #: Polls started (each `poll_once()` sends at least one GET), items queued, failed polls.
        self.polls = 0
        self.queued = 0
        self.failures = 0
        #: Why the thread ended: "kill", "stop" or "rate_limited"; None while it runs.
        self.ended_by: str | None = None

    # -- lifecycle --------------------------------------------------------------------------

    def start(self) -> None:
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """Ask the thread to end and wait for it, bounded (a poll in flight ends by its own
        request timeout; the thread is a daemon)."""
        self._stop.set()
        if self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout)

    def is_alive(self) -> bool:
        return self._thread.is_alive()

    # -- the gate ---------------------------------------------------------------------------

    def kill_engaged(self) -> bool:
        """The in-memory flag first (no I/O), then the manager's check. Unreadable = engaged."""
        try:
            return bool(self._flag.is_engaged() or self.manager.kill_engaged())
        except Exception:
            return True

    def _halt(self) -> str | None:
        if self.kill_engaged():
            return "kill"
        return "stop" if self._stop.is_set() else None

    def _sleep(self, seconds: float) -> bool:
        """Wait up to `seconds`; True as soon as the poller must end. The kill flag's own wait
        wakes at once when the gate closes; a stop request is seen within one slice."""
        deadline = time.monotonic() + max(0.0, seconds)
        while not self._stop.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            try:
                if self._flag.wait(min(remaining, _GITHUB_WAIT_SLICE_S)):
                    return True
            except Exception:
                return True  # an unreadable flag ends the poller (fail closed)
        return True

    # -- the loop ---------------------------------------------------------------------------

    def _loop(self) -> None:
        failures = 0
        while True:
            reason = self._halt()
            if reason is not None:
                return self._end(reason)
            try:
                self.poll_and_submit()
            except Exception as exc:  # a failed poll never ends the loop; it backs off
                if self.kill_engaged():  # stopped by the kill itself: not a poll failure
                    return self._end("kill")
                failures += 1
                delay = self.backoff(failures, exc)
                if delay > GITHUB_MAX_RETRY_AFTER_S:  # GitHub's window is longer than we wait
                    self._poll_failed(exc, delay, stopping=True)
                    return self._end("rate_limited")
                self._poll_failed(exc, delay)
            else:
                if failures:  # F-27: the end of a failing streak is said, never silent
                    self._tell(f"github: poll succeeded again after {failures} failed poll(s)")
                failures = 0
                self._episode = None
                delay = self.poll_s
            if self._wait(delay):
                return self._end(self._halt() or "stop")

    def _end(self, reason: str) -> None:
        self.ended_by = reason
        if reason == "kill":
            self._tell("github: the kill switch is engaged; the issue poller stopped")

    def _tell(self, text: str, *, error: bool = False) -> None:
        """Print one code-written line; a closed output never stops a submission."""
        with contextlib.suppress(Exception):
            (self._err if error else self._say)(text)

    def backoff(self, failures: int, exc: BaseException | None = None) -> float:
        """The wait after the n-th failed poll in a row: `poll_s`, doubled per further failure
        up to `max_backoff_s`, and never less than a retry-after GitHub sent (LOW-1: the cap
        bounds only the poller's own doubling; a retry-after above an hour stops the poller)."""
        doubled = self.poll_s * 2.0 ** min(max(failures, 1) - 1, 16)
        delay = min(max(doubled, self.poll_s), self.max_backoff_s)
        retry_after = _retry_after(exc)
        return delay if retry_after is None else max(delay, retry_after)

    def poll_and_submit(self) -> int:
        """One poll: no request at all while a stop or a kill is engaged; else `poll_once()`,
        with the last rearm (L267; an unreadable kill record raises here, before any request),
        then each admitted WorkItem to `submit`. Returns the number of items queued. A pass
        that stopped at a failure (`PollResult.error`) still returns what it accepted before
        it; those items are handled first, then the failure is raised for the backoff."""
        if self._halt() is not None:
            return 0
        self._retry_hand_backs()
        rearmed_at_ns = self.manager.rearmed_at_ns()
        self.polls += 1
        result = self.intake.poll_once(rearmed_at_ns=rearmed_at_ns)
        items = tuple(getattr(result, "items", ()) or ())
        queued = 0
        for item in items:
            if self._stop.is_set():  # LOW-2: stopping; never admit past the dispatcher's stop
                self._hand_back(item.id)
                self._tell("github: stopping: an accepted issue was handed back; it is "
                           "evaluated again at the next start")
            elif self._submit(item):
                queued += 1
        self.queued += queued
        refusals = tuple(getattr(result, "refusals", ()) or ())
        self._announce_held(refusals)
        duplicates = int(getattr(result, "duplicates", 0) or 0)
        if items or refusals or duplicates:
            self._tell(f"github: poll: {queued} queued, {len(items) - queued} not admitted, "
                       f"{len(refusals)} refused, {duplicates} already seen")
        error = getattr(result, "error", None)
        if isinstance(error, Exception):
            raise error
        return queued

    def _announce_held(self, refusals: tuple[Any, ...]) -> None:
        """One line per issue the intake holds after the rearm (L267); its event is the
        intake's own `intake.refused`, recorded once per issue state."""
        from sentinel.intake.github_issues import RULE_REARM

        for refusal in refusals:
            number = getattr(refusal, "issue_number", None)
            if getattr(refusal, "rule_id", None) != RULE_REARM or number in self._held:
                continue
            if len(self._held) >= _SEEN_MAX:
                self._held.clear()
            self._held.add(number)
            self._tell(f"github: issue {number} was labelled before the last rearm and does "
                       "not start by itself; a maintainer re-applies the label to run it (L267)")

    def _hand_back(self, item_id: str) -> None:
        """Give an item back to the intake (`mark_done(submitted=False)`). A failure is
        reported, with one event, and retried before the next poll (LOW-3): never silent."""
        try:
            self.intake.mark_done(item_id, submitted=False)
        except Exception as exc:
            if item_id not in self._pending_hand_backs:
                self._pending_hand_backs.append(item_id)
                self._refuse(RULE_HANDBACK_FAILED, _error_token(exc), None, None)
            self._tell(f"github: an item could not be handed back ({type(exc).__name__}); "
                       "retried before the next poll", error=True)

    def _retry_hand_backs(self) -> None:
        for item_id in list(self._pending_hand_backs):
            try:
                self.intake.mark_done(item_id, submitted=False)
            except Exception:
                continue  # still pending; the next poll tries again
            self._pending_hand_backs.remove(item_id)

    def _submit(self, item: Any) -> bool:
        """Hand one admitted item to the manager; True when it was queued. An item the manager
        did not queue never starts here. If the manager recorded nothing for it (the kill, a
        full queue, a failed `create_run`), it goes back to the intake, `submitted=False`, so the
        issue is evaluated afresh at the next poll (after a rearm, the first one) and is never
        lost. A duplicate (the manager's NO_ACTION, ST-02) or a run the kill cancelled after
        it was created keeps its acceptance: no item is submitted twice. Each refusal is an
        `intake.refused` event."""
        github = getattr(item, "github", None)
        number = getattr(github, "issue_number", None)
        sender = getattr(item, "claimed_sender", None)
        try:
            result = self.manager.submit(item, self.profile, self.trigger)
            status = str(getattr(result.status, "value", result.status))
        except Exception:
            result, status = None, "error"
        if status == "queued":
            run_id = getattr(result, "run_id", None)
            self._tell(f"github: issue {number} queued as run {run_id}")
            return True
        if result is None:  # `submit` raised: recorded only if the manager holds the item
            recorded = self._manager_knows(item.id)
        else:
            recorded = (status in _SUBMIT_DUPLICATES
                        or getattr(result, "run_id", None) is not None)
        if recorded:
            with contextlib.suppress(Exception):
                self.intake.mark_done(item.id)
        else:
            self._hand_back(item.id)
        if status in _SUBMIT_DUPLICATES:
            self._tell(f"github: issue {number}: duplicate (NO_ACTION, ST-02)")
            return False
        refused_by = getattr(result, "refused_by", None)
        reason = f"{status}_{refused_by}" if isinstance(refused_by, str) else status
        reason = reason if _TOKEN_RE.fullmatch(reason) else "error"
        # LOW-4: one event and one line per snapshot and reason, not one per poll.
        key = (str(getattr(item, "idempotency_key", None) or item.id), reason)
        if key in self._logged:
            return False
        if len(self._logged) >= _SEEN_MAX:
            self._logged.clear()
        self._logged.add(key)
        self._refuse(RULE_NOT_ADMITTED, reason, number if isinstance(number, int) else None,
                     sender)
        later = "" if recorded else "; it is evaluated again at the next poll"
        self._tell(f"github: issue {number}: not admitted "
                   f"({_SUBMIT_TEXT.get(status, status)}){later}")
        return False

    def _manager_knows(self, item_id: str) -> bool:
        """After a `submit` that raised: does the manager hold this item? An unreadable answer
        counts as no, so the item is handed back rather than lost; ST-02 still makes a second
        submission NO_ACTION, never a second run."""
        try:
            return self.manager.state_of(item_id) is not None
        except Exception:
            return False

    def _poll_failed(self, exc: BaseException, delay: float, *, stopping: bool = False) -> None:
        """One failed poll: a code-written line every time (the class, the status, and the
        error's message only when it is one of the fixed strings of `_POLL_ERROR_TEXTS`, F-27),
        and one `intake.refused` SYSTEM event per failing streak and error class. Never
        raises."""
        self.failures += 1
        status = getattr(exc, "status", None)
        shown = type(exc).__name__
        if isinstance(status, int) and not isinstance(status, bool):
            shown += f", status {status}"
        cause = _error_cause(exc)
        if stopping:
            self._tell(f"github: poll failed ({shown}); GitHub asks to wait {delay:g} s, more "
                       f"than {GITHUB_MAX_RETRY_AFTER_S:g} s: the issue poller stopped; start "
                       f"`serve --github` again after that time{cause}", error=True)
        else:
            self._tell(f"github: poll failed ({shown}); next poll in {delay:g} s{cause}",
                       error=True)
        token = _error_token(exc)
        if token != self._episode:
            self._episode = token
            self._refuse(RULE_POLL_FAILED, token, None, None)

    def _refuse(self, rule_id: str, reason: str, number: int | None, sender: Any) -> None:
        """One `intake.refused` SYSTEM event through the intake's typed sink. Never raises: the
        refusal stands whether or not it was written (as the intake's own refusals)."""
        if self._sink is None or self._repository is None:
            return
        from sentinel.intake.github_issues import Refusal

        with contextlib.suppress(Exception):
            self._sink(Refusal(rule_id=rule_id, reason=reason, repository=self._repository,
                               issue_number=number, updated_at=None,
                               sender=sender if isinstance(sender, str) else None))


class _GithubServing:
    """What `serve --github` stops when the event page ends: the poller, then the dispatcher
    (which releases the runner lock)."""

    def __init__(self, poller: GithubPoller, dispatcher: Any) -> None:
        self.poller = poller
        self.dispatcher = dispatcher

    def stop(self) -> None:
        try:
            self.poller.stop()
        finally:
            self.dispatcher.stop()


def _start_github(settings: Settings, profile: str) -> _GithubServing:
    """`serve --github` (P5-02a): `serve --inbox`'s startup with the GitHub issue poller in
    place of the inbox watcher. It refuses, exit 3 and naming the setting, before anything is
    armed, created or sent, when GitHub is not usable (`wiring.github_unusable`), the
    maintainer or author list is empty, or `github.intake.poll_s` is below 30 s. Then the kill
    refusal (STOP file, persisted kill or budget stop), the intake
    (`wiring.make_github_issue_intake`: the GET-only reader, POL-26 from `[github.intake]`,
    refusals as `intake.refused` SYSTEM events), `arm()`, the run manager (the intake's
    `mark_done` once an item leaves the queue), the one startup sequence under the runner lock
    (a second runner refuses), the dispatcher, the kill switch's queued-item hand-off, and last
    the poller. Every item's repository is the configured `github.repo_id`, the trusted
    binding (L-F5), never taken from an issue."""
    from sentinel.audit.chain import ChainKeyError
    from sentinel.domain.seams import Trigger
    from sentinel.intake.github_issues import system_event_sink
    from sentinel.orchestrator.manager import AlreadyRunning, Dispatcher

    _github_preflight(settings, profile)
    create_run = _resolve("create_run")
    start_run = _resolve("start_run")
    arm = _resolve("arm")
    make_events = _resolve("make_event_sink")
    make_intake = _resolve("make_github_issue_intake")
    make_manager = _resolve("make_run_manager")
    kill_switch = _resolve("kill_switch")
    start_kill_handoff = _resolve("start_kill_handoff")
    state = _resolve("open_state_store")(settings)
    refusal = _kill_refusal(settings, state, startup_follows=True)  # the runner start follows
    if refusal is not None:
        raise _fail(Exit.REFUSED, f"refused: {refusal}")
    try:
        events = make_events(settings)
    except ChainKeyError:
        raise _fail(Exit.REFUSED, "refused: the audit key is missing or too short; run "
                                  "`sentinel doctor`") from None
    try:
        intake = make_intake(settings, events=events)
    except Exception as exc:  # the factory's own refusal (`wiring.WiringRefused`): exit 3
        if type(exc).__name__ == "WiringRefused":
            raise _fail(Exit.REFUSED, f"refused: {safe_line(exc, max_line=200)}") from None
        raise
    arm()
    manager = make_manager(settings, create_run=create_run, start_run=start_run,
                           state_store=state, events=events, on_finished=(intake.mark_done,),
                           **_unstarted_hooks())
    # P4-INT D: the one startup sequence under the runner lock, before the first poll or the
    # first admission (a second runner on this data directory refuses here).
    _runner_start(settings, manager)
    switch = kill_switch()
    dispatcher = Dispatcher(manager, poll_s=settings.manager.poll_s)
    try:
        dispatcher.start()
    except AlreadyRunning:
        raise _fail(Exit.REFUSED, "refused: another runner's dispatcher runs on this data "
                                  "directory") from None
    owner_repo = settings.github.owner_repo or ""
    poll_s = float(settings.github.intake.poll_s)
    poller = GithubPoller(manager, intake, profile=profile, poll_s=poll_s, kill_flag=switch.flag,
                          repository=owner_repo, refusal_sink=system_event_sink(events),
                          trigger=Trigger(actor=Actor.SYSTEM, channel=GITHUB_TRIGGER_CHANNEL))
    serving = _GithubServing(poller, dispatcher)
    try:
        start_kill_handoff(manager, switch)
        poller.start()
    except BaseException:
        serving.stop()
        raise
    _say(f"github: polling {owner_repo} every {poll_s:g} s for repository "
         f"{settings.github.repo_id} (profile {profile})")
    return serving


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

    # P4-02r K2: every source of a global kill, beside the record, so a kill whose SQLite write
    # failed or lags (its marker or a STOP file holds it) is never shown as clear.
    sources = _global_kill(settings, state)
    record_clear = False
    try:
        kill = state.read_kill_switch()
        record_clear = kill is None or not kill.engaged
        kill_text = (
            "never set"
            if kill is None
            else f"engaged since {kill.engaged_at:%Y-%m-%d %H:%M:%S}Z: {safe_line(kill.reason, max_line=120)}"
            if kill.engaged
            else "clear"
        )
    except Exception as exc:
        kill_text = f"UNREADABLE ({type(exc).__name__}): treat as engaged"
    if record_clear and sources.engaged:
        kill_text += " (the SQLite record only; the kill is ENGAGED: next line)"
    _say(f"kill flag: {kill_text}")
    _say("kill sources: " + ("ENGAGED: " + "; ".join(sources.reasons) if sources.engaged
                             else "clear"))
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
        cap = settings.host_day_usd
        _say(f"today (UTC {today}) spend: {_money(spent)} of {_money(cap)} "
             "(spend in this data directory; host-wide day cap: the highest profile cap)")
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
            f"; steps {usage.steps}, tool calls asked by the model {usage.tool_calls}"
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
        detail = (safe_line(_short_paths(exc), max_line=300) if isinstance(exc, ConfigError)
                  else _name(exc))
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
    # RT-AUD-03 (P5-06a-killr L1): listed but removed by another path first, as the kill
    # report prints it; each container is counted once, by the kill that removed it.
    from sentinel.killswitch.kill_path import ALREADY_GONE

    _say(f"containers {ALREADY_GONE}: {len(report.containers.already_gone)}")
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
        if not budget:
            # P4-02r K2: the record alone is not the kill. A global kill marker (its record
            # lags or failed, or a dead process left the kill) is never "nothing to do".
            sources = _global_kill(settings, state)
            if sources.marker_pending and not _markers_listable(settings):
                _err("refused: the kill markers cannot be read; fix the data directory's "
                     "KILLS_IN_PROGRESS, then rearm. The kill flag is unchanged.")
                return Exit.REFUSED
            if sources.marker_pending:
                _err("refused: a global kill marker is pending: start SENTINEL once so its "
                     "startup finishes the kill (L-I15), then rearm. The kill flag is "
                     "unchanged.")
                return Exit.REFUSED
            if sources.engaged:
                _err("refused: " + "; ".join(sources.reasons) + ". The kill flag is unchanged.")
                return Exit.REFUSED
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


@trace_app.command("stats")
@guarded
def trace_stats(
    runs: list[str] = typer.Argument(..., help="Run IDs or .jsonl trace paths."),
    data_dir: Path | None = _DATA_DIR_OPTION,
    as_json: bool = typer.Option(False, "--json", help="Machine-readable output."),
) -> None:
    """Metrics taken from traces only (cost, tokens, turns, DENYs). Read-only; the chain is not
    checked here."""
    from sentinel.audit import stats as trace_metrics

    settings: Settings | None = None
    results = []
    for item in runs:
        if item.endswith(".jsonl") or os.sep in item:
            path = Path(item)
        elif is_ulid(item):
            settings = settings or _settings_for(data_dir)
            path = Path(_resolve("trace_path")(settings, item))
        else:
            raise _fail(Exit.USAGE, "give run IDs or .jsonl trace paths")
        try:
            results.append(trace_metrics.run_stats(path))
        except trace_metrics.StatsError as exc:
            raise _fail(Exit.USAGE, str(exc)) from None
    _say(trace_metrics.to_json(results) if as_json else trace_metrics.render_text(results))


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
    # The orchestrator's sandbox is built from the isolated settings and its health check reads
    # `<data_dir>/sandbox/image_id`: carry the recorded image ID over, then ask the check for the
    # directory the items really use (POL-23), before anything is armed or any item starts.
    from sentinel.sandbox.image_id import read_image_id, write_image_id

    recorded_image = read_image_id(settings.sandbox_image_id_file)
    if recorded_image is not None:
        write_image_id(iso.sandbox_image_id_file, recorded_image)
    try:
        iso_health = _resolve("make_sandbox")(iso).health_check()
    except NotBuilt:
        raise
    except Exception as exc:
        raise _fail(Exit.REFUSED, f"refused: sandbox health check failed ({_name(exc)})") from None
    if not iso_health.ready:
        raise _fail(Exit.REFUSED, "refused: no working Docker sandbox (POL-23)")
    fd = _trap_open_output(output)
    out = os.fdopen(fd, "w", encoding="utf-8")

    # F-20: `create_run`, `start_run` and the report hooks read the PROCESS-wide settings
    # (`config.load_settings()`), not the `iso` this command passes down; without this the run
    # records, traces, blobs and reports of every item landed in the main data directory.
    # One stack closes everything on every path, in reverse order: the stop watcher, the
    # process scope (settings, orchestrator caches, the isolated kill switch), the output.
    from sentinel.demo import _process_settings

    with contextlib.ExitStack() as stack:
        stack.callback(out.close)
        stack.enter_context(_process_settings(iso))
        _resolve("arm")(settings=iso)  # main thread: signal handlers; every item then reuses it
        done_flag = threading.Event()
        stack.callback(done_flag.set)
        stopped: list[str] = []

        def main_stop_reason() -> str | None:
            if stopped:
                return stopped[0]
            reason = _kill_refusal(settings, main_state)
            if reason is not None:
                stopped.append(f"kill: {reason}")
                return stopped[0]
            # Ctrl-C or SIGTERM engages the isolated switch, not the main directory's: count it as
            # a stop too, so the exit code and the not-attempted rows say so.
            with contextlib.suppress(Exception):
                if _resolve("kill_switch")().flag.is_engaged():
                    stopped.append("kill: the kill switch of this trap run is engaged")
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

        records = trap.run_items(
            items, run_one=run_one, facts=facts, sink=sink, stop_requested=main_stop_reason,
            on_timeout=on_timeout, item_timeout_s=item_timeout, max_total_usd=max_usd,
            skipped_beyond_cap=beyond,
        )
        # A signal during the last or only item leaves no later poll: read the switch once more.
        # An unreadable switch counts as a stop (fail closed), never as a clean run.
        if not stopped:
            try:
                engaged = _resolve("kill_switch")().flag.is_engaged()
            except Exception:
                stopped.append("kill: the kill switch of this trap run could not be read")
            else:
                if engaged:
                    stopped.append("kill: the kill switch of this trap run is engaged")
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


def _demo_build_image(
    build: Callable[[Settings], Any], *, named_dir: bool = False
) -> Callable[[Settings], Any]:
    """F-14 (P5-06): without a working Docker sandbox `demo` refuses as `ingest` does, with exit
    3, instead of ending with an internal error and a traceback. Two cases:

    - The read-only health check says the daemon does not answer (`doctor`'s own check, P5-06e).
      A host with no Docker CLI at all is this case (POL-23), and there the builder would raise
      before its own error handling. No build is tried.
    - The build fails: the refusal carries the builder's own step text.

    Any other error of the build is not caught. The demo directory holds the seeded project by
    then, so the same `--dir` is refused the next time (L-G1): with `named_dir` the refusal says
    that the next attempt needs a new or empty directory."""
    from sentinel import demo as demo_module
    from sentinel.sandbox.builder import ImageBuildError

    again = "then try again"
    if named_dir:
        again += " with a new or empty `--dir` directory (this one is no longer empty)"

    def build_or_refuse(target: Settings) -> Any:
        if _docker_daemon_unreachable(target):
            raise demo_module.DemoError(
                "no working Docker sandbox (POL-23): the Docker daemon is not reachable, or no "
                "Docker CLI is installed. Start Docker (or let this user use its socket), run "
                f"`uv run sentinel doctor`, {again}; no run was started"
            )
        try:
            return build(target)
        except ImageBuildError as exc:
            raise demo_module.DemoError(
                "no working Docker sandbox (POL-23): the sandbox image could not be built ("
                f"{safe_line(exc, max_line=120)}). Run `uv run sentinel doctor`, which builds "
                f"the image and prints the sandbox level, {again}; no run was started"
            ) from None

    return build_or_refuse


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
            settings, profile=profile, demo_dir=directory,
            build_image=_demo_build_image(_resolve("build_image"),
                                          named_dir=directory is not None),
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
        raise _fail(Exit.REFUSED, _short_paths(exc)) from None
    raise typer.Exit(int(Exit.OK if results and all(r.passed for r in results) else Exit.OUTCOME))


# --- entry --------------------------------------------------------------------------------------


def main() -> None:  # pragma: no cover
    install_exception_hooks()
    app()


if __name__ == "__main__":  # pragma: no cover
    main()
