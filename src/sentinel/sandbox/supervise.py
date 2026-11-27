# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Supervision of one attached container run: deadline, stop checks, bounded output (P2-05a).

Sources: 03 §3.2 "Races", §8 Supervision; 04 §8 (the heartbeat loop never blocks); REG T-19,
T-23; 05 §4 rows 6 and 11; 14 L128.

The supervisor reads stdout and stderr incrementally on two reader threads into bounded
captures, and polls the process, the stop condition (kill flag or cancellation token) and the
deadline. On a stop or a timeout it calls the run's label kill; it never kills by name or by
process group outside its own Docker CLI process. Every wait is bounded.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import IO

from sentinel.domain.sandbox import CapturedStream
from sentinel.sandbox.capture import StreamCapture
from sentinel.sandbox.collaborators import AttachedProcess

__all__ = ["SupervisionOutcome", "supervise"]

_CHUNK = 64 * 1024
_POLL_SECONDS = 0.05


@dataclass(frozen=True)
class SupervisionOutcome:
    """Facts about one attached run. `exit_code` is the CLI's exit code, which is the
    container's when the command ended on its own; None when this supervisor killed it.
    `killed` means the command did not end on its own: this supervisor killed it (timeout or
    stop), or a signal ended it (exit code 128 or more, or negative: a kill by label from
    outside, the OOM killer). Its exit code is then never reported (P2-12b R1b-05)."""

    exit_code: int | None
    timed_out: bool
    cancelled: bool
    killed: bool
    #: False when the Docker CLI process itself had to be killed after the grace period.
    cli_exited: bool
    stdout: CapturedStream
    stderr: CapturedStream


def _reader(stream: IO[bytes], capture: StreamCapture) -> None:
    read = getattr(stream, "read1", None) or stream.read
    try:
        while True:
            chunk = read(_CHUNK)
            if not chunk:
                return
            capture.feed(chunk)
    except (OSError, ValueError):
        return  # the pipe was closed under us: the capture keeps what arrived


def _wait(process: AttachedProcess, timeout: float) -> int | None:
    """The exit code, or None when the process still runs after `timeout` (P2-05b's process
    returns None; a `subprocess.Popen` raises TimeoutExpired)."""
    try:
        return process.wait(timeout=timeout)
    except Exception:
        return None


def supervise(
    process: AttachedProcess,
    *,
    timeout_s: float,
    head_bytes: int,
    tail_bytes: int,
    should_stop: Callable[[], bool],
    wait_for_stop: Callable[[float], object],
    kill: Callable[[], object],
    exit_grace_s: float,
) -> SupervisionOutcome:
    """Supervise until the process exits, the stop condition holds or the deadline passes.

    `kill` must stop the run's containers by label (03 §8 Supervision: timeout → kill by
    label); any exception it raises is swallowed here, because the caller confirms reaping
    afterwards and records "unreaped" when it cannot (L119)."""
    out = StreamCapture(head_bytes, tail_bytes)
    err = StreamCapture(head_bytes, tail_bytes)
    readers = [
        threading.Thread(target=_reader, args=(process.stdout, out), daemon=True),
        threading.Thread(target=_reader, args=(process.stderr, err), daemon=True),
    ]
    for reader in readers:
        reader.start()

    deadline = time.monotonic() + timeout_s
    timed_out = cancelled = False
    returncode = process.poll()
    while returncode is None:
        if should_stop():
            cancelled = True
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            timed_out = True
            break
        wait_for_stop(min(_POLL_SECONDS, remaining))
        returncode = process.poll()

    killed = returncode is None
    if not killed and (returncode < 0 or returncode >= 128):
        # Ended by a signal: killed by label from outside, by the OOM killer or by the CLI's
        # backstop. Never a result of the command (P2-12b R1b-05).
        killed = True
    if returncode is not None and should_stop():
        # The command ended while a stop was requested, for example because the kill thread or
        # `sentinel stop` killed it by label first: a cancelled command, whatever its exit code.
        cancelled = True
    cli_exited = True
    if returncode is None:
        try:
            kill()
        except Exception:  # reaping is confirmed by the caller
            pass
        if _wait(process, exit_grace_s) is None:
            cli_exited = False
            process.kill()  # our own Docker CLI process, never anything else
            _wait(process, exit_grace_s)
    for reader in readers:
        reader.join(timeout=exit_grace_s)
    close = getattr(process, "close", None)
    if close is not None:
        close()  # reap the CLI process and close its pipes
    return SupervisionOutcome(
        exit_code=None if killed else returncode,  # a killed command has no result
        timed_out=timed_out,
        cancelled=cancelled,
        killed=killed,
        cli_exited=cli_exited,
        stdout=out.result(),
        stderr=err.result(),
    )
