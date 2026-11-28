# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The parse child's entry point: `python -I -B -m sentinel.intake.child` (03 §3.2; 04 §4.7).

The parent starts this with an empty environment, an empty temporary working directory and its
own session. The child never opens the inbox file: it reads one JSON header line and then the
raw bytes from stdin, and writes one JSON answer to stdout. Before reading it sets its own
limits (CPU time, address space, file size, open files, no core files) and an alarm as a
backstop, so a dead parent cannot leave it running (15 L-G6). No `preexec_fn` is used anywhere.
"""

from __future__ import annotations

import json
import resource
import signal
import sys

__all__: list[str] = []


def _limit(which: int, value: int) -> None:
    try:
        resource.setrlimit(which, (value, value))
    except (ValueError, OSError):
        pass


def _set_limits(timeout_s: float, space_mib: int) -> None:
    seconds = int(timeout_s) + 2
    _limit(resource.RLIMIT_CPU, seconds)
    _limit(resource.RLIMIT_AS, space_mib * 1024 * 1024)
    _limit(resource.RLIMIT_FSIZE, 1024 * 1024)
    _limit(resource.RLIMIT_NOFILE, 64)
    _limit(resource.RLIMIT_CORE, 0)
    signal.alarm(seconds)


def main() -> int:
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    try:
        request = json.loads(stdin.readline(1 << 16))
        limits = request["limits"]
        _set_limits(float(limits["child_timeout_s"]), int(limits["child_address_space_mib"]))
        payload = stdin.read(int(limits["max_raw_bytes"]) + 1)
        if len(payload) > int(limits["max_raw_bytes"]):
            raise ValueError("payload over the cap")
        # Imported after the limits are set, so the import itself is bounded too.
        from sentinel.intake.parse import dumps, parse  # noqa: PLC0415

        answer = dumps(parse(request, payload))
    except BaseException as exc:  # noqa: BLE001 (MemoryError, RecursionError, bad header)
        answer = json.dumps(
            {
                "failed": type(exc).__name__[:40],
                "segments": [],
                "warnings": [
                    {"code": "child_failure", "location": "body", "detail": type(exc).__name__[:40]}
                ],
                "attachments": [],
                "signals": [],
                "detectors_ran": False,
                "truncated": False,
                "claimed_sender": None,
                "subject": None,
            }
        )
    stdout.write(answer.encode("ascii"))
    stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
