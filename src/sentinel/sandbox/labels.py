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
- Synchronous, thread-safe, idempotent, and bounded: every Docker call has the call timeout and
  the confirmation loop has a deadline (03 §1 item 6). They need neither the event loop nor the
  EventSink, so the kill thread and `sentinel stop` (another process) can both call them (13 §2
  L29). Their one shared state is `REMOVALS`, a bounded, I/O-free log of this process's
  run-scoped removals, which the kill path reads for its count (RT-AUD-03).
- No latency target is stated: no Docker figure is claimed before K03 (04 §7).
"""

from __future__ import annotations

import itertools
import threading
import time
from collections import OrderedDict
from collections.abc import Collection, Sequence

from sentinel.domain.grammars import INSTANCE_ID_RE, ULID_RE, matches
from sentinel.domain.sandbox import ContainerScope, LabelKillReport
from sentinel.sandbox.collaborators import DockerRunner
from sentinel.sandbox.layout import LABEL_INSTANCE, LABEL_RUN
from sentinel.sandbox.sandbox_errors import ReapUnconfirmed

__all__ = ["REMOVALS", "LabelSweeper", "RemovalLog", "label_filters"]

#: How often the confirmation loop re-lists while containers are being removed.
_POLL_SECONDS = 0.1
#: How many runs `RemovalLog` keeps; the oldest run is dropped first.
_LOG_RUNS = 256


class RemovalLog:
    """The containers that run-scoped sweeps of this process removed, per run (RT-AUD-03).

    A run-scoped sweep is the run's own sandbox (its supervisor's stop on a cancel, flag or
    timeout, and its reaping) or a run kill's own step 4. For each container its `rm --force`
    removed, the log keeps the monotonic time that `rm` began. While an `rm` runs, it is marked
    in flight. The kill path reads it for the runs whose tokens it cancelled: a removal begun
    after it closed their gate is the sandbox's stop reacting to that cancel, so it is that kill's
    kill. This is the timing rule L-I35 applies to call fates. No I/O; thread-safe; bounded."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._calls = itertools.count(1)
        self._in_flight: dict[int, str] = {}
        self._removed: OrderedDict[str, dict[str, tuple[str, int]]] = OrderedDict()

    def begin(self, run_id: str) -> int:
        with self._cond:
            call = next(self._calls)
            self._in_flight[call] = run_id
            return call

    def end(self, call: int, run_id: str, removed: dict[str, str], began_ns: int) -> None:
        """`removed`: container ID -> name, what this `rm` removed (began at `began_ns`)."""
        with self._cond:
            self._in_flight.pop(call, None)
            if removed:
                entries = self._removed.pop(run_id, {})
                for container_id, name in removed.items():
                    # The newest call wins: after a timed-out `rm`, a later one that removed it.
                    entries[container_id] = (name, began_ns)
                self._removed[run_id] = entries  # the newest run last
                while len(self._removed) > _LOG_RUNS:
                    self._removed.popitem(last=False)
            self._cond.notify_all()

    def removed_since(
        self, run_ids: Collection[str], since_ns: int, *, wait_s: float = 0.0
    ) -> tuple[str, ...]:
        """The names of these runs' containers that an `rm` begun at or after `since_ns`
        removed. Waits up to `wait_s` while an `rm` of these runs is still in flight, so a
        removal that the daemon has finished but that has not returned here is still counted."""
        wanted = set(run_ids)
        deadline = time.monotonic() + max(0.0, wait_s)
        with self._cond:
            while any(run in wanted for run in self._in_flight.values()):
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self._cond.wait(left)
            names = {
                name
                for run in wanted
                for name, began in self._removed.get(run, {}).values()
                if began >= since_ns
            }
        return tuple(sorted(names))


#: The process's log (one Docker daemon per process).
REMOVALS = RemovalLog()


def _run_of(scope: ContainerScope, filters: Sequence[str]) -> str | None:
    """The run a run-scoped sweep is for, from its `sentinel.run=<ULID>` filter; None otherwise."""
    if scope is not ContainerScope.RUN:
        return None
    prefix = f"label={LABEL_RUN}="
    for value in filters:
        if value.startswith(prefix):
            run_id = value.removeprefix(prefix)
            return run_id if matches(ULID_RE, run_id) else None
    return None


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
        Docker prints each container it removed, and as a rule only one `rm` removes a
        container, so two sweeps that list the same container count it once (a narrow daemon
        race can report one removal to two calls; both then count it, as before). A listed
        container that is gone by the end, although this sweep's `rm` answered without removing
        it ("already in progress", "no such container"), is `already_gone`: someone else removed
        it, and this sweep does not know who. A run-scoped sweep records its removals in
        `REMOVALS`. Every listed container is still removed or reported `remaining` (KS-I2)."""
        started = time.monotonic()
        deadline = started + (deadline_s if deadline_s is not None else 3 * self._timeout)
        seen: dict[str, str] = {}
        removed_here: set[str] = set()
        run_id = _run_of(scope, filters)
        current = self.list(filters)
        if current is None:
            raise ReapUnconfirmed(
                "the Docker daemon did not answer the container listing",
                scope=scope,
                duration_seconds=time.monotonic() - started,
            )
        while current:
            seen.update(current)
            removed_here |= self._remove(current, run_id)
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

    def _remove(self, current: dict[str, str], run_id: str | None) -> set[str]:
        """`docker rm --force` (SIGKILL, then remove) and the IDs this call removed. Docker
        prints each container it removed, as named, on stdout; one already gone or already
        being removed is an error on stderr, which the next listing settles.

        A call that timed out (the runner killed the CLI) may still have removed any of them,
        so each counts as removed here, if it is gone by the end. A call that never ran (no CLI,
        refused arguments, a failed start) removed nothing (review L2). A run-scoped sweep
        records what the call removed, and marks the call in flight meanwhile (`REMOVALS`)."""
        container_ids = sorted(current)
        began = time.monotonic_ns()
        call = REMOVALS.begin(run_id) if run_id is not None else None
        removed: set[str] = set()
        try:
            result = self._runner.call(["rm", "--force", *container_ids], timeout=self._timeout)
            if result.timed_out:
                removed = set(container_ids)
            elif result.returncode is not None:
                printed = result.stdout.decode("utf-8", errors="replace").splitlines()
                removed = {line.strip() for line in printed} & set(container_ids)
        finally:
            if call is not None and run_id is not None:
                REMOVALS.end(call, run_id, {cid: current[cid] for cid in removed}, began)
        return removed
