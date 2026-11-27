# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Kill switch v0 (P2-16; 13 §2 L29-L31): the kill thread, the seven-step kill path, `stop`,
the STOP file and minimal IN_DOUBT reporting.

Seams (P2-02 `SEAM_PATHS`): `sentinel.killswitch:arm` and
`sentinel.killswitch.stop_request:stop_request`. The function `stop_request` is deliberately
not re-exported here, so the submodule of the same name stays reachable.
"""

from sentinel.killswitch.children import (
    KILLABLE_POPEN_KWARGS,
    ProcessGroupRegistry,
    parse_children,
)
from sentinel.killswitch.kill_path import (
    KILL_RECORD_WAIT_S,
    KillOutcome,
    KillRequest,
    RunRegistration,
)
from sentinel.killswitch.stop_request import KillEngaged, refuse_if_stopped, stop_file_present
from sentinel.killswitch.thread import (
    STOP_FILE_POLL_S,
    KillSwitch,
    KillSwitchUnavailable,
    arm,
    current,
)

__all__ = [
    "KILLABLE_POPEN_KWARGS",
    "KILL_RECORD_WAIT_S",
    "STOP_FILE_POLL_S",
    "KillEngaged",
    "KillOutcome",
    "KillRequest",
    "KillSwitch",
    "KillSwitchUnavailable",
    "ProcessGroupRegistry",
    "RunRegistration",
    "arm",
    "current",
    "parse_children",
    "refuse_if_stopped",
    "stop_file_present",
]
