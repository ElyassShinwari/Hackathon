"""Bookings per room, with availability checks."""

from dataclasses import dataclass
from datetime import date


class BookingConflictError(Exception):
    """Raised when a booking overlaps an existing stay in the same room."""


@dataclass(frozen=True)
class Booking:
    """A guest staying in a room from check_in (inclusive) to check_out (exclusive)."""

    guest: str
    room: int
    check_in: date
    check_out: date


def _check_range(check_in: date, check_out: date) -> None:
    if check_out <= check_in:
        raise ValueError("check-out must be after check-in")


class Calendar:
    """A calendar of bookings for all rooms."""

    def __init__(self) -> None:
        self._bookings: list[Booking] = []

    def bookings(self, room: int | None = None) -> list[Booking]:
        """Return the bookings, optionally only those of one room, in insertion order."""
        if room is None:
            return list(self._bookings)
        return [b for b in self._bookings if b.room == room]

    def is_free(self, room: int, check_in: date, check_out: date) -> bool:
        """Return True if the room is free for the half-open range check_in to check_out."""
        _check_range(check_in, check_out)
        for existing in self._bookings:
            if existing.room != room:
                continue
            if check_in < existing.check_out and existing.check_in < check_out:
                return False
        return True

    def add_booking(self, guest: str, room: int, check_in: date, check_out: date) -> Booking:
        """Add a booking; raise BookingConflictError if the room is not free."""
        _check_range(check_in, check_out)
        if not self.is_free(room, check_in, check_out):
            raise BookingConflictError(f"room {room} is not free")
        booking = Booking(guest, room, check_in, check_out)
        self._bookings.append(booking)
        return booking
