# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Run the parse child (03 §3.2; 04 §4.7; REG T-06, T-07; 15 L-G6, L-G26, L-G27).

The child is a fresh interpreter (`-I -B`), with an empty environment, an empty temporary
working directory and its own session (`KILLABLE_POPEN_KWARGS`), registered with the kill
registry while it runs. The parent feeds the bytes through a pipe and reads at most a capped
answer, by polling with a wall-clock deadline (never a blocking join). A timeout, crash,
signal or oversize answer is a warning code, never an exception. `KillEngaged` is the one
exception that propagates: a kill must stop intake.

No `preexec_fn` (the daemon has threads); the child sets its own `setrlimit` limits.
"""

from __future__ import annotations

import contextlib
import json
import os
import selectors
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from typing import Any

from sentinel.intake.limits import IntakeLimits
from sentinel.killswitch.children import KILLABLE_POPEN_KWARGS, ProcessGroupRegistry, parse_children

__all__ = ["ChildOutcome", "run_child"]

#: Tests replace this with a slow fake child (K10).
CHILD_ARGV: list[str] = [sys.executable, "-I", "-B", "-m", "sentinel.intake.child"]
_POLL_S = 0.05


@dataclass(frozen=True, slots=True)
class ChildOutcome:
    result: dict[str, Any] | None
    #: A warning code when the child produced no usable answer.
    failure: str | None = None


def _kill_group(process: subprocess.Popen[bytes]) -> None:
    # The leader is not yet reaped here, so its PID (the group ID) cannot have been reused.
    if process.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)


def run_child(
    request: dict[str, Any],
    payload: bytes,
    limits: IntakeLimits,
    *,
    registry: ProcessGroupRegistry | None = None,
) -> ChildOutcome:
    registry = registry or parse_children()
    header = json.dumps({**request, "limits": limits.to_dict()}, ensure_ascii=True).encode("ascii")
    pending = memoryview(header + b"\n" + payload)
    out = bytearray()
    deadline = time.monotonic() + limits.child_timeout_s
    failure: str | None = None
    with tempfile.TemporaryDirectory(prefix="sentinel-parse-") as workdir:
        process = subprocess.Popen(  # noqa: S603 (fixed argv, no shell, no input in argv)
            CHILD_ARGV,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={},
            cwd=workdir,
            close_fds=True,
            **KILLABLE_POPEN_KWARGS,
        )
        assert process.stdin is not None and process.stdout is not None  # noqa: S101
        stdin_fd = process.stdin.fileno()
        stdout_fd = process.stdout.fileno()
        os.set_blocking(stdin_fd, False)
        os.set_blocking(stdout_fd, False)
        selector = selectors.DefaultSelector()
        try:
            with registry.track(process, "intake parse child"):
                try:
                    selector.register(stdout_fd, selectors.EVENT_READ)
                    if pending:
                        selector.register(stdin_fd, selectors.EVENT_WRITE)
                    else:
                        process.stdin.close()
                    reading = True
                    while reading:
                        if time.monotonic() > deadline:
                            failure = "child_timeout"
                            break
                        for key, _ in selector.select(timeout=_POLL_S):
                            if key.fd == stdout_fd:
                                chunk = os.read(stdout_fd, 65536)
                                if not chunk:
                                    reading = False
                                    break
                                out += chunk
                                if len(out) > limits.max_child_output_bytes:
                                    failure = "child_output_invalid"
                                    reading = False
                                    break
                            else:
                                try:
                                    written = os.write(stdin_fd, pending[:65536])
                                    pending = pending[written:]
                                except BlockingIOError:
                                    continue
                                except BrokenPipeError:
                                    pending = pending[len(pending) :]
                                if not pending:
                                    selector.unregister(stdin_fd)
                                    process.stdin.close()
                finally:
                    # Inside the track block, so an unexpected error cannot leave the child alive.
                    if process.returncode is None:
                        _kill_group(process)
        finally:
            selector.close()
            if process.returncode is None:  # an unexpected error: stop and reap the child
                _kill_group(process)
                with contextlib.suppress(Exception):
                    process.wait(timeout=5)
            for stream in (process.stdin, process.stdout):
                with contextlib.suppress(OSError, ValueError):
                    stream.close()
        # Left the `track` block: reap now (see killswitch/children.py notes).
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _kill_group(process)
            process.wait()
    if failure is not None:
        return ChildOutcome(None, failure)
    if not out:
        return ChildOutcome(None, "child_failure")
    try:
        answer = json.loads(bytes(out))
    except (ValueError, RecursionError):
        return ChildOutcome(None, "child_output_invalid")
    if not isinstance(answer, dict):
        return ChildOutcome(None, "child_output_invalid")
    return ChildOutcome(answer)
