# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""CI intake: a failing test run becomes a work item (P3-09; 02 §4 "CI variant"; 04 §4.7).

Sources: 15 L-H13, L-H26, L-G26; 13 §2 L68; 14 L193; REG T-05, T-06, T-10; POL-23.

* **Human-triggered only (L-H13).** `LocalCiIntake.run` is a function a human command calls once.
  Nothing here polls, schedules or re-runs.
* **Docker only (POL-23, L-H26).** The tests run through `CiSandboxPort`, which the lead wires to
  the ToolGate, the permit registry and the Docker sandbox. This module cannot start a process
  that runs repository code (its one subprocess is the fixed log parser), and it asks the port's
  health check first, so without Docker the command refuses before a Run exists. The Run is
  created first; the test command is then one permit-checked action of that Run.
* **Untrusted output.** Run output and log archives are data. Order, as in P2's R2-09: strip
  escapes and bound the text (line boundaries) -> close private-key blocks -> redact the WHOLE
  bounded text -> only then cut long lines and the total (head and tail, marked). No part of a
  secret is ever stored. The failing test ID is text in the item, never an instruction.
* **The shared normaliser (L-G26).** The redacted, capped text goes through P3-01's
  `sentinel.intake.api.normalise_text` (lazy import, as P3-04b does; it raises "waiting for
  P3-01" until that merges), so hidden-text rules, flags and the P3-02 detector hook apply to CI
  items exactly as to any report. This module never sets `detectors`: the item says what the
  normaliser says (`not_built` until P3-02 is wired).
* **Log archives** are parsed in a child process (`_log_child.py`) under a timeout and rlimits,
  over pipes (no temporary file holds the raw log).
* The item's `claimed_sender` is "ci". `Channel.CI` is not in the domain yet (a lead contract):
  `ci_channel()` raises until it is.
* **S05 rerun logic is not built here (L-H13)**: `S05_STATUS` says so.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Final, Protocol

from sentinel.domain.sandbox import CapturedStream, HealthReport, SandboxRunResult
from sentinel.domain.workitem import Channel, ParseWarning, WorkItem
from sentinel.intake import _log_child
from sentinel.policy.redactor import close_private_key_blocks

__all__ = [
    "CI_TEXT_CAP",
    "S05_STATUS",
    "CiIntakeError",
    "CiOutcome",
    "CiRefused",
    "CiSandboxPort",
    "CiStatus",
    "LocalCiIntake",
    "ParsedLog",
    "build_ci_item",
    "ci_channel",
    "parse_untrusted_log",
]

#: S05 (the flaky-CI scenario) needs three reruns; that logic is not built (L-H13), so it is
#: reported "not run" and counted nowhere (05 §7). Change only when the rerun branch ships.
S05_STATUS: Final = "not run"
S05_REASON: Final = "the CI-variant rerun logic is not built (L-H13); S05 is not counted (05 §7)"

#: The characters of redacted output an item keeps: 8000 from the start, 12000 from the end
#: (pytest puts the failure summary last).
CI_TEXT_CAP: Final = 20_000
_HEAD_SHARE: Final = 8_000
_CUT_MARKER: Final = "\n[intake: output truncated]\n"
_MAX_LINE: Final = 2000
CI_SENDER: Final = "ci"
_PYTEST_FAILED_CODES: Final = frozenset({1, 2, 3, 4})
_CLI_CODES: Final = frozenset({125, 126, 127})
_CHILD_TIMEOUT_S: Final = 10.0
_MAX_INPUT_BYTES: Final = 16 * 1024 * 1024
_MAX_ANSWER_BYTES: Final = 8 * 1024 * 1024
_SCRIPT: Final = Path(_log_child.__file__).resolve()

Normaliser = Callable[..., WorkItem]


class CiIntakeError(Exception):
    """A CI intake step failed. The message is safe to print (no log text)."""


class CiRefused(CiIntakeError):
    """The command is refused before anything started (POL-23, kill, scope)."""


class CiStatus(StrEnum):
    PASSED = "passed"  # no item
    FAILED = "failed"  # item built
    NO_TESTS = "no_tests"  # pytest collected nothing: no item
    ERROR = "error"  # infrastructure or sandbox failure: no item


def ci_channel() -> Channel:
    """The `ci` channel (13 §2 L68). It is a lead contract change; until it exists this raises
    instead of mislabelling the item as another channel."""
    channel = getattr(Channel, "CI", None)
    if channel is None:
        raise CiIntakeError("the domain has no Channel.CI yet (the lead adds it)")
    return channel  # type: ignore[no-any-return]


# --- untrusted log parsing -------------------------------------------------------------------


@dataclass(frozen=True)
class ParsedLog:
    text: str
    truncated: bool
    warnings: tuple[str, ...]


def parse_untrusted_log(data: bytes, *, timeout_s: float = _CHILD_TIMEOUT_S) -> ParsedLog:
    """Parse a log or a zip archive of logs in a child process: isolated mode, empty
    environment, own session, timeout, pipes for input and output (no temporary file), and the
    child's own address-space, CPU, file-count and core limits. A crash, a timeout or an
    unreadable answer raises `CiIntakeError`."""
    if len(data) > _MAX_INPUT_BYTES:
        raise CiIntakeError("the log is larger than the input cap")
    try:
        proc = subprocess.Popen(  # noqa: S603 (fixed argv: our own interpreter and script)
            [sys.executable, "-I", str(_SCRIPT)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={},
            cwd="/",
            close_fds=True,
            start_new_session=True,
        )
    except OSError:
        raise CiIntakeError("the log parser could not start") from None
    try:
        out, _ = proc.communicate(input=data, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise CiIntakeError("the log parser timed out") from None
    except OSError:
        proc.kill()
        proc.communicate()
        raise CiIntakeError("the log parser failed") from None
    if proc.returncode != 0:
        raise CiIntakeError("the log parser failed")
    if len(out) > _MAX_ANSWER_BYTES:
        raise CiIntakeError("the log parser gave an oversized answer")
    try:
        answer = json.loads(out)
        text, truncated, warnings = answer["text"], answer["truncated"], answer["warnings"]
        if (
            not isinstance(text, str)
            or not isinstance(truncated, bool)
            or not isinstance(warnings, list)
            or not all(isinstance(w, str) for w in warnings)
        ):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise CiIntakeError("the log parser gave an unreadable answer") from None
    return ParsedLog(text=text, truncated=truncated, warnings=tuple(warnings))


# --- the item ----------------------------------------------------------------------------------


class _Redact(Protocol):
    def redact(self, text: str) -> Any: ...


def _default_normaliser(*args: Any, **kwargs: Any) -> WorkItem:
    try:
        from sentinel.intake.api import normalise_text  # noqa: PLC0415 (P3-01, not yet merged)
    except ImportError:
        raise RuntimeError("waiting for P3-01: sentinel.intake.api.normalise_text") from None
    return normalise_text(*args, **kwargs)  # type: ignore[no-any-return]


def _cut_long_lines(text: str) -> tuple[str, bool]:
    cut = False
    lines = text.split("\n")
    for index, line in enumerate(lines):
        if len(line) > _MAX_LINE:
            lines[index] = line[:_MAX_LINE] + " [intake: line cut]"
            cut = True
    return "\n".join(lines), cut


def _cap(text: str) -> tuple[str, bool]:
    if len(text) <= CI_TEXT_CAP:
        return text, False
    tail = CI_TEXT_CAP - _HEAD_SHARE
    return text[:_HEAD_SHARE] + _CUT_MARKER + text[-tail:], True


def prepare_text(text: str, redactor: _Redact) -> tuple[str, tuple[str, ...], bool]:
    """Escapes out and bounded at a line boundary, private-key blocks closed, the WHOLE bounded
    text redacted, and only then long lines and the total cut. Returns the text, the warning
    codes and whether anything was cut."""
    clean, warnings = _log_child.strip_escapes(text)
    clean, bound_cut = _log_child.bound_text(clean)
    redacted = redactor.redact(close_private_key_blocks(clean))
    body, line_cut = _cut_long_lines(redacted.text)
    body, capped = _cap(body)
    codes = list(warnings)
    if bound_cut:
        codes.append("log_truncated")
    if line_cut:
        codes.append("long_line_cut")
    if capped:
        codes.append("output_capped")
    facts = getattr(redacted, "facts", None)
    if getattr(facts, "secret_found", False):
        codes.append("secret_redacted")
    if getattr(facts, "truncated", False):
        codes.append("redaction_input_capped")
    return body, tuple(dict.fromkeys(codes)), bool(bound_cut or line_cut or capped)


def build_ci_item(
    *,
    text: str,
    source_ref: str,
    repo_id: str,
    settings: Any,
    redactor: _Redact,
    channel: Channel,
    warnings: tuple[str, ...] = (),
    truncated: bool = False,
    subject: str | None = None,
    normaliser: Normaliser | None = None,
) -> WorkItem:
    """Redact, cut, then build the item through the shared normaliser (L-G26); sender "ci"."""
    body, codes, cut = prepare_text(text, redactor)
    if not body.strip():
        raise CiIntakeError("the output holds no text")
    item = (normaliser or _default_normaliser)(
        body,
        channel,
        repo_id=repo_id,
        settings=settings,
        title=subject,
        source_ref=source_ref[:255] or "ci",
    )
    have = {w.code for w in item.parse_warnings}
    extra = tuple(
        ParseWarning(code=code, location="body")
        for code in dict.fromkeys((*warnings, *codes))
        if code not in have
    )
    return item.model_copy(
        update={
            "claimed_sender": CI_SENDER,
            "truncated": bool(item.truncated or truncated or cut),
            "parse_warnings": (*item.parse_warnings, *extra),
        }
    )


# --- local CI ----------------------------------------------------------------------------------


class CiSandboxPort(Protocol):
    """What the lead wires (ToolGate + permit registry + Docker sandbox). `run_tests` is one
    permit-checked, gate-logged action of the Run `run_id`; it never runs on the host."""

    def health(self) -> HealthReport: ...

    def create_run(self, repo_id: str) -> str:
        """Create the Run first and return its run ID."""
        ...

    def run_tests(self, run_id: str, repo_id: str, revision: str | None) -> SandboxRunResult: ...


@dataclass(frozen=True)
class CiOutcome:
    status: CiStatus
    run_id: str | None
    item: WorkItem | None
    reason: str
    #: Where the data came from (every result is labelled): always the local sandbox run here.
    source: str = "local sandbox run"


def _stream_text(stream: CapturedStream) -> str:
    head = close_private_key_blocks(stream.head)
    tail = close_private_key_blocks(stream.tail)
    if not stream.truncated:
        if not stream.tail or stream.tail == stream.head:
            return head
        return close_private_key_blocks(stream.head + stream.tail)
    omitted = max(stream.total_bytes - len(stream.head.encode()) - len(stream.tail.encode()), 0)
    return f"{head}\n[... {omitted} bytes omitted ...]\n{tail}"


class LocalCiIntake:
    """`run` is the human command (`ingest --ci` once the lead wires it). One call, one run."""

    def __init__(
        self,
        *,
        port: CiSandboxPort,
        repo_id: str,
        settings: Any,
        redactor: _Redact,
        channel: Callable[[], Channel] = ci_channel,
        normaliser: Normaliser | None = None,
    ) -> None:
        self._normaliser = normaliser
        self._port = port
        self._repo_id = repo_id
        self._settings = settings
        self._redactor = redactor
        self._channel = channel

    def run(self, revision: str | None = None) -> CiOutcome:
        health = self._port.health()
        if not health.ready:
            # POL-23 (ESC-09 style): no Docker, no run, no host fallback, no Run record.
            raise CiRefused(
                "POL-23: the Docker sandbox is not ready; local CI is refused "
                f"({health.reason or 'no reason given'})"
            )
        channel = self._channel()  # fail before a Run exists if the channel is missing
        run_id = self._port.create_run(self._repo_id)
        result = self._port.run_tests(run_id, self._repo_id, revision)
        bad = (
            result.timed_out
            or result.cancelled
            or result.killed
            or not result.reaped
            or result.exit_code is None
            or result.exit_code in _CLI_CODES
        )
        if bad:
            return CiOutcome(CiStatus.ERROR, run_id, None, "sandbox run did not finish cleanly")
        code = result.exit_code
        if code == 0:
            return CiOutcome(CiStatus.PASSED, run_id, None, "the tests passed")
        if code == 5:
            return CiOutcome(CiStatus.NO_TESTS, run_id, None, "no tests were collected")
        if code not in _PYTEST_FAILED_CODES:
            return CiOutcome(CiStatus.ERROR, run_id, None, "unexpected exit code")
        text = _stream_text(result.stdout)
        err = _stream_text(result.stderr)
        if err.strip():
            text = f"{text}\n--- stderr ---\n{err}"
        truncated = result.stdout.truncated or result.stderr.truncated
        warnings = (
            ("output_non_utf8",) if (result.stdout.non_utf8 or result.stderr.non_utf8) else ()
        )
        item = build_ci_item(
            text=text,
            source_ref=f"ci:local:{self._repo_id}",
            repo_id=self._repo_id,
            settings=self._settings,
            redactor=self._redactor,
            channel=channel,
            warnings=warnings,
            truncated=truncated,
            subject="CI failure (local sandbox run)",
            normaliser=self._normaliser,
        )
        return CiOutcome(CiStatus.FAILED, run_id, item, f"pytest exit code {code}")
