from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from roombook.timezones import HOTEL_ZONE, reminder_time, to_local

BERLIN = ZoneInfo("Europe/Berlin")


def test_hotel_zone_is_berlin():
    assert HOTEL_ZONE.key == "Europe/Berlin"


def test_to_local_in_winter():
    moment = datetime(2026, 1, 15, 11, 0, tzinfo=timezone.utc)
    assert to_local(moment).hour == 12


def test_to_local_in_summer():
    moment = datetime(2026, 7, 15, 10, 0, tzinfo=timezone.utc)
    assert to_local(moment).hour == 12


def test_reminder_is_one_day_earlier_in_winter():
    check_in = datetime(2026, 1, 15, 12, 0, tzinfo=BERLIN)
    assert reminder_time(check_in) == datetime(2026, 1, 14, 12, 0, tzinfo=BERLIN)


def test_reminder_is_one_day_earlier_in_summer():
    check_in = datetime(2026, 7, 15, 15, 30, tzinfo=BERLIN)
    assert reminder_time(check_in) == datetime(2026, 7, 14, 15, 30, tzinfo=BERLIN)


def test_reminder_from_utc_moment_uses_local_time():
    check_in = datetime(2026, 2, 10, 11, 0, tzinfo=timezone.utc)
    assert reminder_time(check_in) == datetime(2026, 2, 9, 12, 0, tzinfo=BERLIN)


def test_reminder_is_aware():
    check_in = datetime(2026, 5, 5, 14, 0, tzinfo=BERLIN)
    assert reminder_time(check_in).tzinfo is not None


def test_reminder_crosses_month_end():
    check_in = datetime(2026, 9, 1, 10, 0, tzinfo=BERLIN)
    assert reminder_time(check_in) == datetime(2026, 8, 31, 10, 0, tzinfo=BERLIN)
