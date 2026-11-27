"""Temporary room holds and recurring stay dates."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta


@dataclass(frozen=True)
class Hold:
    """A hold on a room for a guest, valid until expires_at."""

    guest: str
    room: int
    expires_at: datetime


class HoldBoard:
    """Holds checked against an injected clock."""

    def __init__(self, clock: Callable[[], datetime]) -> None:
        self._clock = clock
        self._holds: list[Hold] = []

    def place(self, guest: str, room: int, ttl: timedelta) -> Hold:
        """Place a hold that lasts for ttl from now."""
        hold = Hold(guest, room, self._clock() + ttl)
        self._holds.append(hold)
        return hold

    def is_active(self, hold: Hold) -> bool:
        """Return True while the clock is before the hold's expiry."""
        return self._clock() < hold.expires_at

    def active(self, room: int) -> list[Hold]:
        """Return the active holds of a room."""
        return [h for h in self._holds if h.room == room and self.is_active(h)]

    def purge(self) -> int:
        """Drop expired holds and return how many were dropped."""
        kept = [h for h in self._holds if self.is_active(h)]
        dropped = len(self._holds) - len(kept)
        self._holds = kept
        return dropped


def recurring_dates(start: date, every_days: int, count: int) -> Iterator[date]:
    """Yield count dates from start, repeating every every_days days."""
    if every_days < 1:
        raise ValueError("every_days must be at least 1")
    produced: set[date] = set()
    current = start
    while len(produced) < count:
        if current not in produced:
            produced.add(current)
            yield current
        current += timedelta(days=every_days)
