# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Kill by label and startup reaping: two of the three permit-exempt operations (P2-05a).

Sources: 03 §3.2 (kill sequence step 4, Reconciler); 04 §7 (step 4, Startup, KS-I2, KS-I6);
REG T-07; 13 §2 L18, L29; 14 L139, L164, L193.

- They only stop: they list containers by label, force-remove them (`docker rm -f` kills and
  removes, created and exited containers included) and confirm what remains. They never start,
  exec or write anything (L18).
- Only containers carrying SENTINEL's labels are ever touched: every listing filters on the
  `sentinel.run` label, so another workload on the host is never stopped (14 L193).
- Synchronous, thread-safe (no shared mutable state), idempotent, and bounded: every Docker
  call has the call timeout and the confirmation loop has a deadline (03 §1 item 6). They need
  neither the event loop nor the EventSink, so the kill thread and `sentinel stop` (another
  process) can both call them (13 §2 L29).
- No latency target is stated: no Docker figure is claimed before K03 (04 §7).
"""

from __future__ import annotations

import time
from collections.abc import Sequence

from sentinel.domain.grammars import INSTANCE_ID_RE, ULID_RE, matches
from sentinel.domain.sandbox import ContainerScope, LabelKillReport
from sentinel.sandbox.collaborators import DockerRunner
from sentinel.sandbox.layout import LABEL_INSTANCE, LABEL_RUN
from sentinel.sandbox.sandbox_errors import ReapUnconfirmed

__all__ = ["LabelSweeper", "label_filters"]

#: How often the confirmation loop re-lists while containers are being removed.
_POLL_SECONDS = 0.1


def label_filters(
    scope: ContainerScope, *, run_id: str | None, instance_id: str | None
) -> list[str]:
    """`docker ps --filter` values for a scope (14 L139). Every scope includes the
    `sentinel.run` label, so only SENTINEL sandbox containers can ever match.

    - RUN: this run's label, and this instance's label when the instance ID is known. Without
      it the run label alone is used: the run ID is a SENTINEL-generated ULID (ID-01), so the
      kill still reaches exactly this run's containers and never fails open (POL-18).
    - INSTANCE: every run of this instance; the instance ID is required.
    - ALL_INSTANCES: every container with a `sentinel.run` label on the host.
    """
    if scope is ContainerScope.RUN:
        if run_id is None or not matches(ULID_RE, run_id):
            raise ValueError("a run-scoped sweep needs the run's ULID")
        filters = [f"label={LABEL_RUN}={run_id}"]
        if instance_id is not None:
            if not matches(INSTANCE_ID_RE, instance_id):
                raise ValueError("malformed instance ID")
            filters.append(f"label={LABEL_INSTANCE}={instance_id}")
        return filters
    if run_id is not None:
        raise ValueError("only the run scope takes a run ID")
    if scope is ContainerScope.INSTANCE:
        if instance_id is None or not matches(INSTANCE_ID_RE, instance_id):
            raise ValueError("an instance-scoped sweep needs this instance's ID")
        return [f"label={LABEL_RUN}", f"label={LABEL_INSTANCE}={instance_id}"]
    if scope is ContainerScope.ALL_INSTANCES:
        return [f"label={LABEL_RUN}"]
    raise ValueError("unknown scope")


class LabelSweeper:
    """Lists, force-removes and confirms containers by label through the Docker CLI runner."""

    def __init__(self, runner: DockerRunner, *, call_timeout_s: float) -> None:
        self._runner = runner
        self._timeout = call_timeout_s

    def list(self, filters: Sequence[str]) -> dict[str, str] | None:
        """Container ID -> name for every container (any state) matching all filters; None
        when the daemon did not answer, so the caller treats the state as unknown."""
        args = ["ps", "--all", "--no-trunc"]
        for value in filters:
            args += ["--filter", value]
        args += ["--format", "{{.ID}}\t{{.Names}}"]
        result = self._runner.call(args, timeout=self._timeout)
        if not result.ok:
            return None
        found: dict[str, str] = {}
        for line in result.stdout.decode("utf-8", errors="replace").splitlines():
            container_id, _, names = line.strip().partition("\t")
            if container_id:
                found[container_id] = names or container_id
        return found

    def sweep(
        self, scope: ContainerScope, filters: Sequence[str], *, deadline_s: float | None = None
    ) -> LabelKillReport:
        """Kill and remove every matching container, then confirm. Raises ReapUnconfirmed when
        the daemon does not answer; returns `remaining` non-empty when containers are still
        listed at the deadline.

        `killed` names only the containers this sweep's own `rm --force` removed (RT-AUD-03):
        Docker prints each container it removed, and only one `rm` can remove a container, so
        two kill paths that list the same container never both count it. A listed container
        that is gone by the end, although this sweep's `rm` answered without removing it
        ("already in progress", "no such container"), was removed by another kill path:
        `already_gone`. Every listed container is still removed or reported `remaining`
        (KS-I2); only the attribution changed."""
        started = time.monotonic()
        deadline = started + (deadline_s if deadline_s is not None else 3 * self._timeout)
        seen: dict[str, str] = {}
        removed_here: set[str] = set()
        current = self.list(filters)
        if current is None:
            raise ReapUnconfirmed(
                "the Docker daemon did not answer the container listing",
                scope=scope,
                duration_seconds=time.monotonic() - started,
            )
        while current:
            seen.update(current)
            removed_here |= self._remove(sorted(current))
            if time.monotonic() < deadline:
                time.sleep(_POLL_SECONDS)
            current = self.list(filters)
            if current is None:
                raise ReapUnconfirmed(
                    "the Docker daemon stopped answering during the sweep",
                    scope=scope,
                    killed=tuple(sorted(seen[cid] for cid in removed_here)),
                    duration_seconds=time.monotonic() - started,
                )
            if time.monotonic() >= deadline:
                break
        remaining = current
        gone = [cid for cid in seen if cid not in remaining]
        return LabelKillReport(
            scope=scope,
            killed=tuple(sorted(seen[cid] for cid in gone if cid in removed_here)),
            remaining=tuple(sorted(remaining.values())),
            duration_seconds=time.monotonic() - started,
            already_gone=tuple(sorted(seen[cid] for cid in gone if cid not in removed_here)),
        )

    def _remove(self, container_ids: list[str]) -> set[str]:
        """`docker rm --force` (SIGKILL, then remove) and the IDs this call removed. Docker
        prints each container it removed, as named, on stdout; one already gone or already
        being removed is an error on stderr, which the next listing settles. A call that gave
        no answer (a timeout: the runner killed the CLI) may still have removed any of them,
        so each counts as removed here: never "another kill path" without that evidence."""
        result = self._runner.call(["rm", "--force", *container_ids], timeout=self._timeout)
        if result.returncode is None or result.timed_out:
            return set(container_ids)
        printed = result.stdout.decode("utf-8", errors="replace").splitlines()
        return {line.strip() for line in printed} & set(container_ids)
