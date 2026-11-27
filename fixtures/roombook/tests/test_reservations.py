from datetime import date

import pytest

from roombook.reservations import Booking, BookingConflictError, Calendar


def d(day: int) -> date:
    return date(2026, 11, day)


@pytest.fixture
def calendar() -> Calendar:
    cal = Calendar()
    cal.add_booking("Okafor", 12, d(14), d(18))
    return cal


def test_empty_calendar_room_is_free():
    assert Calendar().is_free(12, d(14), d(18)) is True


def test_add_booking_returns_booking():
    booking = Calendar().add_booking("Okafor", 12, d(14), d(18))
    assert booking == Booking("Okafor", 12, d(14), d(18))


def test_bookings_are_listed_in_insertion_order():
    cal = Calendar()
    cal.add_booking("Okafor", 12, d(14), d(18))
    cal.add_booking("Haldane", 12, d(20), d(22))
    assert [b.guest for b in cal.bookings()] == ["Okafor", "Haldane"]


def test_bookings_can_be_filtered_by_room(calendar):
    calendar.add_booking("Haldane", 7, d(14), d(18))
    assert [b.guest for b in calendar.bookings(room=7)] == ["Haldane"]


def test_start_inside_existing_stay_is_not_free(calendar):
    assert calendar.is_free(12, d(16), d(20)) is False


def test_stay_inside_existing_stay_is_not_free(calendar):
    assert calendar.is_free(12, d(15), d(17)) is False


def test_same_dates_as_existing_stay_is_not_free(calendar):
    assert calendar.is_free(12, d(14), d(18)) is False


def test_start_inside_existing_stay_raises_conflict(calendar):
    with pytest.raises(BookingConflictError):
        calendar.add_booking("Haldane", 12, d(16), d(20))


def test_conflicting_booking_is_not_stored(calendar):
    with pytest.raises(BookingConflictError):
        calendar.add_booking("Haldane", 12, d(15), d(17))
    assert len(calendar.bookings()) == 1


def test_disjoint_stay_before_is_free(calendar):
    assert calendar.is_free(12, d(5), d(10)) is True


def test_disjoint_stay_after_is_free(calendar):
    assert calendar.is_free(12, d(20), d(25)) is True


def test_other_room_is_free(calendar):
    assert calendar.is_free(13, d(14), d(18)) is True


def test_same_day_turnover_is_allowed(calendar):
    assert calendar.is_free(12, d(18), d(21)) is True
    booking = calendar.add_booking("Haldane", 12, d(18), d(21))
    assert booking.check_in == d(18)


def test_stay_ending_on_check_in_day_is_free(calendar):
    assert calendar.is_free(12, d(10), d(14)) is True


def test_zero_night_booking_is_rejected(calendar):
    with pytest.raises(ValueError):
        calendar.add_booking("Haldane", 12, d(20), d(20))


def test_negative_night_booking_is_rejected(calendar):
    with pytest.raises(ValueError):
        calendar.add_booking("Haldane", 12, d(22), d(20))


def test_is_free_rejects_zero_night_range(calendar):
    with pytest.raises(ValueError):
        calendar.is_free(12, d(20), d(20))
