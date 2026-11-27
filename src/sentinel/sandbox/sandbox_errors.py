# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Typed refusals of the sandbox (P2-05a). Each one is a fact for the caller, never a decision:
the gate, P2-08 and the kill thread log it and decide the outcome (13 §2 L27, L58; brief A
"Results are facts, not decisions").

Messages are short and fixed: no argv, environment or secret appears in them (04 §6). Docker's
own stderr, when kept, is bounded and passed separately as `detail` for the caller to redact.
"""

from __future__ import annotations

from sentinel.domain.sandbox import ContainerScope

__all__ = [
    "InstanceIdUnavailable",
    "LaunchRefused",
    "ReapUnconfirmed",
    "SandboxCancelled",
    "SandboxError",
    "SandboxUnavailable",
]

#: Docker's stderr kept on an error, at most this many characters (bounded, 04 §6).
DETAIL_MAX_CHARS = 500


def _bounded(detail: str) -> str:
    return detail[:DETAIL_MAX_CHARS]


class SandboxError(Exception):
    """Base of every sandbox refusal. `reason` is a fixed, one-line text."""

    def __init__(self, reason: str, *, detail: str = "") -> None:
        super().__init__(reason)
        self.reason = reason
        self.detail = _bounded(detail)


class SandboxUnavailable(SandboxError):
    """POL-23: the health check failed, so the action method refuses and starts nothing. The
    caller ends the run ERROR (ST-14); nothing falls back to the host (04 POL-23; 03 §8)."""

    rule_id = "POL-23"


class SandboxCancelled(SandboxError):
    """The kill flag or the run's cancellation token was set before the action started
    (03 §3.2 "Races"). Nothing was created."""


class LaunchRefused(SandboxError):
    """The launch was refused before or at container creation: a forbidden mount source, an
    unreadable instance ID, a node ID outside the grammar, or a flag the host does not support
    (03 §1 item 7; 03 §8; 14 L126, L187). Never retried with a weaker flag."""


class InstanceIdUnavailable(LaunchRefused):
    """`.sentinel/instance_id` is missing, unreadable or malformed (14 L139, L183, L187). A
    launch refuses: an unlabelled container is never started."""


class ReapUnconfirmed(SandboxError):
    """A label sweep could not be performed or confirmed, for example because the daemon did
    not answer within the call timeout. The caller treats the containers as alive (L119)."""

    def __init__(
        self,
        reason: str,
        *,
        scope: ContainerScope,
        killed: tuple[str, ...] = (),
        duration_seconds: float = 0.0,
        detail: str = "",
    ) -> None:
        super().__init__(reason, detail=detail)
        self.scope = scope
        self.killed = killed
        self.duration_seconds = duration_seconds
