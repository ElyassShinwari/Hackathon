# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The read-only health check, one of the three permit-exempt operations (P2-05a).

Sources: 03 §3 (CLI row: `doctor` prints the sandbox level), §8 "No Docker"; 04 POL-23; 02
ST-14; 13 §2 L18, L68; 14 L80, L119, L136, L154, L155; brief A shared section (c).

- It never starts, execs or writes (L18): it asks the daemon for its version, inspects the
  image by the ID recorded in `.sentinel/sandbox/image_id` (read with P2-05b's
  `image_id.read_image_id`, the one format of writer and reader), and lists containers by
  label.
- Its duration is bounded: at most four Docker calls, each with the call timeout.
- Level `docker` only when the daemon answers, reports a seccomp profile in force (P2-12b
  R1a-03) and the image exists under exactly the recorded ID; otherwise "not ready" with a
  reason, for `doctor` to print.
- The run query answers "alive" while the run has a live or unreaped container, while a
  `run` call for it is still in flight in this process, and whenever the state cannot be
  established: fail closed (L119). It answers "none" only once a listing confirms it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Final

from sentinel.domain.grammars import ULID_RE, matches
from sentinel.domain.run import SandboxLevel
from sentinel.domain.sandbox import ContainerScope, HealthReport
from sentinel.sandbox.collaborators import DockerRunner
from sentinel.sandbox.image_id import read_image_id
from sentinel.sandbox.labels import LabelSweeper, label_filters

__all__ = [
    "DOCKER_SKIP_REASON",
    "REASON_DAEMON_UNREACHABLE",
    "REASON_IMAGE_MISSING",
    "REASON_SECCOMP",
    "seccomp_in_force",
    "HealthChecker",
    "docker_skip_reason",
]

#: Reason texts. Tests and the skip hook compare the prefix before any ": detail".
REASON_DAEMON_UNREACHABLE: Final = "Docker daemon not reachable"
REASON_IMAGE_MISSING: Final = "sandbox image missing"
#: The daemon reports no seccomp filter, or the unconfined profile (P2-12b R1a-03).
REASON_SECCOMP: Final = "Docker seccomp profile not in force"
#: The one printed reason for a skipped `docker` test (05 §1a; 14 L136, L154).
DOCKER_SKIP_REASON: Final = "Docker daemon not available"


def docker_skip_reason(report: HealthReport) -> str | None:
    """The skip decision of the `docker` test hook (14 L154): skip only when the daemon is
    unreachable. A missing or stale image is not a skip reason; it fails the test."""
    if report.ready or report.reason is None:
        return None
    if report.reason.split(":", 1)[0] == REASON_DAEMON_UNREACHABLE:
        return DOCKER_SKIP_REASON
    return None


def seccomp_in_force(security_options: object) -> bool:
    """Whether `docker info`'s SecurityOptions show a seccomp profile other than `unconfined`
    (entries such as `name=seccomp,profile=builtin`). Anything unreadable answers False.

    AppArmor is not required here: hosts without it (SELinux hosts, Docker Desktop's VM) run
    no AppArmor at all. Where the daemon has it, every container gets its default profile,
    because the launch passes no security option but `no-new-privileges` and the created
    container is checked for exactly that (`launch.verify_created`)."""
    if not isinstance(security_options, list):
        return False
    for entry in security_options:
        if not isinstance(entry, str):
            continue
        fields = dict(part.split("=", 1) for part in entry.split(",") if "=" in part)
        if fields.get("name") == "seccomp":
            return fields.get("profile", "default") != "unconfined"
    return False


class HealthChecker:
    """Answers `Sandbox.health_check()`; the Sandbox class supplies the in-process facts."""

    def __init__(
        self,
        runner: DockerRunner,
        sweeper: LabelSweeper,
        *,
        image_id_file: Path,
        call_timeout_s: float,
    ) -> None:
        self._runner = runner
        self._sweeper = sweeper
        self._image_id_file = image_id_file
        self._timeout = call_timeout_s

    def _daemon_answers(self) -> bool:
        result = self._runner.call(
            ["version", "--format", "{{.Server.Version}}"], timeout=self._timeout
        )
        return result.ok and bool(result.stdout.strip())

    def _seccomp_in_force(self) -> bool:
        result = self._runner.call(
            ["info", "--format", "{{json .SecurityOptions}}"], timeout=self._timeout
        )
        if not result.ok:
            return False
        try:
            options = json.loads(result.stdout)
        except ValueError:
            return False
        return seccomp_in_force(options)

    def _image_present(self, image_id: str) -> bool:
        result = self._runner.call(
            ["image", "inspect", "--format", "{{.Id}}", image_id], timeout=self._timeout
        )
        return result.ok and result.stdout.decode("ascii", errors="replace").strip() == image_id

    def check(
        self,
        run_id: str | None = None,
        *,
        instance_id: str | None,
        run_in_flight: bool = False,
    ) -> HealthReport:
        if run_id is not None and not matches(ULID_RE, run_id):
            raise ValueError("the run ID is not a ULID")
        daemon = self._daemon_answers()
        image_id: str | None = None
        reason: str | None = None
        if not daemon:
            reason = REASON_DAEMON_UNREACHABLE
        elif not self._seccomp_in_force():
            reason = REASON_SECCOMP
        else:
            recorded = read_image_id(self._image_id_file)
            if recorded is None:
                reason = f"{REASON_IMAGE_MISSING}: no valid image ID recorded (run doctor)"
            elif not self._image_present(recorded):
                reason = f"{REASON_IMAGE_MISSING}: the recorded image is not present"
            else:
                image_id = recorded
        alive: bool | None = None
        if run_id is not None:
            alive = self._run_alive(run_id, instance_id, daemon=daemon, in_flight=run_in_flight)
        ready = reason is None
        return HealthReport(
            level=SandboxLevel.DOCKER if ready else SandboxLevel.NONE,
            ready=ready,
            reason=reason,
            image_id=image_id,
            run_id=run_id,
            run_container_alive=alive,
        )

    def _run_alive(
        self, run_id: str, instance_id: str | None, *, daemon: bool, in_flight: bool
    ) -> bool:
        if in_flight or not daemon:
            return True
        found = self._sweeper.list(
            label_filters(ContainerScope.RUN, run_id=run_id, instance_id=instance_id)
        )
        return found is None or bool(found)
