# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""CI intake: a failing test run becomes a work item (P3-09; 02 §4 "CI variant"; 04 §4.7).

Sources: 15 L-H13, L-H26; 13 §2 L68; 14 L193; REG T-05, T-06, T-10; POL-23.

* **Human-triggered only (L-H13).** `LocalCiIntake.run` is a function a human command calls once.
  Nothing here polls, schedules or re-runs.
* **Docker only (POL-23, L-H26).** The tests run through `CiSandboxPort`, which the lead wires to
  the ToolGate, the permit registry and the Docker sandbox. This module cannot start a process
  that runs repository code (its one subprocess is the fixed log parser), and it asks the port's health
  check first, so without Docker the command refuses before a Run exists. The Run is created
  first; the test command is then one permit-checked action of that Run.
* **Untrusted output.** Run output and log archives are data. Everything passes, in this order:
  sanitise (ANSI, control characters, long lines), redact (the P2-06c redactor, on the whole
  text so a secret is never cut in half), cap (head and tail, truncation marked). The raw store
  holds the redacted, capped text and never the original bytes. The failing test ID is text in
  the item, never an instruction.
* **Log archives** are parsed in a child process (`_log_child.py`) under a timeout and rlimits.
* The item's `claimed_sender` is "ci". `Channel.CI` is not in the domain yet (a lead contract):
  `ci_channel()` raises until it is, and the builder takes the channel as an argument.
* **S05 rerun logic is not built here (L-H13)**: `S05_STATUS` says so.
"""

from __future__ import annotations

import hashlib
import json
import resource
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Final, Protocol

from sentinel.domain.common import new_ulid, utc_now
from sentinel.domain.sandbox import CapturedStream, HealthReport, SandboxRunResult
from sentinel.domain.workitem import (
    CanonicalTextRef,
    Channel,
    CharRange,
    DetectorStatus,
    ParseWarning,
    Segment,
    SegmentKind,
    WorkItem,
)
from sentinel.intake import _log_child
from sentinel.intake.text import _store, normalise_text, split_segments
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

#: The characters of captured output an item keeps: 8000 from the start, 12000 from the end
#: (pytest puts the failure summary last).
CI_TEXT_CAP: Final = 20_000
_HEAD_SHARE: Final = 8_000
_CUT_MARKER: Final = "\n[intake: output truncated]\n"
CI_SENDER: Final = "ci"
_PYTEST_FAILED_CODES: Final = frozenset({1, 2, 3, 4})
_CLI_CODES: Final = frozenset({125, 126, 127})
_CHILD_TIMEOUT_S: Final = 10.0
_CHILD_AS_BYTES: Final = 1024 * 1024 * 1024
_CHILD_OUT_BYTES: Final = 1024 * 1024
_SCRIPT: Final = Path(_log_child.__file__).resolve()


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


def _limits() -> None:  # pragma: no cover - runs in the forked child
    resource.setrlimit(resource.RLIMIT_AS, (_CHILD_AS_BYTES, _CHILD_AS_BYTES))
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    resource.setrlimit(resource.RLIMIT_FSIZE, (_CHILD_OUT_BYTES, _CHILD_OUT_BYTES))
    resource.setrlimit(resource.RLIMIT_NOFILE, (16, 16))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def parse_untrusted_log(data: bytes, *, timeout_s: float = _CHILD_TIMEOUT_S) -> ParsedLog:
    """Parse a log or a zip archive of logs in a child process: isolated mode, empty
    environment, no network use, timeout, address-space, CPU, output-size and file-count
    limits. A crash, a timeout or an unreadable answer raises `CiIntakeError`."""
    with tempfile.TemporaryFile() as stdin, tempfile.TemporaryFile() as stdout:
        stdin.write(data)
        stdin.seek(0)
        try:
            proc = subprocess.run(  # noqa: S603 (fixed argv: our own interpreter and script)
                [sys.executable, "-I", str(_SCRIPT)],
                stdin=stdin,
                stdout=stdout,
                stderr=subprocess.DEVNULL,
                env={},
                cwd="/",
                timeout=timeout_s,
                preexec_fn=_limits,  # noqa: PLW1509
                close_fds=True,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise CiIntakeError("the log parser timed out") from None
        except OSError:
            raise CiIntakeError("the log parser could not start") from None
        if proc.returncode != 0:
            raise CiIntakeError("the log parser failed")
        stdout.seek(0)
        raw = stdout.read(_CHILD_OUT_BYTES + 1)
    try:
        answer = json.loads(raw)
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


def _cap(text: str) -> tuple[str, bool]:
    if len(text) <= CI_TEXT_CAP:
        return text, False
    tail = CI_TEXT_CAP - _HEAD_SHARE
    return text[:_HEAD_SHARE] + _CUT_MARKER + text[-tail:], True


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
) -> WorkItem:
    """Sanitise, redact, cap, store and wrap `text` as a work item (sender "ci")."""
    clean, more = _log_child.sanitise_log_text(text)
    # Redact the whole text first, then cut: a secret is never split by the cap.
    redacted = redactor.redact(close_private_key_blocks(clean))
    body, cut = _cap(redacted.text)
    canonical, norm_warnings = normalise_text(body.encode("utf-8"))
    all_warnings = list(dict.fromkeys((*warnings, *more)))
    if cut:
        all_warnings.append("output_capped")
    if getattr(getattr(redacted, "facts", None), "secret_found", False):
        all_warnings.append("secret_redacted")
    caps = settings.intake
    spans = split_segments(canonical, max_segment_chars=caps.max_segment_chars)
    if not spans:
        raise CiIntakeError("the output holds no text")
    if len(spans) > caps.max_segments:
        keep_head = caps.max_segments // 2
        spans = spans[:keep_head] + spans[-(caps.max_segments - keep_head) :]
        all_warnings.append("segments_cut")
    stored = canonical.encode("utf-8")
    content_hash = hashlib.sha256(stored).hexdigest()
    canonical_hash = content_hash
    raw_dir = Path(settings.data_dir) / "raw"
    raw_file = _store(raw_dir, content_hash, stored)
    canonical_file = _store(raw_dir, f"{content_hash}.canonical.txt", stored)
    segments = tuple(
        Segment(
            id=f"s{index}",
            kind=SegmentKind.VISIBLE,
            location="body",
            range=CharRange(start=start, end=end),
            text=canonical[start:end],
        )
        for index, (start, end) in enumerate(spans, start=1)
    )
    return WorkItem(
        id=new_ulid(),
        channel=channel,
        source_ref=source_ref[:255] or "ci",
        received_at=utc_now(),
        content_hash=content_hash,
        idempotency_key=hashlib.sha256(stored + b"\x00" + channel.value.encode()).hexdigest(),
        claimed_sender=CI_SENDER,
        subject=subject,
        canonical_text=CanonicalTextRef(
            path=str(canonical_file), sha256=canonical_hash, length_chars=len(canonical)
        ),
        segments=segments,
        parse_warnings=(
            *norm_warnings,
            *(ParseWarning(code=w, location="body") for w in dict.fromkeys(all_warnings)),
        ),
        detectors=DetectorStatus.NOT_BUILT,
        repo_id=repo_id,
        raw_path=str(raw_file),
        truncated=truncated or cut,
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
    ) -> None:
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
        )
        return CiOutcome(CiStatus.FAILED, run_id, item, f"pytest exit code {code}")
