# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The in-process event bus (03 §1 principle 5; P2-03 brief item 6).

After an event is committed it is offered to every subscriber through a bounded queue with a
non-blocking put. A subscriber whose queue is full is dropped and counted: it can never delay or
fail the writer. Other processes catch up by cursor through `SqliteIndex.events_since`.
"""

from __future__ import annotations

import queue
import threading

from sentinel.domain.events import Event


class Subscription:
    def __init__(self, bus: EventBus, maxsize: int) -> None:
        self._bus = bus
        self._queue: queue.Queue[Event] = queue.Queue(maxsize=maxsize)
        self.dropped = False

    def get(self, timeout: float | None = None) -> Event | None:
        """The next event, or None on timeout."""
        try:
            return self._queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def get_nowait(self) -> Event | None:
        return self.get(timeout=0)

    def close(self) -> None:
        self._bus._remove(self)

    def _offer(self, event: Event) -> bool:
        try:
            self._queue.put_nowait(event)
        except queue.Full:
            self.dropped = True
            return False
        return True


class EventBus:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: list[Subscription] = []
        self.dropped_count = 0

    def subscribe(self, maxsize: int = 1024) -> Subscription:
        sub = Subscription(self, maxsize)
        with self._lock:
            self._subscribers.append(sub)
        return sub

    def publish(self, event: Event) -> None:
        """Never blocks and never raises."""
        with self._lock:
            subscribers = list(self._subscribers)
        for sub in subscribers:
            try:
                accepted = sub._offer(event)
            except Exception:
                accepted = False
                sub.dropped = True
            if not accepted:
                self.dropped_count += 1
                self._remove(sub)

    def _remove(self, sub: Subscription) -> None:
        with self._lock:
            if sub in self._subscribers:
                self._subscribers.remove(sub)
