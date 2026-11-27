# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Gate-issued, single-use permits (13 §2 L18, L19; 14 L120, L157, L191; 05 §5a GATE-02).

Two objects share one locked store:
- `PermitIssuer` is the gate's own API: it issues a permit for one gate decision and retires it
  when the gated call returns. Only the ToolGate holds it.
- `GatePermitRegistry` implements the `PermitRegistry` contract (verify, consume) and is the
  required constructor argument of every sandbox, forge and write-tool implementation (L157).
  It has no way to issue, so a component that checks permits can never mint one.

The registry never trusts the fields of a presented permit (14 L120): it looks the permit up by
its ID and compares its own stored binding with the binding the consumer computes from the typed
request it received (`binding_for`). `consume` is one atomic check-and-mark under the lock.
"""

from __future__ import annotations

import secrets
import threading
from dataclasses import dataclass

from sentinel.domain.common import utc_now
from sentinel.domain.policy import Permit, PermitBinding, PermitRefused

__all__ = ["GatePermitRegistry", "PermitIssuer"]


@dataclass
class _Entry:
    binding: PermitBinding
    used: bool = False


class _PermitStore:
    """Issued permits by ID. Every operation holds the lock."""

    __slots__ = ("_entries", "_lock")

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[str, _Entry] = {}

    def add(self, binding: PermitBinding) -> Permit:
        with self._lock:
            permit_id = secrets.token_hex(16)  # 128 CSPRNG bits (PERMIT_ID_RE)
            while permit_id in self._entries:
                permit_id = secrets.token_hex(16)
            self._entries[permit_id] = _Entry(binding=binding)
            return Permit(permit_id=permit_id, binding=binding, issued_at=utc_now())

    def check(self, permit: Permit | None, binding: PermitBinding, *, mark_used: bool) -> None:
        if permit is None:
            raise PermitRefused("no permit")
        if not isinstance(permit, Permit):
            raise PermitRefused("not a permit")
        with self._lock:
            entry = self._entries.get(permit.permit_id)
            if entry is None:
                raise PermitRefused("unknown permit")
            if entry.used:
                raise PermitRefused("permit already used")
            if entry.binding != binding:
                raise PermitRefused("permit is bound to another run, action or request")
            if permit.binding != entry.binding:
                # A handle whose fields were altered after issue: refuse it as well.
                raise PermitRefused("permit handle does not match its issue record")
            if mark_used:
                entry.used = True

    def retire(self, permit: Permit) -> None:
        with self._lock:
            entry = self._entries.get(permit.permit_id)
            if entry is not None:
                entry.used = True

    def open_count(self) -> int:
        with self._lock:
            return sum(1 for entry in self._entries.values() if not entry.used)


class GatePermitRegistry:
    """The `PermitRegistry` implementation (14 L120): verify and consume only."""

    __slots__ = ("_store",)

    def __init__(self, store: _PermitStore) -> None:
        self._store = store

    def verify(self, permit: Permit | None, binding: PermitBinding) -> None:
        """Check without using up; a wrapper such as `run_tests` verifies (L120)."""
        self._store.check(permit, binding, mark_used=False)

    def consume(self, permit: Permit | None, binding: PermitBinding) -> None:
        """Check the binding and mark the permit used, atomically, immediately before the side
        effect (L120). Raises PermitRefused; the caller then performs no side effect."""
        self._store.check(permit, binding, mark_used=True)


class PermitIssuer:
    """The gate's own permit API. One permit per gate decision, retired when the call returns,
    whether or not the consumer used it, so no permit outlives its gated call."""

    __slots__ = ("_registry", "_store")

    def __init__(self) -> None:
        self._store = _PermitStore()
        self._registry = GatePermitRegistry(self._store)

    @property
    def registry(self) -> GatePermitRegistry:
        """The registry to hand to sandbox, forge and write-tool constructors (L157)."""
        return self._registry

    def issue(self, binding: PermitBinding) -> Permit:
        return self._store.add(binding)

    def retire(self, permit: Permit) -> None:
        self._store.retire(permit)

    def open_permits(self) -> int:
        """Permits issued and not yet used or retired (for tests and the audit)."""
        return self._store.open_count()
