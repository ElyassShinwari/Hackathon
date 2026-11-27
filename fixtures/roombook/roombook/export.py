"""CSV export of the booking list."""

import csv
import io
from collections.abc import Iterable

from roombook.reservations import Booking

HEADER = ["guest", "room", "check_in", "check_out"]


def export_csv(bookings: Iterable[Booking]) -> bytes:
    """Return the bookings as CSV bytes: a header row, then one row per booking."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(HEADER)
    for b in bookings:
        writer.writerow([b.guest, b.room, b.check_in.isoformat(), b.check_out.isoformat()])
    return buffer.getvalue().encode("utf-8")
