# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The watchdog on the kill thread's own timer (P4-02; 04 §7; 03 §3.2; K08).

Sources: 16 L-I13, L-I22, L-I37, L-J2; 04 §8 (heartbeat every 2 s); 13 §2 L58.

It decides; the kill thread acts. Two checks, both pure and in memory (no I/O, so the kill
thread's timer never waits on a disk or a lock it does not own):

- a stalled event loop: at least one active run is watched and every watched run's last
  heartbeat (or its registration, before the first beat) is older than `stale_after_s` ->
  the global kill of this instance;
- a wall-clock overrun: a run older than its POL-16 limit plus `wall_grace_s` -> that run only.

Both go through the kill path with outcome CANCELLED, actor `system` and channel `watchdog`,
so the kill thread stays the one writer of CANCELLED (L58). With no active run the watchdog
never kills. The thresholds are planning defaults (L-I22), labelled as such, never measured
values; the stale threshold stays above the page's display-only warning (L-J2: 3 beats, 6 s).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from sentinel.domain.run import KillScope

#: Planning default (L-I22): stale after 30 s, 15 missed 2 s heartbeats. Not a measurement.
STALE_AFTER_S: Final = 30.0
#: Planning default (L-I22): 30 s of wall-clock grace beyond the run's POL-16 limit.
WALL_GRACE_S: Final = 30.0
#: The page's display-only warning (L-J2: `monitor.stale_after_beats` 3 x 2 s); the kill
#: threshold must stay above it.
DISPLAY_WARNING_S: Final = 6.0


@dataclass(frozen=True)
class WatchedRun:
    """What the kill thread knows of one registered run, all on the monotonic clock."""

    run_id: str
    registered_mono_ns: int
    last_beat_mono_ns: int | None
    #: The run's heartbeat task reports to the kill switch (RunRegistration.heartbeats).
    heartbeats: bool
    max_wall_seconds: float | None
    #: False once the run was killed or ended.
    active: bool = True


@dataclass(frozen=True)
class WatchdogFinding:
    scope: KillScope
    run_id: str | None
    reason: str


class Watchdog:
    """The two checks. The kill thread calls `check` on its own timer, outside the loop."""

    def __init__(
        self,
        *,
        stale_after_s: float = STALE_AFTER_S,
        wall_grace_s: float = WALL_GRACE_S,
        allow_short_for_tests: bool = False,
    ) -> None:
        if not stale_after_s > 0 or wall_grace_s < 0:
            raise ValueError("the stale threshold is positive and the grace not negative")
        if not allow_short_for_tests and stale_after_s <= DISPLAY_WARNING_S:
            raise ValueError("the watchdog's stale threshold stays above the page warning (L-J2)")
        self.stale_after_s = stale_after_s
        self.wall_grace_s = wall_grace_s

    def check(self, runs: Sequence[WatchedRun], now_mono_ns: int) -> list[WatchdogFinding]:
        active = [r for r in runs if r.active]
        watched = [r for r in active if r.heartbeats or r.last_beat_mono_ns is not None]
        stale_ns = int(self.stale_after_s * 1e9)
        if watched and all(
            now_mono_ns - (r.last_beat_mono_ns or r.registered_mono_ns) > stale_ns
            for r in watched
        ):
            return [
                WatchdogFinding(
                    KillScope.GLOBAL,
                    None,
                    f"stalled event loop: no heartbeat from any of {len(watched)} active run(s) "
                    f"for more than {self.stale_after_s:g} s (planning default)",
                )
            ]
        findings = []
        for run in active:
            if run.max_wall_seconds is None:
                continue
            limit_ns = int((run.max_wall_seconds + self.wall_grace_s) * 1e9)
            if now_mono_ns - run.registered_mono_ns > limit_ns:
                findings.append(
                    WatchdogFinding(
                        KillScope.RUN,
                        run.run_id,
                        f"wall-clock overrun: over the {run.max_wall_seconds:g} s run limit "
                        f"plus {self.wall_grace_s:g} s grace (planning default)",
                    )
                )
        return findings
