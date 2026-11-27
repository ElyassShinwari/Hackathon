# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""`CliRunner`, the adapter to P2-05b's Docker CLI runner: every failure of a bounded call is a
result that is not ok, which every caller treats as fail-closed (P2-05a; 03 §1 item 6;
04 POL-23)."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from sentinel.sandbox.collaborators import CliRunner
from sentinel.sandbox.sandbox_errors import LaunchRefused


class DockerTimeout(Exception):
    """Same class name as P2-05b's timeout error."""


@dataclass
class _Result:
    returncode: int
    stdout: bytes
    stderr: bytes


class _Cli:
    def __init__(self, behaviour) -> None:
        self.behaviour = behaviour
        self.seen: list[tuple[list[str], float]] = []

    def call(self, args, *, timeout_s):
        self.seen.append((args, timeout_s))
        return self.behaviour(args)

    def start(self, args, *, timeout_s):
        self.seen.append((args, timeout_s))
        return self.behaviour(args)


def _raise(exc):
    def behaviour(args):
        raise exc

    return behaviour


def test_a_completed_call_keeps_code_and_output() -> None:
    cli = _Cli(lambda args: _Result(0, b"29.1.3\n", b""))
    result = CliRunner(cli).call(["version"], timeout=7.0)
    assert result.ok and result.stdout == b"29.1.3\n"
    assert cli.seen == [(["version"], 7.0)]


def test_failures_are_never_ok() -> None:
    timed_out = CliRunner(_Cli(_raise(DockerTimeout("x")))).call(["ps"], timeout=1.0)
    assert not timed_out.ok and timed_out.timed_out and timed_out.returncode is None
    refused = CliRunner(_Cli(_raise(ValueError("x")))).call(["ps"], timeout=1.0)
    assert not refused.ok and not refused.timed_out
    assert refused.stderr == b"ValueError"  # the class name only, never the argv
    nonzero = CliRunner(_Cli(lambda args: _Result(1, b"", b"denied"))).call(["ps"], timeout=1.0)
    assert not nonzero.ok
    missing = CliRunner(None).call(["version"], timeout=1.0)
    assert not missing.ok and missing.returncode is None


def test_start_without_a_cli_or_with_a_failing_one_is_a_launch_refusal() -> None:
    with pytest.raises(LaunchRefused):
        CliRunner(None).start(["start", "--attach", "x"], timeout_s=10)
    with pytest.raises(LaunchRefused):
        CliRunner(_Cli(_raise(OSError("x")))).start(["start", "x"], timeout_s=10)
    cli = _Cli(lambda args: "process")
    assert CliRunner(cli).start(["start", "x"], timeout_s=12.5) == "process"
    assert cli.seen == [(["start", "x"], 12.5)]
