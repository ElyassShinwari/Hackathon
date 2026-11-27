"""Hotel local time and guest reminders."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

HOTEL_ZONE = ZoneInfo("Europe/Berlin")


def to_local(moment: datetime, zone: ZoneInfo = HOTEL_ZONE) -> datetime:
    """Convert an aware moment to the hotel's local time."""
    return moment.astimezone(zone)


def reminder_time(check_in: datetime, zone: ZoneInfo = HOTEL_ZONE) -> datetime:
    """Return the same local wall-clock time on the day before check-in."""
    local = to_local(check_in, zone)
    previous_day = local.date() - timedelta(days=1)
    return datetime.combine(previous_day, local.time(), tzinfo=zone)
